package mcd.core

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.net.URI
import java.security.MessageDigest
import java.security.SecureRandom
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.SSLSocketFactory
import javax.net.ssl.X509TrustManager

/** An error from a host agent or a relay, with a message meant for people. status 0 = could not connect. */
class HostException(val status: Int, override val message: String) : IOException(message)

/** A relay this device is signed in to. */
data class RelayRef(val url: String, val token: String)

/**
 * Where a host agent is and how to reach it: directly on the LAN, or through an mcd relay tunnel.
 * Either way the TLS session runs end to end with the host, and the host certificate is pinned by fingerprint.
 */
data class Endpoint(
    val address: String,
    val fingerprint: String = "",
    val token: String = "",
    val relay: RelayRef? = null,
) {
    fun hostPort(): Pair<String, Int> {
        var a = address.trim()
        if ("://" in a) a = URI(a).authority ?: a
        if (a.startsWith("[")) {
            val end = a.indexOf(']')
            val host = a.substring(1, end)
            val port = a.substring(end + 1).removePrefix(":").toIntOrNull() ?: 7420
            return host to port
        }
        val i = a.lastIndexOf(':')
        if (i <= 0 || a.indexOf(':') != i) return a to 7420
        return a.substring(0, i) to (a.substring(i + 1).toIntOrNull() ?: 7420)
    }

    fun target(): String {
        val (h, p) = hostPort()
        return if (':' in h) "[$h]:$p" else "$h:$p"
    }
}

object Conn {
    private val trustAll = object : X509TrustManager {
        // The host's certificate is self-signed: it is checked by its pinned SHA-256 fingerprint after the handshake.
        override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) {}
        override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {}
        override fun getAcceptedIssuers(): Array<X509Certificate> = arrayOf()
    }

    private val hostTls: SSLSocketFactory by lazy {
        val c = SSLContext.getInstance("TLS")
        c.init(null, arrayOf(trustAll), SecureRandom())
        c.socketFactory
    }

    fun fingerprint(der: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(der).joinToString(":") { "%02X".format(it) }

    /** "AB:CD:..." or "abcd..." to "AB:CD:..." */
    fun normFingerprint(fp: String): String {
        val hex = fp.replace(":", "").replace(" ", "").uppercase()
        return hex.chunked(2).joinToString(":")
    }

    /** A TLS socket to the host agent and the certificate fingerprint it showed. */
    fun connect(ep: Endpoint, timeoutMs: Int = 15000, pin: Boolean = true): Pair<SSLSocket, String> {
        val raw = try {
            if (ep.relay != null) tunnel(ep.relay, ep.target(), timeoutMs) else {
                val (h, p) = ep.hostPort()
                Socket().apply { connect(InetSocketAddress(h, p), timeoutMs); soTimeout = timeoutMs; tcpNoDelay = true }
            }
        } catch (e: HostException) {
            throw e
        } catch (e: IOException) {
            throw HostException(0, "Cannot reach ${ep.relay?.url ?: ep.address}: ${e.message ?: e.javaClass.simpleName}")
        }
        val s = try {
            (hostTls.createSocket(raw, "mcd-host", ep.hostPort().second, true) as SSLSocket).apply {
                soTimeout = timeoutMs
                startHandshake()
            }
        } catch (e: IOException) {
            runCatching { raw.close() }
            throw HostException(0, "Secure connection to the host failed: ${e.message}")
        }
        val seen = fingerprint(s.session.peerCertificates[0].encoded)
        if (pin && ep.fingerprint.isNotEmpty() && seen != normFingerprint(ep.fingerprint)) {
            runCatching { s.close() }
            throw HostException(495, "The host's certificate changed (expected ${normFingerprint(ep.fingerprint).take(17)}…, " +
                "got ${seen.take(17)}…). If you reinstalled the host, remove it and pair again.")
        }
        return s to seen
    }

    /** Open the relay's raw pipe (GET /api/tunnel, Upgrade: mcd-tunnel) to target host:port. */
    fun tunnel(relay: RelayRef, target: String, timeoutMs: Int): Socket {
        val u = URI(relay.url.trimEnd('/'))
        val https = u.scheme.equals("https", true)
        val port = if (u.port > 0) u.port else if (https) 443 else 80
        var s: Socket = Socket().apply { connect(InetSocketAddress(u.host, port), timeoutMs); soTimeout = timeoutMs; tcpNoDelay = true }
        if (https) {
            val t = (SSLSocketFactory.getDefault() as SSLSocketFactory).createSocket(s, u.host, port, true) as SSLSocket
            t.sslParameters = t.sslParameters.apply { endpointIdentificationAlgorithm = "HTTPS" }
            t.startHandshake()
            s = t
        }
        val path = (u.rawPath ?: "").trimEnd('/')
        val req = "GET $path/api/tunnel HTTP/1.1\r\nHost: ${u.rawAuthority}\r\nAuthorization: Bearer ${relay.token}\r\n" +
            "Connection: Upgrade\r\nUpgrade: mcd-tunnel\r\nX-Target: $target\r\n\r\n"
        s.getOutputStream().apply { write(req.toByteArray()); flush() }
        val inp = s.getInputStream()
        val head = readHead(inp) ?: run { s.close(); throw HostException(502, "The relay closed the connection.") }
        val status = head.substringBefore("\r\n").split(' ').getOrNull(1)?.toIntOrNull() ?: 0
        if (status != 101) {
            val len = Regex("(?im)^content-length:\\s*(\\d+)").find(head)?.groupValues?.get(1)?.toIntOrNull() ?: 0
            val body = runCatching { readN(inp, minOf(len, 65536)) }.getOrDefault(ByteArray(0))
            s.close()
            val msg = runCatching { org.json.JSONObject(String(body)).optString("error") }.getOrNull()
            throw HostException(if (status == 401 || status == 403) status else 502,
                "Relay: " + (msg?.takeIf { it.isNotEmpty() } ?: head.substringBefore("\r\n")))
        }
        return s
    }

    /** Read an HTTP head (up to and including the blank line) byte by byte, so nothing after it is consumed. */
    fun readHead(inp: InputStream, limit: Int = 32768): String? {
        val b = ByteArrayOutputStream()
        var state = 0
        while (state < 4) {
            val c = inp.read()
            if (c < 0) return null
            b.write(c)
            state = when {
                c == '\r'.code && (state == 0 || state == 2) -> state + 1
                c == '\n'.code && (state == 1 || state == 3) -> state + 1
                c == '\r'.code -> 1
                else -> 0
            }
            if (b.size() > limit) throw HostException(502, "Bad answer from the other side.")
        }
        return b.toString(Charsets.ISO_8859_1.name())
    }

    fun readN(inp: InputStream, n: Int): ByteArray {
        val out = ByteArray(n)
        var off = 0
        while (off < n) {
            val r = inp.read(out, off, n - off)
            if (r < 0) throw IOException("connection closed")
            off += r
        }
        return out
    }
}

package mcd.core

import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.URLEncoder
import javax.net.ssl.SSLSocket

fun enc(s: String): String = URLEncoder.encode(s, "UTF-8").replace("+", "%20")

fun query(params: Map<String, Any?>): String =
    params.filterValues { it != null }.entries.joinToString("&") { "${enc(it.key)}=${enc(it.value.toString())}" }

class HttpResponse(val status: Int, val headers: Map<String, String>, val body: ByteArray) {
    fun json(): JSONObject = if (body.isEmpty()) JSONObject() else JSONObject(String(body, Charsets.UTF_8))
}

/**
 * HTTP/1.1 over the pinned TLS stream to one host agent (protocol v1: JSON API, Bearer token).
 * Keeps a few connections alive, which matters through a relay where each new one costs a TLS handshake.
 */
class HostClient(@Volatile var ep: Endpoint) {
    /** Account to act as on the host (X-Run-As). null = the device's default account. */
    @Volatile var runAs: String? = null

    private class Live(val s: SSLSocket) {
        val inp = BufferedInputStream(s.inputStream, 65536)
        val out: OutputStream = s.outputStream
    }

    private val pool = ArrayDeque<Live>()

    private fun take(timeoutMs: Int): Pair<Live, Boolean> {
        synchronized(pool) {
            pool.removeFirstOrNull()?.let { it.s.soTimeout = timeoutMs; return it to true }
        }
        return Live(Conn.connect(ep, timeoutMs).first) to false
    }

    private fun give(c: Live) {
        synchronized(pool) {
            if (pool.size < 4) { pool.addLast(c); return }
        }
        runCatching { c.s.close() }
    }

    fun close() {
        synchronized(pool) { pool.forEach { runCatching { it.s.close() } }; pool.clear() }
    }

    private fun headers(method: String, path: String, length: Long?, ctype: String?, extra: Map<String, String> = emptyMap()): ByteArray {
        val sb = StringBuilder("$method $path HTTP/1.1\r\nHost: mcd-host\r\nAuthorization: Bearer ${ep.token}\r\n")
        runAs?.let { sb.append("X-Run-As: $it\r\n") }
        if (ctype != null) sb.append("Content-Type: $ctype\r\n")
        if (length != null) sb.append("Content-Length: $length\r\n")
        extra.forEach { (k, v) -> sb.append("$k: $v\r\n") }
        sb.append("\r\n")
        return sb.toString().toByteArray(Charsets.UTF_8)
    }

    private fun readResponse(inp: InputStream, sink: OutputStream?, progress: ((Long, Long) -> Unit)?): Pair<HttpResponse, Boolean> {
        val head = Conn.readHead(inp) ?: throw IOException("connection closed")
        val lines = head.trimEnd().split("\r\n")
        val status = lines[0].split(' ').getOrNull(1)?.toIntOrNull() ?: throw IOException("bad status line")
        val h = HashMap<String, String>()
        for (l in lines.drop(1)) {
            val i = l.indexOf(':')
            if (i > 0) h[l.substring(0, i).trim().lowercase()] = l.substring(i + 1).trim()
        }
        val keep = !(h["connection"].equals("close", true))
        val buf = ByteArrayOutputStream()
        val out = if (sink != null && status < 400) sink else buf
        val len = h["content-length"]?.toLongOrNull()
        if (h["transfer-encoding"]?.contains("chunked", true) == true) {
            while (true) {
                val sizeLine = readLine(inp)
                val n = sizeLine.substringBefore(';').trim().toInt(16)
                if (n == 0) { readLine(inp); break }
                copyN(inp, out, n.toLong(), null, 0)
                readLine(inp)
            }
        } else if (len != null) {
            copyN(inp, out, len, progress, len)
        } else {
            inp.copyTo(out)
            return HttpResponse(status, h, buf.toByteArray()) to false
        }
        return HttpResponse(status, h, buf.toByteArray()) to keep
    }

    private fun readLine(inp: InputStream): String {
        val b = StringBuilder()
        while (true) {
            val c = inp.read()
            if (c < 0) throw IOException("connection closed")
            if (c == '\n'.code) return b.toString().trimEnd('\r')
            b.append(c.toChar())
        }
    }

    private fun copyN(inp: InputStream, out: OutputStream, n: Long, progress: ((Long, Long) -> Unit)?, total: Long) {
        val buf = ByteArray(65536)
        var left = n
        var done = 0L
        while (left > 0) {
            val r = inp.read(buf, 0, minOf(buf.size.toLong(), left).toInt())
            if (r < 0) throw IOException("connection closed")
            out.write(buf, 0, r)
            left -= r
            done += r
            progress?.invoke(done, total)
        }
    }

    /** One request. body: ByteArray, JSONObject or null. Throws HostException with the host's message on errors. */
    fun request(
        method: String, path: String, params: Map<String, Any?> = emptyMap(), body: Any? = null,
        timeoutMs: Int = 30000, sink: OutputStream? = null, progress: ((Long, Long) -> Unit)? = null,
    ): HttpResponse {
        val full = if (params.isEmpty()) path else "$path?${query(params)}"
        val (data, ctype) = when (body) {
            null -> (if (method == "GET") null else ByteArray(0)) to null
            is JSONObject -> body.toString().toByteArray() to "application/json"
            is ByteArray -> body to "application/octet-stream"
            else -> throw IllegalArgumentException("body")
        }
        for (attempt in 0..1) {
            val (c, pooled) = take(timeoutMs)
            try {
                c.out.write(headers(method, full, data?.size?.toLong(), ctype))
                data?.let { c.out.write(it) }
                c.out.flush()
                val (r, keep) = readResponse(c.inp, sink, progress)
                if (keep) give(c) else runCatching { c.s.close() }
                if (r.status >= 400) throw HostException(r.status, errorText(r))
                return r
            } catch (e: HostException) {
                throw e
            } catch (e: IOException) {
                runCatching { c.s.close() }
                if (pooled && attempt == 0 && sink == null) continue // stale kept-alive connection: once more on a fresh one
                throw HostException(0, "Connection lost: ${e.message ?: e.javaClass.simpleName}")
            }
        }
        throw HostException(0, "Connection lost")
    }

    private fun errorText(r: HttpResponse): String =
        runCatching { JSONObject(String(r.body)).optString("error") }.getOrNull()?.takeIf { it.isNotEmpty() }
            ?: String(r.body).take(300).ifEmpty { "HTTP ${r.status}" }

    fun get(path: String, params: Map<String, Any?> = emptyMap()): JSONObject = request("GET", path, params).json()
    fun getArray(path: String, key: String, params: Map<String, Any?> = emptyMap()): JSONArray =
        get(path, params).optJSONArray(key) ?: JSONArray()

    fun post(path: String, body: JSONObject = JSONObject()): JSONObject = request("POST", path, body = body).json()
    fun post(path: String, vararg kv: Pair<String, Any?>): JSONObject =
        post(path, JSONObject().apply { kv.forEach { (k, v) -> put(k, v ?: JSONObject.NULL) } })

    fun readBytes(path: String): ByteArray = request("GET", "/api/fs/read", mapOf("path" to path), timeoutMs = 60000).body

    fun writeBytes(path: String, data: ByteArray): JSONObject =
        request("PUT", "/api/fs/write", mapOf("path" to path), body = data, timeoutMs = 60000).json()

    /** Stream a host file into out (its own connection, so large files do not hold up other calls). */
    fun download(path: String, out: OutputStream, progress: ((Long, Long) -> Unit)? = null) {
        val (s, _) = Conn.connect(ep, 60000)
        s.use {
            val inp = BufferedInputStream(s.inputStream, 65536)
            s.outputStream.write(headers("GET", "/api/fs/read?" + query(mapOf("path" to path)), null, null, mapOf("Connection" to "close")))
            s.outputStream.flush()
            val (r, _) = try { readResponse(inp, out, progress) } catch (e: IOException) { throw HostException(0, "Download failed: ${e.message}") }
            if (r.status >= 400) throw HostException(r.status, errorText(r))
        }
    }

    /** Stream size bytes from inp to a host file. */
    fun upload(path: String, inp: InputStream, size: Long, progress: ((Long, Long) -> Unit)? = null): JSONObject {
        val (s, _) = Conn.connect(ep, 60000)
        s.use {
            try {
                val out = s.outputStream
                out.write(headers("PUT", "/api/fs/write?" + query(mapOf("path" to path)), size, "application/octet-stream", mapOf("Connection" to "close")))
                val buf = ByteArray(65536)
                var done = 0L
                while (done < size) {
                    val n = inp.read(buf, 0, minOf(buf.size.toLong(), size - done).toInt())
                    if (n < 0) break
                    out.write(buf, 0, n)
                    done += n
                    progress?.invoke(done, size)
                }
                out.flush()
                val (r, _) = readResponse(BufferedInputStream(s.inputStream), null, null)
                if (r.status >= 400) throw HostException(r.status, errorText(r))
                return r.json()
            } catch (e: HostException) {
                throw e
            } catch (e: IOException) {
                throw HostException(0, "Upload failed: ${e.message}")
            }
        }
    }

    /** Open a shell on a PTY on the host (Upgrade: mcd-term). */
    fun openTerminal(cols: Int, rows: Int, cwd: String? = null): TermStream {
        val (s, _) = Conn.connect(ep, 15000)
        val q = query(mapOf("cols" to cols, "rows" to rows, "cwd" to cwd))
        s.outputStream.write(headers("GET", "/api/term?$q", null, null, mapOf("Connection" to "Upgrade", "Upgrade" to "mcd-term")))
        s.outputStream.flush()
        val head = Conn.readHead(s.inputStream) ?: run { s.close(); throw HostException(0, "The host closed the terminal.") }
        val first = head.substringBefore("\r\n")
        if (first.split(' ').getOrNull(1) != "101") {
            s.close()
            throw HostException(400, "The host refused the terminal: $first")
        }
        s.soTimeout = 0
        return TermStream(s)
    }

    companion object {
        /** First contact: the certificate fingerprint and /api/hello, so the person can compare the fingerprint with the host. */
        fun probe(address: String, relay: RelayRef? = null): Pair<String, JSONObject> {
            val ep = Endpoint(address, relay = relay)
            val (s, seen) = Conn.connect(ep, 15000, pin = false)
            runCatching { s.close() }
            val c = HostClient(ep.copy(fingerprint = seen))
            try {
                return seen to c.get("/api/hello")
            } finally {
                c.close()
            }
        }

        /** Pair with the host whose certificate has this fingerprint, using a one-time code made on the host. */
        fun pair(address: String, fingerprint: String, code: String, name: String, relay: RelayRef? = null): Endpoint {
            val ep = Endpoint(address, Conn.normFingerprint(fingerprint), relay = relay)
            val c = HostClient(ep)
            try {
                val r = c.post("/api/pair", "code" to code.replace(" ", "").replace("-", ""), "name" to name)
                return ep.copy(token = r.getString("token"))
            } finally {
                c.close()
            }
        }
    }
}

/** Terminal frames both ways: 1 byte type, 4 byte big-endian length, payload (d = data, r = resize "cols,rows", x = exit). */
class TermStream(private val s: SSLSocket) {
    private val inp = BufferedInputStream(s.inputStream, 65536)
    private val lock = Any()

    private fun send(kind: Char, payload: ByteArray) {
        val n = payload.size
        val head = byteArrayOf(kind.code.toByte(), (n ushr 24).toByte(), (n ushr 16).toByte(), (n ushr 8).toByte(), n.toByte())
        synchronized(lock) {
            s.outputStream.write(head + payload)
            s.outputStream.flush()
        }
    }

    fun write(data: ByteArray) = send('d', data)
    fun resize(cols: Int, rows: Int) = send('r', "$cols,$rows".toByteArray())

    /** Blocking; null at the end. */
    fun read(): Pair<Char, ByteArray>? = try {
        val h = Conn.readN(inp, 5)
        val n = ((h[1].toInt() and 255) shl 24) or ((h[2].toInt() and 255) shl 16) or ((h[3].toInt() and 255) shl 8) or (h[4].toInt() and 255)
        h[0].toInt().toChar() to Conn.readN(inp, n)
    } catch (e: IOException) {
        null
    }

    fun close() { runCatching { s.close() } }
}

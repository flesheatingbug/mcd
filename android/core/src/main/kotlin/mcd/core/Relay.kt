package mcd.core

import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.net.URLDecoder

/** The relay's client app API (Bearer device token). See relay/app/main.py and relay/app/qrlink.py. */
class RelayApi(url: String, val token: String? = null) {
    val url: String = normUrl(url)

    class RelayException(status: Int, message: String, val needTotp: Boolean) : IOException(message) {
        val status = status
    }

    fun call(method: String, path: String, body: JSONObject? = null, timeoutMs: Int = 20000): JSONObject {
        val c = URL(url + path).openConnection() as HttpURLConnection
        try {
            c.requestMethod = method
            c.connectTimeout = timeoutMs
            c.readTimeout = timeoutMs
            c.setRequestProperty("Content-Type", "application/json")
            c.setRequestProperty("Accept", "application/json")
            token?.let { c.setRequestProperty("Authorization", "Bearer $it") }
            if (body != null) {
                c.doOutput = true
                c.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            val code = c.responseCode
            val text = (if (code >= 400) c.errorStream else c.inputStream)?.use { String(it.readBytes()) } ?: ""
            val j = runCatching { JSONObject(text.ifEmpty { "{}" }) }.getOrElse { JSONObject() }
            if (code >= 400) {
                throw RelayException(code, j.optString("error").ifEmpty { "The relay answered HTTP $code" }, j.optBoolean("needTotp"))
            }
            return j
        } catch (e: RelayException) {
            throw e
        } catch (e: IOException) {
            val m = e.message ?: e.javaClass.simpleName
            if (url.startsWith("https://") && (e is javax.net.ssl.SSLException) && ("version" in m.lowercase() || "plaintext" in m.lowercase() || "unrecognized" in m.lowercase())) {
                throw RelayException(0, "The relay at $url does not speak https on that port. Use http://${url.removePrefix("https://")} " +
                    "(or the https address of your proxy).", false)
            }
            throw RelayException(0, "Cannot reach the relay at $url: $m", false)
        } finally {
            c.disconnect()
        }
    }

    private fun obj(vararg kv: Pair<String, Any?>) = JSONObject().apply { kv.forEach { (k, v) -> put(k, v ?: JSONObject.NULL) } }

    /** -> {token, user} */
    fun login(username: String, password: String, device: String, totp: String = "", recovery: String = "") =
        call("POST", "/api/client/login", obj("username" to username, "password" to password, "device" to device, "totp" to totp, "recovery" to recovery))

    /** Join with a pairing code from the Devices page (or an mcd://pair QR code). -> {token, user} */
    fun pair(code: String, device: String) = call("POST", "/api/client/pair", obj("code" to code, "device" to device))

    /** -> {user, device, hosts: [{id, name, address, fingerprint, os, os_id, online}]} */
    fun me() = call("GET", "/api/client/me")

    fun logout() = call("POST", "/api/client/logout", JSONObject())

    /** A one-time code made on the host for this device. -> {code, minutes, fingerprint, address, name, os_id} */
    fun hostPairCode(hostId: Int) = call("POST", "/api/client/hosts/$hostId/paircode", JSONObject())

    /** Pair this device with a host of this relay, end to end through the tunnel. */
    fun addHost(hostId: Int, device: String): Pair<Endpoint, JSONObject> {
        val c = hostPairCode(hostId)
        val ep = HostClient.pair(c.getString("address"), c.getString("fingerprint"), c.getString("code"), device, RelayRef(url, token!!))
        return ep to c
    }

    /** What another client that showed an mcd://link QR code says about itself. -> {device, platform, ip, created, expires} */
    fun linkView(id: String, check: String) = call("GET", "/api/client/link/$id?k=${enc(check)}")

    fun linkAnswer(id: String, check: String, approve: Boolean) =
        call("POST", "/api/client/link/$id/approve", obj("k" to check, "approve" to approve))

    /** Show a QR code ourselves (lets another phone sign this one in). -> {id, secret, check, uri, qr, expires} */
    fun linkStart(device: String, platform: String = "android") =
        call("POST", "/api/client/link/start", obj("device" to device, "platform" to platform, "relay" to url))

    fun linkPoll(id: String, secret: String) = call("POST", "/api/client/link/poll", obj("id" to id, "secret" to secret))

    companion object {
        /** A relay address as typed: keep its scheme; without one, plain http for a LAN address or port 7421, else https. */
        fun normUrl(u: String): String {
            val t = u.trim().trimEnd('/')
            if ("://" in t) return t
            val host = t.substringBefore('/')
            val name = if (host.count { it == ':' } == 1) host.substringBefore(':') else host.trim('[', ']')
            val port = if (host.count { it == ':' } == 1) host.substringAfter(':') else ""
            val ip = Regex("^(\\d+)\\.(\\d+)\\.\\d+\\.\\d+$").find(name)?.groupValues
            val private = when {
                ip != null -> ip[1] == "10" || ip[1] == "127" || (ip[1] == "192" && ip[2] == "168") ||
                    (ip[1] == "172" && ip[2].toInt() in 16..31) || (ip[1] == "100" && ip[2].toInt() in 64..127)
                else -> name.endsWith(".local") || name.endsWith(".lan") || '.' !in name
            }
            return (if (private || port == "7421") "http://" else "https://") + t
        }
    }
}

/** What an mcd:// QR code (or a pasted link) asks for. */
sealed class McdLink {
    /** Join a relay with a pairing code from its Devices page. */
    data class JoinRelay(val relay: String, val code: String) : McdLink()

    /** Pair one host with a code made on it (from the relay's Hosts page). relay is null for a host reached directly. */
    data class PairHost(val relay: String?, val address: String, val fingerprint: String, val code: String, val name: String) : McdLink()

    /** Another client is waiting to be let in to this relay; approve it from a device that is signed in. */
    data class ApproveClient(val relay: String, val id: String, val check: String) : McdLink()

    companion object {
        fun parse(text: String): McdLink? {
            val t = text.trim()
            if (!t.startsWith("mcd://", true)) {
                // A bare relay pairing code like 1234-5678 is not enough on its own (no relay address).
                return null
            }
            val u = runCatching { URI(t) }.getOrNull() ?: return null
            val q = (u.rawQuery ?: "").split('&').filter { '=' in it }.associate {
                URLDecoder.decode(it.substringBefore('='), "UTF-8") to URLDecoder.decode(it.substringAfter('='), "UTF-8")
            }
            fun need(k: String) = q[k]?.takeIf { it.isNotBlank() }
            return when (u.host?.lowercase() ?: u.schemeSpecificPart.substringBefore('?').trim('/')) {
                "pair" -> JoinRelay(need("r") ?: return null, need("c") ?: return null)
                "host" -> PairHost(need("r"), need("a") ?: return null, Conn.normFingerprint(need("f") ?: return null),
                    need("c") ?: return null, q["n"] ?: (q["a"] ?: ""))
                "link" -> ApproveClient(need("r") ?: return null, need("i") ?: return null, need("k") ?: return null)
                else -> null
            }
        }
    }
}

package mcd.android

import android.content.Context
import android.os.Build
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import mcd.core.Endpoint
import mcd.core.RelayRef
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.SecureRandom

/** A host this phone is paired with. */
data class SavedHost(
    val id: String,
    val name: String,
    val osId: String,
    val address: String,
    val fingerprint: String,
    val token: String,
    val relayUrl: String? = null,
    val relayToken: String? = null,
    val runAs: String? = null,
) {
    fun endpoint() = Endpoint(address, fingerprint, token, if (relayUrl != null && relayToken != null) RelayRef(relayUrl, relayToken) else null)

    fun json(): JSONObject = JSONObject().put("id", id).put("name", name).put("os_id", osId).put("address", address)
        .put("fingerprint", fingerprint).put("token", token).put("relay_url", relayUrl).put("relay_token", relayToken).put("run_as", runAs)

    companion object {
        fun from(j: JSONObject) = SavedHost(
            j.getString("id"), j.optString("name"), j.optString("os_id", "linux"), j.getString("address"),
            j.optString("fingerprint"), j.optString("token"), j.optString("relay_url").ifEmpty { null },
            j.optString("relay_token").ifEmpty { null }, j.optString("run_as").ifEmpty { null },
        )
    }
}

/** A relay this phone is signed in to. */
data class SavedRelay(val url: String, val token: String, val username: String) {
    fun json(): JSONObject = JSONObject().put("url", url).put("token", token).put("username", username)

    companion object {
        fun from(j: JSONObject) = SavedRelay(j.getString("url"), j.getString("token"), j.optString("username"))
    }
}

data class Settings(
    val deviceName: String = Build.MODEL ?: "Android",
    /** Keep a background service that checks hosts and keeps their desktops synced (the Quick Settings tile toggles it). */
    val background: Boolean = false,
    val syncSeconds: Int = 60,
    /** Size of the drawn desktop: 100 = the phone's own density. Lower shows more of the desktop, higher makes it bigger. */
    val scale: Int = 100,
    /** "auto" (from the host OS), "gnome" or "plasma". */
    val look: String = "auto",
    val termFontSize: Int = 13,
    val autoUpdate: Boolean = true,
) {
    fun json(): JSONObject = JSONObject().put("device_name", deviceName).put("background", background)
        .put("sync_seconds", syncSeconds).put("scale", scale).put("look", look).put("term_font", termFontSize)
        .put("auto_update", autoUpdate)

    companion object {
        fun from(j: JSONObject?): Settings {
            val d = Settings()
            if (j == null) return d
            return Settings(
                j.optString("device_name").ifEmpty { d.deviceName }, j.optBoolean("background", d.background),
                j.optInt("sync_seconds", d.syncSeconds), j.optInt("scale", d.scale), j.optString("look", d.look),
                j.optInt("term_font", d.termFontSize), j.optBoolean("auto_update", d.autoUpdate),
            )
        }
    }
}

data class AppState(val hosts: List<SavedHost>, val relays: List<SavedRelay>, val settings: Settings)

/** Everything the app keeps, in one private JSON file (not backed up: it holds the device tokens). */
class Store(private val ctx: Context) {
    private val file = File(ctx.filesDir, "mcd.json")
    private val _state = MutableStateFlow(load())
    val state: StateFlow<AppState> = _state
    val hosts get() = _state.value.hosts
    val relays get() = _state.value.relays
    val settings get() = _state.value.settings

    private fun load(): AppState {
        val j = runCatching { JSONObject(file.readText()) }.getOrNull() ?: JSONObject()
        val hosts = j.optJSONArray("hosts")?.let { a -> (0 until a.length()).mapNotNull { runCatching { SavedHost.from(a.getJSONObject(it)) }.getOrNull() } }
        val relays = j.optJSONArray("relays")?.let { a -> (0 until a.length()).mapNotNull { runCatching { SavedRelay.from(a.getJSONObject(it)) }.getOrNull() } }
        return AppState(hosts ?: emptyList(), relays ?: emptyList(), Settings.from(j.optJSONObject("settings")))
    }

    @Synchronized private fun save(s: AppState) {
        _state.value = s
        val j = JSONObject().put("hosts", JSONArray(s.hosts.map { it.json() })).put("relays", JSONArray(s.relays.map { it.json() }))
            .put("settings", s.settings.json())
        val tmp = File(file.parentFile, "mcd.json.tmp")
        tmp.writeText(j.toString(1))
        tmp.renameTo(file)
    }

    fun newId(): String = ByteArray(6).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }

    fun addHost(h: SavedHost) = save(_state.value.let { it.copy(hosts = it.hosts.filter { x -> x.id != h.id } + h) })
    fun updateHost(h: SavedHost) = save(_state.value.let { s -> s.copy(hosts = s.hosts.map { if (it.id == h.id) h else it }) })
    fun removeHost(id: String) {
        save(_state.value.let { it.copy(hosts = it.hosts.filter { x -> x.id != id }) })
        Snapshot.delete(ctx, id)
    }

    fun host(id: String) = hosts.firstOrNull { it.id == id }

    fun putRelay(r: SavedRelay) = save(_state.value.let { it.copy(relays = it.relays.filter { x -> x.url != r.url } + r) })
    fun removeRelay(url: String) = save(_state.value.let { it.copy(relays = it.relays.filter { x -> x.url != url }) })
    fun relay(url: String) = relays.firstOrNull { it.url.trimEnd('/').equals(url.trimEnd('/'), true) }

    fun setSettings(f: (Settings) -> Settings) = save(_state.value.let { it.copy(settings = f(it.settings)) })
}

/** Last answers from a host, so its desktop opens instantly and stays browsable while it is offline. */
class Snapshot(ctx: Context, hostId: String) {
    private val file = File(File(ctx.cacheDir, "hosts").apply { mkdirs() }, "$hostId.json")
    private val data: JSONObject = runCatching { JSONObject(file.readText()) }.getOrElse { JSONObject() }
    private var dirty = false

    @Synchronized fun get(key: String): JSONObject? = data.optJSONObject(key)

    @Synchronized fun put(key: String, v: JSONObject) {
        data.put(key, v)
        dirty = true
    }

    @Synchronized fun flush() {
        if (!dirty) return
        val dirs = data.keys().asSequence().filter { it.startsWith("/api/fs/list?") }.toList()
        dirs.dropLast(150).forEach { data.remove(it) }
        file.writeText(data.toString())
        dirty = false
    }

    companion object {
        fun delete(ctx: Context, hostId: String) { File(File(ctx.cacheDir, "hosts"), "$hostId.json").delete() }
    }
}

package mcd.android

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import mcd.core.HostClient
import mcd.core.HostException
import mcd.core.query
import org.json.JSONObject
import java.util.concurrent.ConcurrentHashMap

class McdApp : Application() {
    lateinit var store: Store
        private set
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val sessions = ConcurrentHashMap<String, HostSession>()

    override fun onCreate() {
        super.onCreate()
        app = this
        CrashLog.install(this)
        store = Store(this)
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH_SYNC, "Background sync", NotificationManager.IMPORTANCE_MIN))
        nm.createNotificationChannel(NotificationChannel(CH_UPDATES, "Updates", NotificationManager.IMPORTANCE_DEFAULT))
        if (store.settings.background) runCatching { SyncService.start(this) } // may be refused when started in the background
        Updater.schedule(this)
    }

    /** The live session for a saved host (one per host, shared by the desktop, the tile and the sync service). */
    fun session(id: String): HostSession? {
        val h = store.host(id) ?: return null
        val s = sessions.getOrPut(id) { HostSession(this, h) }
        if (s.host != h) s.update(h)
        return s
    }

    fun dropSession(id: String) { sessions.remove(id)?.close() }

    companion object {
        lateinit var app: McdApp
            private set
        const val CH_SYNC = "sync"
        const val CH_UPDATES = "updates"
        fun of(c: Context) = c.applicationContext as McdApp
    }
}

/** Connection state of one host as the UI sees it. */
data class HostStatus(val online: Boolean? = null, val message: String = "", val info: JSONObject? = null, val checked: Long = 0)

/**
 * One host: its API client, the offline snapshot and its status. Calls fall back to the snapshot when the host
 * cannot be reached, so the desktop can still be browsed (read-only) from the last sync.
 */
class HostSession(private val ctx: Context, host: SavedHost) {
    @Volatile var host = host
        private set
    val client = HostClient(host.endpoint()).also { it.runAs = host.runAs }
    val snapshot = Snapshot(ctx, host.id)
    private val _status = MutableStateFlow(HostStatus(info = snapshot.get("/api/info")))
    val status: StateFlow<HostStatus> = _status

    fun update(h: SavedHost) {
        val epChanged = h.endpoint() != host.endpoint()
        host = h
        if (epChanged) { client.close(); client.ep = h.endpoint() }
        client.runAs = h.runAs
    }

    fun close() {
        snapshot.flush()
        client.close()
    }

    /** GET with the snapshot as a fallback. Runs on the IO dispatcher. */
    suspend fun get(path: String, params: Map<String, Any?> = emptyMap(), cache: Boolean = true): JSONObject = withContext(Dispatchers.IO) {
        val key = (if (params.isEmpty()) path else "$path?${query(params)}") + (host.runAs?.let { "#$it" } ?: "")
        try {
            val r = client.get(path, params)
            if (cache) snapshot.put(key, r)
            markOnline(true, null)
            r
        } catch (e: HostException) {
            if (e.status == 0) markOnline(false, e.message)
            val old = if (cache && e.status == 0) snapshot.get(key) else null
            old?.put("_offline", true) ?: throw e
        }
    }

    suspend fun post(path: String, vararg kv: Pair<String, Any?>): JSONObject = withContext(Dispatchers.IO) {
        try {
            client.post(path, *kv).also { markOnline(true, null) }
        } catch (e: HostException) {
            if (e.status == 0) markOnline(false, e.message)
            throw e
        }
    }

    suspend fun <T> io(block: (HostClient) -> T): T = withContext(Dispatchers.IO) { block(client) }

    /** Fetch /api/info: the host's snapshot of itself (OS, account, memory, disks...). */
    suspend fun refresh(): HostStatus {
        try {
            val info = withContext(Dispatchers.IO) { client.get("/api/info") }
            snapshot.put("/api/info", info)
            _status.value = HostStatus(true, "", info, System.currentTimeMillis())
        } catch (e: HostException) {
            _status.value = _status.value.copy(online = if (e.status == 0) false else _status.value.online, message = e.message, checked = System.currentTimeMillis())
        }
        withContext(Dispatchers.IO) { snapshot.flush() }
        return _status.value
    }

    private fun markOnline(on: Boolean, msg: String?) {
        val s = _status.value
        if (s.online != on || (msg != null && s.message != msg)) _status.value = s.copy(online = on, message = msg ?: "")
    }

    fun refreshAsync() { McdApp.app.scope.launch { refresh() } }
}

/** Keeps the last crash so the app can show it (and you can copy it) on the next start. */
object CrashLog {
    private fun file(c: Context) = java.io.File(c.filesDir, "last-crash.txt")

    fun install(c: Context) {
        val prev = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            runCatching {
                val sw = java.io.StringWriter()
                e.printStackTrace(java.io.PrintWriter(sw))
                file(c).writeText("Mirror Clone Desktop ${BuildConfig.VERSION_NAME}, Android ${android.os.Build.VERSION.RELEASE} " +
                    "(${android.os.Build.MANUFACTURER} ${android.os.Build.MODEL}), thread ${t.name}\n\n$sw")
            }
            prev?.uncaughtException(t, e)
        }
    }

    fun take(c: Context): String? = file(c).takeIf { it.exists() }?.let { f -> f.readText().also { f.delete() } }
}

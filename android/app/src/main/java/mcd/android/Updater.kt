package mcd.android

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/** Updates from GitHub releases (docs/UPDATES.md): latest.json, SHA-256 check, PackageInstaller (Android asks to confirm). */
object Updater {
    const val MANIFEST = "https://github.com/flesheatingbug/mcd/releases/latest/download/latest.json"

    data class Available(val version: String, val url: String, val sha256: String, val size: Long, val notes: String)

    sealed class State {
        data object Idle : State()
        data object Checking : State()
        data object UpToDate : State()
        data class Found(val a: Available) : State()
        data class Downloading(val a: Available, val done: Long) : State()
        data class Failed(val message: String) : State()
        data object NotForDebug : State()
    }

    val state = MutableStateFlow<State>(State.Idle)
    private var lastCheck = 0L

    val isDebugBuild get() = BuildConfig.DEBUG
    val version get() = BuildConfig.VERSION_NAME.substringBefore('-')

    fun newer(a: String, b: String): Boolean {
        fun parts(v: String) = v.trimStart('v').split('.').map { it.takeWhile(Char::isDigit).toIntOrNull() ?: 0 } + listOf(0, 0, 0)
        val x = parts(a); val y = parts(b)
        for (i in 0..2) if (x[i] != y[i]) return x[i] > y[i]
        return false
    }

    /** Check at start, then every 6 hours while the app process lives. */
    fun schedule(ctx: Context) {
        val app = McdApp.of(ctx)
        app.scope.launch {
            delay(5000)
            while (true) {
                if (System.currentTimeMillis() - lastCheck > 6 * 3600_000L - 60_000) runCatching { check(ctx, quiet = true) }
                delay(3600_000L)
            }
        }
    }

    fun check(ctx: Context, quiet: Boolean = false) {
        if (isDebugBuild) { state.value = State.NotForDebug; return }
        lastCheck = System.currentTimeMillis()
        if (!quiet) state.value = State.Checking
        try {
            val c = URL(MANIFEST).openConnection() as HttpURLConnection
            c.setRequestProperty("User-Agent", "mcd-updater/$version")
            c.connectTimeout = 15000; c.readTimeout = 15000
            val j = c.inputStream.use { JSONObject(String(it.readBytes())) }
            val p = j.optJSONObject("platforms")?.optJSONObject("android")
            val v = j.optString("version")
            if (p == null || !newer(v, version)) { state.value = State.UpToDate; return }
            val a = Available(v, p.getString("url"), p.getString("sha256").lowercase(), p.optLong("size"), j.optString("notes"))
            state.value = State.Found(a)
            if (McdApp.of(ctx).store.settings.autoUpdate) install(ctx, a) else notifyAvailable(ctx, a)
        } catch (e: Exception) {
            state.value = if (quiet) State.Idle else State.Failed("Could not check for updates: ${e.message}")
        }
    }

    private fun notifyAvailable(ctx: Context, a: Available) {
        val open = PendingIntent.getActivity(ctx, 2, Intent(ctx, MainActivity::class.java).putExtra("settings", true), PendingIntent.FLAG_IMMUTABLE)
        val n = NotificationCompat.Builder(ctx, McdApp.CH_UPDATES).setSmallIcon(R.drawable.ic_tile)
            .setContentTitle("Version ${a.version} is available").setContentText("Tap to install it.")
            .setContentIntent(open).setAutoCancel(true).build()
        runCatching { ctx.getSystemService(android.app.NotificationManager::class.java).notify(2, n) }
    }

    /** Download, check the SHA-256, then hand the APK to PackageInstaller. */
    fun install(ctx: Context, a: Available) {
        val dir = File(ctx.cacheDir, "updates").apply { mkdirs() }
        dir.listFiles()?.forEach { it.delete() }
        val f = File(dir, "mcd-${a.version}.apk")
        try {
            state.value = State.Downloading(a, 0)
            val md = MessageDigest.getInstance("SHA-256")
            val c = URL(a.url).openConnection() as HttpURLConnection
            c.setRequestProperty("User-Agent", "mcd-updater/$version")
            c.connectTimeout = 15000; c.readTimeout = 60000
            c.inputStream.use { inp ->
                f.outputStream().use { out ->
                    val buf = ByteArray(65536)
                    var done = 0L
                    while (true) {
                        val n = inp.read(buf)
                        if (n < 0) break
                        out.write(buf, 0, n); md.update(buf, 0, n); done += n
                        if (done % (1 shl 20) < 65536) state.value = State.Downloading(a, done)
                    }
                }
            }
            val got = md.digest().joinToString("") { "%02x".format(it) }
            if (got != a.sha256) {
                f.delete()
                state.value = State.Failed("The download did not match its checksum, so it was thrown away.")
                return
            }
            val pi = ctx.packageManager.packageInstaller
            val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
            if (Build.VERSION.SDK_INT >= 31) params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
            val id = pi.createSession(params)
            pi.openSession(id).use { s ->
                s.openWrite("mcd.apk", 0, f.length()).use { out -> f.inputStream().use { it.copyTo(out) }; s.fsync(out) }
                val cb = PendingIntent.getBroadcast(ctx, id, Intent(ctx, UpdateReceiver::class.java),
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE)
                s.commit(cb.intentSender)
            }
            state.value = State.Found(a)
        } catch (e: Exception) {
            f.delete()
            state.value = State.Failed("Update failed: ${e.message}")
        }
    }
}

/** PackageInstaller's answer: when Android needs the person to confirm, show its dialog. */
class UpdateReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        when (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -999)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val confirm = (if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                else intent.getParcelableExtra(Intent.EXTRA_INTENT)) ?: return
                confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                runCatching { context.startActivity(confirm) }.onFailure {
                    val pi = PendingIntent.getActivity(context, 3, confirm, PendingIntent.FLAG_IMMUTABLE)
                    val n = NotificationCompat.Builder(context, McdApp.CH_UPDATES).setSmallIcon(R.drawable.ic_tile)
                        .setContentTitle("Update ready").setContentText("Tap to install the new version.")
                        .setContentIntent(pi).setAutoCancel(true).build()
                    runCatching { context.getSystemService(android.app.NotificationManager::class.java).notify(3, n) }
                }
            }
            PackageInstaller.STATUS_SUCCESS -> Updater.state.value = Updater.State.UpToDate
            else -> Updater.state.value = Updater.State.Failed(intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE) ?: "The update was not installed.")
        }
    }
}

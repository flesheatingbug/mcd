package mcd.android

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

/** Hosts online / total, for the tile and the notification. */
object Presence {
    val online = MutableStateFlow(0 to 0)

    suspend fun checkAll(app: McdApp): Pair<Int, Int> {
        val hosts = app.store.hosts
        val results = kotlinx.coroutines.coroutineScope {
            hosts.map { h -> async { app.session(h.id)?.refresh()?.online == true } }.awaitAll()
        }
        val r = results.count { it } to hosts.size
        online.value = r
        return r
    }
}

/**
 * "Run in the background": a foreground service that checks every host and refreshes its snapshot every
 * few seconds, so desktops open current and the tile shows what is online. The Quick Settings tile toggles it.
 */
class SyncService : Service() {
    private var job: Job? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            McdApp.of(this).store.setSettings { it.copy(background = false) }
            stopSelf()
            McdTileService.refresh(this)
            return START_NOT_STICKY
        }
        ServiceCompat.startForeground(this, 1, notification(Presence.online.value),
            if (Build.VERSION.SDK_INT >= 34) ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE else 0)
        if (job == null) {
            val app = McdApp.of(this)
            job = app.scope.launch {
                while (isActive) {
                    val r = Presence.checkAll(app)
                    getSystemService(android.app.NotificationManager::class.java).notify(1, notification(r))
                    McdTileService.refresh(this@SyncService)
                    delay(app.store.settings.syncSeconds.coerceAtLeast(15) * 1000L)
                }
            }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        job?.cancel()
        job = null
        super.onDestroy()
    }

    private fun notification(r: Pair<Int, Int>): Notification {
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(this, 1, Intent(this, SyncService::class.java).setAction(ACTION_STOP), PendingIntent.FLAG_IMMUTABLE)
        val names = McdApp.of(this).store.hosts.joinToString(", ") { h ->
            val on = McdApp.of(this).session(h.id)?.status?.value?.online
            h.name + if (on == true) " ●" else " ○"
        }
        return NotificationCompat.Builder(this, McdApp.CH_SYNC)
            .setSmallIcon(R.drawable.ic_tile)
            .setContentTitle(if (r.second == 0) "No hosts yet" else "${r.first} of ${r.second} hosts online")
            .setContentText(names.ifEmpty { "Keeping your desktops in sync" })
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(0, "Stop", stop)
            .setPriority(NotificationCompat.PRIORITY_MIN)
            .build()
    }

    companion object {
        const val ACTION_STOP = "mcd.android.STOP_SYNC"
        fun start(c: Context) = ContextCompat.startForegroundService(c, Intent(c, SyncService::class.java))
        fun stop(c: Context) { c.stopService(Intent(c, SyncService::class.java)) }
        fun set(c: Context, on: Boolean) {
            McdApp.of(c).store.setSettings { it.copy(background = on) }
            if (on) start(c) else stop(c)
            McdTileService.refresh(c)
        }
    }
}

/** Quick Settings tile: tap turns background sync on or off; it shows how many hosts are online. Long press opens the app. */
class McdTileService : TileService() {
    override fun onStartListening() {
        super.onStartListening()
        update()
        val app = McdApp.of(this)
        if (app.store.hosts.isNotEmpty()) app.scope.launch { Presence.checkAll(app); update() }
    }

    override fun onClick() {
        super.onClick()
        val app = McdApp.of(this)
        if (app.store.hosts.isEmpty()) {
            openApp()
            return
        }
        val on = !app.store.settings.background
        if (on && isLocked) {
            unlockAndRun { SyncService.set(this, true); update() }
            return
        }
        try {
            SyncService.set(this, on)
        } catch (e: Exception) {
            // Android 12+ may refuse to start a foreground service from here; open the app instead.
            openApp()
        }
        update()
    }

    private fun openApp() {
        val i = Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (Build.VERSION.SDK_INT >= 34) {
            startActivityAndCollapse(PendingIntent.getActivity(this, 0, i, PendingIntent.FLAG_IMMUTABLE))
        } else {
            @Suppress("DEPRECATION")
            startActivityAndCollapse(i)
        }
    }

    private fun update() {
        val t = qsTile ?: return
        val app = McdApp.of(this)
        val (on, total) = Presence.online.value
        val bg = app.store.settings.background
        t.state = if (bg) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
        t.label = "MCD"
        if (Build.VERSION.SDK_INT >= 29) {
            t.subtitle = when {
                app.store.hosts.isEmpty() -> "Add a host"
                total == 0 -> if (bg) "Syncing" else "Off"
                else -> "$on/$total online" + if (bg) "" else " · off"
            }
        }
        t.updateTile()
    }

    companion object {
        fun refresh(c: Context) {
            runCatching { requestListeningState(c, ComponentName(c, McdTileService::class.java)) }
        }
    }
}

/** Starts background sync again after a reboot or an app update, if it was on. */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (McdApp.of(context).store.settings.background) runCatching { SyncService.start(context) }
    }
}

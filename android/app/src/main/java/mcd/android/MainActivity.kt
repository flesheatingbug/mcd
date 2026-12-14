package mcd.android

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.Surface
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.verticalScroll
import mcd.android.desktop.DesktopScreen
import mcd.android.ui.AddDirectScreen
import mcd.android.ui.HomeScreen
import mcd.android.ui.LinkDialog
import mcd.android.ui.LinkOutcome
import mcd.android.ui.McdTheme
import mcd.android.ui.RelayHostsScreen
import mcd.android.ui.RelaySignInScreen
import mcd.android.ui.ScannerScreen
import mcd.android.ui.SettingsScreen

sealed class Screen {
    data object Home : Screen()
    data class Scan(val hint: String) : Screen()
    data class SignIn(val url: String? = null) : Screen()
    data class RelayHosts(val url: String) : Screen()
    data object AddDirect : Screen()
    data object Settings : Screen()
    data class Desktop(val hostId: String) : Screen()
}

class MainActivity : ComponentActivity() {
    private val stack = mutableStateListOf<Screen>(Screen.Home)
    private var pendingLink by mutableStateOf<String?>(null)
    private var crash by mutableStateOf<String?>(null)

    private fun go(s: Screen) { stack.add(s) }
    private fun back() { if (stack.size > 1) stack.removeAt(stack.size - 1) else finish() }
    private fun replace(s: Screen) { stack.removeAt(stack.size - 1); stack.add(s) }

    private val scanHint = "Point the camera at a QR code from your relay (Devices or Hosts page) or from another Mirror Clone Desktop app."

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        crash = CrashLog.take(this)
        handle(intent)
        setContent {
            McdTheme {
                Surface(Modifier.fillMaxSize()) {
                    Box(Modifier.fillMaxSize()) {
                        BackHandler(stack.size > 1) { back() }
                        when (val s = stack.last()) {
                            Screen.Home -> HomeScreen(
                                open = { go(Screen.Desktop(it.id)) }, scan = { go(Screen.Scan(scanHint)) }, signIn = { go(Screen.SignIn()) },
                                addDirect = { go(Screen.AddDirect) }, relayHosts = { go(Screen.RelayHosts(it)) }, settings = { go(Screen.Settings) },
                            )
                            is Screen.Scan -> ScannerScreen(s.hint, onResult = { pendingLink = it; back() }, onCancel = { back() })
                            is Screen.SignIn -> RelaySignInScreen(s.url, ::back, scan = { go(Screen.Scan(scanHint)) }, done = { replace(Screen.RelayHosts(it)) })
                            is Screen.RelayHosts -> RelayHostsScreen(s.url, ::back, scanApprove = {
                                go(Screen.Scan("Scan the QR code shown by the other device (desktop app: Add Host, From a relay, Show a QR code)."))
                            }, added = { hosts ->
                                stack.clear(); stack.add(Screen.Home)
                                hosts.singleOrNull()?.let { go(Screen.Desktop(it.id)) }
                            })
                            Screen.AddDirect -> AddDirectScreen(::back, scan = { go(Screen.Scan(scanHint)) }, added = { replace(Screen.Desktop(it.id)) })
                            Screen.Settings -> SettingsScreen(::back)
                            is Screen.Desktop -> DesktopScreen(s.hostId, ::back)
                        }
                        crash?.let { text ->
                            val clip = androidx.compose.ui.platform.LocalClipboardManager.current
                            androidx.compose.material3.AlertDialog(
                                onDismissRequest = { crash = null },
                                title = { androidx.compose.material3.Text("The app crashed last time") },
                                text = {
                                    androidx.compose.foundation.layout.Box(Modifier.heightIn(max = 420.dp)) {
                                        androidx.compose.material3.Text(text, fontSize = androidx.compose.ui.unit.TextUnit(11f, androidx.compose.ui.unit.TextUnitType.Sp),
                                            modifier = Modifier.verticalScroll(androidx.compose.foundation.rememberScrollState()))
                                    }
                                },
                                confirmButton = {
                                    androidx.compose.material3.TextButton(onClick = { clip.setText(androidx.compose.ui.text.AnnotatedString(text)); crash = null }) {
                                        androidx.compose.material3.Text("Copy and close")
                                    }
                                },
                            )
                        }
                        pendingLink?.let { text ->
                            LinkDialog(text) { out ->
                                pendingLink = null
                                when (out) {
                                    is LinkOutcome.RelayJoined -> go(Screen.RelayHosts(out.url))
                                    is LinkOutcome.HostAdded -> { stack.clear(); stack.add(Screen.Home); go(Screen.Desktop(out.host.id)) }
                                    is LinkOutcome.NeedRelay -> go(Screen.SignIn(out.url))
                                    LinkOutcome.Approved, LinkOutcome.Closed -> {}
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    fun onNewIntentForTest(i: Intent) = handle(i)

    private fun handle(i: Intent?) {
        i ?: return
        if (i.action == Intent.ACTION_VIEW && i.data?.scheme == "mcd") pendingLink = i.dataString
        if (i.getBooleanExtra("settings", false) || i.action == "android.service.quicksettings.action.QS_TILE_PREFERENCES") {
            if (stack.lastOrNull() != Screen.Settings) stack.add(Screen.Settings)
        }
        i.getStringExtra("host")?.let { id -> if (McdApp.of(this).store.host(id) != null) stack.add(Screen.Desktop(id)) }
    }
}

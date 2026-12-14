package mcd.android.ui

import android.Manifest
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Cloud
import androidx.compose.material.icons.filled.Computer
import androidx.compose.material.icons.filled.Lan
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.QrCodeScanner
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.ExtendedFloatingActionButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import mcd.android.McdApp
import mcd.android.Presence
import mcd.android.SavedHost
import mcd.android.SyncService
import mcd.android.Updater
import mcd.core.RelayApi

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HomeScreen(
    open: (SavedHost) -> Unit, scan: () -> Unit, signIn: () -> Unit, addDirect: () -> Unit,
    relayHosts: (String) -> Unit, settings: () -> Unit,
) {
    val app = McdApp.app
    val st by app.store.state.collectAsState()
    var addMenu by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf<Confirm?>(null) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(st.hosts.size) { Presence.checkAll(app) }

    Scaffold(
        topBar = {
            TopAppBar(title = { Text("Mirror Clone Desktop") }, actions = {
                IconButton(onClick = scan) { Icon(Icons.Default.QrCodeScanner, "Scan QR code") }
                IconButton(onClick = settings) { Icon(Icons.Default.Settings, "Settings") }
            })
        },
        floatingActionButton = {
            Box {
                ExtendedFloatingActionButton(onClick = { addMenu = true }, icon = { Icon(Icons.Default.Add, null) }, text = { Text("Add host") })
                DropdownMenu(addMenu, { addMenu = false }) {
                    DropdownMenuItem({ Text("Scan QR code") }, { addMenu = false; scan() }, leadingIcon = { Icon(Icons.Default.QrCodeScanner, null) })
                    DropdownMenuItem({ Text("Sign in to a relay") }, { addMenu = false; signIn() }, leadingIcon = { Icon(Icons.Default.Cloud, null) })
                    DropdownMenuItem({ Text("A host on my network") }, { addMenu = false; addDirect() }, leadingIcon = { Icon(Icons.Default.Lan, null) })
                }
            }
        },
    ) { pad ->
        LazyColumn(Modifier.padding(pad).fillMaxSize(), contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp, 8.dp, 16.dp, 96.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (st.hosts.isEmpty()) item {
                Card(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("Open your computers from this phone", fontWeight = FontWeight.SemiBold, fontSize = 18.sp)
                        Text("Each host's desktop is drawn here from its data: files, terminal, containers, services and more. " +
                            "Nothing is streamed. Scan the QR code on your relay's Devices page, or on a host's pairing page, to start.",
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        TextButton(onClick = scan) { Icon(Icons.Default.QrCodeScanner, null); Text("  Scan QR code") }
                    }
                }
            }
            items(st.hosts, key = { it.id }) { h -> HostCard(h, { open(h) }, {
                confirm = Confirm("Remove ${h.name}?", "This phone forgets the host. The host still lists it under paired devices until you remove it there.", "Remove", true) {
                    scope.launch {
                        runCatching { withContext(Dispatchers.IO) {
                            val c = app.session(h.id)!!.client
                            val me = c.get("/api/clients").getInt("you")
                            c.post("/api/clients/revoke", "id" to me)
                        } }
                        app.dropSession(h.id)
                        app.store.removeHost(h.id)
                    }
                }
            }) }
            if (st.relays.isNotEmpty()) {
                item { Text("Relays", Modifier.padding(top = 16.dp), fontWeight = FontWeight.SemiBold, color = MaterialTheme.colorScheme.primary) }
                items(st.relays, key = { it.url }) { r ->
                    var menu by remember { mutableStateOf(false) }
                    Card(Modifier.fillMaxWidth().clickable { relayHosts(r.url) }) {
                        Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.Cloud, null, tint = MaterialTheme.colorScheme.primary)
                            Column(Modifier.weight(1f).padding(horizontal = 14.dp)) {
                                Text(r.url.substringAfter("://"), fontWeight = FontWeight.SemiBold)
                                Text("Signed in as ${r.username} · tap to add hosts", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            Box {
                                IconButton(onClick = { menu = true }) { Icon(Icons.Default.MoreVert, "More") }
                                DropdownMenu(menu, { menu = false }) {
                                    DropdownMenuItem({ Text("Approve a device (scan its QR code)") }, { menu = false; scan() })
                                    DropdownMenuItem({ Text("Sign out") }, {
                                        menu = false
                                        confirm = Confirm("Sign out of ${r.url.substringAfter("://")}?", "Hosts added through it stop working until you sign in again.", "Sign out", true) {
                                            scope.launch {
                                                runCatching { withContext(Dispatchers.IO) { RelayApi(r.url, r.token).logout() } }
                                                app.store.removeRelay(r.url)
                                            }
                                        }
                                    })
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    ConfirmDialog(confirm) { confirm = null }
}

@Composable
private fun HostCard(h: SavedHost, open: () -> Unit, remove: () -> Unit) {
    val s = McdApp.app.session(h.id) ?: return
    val st by s.status.collectAsState()
    var menu by remember { mutableStateOf(false) }
    val os = st.info?.optJSONObject("os")?.optString("pretty") ?: h.osId
    Card(Modifier.fillMaxWidth().clickable(onClick = open), colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerHigh)) {
        Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Default.Computer, null, Modifier.size(36.dp), tint = MaterialTheme.colorScheme.primary)
            Column(Modifier.weight(1f).padding(horizontal = 14.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(h.name, fontWeight = FontWeight.SemiBold, fontSize = 17.sp)
                    Spacer(Modifier.size(8.dp))
                    Dot(st.online)
                }
                Text(os, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text(
                    (if (h.relayUrl != null) "via ${h.relayUrl.substringAfter("://")}" else h.address) +
                        (h.runAs?.let { " · as $it" } ?: "") + when (st.online) { false -> " · offline"; else -> "" },
                    fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            Box {
                IconButton(onClick = { menu = true }) { Icon(Icons.Default.MoreVert, "More") }
                DropdownMenu(menu, { menu = false }) {
                    DropdownMenuItem({ Text("Open") }, { menu = false; open() })
                    DropdownMenuItem({ Text("Remove") }, { menu = false; remove() })
                }
            }
        }
    }
}

// ---------------------------------------------------------------- settings
@Composable
fun SettingsScreen(back: () -> Unit) {
    val app = McdApp.app
    val ctx = LocalContext.current
    val st by app.store.state.collectAsState()
    val s = st.settings
    val upd by Updater.state.collectAsState()
    val scope = rememberCoroutineScope()
    val notif = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { }

    Page("Settings", back) { m ->
        Column(m.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            var name by remember { mutableStateOf(s.deviceName) }
            OutlinedTextField(name, { name = it; app.store.setSettings { x -> x.copy(deviceName = it.trim().ifEmpty { x.deviceName }) } },
                Modifier.fillMaxWidth(), label = { Text("This phone's name (shown on hosts and relays)") }, singleLine = true)

            Section("Background")
            Toggle("Run in the background", "Keeps checking your hosts and keeps their desktops synced. The Quick Settings tile (MCD) turns this on and off.", s.background) {
                if (it && Build.VERSION.SDK_INT >= 33) notif.launch(Manifest.permission.POST_NOTIFICATIONS)
                SyncService.set(ctx, it)
            }
            Text("Sync every ${s.syncSeconds} seconds")
            Slider(s.syncSeconds.toFloat(), { v -> app.store.setSettings { it.copy(syncSeconds = (v / 15).toInt() * 15) } }, valueRange = 15f..600f)

            Section("Desktop")
            Text("Desktop size ${s.scale} % (lower fits more of the host's desktop on the screen)")
            Slider(s.scale.toFloat(), { v -> app.store.setSettings { it.copy(scale = (v / 5).toInt() * 5) } }, valueRange = 50f..150f)
            Text("Look")
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for ((k, label) in listOf("auto" to "From the host", "gnome" to "GNOME", "plasma" to "Plasma")) {
                    androidx.compose.material3.FilterChip(s.look == k, { app.store.setSettings { it.copy(look = k) } }, { Text(label) })
                }
            }
            Text("Terminal text ${s.termFontSize} sp")
            Slider(s.termFontSize.toFloat(), { v -> app.store.setSettings { it.copy(termFontSize = v.toInt()) } }, valueRange = 8f..22f)

            Section("Updates")
            Text("Version ${mcd.android.BuildConfig.VERSION_NAME}", color = MaterialTheme.colorScheme.onSurfaceVariant)
            Toggle("Install updates automatically", "Downloads new versions from GitHub releases and checks them; Android asks you to confirm the install.", s.autoUpdate) { on ->
                app.store.setSettings { it.copy(autoUpdate = on) }
            }
            Text(when (val u = upd) {
                is Updater.State.Idle -> ""
                is Updater.State.Checking -> "Checking…"
                is Updater.State.UpToDate -> "You have the newest version."
                is Updater.State.Found -> "Version ${u.a.version} is available."
                is Updater.State.Downloading -> "Downloading ${u.a.version}: ${size(u.done)}"
                is Updater.State.Failed -> u.message
                is Updater.State.NotForDebug -> "This is a test build from GitHub Actions; it does not update itself. Install the release APK for updates."
            }, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                SmallButton("Check now") { scope.launch(Dispatchers.IO) { Updater.check(ctx) } }
                (upd as? Updater.State.Found)?.let { f -> SmallButton("Install ${f.a.version}") { scope.launch(Dispatchers.IO) { Updater.install(ctx, f.a) } } }
            }
            HorizontalDivider()
            Text("Mirror Clone Desktop draws each host's desktop on this phone from data the host sends. No screen or video is streamed. " +
                "Connections are TLS end to end with each host (its certificate is pinned); a relay only passes the encrypted bytes through.",
                fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.height(24.dp))
        }
    }
}

@Composable
private fun Section(t: String) = Text(t, fontWeight = FontWeight.SemiBold, color = MaterialTheme.colorScheme.primary, modifier = Modifier.padding(top = 8.dp))

@Composable
private fun Toggle(title: String, sub: String, on: Boolean, set: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().clickable { set(!on) }, verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f).padding(end = 12.dp)) {
            Text(title)
            Text(sub, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Switch(on, set)
    }
}

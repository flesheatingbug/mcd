package mcd.android.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.QrCodeScanner
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import mcd.android.McdApp
import mcd.android.SavedHost
import mcd.android.SavedRelay
import mcd.core.Conn
import mcd.core.Endpoint
import mcd.core.HostClient
import mcd.core.McdLink
import mcd.core.RelayApi
import mcd.core.RelayRef
import org.json.JSONObject

private fun saveHost(name: String, osId: String, ep: Endpoint): SavedHost {
    val store = McdApp.app.store
    val h = SavedHost(store.newId(), name, osId.ifEmpty { "linux" }, ep.address, ep.fingerprint, ep.token, ep.relay?.url, ep.relay?.token)
    store.addHost(h)
    return h
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun Page(title: String, back: () -> Unit, actions: @Composable () -> Unit = {}, content: @Composable (Modifier) -> Unit) {
    Scaffold(topBar = {
        TopAppBar(title = { Text(title) }, navigationIcon = { IconButton(onClick = back) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") } },
            actions = { actions() })
    }) { pad -> content(Modifier.padding(pad)) }
}

// ---------------------------------------------------------------- relay sign in
@Composable
fun RelaySignInScreen(prefill: String?, back: () -> Unit, scan: () -> Unit, done: (String) -> Unit) {
    val app = McdApp.app
    val scope = rememberCoroutineScope()
    var url by remember { mutableStateOf(prefill ?: "") }
    var byCode by remember { mutableStateOf(false) }
    var user by remember { mutableStateOf("") }
    var pw by remember { mutableStateOf("") }
    var totp by remember { mutableStateOf("") }
    var needTotp by remember { mutableStateOf(false) }
    var code by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var msg by remember { mutableStateOf<String?>(null) }

    fun go() {
        busy = true; msg = null
        val u = RelayApi.normUrl(url)
        scope.launch {
            try {
                val dev = app.store.settings.deviceName
                val r = withContext(Dispatchers.IO) {
                    if (byCode) RelayApi(u).pair(code.trim(), dev) else {
                        val t = totp.trim()
                        val rec = if ('-' in t || t.length > 8) t else ""
                        RelayApi(u).login(user.trim(), pw, dev, if (rec.isEmpty()) t else "", rec)
                    }
                }
                app.store.putRelay(SavedRelay(u, r.getString("token"), r.getJSONObject("user").optString("username")))
                done(u)
            } catch (e: RelayApi.RelayException) {
                if (e.needTotp) needTotp = true
                msg = e.nice
            } catch (e: Exception) {
                msg = e.nice
            }
            busy = false
        }
    }

    Page("Sign in to a relay", back, actions = { IconButton(onClick = scan) { Icon(Icons.Default.QrCodeScanner, "Scan QR code") } }) { m ->
        Column(m.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("The relay is the Docker container that lets this phone reach your hosts from anywhere. " +
                "Easiest: tap the QR button and scan a pairing code from the relay's Devices page.", color = MaterialTheme.colorScheme.onSurfaceVariant)
            OutlinedTextField(url, { url = it }, Modifier.fillMaxWidth(), label = { Text("Relay address") }, placeholder = { Text("https://mcd.example.com") },
                singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.clickable { byCode = false }) {
                RadioButton(!byCode, { byCode = false }); Text("My user name and password")
            }
            Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.clickable { byCode = true }) {
                RadioButton(byCode, { byCode = true }); Text("A pairing code from the Devices page")
            }
            if (byCode) {
                OutlinedTextField(code, { code = it }, Modifier.fillMaxWidth(), label = { Text("Pairing code") }, placeholder = { Text("1234-5678") }, singleLine = true)
            } else {
                OutlinedTextField(user, { user = it }, Modifier.fillMaxWidth(), label = { Text("User name") }, singleLine = true)
                OutlinedTextField(pw, { pw = it }, Modifier.fillMaxWidth(), label = { Text("Password") }, singleLine = true,
                    visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password))
                if (needTotp) OutlinedTextField(totp, { totp = it }, Modifier.fillMaxWidth(), label = { Text("Authenticator code (or a recovery code)") }, singleLine = true)
            }
            msg?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            Button(onClick = { go() }, enabled = !busy && url.isNotBlank() && (if (byCode) code.isNotBlank() else user.isNotBlank() && pw.isNotEmpty()),
                modifier = Modifier.fillMaxWidth()) { Text(if (busy) "Signing in…" else "Sign in") }
        }
    }
}

// ---------------------------------------------------------------- hosts of a relay
@Composable
fun RelayHostsScreen(relayUrl: String, back: () -> Unit, scanApprove: () -> Unit, added: (List<SavedHost>) -> Unit) {
    val app = McdApp.app
    val relay = app.store.relay(relayUrl)
    val scope = rememberCoroutineScope()
    val me = rememberLoad(relayUrl) { withContext(Dispatchers.IO) { RelayApi(relay!!.url, relay.token).me() } }
    val picked = remember { mutableStateListOf<Int>() }
    var busy by remember { mutableStateOf(false) }
    var msg by remember { mutableStateOf<String?>(null) }
    val have = app.store.hosts.filter { it.relayUrl == relay?.url }.map { it.address }.toSet()

    Page(relay?.url?.substringAfter("://") ?: "Relay", back, actions = {
        TextButton(onClick = scanApprove) { Icon(Icons.Default.QrCodeScanner, null); Text(" Approve a device") }
    }) { m ->
        if (relay == null) { Message("Not signed in to this relay.", m); return@Page }
        LoadBox(me, m.fillMaxSize()) { j ->
            val hosts = j.getJSONArray("hosts").objects()
            LaunchedEffect(hosts) { picked.clear(); picked.addAll(hosts.filter { it.optBoolean("online") && it.getString("address") !in have }.map { it.getInt("id") }) }
            Column(Modifier.fillMaxSize()) {
                Text("Signed in as ${j.getJSONObject("user").optString("username")}. Pick the hosts to add. Each one is paired end to end: " +
                    "the relay only makes a one-time code and passes the encrypted connection through.",
                    Modifier.padding(16.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (hosts.isEmpty()) Message("No hosts are shared with you on this relay yet. An administrator can give access on the Users page.")
                LazyColumn(Modifier.weight(1f)) {
                    items(hosts) { h ->
                        val id = h.getInt("id")
                        val already = h.getString("address") in have
                        Row(Modifier.fillMaxWidth().clickable(enabled = !already) { if (id in picked) picked.remove(id) else picked.add(id) }
                            .padding(horizontal = 8.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(id in picked, { if (it) picked.add(id) else picked.remove(id) }, enabled = !already)
                            Dot(h.optBoolean("online"), Modifier.padding(end = 10.dp))
                            Column {
                                Text(h.optString("name"), fontWeight = FontWeight.SemiBold)
                                Text(listOfNotNull(h.optString("os").ifEmpty { null }, if (already) "already added" else null,
                                    if (!h.optBoolean("online")) "offline" else null).joinToString(" · "),
                                    color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 13.sp)
                            }
                        }
                    }
                }
                msg?.let { Text(it, Modifier.padding(16.dp), color = MaterialTheme.colorScheme.error) }
                Button(onClick = {
                    busy = true; msg = null
                    scope.launch {
                        val out = mutableListOf<SavedHost>()
                        val errors = mutableListOf<String>()
                        for (h in hosts.filter { it.getInt("id") in picked }) {
                            try {
                                val (ep, c) = withContext(Dispatchers.IO) { RelayApi(relay.url, relay.token).addHost(h.getInt("id"), app.store.settings.deviceName) }
                                out += saveHost(h.optString("name"), h.optString("os_id").ifEmpty { c.optString("os_id") }, ep)
                            } catch (e: Exception) {
                                errors += "${h.optString("name")}: ${e.nice}"
                            }
                        }
                        busy = false
                        if (errors.isNotEmpty()) msg = errors.joinToString("\n") else added(out)
                    }
                }, enabled = !busy && picked.isNotEmpty(), modifier = Modifier.fillMaxWidth().padding(16.dp)) {
                    Text(if (busy) "Pairing…" else "Add ${picked.size} host${if (picked.size == 1) "" else "s"}")
                }
            }
        }
    }
}

// ---------------------------------------------------------------- a host on the same network
@Composable
fun AddDirectScreen(back: () -> Unit, scan: () -> Unit, added: (SavedHost) -> Unit) {
    val app = McdApp.app
    val scope = rememberCoroutineScope()
    var address by remember { mutableStateOf("") }
    var probe by remember { mutableStateOf<Pair<String, JSONObject>?>(null) }
    var code by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var msg by remember { mutableStateOf<String?>(null) }

    Page("Add a host on my network", back, actions = { IconButton(onClick = scan) { Icon(Icons.Default.QrCodeScanner, "Scan QR code") } }) { m ->
        Column(m.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("On the host, run  sudo mcd host pair  to get a one-time code and the certificate fingerprint.",
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            OutlinedTextField(address, { address = it; probe = null }, Modifier.fillMaxWidth(), label = { Text("Host address") },
                placeholder = { Text("192.168.1.20") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
            val p = probe
            if (p == null) {
                Button(onClick = {
                    busy = true; msg = null
                    scope.launch {
                        try { probe = withContext(Dispatchers.IO) { HostClient.probe(address.trim()) } } catch (e: Exception) { msg = e.nice }
                        busy = false
                    }
                }, enabled = !busy && address.isNotBlank(), modifier = Modifier.fillMaxWidth()) { Text(if (busy) "Connecting…" else "Connect") }
            } else {
                Text("${p.second.optString("hostname")} · ${p.second.optString("os")}", fontWeight = FontWeight.SemiBold)
                Text("Check that the host printed this fingerprint:", color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text(p.first, fontFamily = FontFamily.Monospace, fontSize = 13.sp)
                OutlinedTextField(code, { code = it }, Modifier.fillMaxWidth(), label = { Text("Pairing code") }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                Button(onClick = {
                    busy = true; msg = null
                    scope.launch {
                        try {
                            val ep = withContext(Dispatchers.IO) { HostClient.pair(address.trim(), p.first, code, app.store.settings.deviceName) }
                            added(saveHost(p.second.optString("hostname").ifEmpty { address }, p.second.optString("os_id"), ep))
                        } catch (e: Exception) { msg = e.nice }
                        busy = false
                    }
                }, enabled = !busy && code.isNotBlank(), modifier = Modifier.fillMaxWidth()) { Text(if (busy) "Pairing…" else "Fingerprint matches, pair") }
            }
            msg?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        }
    }
}

// ---------------------------------------------------------------- what a scanned QR code asks for
sealed class LinkOutcome {
    data class RelayJoined(val url: String) : LinkOutcome()
    data class HostAdded(val host: SavedHost) : LinkOutcome()
    data object Approved : LinkOutcome()
    data class NeedRelay(val url: String) : LinkOutcome()
    data object Closed : LinkOutcome()
}

/** Handles a scanned or opened mcd:// link in a dialog. */
@Composable
fun LinkDialog(text: String, finish: (LinkOutcome) -> Unit) {
    val app = McdApp.app
    val link = remember(text) { McdLink.parse(text) }
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var msg by remember { mutableStateOf<String?>(null) }
    var info by remember { mutableStateOf<JSONObject?>(null) }

    @Composable
    fun Shell(title: String, body: @Composable () -> Unit, yes: String?, onYes: () -> Unit, no: String = "Cancel", onNo: () -> Unit = { finish(LinkOutcome.Closed) }) {
        AlertDialog(
            onDismissRequest = { if (!busy) onNo() },
            title = { Text(title) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    body()
                    if (busy) Row(verticalAlignment = Alignment.CenterVertically) { CircularProgressIndicator(Modifier.padding(end = 12.dp)); Text("Working…") }
                    msg?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                }
            },
            confirmButton = { if (yes != null) TextButton(onClick = onYes, enabled = !busy) { Text(yes) } },
            dismissButton = { TextButton(onClick = onNo, enabled = !busy) { Text(no) } },
        )
    }

    when (link) {
        null -> Shell("Not a Mirror Clone Desktop code", { Text("This QR code is not an mcd:// link:\n${text.take(200)}") }, null, {})

        is McdLink.JoinRelay -> {
            val url = RelayApi.normUrl(link.relay)
            Shell("Join relay", { Text("Sign this phone in to $url with a one-time pairing code?") }, "Join", onYes = {
                busy = true; msg = null
                scope.launch {
                    try {
                        val r = withContext(Dispatchers.IO) { RelayApi(url).pair(link.code, app.store.settings.deviceName) }
                        app.store.putRelay(SavedRelay(url, r.getString("token"), r.getJSONObject("user").optString("username")))
                        finish(LinkOutcome.RelayJoined(url))
                    } catch (e: Exception) { msg = e.nice }
                    busy = false
                }
            })
        }

        is McdLink.PairHost -> {
            val relay = link.relay?.let { app.store.relay(RelayApi.normUrl(it)) }
            val how = when {
                relay != null -> "through the relay ${relay.url.substringAfter("://")}"
                link.relay != null -> "directly on this network (this phone is not signed in to ${link.relay}, so the host must be reachable from here)"
                else -> "directly on this network"
            }
            Shell("Pair with ${link.name}", {
                Text("Pair this phone with ${link.name} (${link.address}) $how?")
                Text("Certificate fingerprint", fontWeight = FontWeight.SemiBold)
                Text(link.fingerprint, fontFamily = FontFamily.Monospace, fontSize = 12.sp)
            }, "Pair", onYes = {
                busy = true; msg = null
                scope.launch {
                    try {
                        val r = relay?.let { RelayRef(it.url, it.token) }
                        val ep = withContext(Dispatchers.IO) {
                            val (fp, _) = HostClient.probe(link.address, r)
                            if (fp != Conn.normFingerprint(link.fingerprint)) throw IllegalStateException("The host answered with a different certificate than the QR code shows. Not pairing.")
                            HostClient.pair(link.address, fp, link.code, app.store.settings.deviceName, r)
                        }
                        val hello = runCatching { withContext(Dispatchers.IO) { HostClient(ep).get("/api/hello") } }.getOrNull()
                        finish(LinkOutcome.HostAdded(saveHost(link.name, hello?.optString("os_id") ?: "linux", ep)))
                    } catch (e: Exception) { msg = e.nice }
                    busy = false
                }
            })
        }

        is McdLink.ApproveClient -> {
            val relay = app.store.relay(RelayApi.normUrl(link.relay))
            if (relay == null) {
                Shell("Sign in to the relay first", {
                    Text("Another device wants to join ${link.relay}. This phone is not signed in to that relay, so it cannot let anyone in yet.")
                }, "Sign in", onYes = { finish(LinkOutcome.NeedRelay(RelayApi.normUrl(link.relay))) })
                return
            }
            LaunchedEffect(link) {
                try { info = withContext(Dispatchers.IO) { RelayApi(relay.url, relay.token).linkView(link.id, link.check) } } catch (e: Exception) { msg = e.nice }
            }
            fun answer(ok: Boolean) {
                busy = true; msg = null
                scope.launch {
                    try {
                        withContext(Dispatchers.IO) { RelayApi(relay.url, relay.token).linkAnswer(link.id, link.check, ok) }
                        finish(if (ok) LinkOutcome.Approved else LinkOutcome.Closed)
                    } catch (e: Exception) { msg = e.nice }
                    busy = false
                }
            }
            val i = info
            Shell("Let a device in?", {
                if (i == null && msg == null) Text("Asking the relay…")
                if (i != null) {
                    Text("\"${i.optString("device")}\"${i.optString("platform").let { if (it.isEmpty()) "" else " ($it)" }} from ${i.optString("ip")} " +
                        "wants to sign in to ${relay.url.substringAfter("://")} as ${relay.username}.")
                    Text("Check that its screen shows this code:", color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text(link.check.chunked(3).joinToString(" "), fontSize = 28.sp, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace)
                    Spacer(Modifier.height(4.dp))
                    Text("It gets its own device entry on the relay; you can remove it on the Devices page.", fontSize = 13.sp,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }, if (i != null) "Approve" else null, onYes = { answer(true) }, no = if (i != null) "Deny" else "Close",
                onNo = { if (i != null) answer(false) else finish(LinkOutcome.Closed) })
        }
    }
}

@Composable
fun SmallButton(text: String, onClick: () -> Unit) = OutlinedButton(onClick = onClick) { Text(text) }

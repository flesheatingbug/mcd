package mcd.android.desktop

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items as lazyItems
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ExitToApp
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.Apps
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Computer
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.Group
import androidx.compose.material.icons.filled.Inventory2
import androidx.compose.material.icons.filled.Memory
import androidx.compose.material.icons.filled.Power
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.SettingsApplications
import androidx.compose.material.icons.filled.ShoppingBag
import androidx.compose.material.icons.filled.Terminal
import androidx.compose.material.icons.filled.TextSnippet
import androidx.compose.material.icons.filled.ViewInAr
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import mcd.android.HostSession
import mcd.android.McdApp
import mcd.android.ui.Dot
import mcd.android.ui.Message
import mcd.android.ui.Toaster
import mcd.android.ui.date
import mcd.android.ui.strings
import mcd.android.ui.windowColors
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** A look: colours and shell layout, picked from the host's OS (like the desktop client's theme.py). */
data class Look(val shell: String, val accent: Color, val brand: Color, val wallTop: Color, val wallBottom: Color, val label: String)

private val LOOKS = mapOf(
    "debian" to Look("gnome", Color(0xFF3584E4), Color(0xFFD70751), Color(0xFF1B2238), Color(0xFF3A0F2A), "Debian"),
    "ubuntu" to Look("gnome", Color(0xFFE95420), Color(0xFFE95420), Color(0xFF2C001E), Color(0xFF77216F), "Ubuntu"),
    "arch" to Look("gnome", Color(0xFF1793D1), Color(0xFF1793D1), Color(0xFF0F1A24), Color(0xFF123A52), "Arch"),
    "fedora" to Look("gnome", Color(0xFF3C6EB4), Color(0xFF51A2DA), Color(0xFF0B1F3A), Color(0xFF294172), "Fedora"),
    "linux" to Look("gnome", Color(0xFF3584E4), Color(0xFF3584E4), Color(0xFF1E2430), Color(0xFF2B3A4D), "Linux"),
    // a taskbar along the bottom with a menu above it: Plasma's layout in Windows 11's colours
    "windows" to Look("plasma", Color(0xFF0067C0), Color(0xFF4CC2FF), Color(0xFF8FB8E6), Color(0xFF0B4FA8), "Windows"),
)

fun lookFor(info: JSONObject?, osId: String, pref: String): Look {
    val os = info?.optJSONObject("os")
    val ids = listOf(os?.optString("id") ?: osId) + (os?.optString("id_like") ?: "").split(' ')
    var l = ids.firstNotNullOfOrNull { i ->
        LOOKS[i] ?: if (i in setOf("cachyos", "endeavouros", "manjaro", "garuda")) LOOKS["arch"] else null
    } ?: LOOKS["linux"]!!
    val plasma = when (pref) { "plasma" -> true; "gnome" -> false; else -> info?.optString("desktop") == "kde" }
    if (l.label == "Windows") return l
    if (plasma) l = l.copy(shell = "plasma", accent = Color(0xFF3DAEE9), wallTop = Color(0xFF0E2A47), wallBottom = Color(0xFF1D5C8C))
    return l
}

/** One app the drawn desktop offers. */
class AppDef(
    val id: String, val title: String, val icon: ImageVector, val tint: Color,
    val available: (JSONObject?) -> Boolean = { true },
    val content: @Composable (Desk, Win) -> Unit,
)

/** An open window. Its state lives in bag, so switching windows does not lose it (an open terminal keeps running). */
class Win(val key: Int, val app: AppDef, val args: Map<String, String>) {
    var title by mutableStateOf(app.title)
    val bag = HashMap<String, Any>()
    var onClose: (() -> Unit)? = null

    @Suppress("UNCHECKED_CAST")
    fun <T> state(name: String, init: () -> T): MutableState<T> = bag.getOrPut(name) { mutableStateOf(init()) } as MutableState<T>

    @Suppress("UNCHECKED_CAST")
    fun <T : Any> keep(name: String, init: () -> T): T = bag.getOrPut(name, init) as T
}

/** What apps get from the desktop. */
class Desk(val session: HostSession, val look: Look, val toast: Toaster, val account: String?) {
    lateinit var open: (String, Map<String, String>) -> Unit
    lateinit var close: (Win) -> Unit
    val info: JSONObject? get() = session.status.value.info
    val home: String get() = info?.optString("home")?.ifEmpty { null } ?: "/"
    val offline: Boolean get() = session.status.value.online == false
}

val APPS: List<AppDef> = listOf(
    AppDef("files", "Files", Icons.Default.Folder, Color(0xFF3584E4)) { d, w -> FilesApp(d, w) },
    AppDef("terminal", "Terminal", Icons.Default.Terminal, Color(0xFF241F31)) { d, w -> TerminalApp(d, w) },
    AppDef("docker", "Containers", Icons.Default.ViewInAr, Color(0xFF2496ED), { it?.optJSONObject("features")?.optBoolean("docker") != false }) { d, w -> ContainersApp(d, w) },
    AppDef("services", "Services", Icons.Default.SettingsApplications, Color(0xFF6C7A89), { it?.optJSONObject("features")?.optBoolean("systemd") != false }) { d, w -> ServicesApp(d, w) },
    AppDef("monitor", "System Monitor", Icons.Default.Memory, Color(0xFF26A269)) { d, w -> MonitorApp(d, w) },
    AppDef("software", "Software", Icons.Default.ShoppingBag, Color(0xFFE66100), { it?.optJSONObject("features")?.let { f -> !f.isNull("packages") } != false }) { d, w -> SoftwareApp(d, w) },
    AppDef("editor", "Text Editor", Icons.Default.TextSnippet, Color(0xFF9141AC)) { d, w -> EditorApp(d, w) },
    AppDef("users", "Users & Groups", Icons.Default.Group, Color(0xFF865E3C), { it?.optJSONObject("features")?.optBoolean("users", true) != false }) { d, w -> UsersApp(d, w) },
    AppDef("settings", "Settings", Icons.Default.Settings, Color(0xFF5E5C64)) { d, w -> SettingsApp(d, w) },
    AppDef("logs", "Logs", Icons.Default.Inventory2, Color(0xFF77767B), { false }) { d, w -> TextViewerApp(d, w) },
)

/** Windows of each host survive leaving the desktop screen (and coming back) while the app runs. */
private val openDesktops = HashMap<String, androidx.compose.runtime.snapshots.SnapshotStateList<Win>>()
private var winSeq = 0

@Composable
fun DesktopScreen(hostId: String, back: () -> Unit) {
    val app = McdApp.app
    val session = remember(hostId) { app.session(hostId) }
    if (session == null) { Message("This host was removed.", Modifier.fillMaxSize()); return }
    val settings by app.store.state.collectAsState()
    val st by session.status.collectAsState()
    val host = settings.hosts.firstOrNull { it.id == hostId } ?: return
    val look = lookFor(st.info, host.osId, settings.settings.look)
    val toast = remember { Toaster() }
    val desk = remember(hostId, host.runAs, look) { Desk(session, look, toast, host.runAs) }
    val wins = remember(hostId) { openDesktops.getOrPut(hostId) { mutableStateListOf() } }
    var active by remember(hostId) { mutableStateOf(wins.lastOrNull()?.key) }
    var overview by remember(hostId) { mutableStateOf(wins.isEmpty()) }

    desk.open = { id, args ->
        val def = APPS.first { it.id == id }
        val reuse = if (args.isEmpty() && id != "terminal") wins.firstOrNull { it.app.id == id } else null
        val w = reuse ?: Win(++winSeq, def, args).also { wins.add(it) }
        active = w.key
        overview = false
    }
    desk.close = { w ->
        w.onClose?.invoke()
        wins.remove(w)
        if (active == w.key) active = wins.lastOrNull()?.key
        if (wins.isEmpty()) overview = true
    }

    LaunchedEffect(hostId, host.runAs) {
        while (true) {
            session.refresh()
            delay(settings.settings.syncSeconds.coerceAtLeast(15) * 1000L)
        }
    }
    BackHandler {
        when {
            !overview && wins.isNotEmpty() -> overview = true
            else -> back()
        }
    }

    val density = LocalDensity.current
    val scaled = Density(density.density * settings.settings.scale / 100f, density.fontScale)
    CompositionLocalProvider(LocalDensity provides scaled) {
        Box(Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(look.wallTop, look.wallBottom)))) {
            if (look.shell == "plasma") {
                PlasmaShell(desk, wins, active, overview, { active = it; overview = false }, { overview = it }, back)
            } else {
                GnomeShell(desk, wins, active, overview, { active = it; overview = false }, { overview = it }, back)
            }
            toast.text?.let { t ->
                LaunchedEffect(t) { delay(4000); if (toast.text == t) toast.text = null }
                Text(t, Modifier.align(Alignment.BottomCenter).windowInsetsPadding(WindowInsets.navigationBars).padding(bottom = 72.dp, start = 16.dp, end = 16.dp)
                    .clip(RoundedCornerShape(12.dp)).background(if (toast.bad) Color(0xFFC01C28) else Color(0xEE303030)).clickable { toast.text = null }
                    .padding(horizontal = 16.dp, vertical = 10.dp), color = Color.White)
            }
        }
    }
}

// ---------------------------------------------------------------- shared pieces
@Composable
private fun hostClock(info: JSONObject?): String {
    var now by remember { mutableStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { delay(1000); now = System.currentTimeMillis() } }
    val skew = remember(info) { info?.optDouble("time")?.takeIf { !it.isNaN() }?.let { (it * 1000).toLong() - System.currentTimeMillis() } ?: 0L }
    return SimpleDateFormat("EEE d MMM  HH:mm", Locale.getDefault()).format(Date(now + skew))
}

@Composable
private fun SystemMenu(desk: Desk, expanded: Boolean, dismiss: () -> Unit, leave: () -> Unit) {
    val app = McdApp.app
    val st by desk.session.status.collectAsState()
    val acc = st.info?.optJSONObject("account")
    val scope = rememberCoroutineScope()
    DropdownMenu(expanded, dismiss) {
        Text("${desk.session.host.name} · ${if (st.online == false) "offline" else "connected"}", Modifier.padding(horizontal = 16.dp, vertical = 8.dp),
            fontWeight = FontWeight.SemiBold)
        val allowed = acc?.optJSONArray("allowed")?.strings() ?: emptyList()
        if (allowed.size > 1 || (allowed.size == 1 && allowed[0] != acc?.optString("current"))) {
            HorizontalDivider()
            Text("Act as account", Modifier.padding(horizontal = 16.dp, vertical = 4.dp), fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            for (a in allowed) {
                DropdownMenuItem({ Text(a + if (a == acc?.optString("current")) "  ✓" else "") }, {
                    dismiss()
                    val h = desk.session.host
                    app.store.updateHost(h.copy(runAs = if (a == acc?.optString("default")) null else a))
                    app.session(h.id)
                    desk.toast.say("Now acting as $a")
                }, leadingIcon = { Icon(Icons.Default.AccountCircle, null) })
            }
        }
        HorizontalDivider()
        DropdownMenuItem({ Text("Sync now") }, { dismiss(); scope.launch { desk.session.refresh() } }, leadingIcon = { Icon(Icons.Default.Refresh, null) })
        DropdownMenuItem({ Text("Settings") }, { dismiss(); desk.open("settings", emptyMap()) }, leadingIcon = { Icon(Icons.Default.Settings, null) })
        DropdownMenuItem({ Text("Leave this desktop") }, { dismiss(); leave() }, leadingIcon = { Icon(Icons.AutoMirrored.Filled.ExitToApp, null) })
    }
}

@Composable
private fun OfflineStrip(desk: Desk) {
    val st by desk.session.status.collectAsState()
    if (st.online == false) {
        val last = desk.session.snapshot.get("/api/info")?.optDouble("time")
        Text("Offline: ${st.message.take(120)}${if (last != null && !last.isNaN()) "\nShowing the last sync from ${date(last)}." else ""}",
            Modifier.fillMaxWidth().background(Color(0xFFF6D32D)).padding(8.dp), color = Color.Black, fontSize = 12.sp)
    }
}

@Composable
private fun AppIcon(def: AppDef, size: Int = 56) {
    Box(Modifier.size(size.dp).clip(RoundedCornerShape((size / 4).dp)).background(Brush.verticalGradient(listOf(def.tint.copy(alpha = 0.85f), def.tint))),
        contentAlignment = Alignment.Center) {
        Icon(def.icon, null, Modifier.size((size * 0.55).dp), tint = Color.White)
    }
}

/** The window body: app content in the host's (light) window colours. */
@Composable
private fun WindowBody(desk: Desk, w: Win, modifier: Modifier) {
    MaterialTheme(colorScheme = windowColors(desk.look.accent)) {
        Surface(modifier, color = MaterialTheme.colorScheme.background) {
            Column(Modifier.fillMaxSize()) {
                OfflineStrip(desk)
                Box(Modifier.weight(1f).fillMaxWidth()) { androidx.compose.runtime.key(w.key, desk.account) { w.app.content(desk, w) } }
            }
        }
    }
}

// ---------------------------------------------------------------- GNOME (Debian's default desktop)
@Composable
private fun GnomeShell(desk: Desk, wins: List<Win>, active: Int?, overview: Boolean, activate: (Int) -> Unit, setOverview: (Boolean) -> Unit, leave: () -> Unit) {
    val st by desk.session.status.collectAsState()
    var sys by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize()) {
        // top bar
        Row(Modifier.fillMaxWidth().background(Color.Black).windowInsetsPadding(WindowInsets.statusBars).height(34.dp).padding(horizontal = 6.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Text("Activities", Modifier.clip(CircleShape).background(if (overview) Color.White.copy(alpha = 0.25f) else Color.Transparent)
                .clickable { setOverview(!overview) }.padding(horizontal = 12.dp, vertical = 4.dp), color = Color.White, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
            Box(Modifier.weight(1f), contentAlignment = Alignment.Center) {
                Text(hostClock(st.info), color = Color.White, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
            }
            Box {
                Row(Modifier.clip(CircleShape).clickable { sys = true }.padding(horizontal = 10.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    Dot(st.online)
                    Spacer(Modifier.width(6.dp))
                    Text(st.info?.optJSONObject("account")?.optString("current") ?: desk.session.host.name, color = Color.White, fontSize = 13.sp)
                    Spacer(Modifier.width(6.dp))
                    Icon(Icons.Default.Power, null, Modifier.size(16.dp), tint = Color.White)
                }
                SystemMenu(desk, sys, { sys = false }, leave)
            }
        }
        Box(Modifier.weight(1f).fillMaxWidth().windowInsetsPadding(WindowInsets.navigationBars).imePadding()) {
            val w = wins.firstOrNull { it.key == active }
            if (w != null) {
                Column(Modifier.fillMaxSize().padding(if (overview) 0.dp else 4.dp)) {
                    // header bar (Adwaita)
                    Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(topStart = 12.dp, topEnd = 12.dp)).background(Color(0xFFEBEBEB)).height(44.dp)
                        .padding(horizontal = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                        Spacer(Modifier.width(36.dp))
                        Text(w.title, Modifier.weight(1f), textAlign = TextAlign.Center, fontWeight = FontWeight.Bold, color = Color(0xFF2E3436),
                            maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Box(Modifier.size(28.dp).clip(CircleShape).background(Color(0xFFDADADA)).clickable { desk.close(w) }, contentAlignment = Alignment.Center) {
                            Icon(Icons.Default.Close, "Close", Modifier.size(16.dp), tint = Color(0xFF2E3436))
                        }
                    }
                    WindowBody(desk, w, Modifier.weight(1f).fillMaxWidth())
                }
            }
            if (overview || w == null) GnomeOverview(desk, wins, activate, setOverview)
        }
    }
}

@Composable
private fun GnomeOverview(desk: Desk, wins: List<Win>, activate: (Int) -> Unit, setOverview: (Boolean) -> Unit) {
    var q by remember { mutableStateOf("") }
    val info = desk.session.status.collectAsState().value.info
    val apps = APPS.filter { it.id != "logs" && it.available(info) && (q.isBlank() || it.title.contains(q, true)) }
    Column(Modifier.fillMaxSize().background(Color(0xCC141418)).clickable(enabled = wins.isNotEmpty(), indication = null,
        interactionSource = remember { androidx.compose.foundation.interaction.MutableInteractionSource() }) { setOverview(false) }.padding(12.dp),
        horizontalAlignment = Alignment.CenterHorizontally) {
        Row(Modifier.fillMaxWidth(0.9f).clip(CircleShape).background(Color.White.copy(alpha = 0.12f)).padding(horizontal = 16.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Default.Search, null, tint = Color.White.copy(alpha = 0.7f))
            Spacer(Modifier.width(8.dp))
            BasicTextField(q, { q = it }, Modifier.weight(1f), singleLine = true, textStyle = TextStyle(color = Color.White, fontSize = 16.sp),
                cursorBrush = SolidColor(Color.White), decorationBox = { inner -> if (q.isEmpty()) Text("Type to search", color = Color.White.copy(alpha = 0.5f)); inner() })
        }
        if (wins.isNotEmpty()) {
            Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()).padding(vertical = 14.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                for (w in wins) {
                    Column(Modifier.width(130.dp).clip(RoundedCornerShape(12.dp)).background(Color(0xFFFAFAFA)).clickable { activate(w.key) }) {
                        Row(Modifier.fillMaxWidth().background(Color(0xFFEBEBEB)).padding(6.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text(w.title, Modifier.weight(1f), fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, color = Color(0xFF2E3436))
                            Icon(Icons.Default.Close, "Close", Modifier.size(16.dp).clickable { desk.close(w) }, tint = Color(0xFF2E3436))
                        }
                        Box(Modifier.fillMaxWidth().height(70.dp), contentAlignment = Alignment.Center) { AppIcon(w.app, 40) }
                    }
                }
            }
        } else Spacer(Modifier.height(20.dp))
        LazyVerticalGrid(GridCells.Adaptive(96.dp), Modifier.weight(1f).fillMaxWidth()) {
            items(apps, key = { it.id }) { a ->
                Column(Modifier.clip(RoundedCornerShape(16.dp)).clickable { desk.open(a.id, emptyMap()) }.padding(10.dp),
                    horizontalAlignment = Alignment.CenterHorizontally) {
                    AppIcon(a)
                    Text(a.title, color = Color.White, fontSize = 12.sp, textAlign = TextAlign.Center, maxLines = 2, modifier = Modifier.padding(top = 6.dp))
                }
            }
        }
        // dash
        Row(Modifier.clip(RoundedCornerShape(22.dp)).background(Color.White.copy(alpha = 0.10f)).padding(8.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            for (a in APPS.filter { it.id in setOf("files", "terminal", "docker", "monitor") && it.available(info) }) {
                Box(Modifier.clip(RoundedCornerShape(12.dp)).clickable { desk.open(a.id, emptyMap()) }.padding(4.dp)) {
                    AppIcon(a, 44)
                    if (wins.any { it.app.id == a.id }) Box(Modifier.align(Alignment.BottomCenter).size(5.dp).background(Color.White, CircleShape))
                }
            }
            Box(Modifier.clip(RoundedCornerShape(12.dp)).clickable { setOverview(true) }.padding(4.dp).size(44.dp), contentAlignment = Alignment.Center) {
                Icon(Icons.Default.Apps, "Show apps", tint = Color.White)
            }
        }
    }
}

// ---------------------------------------------------------------- KDE Plasma
@Composable
private fun PlasmaShell(desk: Desk, wins: List<Win>, active: Int?, launcher: Boolean, activate: (Int) -> Unit, setLauncher: (Boolean) -> Unit, leave: () -> Unit) {
    val st by desk.session.status.collectAsState()
    var sys by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.statusBars)) {
        BoxWithConstraints(Modifier.weight(1f).fillMaxWidth().imePadding()) {
            val w = wins.firstOrNull { it.key == active }
            if (w != null) {
                Column(Modifier.fillMaxSize()) {
                    // Breeze title bar
                    Row(Modifier.fillMaxWidth().background(Color(0xFFDEE0E2)).height(36.dp).padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                        Icon(w.app.icon, null, Modifier.size(18.dp), tint = w.app.tint)
                        Text(w.title, Modifier.weight(1f).padding(start = 8.dp), color = Color(0xFF232629), fontSize = 14.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Box(Modifier.size(24.dp).clip(CircleShape).clickable { desk.close(w) }, contentAlignment = Alignment.Center) {
                            Icon(Icons.Default.Close, "Close", Modifier.size(16.dp), tint = Color(0xFF232629))
                        }
                    }
                    WindowBody(desk, w, Modifier.weight(1f).fillMaxWidth())
                }
            } else {
                Column(Modifier.align(Alignment.Center), horizontalAlignment = Alignment.CenterHorizontally) {
                    Icon(Icons.Default.Computer, null, Modifier.size(64.dp), tint = Color.White.copy(alpha = 0.7f))
                    Text(desk.session.host.name, color = Color.White, fontSize = 20.sp)
                    Text(st.info?.optJSONObject("os")?.optString("pretty") ?: "", color = Color.White.copy(alpha = 0.7f))
                }
            }
            if (launcher) {
                Box(Modifier.fillMaxSize().clickable(indication = null, interactionSource = remember { androidx.compose.foundation.interaction.MutableInteractionSource() }) { setLauncher(false) })
                Kickoff(desk, Modifier.align(Alignment.BottomStart).fillMaxWidth(0.92f).fillMaxHeight(0.75f)) { setLauncher(false) }
            }
        }
        // panel
        Row(Modifier.fillMaxWidth().background(Color(0xF0202326)).windowInsetsPadding(WindowInsets.navigationBars).height(44.dp).padding(horizontal = 4.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(40.dp).clip(RoundedCornerShape(6.dp)).background(if (launcher) Color.White.copy(alpha = 0.15f) else Color.Transparent)
                .clickable { setLauncher(!launcher) }, contentAlignment = Alignment.Center) {
                Icon(Icons.Default.Apps, "Application launcher", tint = Color(0xFF3DAEE9))
            }
            Row(Modifier.weight(1f).horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(2.dp)) {
                for (w in wins) {
                    val on = w.key == active && !launcher
                    Column(Modifier.clip(RoundedCornerShape(4.dp)).background(if (on) Color.White.copy(alpha = 0.12f) else Color.Transparent)
                        .clickable { activate(w.key) }.padding(horizontal = 8.dp, vertical = 4.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                        Icon(w.app.icon, w.title, Modifier.size(22.dp), tint = Color.White)
                        Box(Modifier.padding(top = 3.dp).width(18.dp).height(2.dp).background(if (on) Color(0xFF3DAEE9) else Color.White.copy(alpha = 0.4f)))
                    }
                }
            }
            Box {
                Row(Modifier.clip(RoundedCornerShape(4.dp)).clickable { sys = true }.padding(horizontal = 8.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                    Dot(st.online)
                    Spacer(Modifier.width(8.dp))
                    Text(hostClock(st.info).substringAfterLast("  "), color = Color.White, fontSize = 13.sp)
                }
                SystemMenu(desk, sys, { sys = false }, leave)
            }
        }
    }
}

@Composable
private fun Kickoff(desk: Desk, modifier: Modifier, dismiss: () -> Unit) {
    var q by remember { mutableStateOf("") }
    val info = desk.session.status.collectAsState().value.info
    val apps = APPS.filter { it.id != "logs" && it.available(info) && (q.isBlank() || it.title.contains(q, true)) }
    Column(modifier.padding(6.dp).clip(RoundedCornerShape(8.dp)).background(Color(0xF52A2E32)).padding(10.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Default.AccountCircle, null, Modifier.size(32.dp), tint = Color.White)
            Text(info?.optJSONObject("account")?.optString("current") ?: "", Modifier.padding(start = 8.dp).weight(1f), color = Color.White)
            Text(desk.session.host.name, color = Color.White.copy(alpha = 0.6f), fontSize = 12.sp)
        }
        Row(Modifier.fillMaxWidth().padding(vertical = 8.dp).clip(RoundedCornerShape(4.dp)).background(Color(0xFF1B1E20)).padding(8.dp)) {
            Icon(Icons.Default.Search, null, tint = Color.White.copy(alpha = 0.6f))
            BasicTextField(q, { q = it }, Modifier.weight(1f).padding(start = 8.dp), singleLine = true, textStyle = TextStyle(color = Color.White, fontSize = 15.sp),
                cursorBrush = SolidColor(Color.White), decorationBox = { inner -> if (q.isEmpty()) Text("Search…", color = Color.White.copy(alpha = 0.4f)); inner() })
        }
        androidx.compose.foundation.lazy.LazyColumn(Modifier.weight(1f)) {
            lazyItems(apps, key = { it.id }) { a ->
                Row(Modifier.fillMaxWidth().clip(RoundedCornerShape(4.dp)).clickable { dismiss(); desk.open(a.id, emptyMap()) }.padding(8.dp),
                    verticalAlignment = Alignment.CenterVertically) {
                    Icon(a.icon, null, Modifier.size(28.dp), tint = a.tint.copy(alpha = 1f).let { if (it == Color(0xFF241F31)) Color.White else it })
                    Text(a.title, Modifier.padding(start = 12.dp), color = Color.White)
                }
            }
        }
    }
}

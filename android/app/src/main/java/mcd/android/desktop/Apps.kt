package mcd.android.desktop

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Apps
import androidx.compose.material.icons.filled.FolderOpen
import androidx.compose.material.icons.filled.Inventory2
import androidx.compose.material.icons.filled.Memory
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Save
import androidx.compose.material.icons.filled.SettingsApplications
import androidx.compose.material.icons.filled.SystemUpdateAlt
import androidx.compose.material.icons.filled.ViewInAr
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import mcd.android.ui.Confirm
import mcd.android.ui.ConfirmDialog
import mcd.android.ui.KeyValue
import mcd.android.ui.LoadBox
import mcd.android.ui.Message
import mcd.android.ui.duration
import mcd.android.ui.nice
import mcd.android.ui.objects
import mcd.android.ui.rememberLoad
import mcd.android.ui.size
import mcd.android.ui.strings
import org.json.JSONObject

private val GREEN = Color(0xFF26A269)
private val RED = Color(0xFFC01C28)
private val GREY = Color(0xFF77767B)
private val ORANGE = Color(0xFFE66100)

@Composable
private fun SearchField(q: String, set: (String) -> Unit, hint: String) {
    OutlinedTextField(q, set, Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = 4.dp), singleLine = true, placeholder = { Text(hint) })
}

/** A list of actions for one item, shown as a dialog. */
class Actions(val title: String, val sub: String, val items: List<Pair<String, () -> Unit>>)

@Composable
private fun ActionsDialog(a: Actions?, dismiss: () -> Unit) {
    if (a == null) return
    AlertDialog(onDismissRequest = dismiss, confirmButton = { TextButton(onClick = dismiss) { Text("Close") } },
        title = { Text(a.title) }, text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                if (a.sub.isNotEmpty()) Text(a.sub, fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                for ((label, f) in a.items) TextButton(onClick = { dismiss(); f() }) { Text(label) }
            }
        })
}

// ---------------------------------------------------------------- text viewer (logs, journal, status, inspect)
@Composable
fun TextViewerApp(desk: Desk, win: Win) {
    val kind = win.args["kind"] ?: ""
    val id = win.args["id"] ?: ""
    win.title = win.args["title"] ?: "Logs"
    val text = rememberLoad(kind, id, desk.account) {
        when (kind) {
            "docker-logs" -> desk.session.get("/api/docker/logs", mapOf("id" to id, "tail" to 500), cache = false).optString("text")
            "docker-inspect" -> desk.session.get("/api/docker/inspect", mapOf("id" to id), cache = false).toString(2)
            "journal" -> desk.session.get("/api/services/journal", mapOf("name" to id, "lines" to 500), cache = false).optString("text")
            "status" -> desk.session.get("/api/services/status", mapOf("name" to id), cache = false).optString("text")
            else -> ""
        }
    }
    Column(Modifier.fillMaxSize()) {
        Toolbar { Tool(Icons.Default.Refresh, "Reload") { text.reload() }; Text(id, Modifier.padding(start = 8.dp), fontSize = 13.sp) }
        LoadBox(text, Modifier.weight(1f)) { TextBlock(it.ifEmpty { "(nothing)" }) }
    }
}

// ---------------------------------------------------------------- containers
@Composable
fun ContainersApp(desk: Desk, win: Win) {
    val scope = rememberScope()
    var tab by win.state("tab") { "containers" }
    var act by remember { mutableStateOf<Actions?>(null) }
    var confirm by remember { mutableStateOf<Confirm?>(null) }
    val cs = rememberLoad(desk.account) { desk.session.get("/api/docker/containers") }
    val imgs = rememberLoad(desk.account, tab) { if (tab == "images") desk.session.get("/api/docker/images") else JSONObject() }
    LaunchedEffect(Unit) { while (true) { delay(10000); if (!desk.offline) cs.reload() } }

    fun containerActions(c: JSONObject) {
        val id = c.getString("id")
        val running = c.optString("state") == "running"
        val paused = c.optString("state") == "paused"
        fun doIt(a: String) { scope.act(desk, "${c.optString("name")}: $a", after = { cs.reload() }) { desk.session.post("/api/docker/action", "id" to id, "action" to a) } }
        val items = mutableListOf<Pair<String, () -> Unit>>()
        if (!running && !paused) items += "Start" to { doIt("start") }
        if (running) { items += "Stop" to { doIt("stop") }; items += "Restart" to { doIt("restart") }; items += "Pause" to { doIt("pause") } }
        if (paused) items += "Unpause" to { doIt("unpause") }
        items += "Logs" to { desk.open("logs", mapOf("kind" to "docker-logs", "id" to id, "title" to "Logs: ${c.optString("name")}")) }
        items += "Inspect" to { desk.open("logs", mapOf("kind" to "docker-inspect", "id" to id, "title" to "Inspect: ${c.optString("name")}")) }
        if (running) items += "Shell" to {
            desk.open("terminal", mapOf("cmd" to (if (desk.look.label == "Windows") "" else "exec ") + "docker exec -it $id sh -c 'command -v bash >/dev/null && exec bash || exec sh'\r"))
        }
        items += "Remove…" to { confirm = Confirm("Remove ${c.optString("name")}?", "The container is removed (forced if it is running). Its image stays.", "Remove", true) { doIt("remove") } }
        act = Actions(c.optString("name"), "${c.optString("image")}\n${c.optString("status")}" +
            (c.optJSONArray("ports")?.strings()?.takeIf { it.isNotEmpty() }?.joinToString(", ", "\nPorts: ") ?: ""), items)
    }

    Column(Modifier.fillMaxSize()) {
        Toolbar {
            Tool(Icons.Default.Refresh, "Reload") { cs.reload(); imgs.reload() }
            Chips(listOf("containers" to "Containers", "images" to "Images"), tab) { tab = it }
        }
        if (tab == "containers") LoadBox(cs, Modifier.weight(1f)) { j ->
            val all = j.optJSONArray("containers")?.objects() ?: emptyList()
            if (all.isEmpty()) Message("No containers on this host.", Modifier.fillMaxSize())
            val groups = all.groupBy { it.optString("project").takeIf { p -> p.isNotEmpty() && p != "null" } ?: "" }.toSortedMap(compareBy<String> { if (it.isEmpty()) "\uFFFF" else it })
            LazyColumn(Modifier.fillMaxSize()) {
                for ((proj, list) in groups) {
                    item(key = "h$proj") { Header(if (proj.isEmpty()) "Other containers" else "$proj (compose)") }
                    items(list, key = { it.getString("id") }) { c ->
                        val stt = c.optString("state")
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Box(Modifier.weight(1f)) {
                                ListRow(c.optString("name"), "${c.optString("image")} · ${c.optString("status")}", Icons.Default.ViewInAr,
                                    if (stt == "running") GREEN else GREY, onClick = { containerActions(c) })
                            }
                            Badge(stt, when (stt) { "running" -> GREEN; "exited", "dead" -> RED; else -> ORANGE })
                            Spacer(Modifier.width(12.dp))
                        }
                    }
                }
            }
        } else LoadBox(imgs, Modifier.weight(1f)) { j ->
            val all = j.optJSONArray("images")?.objects() ?: emptyList()
            LazyColumn(Modifier.fillMaxSize()) {
                items(all, key = { it.getString("id") }) { i ->
                    ListRow(i.optJSONArray("tags")?.strings()?.joinToString(", ") ?: i.getString("id"), "${i.getString("id")} · ${size(i.optLong("size"))}",
                        Icons.Default.Inventory2, onClick = {
                            confirm = Confirm("Remove image?", i.optJSONArray("tags")?.strings()?.joinToString(", ") ?: "", "Remove", true) {
                                scope.act(desk, "Image removed", after = { imgs.reload() }) { desk.session.post("/api/docker/image/remove", "id" to i.getString("id")) }
                            }
                        })
                }
            }
        }
    }
    ActionsDialog(act) { act = null }
    ConfirmDialog(confirm) { confirm = null }
}

// ---------------------------------------------------------------- services
@Composable
fun ServicesApp(desk: Desk, win: Win) {
    val scope = rememberScope()
    var filter by win.state("filter") { "running" }
    var q by win.state("q") { "" }
    var act by remember { mutableStateOf<Actions?>(null) }
    val list = rememberLoad(desk.account) { desk.session.get("/api/services") }
    Column(Modifier.fillMaxSize()) {
        Toolbar {
            Tool(Icons.Default.Refresh, "Reload") { list.reload() }
            Chips(listOf("running" to "Running", "failed" to "Failed", "all" to "All"), filter) { filter = it }
        }
        SearchField(q, { q = it }, "Search services")
        LoadBox(list, Modifier.weight(1f)) { j ->
            val all = (j.optJSONArray("services")?.objects() ?: emptyList()).filter {
                (filter == "all" || (filter == "running" && it.optString("active") == "active") || (filter == "failed" && it.optString("active") == "failed")) &&
                    (q.isBlank() || it.optString("name").contains(q, true) || it.optString("description").contains(q, true))
            }
            LazyColumn(Modifier.fillMaxSize()) {
                items(all, key = { it.getString("name") }) { s ->
                    val active = s.optString("active")
                    val name = s.getString("name")
                    ListRow(name.removeSuffix(".service"), s.optString("description"), Icons.Default.SettingsApplications,
                        when (active) { "active" -> GREEN; "failed" -> RED; else -> GREY }, trailing = "${s.optString("sub")}${s.optString("enabled").let { if (it.isEmpty()) "" else "\n$it" }}",
                        onClick = {
                            fun doIt(a: String) { scope.act(desk, "$name: $a", after = { list.reload() }) { desk.session.post("/api/services/action", "name" to name, "action" to a) } }
                            act = Actions(name, "${s.optString("description")}\n$active (${s.optString("sub")}), ${s.optString("enabled").ifEmpty { "static" }}", listOf(
                                "Status" to { desk.open("logs", mapOf("kind" to "status", "id" to name, "title" to "Status: $name")) },
                                "Journal" to { desk.open("logs", mapOf("kind" to "journal", "id" to name, "title" to "Journal: $name")) },
                                "Start" to { doIt("start") }, "Stop" to { doIt("stop") }, "Restart" to { doIt("restart") }, "Reload" to { doIt("reload") },
                                "Enable at boot" to { doIt("enable") }, "Disable at boot" to { doIt("disable") },
                            ))
                        })
                }
            }
        }
    }
    ActionsDialog(act) { act = null }
}

// ---------------------------------------------------------------- system monitor
@Composable
fun MonitorApp(desk: Desk, win: Win) {
    val scope = rememberScope()
    var tab by win.state("tab") { "processes" }
    var sort by win.state("sort") { "cpu" }
    var q by win.state("q") { "" }
    var act by remember { mutableStateOf<Actions?>(null) }
    val cpuHist = win.keep("cpu") { mutableStateListOf<Float>() }
    val memHist = win.keep("mem") { mutableStateListOf<Float>() }
    var data by remember { mutableStateOf<JSONObject?>(null) }
    var err by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(desk.account) {
        while (true) {
            try {
                val j = desk.session.get("/api/processes", cache = false)
                data = j; err = null
                val cores = j.optJSONObject("cpu")?.optInt("cores")?.coerceAtLeast(1) ?: 1
                val load = (j.optJSONObject("cpu")?.optJSONArray("load")?.optDouble(0) ?: 0.0).toFloat()
                cpuHist.add((load / cores).coerceIn(0f, 1f))
                val m = j.optJSONObject("memory")
                if (m != null) memHist.add(1f - m.optLong("available").toFloat() / m.optLong("total").coerceAtLeast(1))
                while (cpuHist.size > 60) cpuHist.removeAt(0)
                while (memHist.size > 60) memHist.removeAt(0)
            } catch (e: Exception) { err = e.nice }
            delay(3000)
        }
    }
    Column(Modifier.fillMaxSize()) {
        Toolbar { Chips(listOf("processes" to "Processes", "resources" to "Resources", "fs" to "File Systems"), tab) { tab = it } }
        val d = data
        if (d == null) { Message(err ?: "Loading…", Modifier.fillMaxSize()); return@Column }
        when (tab) {
            "processes" -> {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.weight(1f)) { SearchField(q, { q = it }, "Search processes") }
                    Chips(listOf("cpu" to "CPU", "rss" to "Memory", "name" to "Name"), sort) { sort = it }
                }
                val procs = (d.optJSONArray("processes")?.objects() ?: emptyList())
                    .filter { q.isBlank() || it.optString("name").contains(q, true) || it.optString("cmd").contains(q, true) || it.optString("user").contains(q, true) }
                    .let { l -> when (sort) { "rss" -> l.sortedByDescending { it.optLong("rss") }; "name" -> l.sortedBy { it.optString("name").lowercase() }; else -> l.sortedByDescending { it.optDouble("cpu") } } }
                LazyColumn(Modifier.fillMaxSize()) {
                    items(procs, key = { it.getInt("pid") }) { p ->
                        ListRow(p.optString("name"), "${p.getInt("pid")} · ${p.optString("user")} · ${p.optString("cmd").take(120)}", Icons.Default.Memory,
                            trailing = "%.1f %%\n%s".format(p.optDouble("cpu"), size(p.optLong("rss"))), onClick = {
                                fun sig(s: String) { scope.act(desk, "Sent $s to ${p.getInt("pid")}") { desk.session.post("/api/processes/signal", "pid" to p.getInt("pid"), "signal" to s) } }
                                act = Actions("${p.optString("name")} (${p.getInt("pid")})", p.optString("cmd"), listOf(
                                    "End (TERM)" to { sig("term") }, "Kill" to { sig("kill") }, "Stop" to { sig("stop") }, "Continue" to { sig("cont") }, "Hang up (HUP)" to { sig("hup") }))
                            })
                    }
                }
            }
            "resources" -> Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                val cpu = d.optJSONObject("cpu")
                val mem = d.optJSONObject("memory")
                Text("CPU: ${cpu?.optString("model")} (${cpu?.optInt("cores")} cores)", fontWeight = FontWeight.SemiBold)
                Text("Load ${cpu?.optJSONArray("load")?.let { (0 until it.length()).joinToString("  ") { i -> "%.2f".format(it.optDouble(i)) } }}", fontSize = 13.sp)
                Graph(cpuHist, Color(0xFF3584E4))
                if (mem != null) {
                    val used = mem.optLong("total") - mem.optLong("available")
                    Text("Memory: ${size(used)} of ${size(mem.optLong("total"))}", fontWeight = FontWeight.SemiBold)
                    Graph(memHist, Color(0xFF9141AC))
                    val swap = mem.optLong("swap_total")
                    if (swap > 0) {
                        Text("Swap: ${size(swap - mem.optLong("swap_free"))} of ${size(swap)}")
                        LinearProgressIndicator({ (swap - mem.optLong("swap_free")).toFloat() / swap }, Modifier.fillMaxWidth())
                    }
                }
            }
            else -> {
                val disks = desk.info?.optJSONArray("disks")?.objects() ?: emptyList()
                LazyColumn(Modifier.fillMaxSize().padding(8.dp)) {
                    items(disks) { k ->
                        val total = k.optLong("total").coerceAtLeast(1)
                        val used = total - k.optLong("free")
                        Column(Modifier.padding(8.dp)) {
                            Text("${k.optString("mount")}  (${k.optString("device")}, ${k.optString("fs")})", fontWeight = FontWeight.SemiBold)
                            LinearProgressIndicator({ used.toFloat() / total }, Modifier.fillMaxWidth().padding(vertical = 4.dp),
                                color = if (used.toFloat() / total > 0.9f) RED else MaterialTheme.colorScheme.primary)
                            Text("${size(used)} used of ${size(total)} · ${size(k.optLong("free"))} free", fontSize = 13.sp)
                        }
                    }
                }
            }
        }
    }
    ActionsDialog(act) { act = null }
}

@Composable
private fun Graph(values: List<Float>, color: Color) {
    Canvas(Modifier.fillMaxWidth().height(110.dp).background(Color(0xFFF2F2F2))) {
        for (i in 1..3) drawLine(Color(0xFFDEDDDA), Offset(0f, size.height * i / 4), Offset(size.width, size.height * i / 4))
        if (values.size < 2) return@Canvas
        val step = size.width / 59f
        val start = size.width - step * (values.size - 1)
        val p = Path()
        values.forEachIndexed { i, v ->
            val x = start + i * step
            val y = size.height * (1f - v)
            if (i == 0) p.moveTo(x, y) else p.lineTo(x, y)
        }
        drawPath(p, color, style = Stroke(width = 3f))
        val fill = Path().apply { addPath(p); lineTo(size.width, size.height); lineTo(start, size.height); close() }
        drawPath(fill, color.copy(alpha = 0.15f))
    }
}

// ---------------------------------------------------------------- software
@Composable
fun SoftwareApp(desk: Desk, win: Win) {
    val scope = rememberScope()
    var tab by win.state("tab") { "updates" }
    var q by win.state("q") { "" }
    var search by win.state("search") { "" }
    var job by win.state<JSONObject?>("job") { null }
    var confirm by remember { mutableStateOf<Confirm?>(null) }
    val installed = rememberLoad(desk.account, tab == "installed") { if (tab == "installed") desk.session.get("/api/packages/installed") else JSONObject() }
    val updates = rememberLoad(desk.account, tab == "updates") { if (tab == "updates") desk.session.get("/api/packages/upgradable") else JSONObject() }
    val found = rememberLoad(desk.account, search) { if (search.isNotBlank()) desk.session.get("/api/packages/search", mapOf("q" to search), cache = false) else JSONObject() }

    fun run(action: String, names: List<String> = emptyList()) {
        scope.act(desk) {
            job = desk.session.io { c ->
                c.post("/api/packages/action", JSONObject().put("action", action).put("names", org.json.JSONArray(names)))
            }
        }
    }

    Column(Modifier.fillMaxSize()) {
        Toolbar {
            Chips(listOf("updates" to "Updates", "installed" to "Installed", "search" to "Find"), tab) { tab = it }
            Tool(Icons.Default.Refresh, "Reload") { installed.reload(); updates.reload() }
        }
        when (tab) {
            "updates" -> LoadBox(updates, Modifier.weight(1f)) { j ->
                val pk = j.optJSONArray("packages")?.objects() ?: emptyList()
                Column(Modifier.fillMaxSize()) {
                    Row(Modifier.padding(10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = { run("refresh") }) { Text("Check for updates") }
                        if (pk.isNotEmpty()) Button(onClick = { confirm = Confirm("Update ${pk.size} packages?", "Runs the package manager's full upgrade on the host.", "Update all") { run("upgrade") } }) { Text("Update all") }
                    }
                    if (pk.isEmpty()) Message("Everything is up to date. (Check for updates refreshes the package lists first.)")
                    LazyColumn {
                        items(pk, key = { it.getString("name") }) { p -> ListRow(p.getString("name"), "${p.optString("old")} → ${p.optString("new")}", Icons.Default.SystemUpdateAlt) }
                    }
                }
            }
            "installed" -> {
                SearchField(q, { q = it }, "Filter installed packages")
                LoadBox(installed, Modifier.weight(1f)) { j ->
                    val pk = (j.optJSONArray("packages")?.objects() ?: emptyList()).filter { q.isBlank() || it.optString("name").contains(q, true) || it.optString("summary").contains(q, true) }
                    LazyColumn(Modifier.fillMaxSize()) {
                        items(pk.take(1500), key = { it.optString("name") + it.optString("version") }) { p ->
                            ListRow(p.optString("name"), p.optString("summary"), Icons.Default.Apps, trailing = p.optString("version").take(18), onClick = {
                                confirm = Confirm("Remove ${p.optString("name")}?", "Other packages that need it may be removed too.", "Remove", true) { run("remove", listOf(p.optString("name"))) }
                            })
                        }
                    }
                }
            }
            else -> {
                var typed by remember { mutableStateOf(search) }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Box(Modifier.weight(1f)) { SearchField(typed, { typed = it }, "Search for software") }
                    TextButton(onClick = { search = typed.trim() }) { Text("Search") }
                }
                LoadBox(found, Modifier.weight(1f)) { j ->
                    val pk = j.optJSONArray("packages")?.objects() ?: emptyList()
                    LazyColumn(Modifier.fillMaxSize()) {
                        items(pk, key = { it.getString("name") }) { p ->
                            ListRow(p.getString("name"), p.optString("summary"), Icons.Default.Add, onClick = {
                                confirm = Confirm("Install ${p.getString("name")}?", p.optString("summary"), "Install") { run("install", listOf(p.getString("name"))) }
                            })
                        }
                    }
                }
            }
        }
    }
    ConfirmDialog(confirm) { confirm = null }
    job?.let { j -> JobDialog(desk, j) { job = null; updates.reload(); installed.reload() } }
}

/** Follows a package job's output until it ends. */
@Composable
private fun JobDialog(desk: Desk, start: JSONObject, close: () -> Unit) {
    var text by remember(start) { mutableStateOf(start.optString("text")) }
    var lines by remember(start) { mutableStateOf(start.optInt("lines")) }
    var done by remember(start) { mutableStateOf(start.optBoolean("done")) }
    var code by remember(start) { mutableStateOf<Int?>(null) }
    LaunchedEffect(start) {
        while (!done) {
            delay(1000)
            try {
                val j = desk.session.get("/api/jobs/${start.getInt("id")}", mapOf("since" to lines), cache = false)
                text += j.optString("text")
                lines = j.optInt("lines", lines)
                done = j.optBoolean("done")
                if (done) code = j.optInt("code")
            } catch (e: Exception) { text += "\n[${e.nice}]\n" }
        }
    }
    AlertDialog(onDismissRequest = { if (done) close() }, title = { Text(start.optString("title")) },
        text = {
            Column {
                if (!done) LinearProgressIndicator(Modifier.fillMaxWidth())
                else Text(if (code == 0) "Done." else "Finished with exit code $code.", color = if (code == 0) GREEN else RED)
                Box(Modifier.heightIn(max = 360.dp).padding(top = 8.dp)) { TextBlock(text.takeLast(60000)) }
            }
        },
        confirmButton = { TextButton(onClick = close) { Text(if (done) "Close" else "Hide") } })
}

// ---------------------------------------------------------------- text editor
@Composable
fun EditorApp(desk: Desk, win: Win) {
    val scope = rememberScope()
    var path by win.state("path") { win.args["path"] ?: "" }
    var text by win.state("text") { "" }
    var loadedFor by win.state("loaded") { "" }
    var dirty by win.state("dirty") { false }
    var ask by remember { mutableStateOf<Ask?>(null) }
    var err by remember { mutableStateOf<String?>(null) }
    win.title = (if (dirty) "• " else "") + (path.substringAfterLast('/').ifEmpty { "Text Editor" })
    LaunchedEffect(path, desk.account) {
        if (path.isNotEmpty() && loadedFor != path) {
            try {
                text = String(desk.session.io { it.readBytes(path) }, Charsets.UTF_8)
                loadedFor = path; dirty = false; err = null
            } catch (e: Exception) { err = e.nice }
        }
    }
    Column(Modifier.fillMaxSize()) {
        Toolbar {
            Tool(Icons.Default.FolderOpen, "Open") { ask = Ask("Open a file on the host", "Path", path.ifEmpty { desk.home + "/" }, "Open") { path = it.trim(); loadedFor = "" } }
            Tool(Icons.Default.Save, "Save", enabled = path.isNotEmpty() && !desk.offline) {
                scope.act(desk, "Saved on the host") { desk.session.io { it.writeBytes(path, text.toByteArray()) }; dirty = false }
            }
            Text(path, Modifier.padding(start = 6.dp), fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        err?.let { Text(it, Modifier.padding(10.dp), color = RED) }
        if (path.isEmpty()) Message("Open a file from Files, or tap the folder button and type its path.", Modifier.fillMaxSize())
        else BasicTextField(text, { text = it; dirty = true }, Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(10.dp),
            textStyle = TextStyle(fontFamily = FontFamily.Monospace, fontSize = 13.sp, color = Color(0xFF2E3436)))
    }
    AskDialog(ask) { ask = null }
}

// ---------------------------------------------------------------- users and groups
@Composable
fun UsersApp(desk: Desk, win: Win) {
    val scope = rememberScope()
    var act by remember { mutableStateOf<Actions?>(null) }
    var ask by remember { mutableStateOf<Ask?>(null) }
    var confirm by remember { mutableStateOf<Confirm?>(null) }
    var adding by remember { mutableStateOf(false) }
    val list = rememberLoad(desk.account) { desk.session.get("/api/users") }
    Column(Modifier.fillMaxSize()) {
        Toolbar {
            Tool(Icons.Default.Refresh, "Reload") { list.reload() }
            Tool(Icons.Default.Add, "Add account", enabled = list.value.value?.optBoolean("admin") == true) { adding = true }
        }
        LoadBox(list, Modifier.weight(1f)) { j ->
            val admin = j.optBoolean("admin")
            if (!admin) Text("You are ${j.optString("you")}, not an administrator: you can only change your own password. Switch account in the top bar.",
                Modifier.padding(12.dp), fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
            LazyColumn(Modifier.fillMaxSize()) {
                items(j.optJSONArray("accounts")?.objects() ?: emptyList(), key = { it.getString("name") }) { a ->
                    val name = a.getString("name")
                    val tags = listOfNotNull(if (a.optBoolean("admin")) "administrator" else null, if (a.optBoolean("docker")) "docker" else null,
                        if (a.optBoolean("locked")) "locked" else null, if (name == j.optString("you")) "you" else null).joinToString(" · ")
                    ListRow(a.optString("full_name").ifEmpty { name }, "$name · ${a.optString("home")}${if (tags.isEmpty()) "" else " · $tags"}", Icons.Default.Person, onClick = {
                        fun set(k: String, v: Boolean) { scope.act(desk, "Changed $name", after = { list.reload() }) { desk.session.post("/api/users/set", "name" to name, k to v) } }
                        val items = mutableListOf<Pair<String, () -> Unit>>("Change password…" to {
                            ask = Ask("New password for $name", "Password", yes = "Change", password = true) { pw ->
                                scope.act(desk, "Password changed") { desk.session.post("/api/users/password", "name" to name, "password" to pw) }
                            }
                        })
                        if (admin) {
                            items += (if (a.optBoolean("admin")) "Remove administrator rights" else "Make administrator") to { set("admin", !a.optBoolean("admin")) }
                            items += (if (a.optBoolean("docker")) "Remove from docker group" else "Allow Docker") to { set("docker", !a.optBoolean("docker")) }
                            items += (if (a.optBoolean("locked")) "Unlock" else "Lock (cannot sign in)") to { set("locked", !a.optBoolean("locked")) }
                            items += "Delete account…" to {
                                confirm = Confirm("Delete $name?", "The account is removed from the host. Its home folder is kept.", "Delete", true) {
                                    scope.act(desk, "Deleted $name", after = { list.reload() }) { desk.session.post("/api/users/delete", "name" to name, "remove_home" to false) }
                                }
                            }
                        }
                        act = Actions(name, a.optJSONArray("groups")?.strings()?.joinToString(", ", "Groups: ") ?: "", items)
                    })
                }
            }
        }
    }
    ActionsDialog(act) { act = null }
    AskDialog(ask) { ask = null }
    ConfirmDialog(confirm) { confirm = null }
    if (adding) {
        var n by remember { mutableStateOf("") }
        var full by remember { mutableStateOf("") }
        var pw by remember { mutableStateOf("") }
        var adm by remember { mutableStateOf(false) }
        AlertDialog(onDismissRequest = { adding = false }, title = { Text("Add account") }, text = {
            Column {
                OutlinedTextField(full, { full = it }, label = { Text("Full name") }, singleLine = true)
                OutlinedTextField(n, { n = it.lowercase() }, label = { Text("User name") }, singleLine = true)
                OutlinedTextField(pw, { pw = it }, label = { Text("Password") }, singleLine = true, visualTransformation = androidx.compose.ui.text.input.PasswordVisualTransformation())
                Row(verticalAlignment = Alignment.CenterVertically) { Checkbox(adm, { adm = it }); Text("Administrator") }
            }
        }, confirmButton = {
            TextButton(onClick = {
                adding = false
                scope.act(desk, "Added $n", after = { list.reload() }) { desk.session.post("/api/users/add", "name" to n, "full_name" to full, "password" to pw, "admin" to adm) }
            }, enabled = n.isNotBlank() && pw.isNotEmpty()) { Text("Add") }
        }, dismissButton = { TextButton(onClick = { adding = false }) { Text("Cancel") } })
    }
}

// ---------------------------------------------------------------- settings (about the host, paired devices)
@Composable
fun SettingsApp(desk: Desk, win: Win) {
    val scope = rememberScope()
    var tab by win.state("tab") { "about" }
    var confirm by remember { mutableStateOf<Confirm?>(null) }
    val clients = rememberLoad(desk.account, tab) { if (tab == "devices") desk.session.get("/api/clients", cache = false) else JSONObject() }
    Column(Modifier.fillMaxSize()) {
        Toolbar { Chips(listOf("about" to "About", "devices" to "Paired Devices"), tab) { tab = it } }
        if (tab == "about") {
            val i = desk.info
            if (i == null) { Message("Not synced yet.", Modifier.fillMaxSize()); return@Column }
            Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(14.dp)) {
                Text(i.optString("hostname"), fontSize = 22.sp, fontWeight = FontWeight.Bold)
                Text(i.optJSONObject("os")?.optString("pretty") ?: "", color = desk.look.brand)
                Spacer(Modifier.height(10.dp))
                val os = i.optJSONObject("os")
                KeyValue("Kernel", "${os?.optString("kernel")} (${os?.optString("arch")})")
                KeyValue("Processor", "${i.optJSONObject("cpu")?.optString("model")} × ${i.optJSONObject("cpu")?.optInt("cores")}")
                KeyValue("Memory", size(i.optJSONObject("memory")?.optLong("total") ?: 0))
                KeyValue("Disks", (i.optJSONArray("disks")?.objects() ?: emptyList()).joinToString("\n") { "${it.optString("mount")}: ${size(it.optLong("free"))} free of ${size(it.optLong("total"))}" })
                KeyValue("Up for", duration(i.optDouble("uptime")))
                KeyValue("Desktop on the host", i.optString("desktop").takeIf { it.isNotEmpty() && it != "null" } ?: "none (server)")
                KeyValue("Network", (i.optJSONArray("network")?.objects() ?: emptyList()).joinToString("\n") { "${it.optString("name")}: ${it.optJSONArray("addrs")?.strings()?.joinToString(", ")}" })
                val ag = i.optJSONObject("agent")
                KeyValue("Agent", "mcd ${ag?.optString("version")} (protocol ${ag?.optInt("protocol")})")
                ag?.optJSONObject("update")?.let { u -> if (u.optBoolean("available")) KeyValue("Update", "mcd ${u.optString("latest")} is available for this host") }
                i.optJSONObject("account")?.let { a -> KeyValue("Acting as", "${a.optString("current")}${if (a.optBoolean("admin")) " (administrator)" else ""}") }
                val f = i.optJSONObject("features") ?: JSONObject()
                KeyValue("Features", f.keys().asSequence().filter { k -> f.opt(k).let { it == true || (it is String && it.isNotEmpty()) } }.joinToString(", "))
                HorizontalDivider(Modifier.padding(vertical = 10.dp))
                KeyValue("This phone", desk.session.host.let { h -> if (h.relayUrl != null) "via relay ${h.relayUrl.substringAfter("://")}" else "direct to ${h.address}" })
                KeyValue("Certificate", desk.session.host.fingerprint)
            }
        } else LoadBox(clients, Modifier.weight(1f)) { j ->
            val you = j.optInt("you")
            LazyColumn(Modifier.fillMaxSize()) {
                items(j.optJSONArray("clients")?.objects() ?: emptyList(), key = { it.getInt("id") }) { c ->
                    val id = c.getInt("id")
                    ListRow(c.optString("name") + if (id == you) " (this phone)" else "", listOfNotNull(
                        c.optString("accounts").takeIf { it.isNotEmpty() && it != "null" }?.let { "may act as $it" },
                        c.opt("last_seen")?.let { v -> (v as? Number)?.toDouble()?.let { "last seen ${mcd.android.ui.date(it)}" } }).joinToString(" · "),
                        Icons.Default.Person, onClick = {
                            confirm = Confirm("Remove ${c.optString("name")}?", if (id == you) "This phone loses access to the host." else "That device loses access to this host.", "Remove", true) {
                                scope.act(desk, "Removed", after = { clients.reload() }) { desk.session.post("/api/clients/revoke", "id" to id) }
                            }
                        })
                }
            }
        }
    }
    ConfirmDialog(confirm) { confirm = null }
}

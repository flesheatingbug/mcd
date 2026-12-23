package mcd.android.desktop

import android.content.Intent
import android.net.Uri
import android.provider.OpenableColumns
import android.webkit.MimeTypeMap
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.ContentCut
import androidx.compose.material.icons.filled.ContentPaste
import androidx.compose.material.icons.filled.CreateNewFolder
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.Folder
import androidx.compose.material.icons.filled.FolderSpecial
import androidx.compose.material.icons.filled.Image
import androidx.compose.material.icons.filled.InsertDriveFile
import androidx.compose.material.icons.filled.Link
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Terminal
import androidx.compose.material.icons.filled.Upload
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import mcd.android.ui.KeyValue
import mcd.android.ui.LoadBox
import mcd.android.ui.date
import mcd.android.ui.objects
import mcd.android.ui.rememberLoad
import mcd.android.ui.size
import org.json.JSONObject
import java.io.File

private fun join(dir: String, name: String) = if (dir.endsWith("/")) dir + name else "$dir/$name"
private fun parentOf(p: String) = p.trimEnd('/').substringBeforeLast('/').ifEmpty { "/" }

private val TEXT_EXT = setOf("txt", "md", "conf", "cfg", "ini", "log", "json", "yaml", "yml", "toml", "xml", "sh", "py", "kt", "js", "ts",
    "css", "html", "env", "service", "rs", "go", "c", "h", "cpp", "java", "sql", "csv", "properties", "gradle", "kts", "list", "rules")

private fun isText(e: JSONObject): Boolean {
    val n = e.optString("name")
    val ext = n.substringAfterLast('.', "").lowercase()
    val mime = e.optString("mime")
    return mime.startsWith("text/") || ext in TEXT_EXT || ('.' !in n && e.optLong("size") < 512 * 1024) || n.startsWith(".")
}

@Composable
fun FilesApp(desk: Desk, win: Win) {
    val ctx = LocalContext.current
    val scope = rememberScope()
    var path by win.state("path") { win.args["path"] ?: desk.home }
    var hidden by win.state("hidden") { false }
    var clip by win.state<Pair<String, Boolean>?>("clip") { null } // (path, cut)
    var menuFor by remember { mutableStateOf<JSONObject?>(null) }
    var props by remember { mutableStateOf<JSONObject?>(null) }
    var ask by remember { mutableStateOf<Ask?>(null) }
    var confirm by remember { mutableStateOf<mcd.android.ui.Confirm?>(null) }
    var progress by remember { mutableStateOf<Pair<String, Float>?>(null) }
    var pendingSave by remember { mutableStateOf<String?>(null) }
    val list = rememberLoad(path, desk.account) { desk.session.get("/api/fs/list", mapOf("path" to path)) }
    val places = rememberLoad(desk.account) { desk.session.get("/api/fs/places") }
    win.title = path.substringAfterLast('/').ifEmpty { "/" }.let { if (path == desk.home) "Home" else it }

    val upload = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris: List<Uri> ->
        if (uris.isEmpty()) return@rememberLauncherForActivityResult
        scope.act(desk, "Uploaded ${uris.size} file(s)", after = { list.reload() }) {
            for (u in uris) {
                var name = "upload"
                var len = -1L
                ctx.contentResolver.query(u, null, null, null, null)?.use { c ->
                    if (c.moveToFirst()) {
                        name = c.getString(c.getColumnIndexOrThrow(OpenableColumns.DISPLAY_NAME)) ?: name
                        val si = c.getColumnIndex(OpenableColumns.SIZE)
                        if (si >= 0 && !c.isNull(si)) len = c.getLong(si)
                    }
                }
                withContext(Dispatchers.IO) {
                    val data = if (len < 0) ctx.contentResolver.openInputStream(u)!!.use { it.readBytes() } else null
                    val size = data?.size?.toLong() ?: len
                    (data?.inputStream() ?: ctx.contentResolver.openInputStream(u)!!).use { inp ->
                        desk.session.client.upload(join(path, name), inp, size) { d, t -> progress = name to (d.toFloat() / t.coerceAtLeast(1)) }
                    }
                }
            }
            progress = null
        }
    }
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("*/*")) { uri ->
        val src = pendingSave ?: return@rememberLauncherForActivityResult
        pendingSave = null
        if (uri == null) return@rememberLauncherForActivityResult
        scope.act(desk, "Saved to this phone") {
            withContext(Dispatchers.IO) {
                ctx.contentResolver.openOutputStream(uri)!!.use { out ->
                    desk.session.client.download(src, out) { d, t -> progress = src.substringAfterLast('/') to (d.toFloat() / t.coerceAtLeast(1)) }
                }
            }
            progress = null
        }
    }

    fun openLocal(e: JSONObject) {
        scope.act(desk) {
            val dir = File(ctx.cacheDir, "open").apply { mkdirs() }
            val f = File(dir, e.getString("name"))
            withContext(Dispatchers.IO) {
                f.outputStream().use { out -> desk.session.client.download(e.getString("path"), out) { d, t -> progress = f.name to (d.toFloat() / t.coerceAtLeast(1)) } }
            }
            progress = null
            val uri = FileProvider.getUriForFile(ctx, ctx.packageName + ".files", f)
            val mime = e.optString("mime").ifEmpty { MimeTypeMap.getSingleton().getMimeTypeFromExtension(f.extension.lowercase()) ?: "*/*" }
            ctx.startActivity(Intent.createChooser(Intent(Intent.ACTION_VIEW).setDataAndType(uri, mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), "Open ${f.name} with"))
        }
    }

    fun activate(e: JSONObject) {
        when (e.optString("type")) {
            "dir", "dirlink" -> path = e.getString("path")
            else -> if (isText(e) && e.optLong("size") < 4 * 1024 * 1024) desk.open("editor", mapOf("path" to e.getString("path"))) else openLocal(e)
        }
    }

    Column(Modifier.fillMaxSize()) {
        Toolbar {
            Tool(Icons.AutoMirrored.Filled.ArrowBack, "Up", enabled = path != "/") { path = parentOf(path) }
            Tool(Icons.Default.Refresh, "Reload") { list.reload() }
            Tool(if (hidden) Icons.Default.Visibility else Icons.Default.VisibilityOff, "Hidden files") { hidden = !hidden }
            Tool(Icons.Default.CreateNewFolder, "New folder", enabled = !desk.offline) {
                ask = Ask("New folder", "Name", yes = "Create") { n -> scope.act(desk, after = { list.reload() }) { desk.session.post("/api/fs/mkdir", "path" to join(path, n)) } }
            }
            Tool(Icons.Default.Upload, "Upload from this phone", enabled = !desk.offline) { upload.launch(arrayOf("*/*")) }
            Tool(Icons.Default.ContentPaste, "Paste", enabled = clip != null && !desk.offline) {
                val (src, cut) = clip!!
                val dst = join(path, src.substringAfterLast('/'))
                scope.act(desk, after = { list.reload() }) {
                    if (cut) desk.session.post("/api/fs/rename", "src" to src, "dst" to dst) else desk.session.post("/api/fs/copy", "src" to src, "dst" to dst)
                    if (cut) clip = null
                }
            }
            Tool(Icons.Default.Terminal, "Open Terminal Here", enabled = !desk.offline) { desk.open("terminal", mapOf("cwd" to path)) }
        }
        // places and path
        LoadBox(places, Modifier.fillMaxWidth()) { p ->
            Row(Modifier.horizontalScroll(rememberScrollState()).padding(6.dp)) {
                for (pl in p.optJSONArray("places")?.objects() ?: emptyList()) {
                    val on = pl.getString("path") == path
                    Text(pl.optString("name"), Modifier.padding(end = 6.dp).clip(RoundedCornerShape(8.dp))
                        .background(if (on) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.surfaceContainerHigh)
                        .clickable { path = pl.getString("path") }.padding(horizontal = 10.dp, vertical = 6.dp),
                        color = if (on) Color.White else MaterialTheme.colorScheme.onSurface, fontSize = 13.sp)
                }
            }
        }
        Text(path, Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 2.dp), fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
        progress?.let { (n, f) ->
            Text("$n ${(f * 100).toInt()} %", Modifier.padding(horizontal = 12.dp), fontSize = 12.sp)
            LinearProgressIndicator({ f }, Modifier.fillMaxWidth().padding(horizontal = 12.dp))
        }
        LoadBox(list, Modifier.weight(1f)) { j ->
            val entries = (j.optJSONArray("entries")?.objects() ?: emptyList())
                .filter { hidden || !(it.optString("name").startsWith(".") || it.optBoolean("hidden")) }
                .sortedWith(compareBy<JSONObject> { it.optString("type") !in setOf("dir", "dirlink") }.thenBy { it.optString("name").lowercase() })
            if (entries.isEmpty()) mcd.android.ui.Message("This folder is empty.", Modifier.fillMaxSize())
            LazyColumn(Modifier.fillMaxSize()) {
                items(entries, key = { it.getString("path") }) { e ->
                    val dir = e.optString("type") in setOf("dir", "dirlink")
                    val icon = when {
                        dir && e.optString("name") in setOf("Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos") -> Icons.Default.FolderSpecial
                        dir -> Icons.Default.Folder
                        e.optString("type") == "link" -> Icons.Default.Link
                        e.optString("mime").startsWith("image/") -> Icons.Default.Image
                        isText(e) -> Icons.Default.Description
                        else -> Icons.Default.InsertDriveFile
                    }
                    Box {
                        ListRow(e.optString("name"), if (dir) date(e.optDouble("mtime")) else "${size(e.optLong("size"))} · ${date(e.optDouble("mtime"))}",
                            icon, if (dir) Color(0xFF3584E4) else MaterialTheme.colorScheme.onSurfaceVariant,
                            selected = clip?.first == e.getString("path"), onClick = { activate(e) }, onLong = { menuFor = e })
                        DropdownMenu(menuFor == e, { menuFor = null }) {
                            @Composable fun item(t: String, f: () -> Unit) = DropdownMenuItem({ Text(t) }, { menuFor = null; f() })
                            item("Open") { activate(e) }
                            if (!dir) {
                                item("Open With Phone App") { openLocal(e) }
                                if (isText(e)) item("Open in Text Editor") { desk.open("editor", mapOf("path" to e.getString("path"))) }
                                item("Save to This Phone…") { pendingSave = e.getString("path"); save.launch(e.getString("name")) }
                            } else item("Open Terminal Here") { desk.open("terminal", mapOf("cwd" to e.getString("path"))) }
                            item("Copy") { clip = e.getString("path") to false }
                            item("Cut") { clip = e.getString("path") to true }
                            item("Rename…") {
                                ask = Ask("Rename", "New name", e.getString("name"), "Rename") { n ->
                                    scope.act(desk, after = { list.reload() }) { desk.session.post("/api/fs/rename", "src" to e.getString("path"), "dst" to join(path, n)) }
                                }
                            }
                            item("Move to Trash") { scope.act(desk, "Moved to Trash", after = { list.reload() }) { desk.session.post("/api/fs/trash", "path" to e.getString("path")) } }
                            item("Delete Permanently…") {
                                confirm = mcd.android.ui.Confirm("Delete ${e.getString("name")}?", "It is deleted on the host and cannot be restored.", "Delete", true) {
                                    scope.act(desk, "Deleted", after = { list.reload() }) { desk.session.post("/api/fs/delete", "path" to e.getString("path")) }
                                }
                            }
                            item("Properties") { props = e }
                        }
                    }
                }
            }
        }
    }
    AskDialog(ask) { ask = null }
    mcd.android.ui.ConfirmDialog(confirm) { confirm = null }
    props?.let { e ->
        AlertDialog(onDismissRequest = { props = null }, confirmButton = { TextButton(onClick = { props = null }) { Text("Close") } },
            title = { Text(e.optString("name")) }, text = {
                Column {
                    KeyValue("Path", e.optString("path"))
                    KeyValue("Type", e.optString("type") + (e.optString("mime").takeIf { it.isNotEmpty() && it != "null" }?.let { " ($it)" } ?: ""))
                    KeyValue("Size", size(e.optLong("size")))
                    KeyValue("Modified", date(e.optDouble("mtime")))
                    if (e.optString("owner").isNotEmpty()) {
                        KeyValue("Permissions", e.optString("mode"))
                        KeyValue("Owner", "${e.optString("owner")}:${e.optString("group")}")
                    }
                    e.optString("target").takeIf { it.isNotEmpty() && it != "null" }?.let { KeyValue("Points to", it) }
                }
            })
    }
}

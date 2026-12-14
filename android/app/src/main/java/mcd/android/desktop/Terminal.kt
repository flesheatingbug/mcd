package mcd.android.desktop

import android.content.ClipData
import android.content.ClipboardManager
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import mcd.android.McdApp
import mcd.core.VtKeys

@Composable
fun TerminalApp(desk: Desk, win: Win) {
    val ctx = LocalContext.current
    val fontSp = McdApp.app.store.state.collectAsState().value.settings.termFontSize
    val session = win.keep("term") {
        TermSession(desk.session.client, win.args["cwd"], win.args["cmd"]).also { s -> win.onClose = { s.close() } }
    }
    var tick by remember { mutableIntStateOf(0) }
    val view = remember(session) { TerminalView(ctx, session, fontSp) }
    DisposableEffect(session) {
        session.onChange = { view.post { view.invalidate(); tick++ } }
        view.onModifiers = { tick++ }
        onDispose { session.onChange = null }
    }
    DisposableEffect(fontSp) { view.setFont(fontSp); onDispose { } }
    win.title = session.vt.title.ifEmpty { "Terminal" }.let { t -> if (tick >= 0) t else t }

    Column(Modifier.fillMaxSize().background(Color(0xFF1E1E1E))) {
        if (session.state.isNotEmpty()) {
            Text(session.state, Modifier.fillMaxWidth().background(Color(0xFF3D3846)).padding(8.dp), color = Color.White, fontSize = 13.sp)
        }
        AndroidView({ view }, Modifier.weight(1f).fillMaxWidth().padding(2.dp))
        // extra keys a phone keyboard lacks
        Row(Modifier.fillMaxWidth().background(Color(0xFF2A2A2A)).horizontalScroll(rememberScrollState()).padding(4.dp)) {
            @Composable
            fun key(label: String, on: Boolean = false, f: () -> Unit) {
                Box(Modifier.padding(2.dp).clip(RoundedCornerShape(6.dp)).background(if (on) Color(0xFF3584E4) else Color(0xFF3D3D3D))
                    .clickable { f(); tick++ }.padding(horizontal = 12.dp, vertical = 8.dp)) {
                    Text(label, color = Color.White, fontFamily = FontFamily.Monospace, fontSize = 14.sp)
                }
            }
            val vt = session.vt
            key("⌨") { view.showKeyboard() }
            key("Esc") { view.output(VtKeys.named(vt, "esc")) }
            key("Tab") { view.output(VtKeys.named(vt, "tab")) }
            key("Ctrl", view.ctrl) { view.ctrl = !view.ctrl }
            key("Alt", view.alt) { view.alt = !view.alt }
            key("←") { view.output(VtKeys.named(vt, "left")) }
            key("↑") { view.output(VtKeys.named(vt, "up")) }
            key("↓") { view.output(VtKeys.named(vt, "down")) }
            key("→") { view.output(VtKeys.named(vt, "right")) }
            key("Home") { view.output(VtKeys.named(vt, "home")) }
            key("End") { view.output(VtKeys.named(vt, "end")) }
            key("PgUp") { view.output(VtKeys.named(vt, "pgup")) }
            key("PgDn") { view.output(VtKeys.named(vt, "pgdn")) }
            for (c in listOf("|", "~", "/", "-", "*", "&", ";")) key(c) { view.typed(c) }
            key("^C") { view.output(byteArrayOf(3)) }
            key("Paste") {
                val t = ctx.getSystemService(ClipboardManager::class.java).primaryClip?.getItemAt(0)?.coerceToText(ctx)?.toString()
                if (!t.isNullOrEmpty()) view.output(VtKeys.paste(vt, t))
            }
            key("Copy") {
                val text = synchronized(vt) { vt.screenText().trimEnd() }
                ctx.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("Terminal", text))
                desk.toast.say("Copied the screen text")
            }
            if (session.ended) key("Reconnect") {
                desk.close(win)
                desk.open("terminal", win.args.toMutableMap().apply { put("_", System.nanoTime().toString()) })
            }
        }
    }
}

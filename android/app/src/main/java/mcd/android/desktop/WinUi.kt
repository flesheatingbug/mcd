package mcd.android.desktop

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch
import mcd.android.ui.nice

/** A row of tool buttons under the header bar. */
@Composable
fun Toolbar(content: @Composable RowScope.() -> Unit) {
    Column {
        Row(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surfaceContainerLow).padding(horizontal = 4.dp).height(48.dp)
            .horizontalScroll(rememberScrollState()), verticalAlignment = Alignment.CenterVertically, content = content)
        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
    }
}

@Composable
fun Tool(icon: ImageVector, label: String, enabled: Boolean = true, onClick: () -> Unit) {
    IconButton(onClick = onClick, enabled = enabled) { Icon(icon, label) }
}

@Composable
fun Chips(options: List<Pair<String, String>>, selected: String, onSelect: (String) -> Unit) {
    Row(Modifier.horizontalScroll(rememberScrollState()).padding(horizontal = 8.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        for ((k, label) in options) FilterChip(selected == k, { onSelect(k) }, { Text(label) })
    }
}

@Composable
fun ListRow(
    title: String, sub: String? = null, icon: ImageVector? = null, tint: Color = MaterialTheme.colorScheme.onSurfaceVariant,
    trailing: String? = null, selected: Boolean = false, onClick: (() -> Unit)? = null, onLong: (() -> Unit)? = null,
) {
    Row(
        Modifier.fillMaxWidth().background(if (selected) MaterialTheme.colorScheme.primaryContainer else Color.Transparent)
            .let { m -> if (onClick != null || onLong != null) m.combinedClick(onClick ?: {}, onLong) else m }
            .padding(horizontal = 14.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (icon != null) Icon(icon, null, Modifier.size(26.dp).padding(end = 2.dp), tint = tint)
        Column(Modifier.weight(1f).padding(start = if (icon != null) 12.dp else 0.dp)) {
            Text(title, maxLines = 1, overflow = TextOverflow.Ellipsis, fontSize = 15.sp)
            if (!sub.isNullOrEmpty()) Text(sub, maxLines = 2, overflow = TextOverflow.Ellipsis, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (trailing != null) Text(trailing, Modifier.padding(start = 8.dp), fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@OptIn(androidx.compose.foundation.ExperimentalFoundationApi::class)
fun Modifier.combinedClick(onClick: () -> Unit, onLong: (() -> Unit)?): Modifier =
    this.combinedClickable(onClick = onClick, onLongClick = onLong)

/** A dialog asking for one line of text. */
class Ask(val title: String, val label: String, val initial: String = "", val yes: String = "OK", val password: Boolean = false, val action: (String) -> Unit)

@Composable
fun AskDialog(a: Ask?, dismiss: () -> Unit) {
    if (a == null) return
    var v by remember(a) { mutableStateOf(a.initial) }
    AlertDialog(
        onDismissRequest = dismiss,
        title = { Text(a.title) },
        text = {
            OutlinedTextField(v, { v = it }, Modifier.fillMaxWidth(), label = { Text(a.label) }, singleLine = true,
                visualTransformation = if (a.password) androidx.compose.ui.text.input.PasswordVisualTransformation() else androidx.compose.ui.text.input.VisualTransformation.None)
        },
        confirmButton = { TextButton(onClick = { dismiss(); a.action(v) }, enabled = v.isNotEmpty()) { Text(a.yes) } },
        dismissButton = { TextButton(onClick = dismiss) { Text("Cancel") } },
    )
}

/** Shows long text (logs, status, inspect output) in a monospace, selectable view. */
@Composable
fun TextBlock(text: String, modifier: Modifier = Modifier) {
    SelectionContainer(modifier.fillMaxSize().background(Color(0xFF1E1E1E))) {
        Box(Modifier.fillMaxSize().verticalScroll(rememberScrollState(Int.MAX_VALUE)).horizontalScroll(rememberScrollState())) {
            Text(text, Modifier.padding(10.dp), color = Color(0xFFDEDDDA), fontFamily = FontFamily.Monospace, fontSize = 11.sp, softWrap = false)
        }
    }
}

@Composable
fun Header(text: String) = Text(text, Modifier.padding(start = 14.dp, top = 14.dp, bottom = 4.dp), fontWeight = FontWeight.Bold,
    fontSize = 13.sp, color = MaterialTheme.colorScheme.primary)

@Composable
fun Badge(text: String, color: Color) = Text(text, Modifier.clip(RoundedCornerShape(6.dp)).background(color.copy(alpha = 0.15f)).padding(horizontal = 6.dp, vertical = 2.dp),
    color = color, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)

/** Run a host action, report errors on the desktop, then call after(). */
fun CoroutineScope.act(desk: Desk, ok: String? = null, after: () -> Unit = {}, block: suspend () -> Unit) = launch {
    try {
        block()
        ok?.let { desk.toast.say(it) }
        after()
    } catch (e: kotlinx.coroutines.CancellationException) {
        throw e
    } catch (e: Exception) {
        desk.toast.say(e.nice, true)
    }
}

@Composable
fun rememberScope() = rememberCoroutineScope()

@Composable
fun Fill(content: @Composable () -> Unit) = Box(Modifier.fillMaxSize()) { content() }

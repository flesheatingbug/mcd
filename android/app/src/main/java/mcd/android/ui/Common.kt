package mcd.android.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ColorScheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import mcd.core.HostException
import mcd.core.RelayApi
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

val AppColors: ColorScheme = darkColorScheme(
    primary = Color(0xFF78AEED), onPrimary = Color(0xFF002E5F), primaryContainer = Color(0xFF1C4B85),
    secondary = Color(0xFFB8C7E0), background = Color(0xFF111318), surface = Color(0xFF181B22),
    surfaceVariant = Color(0xFF242833), surfaceContainer = Color(0xFF1D2028), surfaceContainerHigh = Color(0xFF262A33),
)

@Composable
fun McdTheme(content: @Composable () -> Unit) = MaterialTheme(colorScheme = AppColors, content = content)

/** The light, GNOME (Adwaita) or Plasma (Breeze) colours used inside drawn app windows. */
fun windowColors(accent: Color) = lightColorScheme(
    primary = accent, onPrimary = Color.White, primaryContainer = accent.copy(alpha = 0.15f), onPrimaryContainer = Color(0xFF1C1C1C),
    background = Color(0xFFFAFAFA), surface = Color(0xFFFAFAFA), surfaceVariant = Color(0xFFEBEBEB),
    surfaceContainer = Color(0xFFF2F2F2), surfaceContainerHigh = Color(0xFFEBEBEB), surfaceContainerHighest = Color(0xFFE1E1E1),
    surfaceContainerLow = Color(0xFFF6F6F6), onSurface = Color(0xFF2E3436), onSurfaceVariant = Color(0xFF5E5C64),
    outline = Color(0xFFC0BFBC), outlineVariant = Color(0xFFDEDDDA), error = Color(0xFFC01C28), secondaryContainer = Color(0xFFDEDDDA),
)

val Throwable.nice: String
    get() = when (this) {
        is HostException -> message
        is RelayApi.RelayException -> message ?: "Relay error"
        else -> message ?: javaClass.simpleName
    }

fun size(n: Long): String {
    if (n < 1024) return "$n bytes"
    val u = listOf("kB", "MB", "GB", "TB", "PB")
    var v = n / 1024.0
    var i = 0
    while (v >= 1024 && i < u.size - 1) { v /= 1024; i++ }
    return if (v >= 100) "%.0f %s".format(v, u[i]) else "%.1f %s".format(v, u[i])
}

fun date(epochSeconds: Double): String =
    SimpleDateFormat("d MMM yyyy HH:mm", Locale.getDefault()).format(Date((epochSeconds * 1000).toLong()))

fun duration(seconds: Double): String {
    val s = seconds.toLong()
    val d = s / 86400; val h = s % 86400 / 3600; val m = s % 3600 / 60
    return when { d > 0 -> "$d days, $h hours"; h > 0 -> "$h hours, $m minutes"; else -> "$m minutes" }
}

fun JSONArray.objects(): List<JSONObject> = (0 until length()).map { getJSONObject(it) }
fun JSONArray.strings(): List<String> = (0 until length()).map { getString(it) }

/** Loads something off the main thread and keeps it with its error; call reload() to load again. */
class Loaded<T>(val value: MutableState<T?>, val error: MutableState<String?>, val loading: MutableState<Boolean>, val tick: MutableState<Int>) {
    fun reload() { tick.value++ }
}

@Composable
fun <T> rememberLoad(vararg keys: Any?, load: suspend () -> T): Loaded<T> {
    val value = remember(*keys) { mutableStateOf<T?>(null) }
    val error = remember(*keys) { mutableStateOf<String?>(null) }
    val loading = remember(*keys) { mutableStateOf(true) }
    val tick = remember(*keys) { mutableIntStateOf(0) }
    LaunchedEffect(*keys, tick.intValue) {
        loading.value = true
        try {
            value.value = load()
            error.value = null
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            error.value = e.nice
        }
        loading.value = false
    }
    return Loaded(value, error, loading, tick)
}

@Composable
fun <T> LoadBox(l: Loaded<T>, modifier: Modifier = Modifier, content: @Composable (T) -> Unit) {
    val v = l.value.value
    Box(modifier) {
        when {
            v != null -> content(v)
            l.error.value != null -> Message(l.error.value!!, Modifier.fillMaxSize(), retry = { l.reload() })
            else -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        }
    }
}

@Composable
fun Message(text: String, modifier: Modifier = Modifier, retry: (() -> Unit)? = null) {
    Column(modifier.padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
        Text(text, textAlign = TextAlign.Center, color = MaterialTheme.colorScheme.onSurfaceVariant)
        if (retry != null) TextButton(onClick = retry) { Text("Try again") }
    }
}

@Composable
fun Dot(on: Boolean?, modifier: Modifier = Modifier) {
    Box(modifier.size(10.dp).background(when (on) { true -> Color(0xFF2EC27E); false -> Color(0xFF9A9996); null -> Color(0xFFF5C211) }, CircleShape))
}

/** A yes/no question. */
class Confirm(val title: String, val text: String, val yes: String, val danger: Boolean = false, val action: () -> Unit)

@Composable
fun ConfirmDialog(c: Confirm?, dismiss: () -> Unit) {
    if (c == null) return
    AlertDialog(
        onDismissRequest = dismiss,
        title = { Text(c.title) },
        text = { Text(c.text) },
        confirmButton = {
            TextButton(onClick = { dismiss(); c.action() }) {
                Text(c.yes, color = if (c.danger) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary)
            }
        },
        dismissButton = { TextButton(onClick = dismiss) { Text("Cancel") } },
    )
}

@Composable
fun KeyValue(k: String, v: String) {
    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
        Text(k, Modifier.weight(0.4f), color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(v, Modifier.weight(0.6f))
    }
}

/** Shared snackbar-like message line. */
class Toaster {
    var text by mutableStateOf<String?>(null)
    var bad by mutableStateOf(false)
    fun say(t: String, isBad: Boolean = false) { text = t; bad = isBad }
}

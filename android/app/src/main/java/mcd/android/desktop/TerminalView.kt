package mcd.android.desktop

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Typeface
import android.text.InputType
import android.util.TypedValue
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.View
import android.view.inputmethod.BaseInputConnection
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputConnection
import android.view.inputmethod.InputMethodManager
import mcd.core.HostClient
import mcd.core.TermStream
import mcd.core.Vt
import mcd.core.VtKeys
import kotlin.concurrent.thread

/** A shell on the host: the mcd-term stream feeding a Vt screen. Lives in the window, so it survives switching windows. */
class TermSession(private val client: HostClient, private val cwd: String?, private val firstInput: String?) {
    val vt = Vt(80, 24) { reply -> send(reply) }
    @Volatile private var stream: TermStream? = null
    @Volatile var state = "Connecting…"
        private set
    @Volatile var ended = false
        private set
    var onChange: (() -> Unit)? = null
    private var started = false

    fun start(cols: Int, rows: Int) {
        vt.resize(cols, rows)
        if (started) { runCatching { stream?.resize(cols, rows) }; return }
        started = true
        thread(name = "mcd-term", isDaemon = true) {
            try {
                val s = client.openTerminal(cols, rows, cwd)
                stream = s
                state = ""
                if (vt.cols != cols || vt.rows != rows) s.resize(vt.cols, vt.rows)
                firstInput?.let { s.write(it.toByteArray()) }
                onChange?.invoke()
                while (true) {
                    val f = s.read() ?: break
                    when (f.first) {
                        'd' -> vt.feed(f.second)
                        'x' -> { state = "The shell ended (exit code ${String(f.second)})."; break }
                    }
                    onChange?.invoke()
                }
                if (state.isEmpty()) state = "The connection closed."
            } catch (e: Exception) {
                state = e.message ?: "Could not open the terminal."
            }
            ended = true
            onChange?.invoke()
        }
    }

    fun send(b: ByteArray) {
        val s = stream ?: return
        thread(isDaemon = true) { runCatching { s.write(b) } }
    }

    fun resize(cols: Int, rows: Int) {
        vt.resize(cols, rows)
        stream?.let { s -> thread(isDaemon = true) { runCatching { s.resize(cols, rows) } } }
    }

    fun close() { stream?.close() }
}

private val TANGO = intArrayOf(
    0xFF2E3436.toInt(), 0xFFCC0000.toInt(), 0xFF4E9A06.toInt(), 0xFFC4A000.toInt(), 0xFF3465A4.toInt(), 0xFF75507B.toInt(), 0xFF06989A.toInt(), 0xFFD3D7CF.toInt(),
    0xFF555753.toInt(), 0xFFEF2929.toInt(), 0xFF8AE234.toInt(), 0xFFFCE94F.toInt(), 0xFF729FCF.toInt(), 0xFFAD7FA8.toInt(), 0xFF34E2E2.toInt(), 0xFFEEEEEC.toInt(),
)

private fun palette(i: Int): Int = when {
    i < 16 -> TANGO[i]
    i < 232 -> {
        val n = i - 16
        val c = intArrayOf(0, 95, 135, 175, 215, 255)
        (0xFF shl 24) or (c[n / 36] shl 16) or (c[n / 6 % 6] shl 8) or c[n % 6]
    }
    else -> { val g = 8 + (i - 232) * 10; (0xFF shl 24) or (g shl 16) or (g shl 8) or g }
}

/** Draws a Vt and turns touch and keyboard input into bytes for the host. */
@SuppressLint("ViewConstructor")
class TerminalView(context: Context, var session: TermSession, fontSp: Int) : View(context) {
    private val bgDefault = 0xFF1E1E1E.toInt()
    private val fgDefault = 0xFFD0CFCC.toInt()
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { typeface = Typeface.MONOSPACE }
    private val bgPaint = Paint()
    private var cw = 1f
    private var ch = 1f
    private var ascent = 0f
    /** Lines scrolled back into history (0 = live screen). */
    private var scroll = 0
    private var dragAcc = 0f
    private var lastY = 0f
    private var downY = 0f
    private var moved = false
    var ctrl = false
    var alt = false
    var onModifiers: (() -> Unit)? = null

    init {
        isFocusable = true
        isFocusableInTouchMode = true
        setFont(fontSp)
    }

    fun setFont(sp: Int) {
        paint.textSize = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, sp.toFloat(), resources.displayMetrics)
        cw = paint.measureText("M")
        val fm = paint.fontMetrics
        ch = (fm.descent - fm.ascent + fm.leading).coerceAtLeast(1f)
        ascent = -fm.ascent
        if (width > 0) onSizeChanged(width, height, width, height)
        invalidate()
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        val cols = (w / cw).toInt().coerceAtLeast(10)
        val rows = (h / ch).toInt().coerceAtLeast(3)
        session.start(cols, rows)
        if (session.vt.cols != cols || session.vt.rows != rows) session.resize(cols, rows)
    }

    override fun onDraw(canvas: Canvas) {
        canvas.drawColor(bgDefault)
        val vt = session.vt
        synchronized(vt) {
            scroll = scroll.coerceIn(0, vt.scrollback.size)
            for (row in 0 until vt.rows) {
                val line = vt.lineAt(row - scroll) ?: continue
                val y = row * ch
                for (x in 0 until minOf(line.size, vt.cols)) {
                    val c = line.ch[x]
                    if (c == Vt.WIDE_TAIL) continue
                    val at = line.at[x]
                    var fg = color(line.fg[x], true, at and Vt.BOLD != 0)
                    var bg = color(line.bg[x], false, false)
                    val isCursor = scroll == 0 && vt.cursorVisible && row == vt.cy && x == vt.cx && hasFocus()
                    if ((at and Vt.INVERSE != 0) xor isCursor) { val t = fg; fg = bg; bg = t }
                    val wide = x + 1 < line.size && line.ch[x + 1] == Vt.WIDE_TAIL
                    val px = x * cw
                    if (bg != bgDefault) {
                        bgPaint.color = bg
                        canvas.drawRect(px, y, px + cw * (if (wide) 2 else 1), y + ch, bgPaint)
                    }
                    if (c != ' '.code && at and Vt.HIDDEN == 0) {
                        paint.color = if (at and Vt.DIM != 0) (fg and 0x00FFFFFF) or (0xA0 shl 24) else fg
                        paint.isFakeBoldText = at and Vt.BOLD != 0
                        paint.textSkewX = if (at and Vt.ITALIC != 0) -0.2f else 0f
                        paint.isUnderlineText = at and Vt.UNDERLINE != 0
                        paint.isStrikeThruText = at and Vt.STRIKE != 0
                        canvas.drawText(String(Character.toChars(c)), px, y + ascent, paint)
                    } else if (at and Vt.UNDERLINE != 0) {
                        bgPaint.color = fg
                        canvas.drawRect(px, y + ch - 2, px + cw, y + ch, bgPaint)
                    }
                }
            }
            // an outline cursor when the view is not focused
            if (scroll == 0 && vt.cursorVisible && !hasFocus()) {
                bgPaint.color = fgDefault
                bgPaint.style = Paint.Style.STROKE
                canvas.drawRect(vt.cx * cw, vt.cy * ch, (vt.cx + 1) * cw, (vt.cy + 1) * ch, bgPaint)
                bgPaint.style = Paint.Style.FILL
            }
        }
        if (scroll > 0) {
            paint.color = 0xCCFFFFFF.toInt(); paint.isFakeBoldText = false; paint.isUnderlineText = false; paint.textSkewX = 0f
            val t = "↑ $scroll"
            canvas.drawText(t, width - paint.measureText(t) - 8, ascent + 4, paint)
        }
    }

    private fun color(c: Int, fg: Boolean, bold: Boolean): Int = when {
        c == Vt.DEFAULT -> if (fg) fgDefault else bgDefault
        c and Vt.RGB != 0 -> (0xFF shl 24) or (c and 0xFFFFFF)
        bold && c < 8 -> palette(c + 8)
        else -> palette(c)
    }

    fun output(b: ByteArray) {
        scroll = 0
        session.send(b)
    }

    /** Sends typed text, applying the sticky Ctrl and Alt keys from the extra keys row. */
    fun typed(text: String) {
        for (cp in text.codePoints().toArray()) {
            var out = if (cp == '\n'.code) byteArrayOf(13) else String(Character.toChars(cp)).toByteArray()
            if (ctrl) out = VtKeys.ctrl(cp.toChar()) ?: out
            if (alt) out = byteArrayOf(27) + out
            output(out)
        }
        if (ctrl || alt) { ctrl = false; alt = false; onModifiers?.invoke() }
    }

    fun showKeyboard() {
        requestFocus()
        context.getSystemService(InputMethodManager::class.java).showSoftInput(this, InputMethodManager.SHOW_IMPLICIT)
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> { lastY = e.y; downY = e.y; moved = false; dragAcc = 0f }
            MotionEvent.ACTION_MOVE -> {
                dragAcc += e.y - lastY
                lastY = e.y
                if (Math.abs(e.y - downY) > ch / 2) moved = true
                val lines = (dragAcc / ch).toInt()
                if (lines != 0) {
                    dragAcc -= lines * ch
                    val vt = session.vt
                    if (vt.altActive) {
                        // full-screen programs (less, vim, htop): send arrow keys instead of scrolling history
                        val k = if (lines > 0) "up" else "down"
                        repeat(Math.abs(lines)) { session.send(VtKeys.named(vt, k)) }
                    } else {
                        scroll = (scroll + lines).coerceIn(0, vt.scrollback.size)
                        invalidate()
                    }
                }
            }
            MotionEvent.ACTION_UP -> if (!moved) showKeyboard()
        }
        return true
    }

    override fun onCheckIsTextEditor() = true

    override fun onCreateInputConnection(outAttrs: EditorInfo): InputConnection {
        outAttrs.inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
        outAttrs.imeOptions = EditorInfo.IME_FLAG_NO_FULLSCREEN or EditorInfo.IME_FLAG_NO_EXTRACT_UI or EditorInfo.IME_ACTION_NONE
        return object : BaseInputConnection(this, false) {
            override fun commitText(text: CharSequence, newCursorPosition: Int): Boolean { typed(text.toString()); return true }
            override fun setComposingText(text: CharSequence, newCursorPosition: Int): Boolean = true
            override fun finishComposingText(): Boolean = true
            override fun deleteSurroundingText(beforeLength: Int, afterLength: Int): Boolean {
                repeat(beforeLength.coerceAtLeast(1)) { output(byteArrayOf(127)) }
                return true
            }
            override fun sendKeyEvent(event: KeyEvent): Boolean {
                if (event.action == KeyEvent.ACTION_DOWN) onKeyDown(event.keyCode, event)
                return true
            }
        }
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        val vt = session.vt
        val name = when (keyCode) {
            KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER -> "enter"
            KeyEvent.KEYCODE_DEL -> "backspace"
            KeyEvent.KEYCODE_FORWARD_DEL -> "del"
            KeyEvent.KEYCODE_TAB -> "tab"
            KeyEvent.KEYCODE_ESCAPE -> "esc"
            KeyEvent.KEYCODE_DPAD_UP -> "up"
            KeyEvent.KEYCODE_DPAD_DOWN -> "down"
            KeyEvent.KEYCODE_DPAD_LEFT -> "left"
            KeyEvent.KEYCODE_DPAD_RIGHT -> "right"
            KeyEvent.KEYCODE_MOVE_HOME -> "home"
            KeyEvent.KEYCODE_MOVE_END -> "end"
            KeyEvent.KEYCODE_PAGE_UP -> "pgup"
            KeyEvent.KEYCODE_PAGE_DOWN -> "pgdn"
            KeyEvent.KEYCODE_INSERT -> "ins"
            in KeyEvent.KEYCODE_F1..KeyEvent.KEYCODE_F12 -> "f${keyCode - KeyEvent.KEYCODE_F1 + 1}"
            else -> null
        }
        if (name != null) {
            var b = VtKeys.named(vt, name)
            if (event.isAltPressed || alt) b = byteArrayOf(27) + b
            output(b)
            if (alt || ctrl) { alt = false; ctrl = false; onModifiers?.invoke() }
            return true
        }
        if (keyCode == KeyEvent.KEYCODE_BACK) return super.onKeyDown(keyCode, event)
        val uc = event.getUnicodeChar(event.metaState and (KeyEvent.META_CTRL_MASK or KeyEvent.META_ALT_MASK).inv())
        if (uc != 0) {
            var b = if (event.isCtrlPressed || ctrl) VtKeys.ctrl(uc.toChar()) ?: String(Character.toChars(uc)).toByteArray()
            else String(Character.toChars(uc)).toByteArray()
            if (event.isAltPressed || alt) b = byteArrayOf(27) + b
            output(b)
            if (alt || ctrl) { alt = false; ctrl = false; onModifiers?.invoke() }
            return true
        }
        return super.onKeyDown(keyCode, event)
    }
}

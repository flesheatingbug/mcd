package mcd.core

/**
 * A small xterm-compatible terminal screen: enough of VT100/xterm for shells, less, top, htop, nano and vim.
 * Only text comes from the host (the mcd-term stream); this turns it into a grid of cells that the app draws.
 * All public methods are synchronized on the instance: feed() runs on the reader thread, drawing on the UI thread.
 */
class Vt(cols: Int, rows: Int, private val reply: (ByteArray) -> Unit = {}) {
    companion object {
        const val DEFAULT = -1
        const val RGB = 0x1000000
        const val BOLD = 1
        const val DIM = 2
        const val ITALIC = 4
        const val UNDERLINE = 8
        const val INVERSE = 16
        const val HIDDEN = 32
        const val STRIKE = 64
        const val WIDE_TAIL = -2 // second half of a double-width character
        const val SCROLLBACK = 3000

        fun width(cp: Int): Int = when {
            cp < 0x300 -> 1
            cp in 0x300..0x36F || cp in 0x200B..0x200F || cp in 0xFE00..0xFE0F || cp == 0x20E3 || cp in 0x1F3FB..0x1F3FF -> 0
            cp in 0x1100..0x115F || cp in 0x2E80..0xA4CF || cp in 0xAC00..0xD7A3 || cp in 0xF900..0xFAFF ||
                cp in 0xFE30..0xFE4F || cp in 0xFF00..0xFF60 || cp in 0xFFE0..0xFFE6 || cp in 0x1F300..0x1F64F ||
                cp in 0x1F900..0x1F9FF || cp in 0x1F680..0x1F6FF || cp in 0x20000..0x3FFFD -> 2
            else -> 1
        }
    }

    class Line(n: Int) {
        var ch = IntArray(n) { ' '.code }
        var fg = IntArray(n) { DEFAULT }
        var bg = IntArray(n) { DEFAULT }
        var at = IntArray(n)
        var wrapped = false
        val size get() = ch.size

        fun clear(from: Int, to: Int, bgc: Int) {
            for (i in from.coerceAtLeast(0) until to.coerceAtMost(size)) { ch[i] = ' '.code; fg[i] = DEFAULT; bg[i] = bgc; at[i] = 0 }
        }

        fun resized(n: Int): Line {
            val l = Line(n)
            val m = minOf(n, size)
            ch.copyInto(l.ch, 0, 0, m); fg.copyInto(l.fg, 0, 0, m); bg.copyInto(l.bg, 0, 0, m); at.copyInto(l.at, 0, 0, m)
            l.wrapped = wrapped
            return l
        }

        fun text(): String {
            val sb = StringBuilder()
            for (c in ch) if (c != WIDE_TAIL) sb.appendCodePoint(c)
            return sb.toString().trimEnd()
        }
    }

    var cols = cols; private set
    var rows = rows; private set
    private var main = MutableList(rows) { Line(cols) }
    private var alt = MutableList(rows) { Line(cols) }
    var screen = main; private set
    val scrollback = ArrayDeque<Line>()
    val altActive get() = screen === alt

    var cx = 0; private set
    var cy = 0; private set
    private var wrapNext = false
    private var top = 0
    private var bottom = rows - 1
    private var fg = DEFAULT
    private var bg = DEFAULT
    private var at = 0
    private var saved = IntArray(5)
    private var savedAlt = IntArray(5)

    var cursorVisible = true; private set
    var appCursor = false; private set
    var appKeypad = false; private set
    var bracketedPaste = false; private set
    private var autowrap = true
    private var insert = false
    private var origin = false
    private var lineCharset = false // DEC special graphics on G0
    var title = ""; private set
    /** Bumped on every change; the view redraws when it moves. */
    @Volatile var version = 0L; private set
    var bell = 0; private set

    // parser
    private enum class S { GROUND, ESC, CSI, OSC, OSC_ESC, CHARSET, DCS, DCS_ESC }
    private var st = S.GROUND
    private val params = ArrayList<Int>()
    private var cur = -1
    private var priv = 0.toChar()
    private var inter = 0.toChar()
    private val osc = StringBuilder()
    private var charsetTarget = '('
    private var u8need = 0
    private var u8cp = 0

    init { saveCursor(saved) }

    @Synchronized fun feed(data: ByteArray, off: Int = 0, len: Int = data.size) {
        for (i in off until off + len) {
            val b = data[i].toInt() and 255
            if (u8need > 0) {
                if (b and 0xC0 == 0x80) {
                    u8cp = (u8cp shl 6) or (b and 0x3F)
                    if (--u8need == 0) put(u8cp)
                    continue
                }
                u8need = 0
                put(0xFFFD)
            }
            when {
                b < 0x80 -> put(b)
                b and 0xE0 == 0xC0 -> { u8need = 1; u8cp = b and 0x1F }
                b and 0xF0 == 0xE0 -> { u8need = 2; u8cp = b and 0x0F }
                b and 0xF8 == 0xF0 -> { u8need = 3; u8cp = b and 0x07 }
                else -> put(0xFFFD)
            }
        }
        version++
    }

    private fun put(c: Int) {
        when (st) {
            S.GROUND -> ground(c)
            S.ESC -> esc(c)
            S.CSI -> csi(c)
            S.OSC -> when (c) {
                7 -> { endOsc(); st = S.GROUND }
                27 -> st = S.OSC_ESC
                else -> if (osc.length < 4096) osc.appendCodePoint(c)
            }
            S.OSC_ESC -> { endOsc(); st = S.GROUND; if (c != '\\'.code) esc(c) }
            S.CHARSET -> { if (charsetTarget == '(') lineCharset = c == '0'.code; st = S.GROUND }
            S.DCS -> if (c == 27) st = S.DCS_ESC
            S.DCS_ESC -> st = if (c == '\\'.code) S.GROUND else S.DCS
        }
    }

    private fun ground(c: Int) {
        when (c) {
            27 -> { st = S.ESC }
            7 -> bell++
            8 -> { if (cx > 0) cx--; wrapNext = false }
            9 -> { cx = minOf(cols - 1, (cx / 8 + 1) * 8); wrapNext = false }
            10, 11, 12 -> lineFeed()
            13 -> { cx = 0; wrapNext = false }
            14, 15 -> {}
            in 0..31, 127 -> {}
            else -> printChar(if (lineCharset && c in 0x5F..0x7E) decGraphics(c) else c)
        }
    }

    private fun decGraphics(c: Int): Int = when (c.toChar()) {
        'j' -> 0x2518; 'k' -> 0x2510; 'l' -> 0x250C; 'm' -> 0x2514; 'n' -> 0x253C; 'q' -> 0x2500; 't' -> 0x251C
        'u' -> 0x2524; 'v' -> 0x2534; 'w' -> 0x252C; 'x' -> 0x2502; 'a' -> 0x2592; '`' -> 0x25C6; 'f' -> 0xB0
        'g' -> 0xB1; '~' -> 0xB7; 'o' -> 0x23BA; 's' -> 0x23BD; 'y' -> 0x2264; 'z' -> 0x2265; '{' -> 0x3C0; '|' -> 0x2260; '}' -> 0xA3
        else -> c
    }

    private fun printChar(c: Int) {
        val w = width(c)
        if (w == 0) return
        if (wrapNext) {
            if (autowrap) {
                screen[cy].wrapped = true
                cx = 0
                lineFeed()
            }
            wrapNext = false
        }
        if (w == 2 && cx == cols - 1) {
            if (!autowrap) return
            screen[cy].wrapped = true
            screen[cy].clear(cx, cols, bg)
            cx = 0
            lineFeed()
        }
        val l = screen[cy]
        if (insert) shiftRight(l, cx, w)
        // overwriting half of a wide character clears the other half
        if (l.ch[cx] == WIDE_TAIL && cx > 0) l.ch[cx - 1] = ' '.code
        l.ch[cx] = c; l.fg[cx] = fg; l.bg[cx] = bg; l.at[cx] = at
        if (w == 2) { l.ch[cx + 1] = WIDE_TAIL; l.fg[cx + 1] = fg; l.bg[cx + 1] = bg; l.at[cx + 1] = at }
        else if (cx + 1 < cols && l.ch[cx + 1] == WIDE_TAIL) l.ch[cx + 1] = ' '.code
        if (cx + w >= cols) { cx = cols - 1; wrapNext = true } else cx += w
    }

    private fun shiftRight(l: Line, x: Int, n: Int) {
        for (i in cols - 1 downTo x + n) { l.ch[i] = l.ch[i - n]; l.fg[i] = l.fg[i - n]; l.bg[i] = l.bg[i - n]; l.at[i] = l.at[i - n] }
        l.clear(x, minOf(cols, x + n), bg)
    }

    private fun lineFeed() {
        wrapNext = false
        if (cy == bottom) scrollUp(1) else if (cy < rows - 1) cy++
    }

    private fun scrollUp(n: Int) {
        repeat(n.coerceAtMost(bottom - top + 1)) {
            val gone = screen.removeAt(top)
            if (screen === main && top == 0) {
                scrollback.addLast(gone)
                while (scrollback.size > SCROLLBACK) scrollback.removeFirst()
            }
            screen.add(bottom, Line(cols).also { it.clear(0, cols, bg) })
        }
    }

    private fun scrollDown(n: Int) {
        repeat(n.coerceAtMost(bottom - top + 1)) {
            screen.removeAt(bottom)
            screen.add(top, Line(cols).also { it.clear(0, cols, bg) })
        }
    }

    private fun esc(c: Int) {
        st = S.GROUND
        when (c.toChar()) {
            '[' -> { st = S.CSI; params.clear(); cur = -1; priv = 0.toChar(); inter = 0.toChar() }
            ']' -> { st = S.OSC; osc.setLength(0) }
            'P', 'X', '^', '_' -> st = S.DCS
            '(', ')', '*', '+' -> { st = S.CHARSET; charsetTarget = c.toChar() }
            '7' -> saveCursor(if (altActive) savedAlt else saved)
            '8' -> restoreCursor(if (altActive) savedAlt else saved)
            'D' -> lineFeed()
            'E' -> { cx = 0; lineFeed() }
            'M' -> { wrapNext = false; if (cy == top) scrollDown(1) else if (cy > 0) cy-- }
            'c' -> reset()
            '=' -> appKeypad = true
            '>' -> appKeypad = false
            '#', '%', ' ' -> st = S.CHARSET.also { charsetTarget = 'x' }
            else -> {}
        }
    }

    private fun endOsc() {
        val s = osc.toString()
        val k = s.substringBefore(';')
        if (k == "0" || k == "2") title = s.substringAfter(';', "")
    }

    private fun csi(c: Int) {
        val ch = c.toChar()
        when {
            ch in '0'..'9' -> { cur = (if (cur < 0) 0 else cur) * 10 + (c - '0'.code); if (cur > 99999) cur = 99999 }
            ch == ';' || ch == ':' -> { params.add(cur); cur = -1 }
            ch == '?' || ch == '>' || ch == '=' || ch == '<' -> priv = ch
            c in 0x20..0x2F -> inter = ch
            c in 0x40..0x7E -> { params.add(cur); st = S.GROUND; dispatch(ch) }
            c == 27 -> st = S.ESC
            c < 0x20 -> ground(c)
            else -> st = S.GROUND
        }
    }

    private fun p(i: Int, def: Int = 1): Int = params.getOrNull(i)?.takeIf { it >= 0 }?.let { if (it == 0 && def == 1) 1 else it } ?: def
    private fun p0(i: Int): Int = params.getOrNull(i)?.takeIf { it >= 0 } ?: 0

    private fun dispatch(f: Char) {
        if (priv == '?') {
            when (f) { 'h' -> params.forEach { mode(it, true) }; 'l' -> params.forEach { mode(it, false) } }
            return
        }
        if (priv == '>' || priv == '=' || priv == '<') {
            if (f == 'c' && priv == '>') reply("\u001b[>0;10;1c".toByteArray())
            return
        }
        if (inter == ' ' || inter == '!' || inter == '"' || inter == '$') {
            if (f == 'p' && inter == '!') softReset()
            return
        }
        when (f) {
            '@' -> shiftRight(screen[cy], cx, p(0))
            'A' -> { cy = (cy - p(0)).coerceAtLeast(if (cy >= top) top else 0); wrapNext = false }
            'B', 'e' -> { cy = (cy + p(0)).coerceAtMost(if (cy <= bottom) bottom else rows - 1); wrapNext = false }
            'C', 'a' -> { cx = (cx + p(0)).coerceAtMost(cols - 1); wrapNext = false }
            'D' -> { cx = (cx - p(0)).coerceAtLeast(0); wrapNext = false }
            'E' -> { cx = 0; cy = (cy + p(0)).coerceAtMost(bottom); wrapNext = false }
            'F' -> { cx = 0; cy = (cy - p(0)).coerceAtLeast(top); wrapNext = false }
            'G', '`' -> { cx = (p(0) - 1).coerceIn(0, cols - 1); wrapNext = false }
            'H', 'f' -> moveTo(p(1) - 1, p(0) - 1)
            'I' -> repeat(p(0)) { cx = minOf(cols - 1, (cx / 8 + 1) * 8) }
            'J' -> when (p0(0)) {
                0 -> { screen[cy].clear(cx, cols, bg); for (y in cy + 1 until rows) screen[y].clear(0, cols, bg) }
                1 -> { screen[cy].clear(0, cx + 1, bg); for (y in 0 until cy) screen[y].clear(0, cols, bg) }
                2 -> for (y in 0 until rows) screen[y].clear(0, cols, bg)
                3 -> scrollback.clear()
            }
            'K' -> when (p0(0)) {
                0 -> screen[cy].clear(cx, cols, bg)
                1 -> screen[cy].clear(0, cx + 1, bg)
                2 -> screen[cy].clear(0, cols, bg)
            }
            'L' -> if (cy in top..bottom) { val n = p(0).coerceAtMost(bottom - cy + 1); repeat(n) { screen.removeAt(bottom); screen.add(cy, Line(cols).also { it.clear(0, cols, bg) }) }; cx = 0 }
            'M' -> if (cy in top..bottom) { val n = p(0).coerceAtMost(bottom - cy + 1); repeat(n) { screen.removeAt(cy); screen.add(bottom, Line(cols).also { it.clear(0, cols, bg) }) }; cx = 0 }
            'P' -> {
                val l = screen[cy]; val n = p(0).coerceAtMost(cols - cx)
                for (i in cx until cols - n) { l.ch[i] = l.ch[i + n]; l.fg[i] = l.fg[i + n]; l.bg[i] = l.bg[i + n]; l.at[i] = l.at[i + n] }
                l.clear(cols - n, cols, bg)
            }
            'S' -> scrollUp(p(0))
            'T' -> scrollDown(p(0))
            'X' -> screen[cy].clear(cx, cx + p(0), bg)
            'b' -> {} // repeat last char: rare, ignored
            'c' -> reply("\u001b[?62;22c".toByteArray())
            'd' -> { cy = (p(0) - 1 + if (origin) top else 0).coerceIn(0, rows - 1); wrapNext = false }
            'g' -> {}
            'h' -> if (p0(0) == 4) insert = true
            'l' -> if (p0(0) == 4) insert = false
            'm' -> sgr()
            'n' -> when (p0(0)) {
                5 -> reply("\u001b[0n".toByteArray())
                6 -> reply("\u001b[${cy - (if (origin) top else 0) + 1};${cx + 1}R".toByteArray())
            }
            'r' -> {
                val t = p(0) - 1
                val b = (params.getOrNull(1)?.takeIf { it > 0 } ?: rows) - 1
                if (t < b && b < rows) { top = t; bottom = b } else { top = 0; bottom = rows - 1 }
                moveTo(0, 0)
            }
            's' -> saveCursor(if (altActive) savedAlt else saved)
            'u' -> restoreCursor(if (altActive) savedAlt else saved)
            't' -> if (p0(0) == 18) reply("\u001b[8;$rows;${cols}t".toByteArray())
            else -> {}
        }
    }

    private fun moveTo(x: Int, y: Int) {
        val off = if (origin) top else 0
        cx = x.coerceIn(0, cols - 1)
        cy = (y + off).coerceIn(if (origin) top else 0, if (origin) bottom else rows - 1)
        wrapNext = false
    }

    private fun mode(m: Int, on: Boolean) {
        when (m) {
            1 -> appCursor = on
            6 -> { origin = on; moveTo(0, 0) }
            7 -> autowrap = on
            25 -> cursorVisible = on
            47, 1047 -> switchScreen(on, false)
            1049 -> switchScreen(on, true)
            1048 -> if (on) saveCursor(saved) else restoreCursor(saved)
            2004 -> bracketedPaste = on
        }
    }

    private fun switchScreen(toAlt: Boolean, save: Boolean) {
        if (toAlt == altActive) return
        if (toAlt) {
            if (save) saveCursor(saved)
            alt = MutableList(rows) { Line(cols) }
            screen = alt
        } else {
            screen = main
            if (save) restoreCursor(saved)
        }
        top = 0; bottom = rows - 1
    }

    private fun saveCursor(into: IntArray) {
        into[0] = cx; into[1] = cy; into[2] = fg; into[3] = bg; into[4] = at
    }

    private fun restoreCursor(from: IntArray) {
        cx = from[0].coerceIn(0, cols - 1); cy = from[1].coerceIn(0, rows - 1); fg = from[2]; bg = from[3]; at = from[4]
        wrapNext = false
    }

    private fun sgr() {
        var i = 0
        if (params.isEmpty()) params.add(0)
        while (i < params.size) {
            val v = params[i].coerceAtLeast(0)
            when (v) {
                0 -> { fg = DEFAULT; bg = DEFAULT; at = 0 }
                1 -> at = at or BOLD
                2 -> at = at or DIM
                3 -> at = at or ITALIC
                4 -> at = at or UNDERLINE
                5, 6 -> {}
                7 -> at = at or INVERSE
                8 -> at = at or HIDDEN
                9 -> at = at or STRIKE
                21, 22 -> at = at and (BOLD or DIM).inv()
                23 -> at = at and ITALIC.inv()
                24 -> at = at and UNDERLINE.inv()
                27 -> at = at and INVERSE.inv()
                28 -> at = at and HIDDEN.inv()
                29 -> at = at and STRIKE.inv()
                in 30..37 -> fg = v - 30
                39 -> fg = DEFAULT
                in 40..47 -> bg = v - 40
                49 -> bg = DEFAULT
                in 90..97 -> fg = v - 90 + 8
                in 100..107 -> bg = v - 100 + 8
                38, 48 -> {
                    val mode = params.getOrNull(i + 1)
                    var col = DEFAULT
                    if (mode == 5) { col = (params.getOrNull(i + 2) ?: 0).coerceIn(0, 255); i += 2 }
                    else if (mode == 2) {
                        // 38;2;r;g;b (or 38:2::r:g:b with an empty colour space id)
                        val skip = if (params.size - i >= 6 && params[i + 2] < 0) 1 else 0
                        val r = (params.getOrNull(i + 2 + skip) ?: 0).coerceIn(0, 255)
                        val g = (params.getOrNull(i + 3 + skip) ?: 0).coerceIn(0, 255)
                        val b = (params.getOrNull(i + 4 + skip) ?: 0).coerceIn(0, 255)
                        col = RGB or (r shl 16) or (g shl 8) or b
                        i += 4 + skip
                    }
                    if (v == 38) fg = col else bg = col
                }
            }
            i++
        }
    }

    private fun softReset() {
        cursorVisible = true; appCursor = false; appKeypad = false; insert = false; origin = false; autowrap = true
        top = 0; bottom = rows - 1; fg = DEFAULT; bg = DEFAULT; at = 0; lineCharset = false
    }

    @Synchronized fun reset() {
        softReset()
        main = MutableList(rows) { Line(cols) }
        alt = MutableList(rows) { Line(cols) }
        screen = main
        scrollback.clear()
        cx = 0; cy = 0; wrapNext = false; bracketedPaste = false
        version++
    }

    @Synchronized fun resize(newCols: Int, newRows: Int) {
        if (newCols == cols && newRows == rows || newCols < 2 || newRows < 2) return
        fun fit(list: MutableList<Line>, keepCursor: Boolean): MutableList<Line> {
            var l = list.map { it.resized(newCols) }.toMutableList()
            if (l.size > newRows) {
                // drop lines from the top (into scrollback for the main screen), but not past the cursor
                var drop = l.size - newRows
                if (keepCursor) {
                    val below = (l.size - 1 - cy).coerceAtLeast(0)
                    val trimBottom = minOf(drop, below)
                    repeat(trimBottom) { l.removeAt(l.size - 1) }
                    drop -= trimBottom
                }
                repeat(drop) {
                    val gone = l.removeAt(0)
                    if (list === main) scrollback.addLast(gone)
                    if (keepCursor) cy--
                }
            }
            while (l.size < newRows) {
                if (list === main && keepCursor && scrollback.isNotEmpty() && l.size < newRows) {
                    l.add(0, scrollback.removeLast().resized(newCols)); cy++
                } else l.add(Line(newCols))
            }
            return l
        }
        val wasAlt = altActive
        main = fit(main, !wasAlt)
        alt = fit(alt, wasAlt)
        screen = if (wasAlt) alt else main
        for (i in scrollback.indices) if (scrollback[i].size != newCols) scrollback[i] = scrollback[i].resized(newCols)
        cols = newCols; rows = newRows
        top = 0; bottom = rows - 1
        cx = cx.coerceIn(0, cols - 1); cy = cy.coerceIn(0, rows - 1)
        wrapNext = false
        version++
    }

    /** Line y of the view, where negative y reaches into the scrollback. */
    @Synchronized fun lineAt(y: Int): Line? = if (y >= 0) screen.getOrNull(y) else scrollback.getOrNull(scrollback.size + y)

    @Synchronized fun screenText(): String = screen.joinToString("\n") { it.text() }

    /** Text between two cells (inclusive), lines may be in the scrollback (negative y). */
    @Synchronized fun textBetween(x1: Int, y1: Int, x2: Int, y2: Int): String {
        val sb = StringBuilder()
        for (y in y1..y2) {
            val l = lineAt(y) ?: continue
            val a = if (y == y1) x1 else 0
            val b = if (y == y2) x2 else l.size - 1
            val part = StringBuilder()
            for (x in a.coerceAtLeast(0)..b.coerceAtMost(l.size - 1)) if (l.ch[x] != WIDE_TAIL) part.appendCodePoint(l.ch[x])
            sb.append(if (y == y2 && b < l.size - 1) part else part.toString().trimEnd())
            if (y != y2 && !l.wrapped) sb.append('\n')
        }
        return sb.toString()
    }
}

/** Bytes to send for keys and pasted text. */
object VtKeys {
    fun arrow(vt: Vt, k: Char): ByteArray = (if (vt.appCursor) "\u001bO$k" else "\u001b[$k").toByteArray()

    fun named(vt: Vt, name: String): ByteArray = when (name) {
        "up" -> arrow(vt, 'A'); "down" -> arrow(vt, 'B'); "right" -> arrow(vt, 'C'); "left" -> arrow(vt, 'D')
        "home" -> (if (vt.appCursor) "\u001bOH" else "\u001b[H").toByteArray()
        "end" -> (if (vt.appCursor) "\u001bOF" else "\u001b[F").toByteArray()
        "pgup" -> "\u001b[5~".toByteArray(); "pgdn" -> "\u001b[6~".toByteArray()
        "ins" -> "\u001b[2~".toByteArray(); "del" -> "\u001b[3~".toByteArray()
        "esc" -> byteArrayOf(27); "tab" -> byteArrayOf(9); "enter" -> byteArrayOf(13); "backspace" -> byteArrayOf(127)
        "f1" -> "\u001bOP".toByteArray(); "f2" -> "\u001bOQ".toByteArray(); "f3" -> "\u001bOR".toByteArray(); "f4" -> "\u001bOS".toByteArray()
        "f5" -> "\u001b[15~".toByteArray(); "f6" -> "\u001b[17~".toByteArray(); "f7" -> "\u001b[18~".toByteArray()
        "f8" -> "\u001b[19~".toByteArray(); "f9" -> "\u001b[20~".toByteArray(); "f10" -> "\u001b[21~".toByteArray()
        "f11" -> "\u001b[23~".toByteArray(); "f12" -> "\u001b[24~".toByteArray()
        else -> ByteArray(0)
    }

    /** Ctrl+letter and friends. */
    fun ctrl(c: Char): ByteArray? = when (val l = c.lowercaseChar()) {
        in 'a'..'z' -> byteArrayOf((l - 'a' + 1).toByte())
        ' ', '@', '2' -> byteArrayOf(0)
        '[', '3' -> byteArrayOf(27)
        '\\', '4' -> byteArrayOf(28)
        ']', '5' -> byteArrayOf(29)
        '^', '6' -> byteArrayOf(30)
        '_', '-', '7' -> byteArrayOf(31)
        '?', '8' -> byteArrayOf(127)
        else -> null
    }

    fun paste(vt: Vt, text: String): ByteArray {
        val t = text.replace("\r\n", "\r").replace('\n', '\r')
        return (if (vt.bracketedPaste) "\u001b[200~$t\u001b[201~" else t).toByteArray()
    }
}

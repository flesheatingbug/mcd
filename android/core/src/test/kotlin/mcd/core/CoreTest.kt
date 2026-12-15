package mcd.core

import com.google.zxing.BinaryBitmap
import com.google.zxing.MultiFormatReader
import com.google.zxing.client.j2se.BufferedImageLuminanceSource
import com.google.zxing.common.HybridBinarizer
import org.json.JSONObject
import java.awt.image.BufferedImage
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class VtTest {
    @Test fun basicText() {
        val vt = Vt(20, 5)
        vt.feed("hello\r\nworld\u001b[1;31m!\u001b[0m".toByteArray())
        assertEquals("hello\nworld!\n\n\n", vt.screenText())
        assertEquals(1, vt.lineAt(1)!!.fg[5])
    }

    @Test fun scrollAndClear() {
        val vt = Vt(10, 3)
        vt.feed("1\r\n2\r\n3\r\n4".toByteArray())
        assertEquals("2\n3\n4", vt.screenText())
        assertEquals("1", vt.scrollback.last().text())
        vt.feed("\u001b[2J\u001b[Hx".toByteArray())
        assertEquals("x\n\n", vt.screenText())
    }

    @Test fun wrapWideAndAltScreen() {
        val vt = Vt(4, 3)
        vt.feed("abcdef".toByteArray())
        assertEquals("abcd\nef\n", vt.screenText())
        vt.feed("\u001b[?1049h\u001b[Hzz".toByteArray())
        assertEquals("zz\n\n", vt.screenText())
        vt.feed("\u001b[?1049l".toByteArray())
        assertEquals("abcd\nef\n", vt.screenText())
        val w = Vt(6, 2)
        w.feed("a日本".toByteArray())
        assertEquals("a日本", w.lineAt(0)!!.text())
    }

    @Test fun cursorReport() {
        var got = ""
        val vt = Vt(10, 5) { got = String(it) }
        vt.feed("\u001b[3;4H\u001b[6n".toByteArray())
        assertEquals("\u001b[3;4R", got)
    }

    @Test fun links() {
        val p = McdLink.parse("mcd://pair?r=https%3A%2F%2Fmcd.example.com&c=1234-5678")
        assertEquals(McdLink.JoinRelay("https://mcd.example.com", "1234-5678"), p)
        val h = McdLink.parse("mcd://host?r=&a=10.0.0.2%3A7420&f=a29e38&c=123456&n=box") as McdLink.PairHost
        assertEquals(null, h.relay); assertEquals("A2:9E:38", h.fingerprint); assertEquals("10.0.0.2:7420", h.address)
        assertEquals(McdLink.ApproveClient("http://x", "0123456789abcdef", "000111"), McdLink.parse("mcd://link?r=http://x&i=0123456789abcdef&k=000111"))
        assertEquals(null, McdLink.parse("https://example.com"))
        assertEquals("10.0.0.2" to 7420, Endpoint("10.0.0.2").hostPort())
        assertEquals("fe80::1" to 99, Endpoint("[fe80::1]:99").hostPort())
        assertEquals("http://192.168.1.10:7421", RelayApi.normUrl("192.168.1.10:7421"))
        assertEquals("http://box:7421", RelayApi.normUrl("box:7421"))
        assertEquals("https://mcd.example.com", RelayApi.normUrl("mcd.example.com/"))
        assertEquals("http://x.example", RelayApi.normUrl("http://x.example"))
    }
}

/** Runs against a live relay with one host (see android/README.md). Skipped when MCD_TEST_RELAY is not set. */
class LiveTest {
    private val relayUrl = System.getenv("MCD_TEST_RELAY")
    private val user = System.getenv("MCD_TEST_USER") ?: "admin"
    private val pass = System.getenv("MCD_TEST_PASS") ?: ""

    private fun decodeSvgQr(svg: String): String {
        val n = Regex("viewBox=\"0 0 (\\d+) (\\d+)\"").find(svg)!!.groupValues[1].toInt()
        val scale = 6
        val img = BufferedImage(n * scale, n * scale, BufferedImage.TYPE_INT_RGB)
        val g = img.createGraphics()
        g.color = java.awt.Color.WHITE; g.fillRect(0, 0, n * scale, n * scale); g.color = java.awt.Color.BLACK
        for (m in Regex("M(\\d+) (\\d+)h(\\d+)v1").findAll(svg)) {
            val (x, y, w) = m.destructured
            g.fillRect(x.toInt() * scale, y.toInt() * scale, w.toInt() * scale, scale)
        }
        val bmp = BinaryBitmap(HybridBinarizer(BufferedImageLuminanceSource(img)))
        return MultiFormatReader().decode(bmp).text
    }

    @Test fun relayHostAndTerminal() {
        if (relayUrl == null) return
        val login = RelayApi(relayUrl).login(user, pass, "kotlin test")
        val relay = RelayApi(relayUrl, login.getString("token"))
        val hosts = relay.me().getJSONArray("hosts")
        assertTrue(hosts.length() > 0, "the relay has no hosts")
        val h = hosts.getJSONObject(0)

        // pair end to end through the tunnel
        val (ep, _) = relay.addHost(h.getInt("id"), "kotlin test")
        val c = HostClient(ep)
        val info = c.get("/api/info")
        println("host: ${info.getString("hostname")} ${info.getJSONObject("os").getString("pretty")} account=${info.optJSONObject("account")}")
        val home = info.getString("home")
        val list = c.get("/api/fs/list", mapOf("path" to home))
        assertEquals(home, list.getString("path"))
        val p = "$home/.mcd-android-test.txt"
        c.writeBytes(p, "hej från android ✓".toByteArray())
        assertEquals("hej från android ✓", String(c.readBytes(p)))
        val big = ByteArray(3_000_000) { (it % 251).toByte() }
        c.upload(p, big.inputStream(), big.size.toLong())
        val out = java.io.ByteArrayOutputStream()
        c.download(p, out)
        assertTrue(big.contentEquals(out.toByteArray()))
        c.post("/api/fs/delete", "path" to p)
        repeat(20) { c.get("/api/fs/places") } // kept-alive connections

        // terminal through the tunnel, into the emulator
        val vt = Vt(80, 24)
        val t = c.openTerminal(80, 24)
        t.write("echo mcd-\$((6*7))\r".toByteArray())
        val deadline = System.currentTimeMillis() + 10000
        while (System.currentTimeMillis() < deadline && "mcd-42" !in vt.screenText()) {
            val f = t.read() ?: break
            if (f.first == 'd') vt.feed(f.second)
        }
        t.write("exit\r".toByteArray())
        t.close()
        assertTrue("mcd-42" in vt.screenText(), vt.screenText())

        // wrong pin is refused
        val bad = HostClient(ep.copy(fingerprint = "00".repeat(32)))
        val e = runCatching { bad.get("/api/info") }.exceptionOrNull()
        assertTrue(e is HostException && e.status == 495, "$e")
        c.close()
    }

    @Test fun httpsToPlainRelay() {
        if (relayUrl == null) return
        val e = runCatching { RelayApi(relayUrl.replace("http://", "https://")).me() }.exceptionOrNull()
        assertTrue(e is RelayApi.RelayException && "does not speak https" in (e.message ?: ""), "$e")
    }

    @Test fun approveAnotherClientByQr() {
        if (relayUrl == null) return
        val phone = RelayApi(relayUrl, RelayApi(relayUrl).login(user, pass, "phone").getString("token"))
        val start = RelayApi(relayUrl).linkStart("laptop", "linux")
        // the QR code the relay draws scans with ZXing (the library the app uses) and parses as a link
        val text = decodeSvgQr(start.getString("qr"))
        assertEquals(start.getString("uri"), text)
        val link = McdLink.parse(text) as McdLink.ApproveClient
        val who = phone.linkView(link.id, link.check)
        assertEquals("laptop", who.getString("device"))
        assertEquals("pending", RelayApi(relayUrl).linkPoll(start.getString("id"), start.getString("secret")).getString("status"))
        phone.linkAnswer(link.id, link.check, true)
        val done = RelayApi(relayUrl).linkPoll(start.getString("id"), start.getString("secret"))
        assertEquals("approved", done.getString("status"))
        val laptop = RelayApi(relayUrl, done.getString("token"))
        assertNotNull(laptop.me().getJSONArray("hosts"))
        laptop.logout()
        phone.logout()
    }

    @Test fun directPairing() {
        if (relayUrl == null) return
        val relay = RelayApi(relayUrl, RelayApi(relayUrl).login(user, pass, "direct").getString("token"))
        val h = relay.me().getJSONArray("hosts").getJSONObject(0)
        val code = relay.hostPairCode(h.getInt("id"))
        val (fp, hello) = HostClient.probe(code.getString("address"))
        assertEquals(code.getString("fingerprint"), fp)
        println("hello: $hello")
        val ep = HostClient.pair(code.getString("address"), fp, code.getString("code"), "direct test")
        val c = HostClient(ep)
        assertTrue(c.get("/api/processes").getJSONArray("processes").length() > 0)
        c.close()
        relay.logout()
    }

    @Suppress("unused") private fun j(s: String) = JSONObject(s)
}

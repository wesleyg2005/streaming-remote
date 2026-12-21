package com.wgproductions.streamingremote

import org.json.JSONArray
import org.json.JSONObject
import org.w3c.dom.Element
import java.io.ByteArrayInputStream
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import javax.xml.parsers.DocumentBuilderFactory

class PlayerError(message: String) : Exception(message)

/** Talks to a streaming player over ECP (HTTP, port 8060). Call from a background thread. */
object PlayerClient {
    private const val ECP_PORT = 8060
    private const val TIMEOUT_MS = 4000

    val VALID_KEYS = setOf(
        "Home", "Rev", "Fwd", "Play", "Select", "Left", "Right", "Down", "Up", "Back",
        "InstantReplay", "Info", "Backspace", "Search", "Enter", "FindRemote",
        "VolumeDown", "VolumeUp", "VolumeMute", "Power", "PowerOff", "PowerOn",
        "ChannelUp", "ChannelDown", "InputTuner", "InputHDMI1", "InputHDMI2",
        "InputHDMI3", "InputHDMI4", "InputAV1",
    )

    class Reply(val body: ByteArray, val contentType: String)

    private fun baseUrl(target: String): String {
        var t = target.trim()
        if (t.isEmpty()) throw PlayerError("No player IP set")
        if (t.startsWith("http://") || t.startsWith("https://")) t = URL(t).authority
        if (!t.contains(":")) t = "$t:$ECP_PORT"
        return "http://$t"
    }

    private fun enc(s: String): String = URLEncoder.encode(s, "UTF-8").replace("+", "%20")

    fun ecp(target: String, path: String, post: Boolean = false): Reply {
        val url = baseUrl(target) + path
        val conn = try {
            URL(url).openConnection() as HttpURLConnection
        } catch (e: Exception) {
            throw PlayerError("Bad address: $target")
        }
        try {
            conn.connectTimeout = TIMEOUT_MS
            conn.readTimeout = TIMEOUT_MS
            conn.useCaches = false
            if (post) {
                conn.requestMethod = "POST"
                conn.doOutput = true
                conn.setFixedLengthStreamingMode(0)
                conn.outputStream.close()
            }
            val code = conn.responseCode
            if (code >= 400) {
                val msg = conn.errorStream?.use { it.readBytes().toString(Charsets.UTF_8).trim() } ?: ""
                if (code == 403) throw PlayerError("Player refused the command (403). Check its mobile-app control setting. $msg")
                throw PlayerError("Player returned HTTP $code $msg")
            }
            val body = conn.inputStream.use { it.readBytes() }
            return Reply(body, conn.contentType ?: "")
        } catch (e: PlayerError) {
            throw e
        } catch (e: IOException) {
            throw PlayerError("Can't reach the player at $url (${e.message ?: e.javaClass.simpleName})")
        } finally {
            conn.disconnect()
        }
    }

    private fun xml(body: ByteArray): Element = try {
        DocumentBuilderFactory.newInstance().newDocumentBuilder()
            .parse(ByteArrayInputStream(body)).documentElement
    } catch (e: Exception) {
        throw PlayerError("The device at that address didn't answer like a streaming player")
    }

    private fun Element.text(tag: String): String =
        getElementsByTagName(tag).item(0)?.textContent?.trim() ?: ""

    fun keypress(target: String, key: String) {
        if (key !in VALID_KEYS) throw PlayerError("Unknown key: $key")
        ecp(target, "/keypress/$key", post = true)
    }

    fun sendText(target: String, text: String) {
        var i = 0
        while (i < text.length) {
            val cp = text.codePointAt(i)
            val ch = String(Character.toChars(cp))
            ecp(target, "/keypress/Lit_" + enc(ch), post = true)
            i += Character.charCount(cp)
        }
    }

    fun launch(target: String, id: String) {
        ecp(target, "/launch/" + enc(id), post = true)
    }

    fun deviceInfo(target: String): JSONObject {
        val r = xml(ecp(target, "/query/device-info").body)
        val name = listOf("user-device-name", "friendly-device-name", "default-device-name")
            .map { r.text(it) }.firstOrNull { it.isNotEmpty() } ?: ""
        return JSONObject()
            .put("name", name)
            .put("model", listOf(r.text("model-name"), r.text("model-number")).filter { it.isNotEmpty() }.joinToString(" "))
            .put("serial", r.text("serial-number"))
            .put("software", listOf(r.text("software-version"), r.text("software-build")).filter { it.isNotEmpty() }.joinToString(" build "))
            .put("isTv", r.text("is-tv") == "true")
            .put("power", r.text("power-mode"))
            .put("network", r.text("network-type"))
            .put("ip", target)
    }

    fun listApps(target: String): JSONArray {
        val r = xml(ecp(target, "/query/apps").body)
        val out = JSONArray()
        val nodes = r.getElementsByTagName("app")
        for (i in 0 until nodes.length) {
            val a = nodes.item(i) as Element
            out.put(JSONObject().put("id", a.getAttribute("id"))
                .put("name", a.textContent.trim()).put("type", a.getAttribute("type")))
        }
        return out
    }

    fun activeApp(target: String): JSONObject {
        val r = xml(ecp(target, "/query/active-app").body)
        val a = r.getElementsByTagName("app").item(0) as Element?
            ?: return JSONObject().put("id", "").put("name", "")
        return JSONObject().put("id", a.getAttribute("id")).put("name", a.textContent.trim())
    }

    fun icon(target: String, id: String): Reply = ecp(target, "/query/icon/" + enc(id))
}

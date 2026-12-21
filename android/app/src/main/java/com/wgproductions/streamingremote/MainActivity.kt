package com.wgproductions.streamingremote

import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.view.HapticFeedbackConstants
import android.view.WindowInsets
import android.view.WindowManager
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayInputStream

/**
 * Shows the shared remote screen (assets/index.html) in a WebView and answers its
 * /api/... calls here in Kotlin, sending the commands straight to the player.
 */
class MainActivity : Activity() {

    companion object {
        // Reserved host that never resolves on the network; everything for it is served by this app.
        private const val HOST = "appassets.androidplatform.net"
        private const val PREFS = "streaming_remote"
    }

    private lateinit var web: WebView
    private val prefs by lazy { getSharedPreferences(PREFS, Context.MODE_PRIVATE) }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)

        val root = FrameLayout(this)
        root.setBackgroundColor(Color.parseColor("#0f1115"))
        web = WebView(this)
        web.setBackgroundColor(Color.parseColor("#0f1115"))
        root.addView(web, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
        setContentView(root)

        // Keep content clear of the status bar, nav bar and on-screen keyboard (edge-to-edge on Android 15).
        root.setOnApplyWindowInsetsListener { v, insets ->
            if (Build.VERSION.SDK_INT >= 30) {
                val b = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                v.setPadding(b.left, b.top, b.right, b.bottom)
            } else {
                @Suppress("DEPRECATION")
                v.setPadding(insets.systemWindowInsetLeft, insets.systemWindowInsetTop,
                    insets.systemWindowInsetRight, insets.systemWindowInsetBottom)
            }
            insets
        }

        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.webViewClient = object : WebViewClient() {
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
                if (request.url.host != HOST) return null
                return handle(request.url)
            }

            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean =
                request.url.host != HOST
        }
        if (savedInstanceState == null) web.loadUrl("https://$HOST/index.html")
        else web.restoreState(savedInstanceState)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        web.saveState(outState)
    }

    // ------------------------------------------------------------------ settings
    private var currentIp: String
        get() = prefs.getString("ip", "") ?: ""
        set(v) { prefs.edit().putString("ip", v).apply() }

    private fun recent(): JSONArray = try {
        JSONArray(prefs.getString("recent", "[]"))
    } catch (e: Exception) { JSONArray() }

    private fun remember(ip: String): JSONArray {
        val old = recent()
        val list = JSONArray().put(ip)
        for (i in 0 until old.length()) {
            val r = old.optString(i)
            if (r != ip && list.length() < 8) list.put(r)
        }
        prefs.edit().putString("ip", ip).putString("recent", list.toString()).apply()
        return list
    }

    private fun target(): String = currentIp.ifEmpty { throw PlayerError("No player IP set - enter one and press Connect") }

    // ------------------------------------------------------------------ request handling (background thread)
    private fun handle(url: Uri): WebResourceResponse {
        val q = { name: String -> url.getQueryParameter(name) ?: "" }
        return try {
            when (url.path ?: "/") {
                "/", "/index.html" -> WebResourceResponse("text/html", "utf-8", assets.open("index.html"))
                "/api/config" -> json(JSONObject().put("ip", currentIp).put("recent", recent())
                    .put("version", appVersion()))
                "/api/target" -> {
                    val ip = q("ip").trim()
                    val info = PlayerClient.deviceInfo(ip)
                    val list = remember(ip)
                    json(JSONObject().put("ok", true).put("info", info).put("recent", list))
                }
                "/api/info" -> json(PlayerClient.deviceInfo(target()))
                "/api/apps" -> json(JSONObject().put("apps", PlayerClient.listApps(target())))
                "/api/active" -> json(PlayerClient.activeApp(target()))
                "/api/key" -> {
                    haptic()
                    PlayerClient.keypress(target(), q("key"))
                    json(JSONObject().put("ok", true))
                }
                "/api/text" -> {
                    PlayerClient.sendText(target(), q("text"))
                    json(JSONObject().put("ok", true))
                }
                "/api/launch" -> {
                    haptic()
                    PlayerClient.launch(target(), q("id"))
                    json(JSONObject().put("ok", true))
                }
                "/api/icon" -> {
                    val r = PlayerClient.icon(target(), q("id"))
                    val mime = r.contentType.substringBefore(";").ifEmpty { "image/png" }
                    WebResourceResponse(mime, null, 200, "OK",
                        mapOf("Cache-Control" to "max-age=86400"), ByteArrayInputStream(r.body))
                }
                else -> json(JSONObject().put("error", "Not found"), 404)
            }
        } catch (e: PlayerError) {
            json(JSONObject().put("error", e.message), 502)
        } catch (e: Exception) {
            json(JSONObject().put("error", e.message ?: e.javaClass.simpleName), 500)
        }
    }

    private fun json(obj: JSONObject, code: Int = 200): WebResourceResponse {
        val reason = when (code) { 200 -> "OK"; 404 -> "Not Found"; 502 -> "Bad Gateway"; else -> "Error" }
        return WebResourceResponse("application/json", "utf-8", code, reason,
            mapOf("Cache-Control" to "no-store"),
            ByteArrayInputStream(obj.toString().toByteArray(Charsets.UTF_8)))
    }

    private fun haptic() {
        web.post { web.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP) }
    }

    private fun appVersion(): String = try {
        packageManager.getPackageInfo(packageName, 0).versionName ?: ""
    } catch (e: Exception) { "" }
}

package dev.plugtest

import android.annotation.SuppressLint
import android.content.Context
import android.view.View
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.webkit.WebViewAssetLoader
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException

/** Serves the repo's web frontend from assets/plugtest/web over https://appassets.androidplatform.net/. */
class WebViewBackend(
    private val context: Context,
    private val config: JSONObject,
) : PluginBackend {
    override val kind = "webview"
    private val entry: String get() = config.optJSONObject("embedded")?.optString("entry", "index.html") ?: "index.html"
    val url: String get() = "https://appassets.androidplatform.net/$entry"

    override fun listTools(): JSONArray = JSONArray()
        .put(tool("open_ui", "Return the URL of the bundled web UI. Host apps show it with createView()."))
        .put(tool("list_assets", "List the bundled web files."))

    override fun invoke(name: String, args: JSONObject): Any? = when (name) {
        "open_ui" -> JSONObject().put("url", url)
        "list_assets" -> JSONArray(listAssets("plugtest/web"))
        else -> throw PlugtestException("unknown tool $name")
    }

    private fun listAssets(dir: String): List<String> {
        val names = context.assets.list(dir) ?: return emptyList()
        return names.flatMap { n ->
            val child = "$dir/$n"
            val sub = context.assets.list(child)
            if (sub.isNullOrEmpty()) listOf(child.removePrefix("plugtest/web/")) else listAssets(child)
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun createView(context: Context): View {
        val assets = context.assets
        val handler = WebViewAssetLoader.PathHandler { path ->
            val p = if (path.isEmpty() || path.endsWith("/")) path + "index.html" else path
            try {
                WebResourceResponse(mime(p), null, assets.open("plugtest/web/$p"))
            } catch (e: IOException) {
                null
            }
        }
        val loader = WebViewAssetLoader.Builder().addPathHandler("/", handler).build()
        val startUrl = url
        return WebView(context).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            webViewClient = object : WebViewClient() {
                override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
                    loader.shouldInterceptRequest(request.url)
            }
            loadUrl(startUrl)
        }
    }

    private fun mime(path: String): String = when (path.substringAfterLast('.', "").lowercase()) {
        "html", "htm" -> "text/html"
        "js", "mjs" -> "text/javascript"
        "css" -> "text/css"
        "json", "webmanifest" -> "application/json"
        "svg" -> "image/svg+xml"
        "png" -> "image/png"
        "jpg", "jpeg" -> "image/jpeg"
        "gif" -> "image/gif"
        "webp" -> "image/webp"
        "wasm" -> "application/wasm"
        "ico" -> "image/x-icon"
        "woff2" -> "font/woff2"
        else -> "application/octet-stream"
    }
}

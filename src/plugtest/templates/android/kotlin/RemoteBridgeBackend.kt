package dev.plugtest

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

/**
 * Talks MCP-style JSON-RPC over HTTP to plugtest_bridge.py running next to the repo on a PC/server.
 * Settings: bridge_url (default http://127.0.0.1:8787, use "adb reverse tcp:8787 tcp:8787"),
 * bridge_token (Bearer token, required when the bridge listens beyond loopback), timeout_ms.
 */
class RemoteBridgeBackend(
    @Suppress("unused") private val context: Context,
    private val config: JSONObject,
) : PluginBackend {
    override val kind = "remote-bridge"
    private var nextId = 1
    var serverInfo: JSONObject? = null
        private set

    private val settings: JSONObject get() = config.optJSONObject("settings") ?: JSONObject()
    private val baseUrl: String get() = settings.optString("bridge_url", "http://127.0.0.1:8787").trimEnd('/')

    override fun start() {
        val params = JSONObject()
            .put("protocolVersion", "2024-11-05")
            .put("capabilities", JSONObject())
            .put("clientInfo", JSONObject().put("name", "plugtest-android").put("version", "0.1.0"))
        serverInfo = rpc("initialize", params) as? JSONObject
    }

    override fun listTools(): JSONArray =
        (rpc("tools/list", JSONObject()) as? JSONObject)?.optJSONArray("tools") ?: JSONArray()

    override fun invoke(name: String, args: JSONObject): Any? {
        val result = rpc("tools/call", JSONObject().put("name", name).put("arguments", args)) as? JSONObject
            ?: throw PlugtestException("bridge returned no result for $name")
        if (result.optBoolean("isError")) {
            throw PlugtestException("tool $name failed: " + result.optJSONArray("content")?.toString())
        }
        return result
    }

    @Synchronized
    private fun rpc(method: String, params: JSONObject): Any {
        val body = JSONObject().put("jsonrpc", "2.0").put("id", nextId++).put("method", method).put("params", params)
        val conn = try {
            URL("$baseUrl/mcp").openConnection() as HttpURLConnection
        } catch (e: IOException) {
            throw PlugtestException("bad bridge_url $baseUrl", e)
        }
        try {
            conn.requestMethod = "POST"
            conn.connectTimeout = 5000
            conn.readTimeout = settings.optInt("timeout_ms", 60000)
            conn.doOutput = true
            conn.setRequestProperty("Content-Type", "application/json")
            val token = settings.optString("bridge_token")
            if (token.isNotEmpty()) conn.setRequestProperty("Authorization", "Bearer $token")
            conn.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            val code = conn.responseCode
            val stream = if (code < 400) conn.inputStream else conn.errorStream
            val text = stream?.bufferedReader()?.use { it.readText() } ?: ""
            if (code >= 400) throw PlugtestException("bridge HTTP $code: ${text.take(300)}")
            val resp = JSONObject(text)
            if (resp.has("error")) throw PlugtestException("bridge error: " + resp.get("error"))
            return resp.opt("result") ?: JSONObject.NULL
        } catch (e: IOException) {
            throw PlugtestException(
                "cannot reach the bridge at $baseUrl. Is plugtest_bridge.py running? " +
                    "For USB use: adb reverse tcp:8787 tcp:8787",
                e,
            )
        } finally {
            conn.disconnect()
        }
    }
}

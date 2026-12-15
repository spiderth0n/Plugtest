package dev.plugtest

import android.content.Context
import android.view.View
import org.json.JSONArray
import org.json.JSONObject

/**
 * The uniform API every Plugtest-generated plugin exposes, whatever strategy backs it.
 *
 * All methods take and return JSON strings so they are easy to call from any host app.
 * Calls block and may touch the network or a script engine: call them off the main thread.
 */
class PlugtestPlugin @JvmOverloads constructor(
    context: Context,
    overrides: Map<String, String> = emptyMap(),
) {
    private val appContext: Context = context.applicationContext
    private val config: JSONObject = PlugtestConfig.load(appContext, overrides)
    private val backend: PluginBackend = Backends.create(appContext, config)

    @Volatile
    var isStarted: Boolean = false
        private set

    /** Plugin metadata: name, strategy, source repo, licence, permissions, settings (secrets redacted). */
    fun describe(): String {
        val out = JSONObject()
        for (key in listOf("name", "slug", "strategy", "family", "source", "license", "verdict", "plugtest")) {
            if (config.has(key)) out.put(key, config.get(key))
        }
        out.put("permissions", config.optJSONArray("permissions") ?: JSONArray())
        val settings = JSONObject(config.optJSONObject("settings")?.toString() ?: "{}")
        if (settings.optString("bridge_token").isNotEmpty()) settings.put("bridge_token", "***")
        out.put("settings", settings)
        out.put("backend", backend.kind)
        out.put("started", isStarted)
        return out.toString()
    }

    /** MCP-style tool list: a JSON array of {name, description, inputSchema}. */
    fun listTools(): String {
        ensureStarted()
        return backend.listTools().toString()
    }

    /** Invoke a tool with a JSON object of arguments; returns the result as JSON text. */
    fun invoke(name: String, jsonArgs: String): String {
        ensureStarted()
        val args = if (jsonArgs.isBlank()) JSONObject() else JSONObject(jsonArgs)
        return toJson(backend.invoke(name, args))
    }

    @Synchronized
    fun start() {
        if (!isStarted) {
            backend.start()
            isStarted = true
        }
    }

    @Synchronized
    fun stop() {
        if (isStarted) {
            backend.stop()
            isStarted = false
        }
    }

    /** A view for UI strategies (WebView); null for headless backends. */
    fun createView(activityContext: Context): View? = backend.createView(activityContext)

    private fun ensureStarted() {
        if (!isStarted) start()
    }

    companion object {
        fun toJson(value: Any?): String = when (value) {
            null, JSONObject.NULL -> "null"
            is JSONObject, is JSONArray -> value.toString()
            is String -> JSONObject.quote(value)
            is Number, is Boolean -> value.toString()
            else -> JSONObject.quote(value.toString())
        }
    }
}

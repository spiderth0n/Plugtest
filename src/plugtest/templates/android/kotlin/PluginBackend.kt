package dev.plugtest

import android.content.Context
import android.view.View
import org.json.JSONArray
import org.json.JSONObject

class PlugtestException(message: String, cause: Throwable? = null) : RuntimeException(message, cause)

/** One integration strategy. PlugtestPlugin delegates to exactly one backend. */
interface PluginBackend {
    val kind: String
    fun start() {}
    fun stop() {}
    fun listTools(): JSONArray
    fun invoke(name: String, args: JSONObject): Any?
    fun createView(context: Context): View? = null
}

internal fun tool(name: String, description: String, properties: JSONObject = JSONObject(), required: JSONArray = JSONArray()): JSONObject =
    JSONObject()
        .put("name", name)
        .put("description", description)
        .put("inputSchema", JSONObject().put("type", "object").put("properties", properties).put("required", required))

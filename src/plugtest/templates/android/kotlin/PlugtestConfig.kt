package dev.plugtest

import android.content.Context
import org.json.JSONObject

/** Loads assets/plugtest/plugtest.json and applies runtime overrides to its "settings" block. */
object PlugtestConfig {
    const val ASSET = "plugtest/plugtest.json"

    fun load(context: Context, overrides: Map<String, String>): JSONObject {
        val text = context.assets.open(ASSET).bufferedReader().use { it.readText() }
        val json = JSONObject(text)
        val settings = json.optJSONObject("settings") ?: JSONObject().also { json.put("settings", it) }
        for ((key, value) in overrides) settings.put(key, value)
        return json
    }
}

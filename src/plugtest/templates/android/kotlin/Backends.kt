package dev.plugtest

import android.content.Context
import org.json.JSONObject

/** Generated: this plugin uses the @@STRATEGY@@ strategy. */
internal object Backends {
    fun create(context: Context, config: JSONObject): PluginBackend = @@BACKEND_CLASS@@(context, config)
}

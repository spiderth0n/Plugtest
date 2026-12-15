package dev.plugtest

import android.content.Context
import com.chaquo.python.PyException
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONArray
import org.json.JSONObject

/** Runs the repo's Python in-process with Chaquopy; public functions of the configured modules become tools. */
class ChaquopyBackend(
    private val context: Context,
    @Suppress("unused") private val config: JSONObject,
) : PluginBackend {
    override val kind = "python-chaquopy"

    override fun start() {
        if (!Python.isStarted()) Python.start(AndroidPlatform(context))
    }

    private fun entry() = Python.getInstance().getModule("plugtest_entry")

    override fun listTools(): JSONArray = try {
        JSONArray(entry().callAttr("list_tools_json").toString())
    } catch (e: PyException) {
        throw PlugtestException("Python error: ${e.message}", e)
    }

    override fun invoke(name: String, args: JSONObject): Any? = try {
        JSONObject(entry().callAttr("call_json", name, args.toString()).toString()).opt("value")
    } catch (e: PyException) {
        throw PlugtestException("Python error: ${e.message}", e)
    }
}

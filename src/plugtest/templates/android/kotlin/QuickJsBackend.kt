package dev.plugtest

import android.content.Context
import app.cash.quickjs.QuickJs
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.ExecutionException
import java.util.concurrent.Executors

/**
 * Runs the repo's JavaScript (bundled into assets/plugtest/js/bundle.js) inside an embedded
 * QuickJS engine. No Node APIs, no async functions: exported synchronous functions only.
 */
class QuickJsBackend(
    private val context: Context,
    @Suppress("unused") private val config: JSONObject,
) : PluginBackend {
    override val kind = "js-quickjs"
    private val thread = Executors.newSingleThreadExecutor { r -> Thread(r, "plugtest-quickjs") }
    private var engine: QuickJs? = null

    private fun <T> onEngine(block: (QuickJs) -> T): T = try {
        thread.submit<T> { block(engine ?: throw PlugtestException("plugin not started")) }.get()
    } catch (e: ExecutionException) {
        val cause = e.cause ?: e
        if (cause is PlugtestException) throw cause
        throw PlugtestException("JavaScript error: ${cause.message}", cause)
    }

    override fun start() {
        thread.submit {
            if (engine == null) {
                val source = context.assets.open("plugtest/js/bundle.js").bufferedReader().use { it.readText() }
                val js = QuickJs.create()
                js.evaluate(source, "bundle.js")
                engine = js
            }
        }.get()
    }

    override fun stop() {
        thread.submit {
            engine?.close()
            engine = null
        }.get()
    }

    override fun listTools(): JSONArray =
        JSONArray(onEngine { it.evaluate("JSON.stringify(__plugtest.list())", "list.js") as String })

    override fun invoke(name: String, args: JSONObject): Any? {
        val script = "JSON.stringify(__plugtest.call(" + JSONObject.quote(name) + "," + JSONObject.quote(args.toString()) + "))"
        val out = onEngine { it.evaluate(script, "invoke.js") as String }
        return JSONObject(out).opt("value")
    }
}

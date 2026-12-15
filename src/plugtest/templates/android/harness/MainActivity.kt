package dev.plugtest.harness

import android.app.Activity
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.text.InputType
import android.util.Log
import android.view.View
import android.widget.AdapterView
import android.widget.ArrayAdapter
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.Spinner
import android.widget.TextView
import dev.plugtest.PlugtestPlugin
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.Executors

/** Minimal harness: loads the plugin, lists its tools and lets you invoke them. */
class MainActivity : Activity() {
    private lateinit var plugin: PlugtestPlugin
    private val io = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private lateinit var output: TextView
    private lateinit var toolPicker: Spinner
    private lateinit var argsBox: EditText
    private var tools = JSONArray()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val overrides = mutableMapOf<String, String>()
        intent.getStringExtra("bridge_url")?.let { overrides["bridge_url"] = it }
        intent.getStringExtra("bridge_token")?.let { overrides["bridge_token"] = it }
        plugin = PlugtestPlugin(this, overrides)

        val pad = (12 * resources.displayMetrics.density).toInt()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(pad, pad, pad, pad)
        }
        val buttons = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        fun button(label: String, action: () -> Unit) = Button(this).apply {
            text = label
            setOnClickListener { action() }
            buttons.addView(this, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        }
        button("Describe") { run("describe") { plugin.describe() } }
        button("Tools") { refreshTools() }
        button("Invoke") { invokeSelected() }
        button("Stop") { run("stop") { plugin.stop(); "stopped" } }
        root.addView(buttons)

        toolPicker = Spinner(this)
        toolPicker.onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, id: Long) {
                argsBox.setText(skeleton(tools.optJSONObject(position)))
            }
            override fun onNothingSelected(parent: AdapterView<*>?) {}
        }
        root.addView(toolPicker)
        argsBox = EditText(this).apply {
            hint = "JSON arguments"
            setText("{}")
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            minLines = 2
        }
        root.addView(argsBox)
        output = TextView(this).apply { setTextIsSelectable(true) }
        val custom = plugin.createView(this)
        if (custom != null) {
            root.addView(ScrollView(this).apply { addView(output) }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
            root.addView(custom, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 3f))
        } else {
            root.addView(ScrollView(this).apply { addView(output) }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f))
        }
        setContentView(root)

        if (intent.getBooleanExtra("plugtest_smoke", false)) {
            smoke(intent.getStringExtra("smoke_tool"), intent.getStringExtra("smoke_args") ?: "{}")
        } else {
            refreshTools()
        }
    }

    private fun run(label: String, work: () -> String) {
        output.text = "$label..."
        io.execute {
            val text = try {
                pretty(work())
            } catch (e: Throwable) {
                "ERROR: ${e.message}"
            }
            main.post { output.text = text }
        }
    }

    private fun refreshTools() {
        io.execute {
            try {
                val list = JSONArray(plugin.listTools())
                main.post {
                    tools = list
                    val names = (0 until list.length()).map { list.getJSONObject(it).optString("name") }
                    toolPicker.adapter = ArrayAdapter(this, android.R.layout.simple_spinner_dropdown_item, names)
                    output.text = "${names.size} tool(s)\n" + pretty(list.toString())
                }
            } catch (e: Throwable) {
                main.post { output.text = "ERROR: ${e.message}" }
            }
        }
    }

    private fun invokeSelected() {
        val t = tools.optJSONObject(toolPicker.selectedItemPosition) ?: return
        val name = t.optString("name")
        val args = argsBox.text.toString()
        run("invoke $name") { plugin.invoke(name, args) }
    }

    private fun skeleton(t: JSONObject?): String {
        val props = t?.optJSONObject("inputSchema")?.optJSONObject("properties") ?: return "{}"
        val out = JSONObject()
        for (key in props.keys()) {
            out.put(key, when (props.optJSONObject(key)?.optString("type")) {
                "integer", "number" -> 0
                "boolean" -> false
                "array" -> JSONArray()
                "object" -> JSONObject()
                else -> ""
            })
        }
        return out.toString(2)
    }

    private fun pretty(text: String): String = try {
        if (text.trim().startsWith("[")) JSONArray(text).toString(2) else JSONObject(text).toString(2)
    } catch (e: Exception) {
        text
    }

    /** Used by "plugtest verify": logs PLUGTEST_SMOKE_OK or PLUGTEST_SMOKE_FAIL under tag Plugtest. */
    private fun smoke(tool: String?, args: String) {
        io.execute {
            try {
                Log.i(TAG, "PLUGTEST_SMOKE describe=" + plugin.describe())
                plugin.start()
                val list = plugin.listTools()
                Log.i(TAG, "PLUGTEST_SMOKE tools=" + JSONArray(list).length())
                if (!tool.isNullOrEmpty()) Log.i(TAG, "PLUGTEST_SMOKE invoke=" + plugin.invoke(tool, args).take(500))
                Log.i(TAG, "PLUGTEST_SMOKE_OK")
                main.post { output.text = "smoke OK\n" + pretty(list) }
            } catch (e: Throwable) {
                Log.e(TAG, "PLUGTEST_SMOKE_FAIL " + e.message, e)
                main.post { output.text = "smoke FAIL: ${e.message}" }
            }
        }
    }

    override fun onDestroy() {
        io.execute { runCatching { plugin.stop() } }
        io.shutdown()
        super.onDestroy()
    }

    companion object {
        const val TAG = "Plugtest"
    }
}

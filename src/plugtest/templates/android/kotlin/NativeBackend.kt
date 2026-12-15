package dev.plugtest

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

/**
 * Calls a native library (Rust via cargo-ndk, or C/C++ via CMake) through JNI.
 * The library implements the Plugtest C ABI: tools JSON, invoke(name, json) -> {"value"|"error"}.
 */
class NativeBackend(
    @Suppress("unused") private val context: Context,
    private val config: JSONObject,
) : PluginBackend {
    override val kind = "native-ndk"

    override fun start() {
        val lib = config.optJSONObject("embedded")?.optString("library", "plugtest_native") ?: "plugtest_native"
        try {
            System.loadLibrary(lib)
        } catch (e: UnsatisfiedLinkError) {
            throw PlugtestException("lib$lib.so missing: run the build script in native/ first", e)
        }
    }

    override fun listTools(): JSONArray = JSONArray(nativeTools())

    override fun invoke(name: String, args: JSONObject): Any? {
        val out = JSONObject(nativeInvoke(name, args.toString()))
        if (out.has("error")) throw PlugtestException(out.getString("error"))
        return out.opt("value")
    }

    private external fun nativeTools(): String
    private external fun nativeInvoke(name: String, argsJson: String): String
}

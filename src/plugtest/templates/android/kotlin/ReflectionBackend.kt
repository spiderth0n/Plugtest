package dev.plugtest

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.lang.reflect.InvocationTargetException
import java.lang.reflect.Method
import java.lang.reflect.Modifier

/**
 * Exposes public static methods (and Kotlin object members) of configured classes as tools.
 * Used for Kotlin/Java libraries and for gomobile-generated Go bindings.
 * Supported parameter types: String, Int, Long, Double, Float, Boolean.
 */
class ReflectionBackend(
    @Suppress("unused") private val context: Context,
    private val config: JSONObject,
) : PluginBackend {
    override val kind = "reflection"
    private val tools = LinkedHashMap<String, Pair<Any?, Method>>()

    override fun start() {
        tools.clear()
        val classes = config.optJSONObject("embedded")?.optJSONArray("classes") ?: JSONArray()
        val skipArr = config.optJSONObject("embedded")?.optJSONArray("skip") ?: JSONArray()
        val skip = SKIP + (0 until skipArr.length()).map { skipArr.getString(it) }
        for (i in 0 until classes.length()) {
            val className = classes.getString(i)
            val cls = try {
                Class.forName(className)
            } catch (e: ClassNotFoundException) {
                throw PlugtestException("class $className is not in the app (did the native/library build run?)", e)
            }
            val instance: Any? = try {
                cls.getField("INSTANCE").get(null)
            } catch (e: Exception) {
                null
            }
            for (m in cls.declaredMethods.sortedWith(compareBy({ it.name }, { it.parameterCount }))) {
                if (!Modifier.isPublic(m.modifiers) || m.isSynthetic || m.isBridge) continue
                if (m.name in skip || m.name.contains('$')) continue
                val isStatic = Modifier.isStatic(m.modifiers)
                if (!isStatic && instance == null) continue
                if (!m.parameterTypes.all { it in SUPPORTED }) continue
                var name = "${cls.simpleName}.${m.name}"
                if (tools.containsKey(name)) name += "_${m.parameterCount}"
                if (tools.containsKey(name)) continue
                tools[name] = Pair(if (isStatic) null else instance, m)
            }
        }
    }

    override fun listTools(): JSONArray {
        val out = JSONArray()
        for ((name, pair) in tools) {
            val m = pair.second
            val props = JSONObject()
            val required = JSONArray()
            m.parameters.forEachIndexed { i, p ->
                val pname = if (p.isNamePresent) p.name else "arg$i"
                props.put(pname, JSONObject().put("type", jsonType(m.parameterTypes[i])))
                required.put(pname)
            }
            out.put(tool(name, "${m.declaringClass.name}.${m.name} -> ${m.returnType.simpleName}", props, required))
        }
        return out
    }

    override fun invoke(name: String, args: JSONObject): Any? {
        val (target, m) = tools[name] ?: throw PlugtestException("unknown tool $name")
        val positional = args.optJSONArray("args")
        val values = arrayOfNulls<Any>(m.parameterCount)
        m.parameters.forEachIndexed { i, p ->
            val pname = if (p.isNamePresent) p.name else "arg$i"
            val raw: Any? = when {
                positional != null -> positional.opt(i)
                args.has(pname) -> args.get(pname)
                args.has("arg$i") -> args.get("arg$i")
                else -> throw PlugtestException("missing argument '$pname' for $name")
            }
            values[i] = convert(raw, m.parameterTypes[i], pname)
        }
        return try {
            val result = m.invoke(target, *values)
            if (m.returnType == Void.TYPE) JSONObject.NULL else result
        } catch (e: InvocationTargetException) {
            throw PlugtestException("$name threw: ${e.targetException}", e.targetException)
        }
    }

    private fun convert(raw: Any?, type: Class<*>, pname: String): Any? = try {
        when (type) {
            String::class.java -> raw?.toString()
            java.lang.Integer.TYPE, java.lang.Integer::class.java -> (raw as? Number)?.toInt() ?: raw.toString().toInt()
            java.lang.Long.TYPE, java.lang.Long::class.java -> (raw as? Number)?.toLong() ?: raw.toString().toLong()
            java.lang.Double.TYPE, java.lang.Double::class.java -> (raw as? Number)?.toDouble() ?: raw.toString().toDouble()
            java.lang.Float.TYPE, java.lang.Float::class.java -> (raw as? Number)?.toFloat() ?: raw.toString().toFloat()
            java.lang.Boolean.TYPE, java.lang.Boolean::class.java -> raw as? Boolean ?: raw.toString().toBooleanStrict()
            else -> throw PlugtestException("unsupported parameter type ${type.name}")
        }
    } catch (e: RuntimeException) {
        if (e is PlugtestException) throw e
        throw PlugtestException("argument '$pname' must be ${jsonType(type)}", e)
    }

    private fun jsonType(type: Class<*>): String = when (type) {
        String::class.java -> "string"
        java.lang.Boolean.TYPE, java.lang.Boolean::class.java -> "boolean"
        java.lang.Integer.TYPE, java.lang.Integer::class.java, java.lang.Long.TYPE, java.lang.Long::class.java -> "integer"
        else -> "number"
    }

    companion object {
        private val SKIP = setOf("toString", "hashCode", "equals", "main", "copy", "getClass")
        private val SUPPORTED: Set<Class<*>> = setOf(
            String::class.java,
            java.lang.Integer.TYPE, java.lang.Integer::class.java,
            java.lang.Long.TYPE, java.lang.Long::class.java,
            java.lang.Double.TYPE, java.lang.Double::class.java,
            java.lang.Float.TYPE, java.lang.Float::class.java,
            java.lang.Boolean.TYPE, java.lang.Boolean::class.java,
        )
    }
}

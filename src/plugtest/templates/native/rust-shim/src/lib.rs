//! Plugtest JNI shim for @@NAME@@ (generated skeleton: EDIT ME).
//! Build with: cargo ndk -t arm64-v8a -t x86_64 -o ../../plugin/src/main/jniLibs build --release
use jni::objects::{JClass, JString};
use jni::sys::jstring;
use jni::JNIEnv;

const TOOLS: &str = r#"[{"name":"version","description":"Shim version (replace with real tools)","inputSchema":{"type":"object","properties":{}}}]"#;

fn invoke(name: &str, _args_json: &str) -> String {
    match name {
        // Call into the repo crate here, e.g. "add" => format!("{{\"value\":{}}}", @@CRATE@@::add(1, 2)),
        "version" => r#"{"value":"plugtest-shim-0.1"}"#.to_string(),
        _ => r#"{"error":"unknown tool"}"#.to_string(),
    }
}

#[no_mangle]
pub extern "system" fn Java_dev_plugtest_NativeBackend_nativeTools(env: JNIEnv, _this: JClass) -> jstring {
    env.new_string(TOOLS).expect("jni string").into_raw()
}

#[no_mangle]
pub extern "system" fn Java_dev_plugtest_NativeBackend_nativeInvoke(
    mut env: JNIEnv, _this: JClass, name: JString, args: JString,
) -> jstring {
    let name: String = env.get_string(&name).map(|s| s.into()).unwrap_or_default();
    let args: String = env.get_string(&args).map(|s| s.into()).unwrap_or_default();
    env.new_string(invoke(&name, &args)).expect("jni string").into_raw()
}

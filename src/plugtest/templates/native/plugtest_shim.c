/*
 * Plugtest C ABI shim for @@NAME@@ (generated skeleton: EDIT ME).
 *
 * Implement three functions and wire them to the repo's real code:
 *   plugtest_tools_json()  -> static JSON array of {name, description, inputSchema}
 *   plugtest_invoke(n, a)  -> malloc'd JSON {"value": ...} or {"error": "..."}
 *   plugtest_free(p)       -> frees what plugtest_invoke returned
 * Add the repo's sources to CMakeLists.txt (see the commented add_subdirectory line).
 */
#include <stdlib.h>
#include <string.h>

const char *plugtest_tools_json(void) {
    return "[{\"name\":\"version\",\"description\":\"Shim version (replace with real tools)\","
           "\"inputSchema\":{\"type\":\"object\",\"properties\":{}}}]";
}

char *plugtest_invoke(const char *name, const char *args_json) {
    (void)args_json;
    const char *body = strcmp(name, "version") == 0 ? "{\"value\":\"plugtest-shim-0.1\"}" : "{\"error\":\"unknown tool\"}";
    char *out = malloc(strlen(body) + 1);
    if (out) strcpy(out, body);
    return out;
}

void plugtest_free(char *ptr) { free(ptr); }

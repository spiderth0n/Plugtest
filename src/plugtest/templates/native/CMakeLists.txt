cmake_minimum_required(VERSION 3.22.1)
project(plugtest_native C CXX)

add_library(plugtest_native SHARED jni_bridge.c plugtest_shim.c)
# Wire in the repo (@@NAME@@) here, for example:
# add_subdirectory(@@REPO_PATH@@ repo-build)
# target_link_libraries(plugtest_native PRIVATE <repo-target>)
target_link_libraries(plugtest_native PRIVATE log)

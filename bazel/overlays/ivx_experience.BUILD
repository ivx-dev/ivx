# Integration overlay for ivx-dev/ivx-experience at the locked commit (ivx/bazel/overlays).
# Mirrors the owner's CMakeLists.txt: same sources, flags and unit test.
load("@rules_cc//cc:defs.bzl", "cc_binary", "cc_library", "cc_test")

package(default_visibility = ["//visibility:public"])

exports_files(["simulator/replay.py", "LOCKED_SHA"])

COPTS = ["-std=c++17", "-Wall", "-Wextra", "-Wpedantic", "-Werror"]

cc_library(
    name = "policy",
    srcs = ["src/policy.cpp"],
    hdrs = ["src/policy.hpp"],
    alwayslink = True,
    copts = COPTS,
    strip_include_prefix = "src",
)

# The real L8 selector as the shared library the owner's simulator loads.
cc_binary(
    name = "libivx_policy.so",
    linkshared = True,
    deps = [":policy"],
)

cc_test(
    name = "policy_test",
    srcs = ["tests/policy_test.cpp"],
    copts = ["-std=c++17"],
    deps = [":policy"],
)

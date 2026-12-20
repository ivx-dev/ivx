# Integration overlay for ivx-dev/ivx-experience at the locked commit (ivx/bazel/overlays).
# Mirrors the owner's CMakeLists.txt: same sources, flags and unit test.
load("@rules_cc//cc:defs.bzl", "cc_library", "cc_test")

package(default_visibility = ["//visibility:public"])

exports_files(["LOCKED_SHA"])

COPTS = ["-std=c++17", "-Wall", "-Wextra", "-Wpedantic", "-Werror"]

cc_library(
    name = "policy",
    srcs = ["src/policy.cpp"],
    hdrs = ["src/policy.hpp"],
    copts = COPTS,
    strip_include_prefix = "src",
)

cc_test(
    name = "policy_test",
    srcs = ["tests/policy_test.cpp"],
    copts = ["-std=c++17"],
    deps = [":policy"],
)

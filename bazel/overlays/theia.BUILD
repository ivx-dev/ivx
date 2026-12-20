load("@rules_cc//cc:defs.bzl", "cc_library")

exports_files(["LOCKED_SHA"])

# Replace only the host-installed generator and system libnanopb dependency.
genrule(
    name = "control_pb",
    srcs = ["runtime/proto/platform_runtime/runtime.proto", "runtime/proto/platform_runtime/runtime.options"],
    outs = ["platform_runtime/runtime.pb.c", "platform_runtime/runtime.pb.h"],
    tools = ["@//bazel:protoc", "@nanopb//:plugin"],
    cmd = """
        in=$(location runtime/proto/platform_runtime/runtime.proto)
        export NANOPB_PB2_NO_REBUILD=1
        $(location @//bazel:protoc) --plugin=protoc-gen-nanopb=$(location @nanopb//:plugin) \\
            -I $$(dirname $$in) --nanopb_opt=-f$(location runtime/proto/platform_runtime/runtime.options) \\
            --nanopb_out=$(RULEDIR)/platform_runtime $$in
    """,
)

cc_library(
    name = "runtime",
    hdrs = glob(["runtime/include/*.hh"]) + ["platform_runtime/runtime.pb.h"],
    srcs = glob(["runtime/src/*.cc"]) + ["platform_runtime/runtime.pb.c"],
    includes = [".", "runtime/include"],
    linkopts = ["-lpthread"],
    visibility = ["//visibility:public"],
    # The hermetic sysroot's kernel headers predate the TIPC API the runtime uses.
    deps = ["@linux_uapi_headers//:x86_64", "@nanopb//:runtime"],
)

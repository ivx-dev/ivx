load("@rules_cc//cc:defs.bzl", "cc_library")
load("@rules_python//python:defs.bzl", "py_binary")
load("@ivx_pip//:requirements.bzl", "requirement")

exports_files(["pb.h", "pb_encode.h", "pb_decode.h"])

cc_library(
    name = "runtime",
    srcs = ["pb_common.c", "pb_decode.c", "pb_encode.c"],
    hdrs = ["pb.h", "pb_common.h", "pb_decode.h", "pb_encode.h"],
    includes = ["."],
    visibility = ["//visibility:public"],
)

genrule(
    name = "options",
    srcs = ["generator/proto/nanopb.proto", "generator/proto/google/protobuf/descriptor.proto"],
    outs = ["generator/proto/nanopb_pb2.py"],
    tools = ["@ivx//bazel:protoc"],
    cmd = """
        in=$(location generator/proto/nanopb.proto)
        $(location @ivx//bazel:protoc) -I $$(dirname $$in) --python_out=$(@D) $$in
    """,
)

genrule(
    name = "plugin_entry",
    srcs = ["generator/protoc-gen-nanopb"],
    outs = ["generator/protoc-gen-nanopb.py"],
    cmd = "cp $< $@",
)

py_binary(
    name = "plugin",
    srcs = glob(["generator/**/*.py"]) + [":options", ":plugin_entry"],
    main = "generator/protoc-gen-nanopb.py",
    imports = ["generator", "generator/proto"],
    visibility = ["//visibility:public"],
    deps = [requirement("protobuf")],
)

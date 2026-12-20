# Integration overlay for ivx-dev/ivx-docs at the locked commit (ivx/bazel/overlays).
load("@ivx_pip//:requirements.bzl", "requirement")
load("@rules_python//python:defs.bzl", "py_binary", "py_library")

package(default_visibility = ["//visibility:public"])

API = "architecture/interfaces/v0.1/"

exports_files(glob([API + "*"]) + ["LOCKED_SHA"])

# IVX-API-001 v0.1 model. Artheia merges the sibling package.art and component.art.
filegroup(
    name = "ivxapi_model",
    srcs = [API + "package.art", API + "component.art"],
)

# The pinned host oracle: descriptor loader, Dial, Mirror and Service doubles.
py_library(
    name = "ivxapi_oracle",
    srcs = [API + "check_contract.py", API + "test_protocol.py"],
    imports = [API.rstrip("/")],
    deps = [requirement("protobuf")],
)

py_binary(
    name = "manifest",
    srcs = [API + "check_contract.py"],
    main = API + "check_contract.py",
    deps = [requirement("protobuf")],
)

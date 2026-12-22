# Integration overlay for ivx-dev/ivx-docs at the locked commit (ivx/bazel/overlays).
load("@ivx_pip//:requirements.bzl", "requirement")
load("@rules_python//python:defs.bzl", "py_binary", "py_library")

package(default_visibility = ["//visibility:public"])

# IVX-API-001 profile v0.2 (rulings D1-D10). v0.1 stays exported: the host
# replay of the eight M0 traces drives its oracle (scripts/check_host.py).
API = "architecture/interfaces/v0.2/"

exports_files(glob([API + "*", "architecture/interfaces/v0.1/*"]) + ["LOCKED_SHA"])

# IVX-API-001 v0.2 model. Artheia merges the sibling package.art and component.art.
filegroup(
    name = "ivxapi_model",
    srcs = [API + "package.art", API + "component.art"],
)

# The pinned host oracle: descriptor loader, Caller, Dial, Mirror, Service and
# Experience doubles, and the model checks of the rulings.
py_library(
    name = "ivxapi_oracle",
    srcs = [API + "check_contract.py", API + "rulings.py", API + "test_protocol.py"],
    data = [API + "package.art"],
    imports = [API.rstrip("/")],
    deps = [requirement("protobuf")],
)

py_binary(
    name = "manifest",
    srcs = [API + "check_contract.py"],
    main = API + "check_contract.py",
    deps = [requirement("protobuf")],
)

# Integration overlay for perotheia/artheia at the locked commit (ivx/bazel/overlays).
load("@ivx_pip//:requirements.bzl", "requirement")
load("@rules_python//python:defs.bzl", "py_library")

exports_files(["LOCKED_SHA"])

# The CLI subset used by ivx-docs check.sh: parse, netgraph and proto emit.
# The LSP and MCP adapters (pygls, fastmcp) are not loaded by these commands.
py_library(
    name = "artheia",
    srcs = glob(["artheia/**/*.py"]),
    data = glob([
        "artheia/grammar/*.tx",
        "artheia/generators/templates/**",
    ]),
    imports = ["."],
    visibility = ["//visibility:public"],
    deps = [
        requirement("arpeggio"),
        requirement("click"),
        requirement("jinja2"),
        requirement("markupsafe"),
        requirement("pyyaml"),
        requirement("textx"),
    ],
)

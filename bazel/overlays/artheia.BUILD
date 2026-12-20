# Integration overlay for perotheia/artheia at the locked commit (ivx/bazel/overlays).
load("@ivx_pip//:requirements.bzl", "requirement")
load("@rules_python//python:defs.bzl", "py_library")

exports_files(["LOCKED_SHA"])

# Host build tools for the review profile, native composition and routing.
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

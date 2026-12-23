"""Generate the IVX-API contract artifacts the way ivx-docs check.sh does."""

def _ivxapi_contract_impl(ctx):
    out = ctx.actions.declare_directory(ctx.label.name)
    package = [f for f in ctx.files.model if f.basename == "package.art"]
    component = [f for f in ctx.files.model if f.basename == "component.art"]
    if len(package) != 1 or len(component) != 1 or package[0].dirname != component[0].dirname:
        fail("model needs sibling package.art and component.art")
    artheia = ctx.attr._artheia[DefaultInfo].files_to_run
    ctx.actions.run_shell(
        inputs = ctx.files.model,
        outputs = [out],
        tools = [artheia, ctx.file._protoc],
        command = """
set -eu
export LC_ALL=C PYTHONDONTWRITEBYTECODE=1
root=$PWD
out=$root/{out}
artheia=$root/{artheia}
protoc=$root/{protoc}
mkdir -p "$out/schema"
cd "{model}"
# Every path the generator is given is relative, so nothing it writes names
# this machine's output base (IVX's Bazel rule, s-5d76309d).
up=$(printf '%s' "{model}" | sed 's#[^/][^/]*#..#g')
"$artheia" proto emit package.art --out "$up/{out}/schema" > "$out/files.txt"
"$artheia" gen-netgraph component.art --out "$up/{out}/graph.json" > /dev/null
cd "$root"
"$protoc" -I "$out/schema" --descriptor_set_out="$out/model.pb" "$out/schema/"*.proto
""".format(
            out = out.path,
            artheia = artheia.executable.path,
            protoc = ctx.file._protoc.path,
            model = package[0].dirname,
        ),
        mnemonic = "ArtheiaContract",
        progress_message = "Generating IVX-API contract %{label}",
    )
    return [DefaultInfo(files = depset([out]), runfiles = ctx.runfiles([out]))]

ivxapi_contract = rule(
    implementation = _ivxapi_contract_impl,
    doc = "Artheia proto emit + netgraph, then a protoc descriptor set (schema/, graph.json, model.pb).",
    attrs = {
        "model": attr.label(allow_files = [".art"], mandatory = True),
        "_artheia": attr.label(default = "//bazel:artheia", executable = True, cfg = "exec"),
        "_protoc": attr.label(default = "//bazel:protoc", allow_single_file = True, cfg = "exec"),
    },
)

def _fc_impl(ctx):
    out = ctx.actions.declare_directory(ctx.label.name)
    component = [f for f in ctx.files.model if f.basename == "component.art"][0]
    tool = ctx.attr._artheia[DefaultInfo].files_to_run
    ctx.actions.run_shell(
        inputs = ctx.files.model,
        outputs = [out],
        tools = [tool],
        arguments = [tool.executable.path, out.path, component.dirname, ctx.attr.composition],
        command = """
            set -eu
            cli=$PWD/$1
            cd "$3"
            # Relative paths only: the generated sources name neither this
            # machine nor its output base.
            out=$(printf '%s' "$3" | sed 's#[^/][^/]*#..#g')/$2
            "$cli" gen-fc component.art --composition "$4" --out "$out/apps" --proto-out "$out/proto" >/dev/null
            "$cli" gen-routing component.art --composition "$4" --out "$out/routing" >/dev/null
        """,
        mnemonic = "ArtheiaFC",
    )
    return DefaultInfo(files = depset([out]))

artheia_fc = rule(
    implementation = _fc_impl,
    attrs = {
        "model": attr.label(allow_files = [".art"], mandatory = True),
        "composition": attr.string(mandatory = True),
        "_artheia": attr.label(default = "//bazel:artheia", executable = True, cfg = "exec"),
    },
)

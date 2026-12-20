"""Fetch component repositories at the commits in manifests/sources.lock.json."""

def _git(rctx, *args):
    result = rctx.execute(["git"] + list(args), quiet = True)
    if result.return_code:
        fail("git {} failed: {}".format(" ".join(args), result.stderr))
    return result.stdout.strip()

def _locked_source_impl(rctx):
    # Same procedure as scripts/workspace.py fetch(): detached shallow fetch of
    # the exact commit, then an identity check before anything is used.
    _git(rctx, "init", "-q", ".")
    _git(rctx, "remote", "add", "origin", rctx.attr.remote)
    _git(rctx, "fetch", "--quiet", "--no-tags", "--depth=1", "origin", rctx.attr.sha)
    _git(rctx, "checkout", "-q", "--detach", rctx.attr.sha)
    head = _git(rctx, "rev-parse", "HEAD")
    if head != rctx.attr.sha:
        fail("{}: fetched {} instead of locked {}".format(rctx.name, head, rctx.attr.sha))
    if _git(rctx, "status", "--porcelain", "--untracked-files=all"):
        fail("{}: checkout is not clean".format(rctx.name))
    rctx.file("LOCKED_SHA", head + "\n")
    rctx.delete(".git")
    if rctx.attr.build_file.name == "theia.BUILD":
        # Expose the locked sources to our overlay without modifying upstream BUILD files.
        for directory in ["include", "src", "proto"]:
            rctx.symlink("platform/runtime/" + directory, "runtime/" + directory)
    rctx.file("BUILD.bazel", rctx.read(rctx.attr.build_file))
    rctx.file("REPO.bazel", "")

locked_source = repository_rule(
    implementation = _locked_source_impl,
    attrs = {
        "build_file": attr.label(mandatory = True),
        "remote": attr.string(mandatory = True),
        "sha": attr.string(mandatory = True),
    },
)

_repo = tag_class(attrs = {
    "build_file": attr.label(mandatory = True),
    "lock_key": attr.string(mandatory = True),
    "name": attr.string(mandatory = True),
})

def _ivx_sources_impl(mctx):
    lock = json.decode(mctx.read(Label("//manifests:sources.lock.json")))
    for mod in mctx.modules:
        for tag in mod.tags.repo:
            pin = lock[tag.lock_key]
            if len(pin["sha"]) != 40 or pin["sha"] == "0" * 40:
                fail("invalid lock entry for " + tag.lock_key)
            locked_source(
                name = tag.name,
                build_file = tag.build_file,
                remote = pin["remote"],
                sha = pin["sha"],
            )
    return mctx.extension_metadata(reproducible = True)

ivx_sources = module_extension(
    implementation = _ivx_sources_impl,
    tag_classes = {"repo": _repo},
)

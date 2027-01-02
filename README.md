# IVX engineering workspace

Use this repository to reproduce the M0 source set and run the first native
integration checks. Component code stays in the owning repositories.
See the [G0 review](integration/g0.md), what is begun of [G1](integration/g1.md) and [G2](integration/g2.md), [G3](integration/g3.md), and [scenario guide](integration/).

## Quick start

Use a Linux checkout at the exact IVX commit under review. On Ubuntu install
Git, Python 3.10–3.13 with venv, CMake 3.16+, Ninja, a C++17 compiler and protoc.

```sh
sudo apt-get install git python3-venv cmake ninja-build g++ protobuf-compiler
scripts/doctor
scripts/bootstrap
scripts/run-host-tests
```

The first invocation installs hash-locked wheels into a private virtual
environment. The default work area is `../.ivx-work` relative to this repository.
Set `IVX_WORKSPACE` to an absolute, separate directory to isolate a second run.
Bootstrap places detached dependencies under `<work>/<lock SHA-256>/src`.
No sibling developer repository is reset or edited. Run `scripts/doctor dev --check`
to recheck source identity without fetching. Use separate work areas for simultaneous builds.

The [dev](manifests/dev.yaml) and [ci](manifests/ci.yaml) profiles share
[one Git lock](manifests/sources.lock.json). The caller's own commit supplies
the integration revision. The loader joins each profile with the lock, checks
the [manifest schema](schemas/manifest.schema.json) and validates Theia gitlinks
and workflow pins. The workflow check reads job calls in both YAML extensions
in ivx, ivx-device, meta-ivx, meta-ivx-bsp, ivx-toolchain and ivx-hmi. Its scope is the
shared host workflow in those repositories. The integration checkout records
its own SHA. Set `IVX_EXPECTED_SHA` to require a specific clean host checkout.
On Actions the default expected SHA is `GITHUB_SHA`.

The original host suite compiles the L8 selector and inspects the pinned
Theia sources. The native SITL below also compiles the Theia runtime. Host compiler,
protoc and runner versions are reported, so binary identity across machines
is outside this evidence.

Run `scripts/ci host` for the same bootstrap and checks used on pull requests.
The suite validates current documentation registers and source locks, regenerates
the IVX-API composition, checks the descriptor lock, runs the FM and protocol
fixtures, compiles the L8 policy, runs unit tests and compares eight replay traces.
See [evidence output](integration/#reports).

The [address ledger](manifests/addresses.yaml) gives out IVX's TIPC numbers and plugin ids. The same run holds it:
[`check_addresses.py`](scripts/check_addresses.py) fails on a number or an id used twice, and on an address in a model
of ivx, of the locked ivx-hmi or of the current contract profile that the ledger does not know. Take a number there
first, then use it in a model. Its `vehicle` part names the one owner of each domain of the vehicle's signals: a second
writer, or a token that sets outside its owner's domains, fails here and before an image is built. A plugin in a repository of its
own runs `check_addresses.py` over that repository; its exact list of signals stays there. What a plugin shares with others is declared here only and imported everywhere: the
messages in [`ivx_plugin.art`](manifests/ivx_plugin.art), IVI Core's node in [`ivi_core.art`](manifests/ivi_core.art)
Nina's in [`nina_port.art`](manifests/nina_port.art), her own cards' in
[`nina_agenda.art`](manifests/nina_agenda.art), [`nina_narration.art`](manifests/nina_narration.art), [`nina_routines.art`](manifests/nina_routines.art) and [`nina_timers.art`](manifests/nina_timers.art), and what the Vehicle Observer answers to plugins in
[`vehicle_observer.art`](manifests/vehicle_observer.art). A change is made here first. The check refuses a file that
declares a message, interface or node in one of these packages and differs by a byte; it skips files that Git ignores,
so name the directory a build fetched them to as one more argument. Before ivx-hmi's pin moves, run it on a checkout:
`scripts/check_addresses.py . <ivx-hmi>`.

Each plugin has a `prefix` in the ledger. Its tools for Nina and its verbs begin with it (`radio_play`), in `nina/`'s
`tools.yaml` and `rules/`, so that no two plugins claim one name; the check refuses any other.

It also reads each `plugin.yaml`: `name` and `id` are a row of the ledger, and `hosts`, the list of what the plugin
reaches in the network, holds host names only (`hosts: [ice2.somafm.com]`; no scheme, port, path or wildcard). Whether
a plugin that reaches the network has the list is for its review: the check cannot see that, and nothing enforces it yet.

## Native stack prototype

On x86-64 Linux run `scripts/ci sitl` for the [Bazel build and native
SITL](sitl/native/README.md). It generates Artheia components, checks the
wire contract, and starts five C++ nodes in one process. This separate
local check requires neither a display nor a board.

## Platform preparation

```sh
scripts/bootstrap pi4
scripts/build-image pi4
scripts/bootstrap q6a
scripts/build-image q6a
```

By default these commands only check the locked release and print the target plan.
Run `scripts/ci image-plan` with an empty `IVX_WORKSPACE` to reproduce the
isolated pull request, scheduled and manual workflow. Each board bootstraps
its own profile immediately before its preflight. The Q6A profile
fetches the Radxa candidate, Qualcomm comparison and firmware mixin separately.
Both candidate BSPs register `qcom`. Combining them or building Q6A is blocked.

### Building an image

On a dedicated Yocto-equipped builder with approved access, ample disk (about
60 GB for a first build) and network capacity:

```sh
scripts/bootstrap emu                          # or pi4
scripts/build-image emu --fetch-layers         # the 34 locked AGL projects
scripts/build-image emu --build                # the image
scripts/build-image emu --build --sdk          # its SDK
scripts/build-image emu --build --recipe mpd   # one recipe, in the same directory
```

A build starts only from a committed ivx checkout and from layers that are at
their pin with no local change; both are checked again when BitBake ends. The
build directory's `conf/` is generated on every run and never edited. Beside
the image, `<image>.sources.json` lists every layer's commit, this repository's
commit and, for the emulator, the SHA-256 of Theia's packages.

A build for a target other than `emu` fails, and leaves no record, if the image
holds development credentials (KUKSA's public certificates, `.token` and key
files under `/etc`), allows a login without a password, or has mpd listening
beyond the loopback. `--development` accepts them for a bench image; the record
then lists them under `development`, as it does for the emulator. The check
([product_check.py](scripts/product_check.py)) reads the packages, not files
made at first boot.

The builder's own paths come from the environment: `IVX_WORKSPACE`,
`IVX_BUILD_DIR` (kept across lock changes, so a rebuild is incremental),
`DL_DIR`, `SSTATE_DIR`, `IVX_SSTATE_MIRRORS` (local sstate directories,
colon-separated; AGL's public mirror is always used), `IVX_KEYLESS=1`, or the file `/etc/ivx/keyless`, which nothing unsays (this machine holds no account's keys: a build that is told of any is refused; `tools/nina_account.py` lays them in on another machine), `IVX_NINA_PROVISION` (emulator only: a folder with a test account's keys, copied into the image, which then stays on this machine), `IVX_THEIA_DIST`, `IVX_FLEET_TRUST` or the file `/etc/ivx/fleet-trust` (the SHA-256, of the DER form, of each CA and release key that the fleets' units trust: an image that
trusts another CA is then built only with `--lab`, and one with `--lab` only if it trusts none of these; see [the emulator's guide](integration/emu/ivxemu/README.md)),
`BB_NUMBER_THREADS`, `PARALLEL_MAKE`.

The emulator image can be built on the build machine only: Theia's packages ([record](manifests/theia-emu.json))
come from a branch that is not merged. The Pi 4 image has no build or boot
qualification. Nothing here flashes media. Recipe downloads, licensing and
release reproducibility remain separate work.

A finished keyless build is kept elsewhere with [`scripts/archive-build`](scripts/archive-build): the image, its packages and sources,
the lock, what went into bundles, and the sums last. A build with keys is refused; packages that are not public are named in `PRIVATE`.

## Updating the workspace

Change a component on its own branch and pass its owner checks. Update the
immutable SHA in a candidate lock PR, preserving the upstream history. Update
callers together for a shared workflow change. Run the entire host suite before
promotion. A new lock uses a new directory. Never resolve a moving tag at runtime.
Keep successful commit objects reachable when merging across repositories.

## Repositories

| Repository | Responsibility | Priority |
| --- | --- | --- |
| [ivx](https://github.com/ivx-dev/ivx) | Master project, integration manifest, release definitions and entry point | P0 |
| [ivx-docs](https://github.com/ivx-dev/ivx-docs) | System concept, subsystem designs, ADRs and specifications | P0 |
| [meta-ivx](https://github.com/ivx-dev/meta-ivx) | AGL downstream Yocto distribution and integration recipes | P0 |
| [meta-ivx-bsp](https://github.com/ivx-dev/meta-ivx-bsp) | Hardware-specific configurations and BSP integration | P0 |
| [ivx-device](https://github.com/ivx-dev/ivx-device) | Hardware design, CAD, schematics, BOM and assembly | P0 |
| [ivx-hmi](https://github.com/ivx-dev/ivx-hmi) | Qt/QML cockpit, Neptune-derived components, templates and native application UIs; L8 experience in `experience/`, including the attention-selection reducer and the M0 host simulator | P0 |
| [.github](https://github.com/ivx-dev/.github) | Organization profile, shared workflows and contribution templates | P0 |
| [ivx-experience](https://github.com/ivx-dev/ivx-experience) | Retired from the lock: its L8 policy and simulator moved to ivx-hmi `experience/attention` | — |

# IVX engineering workspace

Use this repository to reproduce the M0 source set and run the first native
integration checks. Component code stays in the owning repositories.
See the [G0 review](integration/g0.md) and [scenario guide](integration/).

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
in ivx, ivx-device, meta-ivx, meta-ivx-bsp and ivx-experience. Its scope is the
shared host workflow in those repositories. The integration checkout records
its own SHA. Set `IVX_EXPECTED_SHA` to require a specific clean host checkout.
On Actions the default expected SHA is `GITHUB_SHA`.

Theia and rf-theia are inspected source references. Artheia
is used directly. Only the native policy is compiled in M0. Host compiler,
protoc and runner versions are reported, so binary identity across machines
is outside this evidence.

Run `scripts/ci host` for the same bootstrap and checks used on pull requests.
The suite validates current documentation registers and source locks, regenerates
the IVX-API composition, checks the descriptor lock, runs the FM and protocol
fixtures, compiles the L8 policy, runs unit tests and compares eight replay traces.
See [evidence output](integration/#reports).

## Headless host SITL (Bazel)

```sh
scripts/sitl doctor
scripts/sitl test      # contract lock, oracle, selector, M0 replay and SITL loop
scripts/sitl record    # one deterministic trace with evidence in reports/sitl/
```

`scripts/bazel` runs the SHA-256 verified Bazel 9.1.0. The build generates the
IVX-API contract from the locked ivx-docs model with the locked Artheia. It
compiles the ivx-experience selector and drives one dial-to-radio loop
without a display. `scripts/ci sitl` runs the same steps. See the
[SITL guide](sitl/README.md).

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

On a dedicated Yocto-equipped builder with approved access, ample disk and
network capacity, `scripts/build-image pi4 --fetch-layers` prepares the 34 locked
reference projects. Then `scripts/build-image pi4 --build` verifies every source,
creates a new build directory, sets up AGL and the two IVX layers, checks
machine and distro and requests the upstream Qt demo. This experimental
handoff has no build or boot qualification. It does not flash media. Recipe
downloads, licensing and release reproducibility remain separate work.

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
| [ivx-hmi](https://github.com/ivx-dev/ivx-hmi) | Qt/QML cockpit, Neptune-derived components, templates and native application UIs | P0 |
| [.github](https://github.com/ivx-dev/.github) | Organization profile, shared workflows and contribution templates | P0 |
| [ivx-experience](https://github.com/ivx-dev/ivx-experience) | Native L8 policy and deterministic simulation | P0 |

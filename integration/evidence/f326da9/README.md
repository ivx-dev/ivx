# Two clean runs of f326da9 · 20 December 2026

**G0 remains open; criterion decisions stay with the reviewer.** Candidate `f326da964a70c0720319678681ae02ade329890e` fixes the raw-executable mismatch recorded for [d81efef](../d81efef/README.md). Storing this evidence in a follow-up commit does not change the tested SHA.

**The fix (ivx-toolchain `29d0b25`):**
- The compiler wrappers map the SDK's install path to `/ivx-toolchain/sdk`.
- Target binaries name the standard loader `/lib64/ld-linux-x86-64.so.2` (feature `ivx_portable_interpreter`, target configuration only).
- Tests (`--run_under`) and `scripts/sitl` start them with the pinned SDK's loader and glibc.

**Method:**
- Runs A and B are two fresh clones from GitHub on the same workstation, run in parallel 21:30–21:33Z.
- Each has its own IVX_WORKSPACE and Bazel output base. IVX_EXPECTED_SHA was set to the candidate.
- Each ran `scripts/ci sitl`, then `scripts/ci host`. All four commands exited 0.
- [A](A.json) and [B](B.json) record the details.

| Scope | Result | Observation |
|---|---|---|
| Native executable | PASS | A and B are byte-identical (`56ddffe1…`). The interpreter is `/lib64/ld-linux-x86-64.so.2`, and no output-base path remains (checked by ivx-toolchain `elf_test`). |
| Sources, locks, descriptors | PASS | Head `f326da9`, 0 dirty files. Source lock `59846339…`, module lock `7ea32609…`, API descriptor `7c07fd70…`, FC descriptor `7e80d842…`. |
| Traces | PASS | Native `3a0b4672…` and legacy `b0dc1b37…` are equal in A and B, and unchanged by the fix. |
| Hosted CI | PASS | [50682532645](https://github.com/ivx-dev/ivx/actions/runs/50682532645): host and sitl success; artifact trace `3a0b4672…`, interpreter `/lib64/ld-linux-x86-64.so.2` on the runner too. |

Still not shown: cross-host reproducibility (a different machine or user), and the HMI smoke binary, which CMake builds with absolute RUNPATH entries.

## Board observation (V0, not a build of ours)

The SD card holds the official AGL 22.0.1 `agl-ivi-demo-qt` raspberrypi4-64 image (sha256 `58b2a996…`, manifest oe-core `0f03c732`, equal to our pin). It booted on a Raspberry Pi 4 Model B Rev 1.4 with HDMI and no device-tree patch, observed by the user and over SSH:
- kernel 6.18.33-v8 aarch64, glibc 2.43, `libQt6Core.so.6.12.0`;
- agl-compositor running, one HDMI connector connected;
- AGL services running, including `agl-service-radio`;
- `eth0` and `wlan0` up through connman.

This is not evidence for an IVX image. The Pi 4 reference build of our layers remains NOT_RUN: a cold build exceeds the free disk, and the AGL sstate mirror matched 10%.

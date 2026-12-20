# M0 native stack

Run from the root of the integration checkout on Linux x86-64. The first run
needs network access to the locked Git sources, Bazel and package archives.
Install Git, curl, CA certificates, GCC/G++ with C++17 and Linux headers, Bash,
Python 3 for host tooling, awk, diffutils, binutils and coreutils. Bazel 9.1.0,
protoc 29.6, nanopb 0.4.9.1 and Python build dependencies are fetched by the
wrapper and Bazel. The wrapper ignores personal and system Bazel settings by
default. Set IVX_WORKSPACE to a separate absolute directory for its tool cache.

```sh
scripts/ci sitl
scripts/bazel run //sitl/native:stack
```

The first command runs contract, source, selector and native checks. It then
copies just the ELF into a temporary directory, removes the environment and
compares two runs. Inspect reports/sitl/trace.jsonl, elf.txt and sha256.txt.
The second command runs the native scenario once. Each invocation starts fresh.

## Generated boundary

The source lock selects ivx-docs, Artheia, Theia and ivx-experience.
The input is architecture/interfaces/v0.1 in the locked ivx-docs repository.

| Build step | Output and check |
|---|---|
| Artheia proto emit and gen-netgraph | Model descriptors and component graph compared with contract.lock |
| Artheia gen-fc for NativeControls | C++ declarations, shared codec registrations, nanopb schema and options, initial handler and state templates, deployment main |
| Artheia gen-routing | Typed LocalRef fields for the five nodes in this composition |
| Host descriptor comparison | Account for the flattened system_ivxapi package and prefixed enum values, then compare the messages and enums against the review profile |
| Native compilation | Assert 15 actual Theia dispatch IDs against the lock and bound every encoded message to 4096 bytes |

Inspect the full generated tree with `scripts/bazel build //sitl/native:scaffold`
under bazel-bin/sitl/native/scaffold. Use gen-fc-lib when only the library is
needed. The generated lib headers and codec declarations are build outputs.
The host fixture owns the write-once state and handler extension points in
impl/ and handlers.cc. Bazel never regenerates files into the source tree.

Theia's runtime and control protobuf are built from the locked source. The
Bazel overlay substitutes the pinned nanopb tools for host-installed ones.
The native driver supplies local startup and shutdown. Artheia's deployment
main expects supervisor services, so it remains a generated reference here.

## What runs

The five generated classes run on Theia GenServer threads. The driver
wires gen-routing references, uses a bounded Radio snapshot call, exercises
the real C++ selector with synthetic claims and delivers typed casts through
local mailboxes. Inputs to the shell round-trip through the actual Theia
codec and nanopb first. FIFO barriers let the driver observe completed
handlers. The native process has no Python, GUI or external service dependency.

The VAL-IT01 fixture supplies the gesture release, receipt cut, provider
observations and logical clock. It holds binding 41 for turns 11 and 12,
blocks 13 during transition, drops 14 at the cut, rejects an old device
session and zooms once for two deliveries of 15. A second run delays the
receipt through expiry and recovers with a fresh grant. Acknowledgement
keeps the previous frequency until fresh state and correlated evidence arrive.

These fixtures exercise local integration. They do not qualify the physical
barrier, real-time scheduling, remote TIPC transport, authorization, the radio
backend or AGL on Pi 4. The Python oracle remains a host test. The existing
eight-scenario replay has its own entry point in `scripts/ci host`.

# PLT-COM-T02 on one host: a gRPC endpoint of a pinned upstream schema

`scripts/ci grpc` (it runs `scripts/sitl-grpc`) is the connectivity evidence for PLT-COM-T02
([IVX-PLT-002 §6](https://github.com/ivx-dev/ivx-docs/blob/main/design/IVX-PLT/IVX_Communication_and_Process_Deployment_v0.1.md#6-build-deployment-and-m0-acceptance)):
connection, a typed read and its response, a bounded timeout, a disconnect and a reconnection, each shown by the
side that received it. It shows connectivity only. It is not vehicle integration evidence, and it is not AGL's
radio service.

## The schema

AGL's own `automotivegradelinux.Radio`, `protos/radio.proto` of
[agl-service-radio](https://git.automotivelinux.org/apps/agl-service-radio) at `3720c2c4`, the revision the locked
AGL release pins: vimba 22.0.1 (`manifests/sources.lock.json`) → `meta-agl-demo` tag `vimba/22.0.1` →
`agl-service-radio_git.bb` `SRCREV`. [upstream.json](upstream.json) holds the pin and the file's sha256. Each run
fetches the file at that revision, checks the hash, and checks that the recipe at that tag still names the same
revision. The file is Apache-2.0 and is not copied into this repository.

## The two sides

- **The endpoint,** [sim_radio.py](sim_radio.py): a host-side grpcio server for that service on a unix socket (no
  TCP port), with no tuner behind it. It traces every request when it receives it, with its pid. The metadata
  `x-ivx-sim-stall-ms` makes it hold a read, so the client's deadline can be shown.
- **The client,** [client.cc](client.cc): C++ on grpc++, the way a native IVX component would call an AGL service.
  It opens one channel for the life of the process (a reconnect backoff of 100 ms to 1 s) and traces every response,
  error and stream end it receives.

## The steps

[run_t02.py](run_t02.py) drives both and judges their traces:

1. Connection and a typed read (`GetFrequency`): the endpoint receives it, the client gets the frequency.
2. A typed write (`SetFrequency`), received by the endpoint and read back.
3. A stream (`GetStatusEvents`) opened, and its first event received.
4. A read with a 300 ms deadline that the endpoint holds for 2 s: the client ends it at 300 ms with
   DEADLINE_EXCEEDED and takes no late answer. The endpoint's trace shows it had received the call.
5. The endpoint killed (SIGKILL): the client's stream ends UNAVAILABLE, and a read fails UNAVAILABLE at once.
6. A new endpoint process on the same socket: the same channel finds it again (the run reports how many reads
   failed first and how long it took). The new endpoint's state is its own. The stream opens again.

The run writes `reports/grpc/t02.json`: the endpoint, the protocol revision (repository, revision, path, sha256),
the checks, and both traces (`t02-endpoint.jsonl`, `t02-client.jsonl`). The judge is then run on copies of the trace
broken one way each: the first read never received, the timeout ending UNAVAILABLE, the timeout taking the
endpoint's 2 s, the old endpoint answering after the kill, a new channel made to reconnect. Every copy must fail.

## Running it

    IVX_WORKSPACE=<work dir> nice scripts/ci grpc

It needs grpc++, protobuf and their compilers (`libgrpc++-dev`, `protobuf-compiler-grpc`), cmake, and network access
to git.automotivelinux.org. The endpoint's Python is `scripts/remote-env` (hash-locked wheels).

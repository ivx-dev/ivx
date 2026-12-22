# Nina's panel stream, as L8's port reads it

`panel.proto` is Nina's own schema, unchanged: fsttm-live
`api/panel/v1/panel.proto` at
[1bc3d5e](https://github.com/nina-ai-dev/fsttm-live/blob/1bc3d5e5c683c976c02a0a7a01aa17f083d1594b/api/panel/v1/panel.proto),
byte-identical to nina-car `qt/proto/panel.proto` at 88a0a46. sha256
`49064afd8fbb479641091f8fc919498a7d580f431aa42aa675bfe6ac904cbc06`, as
ivx-docs `research/nina/automotive-split.md` records it. The build refuses
any other content. Its licence is fsttm-live's (Apache-2.0).

`panel.options` holds IVX's nanopb bounds for decoding it. `nina_port.cc`
(in `sitl/native`) is L8's port. It reads her `Panel.Stream` events:
- A `status` with `mind` set opens a Nina session.
- A `ui_card` while a session is open shows her card and offers L7 a
  temporary binding that names that session.
- When the stream ends, or a frame does not decode, the session ends. L8
  then revokes her card and withdraws from L7 every binding that names her
  session (`BindingWithdrawn`, reason `LOST`).

The scenario driver's double sends her real encoded events and ends the
stream. No network transport is involved, and nothing of her agent runs.

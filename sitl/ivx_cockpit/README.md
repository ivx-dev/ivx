# Desktop cockpit (set aside for M1)

Not part of the M0 deliverable on `sitl/m0-host`. It is a Qt Quick fixture
over the same `ivx_sitl.Cabin` loop, kept on this branch so the work is not lost.

```sh
scripts/bazel run //sitl:cockpit
scripts/bazel test //sitl:window_smoke_test   # offscreen by default
```

Keys: `A`/`D` turn the left dial and holding `S` presses it; `J`/`L` turn the
right dial and holding `K` presses it. `N`/`R` request map or radio. `T`
delays turns and `G` delivers a delayed turn. `F` withholds the face receipt
and `E` sends it. `1`–`4` set the provider mode. `V` advances the clock.
`Backspace` resets and `Esc` exits. The mouse wheel turns a dial and pressing
it holds the encoder button. Production presentation belongs in ivx-hmi.

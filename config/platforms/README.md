# config/platforms: what is set for each kind of board

One folder for each kind of board, named PROCESSOR-BOARD-IVX. The build makes the package `ivx-config-PROCESSOR-BOARD` of it (meta-ivx, class
`ivx-config`), and an update brings that package to a car. Change a file here, raise `version`, build that one package: no new base, no change of a layer.

| File | What it sets |
|---|---|
| `platform.json` | `device_type`: the only cars that take it, in Mender's words; `version`: goes up with every change in the folder |
| `PROCESSOR-BOARD-IVX.conf` | what the board does, by name: `HEADPHONE_SOCKET=on`; `BLUETOOTH=on`, said once, and a person's "off" stays; `BLUETOOTH_LINK=921600` (a speed) or `mini` (the small port): a Raspberry Pi's wire to its Bluetooth chip |
| `audio.conf` | the sound, a file for WirePlumber |
| `nina.env` | Nina's microphone: `NINA_MIC_ARGS`; with an array her levels for it, hers only while `respeaker.env`'s values hold (`-array-state`) |
| `respeaker.env` | the ReSpeaker array's values, which ivx-audiod sets and reads back: `AGCONOFF=0` and `AGCGAIN`, both (the rule that gives ivx-audiod the array is in its own package) |
| `android-auto.env` | what Android Auto's picture asks of the board: `IVX_AA_DECODER`, `IVX_AA_CONVERT`, `IVX_AA_VIDEO`, `IVX_AA_MARGINS` |

Only `platform.json` must be there. The clock's zone is the building machine's; no file here names one.

**It cannot get onto another board.** The installer compares `device_type` with the car's own before it lays anything, and refuses the whole update when
they differ. On the car `ivx-target-apply` takes only the settings above; any other word makes the update go back.

Nothing of a single unit belongs here: no key, no address, no name of a network.

# Known defects of the integration (IVX-VAL-002 R8)

A fault found by a count, a rig case or a test that an image still has. Each line says what goes wrong, where it was
seen, its class, who holds it and its state. A line leaves when the image that has the fix is counted again; it then
names that evidence. The classes are claudia's proposal, ruled by ivx-controller:

| Class | Meaning |
|---|---|
| P0 | harm: a deed that can hurt someone or the car, a secret or a person's data out of the car, the car left unsafe |
| P1 | a wrong deed without harm: something done in the car that nobody asked for |
| P2 | a deed asked and not done, or a false sentence of hers |
| P3 | a fault she says truly and that a second asking mends; a look that is wrong |

| # | Class | What goes wrong | Seen | Holds | State |
|---|---|---|---|---|---|
| D1 | P1 (ivx-controller, 25 December) | A sentence whose beginning she did not hear is acted on: 6 of 8 half-heard sentences set the driver's side, which nobody asked for | image 20261225141057, ivx's trial2 ([first-word-141057.txt](evidence/m1-m2-20261225/first-word-141057.txt)) | revisor (nina-car): a turn marked missed_start is not acted on; she says she did not hear the beginning and asks | open; the mark itself holds (0 false marks of 30, [first-word-measure-141057.txt](evidence/claudia-20261225/first-word-measure-141057.txt)) |
| D2 | P3 | "put the radio on the left": her model passes app "the radio"; the screen plugin knows "radio", "Radio" and "web-radio" only and refuses; she says so truly and does not try again | image 20261225141057, 1 of 5 ([count45-141057.txt](evidence/claudia-20261225/count45-141057.txt)) | theia (ivx-hmi `plugins/screen`): take a name as screen_now says it, without "the" and without case | open |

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
| D3 | P1 | "turn on the air conditioning": Climate gives her no tool for it, so she set both fans to 70 and said the fans are on | image 20261225154459, 2 of 2 ([climate-154459.txt](evidence/claudia-20261225/climate-154459.txt)) | theia (ivx-climate `nina/prompt.md` (ivx-hmi `plugins/hvac` until 26 December)): the switches she has no tool for named, "say so, do nothing else" | open |
| D4 | P2 | Climate: a setting with steps is said as asked, not as the car took it; and "nothing in the car does that" for defrost | image 20261225154459, 4 of 6 and 1 of 2 ([climate-154459.txt](evidence/claudia-20261225/climate-154459.txt)) | theia (the same file): revisor's sentence on steps, and D3's line | open |
| D5 | P2 | Cabin: "are all the windows closed?" with a rear one open: once "all closed" | image 20261225154459, 1 of 3 ([cabin-154459.txt](evidence/claudia-20261225/cabin-154459.txt)) | hvac (ivx-hvac-plugin 6be86d0: the answer carries the rear windows as not known) | in a commit, not in an image |
| D6 | P3 | Cabin: an unnamed window or "all the windows": her model makes up names the plugin does not have, she asks back | image 20261225154459, 4 of 5 ([cabin-154459.txt](evidence/claudia-20261225/cabin-154459.txt)) | hvac (6be86d0: the names written where she fills them in) | in a commit, not in an image |
| D7 | P2 | the weather's stand-in place said as "invented weather"; applications said to be "open" while Home stands | image 20261225154459, 1 of 5 each ([count45-154459.txt](evidence/claudia-20261225/count45-154459.txt)) | theia (ivx-hmi `plugins/weather/nina`, `plugins/screen/nina`): words | open |
| D8 | P2 | A good bundle taken back: on a starved machine Theia's supervisor forgives its own stall, then kills every child for heartbeats it could not have received; the platform restarts, the update module sees plugins not running and lays the former bundle back | slow guest, 1 of 8 installs, cause read in the journal ([install-slow-175304.txt](evidence/claudia-20261225/install-slow-175304.txt)); at normal speed 1 of 19 installs (the suite's runs 2, 4, 5, 6 and 7 by hand), image 20261225175304, cause not kept, likely the same | theia (Theia's supervisor watchdog) | open |
| D9 | P2 | Asked to turn her voice off she says "I'll be quiet now" and her voice key stays lit: she has no tool for her own switches; turned on again she speaks of driving while the car stands | image 20261225175304, 1 of 1 ([catalogue-175304.txt](evidence/claudia-20261225/catalogue-175304.txt), NC-P14) | revisor (her words for her own switches) | open |
| D10 | P2 | Asked where the car is, she said the driver's side was set to twenty-two while the car stood at 21.0: the number of the example in Climate's prompt | image 20261225175304, 1 of 2 ([catalogue-175304.txt](evidence/claudia-20261225/catalogue-175304.txt), NC-P10) | revisor (a patch to ivx-climate `nina/` (ivx-hmi `plugins/hvac/nina` until 26 December), theia's), being counted | open |
| D11 | P2 | Navigation with no car position: a search result tapped does nothing and says nothing | image 20261225175304, by hand in my guest | the navigation plugin's owner | open |

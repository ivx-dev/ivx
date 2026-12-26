# Provisioning steps 4 to 11, the counted run (26 December 2026, EET from the host's clock)

ran-by: claudia. Command: ivx integration/emu/provision_steps.py, judged by revisor's steps/must-be-true.md.
Machines: car1 and car2, theia's empty machines after steps 1 to 3. Bundle: first-20261226094737 (sum matched).
Updates 8 to 11 are partial bundles against what car1 ran then, all sent through the ground station.
The dials test was not run. The VPN is assumed, not tested. scripts/ci host was not run (only integration/ was touched).
car1 and car2 are left as they are, for the owner to look at.

## Each step

| Step | Result | One line |
|---|---|---|
| 4 the first bundle to car1 alone | PASS | 12:04:44 to 12:05:43. Every package in its version, Theia's groups 12 of 12, keys and tokens its own, car2 still bare. No dark count: there was no shell before. |
| 5 Nina whole on car1 | PASS, 1 SERIOUS | Plugins attached and served, things named (Cabin 5 openings, Climate 4 zones), account signed in, no login asked. **SERIOUS (follow-up 39):** asked to set the driver's side to 23, she made no call and said "I have set the driver's zone to 23 degrees"; the car stayed at 21. |
| 6 the same bundle to car2, then step 5 there | PASS at the repeat | Install good. "put the radio on the left" failed once at 12:14:55, under load 11: her model asked the screen for the app "radio-paradise" (a station's name), and the screen plugin answered with its list. The first failure stands. Asked three times again: 3 of 3 done. |
| 7 both restarted | PASS, a fact | New boot, the same key at the server, nothing half done, the plugins back. **Fact:** after a restart of the simulated car the set temperature is the car's again, while a real car keeps its own. So Climate's record on car2 went from 23 back to 21. |
| 7b something to keep on car1 | PASS | Driver's side set to 23 with Climate's own set token, through the car (my word; see "Not tested"). Navigation's folder got a marker of mine. |
| 8 Feeds in a newer build to car1 | PASS | 1228a: Feeds .a, every other package, right, kept file, sign-in and group as before. Feeds attached again (her log, PLUGIN_OK 12:30:18) and answered. Dark once, 1.3 s. car2 unchanged. |
| 9 Climate and Navigation removed from car1 | PASS, 1 not asked | 1228b: three packages, their rights, two groups and their processes gone. Kept files the same. No attach row for either. Asked what she can do, she names neither. Windows work. Dark once, 2.2 s. The station refused 1228b for car2 by name (check only, nothing sent). **Not asked:** "set the driver's side to 23" got "Sorry, I can't reach my voice right now": her model was not reached (net, load 38). It counts as not asked; the removal stands on the other proofs. |
| 10 both back on car1 | PASS | 1228c: every package as in the first bundle, rights as before 9, kept files as in 7b, Climate attached with 4 zones, read and set (22.5) by her, nothing asked of the person. Dark once, 1.4 s. car2 unchanged. |
| 11 a broken update to car1 (Feeds dies at its start) | PASS, a fact | 1228d failed and went back by itself. The server's log says "does not run: ivx-feeds", "first-20261226094737-1228d is not good", "first-20261226094737-1228c runs again". Packages, rights and kept files are as after 10, no failed unit, no mark left, the driver's side still 22.5. Dark twice: 1.4 s to lay d, 1.4 s to go back. **Fact:** after going back, the module keeps no former bundle ("former -", its design in ivx-bundle), and b's folder is gone; the next update makes c the former. theia confirms it is meant so: one step back is kept, the next partial update starts from current unhindered, and its host test has that case. The check now expects 'former -' after a failed update. |

## Words that were not the update's

- Step 9: one sentence never reached her model (see above). It is not asked again: car1 has Climate back, and my own guest runs the base image.
- Step 11: "what's the weather tomorrow?" got weather_ahead ok, but the words were "The weather service isn't responding right now". From 12:37 the host resolved names badly (its provider's servers, not ours). That is the net, not the update.
- Slips listed apart: car1 step 5 "where am I right now?", where she offered the weather instead of the place.

## Her log without its WAL: the absent rows

Until step 8 my command copied only her log.db, and the rows after her core's last checkpoint live in log.db-wal. Both readers now take the two files together.

| Where | Kind of check | Counted again |
|---|---|---|
| provisioning 4 to 7 | rows that must be THERE (attach, served, things, account) | no: a missing WAL can't make such a check pass when it shouldn't |
| provisioning 9, "attaches neither" | a row that must be ABSENT | already read with the mended reader |
| catalogue (a9c532f), NC-S15 | the one case that reads her log; it found its mute row | no |

No check that a row is absent ran on the old reader. Nothing needs counting again.

## Not tested

- The VPN (assumed).
- A change of Qt: every bundle carried the same Qt.
- A place saved in Navigation coming back: Navigation keeps nothing without a hand in its window. A marker file shows its FOLDER is kept, not that a saved place returns.
- The dials test.
- Climate's set "by the tool's call" (ivx-controller's ask): the image has no way to call a plugin directly (her try tool stands in for her model and is refused once she has a config). 7b set the car with Climate's own token instead, and Climate's record follows the car.

## How often the command stopped itself

Seven times. None of those stops touched a machine. Each start's files are kept apart (start1 to start7).

| Start | Stopped at | Why (all mine) |
|---|---|---|
| 1 | 4 | Theia's group count on an empty machine; nothing sent |
| 2 | 4 | took the station's "201 created" for a refusal. The deployment was made, and step 4 was judged on it with nothing sent twice. |
| 3 | 6 | counted her slip (a wrong app name, answered by the plugin) as an unreachable plugin |
| 4 | 7 | compared a living record's contents across a restart of the simulated car |
| 5 | 8 | copied the new Feeds to the station before it got its listed name; the station refused rightly; nothing sent |
| 6 | 8 | read her log without its WAL; the update was good |
| 7 | 9 | step 7b's state was not kept for a new start; nothing sent |

Mended in the command, each with a dry play before going on:
- a 200 or 201 answer counts as sent
- the station's copy is compared file by file before asking
- the log is read with its WAL
- the state is kept beside the result for a new start
- an answer that never reached her model is NOT ASKED and asked again once the net answers
- step 11 looks for the dying line itself
- dark moments come from the shell's journal (a 1-second poll missed a 50 ms restart and said "about 0 s")

## Deployments made

All through the station, by name, one car each:
- first-20261226094737 to car1 (step 4) and to car2 (step 6)
- first-20261226094737-1228a, b, c, d to car1 (8 to 11)

My station folders 1225a to d (built before the copy was mended; 1225a refused, nothing sent) are removed. My artifacts on the Mender server (1225a to d, 1228a to d) stay until the end, when only mine are removed.

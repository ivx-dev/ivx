# Nina in the car: the catalogue of her plugins and her screen

Derived on 25 December 2026 from nina-testing (Nina Live's tests: its README and QUEUE.md, `plugins/judged`,
`plugins/groups.yaml`, `tests/*.spec.mjs`), adapted to the car by the owner's order of that evening ("we had 1 test per
plugin and Nina screen behavior testing, so you can derive some useful catalog from it. Make adaptation for the Nina
car"). The car's screen is native (Qt on AGL, not a browser): what Playwright did on Live's pages is done here through
what the emulator has: her socket (`nina-car-try`: a typed turn, her answer, the tools she called), the screen's picture
(`agl-screenshooter`), a finger (the emulator's touch), the dials, the stand-in car, and her log. Runner:
`integration/emu/nina_catalogue.py`. Invented values only; the private plugins are named by their domain.

Every line of Live's is **TAKEN**, **ADAPTED** (how) or **LEFT OUT** (why), so that nothing is lost silently.

## (a) One case for each plugin

Each: she is asked in her words (a new conversation), her tool runs (its name and outcome in her answer), its card or view
shows the answer (a picture), and what she says is true (against the plugin's own state, read from the car's side).

| Id | Plugin (domain) | Asked | Her tool | Shown | True when |
|---|---|---|---|---|---|
| NC-P01 | weather | "what's the weather tomorrow?" | weather_ahead ok | Weather card | her numbers are the forecast's (her answer vs the tool's answer) |
| NC-P02 | feeds (news) | "what's in the news?" | feeds_news ok | News card | the headlines she names are in the tool's answer |
| NC-P03 | web radio | "play Radio Paradise", then "stop the radio" | radio_play done, radio_stop done | Radio card playing, then stopped | sound in the guest's own sink while playing, none after |
| NC-P04 | films (videos) | "what films do you have?" | videos_list ok (no film is started) | Videos card | the titles she names are the plugin's |
| NC-P05 | screen | "put the radio on the left", "make it bigger", "fold it away" | screen_show / screen_size / screen_fold done | the left pane each time | the picture shows what she says |
| NC-P06 | timers | "set a timer for two minutes", then "cancel it" | timer set, then cancelled | Timers card with it, then without | the card and her words agree |
| NC-P07 | agenda | "what's on my agenda today?" | agenda read ok | Agenda card | she says only what the card holds (nothing invented) |
| NC-P08 | climate (private) | "set the driver's side to 21 degrees" | climate set done | the climate card | the car's value and her number are the same |
| NC-P09 | cabin (private) | "open the driver's window", then "close it" | cabin open, close | the cabin view | the car's window moved as she says |
| NC-P10 | navigation (private) | "where am I?" | none yet (her tools for it are not built: follow-ups line 21) | Navigation view | she says she cannot guide yet, no invented place |
| NC-P11 | the car's manual (private) | "how do I fold the mirrors?" | the manual's answer | the manual's view | she answers from the manual or says it has nothing |
| NC-P12 | the debugger (private) | "does the car have any faults?" | the debugger's read | Car check card | she says what the card says |
| NC-P13 | narration ("what and why") | "why did you do that?" after NC-P05 | her narration | What and why card | it names the deed she did |
| NC-P14 | settings | "turn your voice off", then on | her own switch | the settings card | the switch shows it, and she is silent while off |

Live's plugins: **feeds** (judged/feeds.json) TAKEN as NC-P02. **google-services** ADAPTED: the car's agenda is its own
plugin (NC-P07); Google's sign-in, Drive, Keep, Tasks and Mail are not in the car. **home-assistant, tuya, prana,
household, host, kitchen** (judged and the house and provisioning groups) LEFT OUT: the house, not the car.
**office-worker, travel** (office group) LEFT OUT: the office. **communication, nina-android** (channels) LEFT OUT: the
phone (no messages from the car). **personas** LEFT OUT here: the car has one face; a persona is a plugin of Live's.
Her rules' answers per role (Live's director judging) LEFT OUT here: they run in nina-narratives' certification of the car.

## (b) Her screen's behaviour

| Id | From Live's | The car's case | Live's line |
|---|---|---|---|
| NC-S01 | shell: her screen loads whole, no errors | after the start: Home, her panel, every plugin's card; no failed unit; no error in the shell's and her journal | ADAPTED (journal in place of the page's console) |
| NC-S02 | shell: her conversation so far is shown on a screen starting now | the shell restarted: her last turn is on her panel again | TAKEN |
| NC-S03 | shell: setup alone without a key | LEFT OUT: the car's key comes with the image | LEFT OUT |
| NC-S04 | side: her tabs, each opening its page | each tab of the row tapped: its view opens in the pane | ADAPTED (tabs of the car's row) |
| NC-S05 | side: without a plugin, no tab and no card of it | a plugin taken out by a bundle (the install suite's c2): no tab, no card, no tool of hers | ADAPTED (by a bundle, not a setting) |
| NC-S06 | side: plugins card a tree; no Restart Nina | the Settings tab lists the plugins as a tree; none asks for a restart | ADAPTED |
| NC-S07 | status: her status line follows her state; the orb grey asleep, lit awake | the panel's 'asleep'/'here' and her orb follow a turn: asleep, then awake on a turn, then asleep | TAKEN |
| NC-S08 | status: her state answered late; a status sent once stands | LEFT OUT: a browser's reconnect | LEFT OUT |
| NC-S09 | chat: a turn and her reply; the talk stays on the screen | a typed turn: it and her reply stand on her panel, and stay after the next card is opened | TAKEN |
| NC-S10 | chat: words she ignores asleep are not drawn; echo of her own voice dropped | LEFT OUT here: the microphone's counts are the first-word measure (evidence first-word-*) | LEFT OUT (counted elsewhere) |
| NC-S11 | ui/pages: a card fills and scrolls, is not cut; Home's cards do not scroll, the page does | the News card with many stories: it scrolls inside, its head stays; Home scrolls as a page | ADAPTED (pictures before and after a drag) |
| NC-S12 | ui: every switch is her one switch | the mic and voice keys: each does what it says (NC-S13, NC-S14) | ADAPTED |
| NC-S13 | topbar: mic and voice switch her preferences | the panel's mic and voice keys: tapped off, she shows it and keeps it after a restart | TAKEN |
| NC-S14 | voice: mic off: no more sound sent | the mic key off: her capture of the guest's microphone stops, and starts again with the key | ADAPTED (her capture process in place of the socket; her log writes no row for the key) |
| NC-S15 | voice: her voice plays and stops at a cut | she speaks into the guest's own sink, and stops when the voice key goes off | ADAPTED (the guest's private sink) |
| NC-S16 | narration: a tool call that failed is shown failed, never done | a refused deed (the rear climate): What and why shows it refused | TAKEN |
| NC-S17 | topbar: the gear opens her settings; Pocket's QR code | LEFT OUT: no gear and no phone in the car | LEFT OUT |
| NC-S18 | models: her models card | LEFT OUT here: her model is the image's choice | LEFT OUT |
| NC-S19 | people, google-panels, sensors | LEFT OUT: contacts, Google's panels and the house's sensors are not in the car | LEFT OUT |
| NC-S20 | guest/look/ui snapshots | LEFT OUT: browser layouts and pixel snapshots of Live's pages | LEFT OUT |

## (c) What is the car's own

| Id | The case |
|---|---|
| NC-C01 | parked and driving: a deed allowed parked (open the window) is done parked; one barred while driving is refused while driving, in words; NOT RUN while no deed of hers waits for PARKED (her Cabin tools are the windows and the roof, both allowed while driving) |
| NC-C02 | the layout's steps: the pane at each size (Nina's "make it bigger" to the largest and back); her panel stays whole at each |
| NC-C03 | the dials: the right walks the cards and stops at both ends; the left is the volume (as dials-*.txt) |
| NC-C04 | a plugin going and coming by a bundle while she is there: her tools for it go and come without a restart of hers, and she says nothing of it to the person |
| NC-C05 | a change from the car's side (the climate set at the stand-in): the card and her answer follow it (as HMI-T25) |

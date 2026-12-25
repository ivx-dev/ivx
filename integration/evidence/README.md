# Evidence: the header a tool reads

A ledger row (`../g0.md` and after) that says PASS names a test target or a file here. From 25 December 2026, a file
here begins with a header that `../trace.py` reads (IVX-VAL-002, R2). The text after the header stays free. A file's
folder is free too: the header says what was run, not the path.

## The header

The first line is `# ivx-evidence 1`. Then come `key: value` lines, one per line, up to the first empty line.

```
# ivx-evidence 1
ids: HMI-T25
result: PASS HMI-T25 3/3
tier: V2i
image: agl-ivi-demo-qt-ivx-emu-20261225112949
commits: ivx-hmi=689c833 nina-car=6a2b8fd
date: 2026-12-25 15:25:12 to 15:27:56 EET (pascal)
ran-by: claudia
stimulus: the car changes the driver's set temperature by itself, three times; card, page and her answer read
```

| Key | Required | What |
|---|---|---|
| `ids` | yes, or `case` | The register ids the file shows, separated by spaces, as the registers write them (`EXP-T15`, `SW T2`) |
| `case` | when no register id names it | A case a ledger names in words (a count of her sentences, a golden candidate), as the ledger's row writes it |
| `result` | yes, one per id or one for the case | `PASS`, `FAIL`, `NOT_RUN`, `BLOCKED` or `RUN`, then the id (none for a `case`), then optionally a count (`3/3`, `45/45`). `RUN` means run, but not a PASS by itself |
| `tier` | yes | `V0` to `V8`, or `V2i` for the image in the emulator (IVX-VAL-002 §3) |
| `image` | when an image was run | The image's file name, without its extension |
| `commits` | yes | `repository=sha` for each repository whose code was run. Our repositories are not pinned to each other, so each one is named |
| `date` | yes | The date and time, with the clock named (`EET (pascal)`, `UTC`). Times are read from a clock, never guessed |
| `ran-by` | yes | The agent or person who ran it |
| `stimulus` | yes | One line: what was done to the system |
| `filed` | no | `afterwards from <subject> <path>` when the file was written later than the run, from a record kept elsewhere |
| `reviewer` | no | Whoever filed the ledger row that cites the file, if it is not the one who ran it |

## Rules

- A file shows only what it says. A PASS in the header needs the run's own lines below it: the log, the counts, or a
  picture's name beside it.
- **A private plugin's file** gives the case, the count, the image and the commit, and nothing of what the plugin
  holds: no code, no sentence of a manual, and no signal list.
- **Nothing of a person's or a household's** goes here: no account, address, device identifier or contact. Logs are
  cut to what the case needs.
- Files written before the header stay as they are. `trace.py` lists them as "unheadered", and that list only gets
  shorter. A new file without the header fails the check.
- A ledger row that rests on a subject's file (`s-… steps/…`) is "recorded on a subject, not filed here". Those rows
  are counted on their own list, which also only gets shorter. A new row of that kind fails the check: file it here
  instead.

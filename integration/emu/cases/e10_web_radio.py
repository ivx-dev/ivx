"""E10 the web radio: on the image as built, a press on Home's radio card starts the radio and it is heard on the
sound card; the same button stops it. M1's "a web-radio case on the emulator rig" (s-fd30baf8).

What it shows of the image and no host test can: the radio's process under Theia's supervisor, mpd, the turn that
ivx-audiod gives, the System UI's card and the guest's sound card, together, on a cold boot. What it does not: which
station plays (the sound is heard, not recognised), next, find, the page, Nina's tools, a finger (the press is QEMU's
pointer event), a car that drives.

BLOCKED when the image has no web radio (looked for). NOT_RUN when the place of the button is not kept for the image,
or the guest has no way to the station: a public stream is not the image's to answer for."""
from cases import NOT_RUN, Outcome, base, check, radio

ID, TITLE = "E10", "web radio: a press on Home's card and it is heard; the same button stops it"
TARGETS = {"vm"}                    # the sound is read from the VM's recorded card
NEEDS = []
SOUND, SCREEN = True, True


def run(ctx):
    blocked, checks = radio.absent(ctx)
    if blocked:
        return Outcome.of(checks, blocked=blocked)
    blocked, more = base.ensure(ctx)
    checks += more
    if blocked:
        return Outcome.of(checks, blocked=blocked)
    if not all(c["pass"] for c in checks):
        return Outcome.of(checks)
    checks += radio.ready(ctx)
    if not all(c["pass"] for c in checks):
        return Outcome.of(checks)
    before = radio.ui_state(ctx)
    why, more = radio.play_and_stop(ctx)
    checks += more
    if why:
        return Outcome(NOT_RUN, why, checks)
    after = radio.ui_state(ctx)
    checks.append(check("the System UI kept its process through it", before == after and "ActiveState=active" in after,
                        f"{before} -> {after}"))
    return Outcome.of(checks)

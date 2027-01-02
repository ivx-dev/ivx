"""config/platforms: every folder is what the class ivx-config (meta-ivx) can make a package of, for one kind of board."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "config/platforms"
FOLDERS = sorted(p for p in ROOT.iterdir() if p.is_dir())
WORDS = {"nina.env": r"NINA_MIC_ARGS=-audio (respeaker|pipewire)( -mic-floor -[0-9]+(\.[0-9]+)? -barge-margin [0-9]+(\.[0-9]+)? -array-state /run/ivx/respeaker\.json)?",
         "respeaker.env": r"AGCONOFF=0|AGCGAIN=[0-9]+(\.[0-9]+)?",
         "android-auto.env": r"IVX_AA_(DECODER|CONVERT|VIDEO|MARGINS)=\S+", "board": r"(HEADPHONE_SOCKET|BLUETOOTH)=on|BLUETOOTH_LINK=(mini|115200|230400|460800|921600|1500000|3000000)"}


class Platforms(unittest.TestCase):
    def test_folders(self):
        kinds = []
        for folder in FOLDERS:
            with self.subTest(folder.name):
                self.assertRegex(folder.name, r"^[a-z0-9]+-[a-z0-9]+-IVX$")
                said = json.loads((folder / "platform.json").read_text())
                self.assertEqual(sorted(said), ["device_type", "version"])
                self.assertIs(type(said["version"]), int)
                kinds.append(said["device_type"])
                for path in folder.iterdir():
                    self.assertIn(path.name, {"platform.json", "audio.conf", "nina.env", "android-auto.env", "respeaker.env", folder.name + ".conf"})
                    self.assertTrue(path.is_file() and not path.is_symlink() and not path.stat().st_mode & 0o111, path.name)
        self.assertEqual(len(kinds), len(set(kinds)), "two folders for one kind of board")
        self.assertIn("ivx-pi4", kinds)

    def test_only_words_that_the_car_takes(self):
        for folder in FOLDERS:
            for path in folder.iterdir():
                word = WORDS.get("board" if path.name == folder.name + ".conf" else path.name)
                for line in path.read_text().splitlines() if word else ():
                    if line and not line.startswith("#"):
                        self.assertIsNotNone(re.fullmatch(word, line), f"{folder.name}/{path.name}: {line}")

    # The array's values: both, each once, its gain off, in the range ivx-hmi's table takes (audio/Respeaker.h: AGCGAIN
    # 1..1000): a file with AGCGAIN alone, or a value ivx-audiod refuses, would leave the array's own gain on while she
    # takes the board's levels. A board with the array's levels in nina.env has the file and the state (its udev rule is
    # ivx-audiod's package's, meta-ivx: a configuration package writes only target.d and WirePlumber's file).
    def test_the_arrays_values_and_her_levels_together(self):
        for folder in FOLDERS:
            env, nina = (folder / n for n in ("respeaker.env", "nina.env"))
            with self.subTest(folder.name):
                levels = nina.exists() and "-array-state" in nina.read_text()
                self.assertEqual(env.exists(), levels, "respeaker.env without her levels for it, or her levels without it")
                if not env.exists():
                    continue
                lines = [l for l in env.read_text().splitlines() if l and not l.startswith("#")]
                self.assertEqual(sorted(l.split("=")[0] for l in lines), ["AGCGAIN", "AGCONOFF"])
                values = dict(l.split("=") for l in lines)
                self.assertEqual(values["AGCONOFF"], "0")
                self.assertTrue(1 <= float(values["AGCGAIN"]) <= 1000)

    # The array's output is held open (its suspend after 5 s, opened again at her next answer: the owner's pop), and nothing else is:
    # a device that is never suspended keeps its sound path awake.
    def test_only_the_arrays_output_is_held_open(self):
        for folder in FOLDERS:
            conf = folder / "audio.conf"
            if not conf.exists():
                continue
            with self.subTest(folder.name):
                text = conf.read_text()
                for line in [l for l in text.splitlines() if "session.suspend-timeout-seconds" in l and not l.lstrip().startswith("#")]:
                    assert "session.suspend-timeout-seconds = 0" in line, line
                    rule = text[:text.index(line)].rsplit("matches", 1)[1]
                    assert '"~alsa_output.usb-SEEED_ReSpeaker_4_Mic_Array.*"' in rule, rule


if __name__ == "__main__":
    unittest.main()

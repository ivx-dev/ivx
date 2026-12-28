"""config/platforms: every folder is what the class ivx-config (meta-ivx) can make a package of, for one kind of board."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "config/platforms"
FOLDERS = sorted(p for p in ROOT.iterdir() if p.is_dir())
WORDS = {"nina.env": r"NINA_MIC_ARGS=-audio (respeaker|pipewire)", "android-auto.env": r"IVX_AA_(DECODER|CONVERT|VIDEO|MARGINS)=\S+", "board": r"(HEADPHONE_SOCKET|BLUETOOTH)=on"}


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
                    self.assertIn(path.name, {"platform.json", "audio.conf", "nina.env", "android-auto.env", folder.name + ".conf"})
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


if __name__ == "__main__":
    unittest.main()

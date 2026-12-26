"""Every ssh call of these test commands turns connection sharing off ("-S none"): this machine's ~/.ssh/config has
Host * ControlMaster auto, and a call without it may go through a connection opened earlier to another guest on the same port
(a key or a reading would then come from the wrong unit)."""
import pathlib
import re
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
MINE = ["nina_catalogue.py", "nav_ui.py", "provision_steps.py", "sec_t09a.py", "climate_d3.py"]


class NoSharing(unittest.TestCase):
    def test_every_ssh_call_turns_sharing_off(self):
        for name in MINE:
            text = (HERE / name).read_text()
            for m in re.finditer(r'\["ssh",([^\]]*)', text):
                with self.subTest(file=name, at=text[:m.start()].count("\n") + 1):
                    self.assertTrue('"-S", "none"' in m.group(1) or "ControlPath=none" in m.group(1), m.group(0)[:80])


if __name__ == "__main__":
    unittest.main()

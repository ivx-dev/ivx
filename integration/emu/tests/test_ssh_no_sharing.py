"""Every ssh call of the programs here turns connection sharing off ("-S none"): this machine's ~/.ssh/config has
Host * ControlMaster auto, and a call without it may go through a connection opened earlier to another guest on the same port
(a key or a reading would then come from the wrong unit). The one exception, ivxemu.logcopy, keeps one connection for its
passes on a socket of its own ("-S", self.sock, in a folder that mkdtemp made for that one copy): -S stands over the
configuration's ControlPath, so no connection of another guest is gone through either."""
import pathlib
import re
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
ALL = sorted(p for p in HERE.rglob("*.py") if p.parent != HERE / "tests")


class NoSharing(unittest.TestCase):
    def test_every_ssh_call_turns_sharing_off(self):
        seen = 0
        for p in ALL:
            text = p.read_text()
            for m in re.finditer(r'\[(?:"ssh"|ssh),([^\]]*)', text):
                seen += 1
                with self.subTest(file=str(p.relative_to(HERE)), at=text[:m.start()].count("\n") + 1):
                    self.assertTrue("*shell.alone()" in m.group(1) or '"-S", "none"' in m.group(1) or "ControlPath=none" in m.group(1)
                                    or p.name == "logcopy.py" and '"-S", self.sock' in m.group(1), m.group(0)[:80])
        self.assertGreater(seen, 9)                      # they are found at all


if __name__ == "__main__":
    unittest.main()

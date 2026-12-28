"""The guest's com for a station (vm.com_host, IVXEMU_COM_HOST): at one address of this machine's own, never at every one;
every other forward stays on 127.0.0.1."""
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from ivxemu import demo, vm  # noqa: E402


def line(**kw):
    return " ".join(vm.Vm(vm.VmConfig(**kw), None).command_line())


class ComHost(unittest.TestCase):
    def test_refused(self):
        for address, said in (("", "is empty"), ("  ", "is empty"), ("0.0.0.0", "every address"), ("::", "every address"),
                              ("192.0.2.7", "not an address of this machine"), ("::1", "IPv4 alone"),
                              ("station.example.invalid", "is no address")):
            with self.subTest(address=address):
                with self.assertRaises(ValueError) as e:
                    vm.com_host(address)
                self.assertIn(said, str(e.exception))

    def test_refused_when_started_too(self):
        """A run directory's guest.json is read again on a restart: what it says is checked at that moment as well."""
        for address in ("0.0.0.0", "192.0.2.7"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                line(com_host=address)

    def test_one_address_of_its_own(self):
        got = line(com_host="127.0.0.1", ssh_port=2296)
        self.assertIn(",hostfwd=tcp:127.0.0.1:7700-:7700", got)
        self.assertEqual(got.count(":7700-:7700"), 1)
        self.assertIn("hostfwd=tcp:127.0.0.1:2296-:22", got)
        # CONTROL: none without it, and no forward of any other address
        plain = line(ssh_port=2296)
        self.assertNotIn(":7700-:7700", plain)
        self.assertEqual(sorted(set(a.split(":")[1] for a in plain.split("hostfwd=tcp")[1:])), ["127.0.0.1"])

    def test_from_the_environment(self):
        with tempfile.TemporaryDirectory() as run:
            with mock.patch.dict(os.environ, {"IVXEMU_COM_HOST": "127.0.0.1"}):
                self.assertEqual(demo.config("/images/x.wic.vmdk", run=pathlib.Path(run)).com_host, "127.0.0.1")
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("IVXEMU_COM_HOST", None)
                self.assertEqual(demo.config("/images/x.wic.vmdk", run=pathlib.Path(run)).com_host, "")


if __name__ == "__main__":
    unittest.main()

"""Each rule of the address ledger refuses the case it is there for."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from check_addresses import LEDGER, SHARED, Ledger, addresses, check, check_manifests, check_vehicle, manifest  # noqa: E402

TEXT = LEDGER.read_text()


def art(package, *nodes):
    return f"package {package}\n" + "".join(
        f"node atomic {name} {{\n    tipc type={kind} instance={instance}\n}}\n" for name, kind, instance in nodes)


class LedgerRows(unittest.TestCase):
    def refused(self, old, new, words):
        self.assertEqual(TEXT.count(old), 1, old)
        self.assertRegex("\n".join(Ledger(TEXT.replace(old, new)).problems), words)

    def test_the_ledger_is_clean(self):
        self.assertEqual(Ledger(TEXT).problems, [])

    def test_a_number_given_twice(self):
        self.refused("type: 0xd0495303,", "type: 0xd0495302,", "0xd0495302 is given twice")

    def test_a_retired_number_given_again(self):
        self.refused("type: 0xd0495303,", "type: 0xd0495001,", "0xd0495001 is given twice")

    def test_a_plugin_id_given_twice(self):
        self.refused("id: 2, name: cabin", "id: 1, name: cabin", "plugin id 1 is given twice")

    def test_plugin_zero(self):
        self.refused("id: 2, name: cabin", "id: 0, name: cabin", "0 is never a plugin")

    def test_a_prefix(self):
        self.refused("prefix: weather", "prefix: radio", "prefix radio is given twice")
        for wrong in ("web_radio", "Weather", "7up", "''"):
            self.refused("prefix: weather", f"prefix: {wrong}", "is not lower case letters and digits")

    def test_another_prefix(self):
        self.refused("type: 0xd0495303,", "type: 0xd0500003,", "not a range under 0xd0495")


class Models(unittest.TestCase):
    def problems(self, *texts):
        with tempfile.TemporaryDirectory() as tmp:
            for number, text in enumerate(texts):
                (Path(tmp) / f"{number}.art").write_text(text)
            return "\n".join(check(Ledger(TEXT), [Path(tmp)])[0])

    RADIO = art("system.web_radio", ("RadioNode", "0xD0495301", 1), ("RadioView", "0xD0495302", 1))
    CORE = next(p for p in SHARED if p.stem == "ivi_core").read_text()

    def test_the_radio_beside_the_core(self):
        self.assertEqual(self.problems(self.RADIO, self.CORE), "")

    def test_no_plugin_asks_who_sits_where(self):
        asks = "// requires CabinSeating\n" + self.RADIO.replace("instance=1\n}", "instance=1\n    ports { client seats requires CabinSeating }\n}", 1)
        self.assertIn("system.web_radio is a plugin's and may not ask CabinSeating", self.problems(asks))
        self.assertIn("system.web_radio is a plugin's and may not ask TurnSeat", self.problems(asks.replace("CabinSeating", "TurnSeat")))
        self.assertIn("system.web_radio is a plugin's and may not ask ProfileSwitching", self.problems(asks.replace("CabinSeating", "ProfileSwitching")))
        self.assertEqual(self.problems(asks.replace("CabinSeating", "ProfileReading")), "")
        self.assertEqual(self.problems(self.RADIO + "// requires CabinSeating\n"), "")
        self.assertEqual(self.problems(asks.replace("system.web_radio", "system.other").replace("0xD0495301 instance=1", "0xd0495303 instance=0").split("node atomic RadioView")[0]), "")

    def test_two_nodes_at_one_address(self):
        self.assertIn("used twice", self.problems(self.CORE, art("system.other", ("Core", "0xd0495302", 0))))

    def test_one_node_twice_in_one_file(self):
        self.assertIn("used twice", self.problems(art("a.b", ("N", "0xd0495303", 0), ("N", "0xd0495303", 0))))

    def test_a_copy_of_a_model_is_the_same_node(self):
        self.assertEqual(self.problems(self.RADIO, self.RADIO), "")

    def test_refused_addresses(self):
        for kind, instance, words in (
                ("0xd0495fff", 0, "not in the ledger"), ("0xd0500001", 1, "not in the ledger"),
                ("0xd0495001", 0, "retired"), ("0xd0495305", 0, "is nina-port's, package system.nina_port"),
                ("0xd0495303", 1, "only instance is 0"), ("0xd0495301", 0, "no plugin's id"),
                ("0xd0495301", 60000, "no plugin's id"), ("0xd0495301", 1, "plugin web-radio's"),
                ("0xd0495301", 2, "does not name yet"), ("0xd0495704", 0, "belongs to system.ivxapi.Radio")):
            with self.subTest(kind=kind, instance=instance):
                self.assertIn(words, self.problems(art("system.x", ("N", kind, instance))))

    def test_a_reserved_role(self):
        ledger = Ledger(TEXT.replace("role: audio, instances: zero, state: given", "role: audio, instances: zero, state: reserved"))
        self.assertEqual(ledger.refuses(0xd0495303, 0, "system.x.N"), "is reserved for audio")

    def test_a_shared_package_is_declared_once(self):
        self.assertEqual([p.name for p in SHARED], ["dials.art", "heard_from.art", "ivi_core.art", "ivx_plugin.art", "keyboard.art", "nina_agenda.art", "nina_intents.art", "nina_narration.art", "nina_page.art",
                                                      "nina_port.art", "nina_routines.art", "nina_settings.art", "nina_timers.art", "profile.art", "vehicle_observer.art"])
        texts = [p.read_text() for p in SHARED]
        self.assertEqual(self.problems(*texts, *texts, "package system.x\nimport system.ivx_plugin.*\n"), "")
        for source, text in zip(SHARED, texts):
            package = f"package system.{source.stem}\n"
            self.assertIn(package, text)
            for changed in (text + "\n", text.replace("// ", "//", 1), text.replace("}", " }", 1),
                            package + "message M { bool a }\n", package + "node atomic N {\n}\n"):
                with self.subTest(source=source.name, changed=changed[-40:]):
                    self.assertNotEqual(changed, text)
                    self.assertIn(f"not {source.name} of ivx, byte for byte", self.problems(changed))

    def test_who_runs_a_shared_node_is_not_shared(self):
        core = "package system.ivi_core\n// node\ncomposition IviCore { prototype CorePort core_port }\n" \
               "cluster IvxCore { composition IviCore ivi_core }\n"
        self.assertEqual(self.problems(core), "")

    def test_a_plugin_that_declares_ninas_node_again(self):
        port = next(p for p in SHARED if p.stem == "nina_port").read_text()
        problems = self.problems(port, art("system.web_radio", ("NinaAgent", "0xd0495305", 0)))
        self.assertIn("used twice", problems)
        self.assertIn("is nina-port's, package system.nina_port", problems)

    def test_nobody_else_answers_for_the_observer(self):
        self.assertIn("is vehicle-observer's, package system.vehicle_observer",
                      self.problems(art("system.weather", ("Mine", "0xd0495201", 0))))

    def test_what_cannot_be_read_is_refused(self):
        self.assertIn("cannot be read", self.problems("node atomic N { tipc type=0xd0495303 instance=0 }\n"))
        self.assertIn("cannot be read", self.problems("package a\nnode atomic N { tipc type=RADIO instance=0 }\n"))

    def test_decimal_and_comments(self):
        text = 'package a.b // tipc type=0x1 instance=0\n/* node atomic No { tipc } */\n' \
               'node atomic N { tipc type=3494466307 instance=0x0 }\n'
        self.assertEqual(addresses(text), [(0xd0495303, 0, "a.b.N")])


class Manifests(unittest.TestCase):
    def refused(self, text, words):
        problems = manifest(Ledger(TEXT), text)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn(words, problems[0])

    def test_the_radio(self):
        self.assertEqual(manifest(Ledger(TEXT), "name: web-radio\nid: 1\n"), [])
        hosts = "hosts: [ice2.somafm.com, stream.srg-ssr.ch, xn--bcher-kva.example, '*.a.example']\n"
        self.assertEqual(manifest(Ledger(TEXT), "name: web-radio\nid: 1\n" + hosts), [])

    def test_a_plugin_without_a_node(self):
        self.assertEqual(manifest(Ledger(TEXT), "name: a-view\n"), [])

    def test_a_wrong_name_or_id(self):
        self.refused("name: web_radio\nid: 1\n", "id 1 belongs to web-radio, not to web_radio")
        self.refused("name: web-radio\nid: 2\n", "id 2 belongs to cabin")
        self.refused("name: web-radio\nid: 77\n", "id 77 is no plugin's")
        self.refused("name: web-radio\nid: '1'\n", "id '1' is no plugin's")
        self.refused("name: web-radio\nid: true\n", "id True is no plugin's")
        self.refused("name: web-radio\n", "the ledger gave it 1")

    def test_what_is_no_host(self):
        for host in ("https://a.example", "a.example:443", "a.example/x", "'*'", "'*.example'", "'a.*.example'", "'*a.example'", "A.example", "localhost",
                     "192.0.2.1", "-a.example", "a..example", "'a.example\\n'", '"a.example\\n"', "7", "null", "''"):
            with self.subTest(host=host):
                self.refused(f"name: web-radio\nid: 1\nhosts: [{host}]\n", "is not a host name")
        self.refused("name: web-radio\nid: 1\nhosts: a.example\n", "hosts is not a list")
        self.refused("name: web-radio\nid: 1\nhosts: [a.example, a.example]\n", "is there twice")

    def test_what_cannot_be_read(self):
        self.refused("name: [", "cannot be read")
        self.refused("- a\n", "is not a table")

    def test_they_are_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "plugins/x").mkdir(parents=True)
            (Path(tmp) / "plugins/x/plugin.yaml").write_text("name: x\nid: 1\n")
            problems, count = check_manifests(Ledger(TEXT), [Path(tmp)])
        self.assertEqual((len(problems), count), (1, 1))

    def test_only_the_template_folder_is_left_out(self):
        for folder, wrong in (("plugins/template", 0), ("plugins/templates", 2), ("a/plugins/template", 2)):
            with self.subTest(folder=folder), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / folder / "system").mkdir(parents=True)
                (Path(tmp) / folder / "plugin.yaml").write_text("name: @PACKAGE@\nid: @ID@\n")
                (Path(tmp) / folder / "system/package.art").write_text(art("a.b", ("N", "0xd0495301", "@ID@")))
                ledger, roots = Ledger(TEXT), [Path(tmp)]
                self.assertEqual(len(check(ledger, roots)[0] + check_manifests(ledger, roots)[0]), wrong)

    def nina(self, number=1, **files):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "nina/rules").mkdir(parents=True)
            ledger = Ledger(TEXT)
            (Path(tmp) / "plugin.yaml").write_text(f"name: {ledger.plugins[number]['name']}\nid: {number}\n")
            for name, text in files.items():
                name = "tools.yaml" if name == "tools" else f"rules/{name}." + ("llp" if name == "port" else "yaml")
                (Path(tmp) / "nina" / name).write_text(text)
            return "\n".join(check_manifests(ledger, [Path(tmp)])[0])

    def test_names_for_nina(self):
        self.assertEqual(self.nina(
            tools="tools: [{name: radio_play}, {name: radio_now}]", intent="verbs: [{verb: RADIO_PLAY}]",
            host="readings: {tool: radio_readings}",
            port="type radio_verb < offered {radio_play % play_it\n radio_stop}.\n% type x < offered {y}.\n"), "")
        self.assertEqual(self.nina(host="verbs: {}"), "")

    def test_a_name_without_the_prefix(self):
        for files in ({"tools": "tools: [{name: radio_now}, {name: play}]"}, {"tools": "tools: [{name: radioplay}]"},
                      {"tools": "tools: [{name: radio_}]"}, {"tools": "tools: [{name: web_radio_play}]"},
                      {"intent": "verbs: [{verb: PLAY}]"}, {"host": "readings: {tool: readings}"},
                      {"port": "type v < offered {radio_play play}."}):
            with self.subTest(files=files):
                problems = self.nina(**files)
                self.assertIn("does not begin with radio_", problems)
                self.assertNotIn("\n", problems)

    def test_names_that_cannot_be_checked(self):
        self.assertIn("nina/tools.yaml cannot be read", self.nina(tools="tools: 7"))
        self.assertIn("nina/rules/intent.yaml cannot be read", self.nina(intent="a: ["))
        self.assertIn("gave persona-elio no prefix", self.nina(number=7, tools="tools: [{name: elio_say}]"))



class Vehicle(unittest.TestCase):
    """What may be set in the vehicle has one writer."""
    FAN = "Vehicle.Cabin.HVAC.Station.Row1.Driver.FanSpeed"
    ROW = '{{"%s", Kind::Whole, 0, 100, %s}, Use::Fan, "driver"},\n'

    def problems(self, files, ledger=TEXT):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                (Path(tmp) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / name).write_text(text)
            return "\n".join(check_vehicle(Ledger(ledger), [Path(tmp)])[0])

    HVAC = {"plugins/hvac/plugin.yaml": "name: hvac\n"}

    def test_the_owner_of_the_ledger(self):
        self.assertEqual(self.problems({**self.HVAC, "plugins/hvac/Signals.h": self.ROW % (self.FAN, "true"), "x.scope": f"# its own\ngroup:theia\nactuate:{self.FAN}\n"}), "")

    def test_a_second_writer(self):
        self.assertIn("is set by hvac alone, in its own plugin", self.problems({**self.HVAC, "vehicle/link/x.h": "", "vehicle/Air.cc": self.ROW % (self.FAN, "true")}))
        self.assertIn("is set by hvac alone", self.problems({**self.HVAC, "plugins/air/plugin.yaml": "name: test-air\n",
                                                             "plugins/air/Air.cc": (self.ROW % (self.FAN, "true")).replace("Kind", "ivx::vehicle::Kind").replace(", ", ",\n ")}))

    def test_a_repository_of_a_plugin(self):
        core = {"core/Signals.h": self.ROW % (self.FAN, "true")}
        self.assertEqual(self.problems({"plugin.yaml": "name: hvac\n", **core}), "")
        self.assertEqual(self.problems({"climate/plugin.yaml": "name: hvac\n", **core}), "")     # shared code beside its plugins
        self.assertIn("is set by hvac alone", self.problems({"plugin.yaml": "name: diagnostics\n", **core}))

    def test_who_reads_or_tests_is_no_writer(self):
        self.assertEqual(self.problems({"plugins/a.h": self.ROW % (self.FAN, "false"), "plugins/b.h": f'{{"{self.FAN}", Kind::Whole, 0, 100}},',
                                        "plugins/air_test.cpp": self.ROW % (self.FAN, "true")}), "")

    def test_a_domain_that_nobody_was_given(self):
        self.assertIn("names nobody who sets it", self.problems({"vehicle/a.h": self.ROW % ("Vehicle.Body.Horn.IsActive", "true")}))
        self.assertIn("names nobody who sets it", self.problems({"vehicle/a.h": self.ROW % ("Vehicle.Cabin.HVACs.Fan", "true")}))

    def test_tokens(self):
        self.assertIn("may be set with a.scope already", self.problems({"a.scope": f"actuate:{self.FAN}", "b.scope": f"read actuate:{self.FAN}"}))
        self.assertIn("may be set with a.scope already", self.problems({"a.scope": f"actuate:{self.FAN}", "b.scope": "actuate:Vehicle.Cabin.HVAC.Station"}))
        self.assertIn("one token for the domains of cabin-management and hvac", self.problems({"a.scope": f"actuate:{self.FAN}\nactuate:Vehicle.Body.Hood.IsOpen"}))
        for wide in ("actuate", "actuate:Vehicle.Cabin.HVAC.*", "actuate:Vehicle.Cabin.HVAC", "actuate:Vehicle.Cabin", "actuate:Vehicle.Speed"):
            self.assertIn("which the ledger gives to nobody", self.problems({"a.scope": f"read:Vehicle.Speed\n{wide}\n"}))
        self.assertEqual(self.problems({"vehicle.scope": "read provide actuate", "reader.scope": "read"}), "")

    def test_a_path_that_one_package_provides(self):
        path = "Vehicle.Cabin.Infotainment.HMI.DayNightMode"
        own = f"# its own\ngroup:x\nprovide:{path}\nread:Vehicle.Speed\n"
        self.assertEqual(self.problems({"a.scope": own}), "")
        self.assertIn("may be provided with a.scope already", self.problems({"a.scope": own, "b.scope": f"provide:{path}"}))
        for wide in ("Vehicle.Cabin.Infotainment.HMI", "Vehicle.Cabin.Infotainment.HMI.*", path + ".X", "Vehicle.Speed", ""):
            self.assertIn("which the ledger gives to nobody", self.problems({"a.scope": f"provide:{wide}"}))
        for more in ("provide", "actuate", f"actuate:{self.FAN}"):
            self.assertIn("provides nothing else and sets nothing", self.problems({"a.scope": own + more}))
        self.assertIn("which the ledger gives to nobody", self.problems({"a.scope": f"actuate:{path}"}))

    def test_the_exact_place_has_one_reader(self):
        for wide in ("Vehicle.CurrentLocation.Latitude", "Vehicle.CurrentLocation", "Vehicle.CurrentLocation.*", "Vehicle"):
            self.assertIn("which navigation alone reads", self.problems({"a.scope": f"read:{wide}"}))
            self.assertEqual(self.problems({"plugin.yaml": "name: navigation\n", "a.scope": f"read:{wide}"}), "")

    def test_a_row_that_cannot_be_read(self):
        words = "no row of hvac sets anything"
        self.assertIn(words, self.problems({**self.HVAC, "vehicle/link/Readings.h": "", "plugins/hvac/Signals.h": self.ROW % (self.FAN, "kMaySet")}))
        self.assertEqual(self.problems({**self.HVAC, "vehicle/link/Readings.h": "", "plugins/hvac/Signals.h": self.ROW % (self.FAN, "true")}), "")

    def test_the_ledgers_own_rows(self):
        row = "  - {domain: Vehicle.Cabin.HVAC, owner: hvac, alone: sets}\n"
        self.assertEqual(TEXT.count(row), 1)
        for new, words in ((row * 2, "one is in the other"), (row + row.replace("HVAC", "HVAC.Station").replace("hvac", "weather"), "one is in the other"),
                           (row.replace("HVAC", "*"), "is not the path of one domain"), (row.replace("hvac", "nobody"), "which is no role and no plugin"),
                           (row.replace("sets", "writes"), "is sets, reads or provides"),
                           (row.replace("sets", "provides"), "which is no package of the system"),
                           (row.replace("hvac", "ivx-hvac").replace("sets", "provides").replace("HVAC", "*"), "is not the path of one domain")):
            self.assertRegex("\n".join(Ledger(TEXT.replace(row, new)).problems), words)


if __name__ == "__main__":
    unittest.main()

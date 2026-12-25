"""trace.py against planted ledgers: each fault gives its own verdict, naming the row (IVX-VAL-002 R1)."""
from pathlib import Path
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

import importlib.util

# By its path: the standard library has a module named trace too.
_spec = importlib.util.spec_from_file_location("ivx_trace", Path(__file__).resolve().parents[1] / "trace.py")
tr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tr)

IDS = "EXP-T01\nEXP-T02\nEXP-T03\nAUD-T01\nAUD-T02\nAUD-T03\nAUD-T04\nHMI-T25\nSW T2\n"
HEADER = "| Test | Host | Image | What shows it |\n|---|---|---|---|\n"
EVIDENCE = ("# ivx-evidence 1\nids: HMI-T25\nresult: PASS HMI-T25 3/3\ntier: V2i\ncommits: ivx-hmi=abc\n"
            "date: 2026-12-25 15:25 EET (pascal)\nran-by: claudia\nstimulus: the car changes it\n\nthe run\n")


class Trace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.root, self.docs, self.hmi = base / "ivx", base / "docs", base / "hmi"
        (self.root / "integration/evidence/run1").mkdir(parents=True)
        self.docs.mkdir()
        (self.docs / "ids.txt").write_text(IDS)
        (self.hmi / "tests/radio").mkdir(parents=True)
        (self.hmi / "tests/radio/BUILD.bazel").write_text('cc_test(name = "radio_test")\nnode_plugin("hvac", "Hvac")\n')
        (self.root / "integration/evidence/run1/hmi-t25.txt").write_text(EVIDENCE)

    def tearDown(self):
        self.tmp.cleanup()

    def ledger(self, rows, baseline=None):
        (self.root / "integration/g1.md").write_text("# G1\n\n" + HEADER + "".join(r + "\n" for r in rows))
        if baseline is not None:
            (self.root / "integration/trace-baseline.json").write_text(json.dumps(baseline))
        out = io.StringIO()
        with redirect_stdout(out):
            code = tr.main([str(self.root), str(self.docs), str(self.hmi)])
        return code, out.getvalue()

    def test_clean(self):
        code, out = self.ledger([
            "| EXP-T01 Nina stopped | **PASS** | — | `//tests/radio:radio_test` |",
            "| EXP-T02 a macro's test | **PASS** | — | `//tests/radio:hvac_own_test` |",
            "| HMI-T25 from outside | — | **PASS** | [the run](evidence/run1/hmi-t25.txt) |",
            "| EXP-T03 not built yet | NOT_RUN | NOT_RUN | nothing |",
            "| AUD-T01 to T03 blocked | BLOCKED | — | no receiver |"])
        self.assertEqual(code, 0, out)
        self.assertIn("trace: 0 problems", out)

    def test_matrix_out_of_date(self):
        rows = ["| HMI-T25 from outside | — | **PASS** | [the run](evidence/run1/hmi-t25.txt) |"]
        (self.root / "integration/m6-subset.md").write_text("| Id | What |\n|---|---|\n| HMI-T25 | from outside |\n")
        self.ledger(rows)
        with redirect_stdout(io.StringIO()):
            tr.main([str(self.root), str(self.docs), str(self.hmi), "--matrix", str(self.root / "integration/matrix.md")])
        matrix = (self.root / "integration/matrix.md").read_text()
        self.assertIn("| HMI-T25 | NOT_RUN | PASS (g1.md) |", matrix)
        code, out = self.ledger(rows)
        self.assertEqual(code, 0, out)
        (self.root / "integration/matrix.md").write_text(matrix.replace("PASS (g1.md)", "NOT_RUN"))
        code, out = self.ledger(rows)
        self.assertEqual(code, 1)
        self.assertIn("integration/matrix.md is not what the ledgers and m6-subset.md give", out)

    def test_unknown_id(self):
        code, out = self.ledger(["| EXP-T99 made up | NOT_RUN | — | |"])
        self.assertEqual(code, 1)
        self.assertIn("g1.md:5 'EXP-T99 made up': EXP-T99 is in no register", out)

    def test_ranges_expand(self):
        self.assertEqual(tr.ids_in("AUD-T01 to T03, T04 and SW T2"),
                         ["AUD-T01", "AUD-T02", "AUD-T03", "AUD-T04", "SW T2"])

    def test_pass_without_record(self):
        code, out = self.ledger(["| EXP-T01 Nina stopped | **PASS** | — | it worked |"])
        self.assertEqual(code, 1)
        self.assertIn("'EXP-T01 Nina stopped': a PASS that names no record", out)

    def test_pass_on_a_subject_alone(self):
        code, out = self.ledger(["| EXP-T01 Nina stopped | **PASS** | — | s-fd30baf8 `steps/x.md` |"])
        self.assertEqual(code, 1)
        self.assertIn("a PASS recorded on a subject, not filed here", out)
        code, out = self.ledger(["| EXP-T01 Nina stopped | **PASS** | — | s-fd30baf8 `steps/x.md` |"],
                                {"recorded_on_a_subject": ["g1.md|EXP-T01 Nina stopped"]})
        self.assertEqual(code, 0, out)  # an old one, on the list that only shrinks

    def test_evidence_taken_away(self):
        (self.root / "integration/evidence/run1/hmi-t25.txt").unlink()
        code, out = self.ledger(["| HMI-T25 from outside | — | **PASS** | [the run](evidence/run1/hmi-t25.txt) |"])
        self.assertEqual(code, 1)
        self.assertIn("'HMI-T25 from outside': file evidence/run1/hmi-t25.txt does not exist", out)

    def test_target_taken_out_of_its_build(self):
        (self.hmi / "tests/radio/BUILD.bazel").write_text('cc_test(name = "other_test")\n')
        code, out = self.ledger(["| EXP-T01 Nina stopped | **PASS** | — | `//tests/radio:radio_test` |"])
        self.assertEqual(code, 1)
        self.assertIn("'EXP-T01 Nina stopped': test target //tests/radio:radio_test not found at the pins", out)

    def test_two_rows_disagree_in_one_tier(self):
        (self.root / "integration/g2.md").write_text(
            "# G2\n\n| Row | Status on the image | What |\n|---|---|---|\n| EXP-T01 again | NOT_RUN | — |\n")
        code, out = self.ledger(["| EXP-T01 Nina stopped | — | **PASS** | `//tests/radio:radio_test` |"])
        self.assertEqual(code, 1)
        self.assertIn("EXP-T01 at V2i: PASS (g1.md:5", out)

    def test_carried_row_in_two_tiers_is_no_contradiction(self):
        (self.root / "integration/g2.md").write_text(
            "# G2\n\n| Row | Status on the image | What |\n|---|---|---|\n| EXP-T01 again | NOT_RUN | — |\n")
        code, out = self.ledger(["| EXP-T01 Nina stopped | **PASS** | — | `//tests/radio:radio_test` |"])
        self.assertEqual(code, 0, out)

    def test_new_evidence_without_header(self):
        (self.root / "integration/evidence/run1/new.txt").write_text("PASS EXP-T01\n")
        code, out = self.ledger([])
        self.assertEqual(code, 1)
        self.assertIn("integration/evidence/run1/new.txt: evidence without the header", out)
        code, out = self.ledger([], {"unheadered_evidence": ["integration/evidence/run1/new.txt"]})
        self.assertEqual(code, 0, out)

    def test_header_lacking_a_key(self):
        (self.root / "integration/evidence/run1/hmi-t25.txt").write_text(EVIDENCE.replace("ran-by: claudia\n", ""))
        code, out = self.ledger([])
        self.assertEqual(code, 1)
        self.assertIn("hmi-t25.txt: header lacks ran-by", out)


if __name__ == "__main__":
    unittest.main()

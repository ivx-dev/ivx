"""nightly.py against planted runs: a night missed, a run failed, a first night not come, and all well (IVX-VAL-002 R3)."""
from pathlib import Path
import datetime as dt
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr

_spec = importlib.util.spec_from_file_location("ivx_nightly", Path(__file__).resolve().parents[1] / "nightly.py")
nl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nl)

NOW = dt.datetime(2026, 12, 28, 9, 0, tzinfo=dt.timezone.utc)


def run(at, conclusion="success", n=1):
    return {"createdAt": at, "conclusion": conclusion, "databaseId": n}


class Judge(unittest.TestCase):
    def test_last_night_is_well(self):
        self.assertEqual(nl.judge([run("2026-12-28T01:30:00Z")], 24, "2026-12-25", NOW), "ok")

    def test_a_night_missed(self):
        self.assertEqual(nl.judge([run("2026-12-26T01:30:00Z")], 24, "2026-12-25", NOW), "missed")

    def test_the_last_run_failed(self):
        self.assertEqual(nl.judge([run("2026-12-26T01:30:00Z", "success", 1), run("2026-12-28T01:30:00Z", "failure", 2)],
                                  24, "2026-12-25", NOW), "failed")

    def test_no_run_before_the_first_night(self):
        self.assertEqual(nl.judge([], 24, "2026-12-28", NOW), "not yet")

    def test_no_run_long_after_the_schedule_came(self):
        self.assertEqual(nl.judge([], 24, "2026-12-25", NOW), "missed")

    def test_a_week_is_a_week(self):
        self.assertEqual(nl.judge([run("2026-12-22T11:00:00Z")], 168, "2026-12-20", NOW), "ok")


class Page(unittest.TestCase):
    def test_the_page_names_the_bad_line_and_fails(self):
        given = {f"{r}|{w}": [run("2026-12-28T01:30:00Z")] for r, w, _, _ in nl.NIGHTLIES}
        bad = nl.NIGHTLIES[2]
        given[f"{bad[0]}|{bad[1]}"] = [run("2026-12-28T01:41:00Z", "failure", 7)]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, "runs.json"); p.write_text(json.dumps(given)); out = Path(d, "nightly.md")
            err = io.StringIO()
            with redirect_stderr(err):
                code = nl.main(["--runs", str(p), "--out", str(out)], now=NOW)
            self.assertEqual(code, 1)
            self.assertIn("NIGHTLY ivx-dev/ivx-hmi IVX host: failed", err.getvalue())
            self.assertIn("| ivx-dev/ivx-hmi | IVX host | 24 h | **failed** | 2026-12-28 01:41 failure 7 |", out.read_text())


if __name__ == "__main__":
    unittest.main()

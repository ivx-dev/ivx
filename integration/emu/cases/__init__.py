"""The cases. Each module defines ID, TITLE, TARGETS (vm, board), NEEDS (artifacts installed into the target first),
SOUND and SCREEN (which evidence to keep), and run(ctx) -> Outcome. A case decides BLOCKED itself, from a checked
absence on the target (never assumed), and says what it looked for."""
import importlib
from dataclasses import dataclass, field

PASS, FAIL, BLOCKED, NOT_RUN = "PASS", "FAIL", "BLOCKED", "NOT_RUN"
ORDER = ["E01", "E02", "E03", "E04", "E05", "E06", "E07", "E08", "E09"]
# Run only when named (--cases E10,E11): written and not yet seen to pass on three boots of an image. A case moves
# into ORDER with the run that showed it (ivx-controller, s-fd30baf8: new work is outside the image's list).
NAMED = ["E10", "E11", "E12", "E13", "E14", "E15", "E16", "E17", "E18"]
MODULES = {"E01": "e01_boot", "E02": "e02_hook", "E03": "e03_duck", "E04": "e04_board_duck",
           "E05": "e05_system_ui", "E06": "e06_nina_window", "E07": "e07_scenarios",
           "E08": "e08_access", "E09": "e09_databroker", "E10": "e10_web_radio", "E11": "e11_agent_absent",
           "E12": "e12_player_focus", "E13": "e13_sound_restarts", "E14": "e14_drive",
           "E15": "e15_climate", "E16": "e16_cabin", "E17": "e17_navigation", "E18": "e18_slice"}


@dataclass
class Outcome:
    status: str
    reason: str = ""
    checks: list = field(default_factory=list)      # [{"check": str, "pass": bool, "detail": str}]

    @staticmethod
    def of(checks, reason_ok="", blocked=None):
        if blocked:
            return Outcome(BLOCKED, blocked, checks)
        failed = [c for c in checks if not c["pass"]]
        if failed:
            return Outcome(FAIL, "; ".join(f"{c['check']}: {c['detail']}" for c in failed), checks)
        return Outcome(PASS, reason_ok, checks)


def check(name, ok, detail=""):
    return {"check": name, "pass": bool(ok), "detail": detail}


def load(case_id):
    if case_id not in MODULES:
        raise KeyError(f"no case {case_id} (known: {', '.join(ORDER + NAMED)})")
    try:
        return importlib.import_module(f"cases.{MODULES[case_id]}")
    except ModuleNotFoundError as e:
        if e.name == f"cases.{MODULES[case_id]}":
            return None             # written later (E03 and E04: claudia's part)
        raise


@dataclass
class Context:
    target: object
    rec: object
    artifacts: dict                 # name -> path in the target
    boot: int
    case_id: str

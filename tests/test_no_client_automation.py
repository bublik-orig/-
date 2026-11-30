import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"

FORBIDDEN = [
    r"\bpyautogui\b",
    r"\bpynput\b",
    r"\bkeyboard\b",
    r"\bmouse\b",
    r"\binterception\b",
    r"\bwin32api\b",
    r"\bwin32con\b",
    r"\bctypes\b",
    r"sendinput",
    r"keybd_event",
    r"mouse_event",
    r"setwindowshookex",
    r"postmessage",
    r"sendmessage",
    r"readprocessmemory",
    r"writeprocessmemory",
    r"virtualalloc",
    r"createprocess",
]
PATTERN = re.compile("|".join(FORBIDDEN), re.IGNORECASE)


class NoClientAutomationTest(unittest.TestCase):
    def test_app_has_no_client_automation_references(self):
        offenders = []
        for path in APP.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for match in PATTERN.finditer(text):
                line = text.count("\n", 0, match.start()) + 1
                offenders.append(f"{path.relative_to(ROOT)}:{line}: {match.group(0)}")
        self.assertEqual(offenders, [], "Client automation references found:\n" + "\n".join(offenders))

    def test_state_changes_are_manual(self):
        main = (APP / "main.py").read_text(encoding="utf-8")
        self.assertNotIn("add_portfolio_entry(\n                item_id=item_id", main)
        self.assertIn("add_flip_action(", main)


if __name__ == "__main__":
    unittest.main()

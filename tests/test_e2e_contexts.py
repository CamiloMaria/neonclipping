"""The browser checks must never let the app update itself: every browser context they open turns auto-update off."""
import pathlib
import unittest


class E2eContexts(unittest.TestCase):
    def test_every_context_turns_auto_update_off(self):
        lines = (pathlib.Path(__file__).parent / "e2e_ui.py").read_text(encoding="utf-8").splitlines()
        sites = [i for i, line in enumerate(lines) if ".new_context(" in line]
        self.assertGreater(len(sites), 5)
        for i in sites:
            self.assertIn("nc_auto_update", " ".join(lines[i:i + 3]), f"e2e_ui.py line {i + 1} opens a context that can auto-update")


if __name__ == "__main__":
    unittest.main()

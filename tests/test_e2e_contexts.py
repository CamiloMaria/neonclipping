"""The browser checks must never let the app update itself (every context turns auto-update off) and must trace every page they open (a load the host's network change cancels is reloaded, not reported)."""
import pathlib
import unittest


class E2eContexts(unittest.TestCase):
    def test_every_context_turns_auto_update_off(self):
        lines = (pathlib.Path(__file__).parent / "e2e_ui.py").read_text(encoding="utf-8").splitlines()
        sites = [i for i, line in enumerate(lines) if ".new_context(" in line]
        self.assertGreater(len(sites), 5)
        for i in sites:
            self.assertIn("nc_auto_update", " ".join(lines[i:i + 3]), f"e2e_ui.py line {i + 1} opens a context that can auto-update")

    def test_every_page_is_traced(self):
        lines = (pathlib.Path(__file__).parent / "e2e_ui.py").read_text(encoding="utf-8").splitlines()
        sites = [i for i, line in enumerate(lines) if ".new_page(" in line and not line.lstrip().startswith("#")]
        self.assertGreater(len(sites), 5)
        for i in sites:
            self.assertIn("watch(", " ".join(lines[i:i + 3]), f"e2e_ui.py line {i + 1} opens a page that settle() cannot reload after a network change")


if __name__ == "__main__":
    unittest.main()

"""UI pattern checks in `verify patterns` (ui-design skill): em dash, purple gradient, sparkle icons."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from principal_engineer.tools.verify import run_verify

PKG_ROOT = Path(__file__).resolve().parent.parent / "principal_engineer"
EM = "\u2014"
STAR = "\u2726"


def _scan(name: str, text: str) -> list[str]:
    with tempfile.TemporaryDirectory() as tmp:
        proj = Path(tmp)
        (proj / name).write_text(text, encoding="utf-8")
        res = run_verify(PKG_ROOT, proj, checks=("patterns",), files=[name])
    return [str(f) for f in res["by_check"]["patterns"]]


class TestUiPatterns(unittest.TestCase):
    def test_em_dash_in_html_is_flagged(self) -> None:
        self.assertTrue(any("em dash" in f for f in _scan("a.html", f"<h1>Hi {EM} there</h1>\n")))

    def test_em_dash_in_python_is_not_flagged(self) -> None:
        self.assertEqual(_scan("a.py", f"x = 'a {EM} b'\n"), [])

    def test_four_point_star_and_sparkles_name_flagged(self) -> None:
        self.assertTrue(any("sparkle" in f for f in _scan("a.html", f"<b>{STAR}</b>\n")))
        self.assertTrue(any("sparkle" in f for f in _scan("a.tsx", "<Sparkles />\n")))

    def test_purple_gradient_hex_hsl_and_tailwind_flagged(self) -> None:
        for text in (
            ".a{background:linear-gradient(135deg,\n#667eea,\n#764ba2);}\n",
            ".a{background:linear-gradient(90deg, hsl(260 80% 60%), red)}\n",
            '<div class="bg-gradient-to-r from-purple-500 to-blue-500"></div>\n',
        ):
            self.assertTrue(any("purple gradient" in f for f in _scan("a.css", text)), text)

    def test_blue_gradient_and_gradient_ending_before_purple_are_clean(self) -> None:
        text = ".a{background:linear-gradient(#2563eb,#0ea5e9)}\n.b{color:#764ba2}\n"
        self.assertEqual([f for f in _scan("a.css", text) if "gradient" in f], [])

    def test_principal_ignore_suppresses(self) -> None:
        self.assertEqual(_scan("a.html", f"<p>a {EM} b</p> <!-- principal-ignore -->\n"), [])

    def test_native_select_datalist_and_date_input_flagged(self) -> None:
        for text in ('<select name="a">\n', '<datalist id="x">\n', '<input type="date">\n', "<input type=color>\n"):
            found = [f for f in _scan("a.html", text) if "browser-default control" in f]
            self.assertEqual(len(found), 1, text)

    def test_text_input_component_and_css_not_flagged(self) -> None:
        for name, text in (
            ("a.html", '<input type="text">\n'),
            ("a.tsx", "<Select options={o} />\n"),
            ("a.css", "select { color: red }\n"),
        ):
            self.assertEqual([f for f in _scan(name, text) if "browser-default" in f], [], text)

    def test_principal_ignore_suppresses_native_control(self) -> None:
        self.assertEqual(_scan("a.html", "<select></select> <!-- principal-ignore -->\n"), [])


if __name__ == "__main__":
    unittest.main()

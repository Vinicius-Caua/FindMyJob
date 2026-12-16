"""Dark theme: the generated stylesheet covers every color class and the switch is on every page."""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _gen():
    spec = importlib.util.spec_from_file_location("tema_escuro", ROOT / "scripts" / "tema_escuro.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_dark_css_is_up_to_date():
    expected = _gen().build_css()
    current = (ROOT / "app" / "static" / "dark.css").read_text(encoding="utf-8")
    assert current == expected, "dark.css desatualizado: rode python3 scripts/tema_escuro.py"


def test_dark_colors_follow_the_rules():
    gen = _gen()
    assert gen.dark_color("bg", "white", None, None) == "rgb(15 23 42)"
    assert gen.dark_color("text", "slate", 900, None) == "rgb(241 245 249)"
    assert gen.dark_color("text", "white", None, None) is None
    assert gen.dark_color("bg", "indigo", 600, None) is None
    assert gen.dark_color("bg", "emerald", 50, 0.7) == "rgb(16 185 129 / 0.084)"
    assert gen.dark_color("bg", "slate", 900, 0.5) == "rgb(2 6 23 / 0.6)"


def test_generated_rules_cover_hover_and_file_variants(tmp_path):
    page = tmp_path / "x.html"
    page.write_text('<a class="hover:bg-slate-100 file:text-indigo-700 sm:bg-white text-white">', encoding="utf-8")
    css = _gen().build_css([page])
    assert "html.dark .hover\\:bg-slate-100:hover { background-color: rgb(30 41 59); }" in css
    assert "html.dark .file\\:text-indigo-700::file-selector-button { color: rgb(165 180 252); }" in css
    assert "sm\\:bg-white" not in css and ".text-white" not in css


def test_every_page_has_the_switch_and_stylesheet(client):
    html = client.get("/sources").text
    assert 'id="theme-toggle"' in html and "/static/dark.css" in html and "fmj-tema" in html
    assert client.get("/static/dark.css").status_code == 200

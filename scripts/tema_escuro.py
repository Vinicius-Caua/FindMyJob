"""Generate app/static/dark.css, the dark theme, from the Tailwind color classes the app uses.

The templates keep their light Tailwind classes. This script finds every color class
in app/templates, app/controllers and app/services and writes one dark override per class,
scoped to `html.dark`. Run it after adding a new color class:

    .venv/bin/python scripts/tema_escuro.py

tests/test_tema_escuro.py fails while dark.css is out of date.
"""

import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
SCAN_DIRS = [ROOT / "app" / "templates", ROOT / "app" / "controllers", ROOT / "app" / "services"]
OUTPUT = ROOT / "app" / "static" / "dark.css"

PALETTES: Dict[str, Dict[int, str]] = {
    "slate": {50: "f8fafc", 100: "f1f5f9", 200: "e2e8f0", 300: "cbd5e1", 400: "94a3b8", 500: "64748b",
              600: "475569", 700: "334155", 800: "1e293b", 900: "0f172a", 950: "020617"},
    "gray": {50: "f9fafb", 100: "f3f4f6", 200: "e5e7eb", 300: "d1d5db", 400: "9ca3af", 500: "6b7280",
             600: "4b5563", 700: "374151", 800: "1f2937", 900: "111827", 950: "030712"},
    "zinc": {50: "fafafa", 100: "f4f4f5", 200: "e4e4e7", 300: "d4d4d8", 400: "a1a1aa", 500: "71717a",
             600: "52525b", 700: "3f3f46", 800: "27272a", 900: "18181b", 950: "09090b"},
    "red": {50: "fef2f2", 100: "fee2e2", 200: "fecaca", 300: "fca5a5", 400: "f87171", 500: "ef4444",
            600: "dc2626", 700: "b91c1c", 800: "991b1b", 900: "7f1d1d", 950: "450a0a"},
    "orange": {50: "fff7ed", 100: "ffedd5", 200: "fed7aa", 300: "fdba74", 400: "fb923c", 500: "f97316",
               600: "ea580c", 700: "c2410c", 800: "9a3412", 900: "7c2d12", 950: "431407"},
    "amber": {50: "fffbeb", 100: "fef3c7", 200: "fde68a", 300: "fcd34d", 400: "fbbf24", 500: "f59e0b",
              600: "d97706", 700: "b45309", 800: "92400e", 900: "78350f", 950: "451a03"},
    "yellow": {50: "fefce8", 100: "fef9c3", 200: "fef08a", 300: "fde047", 400: "facc15", 500: "eab308",
               600: "ca8a04", 700: "a16207", 800: "854d0e", 900: "713f12", 950: "422006"},
    "green": {50: "f0fdf4", 100: "dcfce7", 200: "bbf7d0", 300: "86efac", 400: "4ade80", 500: "22c55e",
              600: "16a34a", 700: "15803d", 800: "166534", 900: "14532d", 950: "052e16"},
    "emerald": {50: "ecfdf5", 100: "d1fae5", 200: "a7f3d0", 300: "6ee7b7", 400: "34d399", 500: "10b981",
                600: "059669", 700: "047857", 800: "065f46", 900: "064e3b", 950: "022c22"},
    "teal": {50: "f0fdfa", 100: "ccfbf1", 200: "99f6e4", 300: "5eead4", 400: "2dd4bf", 500: "14b8a6",
             600: "0d9488", 700: "0f766e", 800: "115e59", 900: "134e4a", 950: "042f2e"},
    "sky": {50: "f0f9ff", 100: "e0f2fe", 200: "bae6fd", 300: "7dd3fc", 400: "38bdf8", 500: "0ea5e9",
            600: "0284c7", 700: "0369a1", 800: "075985", 900: "0c4a6e", 950: "082f49"},
    "blue": {50: "eff6ff", 100: "dbeafe", 200: "bfdbfe", 300: "93c5fd", 400: "60a5fa", 500: "3b82f6",
             600: "2563eb", 700: "1d4ed8", 800: "1e40af", 900: "1e3a8a", 950: "172554"},
    "indigo": {50: "eef2ff", 100: "e0e7ff", 200: "c7d2fe", 300: "a5b4fc", 400: "818cf8", 500: "6366f1",
               600: "4f46e5", 700: "4338ca", 800: "3730a3", 900: "312e81", 950: "1e1b4b"},
    "violet": {50: "f5f3ff", 100: "ede9fe", 200: "ddd6fe", 300: "c4b5fd", 400: "a78bfa", 500: "8b5cf6",
               600: "7c3aed", 700: "6d28d9", 800: "5b21b6", 900: "4c1d95", 950: "2e1065"},
    "purple": {50: "faf5ff", 100: "f3e8ff", 200: "e9d5ff", 300: "d8b4fe", 400: "c084fc", 500: "a855f7",
               600: "9333ea", 700: "7e22ce", 800: "6b21a8", 900: "581c87", 950: "3b0764"},
    "pink": {50: "fdf2f8", 100: "fce7f3", 200: "fbcfe8", 300: "f9a8d4", 400: "f472b6", 500: "ec4899",
             600: "db2777", 700: "be185d", 800: "9d174d", 900: "831843", 950: "500724"},
    "rose": {50: "fff1f2", 100: "ffe4e6", 200: "fecdd3", 300: "fda4af", 400: "fb7185", 500: "f43f5e",
             600: "e11d48", 700: "be123c", 800: "9f1239", 900: "881337", 950: "4c0519"},
}
NEUTRALS = {"slate", "gray", "zinc"}

# Dark shade to use, per property, for each light shade of a neutral palette ("white" included).
NEUTRAL_BG = {"white": 900, 50: 950, 100: 800, 200: 700, 300: 600, 400: 500, 500: 500,
              600: 600, 700: 600, 800: 600, 900: 700, 950: 800}
NEUTRAL_TEXT = {50: 900, 100: 800, 200: 700, 300: 600, 400: 500, 500: 400,
                600: 400, 700: 300, 800: 200, 900: 100, 950: 100}
NEUTRAL_BORDER = {"white": 900, 50: 800, 100: 800, 200: 800, 300: 700, 400: 600, 500: 500,
                  600: 500, 700: 600, 800: 700, 900: 500, 950: 500}
# Accent colors: light tints become a translucent wash of the 500 shade; dark text becomes light.
ACCENT_BG_ALPHA = {50: 0.12, 100: 0.2, 200: 0.3, 300: 0.45}
ACCENT_BORDER_ALPHA = {50: 0.25, 100: 0.25, 200: 0.35, 300: 0.5}
ACCENT_TEXT = {500: 400, 600: 400, 700: 300, 800: 200, 900: 200, 950: 100}

COLOR_NAMES = "white|black|" + "|".join(PALETTES)
CLASS_RE = re.compile(
    r"(?<![\w:/-])((?:[a-z-]+:)*)(bg|text|border|divide|ring|placeholder)-(" + COLOR_NAMES + r")(?:-(\d{2,3}))?(?:/(\d{1,3}))?(?![\w/-])"
)


def _rgb(hex6: str) -> Tuple[int, int, int]:
    return int(hex6[0:2], 16), int(hex6[2:4], 16), int(hex6[4:6], 16)


def _color(hex6: str, alpha: float = 1.0) -> str:
    r, g, b = _rgb(hex6)
    if alpha >= 1:
        return f"rgb({r} {g} {b})"
    return f"rgb({r} {g} {b} / {round(alpha, 3)})"


def dark_color(prop: str, color: str, shade: Optional[int], alpha: Optional[float]) -> Optional[str]:
    """Dark-theme color for one light class, or None when the light color already works on dark."""
    a = 1.0 if alpha is None else alpha
    if color == "black":
        return None
    if color == "white":
        if prop == "bg":
            return _color(PALETTES["slate"][NEUTRAL_BG["white"]], a)
        if prop in ("border", "divide", "ring"):
            return _color(PALETTES["slate"][NEUTRAL_BORDER["white"]], a)
        return None
    pal = PALETTES[color]
    if shade is None or shade not in pal:
        return None
    if color in NEUTRALS:
        if prop == "bg":
            if alpha is not None and shade >= 800:
                return _color(pal[950], max(a, 0.6))  # backdrop overlays stay dark
            return _color(pal[NEUTRAL_BG[shade]], a)
        if prop in ("text", "placeholder"):
            return _color(pal[NEUTRAL_TEXT[shade]], a)
        return _color(pal[NEUTRAL_BORDER[shade]], a)
    if prop == "bg":
        return _color(pal[500], ACCENT_BG_ALPHA[shade] * a) if shade in ACCENT_BG_ALPHA else None
    if prop in ("text", "placeholder"):
        return _color(pal[ACCENT_TEXT[shade]], a) if shade in ACCENT_TEXT else None
    return _color(pal[500], ACCENT_BORDER_ALPHA[shade] * a) if shade in ACCENT_BORDER_ALPHA else None


def _escape(cls: str) -> str:
    return re.sub(r"([:/.\[\]])", r"\\\1", cls)


def _selectors(cls: str, variants: List[str], prop: str) -> List[str]:
    base = "html.dark ." + _escape(cls)
    states = "".join(f":{v}" for v in variants if v in ("hover", "focus", "active", "disabled", "focus-visible", "focus-within"))
    if "file" in variants:
        if not states:
            return [f"{base}::file-selector-button"]
        return [f"{base}{states}::file-selector-button", f"{base}::file-selector-button{states}"]
    if "placeholder" == prop:
        return [f"{base}::placeholder"]
    if prop == "divide":
        return [f"{base}{states} > :not([hidden]) ~ :not([hidden])"]
    return [f"{base}{states}"]


def _declaration(prop: str, value: str) -> str:
    return {
        "bg": f"background-color: {value}",
        "text": f"color: {value}",
        "placeholder": f"color: {value}",
        "border": f"border-color: {value}",
        "divide": f"border-color: {value}",
        "ring": f"--tw-ring-color: {value}",
    }[prop]


def find_classes(paths: Iterable[Path] = ()) -> List[Tuple[str, List[str], str, str, Optional[int], Optional[float]]]:
    """Every distinct color class in the scanned files, sorted."""
    files = list(paths) or [p for d in SCAN_DIRS for p in sorted(d.rglob("*")) if p.suffix in (".html", ".py")]
    found = {}
    for path in files:
        for m in CLASS_RE.finditer(path.read_text(encoding="utf-8")):
            prefix, prop, color, shade, alpha = m.groups()
            cls = m.group(0)
            variants = [v for v in prefix.split(":") if v]
            if any(v not in ("hover", "focus", "active", "disabled", "focus-visible", "focus-within", "file",
                             "group-hover") for v in variants):
                continue
            found[cls] = (cls, variants, prop, color, int(shade) if shade else None, int(alpha) / 100 if alpha else None)
    return [found[k] for k in sorted(found)]


BASE_CSS = """/* Dark theme. GENERATED by scripts/tema_escuro.py — do not edit by hand. */
html.dark { color-scheme: dark; }
html.dark body { background-color: rgb(2 6 23); color: rgb(241 245 249); }
html.dark :where(input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=file]):not([type=submit]):not([type=button]), textarea, select) { background-color: rgb(15 23 42); }
html.dark .prose-md h1, html.dark .prose-md h2, html.dark .prose-md h3 { color: rgb(241 245 249); }
html.dark .prose-md h2 { border-bottom-color: rgb(30 41 59); }
.theme-icon-sun { display: none; }
html.dark .theme-icon-sun { display: block; }
html.dark .theme-icon-moon { display: none; }
"""


def build_css(paths: Iterable[Path] = ()) -> str:
    lines = [BASE_CSS]
    for cls, variants, prop, color, shade, alpha in find_classes(paths):
        if "group-hover" in variants:
            continue
        value = dark_color(prop, color, shade, alpha)
        if value is None:
            continue
        lines.append(f"{', '.join(_selectors(cls, variants, prop))} {{ {_declaration(prop, value)}; }}")
    return "\n".join(lines) + "\n"


def main() -> int:
    OUTPUT.write_text(build_css(), encoding="utf-8")
    print(f"escrito {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

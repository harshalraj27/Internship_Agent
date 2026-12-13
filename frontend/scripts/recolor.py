"""One-off: move hard-coded Tailwind colours to theme tokens so pages work in dark and light.
Run from frontend/: python scripts/recolor.py   (prints files changed)."""

import pathlib
import re

PAIRS = [  # soft pills first (bg + text), then single classes
    ("bg-green-100 text-green-800", "bg-success/15 text-success"),
    ("bg-emerald-200 text-emerald-900", "bg-success/25 text-success"),
    ("bg-red-100 text-red-800", "bg-destructive/15 text-destructive"),
    ("bg-red-200 text-red-900", "bg-destructive/25 text-destructive"),
    ("bg-blue-100 text-blue-800", "bg-info/15 text-info"),
    ("bg-yellow-100 text-yellow-800", "bg-warning/15 text-warning"),
    ("bg-amber-100 text-amber-800", "bg-warning/15 text-warning"),
    ("bg-amber-200 text-amber-900", "bg-warning/25 text-warning"),
    ("bg-orange-100 text-orange-800", "bg-warning/15 text-warning"),
    ("bg-purple-100 text-purple-800", "bg-primary/15 text-primary"),
    ("bg-zinc-100 text-zinc-700", "bg-muted text-muted-foreground"),
    ("bg-zinc-200 text-zinc-600", "bg-muted text-muted-foreground"),
    ("bg-zinc-200 text-zinc-500", "bg-muted text-muted-foreground/70"),
    ("bg-zinc-900 text-white", "bg-primary text-primary-foreground"),
    ("bg-green-700 text-white", "bg-success text-background"),
    ("bg-red-700 text-white", "bg-destructive text-white"),
    ("bg-blue-700 text-white", "bg-primary text-primary-foreground"),
]
SINGLE = {
    "bg-white": "bg-card",
    "bg-zinc-50": "bg-muted/40",
    "bg-zinc-100": "bg-muted",
    "bg-zinc-200": "bg-muted",
    "bg-zinc-700": "bg-foreground/70",
    "bg-zinc-800": "bg-foreground/80",
    "bg-zinc-900": "bg-primary",
    "bg-amber-50": "bg-warning/10",
    "bg-red-50": "bg-destructive/10",
    "bg-blue-50": "bg-info/10",
    "text-zinc-400": "text-muted-foreground/70",
    "text-zinc-500": "text-muted-foreground",
    "text-zinc-600": "text-muted-foreground",
    "text-zinc-700": "text-foreground/80",
    "text-zinc-900": "text-foreground",
    "hover:text-zinc-900": "hover:text-foreground",
    "text-red-700": "text-destructive",
    "text-red-800": "text-destructive",
    "text-green-800": "text-success",
    "text-blue-800": "text-info",
    "text-amber-700": "text-warning",
    "text-amber-800": "text-warning",
    "text-amber-900": "text-warning",
    "text-orange-700": "text-warning",
    "text-yellow-800": "text-warning",
    "decoration-zinc-300": "decoration-border",
    "decoration-zinc-700": "decoration-foreground",
    "border-zinc-900": "border-primary",
    "border-zinc-200": "border-border",
    "border-amber-300": "border-warning/40",
    "border-blue-200": "border-info/40",
    "border-green-500": "border-success",
    "border-green-300": "border-success/50",
    "border-blue-500": "border-info",
    "border-purple-500": "border-primary",
    "bg-green-100": "bg-success/15",
    "bg-blue-100": "bg-info/15",
    "bg-red-100": "bg-destructive/15",
    "bg-yellow-100": "bg-warning/15",
    "bg-orange-100": "bg-warning/15",
    "bg-amber-100": "bg-warning/15",
    "bg-green-700": "bg-success",
    "bg-red-700": "bg-destructive",
    "bg-blue-700": "bg-primary",
}
files = [*pathlib.Path("app").rglob("*.tsx"), pathlib.Path("components/ui.tsx"),
         pathlib.Path("components/outreach.tsx")]
pat = re.compile(r"(?<![\w:/-])(" + "|".join(re.escape(k) for k in
                 sorted(SINGLE, key=len, reverse=True)) + r")(?![\w/-])")
for f in files:
    s0 = s = f.read_text(encoding="utf-8")
    for a, b in PAIRS:
        s = s.replace(a, b)
    s = pat.sub(lambda m: SINGLE[m.group(1)], s)
    if s != s0:
        f.write_text(s, encoding="utf-8")
        print(f)

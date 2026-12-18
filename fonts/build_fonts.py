#!/usr/bin/env python3
"""Subset the site's fonts to the characters index.html uses and inline them.

Run from the repo root after changing any text on the page:

    pip install fonttools brotli   # once
    python3 fonts/build_fonts.py

It downloads the full fonts from the Google Fonts repository into fonts/src/
(once; that folder is git-ignored), keeps only the glyphs needed for the
visible text of index.html, converts them to WOFF2, and writes them as base64
@font-face rules between the fonts:start / fonts:end markers in index.html.
The fonts are under the SIL Open Font License (see fonts/OFL-*.txt).
"""
import base64, io, re, sys, urllib.request
from html.parser import HTMLParser
from pathlib import Path
from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "index.html"
SRC = ROOT / "fonts" / "src"
UPSTREAM = "https://raw.githubusercontent.com/google/fonts/main/ofl/"

# (family, file, weight, style)
FACES = [
    ("Gentium Plus", "gentiumplus/GentiumPlus-Regular.ttf", 400, "normal"),
    ("Gentium Plus", "gentiumplus/GentiumPlus-Italic.ttf", 400, "italic"),
    ("Gentium Plus", "gentiumplus/GentiumPlus-Bold.ttf", 700, "normal"),
    ("Gentium Plus", "gentiumplus/GentiumPlus-BoldItalic.ttf", 700, "italic"),
    ("Alegreya Sans", "alegreyasans/AlegreyaSans-Regular.ttf", 400, "normal"),
    ("Alegreya Sans", "alegreyasans/AlegreyaSans-Italic.ttf", 400, "italic"),
]
# OpenType features to keep on top of fontTools' defaults (kerning, ligatures,
# marks, etc.): the fonts' true small caps, used by font-variant:small-caps.
# (Google Fonts strips these, so browsers faked small caps before.)
EXTRA_FEATURES = ["smcp", "c2sc"]

START, END = "<!-- fonts:start -->", "<!-- fonts:end -->"


class _Collector(HTMLParser):
    """Sorts the page's visible text by the font face it is rendered in.

    The rules mirror the page's CSS: .description uses Alegreya Sans, everything
    else Gentium Plus; <i>/<em> are italic; <b>/<strong> and headings are bold,
    except .post-title headings, which are set at weight 400. If you change
    which elements use which font, update these rules.
    """
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.skip, self.chars = [], 0, {}

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            return
        cls = (dict(attrs).get("class") or "").split()
        self.stack.append((tag, cls))
        if tag in ("script", "style", "title", "head", "svg"):
            self.skip += 1

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                for t, _ in self.stack[i:]:
                    if t in ("script", "style", "title", "head", "svg"):
                        self.skip -= 1
                del self.stack[i:]
                return

    def handle_data(self, data):
        if self.skip or not data.strip():
            return
        tags = [t for t, _ in self.stack]
        classes = {c for _, cl in self.stack for c in cl}
        family = "Alegreya Sans" if "description" in classes else "Gentium Plus"
        italic = any(t in ("i", "em") for t in tags)
        bold = any(t in ("b", "strong") for t in tags) or any(
            t in ("h1", "h2", "h3", "h4", "h5", "h6") and "post-title" not in cl
            for t, cl in self.stack)
        key = (family, 700 if bold else 400, "italic" if italic else "normal")
        # Browsers fake font-variant:small-caps from capitals, so keep both cases.
        self.chars.setdefault(key, set()).update(data, data.upper(), data.lower())


def text_by_face(src):
    src = re.sub(r"<!--.*?-->", "", src, flags=re.S)
    c = _Collector()
    c.feed(src)
    return {k: "".join(sorted(ch for ch in v if ch.isprintable() or ch == "\u00a0") ) + " "
            for k, v in c.chars.items()}


def source(name):
    path = SRC / name.split("/")[-1]
    if not path.exists():
        print(f"Downloading {name}")
        SRC.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(UPSTREAM + name) as r:
            path.write_bytes(r.read())
    return path


def woff2(path, text):
    opts = subset.Options()
    opts.flavor = "woff2"
    opts.layout_features = opts.layout_features + EXTRA_FEATURES
    opts.name_IDs = ["*"]  # keep copyright and license names (OFL)
    opts.notdef_outline = True
    opts.ignore_missing_unicodes = True
    opts.drop_tables += ["Silf", "Sill", "Silt", "Glat", "Gloc", "Feat"]  # Graphite tables, unused by browsers
    font = TTFont(path, recalcTimestamp=False)  # stable output, no git churn
    s = subset.Subsetter(opts)
    s.populate(text=text)
    s.subset(font)
    buf = io.BytesIO()
    font.flavor = "woff2"
    font.save(buf)
    return buf.getvalue()


def main():
    src = PAGE.read_text(encoding="utf-8")
    if START not in src or END not in src:
        sys.exit(f"Markers {START} / {END} not found in index.html")
    faces = text_by_face(src)
    rules, total = [], 0
    for family, fname, weight, style in FACES:
        text = faces.get((family, weight, style))
        if not text:
            print(f"{fname.split('/')[-1]:30} not used on the page, skipped")
            continue
        data = woff2(source(fname), text)
        fname = fname.split("/")[-1]
        total += len(data)
        b64 = base64.b64encode(data).decode()
        rules.append(
            f"@font-face{{font-family:\"{family}\";font-style:{style};font-weight:{weight};"
            f"font-display:swap;src:url(data:font/woff2;base64,{b64}) format(\"woff2\")}}"
        )
        print(f"{fname:30} {len(data):>7,} bytes  {len(text.strip())} chars")
    block = (f"{START}\n  <style>/* Subsetted fonts, generated by fonts/build_fonts.py. "
             f"SIL Open Font License: fonts/OFL-*.txt */\n  "
             + "\n  ".join(rules) + f"\n  </style>\n  {END}")
    pre, rest = src.split(START, 1)
    _, post = rest.split(END, 1)
    PAGE.write_text(pre + block + post, encoding="utf-8")
    print(f"{total:,} bytes of WOFF2 total")


if __name__ == "__main__":
    main()

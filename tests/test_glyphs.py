"""Reading message lines letter by letter in the game's font (glyphs.py), and matching names against the
drops of the map you're on (itemwatch). Real lines from a 4K game at UI Size "Ideal Ratio" (the font
at 2x: tests/frames/msg_stack_gh14_*.png), and lines put together from the letters learned, at 1x, 2x,
3x and an in-between size. Run from the project folder:  py -3 tests/test_glyphs.py"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["MAPLE_EXP_DATA"] = tempfile.mkdtemp()           # never touch your real data
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import glyphs as gl  # noqa: E402
import itemwatch as iw  # noqa: E402
import msgwatch as mw  # noqa: E402

failures = 0


def check(name, ok):
    global failures
    print(("PASS " if ok else "FAIL ") + name)
    failures += not ok


FRAMES = ROOT / "tests" / "frames"
ASSETS = ROOT / "assets"
mfont = mw.Font(ASSETS)
shipped = gl.GlyphFont(shipped=ASSETS / "msg_glyphs.npz")


def stack(name, gh=14.0):
    rows, bands = mw.MessageWatcher(mfont).rows(cv2.imread(str(FRAMES / f"{name}.png")), gh)
    return [(r, b) for r, b in zip(rows, bands) if r]


# ---- real lines: exact at the font's own size
lines = stack("msg_stack_gh14_b")
masks = [gl.native(b, (r.left, r.right), 14.0) for r, b in lines]
check("every line of a real 4K Ideal Ratio stack shrinks to the font's own pixels (2x)",
      all(m is not None and m.shape[0] == gl.ROWS for m in masks))
check("the UI's scale is a whole number for EXP digits 14 px and 7 px, not for 17 px",
      gl.scale_of(14.0) == 2 and gl.scale_of(7.0) == 1 and gl.scale_of(17.0) is None)
item = next(m for (r, _), m in zip(lines, masks) if r.said[0] == "text")
text, unknown = shipped.read(item)
check(f"the item line reads letter by letter, exactly ({text!r})",
      unknown == 0 and text.replace(" ", "") == "DuskmanderTailx1earned.(Etc)")
check("...and parses as an item: name, count, tab, not cut short",
      gl.parse_item(text) == ("DuskmanderTail", 1, "Etc", False))
numbers = [(r, shipped.read(m)) for (r, _), m in zip(lines, masks) if r.said[0] in ("exp", "bonus", "mesos")]
clear = [(r, t) for r, (t, unknown) in numbers if not unknown]
check(f"the EXP and party bonus lines read as their digits say ({[t for _, t in clear]})",
      len(clear) >= 4 and all(t.replace(" ", "") == gl.text_of(*r.said[:2]).replace(" ", "") for r, t in clear))
check("...and parse as amounts", all(gl.parse_amount(t) == ("mesos" if r.said[0] == "mesos" else "exp", r.said[1])
                                     for r, t in clear))
faint = [t for r, (t, unknown) in numbers if unknown]
check(f"a line half faded and cut on the left isn't read as anything ({faint})",
      all(gl.parse_amount(t) is None and gl.parse_item(t) is None for t in faint))

# ---- learning from scratch, from lines whose text is known
fresh = gl.GlyphFont()
for name in ("msg_stack_gh14_a", "msg_stack_gh14_b"):
    for r, b in stack(name):
        if r.said[0] in ("exp", "bonus", "mesos"):
            fresh.learn(gl.native(b, (r.left, r.right), 14.0), gl.text_of(*r.said[:2]))
exp_line = next((r, m) for (r, _), m in zip(lines, masks) if r.said[0] == "exp")
got, unknown = fresh.read(exp_line[1])
check(f"letters learned from EXP and mesos lines alone read an EXP line ({got!r})",
      unknown == 0 and gl.parse_amount(got) == ("exp", exp_line[0].said[1]))
before = {c: dict(v) for c, v in fresh.glyphs.items()}
check("a line said to be something it isn't (more pieces than letters) teaches nothing",
      fresh.learn(item, "You (+1)") == 0)
check("a known letter isn't relearned as another one from a mislabelled line",
      fresh.learn(masks[0], "".join(reversed(gl.text_of(*lines[0][0].said[:2])))) == 0
      or all(set(fresh.glyphs[c]) == set(before.get(c, {})) for c in before))
path = Path(tempfile.mkdtemp()) / "msg_glyphs.npz"
fresh.path = path
fresh.save()
again = gl.GlyphFont(path)
check("what was learned is kept, and read back the same",
      path.is_file() and again.read(masks[0]) == fresh.read(masks[0]))


# ---- lines put together from the letters, at other whole sizes and an in-between one
def draw(text, k, font=shipped, bg=35):
    """A line as the game would draw it: each letter's pixels k x k, white, with a dark shadow down
    and to the right, 1 font pixel between letters and 5 between words; with room around it."""
    pics = {c: v[0][0] for c, v in font.letters().items()}
    cols = []
    for i, word in enumerate(text.split(" ")):
        if i:
            cols.append(np.zeros((gl.ROWS, 5), bool))
        for j, ch in enumerate(word):
            if j:
                cols.append(np.zeros((gl.ROWS, 1), bool))
            cols.append(pics[ch])
    m = np.hstack(cols)
    big = np.kron(m, np.ones((k, k), bool))
    h, w = big.shape
    img = np.full((h + 12 * k, w + 40 * k, 3), bg, np.uint8)
    y, x = 6 * k, 20 * k
    shadow = np.zeros(img.shape[:2], bool)
    shadow[y + k:y + h + k, x + k:x + w + k] = big
    img[shadow] = 0
    img[y:y + h, x:x + w][big] = 235
    return img, (x, x + w)


line = "Duskmander Tail x1 earned. (Etc)"
for k in (1, 2, 3):
    img, span = draw(line, k)
    m = gl.native(img, span, 7.0 * k)
    got = shipped.read(m)[0] if m is not None else None
    check(f"a line drawn at {k}x reads exactly ({got!r})", got is not None and got.replace(" ", "") == line.replace(" ", ""))
img, span = draw(line, 2)
odd = cv2.resize(img, None, fx=1.25, fy=1.25, interpolation=cv2.INTER_LINEAR)
check("at a size that isn't a whole multiple of the font, it says so (the other readers take over)",
      gl.native(odd, (int(span[0] * 1.25), int(span[1] * 1.25)), 17.5) is None)

# ---- names: exact, cut short, and the map's drops first
reader = iw.ItemReader(ASSETS)
reader.letters = shipped
img, span = draw(line, 2)
check("the item reader takes a line read letter by letter, with no Tesseract",
      reader.read(img, span, 14.0 / 20) == ("item", "Duskmander Tail", 1, "Etc"))
check("a name cut short is the one it starts, when only one does",
      reader._exact_name("Duskmand", "Etc", True) == "Duskmander Tail")
pre = next((p for p in ("silver", "sap", "s") if sum(1 for n in reader.items["Etc"] if iw.norm(n).replace(" ", "").startswith(p)) > 1), None)
several = [n for n in reader.items["Etc"] if iw.norm(n).replace(" ", "").startswith(pre)]
check(f"...and when several do ({pre!r}: {len(several)} names), none is guessed",
      reader._exact_name(pre, "Etc", True) is None)
reader.set_likely([several[0], "Duskmander Tail"])
check(f"...but the map's drops are tried first: the one listed for the map is taken ({several[0]})",
      reader._exact_name(pre, "Etc", True) == several[0])
check("a name not spelled exactly isn't taken by letters (left to the other readers)",
      reader._exact_name("DuskmanderTial", "Etc", False) is None)
check("the map's drops are found on their tabs", reader.likely.get("Etc") == [several[0], "Duskmander Tail"])
check("Tesseract's half-read name matches the map's drop when the whole list is too close to call",
      iw.match_name("Duskmandr Tai", "Etc", reader.items, False, reader.likely) == "Duskmander Tail")
check("the font that comes with the overlay knows the letters of the EXP, party bonus and mesos lines",
      set("YoureceivedEXPBnusfrPARTYhavgaindmes()+0123456789") <= set(shipped.glyphs))

print("\nALL PASSED" if not failures else f"\n{failures} FAILED")
sys.exit(1 if failures else 0)

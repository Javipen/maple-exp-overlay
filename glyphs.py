"""Reading message lines letter by letter, in the game's own font.

The game draws its message lines in a small pixel font, scaled up by a whole number when the UI
Size is "Ideal Ratio" (2x at 4K: every pixel of the font is a 2 x 2 block on screen). So the same
letter is always the same pixels. A line is shrunk back to the font's own size (native()), and each
letter is told by its exact pixels, from letters learned from lines whose text is known: the EXP and
mesos lines (read by their digits) and item lines once named (learn()). A letter not learned yet
reads as "?"; lines with one are left to the other readers (and teach the letter once they're read).

At a UI size that isn't a whole multiple of the font (other UI Size settings), the pixels aren't
exact, native() says so, and the other readers do the work.

Everything here is in the font's own pixels. The letters learned are kept in a file (save()); the
overlay comes with the ones learned from real 4K game pictures (assets/msg_glyphs.npz).
"""
import json
import re
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

import msgwatch as mw

FONT_H = 7.0                # the EXP digits' height in the font's own pixels (gh at 1x)
ASC, DESC = 11, 3           # rows kept above the baseline (the row under the letters) and below it
ROWS = ASC + DESC
SPACE = 5                   # a gap this wide (font pixels) or wider is a space between words (letters: 1-2,
                            # up to 4 after a "1")
CRISP = 0.9                 # share of a line's blocks that must be all on or all off at its scale
MISS_OK = 0.12              # pixels a letter may differ by, as a share of its own (plus one)
VARIANTS = 8                # pictures kept per character (the most seen): the same letter can sit a
                            # pixel differently next to others


def scale_of(gh):
    """The UI's whole-number scale for an EXP digit height gh (14 px -> 2), or None if gh isn't near one."""
    k = int(round(gh / FONT_H))
    return k if k >= 1 and abs(gh / FONT_H - k) <= 0.2 else None


def _mask(band, k):
    """A line's letter pixels, on screen (True/False), from msgwatch's look at letters."""
    return mw.feature(band, k / 2.0) > 0.5


def native(band, span, gh):
    """A line (band: msgwatch's picture of its row; span: where it starts and ends, x) at the font's own
    size: (mask, baseline row) with ROWS rows, or None if this UI size isn't a whole multiple of the
    font or the line isn't clear enough."""
    k = scale_of(gh)
    if k is None:
        return None
    x0, x1 = max(0, span[0] - 2 * k), min(band.shape[1], span[1] + 2 * k)
    m = _mask(band[:, x0:x1], k).astype(np.float32)
    if m.sum() < 20:
        return None
    if k == 1:
        small, crisp = m > 0.5, 1.0
    else:
        # The blocks' phase: where they line up with the font's pixels, they're all on or all off.
        best = None
        for dy in range(k):
            for dx in range(k):
                h, w = (m.shape[0] - dy) // k, (m.shape[1] - dx) // k
                if h < 4 or w < 4:
                    continue
                blocks = m[dy:dy + h * k, dx:dx + w * k].reshape(h, k, w, k).mean(axis=(1, 3))
                inked = blocks > 0
                crisp = float(((blocks == 0) | (blocks == 1))[inked].mean()) if inked.any() else 0.0
                if best is None or crisp > best[0]:
                    best = (crisp, blocks > 0.5)
        if best is None:
            return None
        crisp, small = best
    if crisp < CRISP:
        return None
    rows = small.sum(axis=1)
    if rows.max() < 3:
        return None
    lit = np.nonzero(rows >= 0.25 * rows.max())[0]
    base = int(lit[-1]) + 1                         # the row under most letters' feet
    top, bottom = base - ASC, base + DESC
    out = np.zeros((ROWS, small.shape[1]), bool)
    y0, y1 = max(0, top), min(small.shape[0], bottom)
    out[y0 - top:y1 - top] = small[y0:y1]
    return out


def runs(mask):
    """The line's inked column runs [(x0, x1)], left to right."""
    ink = mask.any(axis=0)
    out, start = [], None
    for x, v in enumerate(ink):
        if v and start is None:
            start = x
        elif not v and start is not None:
            out.append((start, x))
            start = None
    if start is not None:
        out.append((start, len(ink)))
    return out


def words(mask):
    """Runs grouped into words (a gap of SPACE or more between them): [[(x0, x1), ...], ...]."""
    out = []
    for r in runs(mask):
        if out and r[0] - out[-1][-1][1] < SPACE:
            out[-1].append(r)
        else:
            out.append([r])
    return out


class GlyphFont:
    """The letters learned so far: for each character, its pictures (ROWS high, as wide as it is) and
    how often each was seen."""

    def __init__(self, path=None, shipped=None):
        self.path = Path(path) if path else None
        self.glyphs = {}            # char -> {bytes key: [picture, times seen]}
        self.changed = False
        for p in (shipped, self.path):
            if p and Path(p).is_file():
                self._load(Path(p))

    # ---- keeping them
    def _load(self, path):
        try:
            data = np.load(str(path))
            meta = json.loads(str(data["meta"]))
            for i, (ch, seen) in enumerate(meta):
                self._add(ch, data[f"g{i}"].astype(bool), seen)
        except Exception:
            pass                    # (a damaged file: start from what's known)

    def save(self, path=None):
        path = Path(path) if path else self.path
        if not path or not self.changed:
            return
        arrays, meta = {}, []
        for ch, variants in sorted(self.glyphs.items()):
            for pic, seen in variants.values():
                arrays[f"g{len(meta)}"] = pic.astype(np.uint8)
                meta.append((ch, seen))
        tmp = path.with_suffix(".tmp.npz")
        np.savez_compressed(str(tmp), meta=json.dumps(meta), **arrays)
        tmp.replace(path)
        self.changed = False

    def _add(self, ch, pic, seen=1):
        key = pic.shape[1].to_bytes(2, "little") + np.packbits(pic).tobytes()
        slot = self.glyphs.setdefault(ch, {})
        if key in slot:
            slot[key][1] += seen
        else:
            slot[key] = [pic, seen]
            if len(slot) > VARIANTS:            # (the least seen goes: a speck of scenery, mostly)
                del slot[min(slot, key=lambda k: slot[k][1])]
        self.changed = True

    def letters(self):
        """The characters known (each with its most-seen picture first)."""
        return {ch: sorted(v.values(), key=lambda pv: -pv[1]) for ch, v in self.glyphs.items()}

    # ---- learning
    def learn(self, mask, text):
        """Learns letters from a line (native()'s mask) whose text is known. The line's pieces are lined
        up with its letters (spaces aside: their width depends on the letters next to them): a piece is
        one letter, or two or three touching ones. Only single letters are taken, and only when the
        lining up is clear: the letters already known must fit their pieces exactly. Returns how many
        letters were taken."""
        pieces, chars = runs(mask), text.replace(" ", "")
        if not pieces or len(pieces) > len(chars):
            return 0                # (more pieces than letters: part of it covered, or not this line)
        widths = {ch: {p.shape[1] for p, _ in v.values()} for ch, v in self.glyphs.items()}
        n_p, n_c = len(pieces), len(chars)
        NONE = -1e9
        best = [[NONE] * (n_c + 1) for _ in range(n_p + 1)]
        back = [[None] * (n_c + 1) for _ in range(n_p + 1)]
        best[0][0] = 0.0
        for i in range(n_p):
            w = pieces[i][1] - pieces[i][0]
            for j in range(n_c):
                if best[i][j] == NONE:
                    continue
                for n in (1, 2, 3):
                    if j + n > n_c:
                        break
                    group = chars[j:j + n]
                    if n == 1:
                        known = widths.get(group)
                        if known and w not in known:
                            continue
                        score = 1.0 if known else 0.0
                    else:
                        if all(c in widths for c in group):
                            lo = sum(min(widths[c]) for c in group)
                            hi = sum(max(widths[c]) for c in group) + (n - 1)
                            if not lo <= w <= hi:
                                continue
                            score = 0.5
                        else:
                            score = -0.5
                    if best[i][j] + score > best[i + 1][j + n]:
                        best[i + 1][j + n], back[i + 1][j + n] = best[i][j] + score, (j, n)
        if best[n_p][n_c] == NONE:
            return 0
        plan, j = [], n_c
        for i in range(n_p, 0, -1):
            j0, n = back[i][j]
            plan.append((i - 1, j0, n))
            j = j0
        singles = [(i, j0) for i, j0, n in plan if n == 1]
        if n_p < n_c:
            # Touching letters make more than one lining-up possible: only take one that the letters
            # already known pin down (most of its single pieces known, and fitting).
            known = sum(1 for _, j0 in singles if chars[j0] in widths)
            if known < 0.6 * len(singles):
                return 0
        taken = 0
        for i, j0 in singles:
            x0, x1 = pieces[i]
            pic = mask[:, x0:x1].copy()
            if self._taken_by_other(pic, chars[j0]) or self._near_miss(pic, chars[j0]):
                continue
            self._add(chars[j0], pic)
            taken += 1
        return taken

    def _near_miss(self, pic, ch):
        """Almost, but not exactly, a picture of ch already known: a speck of scenery on it."""
        for known, _ in self.glyphs.get(ch, {}).values():
            if known.shape == pic.shape:
                miss = int((known != pic).sum())
                if 0 < miss <= max(1, MISS_OK * int(known.sum())):
                    return True
        return False

    def _taken_by_other(self, pic, ch):
        """Is this exact picture already another character's, seen more often? (A mislabelled line
        can't then teach a wrong letter over a known one.)"""
        key = pic.shape[1].to_bytes(2, "little") + np.packbits(pic).tobytes()
        mine = self.glyphs.get(ch, {}).get(key, [None, 0])[1]
        return any(key in v and v[key][1] > mine for c, v in self.glyphs.items() if c != ch)

    # ---- reading
    def _best(self, cell, pics):
        """The best letter for an exact piece of a line: (miss share, char) or None."""
        best = None
        for ch, variants in pics.items():
            for pic, _ in variants:
                if pic.shape != cell.shape:
                    continue
                miss = int((pic != cell).sum()) / (int(pic.sum()) + 1)
                if best is None or miss < best[0]:
                    best = (miss, ch)
        return best

    def read(self, mask):
        """A line's text, letter by letter: (text, unknown letters). Touching letters are split by
        trying the letters known whose widths add up to the piece."""
        pics = self.letters()
        widths = sorted({p.shape[1] for v in pics.values() for p, _ in v})
        out, unknown, last = [], 0, None
        for word in words(mask):
            chars = []
            for x0, x1 in word:
                got = self._piece(mask[:, x0:x1], pics, widths)
                # (A speck of scenery looks like a "."; a real one comes right after a letter, or another ".")
                if got and set(got) == {"."} and (last is None or x0 - last > 2):
                    continue
                if got and set(got) == {"."} and chars and chars[-1].isdigit():
                    continue                    # (nor between digits: "+2..5")
                if got is None:
                    chars.append("?")
                    unknown += 1
                else:
                    chars.append(got)
                last = x1
            if chars:
                out.append("".join(chars))
        # (No number in these lines has a dot in it: one between digits is a speck of scenery.)
        return re.sub(r"(?<=\d)\.+(?=\d)", "", " ".join(out)), unknown

    def _piece(self, cell, pics, widths):
        """One inked piece: one letter, or a few touching ones (split where the letters known fit
        best, by their exact pixels). None if no split fits well."""
        w = cell.shape[1]
        one = self._best(cell, pics)
        if one and one[0] <= MISS_OK:
            return one[1]
        # Touching letters: the cheapest way to cover the piece with known letters, side by side
        # (gaps of 0 or 1 between them).
        INF = float("inf")
        cost = [INF] * (w + 1)
        how = [None] * (w + 1)
        cost[0] = 0.0
        for x in range(w):
            if cost[x] == INF:
                continue
            for gap in (0, 1):
                start = x + gap if x else x
                if gap and (start > w or cell[:, x:start].any()):
                    continue
                for gw in widths:
                    end = start + gw
                    if end > w:
                        break
                    got = self._best(cell[:, start:end], pics)
                    if got is None or got[0] > MISS_OK:
                        continue
                    c = cost[x] + got[0] + 0.01     # (fewer letters is better, at the same fit)
                    if c < cost[end]:
                        cost[end], how[end] = c, (x, got[1])
        if cost[w] == INF:
            return None
        chars, x = [], w
        while x > 0:
            x, ch = how[x]
            chars.append(ch)
        return "".join(reversed(chars))


_ITEM = re.compile(r"^(?P<name>.+?)(?P<dots>\.\.\.)?(?:x(?P<qty>\d{1,4}))?earned\.?\((?P<tab>Etc|Use|Equip|Setup|Cash)\)$")


def parse_item(text):
    """An item line read letter by letter ("Duskmander Tail x1 earned. (Etc)"; its spaces aren't
    reliable, so they're left out): (name with its spaces gone, how many, tab, cut short), or None.
    A long name is cut short with "...": "Green Mushroo... x1 earned. (Etc)"."""
    m = _ITEM.match(text.replace(" ", ""))
    if not m:
        return None
    return m.group("name"), int(m.group("qty") or 1), m.group("tab"), bool(m.group("dots"))


_AMOUNT = re.compile(r"^(?P<what>YoureceivedEXP|BonusEXPforPARTY|Youhavegainedmesos)\(\+(?P<n>\d{1,7})\)$")


def parse_amount(text):
    """An EXP, party bonus or mesos line read letter by letter: ("exp" or "mesos", amount), or None."""
    m = _AMOUNT.match(text.replace(" ", ""))
    if not m:
        return None
    return ("mesos" if m.group("what").endswith("mesos") else "exp"), int(m.group("n"))


def text_of(kind, amount):
    """What an EXP, party bonus or mesos line says, from its kind and amount."""
    return {"exp": f"You received EXP (+{amount})", "bonus": f"Bonus EXP for PARTY (+{amount})",
            "mesos": f"You have gained mesos (+{amount})"}.get(kind)


def tally(font):
    """How many pictures of each character are known (for a look at what's been learned)."""
    return Counter({ch: sum(s for _, s in v.values()) for ch, v in font.glyphs.items()})

"""A training session's results: the list of past sessions (SessionStore) and the results' picture
(render), which is both what the results window shows and what Save image saves. A session is what
End session closes: from Start to there, paused stretches and all.

On this PC only: the list is a file in the data folder, and nothing here goes online.
"""
import json
import os
import re
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

KEEP = 500                  # past sessions kept (the oldest go first)
W0 = 760                    # the picture's width, before scaling
PAD, GAP = 28, 10
ROWS = 10                   # potions and items listed, at most (then "+3 more")

INK, PANEL, LINE = "#0b0c10", "#161920", "#242833"
TEXT, DIM, FAINT = "#f1efe9", "#9ba1ad", "#6c7280"
GOLD, UP, DOWN = "#ffcc33", "#5fe39a", "#ff8a7a"


def fmt_num(n):
    return f"{int(round(n)):,}"


def fmt_signed(n):
    return f"{int(round(n)):+,}"


def fmt_dur(seconds):
    """1h 42m, or 12m 05s under an hour."""
    s = max(0, int(round(seconds)))
    h, m = divmod(s // 60, 60)
    return f"{h}h {m:02d}m" if h else f"{m}m {s % 60:02d}s"


class SessionStore:
    """The past sessions (results dicts, oldest first), kept in a JSON file in the data folder."""

    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        try:
            got = json.loads(self.path.read_text(encoding="utf-8"))
            return [r for r in got if isinstance(r, dict)] if isinstance(got, list) else []
        except Exception:
            return []

    def add(self, results):
        sessions = (self.load() + [results])[-KEEP:]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(sessions, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)           # (all or nothing: a crash never leaves half a file)
        return sessions


def title_line(r):
    """When and where: "Nov 5, 14:02 – 15:44 · Monkey Forest I · Lv 57 → 58"."""
    a, b = time.localtime(r["start"]), time.localtime(r["end"])
    when = time.strftime("%b %d, %H:%M", a).replace(" 0", " ") + " – " + time.strftime(
        "%H:%M" if a[:3] == b[:3] else "%b %d, %H:%M", b).replace(" 0", " ")
    parts = [when]
    if r.get("map"):
        parts.append(r["map"])
    lv0, lv1 = r.get("level_start"), r.get("level_end")
    if lv0 and lv1 and lv1 != lv0:
        parts.append(f"Lv {lv0} → {lv1}")
    elif lv1 or lv0:
        parts.append(f"Lv {lv1 or lv0}")
    return "  ·  ".join(parts)


def tiles(r):
    """The numbers at the top: [(label, value, colour, note)], two rows of four."""
    active, length = r.get("active", 0), r.get("length", 0)
    hours = active / 3600
    paused = max(0, length - active)
    used = sum(p[1] for p in r.get("pots", []))
    exp_note = ", ".join(x for x in (f"{r['levels']} level up" + ("s" if r.get("levels", 0) > 1 else "")
                                     if r.get("levels") else "",
                                     f"{r['deaths']} death" + ("s" if r.get("deaths", 0) > 1 else "")
                                     if r.get("deaths") else "") if x)
    net = r.get("profit", 0) + r.get("loot_value", 0)          # (mesos + loot - potions)
    return [
        ("TIME TRAINING", fmt_dur(active), TEXT, f"{fmt_dur(paused)} paused" if paused >= 60 else "no pauses"),
        ("EXP GAINED", fmt_num(r.get("exp", 0)), TEXT, exp_note),
        ("EXP / HR", fmt_num(r["exp"] / hours) if hours > 0.01 else "-", TEXT, ""),
        ("DROPS", fmt_num(sum(q for _, q, _ in r.get("loot", []))), TEXT,
         " · ".join(x for x in (
             f"{fmt_num(sum(q for _, q, _ in r['loot']) / hours)} / hr" if r.get("loot") and hours > 0.05 else "",
             f"{fmt_num(r['unread'])} not read" if r.get("unread") else "") if x)),
        ("MESOS PICKED UP", fmt_num(r.get("mesos", 0)), TEXT,
         f"{fmt_num(r['mesos'] / hours)} / hr" if hours > 0.01 else ""),
        ("POT COST", fmt_signed(-r.get("pot_cost", 0)) if r.get("pot_cost") else "0",
         DOWN if r.get("pot_cost", 0) > 0 else TEXT, f"{fmt_num(used)} potions used" if r.get("pots") else
         "hold LT to count them"),
        ("LOOT VALUE", fmt_signed(r.get("loot_value", 0)) if r.get("loot_value") else "0", GOLD,
         "at NPC prices, not sold yet"),
        ("NET PROFIT", fmt_signed(net), UP if net > 0 else DOWN if net < 0 else TEXT, "mesos + loot - potions"),
    ]


def _icon(fonts_dir, name, size):
    """An item's picture (assets/icons, next to the fonts), `size` pixels tall, or None."""
    path = Path(fonts_dir).parent / "icons" / f"{re.sub(r'[^a-z0-9]', '', name.lower())}.png"
    if not path.exists():
        return None
    pic = Image.open(path).convert("RGBA")
    pic = pic.resize((pic.width * 4, pic.height * 4), Image.NEAREST)
    return pic.resize((max(1, round(pic.width * size / pic.height)), size), Image.LANCZOS)


def _font(fonts_dir, name, size):
    try:
        return ImageFont.truetype(str(Path(fonts_dir) / name), size)
    except Exception:
        return ImageFont.load_default()


def _fit(draw, text, font, width):
    """text, cut short with "..." to fit width."""
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "...", font=font) > width:
        text = text[:-1]
    return text.rstrip() + "..."


def render(r, fonts_dir, scale=1.0, title="Session results"):
    """The results as a picture (RGB)."""
    s = lambda v: int(round(v * scale))
    f = {k: _font(fonts_dir, n, s(z)) for k, (n, z) in {
        "title": ("MaplestoryBold.ttf", 26), "sub": ("Manrope.ttf", 14), "label": ("ManropeSemiBold.ttf", 11),
        "value": ("ManropeExtraBold.ttf", 24), "note": ("Manrope.ttf", 11), "row": ("ManropeSemiBold.ttf", 13),
        "head": ("ManropeBold.ttf", 12), "foot": ("Manrope.ttf", 11)}.items()}
    pots, loot = r.get("pots", []), r.get("loot", [])
    # The lists, side by side: the items picked up and the potions used.
    tables = [("ITEMS PICKED UP", [(name, f"x{qty:,}", fmt_signed(qty * price) if price else "-")
                                   for name, qty, price in loot], "No items picked up."),
              ("POTIONS USED", [(name, f"{used:,}" + (f" (+{picked:,} picked up)" if picked else ""),
                                 fmt_signed(-(used - picked) * price) if price and used != picked else "-")
                                for name, used, picked, price in pots], "Hold LT now and then to count them.")]
    shown_rows = lambda lines: max(1, min(len(lines), ROWS) + (len(lines) > ROWS))
    pairs = [tables[i:i + 2] for i in range(0, len(tables), 2)]
    pair_rows = [max(shown_rows(lines) for _, lines, _ in pair) for pair in pairs]
    tile_h, row_h = 84, 26
    height = PAD + 76 + 2 * tile_h + GAP + 24 + sum(36 + n * row_h + 10 + GAP for n in pair_rows) + 6 + 40
    img = Image.new("RGB", (s(W0), s(height)), INK)
    d = ImageDraw.Draw(img)

    d.text((s(PAD), s(PAD)), title, font=f["title"], fill=TEXT)
    d.text((s(PAD), s(PAD + 40)), _fit(d, title_line(r), f["sub"], s(W0 - 2 * PAD)), font=f["sub"], fill=DIM)

    y = PAD + 76
    tw = (W0 - 2 * PAD - 3 * GAP) / 4
    for i, (label, value, colour, note) in enumerate(tiles(r)):
        x, ty = PAD + (i % 4) * (tw + GAP), y + (i // 4) * (tile_h + GAP)
        d.rounded_rectangle((s(x), s(ty), s(x + tw), s(ty + tile_h)), radius=s(12), fill=PANEL, outline=LINE, width=max(1, s(1)))
        d.text((s(x + 14), s(ty + 12)), label, font=f["label"], fill=DIM)
        d.text((s(x + 14), s(ty + 28)), _fit(d, value, f["value"], s(tw - 28)), font=f["value"], fill=colour)
        if note:
            d.text((s(x + 14), s(ty + 61)), _fit(d, note, f["note"], s(tw - 28)), font=f["note"], fill=FAINT)

    y += 2 * tile_h + GAP + 24
    cw = (W0 - 2 * PAD - GAP) / 2
    for pair, rows in zip(pairs, pair_rows):
        for k, (head, lines, empty) in enumerate(pair):
            x = PAD + k * (cw + GAP)
            d.rounded_rectangle((s(x), s(y), s(x + cw), s(y + 36 + rows * row_h + 10)), radius=s(12), fill=PANEL,
                                outline=LINE, width=max(1, s(1)))
            d.text((s(x + 14), s(y + 12)), head, font=f["head"], fill=DIM)
            ry = y + 38
            shown = lines[:ROWS] if len(lines) <= ROWS else lines[:ROWS - 1]
            if not lines:
                d.text((s(x + 14), s(ry)), empty, font=f["row"], fill=FAINT)
            for name, count, value in shown:
                pic = _icon(fonts_dir, name, s(18))
                if pic is not None:
                    img.paste(pic, (s(x + 14), s(ry - 1)), pic)
                    name_x = x + 14 + 24
                else:
                    name_x = x + 14
                vw = d.textlength(value, font=f["row"]) / scale
                cnt = d.textlength(count, font=f["row"]) / scale
                d.text((s(x + cw - 14 - vw), s(ry)), value, font=f["row"], fill=DOWN if value.startswith("-") and
                       value != "-" else GOLD if value.startswith("+") else FAINT)
                d.text((s(x + cw - 14 - 78 - cnt), s(ry)), count, font=f["row"], fill=DIM)
                d.text((s(name_x), s(ry)), _fit(d, name, f["row"], s(cw - 14 - (name_x - x) - 78 - cnt - 10)), font=f["row"], fill=TEXT)
                ry += row_h
            if len(lines) > len(shown):
                d.text((s(x + 14), s(ry)), f"+{len(lines) - len(shown)} more", font=f["row"], fill=FAINT)
        y += 36 + rows * row_h + 10 + GAP

    d.text((s(PAD), s(height - 34)), "Maple Classic Exp Overlay  ·  kept on this PC only", font=f["foot"], fill=FAINT)
    return img

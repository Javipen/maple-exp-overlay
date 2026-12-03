"""Makes the item pictures and NPC prices the overlay shows its lists of drops and potions with: for
each item named, its icon (assets/icons/<key>.png) and what an NPC pays for it (assets/npc_prices.txt:
the name, a tab, the price), from its page on meowdb.com.

Only the items named: not every item in the game, so MeowDB isn't crawled. Like make_items.py, this
goes online only when it's run by hand, to make what comes with the overlay; the overlay itself never
does. It reads MeowDB's item list once, then each item's page and picture, 11 seconds apart.
Run from the project folder:  py -3 tools/make_icons.py "Rib" "Pelvic Bone" ...
(with no names: the items in DEFAULT below). Items already done are skipped. A name can come with its
MeowDB page's number ("The Rising=624", as a monster's list of drops links it): the item list isn't
read for it then."""
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICONS = ROOT / "assets" / "icons"
PRICES = ROOT / "assets" / "npc_prices.txt"
SITE = "https://meowdb.com"
DEFAULT = ["Rib", "Pelvic Bone", "White Potion", "Warrior Potion", "Orange Potion", "Lemon", "Blue Potion",
           "Red Potion", "Meat", "Lupin's Banana", "Green Mushroom Cap"]
PAUSE = 11                                   # (MeowDB asks for no more than one request every 10 s)


def icon_key(name):
    """An item's picture's file name: its name in lower-case letters and digits."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def get(url, binary=False):
    data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60).read()
    return data if binary else data.decode("utf-8")


def main():
    given = [a.partition("=") for a in sys.argv[1:]] or [(n, "", "") for n in DEFAULT]
    names = [n for n, _, _ in given]
    known = {n: page for n, _, page in given if page}
    ICONS.mkdir(parents=True, exist_ok=True)
    prices = {}
    if PRICES.exists():
        for line in PRICES.read_text(encoding="utf-8").splitlines():
            n, _, p = line.partition("\t")
            if p.isdigit():
                prices[n] = int(p)
    todo = [n for n in names if n not in prices or not (ICONS / f"{icon_key(n)}.png").exists()]
    if not todo:
        print("All done already.")
        return
    listing = get(f"{SITE}/msclassic/item-db/all") if any(n not in known for n in todo) else ""
    # (the list names equipment with its level: "The Rising (Lv 50)")
    pages = dict(known)
    for m in re.finditer(r'href="/msclassic/item-db/(\d+)"[^>]*>([^<]+)</a>', listing):
        pages.setdefault(re.sub(r"\s*\(Lv \d+\)$", "", m.group(2).replace("&#x27;", "'")).strip(), m.group(1))
    for name in todo:
        if name not in pages:
            print(f"{name}: not in MeowDB's item list")
            continue
        time.sleep(PAUSE)
        page = get(f"{SITE}/msclassic/item-db/{pages[name]}").replace('\\"', '"')
        icon = re.search(r'"iconKey":"(\d+)"', page)
        price = re.search(r'"npcSellBack":\{"price":(\d+)', page)
        if price:
            prices[name] = int(price.group(1))
        if icon:
            time.sleep(2)
            (ICONS / f"{icon_key(name)}.png").write_bytes(get(f"https://cdn.meowdb.com/icons/{icon.group(1)}.png", True))
        print(f"{name}: icon {'yes' if icon else 'no'}, NPC price {price.group(1) if price else 'none'}")
    PRICES.write_text("".join(f"{n}\t{p}\n" for n, p in sorted(prices.items())), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()

"""
label_render.py — the page's own label layout, drawn on the server.

The page draws a spool's label on a canvas in the phone, as the user
arranged it (see labelDrawOwn in templates/index.html). The scale prints
labels too, and should print the same one: it asks for the label here, as
one bit a dot, and only sends it to the printer. So the layout is kept
here as well, and drawn the same way: the same lines in the same order and
sizes, the same font, the QR code on the same side.

Two on one ("2 auf 1"): the roll's label is split in the middle, stacked
(two strips, cut across) or side by side (cut down the middle), each half
a whole small label, to cut apart for small holders. A dashed line marks
the cut; each half keeps its margin and a little more next to the cut.
Labels are paired in order, two to a roll label; an odd last one gets its
half twice or leaves it empty. In a half the lines that do not fit even at
the smallest size go, the least needed first, and a QR code whose modules
would come out thinner than MIN_QR_DOTS goes too (a half's code uses error
correction L, a version smaller than the whole label's M).

Rolls ("Rollen"): the print bridge (v0.2.0) knows several roll profiles
and which one is loaded. A label is laid out in its reading orientation at
the roll's size (media_layout): 50 × 30 as 400 × 240 dots, a Dymo 99012
(36 × 89, read across the feed) as 712 × 288, a Dymo 99015 (54 × 70) as
432 × 560 of which the head prints the middle 384. The lines, the QR code
and the two-on-one setting are kept per roll (stored_layout/store_layout),
so a layout made for one roll does not change another's. The fonts grow
with the room a label has (font_scale); on a label taller than wide the QR
code goes below (or above) the lines rather than beside them.

SPDX-License-Identifier: AGPL-3.0-or-later
"""

import math
import re
from pathlib import Path

DOTS_PER_MM = 8                 # 203 dpi
SIZE_DOTS = {"xs": 14, "s": 18, "m": 22, "l": 28, "xl": 34}
FIELDS = ("brand", "material", "name", "hex", "location", "temps", "weight", "material_number",
          "profile", "note", "added", "spool_id")
LAYOUT_DEFAULT = [
    {"f": "brand", "on": True, "size": "l", "bold": True, "inv": False},
    {"f": "material", "on": True, "size": "m", "bold": True, "inv": True},
    {"f": "name", "on": True, "size": "m", "bold": False, "inv": False},
    {"f": "hex", "on": True, "size": "s", "bold": False, "inv": False},
    {"f": "location", "on": True, "size": "s", "bold": False, "inv": False},
    {"f": "temps", "on": False, "size": "s", "bold": False, "inv": False},
    {"f": "weight", "on": False, "size": "s", "bold": False, "inv": False},
    {"f": "material_number", "on": False, "size": "s", "bold": False, "inv": False},
    {"f": "profile", "on": False, "size": "s", "bold": False, "inv": False},
    {"f": "note", "on": False, "size": "s", "bold": False, "inv": False},
    {"f": "added", "on": False, "size": "s", "bold": False, "inv": False},
    {"f": "spool_id", "on": True, "size": "xl", "bold": True, "inv": False},
]
# Which lines a half keeps when not all fit: the first ones longest.
KEEP_ORDER = ("material", "brand", "name", "location", "spool_id", "hex", "temps", "weight", "profile",
              "material_number", "added", "note")
# A QR module at least 3 dots (0.375 mm): thinner ones smear on a thermal head
# and a phone no longer reads them reliably.
MIN_QR_DOTS = 3
MARGIN = 8              # dots round a label (1 mm)
CUT_PAD = 4             # dots more kept free on each side of the cut (1.5 mm in all)
TWOUP_DIRS = ("stack", "side")
TWOUP_DEFAULT = {"spool": {"on": False, "dir": "side", "cut": True, "odd": "twice"},
                 "loc": {"on": False, "dir": "stack", "cut": True, "odd": "twice"}}
HEAD_DOTS = 384         # the PM240's head: 48 mm
BASE_ROOM = 224         # the height a 50 × 30 label has for its lines: the sizes above are for it
MAX_FONT_SCALE = 3.0
TALL = 1.35             # higher than wide by this: the QR code below the lines
FIXED_LENGTH_MM = 30    # a spool or location label on a continuous roll (receipt paper)
MIN_HALF_DOTS = 15 * DOTS_PER_MM   # two on one only while each half is 15 mm at least
# The roll the layout from before rolls is for: the TYPONOS 50 × 30, and
# whatever w × l was set by hand (Web Bluetooth, a bridge without rolls).
LEGACY_ROLL = "typonos-50x30"
MAX_ROLLS = 32
_ROLL_RE = re.compile(r"^[a-z0-9-]{1,24}$")
_FONT_DIR = Path(__file__).parent / "static" / "fonts"
_FONT_FILES = {True: "BarlowSemiCondensed-Bold.ttf", False: "BarlowSemiCondensed-SemiBold.ttf"}
_fonts: dict = {}


def clean_config(raw) -> dict:
    """A layout as the page sends it, checked: known lines only, each once,
    in the page's order; sizes, sides and the roll within bounds."""
    raw = raw if isinstance(raw, dict) else {}
    layout, seen = [], set()
    for it in raw.get("layout") or []:
        if not isinstance(it, dict) or it.get("f") not in FIELDS or it["f"] in seen:
            continue
        seen.add(it["f"])
        layout.append({"f": it["f"], "on": bool(it.get("on")),
                       "size": it.get("size") if it.get("size") in SIZE_DOTS else "s",
                       "bold": bool(it.get("bold")), "inv": bool(it.get("inv"))})
    if not layout:
        layout = [dict(it) for it in LAYOUT_DEFAULT]
    # A line the page did not send (a newer one) comes in off, before the last.
    for it in LAYOUT_DEFAULT:
        if not any(x["f"] == it["f"] for x in layout):
            layout.insert(max(0, len(layout) - 1), dict(it, on=False))
    qr = raw.get("qr") if isinstance(raw.get("qr"), dict) else {}

    def num(v, lo, hi, d):
        try:
            v = int(v)
        except (TypeError, ValueError):
            return d
        return v if lo <= v <= hi else d
    return {"layout": layout,
            "qr": {"pos": qr.get("pos") if qr.get("pos") in ("right", "left", "off") else "right",
                   "size": qr.get("size") if qr.get("size") in ("s", "m", "l") else "m"},
            "flow": raw.get("flow") if raw.get("flow") in ("top", "spread", "last_bottom") else "last_bottom",
            "w": num(raw.get("w"), 10, 120, 50), "l": num(raw.get("l"), 10, 200, 30),
            "twoup": clean_twoup(raw.get("twoup"))}


def clean_twoup(raw) -> dict:
    """Two on one, for spool and for location labels: on, "stack" or
    "side", the cut line, an odd last label "twice" or "empty". What is
    missing (a layout from before) is off."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for kind, d in TWOUP_DEFAULT.items():
        it = raw.get(kind) if isinstance(raw.get(kind), dict) else {}
        out[kind] = {"on": bool(it.get("on", d["on"])),
                     "dir": it.get("dir") if it.get("dir") in TWOUP_DIRS else d["dir"],
                     "cut": bool(it.get("cut", d["cut"])),
                     "odd": it.get("odd") if it.get("odd") in ("twice", "empty") else d["odd"]}
    return out


def roll_key(media) -> str | None:
    """The key a roll's layout is kept under: "" for the layout from before
    rolls (no roll named, or the TYPONOS 50 × 30), the profile's id for any
    other; None for what is no profile id."""
    if media in (None, "", LEGACY_ROLL):
        return ""
    return media if isinstance(media, str) and _ROLL_RE.match(media) else None


def stored_layout(raw, media) -> tuple:
    """(layout, saved) for a roll from the kept file's content: its own, or
    while it has none yet the one from before rolls (the lines the user
    chose), not saved."""
    raw = raw if isinstance(raw, dict) else {}
    key = roll_key(media)
    rolls = raw.get("rolls") if isinstance(raw.get("rolls"), dict) else {}
    if key and isinstance(rolls.get(key), dict):
        return clean_config(rolls[key]), True
    return clean_config(raw), bool(raw) and not key


def store_layout(raw, media, body) -> tuple:
    """(the file's new content, the layout kept): `body` cleaned and kept
    for that roll, the other rolls' layouts as they were."""
    raw = dict(raw) if isinstance(raw, dict) else {}
    key = roll_key(media)
    cfg = clean_config(body)
    rolls = {k: v for k, v in (raw.get("rolls") or {}).items()
             if isinstance(v, dict) and roll_key(k)} if isinstance(raw.get("rolls"), dict) else {}
    if key:
        rolls.pop(key, None)
        if len(rolls) >= MAX_ROLLS:
            rolls.pop(next(iter(rolls)))
        rolls[key] = cfg
        out = {k: v for k, v in raw.items() if k != "rolls"} or clean_config({})
    else:
        out = dict(cfg)
    if rolls:
        out["rolls"] = rolls
    return out, cfg


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


def media_layout(p) -> dict | None:
    """How a label is laid out on a roll profile of the bridge: None when it
    is no usable profile. In reading orientation (the bridge turns it):

      W, H      the canvas: the whole label, so the margins sit on the roll
      crop      (x, y, w, h): the part the head prints, what is sent - the
                profile's layout_w_dots × layout_h_dots
      margins   (left, top, right, bottom): 1 mm, plus what the head does
                not reach of a roll wider than it
      continuous  receipt paper: a label FIXED_LENGTH_MM long
      twoup     the ways two on one still leaves each half 15 mm"""
    if not isinstance(p, dict):
        return None
    try:
        width = float(p.get("width_mm"))
    except (TypeError, ValueError):
        return None
    cont = p.get("kind") == "continuous"
    if not cont:
        try:
            length = float(p.get("length_mm"))
        except (TypeError, ValueError):
            return None
        if length <= 0:
            return None
    if not 5 <= width <= 120:
        return None
    rot = not cont and p.get("rotation") in (90, 270)
    across = round(width * DOTS_PER_MM)
    printable = _int(p.get("printable_w_dots")) or min(across, HEAD_DOTS) // 8 * 8
    along = FIXED_LENGTH_MM * DOTS_PER_MM if cont else (_int(p.get("printable_h_dots")) or round(length * DOTS_PER_MM))
    cw, ch = (along, printable) if rot else (printable, along)
    cw = _int(p.get("layout_w_dots")) or cw
    if not cont:
        ch = _int(p.get("layout_h_dots")) or ch
    if rot:
        W, H = cw, max(ch, across)
    else:
        W, H = max(cw, across), ch
    cx, cy = (W - cw) // 2, (H - ch) // 2
    m = MARGIN
    twoup = [d for d, half in (("stack", ch // 2), ("side", cw // 2)) if half >= MIN_HALF_DOTS]
    return {"id": p.get("id"), "W": W, "H": H, "crop": (cx, cy, cw, ch),
            "margins": (m + cx, m + cy, m + W - cw - cx, m + H - ch - cy), "continuous": cont, "twoup": twoup}


def manual_layout(w_mm: int, l_mm: int) -> dict:
    """The same for a roll set by hand in mm (no bridge with rolls): the
    middle of the head's 384 dots printed, as the page's own TSPL does."""
    W, H = w_mm * DOTS_PER_MM, l_mm * DOTS_PER_MM
    dots = min(W, HEAD_DOTS) // 8 * 8
    mx = MARGIN + max(0, math.ceil((W - HEAD_DOTS) / 2))
    twoup = [d for d, half in (("stack", H // 2), ("side", dots // 2)) if half >= MIN_HALF_DOTS]
    return {"id": None, "W": W, "H": H, "crop": ((W - dots) // 2, 0, dots, H),
            "margins": (mx, MARGIN, mx, MARGIN), "continuous": False, "twoup": twoup}


def font_scale(room: int) -> float:
    """How much larger the line sizes are on a label with `room` dots of
    height for them: 1 on a 50 × 30 (and smaller, where they shrink to
    fit), up to MAX_FONT_SCALE."""
    return max(1.0, min(MAX_FONT_SCALE, room / BASE_ROOM))


def crop(img, geom: dict):
    """The part of the canvas the head prints (geom["crop"])."""
    x, y, w, h = geom["crop"]
    return img.crop((x, y, x + w, y + h))


def halves(W: int, H: int, direction: str, margins: tuple | None = None) -> list:
    """The two halves of a W × H dot label as (x, y, w, h) and the margins
    (left, top, right, bottom) each keeps: the label's own outside, more
    next to the cut. Stacked the cut runs across at H // 2, side by side
    down at W // 2."""
    ml, mt, mr, mb = margins or (MARGIN,) * 4
    c = MARGIN + CUT_PAD
    if direction == "stack":
        top = H // 2
        return [((0, 0, W, top), (ml, mt, mr, c)), ((0, top, W, H - top), (ml, c, mr, mb))]
    left = W // 2
    return [((0, 0, left, H), (ml, mt, c, mb)), ((left, 0, W - left, H), (c, mt, mr, mb))]


def cut_line(W: int, H: int, direction: str) -> list:
    """The dashes of the cut line as rectangles (x0, y0, x1, y1), inclusive:
    two dots thick, centred on the cut, 8 dots on and 6 off."""
    dashes = []
    if direction == "stack":
        y = H // 2 - 1
        for x in range(0, W, 14):
            dashes.append((x, y, min(W, x + 8) - 1, y + 1))
    else:
        x = W // 2 - 1
        for y in range(0, H, 14):
            dashes.append((x, y, x + 1, min(H, y + 8) - 1))
    return dashes


def pairs(items: list, odd: str = "twice") -> list:
    """Labels two to a roll label, in order; an odd last one twice, or
    with its other half empty (None)."""
    items = list(items)
    out = [(items[i], items[i + 1]) for i in range(0, len(items) - 1, 2)]
    if len(items) % 2:
        out.append((items[-1], items[-1] if odd == "twice" else None))
    return out


def qr_module(n: int, box: int) -> int:
    """Dots per module for a QR code of n modules (plus a 2 module quiet
    zone each side) in a square of `box` dots: 0 when that would be thinner
    than MIN_QR_DOTS, so the code is left out."""
    px = box // (n + 4) if n > 0 else 0
    return px if px >= MIN_QR_DOTS else 0


def _font(bold: bool, size: int):
    from PIL import ImageFont
    key = (bold, size)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(str(_FONT_DIR / _FONT_FILES[bold]), size)
    return _fonts[key]


def _fit(draw, text: str, font, max_w: float) -> str:
    """The text, cut with an ellipsis where it would run past max_w."""
    if draw.textlength(text, font=font) <= max_w:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if draw.textlength(text[:mid] + "…", font=font) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + "…"


def line_text(sp: dict, f: str, words: dict) -> str:
    """One line's text, '' when the spool has none. `words` holds the page's
    words for "Location", "Nozzle" and "Added" in the user's language."""
    if f == "brand":
        return str(sp.get("brand") or "")
    if f == "material":
        return " ".join(str(x) for x in (sp.get("material"), sp.get("subtype")) if x)
    if f == "name":
        return str(sp.get("color_name") or "")
    if f == "hex":
        return "#" + str(sp["rgba"])[:6].upper() if sp.get("rgba") else ""
    if f == "location":
        return f"{words['location']} {sp['storage_location']}" if sp.get("storage_location") else ""
    if f == "temps":
        lo, hi = sp.get("nozzle_temp_min"), sp.get("nozzle_temp_max")
        if not (lo or hi):
            return ""
        return f"{words['nozzle']} {f'{lo}–{hi}' if lo and hi and lo != hi else (lo or hi)} °C"
    if f == "weight":
        return f"{sp['label_weight']} g" if sp.get("label_weight") else ""
    if f == "material_number":
        return str(sp.get("material_number") or "")
    if f == "profile":
        return str(sp.get("slicer_filament_name") or "").split("@")[0].strip()
    if f == "note":
        return " · ".join([x.strip() for x in str(sp.get("note") or "").split("\n") if x.strip()][:2])
    if f == "added":
        return f"{words['added']} {sp['added']}" if sp.get("added") else ""
    if f == "spool_id":
        return f"#{sp['id']}" if sp.get("id") else ""
    return ""


def render(sp: dict, qr_url: str | None, cfg: dict, words: dict, geom: dict | None = None):
    """The label as a black-and-white PIL image of the roll, cfg["w"] by
    cfg["l"] mm at 8 dots a millimetre, the way the page draws it; or the
    canvas of a roll profile (media_layout), crop() the part to print."""
    from PIL import Image, ImageDraw
    W, H = (geom["W"], geom["H"]) if geom else (cfg["w"] * DOTS_PER_MM, cfg["l"] * DOTS_PER_MM)
    img = Image.new("1", (W, H), 1)
    _draw_spool(ImageDraw.Draw(img), sp, qr_url, cfg, words, (0, 0, W, H),
                geom["margins"] if geom else (MARGIN,) * 4, half=False)
    return img


def render_two_up(items: list, cfg: dict, words: dict, direction: str = "side", cut: bool = True,
                  geom: dict | None = None):
    """Two spool labels on one roll label: `items` are two (spool, qr_url)
    or None for an empty half. (image, [what each half shows]) with
    {"qr": drawn or not, "lines": the lines kept} per half (None if empty)."""
    from PIL import Image, ImageDraw
    direction = direction if direction in TWOUP_DIRS else "side"
    W, H = (geom["W"], geom["H"]) if geom else (cfg["w"] * DOTS_PER_MM, cfg["l"] * DOTS_PER_MM)
    img = Image.new("1", (W, H), 1)
    g = ImageDraw.Draw(img)
    shown = []
    parts = halves(W, H, direction, geom["margins"] if geom else None)
    for (box, margins), item in zip(parts, list(items)[:2] + [None] * (2 - len(items[:2]))):
        shown.append(_draw_spool(g, item[0], item[1], cfg, words, box, margins, half=True) if item else None)
    if cut:
        for dash in cut_line(W, H, direction):
            g.rectangle(dash, fill=0)
    return img, shown


def _fit_rows(rows: list, room: int, half: bool):
    """The lines' sizes: each its own (larger on a label with more room),
    all smaller alike down to 12 dots when they do not fit; in a half, then
    the least needed lines go."""
    rows = list(rows)
    f = font_scale(room)
    while True:
        pad = [8 if r["inv"] else 3 for r in rows]
        sizes = [int(SIZE_DOTS[r["size"]] * f) for r in rows]
        need = sum(sizes) + sum(pad)
        if need > room:
            sizes = [max(12, int(z * room / need)) for z in sizes]
        if not half or len(rows) <= 1 or sum(sizes) + sum(pad) <= room:
            return rows, sizes, pad
        rank = {f: i for i, f in enumerate(KEEP_ORDER)}
        rows.remove(max(rows, key=lambda r: rank.get(r["f"], len(KEEP_ORDER))))


def _draw_spool(g, sp: dict, qr_url: str | None, cfg: dict, words: dict, box: tuple, margins: tuple,
                half: bool) -> dict:
    """One spool's label into `box` (x, y, w, h) of the image, `margins`
    (left, top, right, bottom) kept free. A half lets the QR code take more
    of the width, and leaves it out rather than print it too fine."""
    bx, by, W, H = box
    ml, mt, mr, mb = margins
    GAP = 6
    iw, ih = W - ml - mr, H - mt - mb
    tall = ih > iw * TALL
    # The QR code: whole dots per module, 3 at least, a 2 module quiet zone.
    # Beside the lines, or on a tall label below them (above for "left").
    qr_w = 0
    left = cfg["qr"]["pos"] == "left"
    if cfg["qr"]["pos"] != "off" and qr_url:
        import segno
        # In a half the lower error correction keeps the code a version smaller.
        q = segno.make(qr_url, error="l" if half else "m", micro=False)
        matrix = [list(row) for row in q.matrix]
        n = len(matrix)
        box_ = qr_box(cfg["qr"]["size"], iw, ih, half, tall)
        px = qr_module(n, box_) if half else max(MIN_QR_DOTS, box_ // (n + 4))
        if px:
            qr_w = (n + 4) * px
            if tall:
                x0 = bx + ml + (iw - qr_w) // 2
                y0 = by + (mt if left else H - mb - qr_w)
            else:
                x0 = bx + (ml if left else W - mr - qr_w)
                y0 = by + mt + (ih - qr_w) // 2
            for r, row in enumerate(matrix):
                for c, dark in enumerate(row):
                    if dark:
                        g.rectangle([x0 + (c + 2) * px, y0 + (r + 2) * px,
                                     x0 + (c + 3) * px - 1, y0 + (r + 3) * px - 1], fill=0)
    beside = qr_w + GAP if qr_w and not tall else 0
    above = qr_w + GAP if qr_w and tall else 0
    tx = bx + ml + (beside if left else 0)
    tw = iw - beside
    rows = [dict(it, text=line_text(sp, it["f"], words)) for it in cfg["layout"] if it["on"]]
    rows = [r for r in rows if r["text"]]
    room = ih - above
    rows, sizes, pad = _fit_rows(rows, room, half)
    heights = [z + p for z, p in zip(sizes, pad, strict=True)]
    spare = max(0, room - sum(heights))
    top = by + mt + (above if left else 0)
    y = float(top)
    bottom = top + room
    kept = []
    for i, r in enumerate(rows):
        if cfg["flow"] == "last_bottom" and i == len(rows) - 1 and len(rows) > 1:
            y = max(y, bottom - heights[i])
        if y + sizes[i] > bottom + 1:
            break
        font = _font(r["bold"], sizes[i])
        if r["inv"]:
            g.rectangle([tx, int(y), tx + tw - 1, int(y) + heights[i] - 3], fill=0)
            g.text((tx + 6, int(y) + 3), _fit(g, r["text"], font, tw - 12), font=font, fill=1, anchor="la")
        else:
            g.text((tx, int(y) + 1), _fit(g, r["text"], font, tw), font=font, fill=0, anchor="la")
        kept.append(r["f"])
        y += heights[i] + (spare / (len(rows) - 1) if cfg["flow"] == "spread" and len(rows) > 1 else 0)
    return {"qr": bool(qr_w), "lines": kept}


def qr_box(size: str, iw: int, ih: int, half: bool, tall: bool) -> int:
    """The square, in dots, a label's QR code may take: a share of the width
    beside the lines (more in a half), or on a tall label of the width
    below them, at most half the height."""
    if tall:
        share = {"s": 0.45, "m": 0.6, "l": 0.75}.get(size, 0.6)
        return min(int(iw * (max(share, 0.8) if half else share)), int(ih * (0.55 if half else 0.5)))
    share = {"s": 0.3, "m": 0.42, "l": 0.55}.get(size, 0.42)
    return min(ih, int(iw * (max(share, 0.6) if half else share)))


def packed(img) -> bytes:
    """The image as rows of bytes, most significant bit first, 1 for black:
    what a label printer's bitmap takes."""
    from PIL import ImageOps
    return ImageOps.invert(img.convert("L")).convert("1").tobytes()

"""Tests for the own label drawn on the server, for the scale."""

from unittest.mock import MagicMock, patch

import pytest

import app as app_module
import label_render

SPOOL = {"id": 40, "brand": "eSUN", "material": "PLA+", "subtype": "Matte", "color_name": "Fire Engine Red",
         "rgba": "D02020FF", "storage_location": "A2", "nozzle_temp_min": 205, "nozzle_temp_max": 225,
         "label_weight": 1000, "created_at": "2026-10-01T10:00:00"}


def _resp(status=200, payload=None):
    r = MagicMock()
    r.status_code = status
    r.ok = 200 <= status < 300
    r.json.return_value = payload if payload is not None else {}
    return r


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app_module, "BAMBUDDY_API_KEY", "key")
    monkeypatch.setattr(app_module, "BAMBUDDY_URL", "http://bb")
    monkeypatch.setenv("BAMBUDDY_PUBLIC_URL", "http://bb.lan")
    app_module.save_settings({"inventory_mode": "local"})
    app_module.app.testing = True
    return app_module.app.test_client()


class TestConfig:
    def test_default_and_bad_values(self):
        cfg = label_render.clean_config({"layout": [{"f": "spool_id", "on": True, "size": "huge"}, {"f": "nope"}],
                                         "qr": {"pos": "top"}, "flow": "x", "w": 500})
        assert cfg["layout"][-1] == {"f": "spool_id", "on": True, "size": "s", "bold": False, "inv": False}
        # Every line is there once; those the page did not send are off.
        assert sorted(it["f"] for it in cfg["layout"]) == sorted(label_render.FIELDS)
        assert label_render.clean_config({})["layout"] == label_render.LAYOUT_DEFAULT
        assert cfg["qr"] == {"pos": "right", "size": "m"} and cfg["flow"] == "last_bottom" and cfg["w"] == 50

    def test_lines(self):
        words = {"location": "Lager:", "nozzle": "Düse", "added": "Seit"}
        assert label_render.line_text(SPOOL, "material", words) == "PLA+ Matte"
        assert label_render.line_text(SPOOL, "temps", words) == "Düse 205–225 °C"
        assert label_render.line_text(SPOOL, "hex", words) == "#D02020"
        assert label_render.line_text({"slicer_filament_name": "eSUN PLA+ @BBL X1C"}, "profile", words) == "eSUN PLA+"


class TestRoutes:
    def test_layout_round_trip(self, client):
        assert client.get("/api/label-layout").get_json()["saved"] is False
        client.post("/api/label-layout", json={"qr": {"pos": "left", "size": "l"}, "w": 40, "l": 30})
        d = client.get("/api/label-layout").get_json()
        assert d["saved"] and d["layout"]["qr"] == {"pos": "left", "size": "l"} and d["layout"]["w"] == 40

    def test_bits_for_the_scale(self, client):
        with patch("requests.get", return_value=_resp(payload=SPOOL)):
            r = client.get("/api/label/40.bits?w=50&l=30")
        w, h = int(r.headers["X-Width"]), int(r.headers["X-Height"])
        assert (w, h) == (400, 240) and len(r.data) == (w + 7) // 8 * h
        # Black dots drawn, and the edges stay white.
        assert any(r.data) and not any(r.data[: (w + 7) // 8])

    def test_png_and_missing_spool(self, client):
        with patch("requests.get", return_value=_resp(payload=SPOOL)):
            assert client.get("/api/label/40.png").data[:4] == b"\x89PNG"
        with patch("requests.get", return_value=_resp(404)):
            assert client.get("/api/label/41.bits").status_code == 404


WORDS = {"location": "Lager:", "nozzle": "Düse", "added": "Seit"}


def _cfg(**kw):
    return dict(label_render.clean_config({}), **kw)


def _black(img, box):
    """Black dots in (x0, y0, x1, y1), exclusive ends."""
    x0, y0, x1, y1 = box
    return sum(1 for y in range(y0, y1) for x in range(x0, x1) if img.getpixel((x, y)) == 0)


class TestTwoUp:
    def test_kept_with_the_layout_and_off_when_missing(self):
        assert label_render.clean_config({})["twoup"] == label_render.TWOUP_DEFAULT
        cfg = label_render.clean_config({"twoup": {"loc": {"on": True, "dir": "side", "cut": False, "odd": "empty"},
                                                   "spool": {"on": 1, "dir": "diagonal"}}})
        assert cfg["twoup"]["loc"] == {"on": True, "dir": "side", "cut": False, "odd": "empty"}
        assert cfg["twoup"]["spool"] == {"on": True, "dir": "side", "cut": True, "odd": "twice"}

    def test_halves_and_the_cut_in_the_middle(self):
        (a, am), (b, bm) = label_render.halves(400, 240, "stack")
        assert a == (0, 0, 400, 120) and b == (0, 120, 400, 120)
        # More room kept next to the cut than at the outside.
        assert am[3] == bm[1] == label_render.MARGIN + label_render.CUT_PAD and am[1] == label_render.MARGIN
        (a, _), (b, _) = label_render.halves(400, 240, "side")
        assert a == (0, 0, 200, 240) and b == (200, 0, 200, 240)
        dashes = label_render.cut_line(400, 240, "stack")
        assert {(d[1], d[3]) for d in dashes} == {(119, 120)} and dashes[0][0] == 0
        dashes = label_render.cut_line(400, 240, "side")
        assert {(d[0], d[2]) for d in dashes} == {(199, 200)} and dashes[-1][3] <= 239

    def test_pairs_in_order(self):
        assert label_render.pairs([1, 2, 3, 4]) == [(1, 2), (3, 4)]
        assert label_render.pairs([1, 2, 3]) == [(1, 2), (3, 3)]
        assert label_render.pairs([1, 2, 3], "empty") == [(1, 2), (3, None)]
        assert label_render.pairs([7]) == [(7, 7)] and label_render.pairs([7], "empty") == [(7, None)]
        assert label_render.pairs([]) == []

    def test_qr_too_fine_is_left_out(self):
        assert label_render.qr_module(21, 75) == 3          # 25 modules with the quiet zone, 3 dots each
        assert label_render.qr_module(21, 74) == 0
        assert label_render.qr_module(29, 200) == 6 and label_render.qr_module(0, 100) == 0

    @pytest.mark.parametrize("direction,size", [("stack", (400, 240)), ("side", (400, 240))])
    def test_two_labels_on_the_roll(self, direction, size):
        img, shown = label_render.render_two_up([(SPOOL, "http://bb.lan/inventory?spool=40"),
                                                 (dict(SPOOL, id=41, brand="SUNLU"), "http://bb.lan/inventory?spool=41")],
                                                _cfg(), WORDS, direction)
        assert img.size == size and all(shown)
        W, H = size
        free = label_render.MARGIN + label_render.CUT_PAD - 2          # 1.25 mm white beside the 2-dot cut
        if direction == "stack":
            # The dashes on the middle rows; nothing else close to them.
            assert _black(img, (0, 119, W, 121)) > W // 2
            assert _black(img, (0, 119 - free, W, 119)) == 0 and _black(img, (0, 121, W, 121 + free)) == 0
            assert _black(img, (0, 0, W, 119 - free)) and _black(img, (0, 121 + free, W, H))
            # The outside edge too (a descender may reach into the margin, as on the whole label).
            assert _black(img, (0, 0, W, 6)) == 0 and _black(img, (0, H - 6, W, H)) == 0
        else:
            assert _black(img, (199, 0, 201, H)) > H // 2
            assert _black(img, (199 - free, 0, 199, H)) == 0 and _black(img, (201, 0, 201 + free, H)) == 0
            assert _black(img, (0, 0, 199 - free, H)) and _black(img, (201 + free, 0, W, H))
            assert _black(img, (0, 0, 8, H)) == 0 and _black(img, (W - 8, 0, W, H)) == 0

    def test_the_qr_code_fits_a_half_lines_go_by_need(self):
        url = "http://192.168.1.50:8000/inventory?spool=123"        # BamBuddy's link on a typical home network
        _, side = label_render.render_two_up([(SPOOL, url)] * 2, _cfg(), WORDS, "side")
        assert side[0]["qr"] and "material" in side[0]["lines"]
        # A 15 mm strip: the code still fits; brand and material stay, the less needed lines go.
        _, stack = label_render.render_two_up([(SPOOL, url)] * 2, _cfg(), WORDS, "stack")
        assert stack[0]["qr"] and {"material", "brand"} <= set(stack[0]["lines"])
        assert len(stack[0]["lines"]) < len(side[0]["lines"]) and stack[0]["lines"] == stack[1]["lines"]

    def test_a_qr_code_too_long_for_the_half_is_left_out(self):
        url = "http://bambuddy.example.org/inventory?spool=40&" + "x" * 120
        _, shown = label_render.render_two_up([(SPOOL, url), None], _cfg(w=30, l=20), WORDS, "side", cut=False)
        assert shown[0]["qr"] is False and shown[0]["lines"] and shown[1] is None
        # On the whole label the code is drawn, 3 dots a module at least.
        full = label_render.render(SPOOL, url, _cfg(w=30, l=20), WORDS)
        assert _black(full, (0, 0, full.width, full.height))

    def test_an_empty_half_stays_white(self):
        img, shown = label_render.render_two_up([(SPOOL, None), None], _cfg(), WORDS, "stack", cut=False)
        assert shown[1] is None and _black(img, (0, 120, 400, 240)) == 0 and _black(img, (0, 0, 400, 120))

    def test_the_scale_asks_for_it(self, client):
        with patch("requests.get", return_value=_resp(payload=SPOOL)):
            one = client.get("/api/label/40.bits?w=50&l=30")
            two = client.get("/api/label/40.bits?w=50&l=30&twoup=v")
        assert (two.headers["X-Width"], two.headers["X-Height"]) == ("400", "240")
        assert one.data != two.data
        row = 400 // 8
        # The cut: dashes on rows 119 and 120 (a 1 bit is black), a row of them.
        assert sum(b.bit_count() for b in two.data[119 * row:120 * row]) > 200


# ── Rolls of the print bridge ──
def _prof(id_, kind, w, l, rot, builtin_dims=True):
    """A profile as the bridge's GET /api/media lists it (v0.2.0)."""
    pw = min(w * 8, 384) // 8 * 8
    ph = l * 8 if l else None
    lw, lh = (ph, pw) if rot in (90, 270) else (pw, ph)
    p = {"id": id_, "kind": kind, "width_mm": w, "length_mm": l, "rotation": rot}
    if builtin_dims:
        p.update(printable_w_dots=pw, printable_h_dots=ph, layout_w_dots=lw, layout_h_dots=lh)
    return p


PROFILES = [_prof("typonos-50x30", "label", 50, 30, 0), _prof("dymo-99012", "label", 36, 89, 90),
            _prof("dymo-99015", "label", 54, 70, 0), _prof("receipt-50", "continuous", 50, None, 0),
            _prof("custom-40x20", "label", 40, 20, 0, builtin_dims=False), _prof("tiny-25x25", "label", 25, 25, 270)]
# id: canvas W × H, the printed part (crop) and the margins, two on one.
WANT = {
    "typonos-50x30": ((400, 240), (8, 0, 384, 240), (16, 8, 16, 8), ["stack", "side"]),
    "dymo-99012": ((712, 288), (0, 0, 712, 288), (8, 8, 8, 8), ["stack", "side"]),
    "dymo-99015": ((432, 560), (24, 0, 384, 560), (32, 8, 32, 8), ["stack", "side"]),
    "receipt-50": ((400, 240), (8, 0, 384, 240), (16, 8, 16, 8), ["stack", "side"]),
    "custom-40x20": ((320, 160), (0, 0, 320, 160), (8, 8, 8, 8), ["side"]),
    "tiny-25x25": ((200, 200), (0, 0, 200, 200), (8, 8, 8, 8), []),
}


class TestMediaLayout:
    @pytest.mark.parametrize("p", PROFILES, ids=[p["id"] for p in PROFILES])
    def test_sizes(self, p):
        g = label_render.media_layout(p)
        (W, H), crop, margins, twoup = WANT[p["id"]]
        assert (g["W"], g["H"]) == (W, H) and g["crop"] == crop and g["margins"] == margins and g["twoup"] == twoup
        # What is sent is the bridge's layout size.
        if p.get("layout_w_dots"):
            assert g["crop"][2] == p["layout_w_dots"]
            assert g["crop"][3] == (p["layout_h_dots"] or label_render.FIXED_LENGTH_MM * 8)
        assert g["continuous"] is (p["kind"] == "continuous")

    @pytest.mark.parametrize("p", [None, {}, {"width_mm": "x"}, {"width_mm": 50, "kind": "label"},
                                   {"width_mm": 500, "length_mm": 30}, {"width_mm": 50, "length_mm": 0}])
    def test_not_a_profile(self, p):
        assert label_render.media_layout(p) is None

    def test_manual_is_as_before(self):
        g = label_render.manual_layout(50, 30)
        assert (g["W"], g["H"], g["crop"], g["margins"]) == (400, 240, (8, 0, 384, 240), (16, 8, 16, 8))

    def test_font_scale(self):
        assert label_render.font_scale(224) == 1 and label_render.font_scale(100) == 1
        assert label_render.font_scale(272) == pytest.approx(272 / 224) and label_render.font_scale(5000) == 3

    def test_page_computes_the_same(self, client):
        """The page's mediaLayout/manualLayout (JS) against these, run in node."""
        import json as _json
        import re
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            pytest.skip("node not installed")
        html = client.get("/").get_data(as_text=True)
        m = re.search(r"// <media-layout>(.*?)// </media-layout>", html, re.DOTALL)
        assert m, "the page's media layout block"
        script = m.group(1) + "\nconst P = " + _json.dumps(PROFILES) + ";\n" + \
            "console.log(JSON.stringify({m: P.map(mediaLayout), h: manualLayout(50, 30), x: manualLayout(30, 20)}));"
        out = _json.loads(subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout)

        def py(g):
            return dict(g, crop=list(g["crop"]), margins=list(g["margins"]))
        assert out["m"] == [py(label_render.media_layout(p)) for p in PROFILES]
        assert out["h"] == py(label_render.manual_layout(50, 30)) and out["x"] == py(label_render.manual_layout(30, 20))

    @pytest.mark.parametrize("p", PROFILES[:4], ids=[p["id"] for p in PROFILES[:4]])
    def test_render_on_a_roll(self, p):
        g = label_render.media_layout(p)
        img = label_render.render(SPOOL, "http://bb.lan/inventory?spool=40", _cfg(), WORDS, g)
        assert img.size == (g["W"], g["H"])
        part = label_render.crop(img, g)
        assert part.size == g["crop"][2:] and _black(part, (0, 0, part.width, part.height))
        # The edge the head does not reach stays white.
        assert _black(img, (0, 0, g["margins"][0], g["H"])) == 0
        two, shown = label_render.render_two_up([(SPOOL, None)] * 2, _cfg(), WORDS, g["twoup"][0], True, g)
        assert two.size == img.size and shown[0]["lines"]

    def test_a_tall_label_has_its_code_below(self):
        g = label_render.media_layout(PROFILES[2])          # Dymo 99015, 54 × 70
        img = label_render.render(SPOOL, "http://bb.lan/inventory?spool=40", _cfg(), WORDS, g)
        W, H = img.size
        # The code below the lines, across the middle: the bottom third black in the middle.
        assert _black(img, (W // 2 - 20, H - H // 3, W // 2 + 20, H - 8)) > 0
        # Larger lines than on the 50 × 30.
        assert label_render.font_scale(H - 16 - 0) > 1

    def test_lines_grow_with_room(self):
        assert label_render._fit_rows([{"f": "brand", "size": "l", "inv": False}], 272, False)[1] == [int(28 * 272 / 224)]
        assert label_render._fit_rows([{"f": "brand", "size": "l", "inv": False}], 224, False)[1] == [28]


class TestRollLayouts:
    def test_storage(self):
        raw, _ = label_render.store_layout({}, None, {"qr": {"pos": "left", "size": "m"}, "w": 50, "l": 30})
        raw, dymo = label_render.store_layout(raw, "dymo-99012", {"qr": {"pos": "off", "size": "s"}, "flow": "spread"})
        assert dymo["qr"]["pos"] == "off"
        # The 50 × 30 one (from before rolls, also under its id) is untouched.
        for media in (None, "", "typonos-50x30"):
            cfg, saved = label_render.stored_layout(raw, media)
            assert cfg["qr"]["pos"] == "left" and saved
        cfg, saved = label_render.stored_layout(raw, "dymo-99012")
        assert saved and cfg["qr"]["pos"] == "off" and cfg["flow"] == "spread"
        # A roll without its own starts from the one from before rolls.
        cfg, saved = label_render.stored_layout(raw, "dymo-99015")
        assert not saved and cfg["qr"]["pos"] == "left"
        # Saving the 50 × 30 one keeps the rolls'.
        raw, _ = label_render.store_layout(raw, None, {"qr": {"pos": "right", "size": "l"}})
        assert label_render.stored_layout(raw, "dymo-99012")[0]["qr"]["pos"] == "off"
        assert label_render.stored_layout(raw, None)[0]["qr"] == {"pos": "right", "size": "l"}

    def test_keys(self):
        assert label_render.roll_key(None) == "" and label_render.roll_key("typonos-50x30") == ""
        assert label_render.roll_key("dymo-99012") == "dymo-99012"
        assert label_render.roll_key("../x") is None and label_render.roll_key("A") is None

    def test_at_most_so_many(self):
        raw = {}
        for i in range(label_render.MAX_ROLLS + 3):
            raw, _ = label_render.store_layout(raw, f"r{i}", {})
        assert len(raw["rolls"]) == label_render.MAX_ROLLS and f"r{label_render.MAX_ROLLS + 2}" in raw["rolls"]

    def test_routes(self, client):
        assert client.get("/api/label-layout?media=dymo-99012").get_json()["saved"] is False
        client.post("/api/label-layout", json={"qr": {"pos": "left", "size": "l"}})
        client.post("/api/label-layout?media=dymo-99012", json={"qr": {"pos": "off", "size": "s"},
                                                                 "twoup": {"loc": {"on": True, "dir": "side"}}})
        d = client.get("/api/label-layout?media=dymo-99012").get_json()
        assert d["saved"] and d["media"] == "dymo-99012" and d["layout"]["qr"]["pos"] == "off"
        assert d["layout"]["twoup"]["loc"]["on"] is True
        legacy = client.get("/api/label-layout").get_json()
        assert legacy["layout"]["qr"]["pos"] == "left" and legacy["layout"]["twoup"]["loc"]["on"] is False
        assert client.get("/api/label-layout?media=typonos-50x30").get_json()["layout"]["qr"]["pos"] == "left"
        assert client.get("/api/label-layout?media=../x").status_code == 400
        assert client.post("/api/label-layout?media=Bad", json={}).status_code == 400

    def test_bits_for_a_roll(self, client):
        client.post("/api/label-layout?media=dymo-99012", json={"qr": {"pos": "off", "size": "s"}})
        with patch("print_bridge.media_profile", return_value=PROFILES[1]) as mp, \
             patch("requests.get", return_value=_resp(payload=SPOOL)):
            r = client.get("/api/label/40.bits?media=dymo-99012")
            r2 = client.get("/api/label/40.bits?media=loaded&twoup=side")
        assert mp.call_args_list[0].args == ("dymo-99012",) and mp.call_args_list[1].args == (None,)
        assert (r.headers["X-Width"], r.headers["X-Height"]) == ("712", "288") and len(r.data) == 89 * 288
        assert r2.status_code == 200 and r2.headers["X-Width"] == "712"
        with patch("print_bridge.media_profile", return_value=None):
            assert client.get("/api/label/40.bits?media=dymo-99012").status_code == 404
        with patch("print_bridge.media_profile", return_value=PROFILES[5]), \
             patch("requests.get", return_value=_resp(payload=SPOOL)):
            assert client.get("/api/label/40.bits?media=tiny-25x25&twoup=1").status_code == 400

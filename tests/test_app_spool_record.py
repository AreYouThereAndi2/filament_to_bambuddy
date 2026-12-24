"""An existing spool's record: opened from its QR code, changed in place."""

from unittest.mock import MagicMock, patch

import pytest

import app as app_module


def _resp(status=200, payload=None):
    r = MagicMock()
    r.status_code = status
    r.ok = 200 <= status < 300
    r.json.return_value = payload if payload is not None else {}
    r.text = ""
    return r


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "BAMBUDDY_API_KEY", "key")
    monkeypatch.setattr(app_module, "BAMBUDDY_URL", "http://bb")
    app_module.app.testing = True
    return app_module.app.test_client()


def _mode(mode):
    app_module.save_settings({"inventory_mode": mode})


class TestRecord:
    def test_get_has_the_editable_fields(self, client):
        _mode("local")
        spool = {"id": 7, "material": "PLA", "label_weight": 1000, "weight_used": 250.0,
                 "tag_uid": "04A1B2C3", "storage_location": "Regal A", "core_weight": 140}
        with patch("requests.get", return_value=_resp(payload=spool)):
            d = client.get("/api/spool/7").get_json()
        assert d["spool"]["weight_used"] == 250.0 and d["spool"]["tag_uid"] == "04A1B2C3"
        assert d["spool"]["core_weight"] == 140


class TestUpdate:
    def test_local_fields_and_tag(self, client):
        _mode("local")
        with patch("requests.patch", return_value=_resp(200)) as p:
            d = client.patch("/api/spool/7", json={"storage_location": " Regal B ", "note": "offen",
                                                   "weight_used": 300.04, "tag_uid": "04:a1:b2:c3"}).get_json()
        assert d["ok"] and d["changed"] == ["note", "storage_location", "weight_used", "tag_uid"]
        fields, tag = p.call_args_list
        assert fields.args[0] == "http://bb/api/v1/inventory/spools/7"
        assert fields.kwargs["json"] == {"storage_location": "Regal B", "note": "offen", "weight_used": 300.0}
        assert tag.args[0] == "http://bb/api/v1/inventory/spools/7/link-tag"
        assert tag.kwargs["json"] == {"tag_uid": "04A1B2C3"}

    def test_spoolman_tag_route(self, client):
        _mode("spoolman")
        with patch("requests.patch", return_value=_resp(200)) as p:
            d = client.patch("/api/spool/9", json={"tag_uid": "04A1B2C3"}).get_json()
        assert d["ok"] and p.call_args.args[0] == "http://bb/api/v1/spoolman/inventory/spools/9/tag"

    def test_tag_on_another_spool(self, client):
        _mode("spoolman")
        with patch("requests.patch", return_value=_resp(409)):
            d = client.patch("/api/spool/9", json={"tag_uid": "04A1B2C3"}).get_json()
        assert not d["ok"] and d["tag_error"] == "tag_taken"

    def test_bad_tag_and_nothing_to_do(self, client):
        _mode("local")
        assert client.patch("/api/spool/7", json={"tag_uid": "xyz"}).status_code == 400
        with patch("requests.patch") as p:
            d = client.patch("/api/spool/7", json={}).get_json()
        assert d == {"ok": True, "changed": []}
        p.assert_not_called()

    def test_unknown_spool(self, client):
        _mode("local")
        with patch("requests.patch", return_value=_resp(404)):
            assert client.patch("/api/spool/70", json={"note": "x"}).status_code == 404


_SPOOLS = [
    {"id": 3, "brand": "SUNLU", "material": "PETG", "color_name": "Black", "rgba": "000000FF",
     "label_weight": 1000, "weight_used": 880.4, "storage_location": "A1", "tag_uid": "04AA", "created_at": "2026-10-18T09:00:00"},
    {"id": 4, "brand": "SUNLU", "material": "PLA", "label_weight": 1000, "weight_used": 0,
     "archived_at": "2026-10-01T00:00:00"},
]


class TestInventory:

    def test_compact_and_without_archived(self, client):
        _mode("local")
        app_module._inventory_forget()
        with patch("requests.get", return_value=_resp(payload=_SPOOLS)) as g:
            d = client.get("/api/inventory").get_json()
            client.get("/api/inventory")            # kept half a minute
        assert [c.args[0] for c in g.call_args_list].count("http://bb/api/v1/inventory/spools") == 1
        assert [s["id"] for s in d["spools"]] == [3]
        s = d["spools"][0]
        assert s["remaining"] == 120 and s["added"] == "2026-10-18" and s["tag_uid"] == "04AA"

    @pytest.mark.parametrize("mode,base,path,key", [
        ("local", "/api/v1/inventory", "/assignments", "spool_id"),
        ("spoolman", "/api/v1/spoolman/inventory", "/slot-assignments/all", "spoolman_spool_id")])
    def test_says_which_printer_a_spool_is_in(self, client, mode, base, path, key):
        _mode(mode)
        app_module._inventory_forget()
        spools = [dict(_SPOOLS[0], id=i) for i in (1, 2, 3, 4)]
        rows = [{key: 1, "printer_id": 1, "printer_name": "P1S", "ams_id": 1, "tray_id": 2},
                {key: 2, "printer_id": 1, "printer_name": "P1S", "ams_id": 128, "tray_id": 0},
                {key: 3, "printer_id": 2, "printer_name": None, "ams_id": 255, "tray_id": 0}, "junk"]

        def get(url, *a, **k):
            return _resp(payload=rows if url == f"http://bb{base}{path}" else spools)
        with patch("requests.get", side_effect=get), patch.object(app_module, "_inventory_base", return_value=base):
            d = client.get("/api/inventory").get_json()
        assert [s["loaded"] for s in d["spools"]] == [
            {"printer": "P1S", "bay": "B3"}, {"printer": "P1S", "bay": "HT-A"}, {"printer": "", "bay": "Ext"}, None]
        # The place in the storage is not touched by it.
        assert {s["storage_location"] for s in d["spools"]} == {"A1"}

    def test_list_stays_without_the_assignments(self, client):
        _mode("local")
        app_module._inventory_forget()

        def get(url, *a, **k):
            if url.endswith("/assignments"):
                raise OSError("gone")
            return _resp(payload=_SPOOLS)
        with patch("requests.get", side_effect=get):
            d = client.get("/api/inventory").get_json()
        assert d["ok"] and d["spools"][0]["loaded"] is None

    def test_archive(self, client):
        _mode("spoolman")
        app_module._inventory_cache.update(at=1e12, list=[{"id": 9}], base="/api/v1/spoolman/inventory")
        with patch("requests.post", return_value=_resp(200)) as p:
            d = client.post("/api/spool/9/archive").get_json()
        assert d["ok"] and p.call_args.args[0] == "http://bb/api/v1/spoolman/inventory/spools/9/archive"
        assert app_module._inventory_cache["list"] is None
        with patch("requests.post", return_value=_resp(404)):
            assert client.post("/api/spool/99/archive").status_code == 404


class TestOpenSpool:
    """GET /api/spool/<id>/openspool: the JSON the phone writes onto an NFC sticker."""

    def _get(self, client, spool, spool_id=12):
        _mode("local")
        with patch("requests.get", return_value=_resp(payload=spool)):
            r = client.get(f"/api/spool/{spool_id}/openspool")
        return r

    def test_normal_spool(self, client):
        spool = {"id": 12, "material": "PLA", "brand": "Bambu Lab", "rgba": "FF8000FF",
                 "nozzle_temp_min": 190, "nozzle_temp_max": 230.0}
        r = self._get(client, spool)
        assert r.status_code == 200 and r.mimetype == "application/json"
        # The body is the record itself, compact, in the firmware's key order.
        assert r.get_data(as_text=True) == (
            '{"protocol":"openspool","version":"1.0","type":"PLA","color_hex":"FF8000",'
            '"brand":"Bambu Lab","min_temp":"190","max_temp":"230","spool_id":12}')

    def test_missing_temps_colour_and_brand_are_left_out(self, client):
        r = self._get(client, {"id": 5, "material": "PETG", "rgba": None, "nozzle_temp_min": None,
                               "nozzle_temp_max": ""}, spool_id=5)
        assert r.get_json() == {"protocol": "openspool", "version": "1.0", "type": "PETG", "spool_id": 5}

    def test_long_brand_is_trimmed_first(self, client):
        spool = {"material": "PLA", "brand": "B" * 300, "rgba": "112233FF",
                 "nozzle_temp_min": 190, "nozzle_temp_max": 220}
        r = self._get(client, spool)
        d = r.get_json()
        assert len(r.get_data()) == app_module.OPENSPOOL_MAX_BYTES
        assert d["brand"] == "B" * len(d["brand"]) and 0 < len(d["brand"]) < 300
        assert d["min_temp"] == "190" and d["max_temp"] == "220" and d["spool_id"] == 12

    def test_temps_go_when_the_brand_alone_is_not_enough(self):
        rec = app_module.openspool_record({"material": "X" * 160, "brand": "Brand",
                                           "nozzle_temp_min": 200, "nozzle_temp_max": 240}, 123456)
        assert "brand" not in rec and "min_temp" not in rec and "max_temp" not in rec
        assert rec["type"] == "X" * 160 and rec["spool_id"] == 123456
        assert app_module._openspool_size(rec) <= app_module.OPENSPOOL_MAX_BYTES

    def test_never_over_the_size_limit(self):
        for brand in ("", "Ä" * 50, "Prusament " * 30):
            for material in ("PLA", "M" * 300):
                rec = app_module.openspool_record({"material": material, "brand": brand, "rgba": "#abcdef",
                                                   "nozzle_temp_min": "205", "nozzle_temp_max": "225"}, 7)
                assert app_module._openspool_size(rec) <= app_module.OPENSPOOL_MAX_BYTES
                assert rec["protocol"] == "openspool" and rec["spool_id"] == 7

    def test_multibyte_brand_counts_bytes(self, client):
        r = self._get(client, {"material": "PLA", "brand": "Ü" * 200})
        assert len(r.get_data()) <= app_module.OPENSPOOL_MAX_BYTES
        assert r.get_json()["brand"].startswith("Ü")

    def test_unknown_spool(self, client):
        _mode("local")
        with patch("requests.get", return_value=_resp(404)):
            r = client.get("/api/spool/99/openspool")
        assert r.status_code == 404 and r.get_json() == {"ok": False, "error": "not_found"}

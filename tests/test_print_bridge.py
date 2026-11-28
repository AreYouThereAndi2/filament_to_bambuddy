"""Tests for printing through the print bridge (print_bridge.py).

The bridge is faked at the requests level, as the other tests fake
BamBuddy: it answers like the ESP32's HTTP API (GET /api/status,
POST /api/print, POST /api/test).
"""

import json
import os
from unittest.mock import MagicMock, patch

import pytest
import requests

import app as app_module
import auth
import print_bridge


def _resp(status=200, payload=None, text=None):
    r = MagicMock()
    r.status_code = status
    r.ok = 200 <= status < 300
    if payload is None:
        r.json.side_effect = ValueError("no json")
    else:
        r.json.return_value = payload
    r.text = text if text is not None else json.dumps(payload)
    return r


STATUS = {"ok": True, "name": "Druckbrücke", "version": "0.1.0",
          "printer": {"address": "80:52:D3:F8:B9:BC", "name": "PM240", "paired": True, "connected": False,
                      "battery": None},
          "busy": False, "jobs": 12, "last": {"ok": True, "bytes": 11622, "ms": 2300, "error": "", "at": 50}}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("PRINT_BRIDGE_URL", raising=False)
    monkeypatch.delenv("PRINT_BRIDGE_KEY", raising=False)


@pytest.fixture
def client():
    app_module.app.testing = True
    return app_module.app.test_client()


@pytest.fixture
def bridge(monkeypatch):
    monkeypatch.setenv("PRINT_BRIDGE_URL", "http://printbridge.local")
    monkeypatch.setenv("PRINT_BRIDGE_KEY", "s3cret-key")


class TestCleanUrl:
    @pytest.mark.parametrize("raw, want", [
        ("http://printbridge.local", "http://printbridge.local"),
        ("http://printbridge.local/", "http://printbridge.local"),
        ("printbridge.local", "http://printbridge.local"),
        ("HTTP://PrintBridge.Local", "http://printbridge.local"),
        ("http://192.168.0.50", "http://192.168.0.50"),
        ("https://192.168.0.50:8443", "https://192.168.0.50:8443"),
        ("http://[fe80::1]:8080", "http://[fe80::1]:8080"),
        ("  http://bridge  ", "http://bridge"),
    ])
    def test_accepted(self, raw, want):
        assert print_bridge.clean_url(raw) == want

    @pytest.mark.parametrize("raw", [
        "", "   ", None, 42, "ftp://bridge", "file:///etc/passwd", "gopher://bridge",
        "http://user:pw@bridge", "http://bridge@evil.example", "http://bridge/api/print",
        "http://bridge/../admin", "http://bridge?x=1", "http://bridge#x", "http://bridge:99999",
        "http://bridge:abc", "http://", "http://bri dge", "http://bridge\\@evil", "http://bri\ndge",
        "javascript:alert(1)", "http://bridge/%2e%2e/",
    ])
    def test_refused(self, raw):
        assert print_bridge.clean_url(raw) is None


class TestStatus:
    def test_not_configured(self, client):
        with patch("requests.get") as get:
            d = client.get("/api/print/status").get_json()
        assert d["configured"] is False and d["reachable"] is False
        get.assert_not_called()

    def test_ready(self, client, bridge):
        with patch("requests.get", return_value=_resp(200, STATUS)) as get:
            d = client.get("/api/print/status").get_json()
        assert d["configured"] is True and d["reachable"] is True
        assert d["printer"]["name"] == "PM240" and d["busy"] is False
        assert get.call_args.args[0] == "http://printbridge.local/api/status"
        assert get.call_args.kwargs["timeout"] <= 3
        assert get.call_args.kwargs["allow_redirects"] is False
        assert "s3cret-key" not in json.dumps(d)

    def test_unreachable(self, client, bridge):
        with patch("requests.get", side_effect=requests.ConnectionError("down")):
            d = client.get("/api/print/status").get_json()
        assert d["configured"] is True and d["reachable"] is False and d["error"] == "unreachable"

    def test_not_json_is_unreachable(self, client, bridge):
        with patch("requests.get", return_value=_resp(200, None, text="<html>")):
            d = client.get("/api/print/status").get_json()
        assert d["reachable"] is False

    def test_bad_env_url_is_not_configured(self, client, monkeypatch):
        monkeypatch.setenv("PRINT_BRIDGE_URL", "http://bridge/admin?x")
        with patch("requests.get") as get:
            d = client.get("/api/print/status").get_json()
        assert d["configured"] is False
        get.assert_not_called()


class TestRaw:
    JOB = b"SIZE 50.0 mm,30.0 mm\r\nCLS\r\nBITMAP 0,0,48,1,0,\xff\x00\xff\r\nPRINT 1\r\n"

    def test_forwarded_with_key(self, client, bridge):
        with patch("requests.post", return_value=_resp(200, {"ok": True, "bytes": len(self.JOB), "ms": 900})) as post:
            r = client.post("/api/print/raw", data=self.JOB, content_type="application/octet-stream")
        assert r.status_code == 200 and r.get_json() == {"ok": True, "bytes": len(self.JOB), "ms": 900}
        assert post.call_args.args[0] == "http://printbridge.local/api/print"
        kw = post.call_args.kwargs
        assert kw["data"] == self.JOB
        assert kw["headers"]["X-Api-Key"] == "s3cret-key"
        assert kw["headers"]["Content-Type"] == "application/octet-stream"
        assert kw["allow_redirects"] is False

    def test_no_key_no_header(self, client, monkeypatch):
        monkeypatch.setenv("PRINT_BRIDGE_URL", "http://10.0.0.5")
        with patch("requests.post", return_value=_resp(200, {"ok": True})) as post:
            client.post("/api/print/raw", data=self.JOB, content_type="application/octet-stream")
        assert "X-Api-Key" not in post.call_args.kwargs["headers"]

    @pytest.mark.parametrize("status, error", [(409, "busy"), (412, "no printer"), (502, "connect failed"),
                                               (502, "write failed"), (401, "api key")])
    def test_bridge_errors_passed_on(self, client, bridge, status, error):
        with patch("requests.post", return_value=_resp(status, {"ok": False, "error": error})):
            r = client.post("/api/print/raw", data=self.JOB, content_type="application/octet-stream")
        assert r.status_code == status and r.get_json() == {"ok": False, "error": error}

    def test_unreachable(self, client, bridge):
        with patch("requests.post", side_effect=requests.ConnectTimeout("t")):
            r = client.post("/api/print/raw", data=self.JOB, content_type="application/octet-stream")
        assert r.status_code == 502 and r.get_json() == {"ok": False, "error": "unreachable"}

    def test_not_json_answer(self, client, bridge):
        with patch("requests.post", return_value=_resp(200, None, text="hello")):
            r = client.post("/api/print/raw", data=self.JOB, content_type="application/octet-stream")
        assert r.status_code == 502 and r.get_json()["error"] == "bad answer"

    def test_empty(self, client, bridge):
        with patch("requests.post") as post:
            r = client.post("/api/print/raw", data=b"", content_type="application/octet-stream")
        assert r.status_code == 400 and r.get_json()["error"] == "empty"
        post.assert_not_called()

    def test_too_large(self, client, bridge):
        with patch("requests.post") as post:
            r = client.post("/api/print/raw", data=b"x" * (print_bridge.MAX_JOB_BYTES + 1),
                            content_type="application/octet-stream")
        assert r.status_code == 413
        post.assert_not_called()

    def test_not_configured(self, client):
        with patch("requests.post") as post:
            r = client.post("/api/print/raw", data=self.JOB, content_type="application/octet-stream")
        assert r.status_code == 503 and r.get_json()["error"] == "not configured"
        post.assert_not_called()


class TestTest:
    def test_forwarded(self, client, bridge):
        with patch("requests.post", return_value=_resp(200, {"ok": True, "bytes": 300, "ms": 800})) as post:
            r = client.post("/api/print/test")
        assert r.status_code == 200 and r.get_json()["ok"] is True
        assert post.call_args.args[0] == "http://printbridge.local/api/test"
        assert post.call_args.kwargs["headers"]["X-Api-Key"] == "s3cret-key"

    def test_unreachable(self, client, bridge):
        with patch("requests.post", side_effect=requests.ConnectionError("x")):
            r = client.post("/api/print/test")
        assert r.status_code == 502 and r.get_json()["error"] == "unreachable"


class TestSettings:
    def test_env_shown_key_hidden(self, client, bridge):
        r = client.get("/api/print/bridge")
        d = r.get_json()
        assert d["url"] == "http://printbridge.local" and d["source"] == "env" and d["key_set"] is True
        assert "s3cret-key" not in r.get_data(as_text=True)

    def test_set_overrides_env_and_is_used(self, client, bridge):
        r = client.post("/api/print/bridge", json={"url": "192.168.0.50", "key": "other-key"})
        d = r.get_json()
        assert r.status_code == 200 and d["url"] == "http://192.168.0.50" and d["source"] == "settings"
        assert d["key_set"] is True and "other-key" not in r.get_data(as_text=True)
        with patch("requests.post", return_value=_resp(200, {"ok": True})) as post:
            client.post("/api/print/test")
        assert post.call_args.args[0] == "http://192.168.0.50/api/test"
        assert post.call_args.kwargs["headers"]["X-Api-Key"] == "other-key"

    def test_kept_private_on_disk(self, client):
        client.post("/api/print/bridge", json={"url": "http://bridge", "key": "k1"})
        path = app_module.SETTINGS_FILE.with_name("print_bridge.json")
        assert json.loads(path.read_text()) == {"url": "http://bridge", "key": "k1"}
        if os.name == "posix":
            assert path.stat().st_mode & 0o077 == 0

    def test_key_kept_when_not_sent_cleared_when_empty(self, client):
        client.post("/api/print/bridge", json={"url": "http://bridge", "key": "k1"})
        assert client.post("/api/print/bridge", json={"url": "http://bridge2"}).get_json()["key_set"] is True
        assert client.post("/api/print/bridge", json={"key": None}).get_json()["key_set"] is True
        assert client.post("/api/print/bridge", json={"key": ""}).get_json()["key_set"] is False

    def test_empty_url_falls_back_to_env(self, client, bridge):
        client.post("/api/print/bridge", json={"url": "http://bridge2"})
        d = client.post("/api/print/bridge", json={"url": ""}).get_json()
        assert d["url"] == "http://printbridge.local" and d["source"] == "env"

    def test_reset(self, client, bridge):
        client.post("/api/print/bridge", json={"url": "http://bridge2", "key": ""})
        d = client.post("/api/print/bridge", json={"reset": True}).get_json()
        assert d["url"] == "http://printbridge.local" and d["key_set"] is True

    def test_nothing_configured(self, client):
        d = client.get("/api/print/bridge").get_json()
        assert d["url"] == "" and d["source"] is None and d["key_set"] is False

    @pytest.mark.parametrize("url", ["ftp://bridge", "http://bridge/api", "http://u:p@bridge", "http://x?y", 5])
    def test_bad_url_refused(self, client, url):
        r = client.post("/api/print/bridge", json={"url": url})
        assert r.status_code == 400 and r.get_json()["error"] == "url"
        assert not app_module.SETTINGS_FILE.with_name("print_bridge.json").exists()

    def test_bad_key_refused(self, client):
        assert client.post("/api/print/bridge", json={"key": "a\nb"}).status_code == 400
        assert client.post("/api/print/bridge", json={"key": "x" * 200}).status_code == 400

    def test_not_json(self, client):
        assert client.post("/api/print/bridge", data="x").status_code == 400


class TestPermissions:
    """Printing needs what reading a label needs; setting the bridge needs
    settings:update. Signed in through BamBuddy (AUTH_MODE=bambuddy)."""

    @pytest.fixture
    def signed_in(self, monkeypatch, bridge):
        monkeypatch.setattr(auth, "AUTH_MODE", "bambuddy")
        auth.reset_state()
        yield
        auth.reset_state()

    def _login(self, client, monkeypatch, perms):
        monkeypatch.setattr(auth, "current_session",
                            lambda: ({"user": {"username": "u", "is_admin": False}, "permissions": perms,
                                      "is_admin": False, "exp": 9e12}, "sid1"))
        return {auth.CSRF_HEADER: auth.csrf_for("sid1")}

    def test_routes_listed(self):
        rp = auth.ROUTE_PERMISSIONS
        assert rp[("GET", "/api/print/status")] == auth.INVENTORY_READ
        assert rp[("POST", "/api/print/raw")] == auth.INVENTORY_READ
        assert rp[("POST", "/api/print/test")] == auth.INVENTORY_READ
        assert rp[("POST", "/api/print/bridge")] == auth.SETTINGS_UPDATE

    def test_without_session(self, client, signed_in):
        assert client.get("/api/print/status").status_code == 401
        assert client.post("/api/print/raw", data=b"x").status_code == 401

    def test_reader_may_print_not_set(self, client, signed_in, monkeypatch):
        h = self._login(client, monkeypatch, ["inventory:read"])
        with patch("requests.post", return_value=_resp(200, {"ok": True})):
            assert client.post("/api/print/raw", data=b"x", headers=h,
                               content_type="application/octet-stream").status_code == 200
        r = client.post("/api/print/bridge", json={"url": "http://evil"}, headers=h)
        assert r.status_code == 403 and r.get_json()["permission"] == "settings:update"

    def test_no_read_no_print(self, client, signed_in, monkeypatch):
        h = self._login(client, monkeypatch, [])
        with patch("requests.post") as post, patch("requests.get") as get:
            assert client.post("/api/print/raw", data=b"x", headers=h).status_code == 403
            assert client.post("/api/print/test", headers=h).status_code == 403
            assert client.get("/api/print/status").status_code == 403
        post.assert_not_called()
        get.assert_not_called()

    def test_csrf_needed(self, client, signed_in, monkeypatch):
        self._login(client, monkeypatch, ["inventory:read"])
        with patch("requests.post") as post:
            r = client.post("/api/print/raw", data=b"x")
        assert r.status_code == 403 and r.get_json()["error"] == "csrf"
        post.assert_not_called()


# ── v0.2.0: rolls, images, documents ──
STATUS_V2 = dict(STATUS, version="0.2.0", api="0.2", keys=1,
                 media={"loaded": "dymo-99012", "name": "Dymo 99012 (36 × 89)", "kind": "label",
                        "layout_w_dots": 712, "layout_h_dots": 288})
MEDIA = {"ok": True, "loaded": "dymo-99012", "media": [
    {"id": "typonos-50x30", "name": "TYPONOS 50 × 30", "kind": "label", "width_mm": 50, "length_mm": 30,
     "rotation": 0, "layout_w_dots": 384, "layout_h_dots": 240},
    {"id": "dymo-99012", "name": "Dymo 99012 (36 × 89)", "kind": "label", "width_mm": 36, "length_mm": 89,
     "rotation": 90, "layout_w_dots": 712, "layout_h_dots": 288}]}


class TestMedia:
    def test_listed(self, client, bridge):
        with patch("requests.get", return_value=_resp(200, MEDIA)) as get:
            d = client.get("/api/print/media").get_json()
        assert d["loaded"] == "dymo-99012" and len(d["media"]) == 2
        assert get.call_args.args[0] == "http://printbridge.local/api/media"
        assert get.call_args.kwargs["headers"]["X-Api-Key"] == "s3cret-key"

    def test_old_bridge_is_501(self, client, bridge):
        with patch("requests.get", side_effect=[_resp(404, {"ok": False, "error": "not found"}), _resp(200, STATUS)]):
            r = client.get("/api/print/media")
        assert r.status_code == 501 and r.get_json()["error"] == "bridge too old"

    def test_404_of_a_new_bridge_passed_on(self, client, bridge):
        with patch("requests.get", side_effect=[_resp(404, {"ok": False, "error": "unknown media"}), _resp(200, STATUS_V2)]):
            r = client.get("/api/print/media")
        assert r.status_code == 404 and r.get_json()["error"] == "unknown media"

    def test_not_configured_and_unreachable(self, client, monkeypatch):
        assert client.get("/api/print/media").status_code == 503
        monkeypatch.setenv("PRINT_BRIDGE_URL", "http://printbridge.local")
        with patch("requests.get", side_effect=requests.ConnectionError("down")):
            assert client.get("/api/print/media").get_json()["error"] == "unreachable"

    def test_loaded_set(self, client, bridge):
        with patch("requests.post", return_value=_resp(200, {"ok": True, "loaded": "dymo-99015"})) as post:
            d = client.post("/api/print/media/loaded", json={"id": "dymo-99015"}).get_json()
        assert d["loaded"] == "dymo-99015"
        assert post.call_args.args[0] == "http://printbridge.local/api/media/loaded"
        assert post.call_args.kwargs["json"] == {"id": "dymo-99015"}

    def test_loaded_needs_admin_key_on_the_bridge(self, client, bridge):
        with patch("requests.post", return_value=_resp(403, {"ok": False, "error": "scope"})):
            r = client.post("/api/print/media/loaded", json={"id": "dymo-99015"})
        assert r.status_code == 403 and r.get_json() == {"ok": False, "error": "scope", "need": "admin"}

    @pytest.mark.parametrize("body", [{"id": "../admin"}, {"id": "A"}, {"id": ""}, {}, ["x"], {"id": "x" * 25}])
    def test_loaded_bad_id(self, client, bridge, body):
        with patch("requests.post") as post:
            assert client.post("/api/print/media/loaded", json=body).status_code == 400
        post.assert_not_called()

    def test_loaded_on_old_bridge(self, client, bridge):
        with patch("requests.post", return_value=_resp(404, {"ok": False})), \
             patch("requests.get", return_value=_resp(200, STATUS)):
            r = client.post("/api/print/media/loaded", json={"id": "dymo-99015"})
        assert r.status_code == 501

    def test_test_print_for_a_roll(self, client, bridge):
        with patch("requests.post", return_value=_resp(200, {"ok": True})) as post:
            assert client.post("/api/print/test?media=dymo-99012").status_code == 200
            assert client.post("/api/print/test?media=../x").status_code == 400
        assert post.call_args_list[0].args[0] == "http://printbridge.local/api/test?media=dymo-99012"
        assert post.call_count == 1

    def test_media_profile_for_the_server(self, bridge):
        with patch("requests.get", return_value=_resp(200, MEDIA)):
            assert print_bridge.media_profile()["id"] == "dymo-99012"
            assert print_bridge.media_profile("typonos-50x30")["layout_w_dots"] == 384
            assert print_bridge.media_profile("nope") is None
        with patch("requests.get", side_effect=requests.ConnectionError("down")):
            assert print_bridge.media_profile() is None


class TestBitmap:
    W, H = 712, 288
    BITS = bytes([0x80]) + bytes((712 + 7) // 8 * 288 - 1)

    def _post(self, client, query="?media=dymo-99012&copies=2", body=None, w=W, h=H):
        return client.post("/api/print/bitmap" + query, data=self.BITS if body is None else body,
                           headers={"X-Width": str(w), "X-Height": str(h)}, content_type="application/octet-stream")

    def test_forwarded(self, client, bridge):
        with patch("requests.post", return_value=_resp(200, {"ok": True, "ms": 2000})) as post:
            r = self._post(client)
        assert r.status_code == 200
        kw = post.call_args.kwargs
        assert post.call_args.args[0] == "http://printbridge.local/api/print/bitmap"
        assert kw["params"] == {"media": "dymo-99012", "copies": "2"} and kw["data"] == self.BITS
        assert kw["headers"]["X-Width"] == "712" and kw["headers"]["X-Height"] == "288"
        assert kw["headers"]["X-Api-Key"] == "s3cret-key" and kw["allow_redirects"] is False

    def test_pbm_needs_no_size(self, client, bridge):
        pbm = b"P4\n8 2\n\xff\x00"
        with patch("requests.post", return_value=_resp(200, {"ok": True})) as post:
            assert client.post("/api/print/bitmap", data=pbm).status_code == 200
        assert post.call_args.kwargs["headers"]["Content-Type"] == "image/x-portable-bitmap"
        assert post.call_args.kwargs["params"] == {}

    @pytest.mark.parametrize("query, w, h, body", [
        ("?media=Dymo", 712, 288, None), ("?copies=0", 712, 288, None), ("?copies=21", 712, 288, None),
        ("?copies=x", 712, 288, None), ("", 700, 288, None), ("", 0, 288, None), ("", 712, 288, b"\x00" * 10)])
    def test_refused(self, client, bridge, query, w, h, body):
        with patch("requests.post") as post:
            assert self._post(client, query, body, w, h).status_code == 400
        post.assert_not_called()

    def test_too_large_and_empty(self, client, bridge):
        with patch("requests.post") as post:
            assert self._post(client, "", b"\x00" * (print_bridge.MAX_JOB_BYTES + 8), 8, 1).status_code == 413
            assert self._post(client, "", b"").status_code == 400
        post.assert_not_called()

    @pytest.mark.parametrize("status, payload", [
        (409, {"ok": False, "error": "media mismatch", "loaded": "dymo-99015", "requested": "dymo-99012"}),
        (400, {"ok": False, "error": "too large", "layout_w_dots": 384, "layout_h_dots": 240}),
        (403, {"ok": False, "error": "scope"}), (401, {"ok": False, "error": "api key"}),
        (409, {"ok": False, "error": "busy"})])
    def test_bridge_errors_passed_on(self, client, bridge, status, payload):
        with patch("requests.post", return_value=_resp(status, payload)):
            r = self._post(client)
        assert r.status_code == status and r.get_json() == payload

    def test_old_bridge_is_501(self, client, bridge):
        with patch("requests.post", return_value=_resp(404, {"ok": False})), \
             patch("requests.get", return_value=_resp(200, STATUS)):
            r = self._post(client)
        assert r.status_code == 501 and r.get_json()["error"] == "bridge too old"

    def test_unreachable(self, client, bridge):
        with patch("requests.post", side_effect=requests.Timeout("slow")):
            assert self._post(client).status_code == 502


DOCUMENT = {"media": "receipt-50", "items": [{"type": "text", "text": "Auftrag 4711 – 19,99 €", "size": 2}]}


class TestDocument:
    DOC = DOCUMENT

    def test_printed(self, client, bridge):
        with patch("requests.post", return_value=_resp(200, {"ok": True})) as post:
            assert client.post("/api/print/document", json=self.DOC).status_code == 200
        assert post.call_args.args[0] == "http://printbridge.local/api/print/document"
        assert post.call_args.kwargs["params"] is None
        assert json.loads(post.call_args.kwargs["data"]) == self.DOC

    def test_preview_returns_pbm(self, client, bridge):
        r_ok = _resp(200, None)
        r_ok.content = b"P4\n8 1\n\xff"
        with patch("requests.post", return_value=r_ok) as post:
            for url in ("/api/print/document?preview=1", "/api/print/document/preview"):
                r = client.post(url, json=self.DOC)
                assert r.status_code == 200 and r.mimetype == "image/x-portable-bitmap" and r.data == r_ok.content
        assert post.call_args.kwargs["params"] == {"preview": "1"}

    def test_preview_not_pbm(self, client, bridge):
        r_bad = _resp(200, None)
        r_bad.content = b"<html>"
        with patch("requests.post", return_value=r_bad):
            assert client.post("/api/print/document/preview", json=self.DOC).status_code == 502

    def test_does_not_fit_passed_on(self, client, bridge):
        with patch("requests.post", return_value=_resp(400, {"ok": False, "error": "does not fit", "need_h_dots": 600})):
            r = client.post("/api/print/document", json=dict(self.DOC, media="dymo-99012"))
        assert r.status_code == 400 and r.get_json()["error"] == "does not fit"

    @pytest.mark.parametrize("body", [b"{", b"[]", b'{"items": 3}', b'{"items": [], "media": "Bad Id"}'])
    def test_refused(self, client, bridge, body):
        with patch("requests.post") as post:
            assert client.post("/api/print/document", data=body, content_type="application/json").status_code == 400
        post.assert_not_called()

    def test_old_bridge_is_501(self, client, bridge):
        with patch("requests.post", return_value=_resp(404, {"ok": False})), \
             patch("requests.get", return_value=_resp(200, STATUS)):
            assert client.post("/api/print/document", json=self.DOC).status_code == 501


class TestMediaPermissions:
    signed_in = TestPermissions.signed_in
    _login = TestPermissions._login

    def test_media_routes_listed(self):
        rp = auth.ROUTE_PERMISSIONS
        for path in ("/api/print/bitmap", "/api/print/document", "/api/print/document/preview"):
            assert rp[("POST", path)] == auth.INVENTORY_READ
        assert rp[("GET", "/api/print/media")] == auth.INVENTORY_READ
        assert rp[("POST", "/api/print/media/loaded")] == auth.SETTINGS_UPDATE

    def test_reader_may_print_not_change_the_roll(self, client, signed_in, monkeypatch):
        h = self._login(client, monkeypatch, ["inventory:read"])
        with patch("requests.post", return_value=_resp(200, {"ok": True})) as post:
            assert client.post("/api/print/bitmap", data=b"\xff", headers=dict(h, **{"X-Width": "8", "X-Height": "1"}),
                               content_type="application/octet-stream").status_code == 200
            r = client.post("/api/print/media/loaded", json={"id": "dymo-99015"}, headers=h)
        assert r.status_code == 403 and r.get_json()["permission"] == "settings:update"
        assert post.call_count == 1

    def test_settings_may_change_the_roll(self, client, signed_in, monkeypatch):
        h = self._login(client, monkeypatch, ["inventory:read", "settings:update"])
        with patch("requests.post", return_value=_resp(200, {"ok": True, "loaded": "dymo-99015"})):
            assert client.post("/api/print/media/loaded", json={"id": "dymo-99015"}, headers=h).status_code == 200

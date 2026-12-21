"""Tests for the Music Magnet FastAPI local web server and UI endpoints."""

import json

from fastapi.testclient import TestClient

from music_magnet.web.lifecycle import ServerLifecycle
from music_magnet.web.server import create_app


def test_web_app_serves_ui_assets_and_settings(tmp_path):
    settings_file = tmp_path / "ui_settings.json"
    app = create_app(settings_path=settings_file, allow_auto_shutdown=False)
    client = TestClient(app)

    # Index HTML & custom Magnet assets & tooltips
    resp = client.get("/")
    assert resp.status_code == 200
    assert "MUSIC" in resp.text and "MAGNET" in resp.text
    assert 'id="mmTooltip"' in resp.text
    assert "data-tooltip=" in resp.text
    assert 'id="pathPreview"' in resp.text

    svg_resp = client.get("/assets/music_magnet.svg")
    assert svg_resp.status_code == 200
    assert "<svg" in svg_resp.text

    ico_resp = client.get("/favicon.ico")
    assert ico_resp.status_code == 200

    # State & settings persistence (including theme switching)
    state_resp = client.get("/api/state")
    assert state_resp.status_code == 200
    body = state_resp.json()
    assert body["settings"]["theme"] == "aimp"
    assert "env" in body and "ytdlp" in body["env"]

    upd = client.post("/api/settings", json={"theme": "win11-dark", "aimp_send_mode": "add_play"})
    assert upd.status_code == 200
    assert upd.json()["settings"]["theme"] == "win11-dark"
    assert upd.json()["settings"]["aimp_send_mode"] == "add_play"

    # URL classification endpoint
    cls = client.get("/api/classify", params={"url": "https://www.youtube.com/playlist?list=PL123"})
    assert cls.status_code == 200
    assert cls.json()["source_type"] == "playlist"


def test_web_app_cookies_check_and_catalog_endpoint(tmp_path):
    settings_file = tmp_path / "ui_settings.json"
    app = create_app(settings_path=settings_file, allow_auto_shutdown=False)
    client = TestClient(app)

    cookies = tmp_path / "cookies.txt"
    cookies.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tabc\n", encoding="utf-8")
    ck = client.get("/api/check-cookies", params={"path": str(cookies)})
    assert ck.status_code == 200
    assert ck.json()["exists"] is True
    assert ck.json()["has_youtube"] is True
    assert ck.json()["cookie_count"] == 1

    archive_dir = tmp_path / "SampleArtist"
    archive_dir.mkdir()
    (archive_dir / "catalog.json").write_text(
        json.dumps({"artist": "Sample Artist", "releases": [], "items": []}),
        encoding="utf-8",
    )
    cat = client.get("/api/catalog", params={"output_dir": str(archive_dir)})
    assert cat.status_code == 200
    assert cat.json()["exists"] is True
    assert cat.json()["artist"] == "Sample Artist"

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["ok"] is True


def test_server_lifecycle_graceful_two_way_shutdown():
    import threading
    import time

    class DummyServer:
        should_exit = False

    cancel_ev = threading.Event()
    lc = ServerLifecycle(allow_auto_shutdown=True, cancel_event=cancel_ev)
    srv = DummyServer()
    lc.register_server(srv)

    # Connect -> disconnect -> reconnect within grace period (simulates F5 reload) must NOT exit
    assert lc.on_client_connect() == 1
    assert lc.on_client_disconnect(grace_seconds=0.3) == 0
    time.sleep(0.05)
    assert lc.on_client_connect() == 1
    time.sleep(0.35)
    assert srv.should_exit is False
    assert not lc.is_shutting_down()

    # Final disconnect triggers clean Uvicorn exit and cancels running sync
    assert lc.on_client_disconnect(grace_seconds=0.05) == 0
    time.sleep(0.15)
    assert srv.should_exit is True
    assert lc.is_shutting_down() is True
    assert cancel_ev.is_set() is True

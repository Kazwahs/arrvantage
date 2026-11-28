"""
Changes from the 27 Nov 2026 review of the project and its integrations: Plex answering 503 while it
migrates its database is "busy", not "down"; qBittorrent's key message names the 5.2 requirement; the Test
button reports the remote version; browser security headers; the Test button before setup is for a local
browser only; config.json is written atomically; dependencies are pinned.
"""
import json
import os
import re
import threading

import pytest
import requests

HEADERS = lambda csrf: {"X-CSRF-Token": csrf}  # noqa: E731
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestPlexBusy:
    def test_a_plex_503_with_its_own_header_is_busy_not_down(self, app_module, requests_mock):
        requests_mock.get("http://plex/identity", status_code=503, headers={"X-Plex-Protocol": "1.0"})
        result = app_module.probe_media_server({"type": "plex", "url": "http://plex"})
        assert result["error"] is None
        assert "busy" in result["busy"]

    def test_a_plex_503_that_mentions_maintenance_is_busy(self, app_module, requests_mock):
        requests_mock.get("http://plex/identity", status_code=503, text="Server is in maintenance: migrating the database")
        assert app_module.probe_media_server({"type": "plex", "url": "http://plex"})["error"] is None

    def test_a_proxys_503_page_is_still_an_outage(self, app_module, requests_mock):
        requests_mock.get("http://plex/identity", status_code=503, text="<html>Service Temporarily Unavailable</html>")
        result = app_module.probe_media_server({"type": "plex", "url": "http://plex"})
        assert result["error"] and "503" in result["error"]
        assert not result.get("busy")

    def test_other_errors_and_other_servers_are_unchanged(self, app_module, requests_mock):
        requests_mock.get("http://plex/identity", status_code=502, headers={"X-Plex-Protocol": "1.0"})
        assert app_module.probe_media_server({"type": "plex", "url": "http://plex"})["error"]
        requests_mock.get("http://jf/System/Info/Public", status_code=503, headers={"X-Plex-Protocol": "1.0"})
        assert app_module.probe_media_server({"type": "jellyfin", "url": "http://jf"})["error"]

    def test_busy_is_a_hideable_warning_never_critical(self, app_module):
        signals = {"Radarr": {"queue": {"queue_items": []}, "health": {"health_items": []},
                              "diskspace": {"diskspace_items": []}}}
        data = app_module.summarize_attention(signals, {"media_servers": {"Plex": {"error": None, "busy": "moving its database"}}})
        item = next(i for i in data["items"] if i["id"] == "service:mediaserver:Plex:busy")
        assert item["severity"] == "warning" and item["hideable"] is True
        assert item["hide_key"] == "service:mediaserver:Plex:busy"
        assert "Plex is busy" in item["title"]
        assert data["complete"] is True


class TestQbittorrentKeyMessage:
    def test_a_refused_key_names_the_requirement(self, app_module):
        for code in (401, 403):
            err = requests.exceptions.HTTPError(response=type("R", (), {"status_code": code})())
            assert "5.2" in app_module.qbt_error_words(err)
        other = requests.exceptions.ConnectionError("boom")
        assert app_module.qbt_error_words(other) == "boom"

    def test_the_downloads_probe_says_it(self, app_module, requests_mock):
        requests_mock.get("http://qb/api/v2/transfer/info", status_code=403)
        result = app_module.fetch_qbittorrent_transfer_info({"url": "http://qb", "api_key": "x"})
        assert "5.2" in result["error"]

    def test_the_test_button_says_it_and_hints_at_the_prefix(self, app_module, admin_session, requests_mock):
        client, csrf = admin_session
        requests_mock.get("http://qb/api/v2/app/version", status_code=403)
        body = {"category": "downloader", "kind_or_type": "qbittorrent", "url": "http://qb", "credential": "abc"}
        error = client.post("/api/settings/test", json=body, headers=HEADERS(csrf)).get_json()["error"]
        assert "5.2" in error and "qbt_" in error
        body["credential"] = "qbt_" + "a" * 28
        error = client.post("/api/settings/test", json=body, headers=HEADERS(csrf)).get_json()["error"]
        assert "5.2" in error and "(a qBittorrent key starts with qbt_)" not in error


class TestVersionInTest:
    def post(self, admin_session, **body):
        client, csrf = admin_session
        return client.post("/api/settings/test", json=body, headers=HEADERS(csrf)).get_json()

    def test_servarr_version(self, app_module, admin_session, requests_mock):
        requests_mock.get("http://sonarr/api/v3/system/status", json={"version": "5.0.0.3041", "appName": "Sonarr"})
        result = self.post(admin_session, category="instance", kind_or_type="series", url="http://sonarr", credential="k")
        assert result == {"ok": True, "version": "5.0.0.3041"}

    def test_jellyfin_version(self, app_module, admin_session, requests_mock):
        requests_mock.get("http://jf/System/Info", json={"Version": "12.4.0", "ServerName": "x"})
        result = self.post(admin_session, category="media_server", kind_or_type="jellyfin", url="http://jf", credential="k")
        assert result == {"ok": True, "version": "12.4.0"}

    def test_qbittorrent_version_is_plain_text(self, app_module, admin_session, requests_mock):
        requests_mock.get("http://qb/api/v2/app/version", text="v5.2.4")
        result = self.post(admin_session, category="downloader", kind_or_type="qbittorrent", url="http://qb", credential="qbt_x")
        assert result == {"ok": True, "version": "v5.2.4"}

    def test_sabnzbd_and_prowlarr_version(self, app_module, admin_session, requests_mock):
        requests_mock.get("http://sab/api", json={"version": "5.1.0"})
        assert self.post(admin_session, category="downloader", kind_or_type="sabnzbd", url="http://sab",
                         credential="k")["version"] == "5.1.0"
        requests_mock.get("http://pr/api/v1/system/status", json={"version": "3.1.0.5799"})
        assert self.post(admin_session, category="indexerserver", kind_or_type="prowlarr", url="http://pr",
                         credential="k")["version"] == "3.1.0.5799"

    def test_a_missing_or_odd_version_is_left_out(self, app_module, admin_session, requests_mock):
        requests_mock.get("http://sonarr/api/v3/system/status", json={"appName": "Sonarr"})
        assert self.post(admin_session, category="instance", kind_or_type="series", url="http://sonarr",
                         credential="k") == {"ok": True}
        requests_mock.get("http://qb/api/v2/app/version", text="<script>alert(1)</script>")
        assert "version" not in self.post(admin_session, category="downloader", kind_or_type="qbittorrent",
                                          url="http://qb", credential="k")
        requests_mock.get("http://sonarr/api/v3/system/status", text="not json")
        assert self.post(admin_session, category="instance", kind_or_type="series", url="http://sonarr",
                         credential="k") == {"ok": True}


class TestSecurityHeaders:
    def test_every_answer_carries_them(self, client):
        response = client.get("/health")
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Referrer-Policy"] == "same-origin"
        assert response.headers["X-Frame-Options"] == "SAMEORIGIN"
        policy = response.headers["Content-Security-Policy"]
        assert "frame-ancestors 'self'" in policy and "object-src 'none'" in policy
        # deliberately silent about scripts and styles: the dashboard uses inline script and innerHTML
        assert "script-src" not in policy and "default-src" not in policy

    def test_also_on_a_redirect_and_a_login_page(self, client):
        assert client.get("/").headers["X-Content-Type-Options"] == "nosniff"
        assert client.get("/login", follow_redirects=True).headers["X-Frame-Options"] == "SAMEORIGIN"

    def test_framing_can_be_allowed_for_an_embedding_dashboard(self, client, monkeypatch):
        monkeypatch.setenv("ARRVANTAGE_ALLOW_FRAMING", "true")
        response = client.get("/health")
        assert "X-Frame-Options" not in response.headers
        assert "frame-ancestors" not in response.headers["Content-Security-Policy"]
        assert response.headers["X-Content-Type-Options"] == "nosniff"

    def test_a_route_can_set_its_own_value(self, app_module):
        with app_module.app.test_request_context("/"):
            response = app_module.app.make_response("x")
            response.headers["Referrer-Policy"] = "no-referrer"
            assert app_module.add_security_headers(response).headers["Referrer-Policy"] == "no-referrer"

    def test_the_login_cookie_is_lax(self, app_module):
        assert app_module.app.config["SESSION_COOKIE_SAMESITE"] == "Lax"


class TestTestButtonBeforeSetup:
    def call(self, client, address):
        with client.session_transaction() as session:
            session["csrf_token"] = "tok"
        return client.post("/api/settings/test", json={"category": "instance", "kind_or_type": "movie", "url": ""},
                           headers=HEADERS("tok"), environ_overrides={"REMOTE_ADDR": address})

    def test_a_public_address_is_refused_before_the_first_account_exists(self, app_module, client):
        assert app_module.USERS == []
        response = self.call(client, "8.8.8.8")
        assert response.status_code == 403
        assert "own network" in response.get_json()["error"]

    def test_lan_and_local_addresses_may_test(self, app_module, client):
        for address in ("192.168.1.20", "10.0.0.4", "172.18.0.1", "127.0.0.1", "::1", "169.254.1.1"):
            response = self.call(client, address)
            assert response.status_code == 200, address
            assert response.get_json() == {"ok": False, "error": "URL is required"}

    def test_nonsense_addresses_are_not_private(self, app_module, client):
        assert self.call(client, "not-an-ip").status_code == 403

    def test_after_setup_the_admin_rule_applies_from_anywhere(self, app_module, admin_session):
        client, csrf = admin_session
        response = client.post("/api/settings/test", json={"category": "instance", "kind_or_type": "movie", "url": ""},
                               headers=HEADERS(csrf), environ_overrides={"REMOTE_ADDR": "8.8.8.8"})
        assert response.status_code == 200


class TestAtomicConfigSave:
    def test_writes_the_file_and_leaves_nothing_behind(self, app_module):
        app_module.save_config({"instances": [], "marker": 1})
        with open(app_module.CONFIG_PATH) as f:
            assert json.load(f)["marker"] == 1
        leftovers = [n for n in os.listdir(os.path.dirname(app_module.CONFIG_PATH)) if n.endswith(".tmp")]
        assert leftovers == []

    def test_keeps_the_permissions_of_the_file_it_replaces(self, app_module):
        app_module.save_config({"a": 1})
        os.chmod(app_module.CONFIG_PATH, 0o600)
        app_module.save_config({"a": 2})
        assert os.stat(app_module.CONFIG_PATH).st_mode & 0o777 == 0o600

    def test_many_saves_at_once_never_corrupt_the_file(self, app_module):
        big = {"items": ["x" * 50] * 4000}
        errors = []

        def worker(n):
            try:
                for i in range(15):
                    app_module.save_config({**big, "writer": n, "i": i})
            except Exception as err:  # noqa: BLE001
                errors.append(err)

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []
        with open(app_module.CONFIG_PATH) as f:
            data = json.load(f)  # whole and valid
        assert len(data["items"]) == 4000

    def test_falls_back_to_a_plain_write_when_the_folder_refuses_new_files(self, app_module, monkeypatch):
        def refuse(*_a, **_k):
            raise OSError("read-only folder")
        monkeypatch.setattr(app_module.os, "replace", refuse)
        app_module.save_config({"fallback": True})
        with open(app_module.CONFIG_PATH) as f:
            assert json.load(f) == {"fallback": True}


class TestBuildFiles:
    def test_every_dependency_is_pinned_exactly(self):
        lines = [l.strip() for l in open(os.path.join(ROOT, "requirements.txt")) if l.strip() and not l.startswith("#")]
        assert lines, "no requirements"
        for line in lines:
            assert re.match(r"^[A-Za-z0-9_.\-]+==\d+(\.\d+)*$", line), line

    def test_the_container_runs_threads_in_one_process(self):
        text = open(os.path.join(ROOT, "Dockerfile")).read()
        command = text[text.index("CMD ["):]
        assert "--workers 1" in command and "--threads ${GUNICORN_THREADS:-4}" in command

"""
The Settings Test button (/api/settings/test), one case per category it knows. Before the 27 Nov 2026 review
about a third of _run_settings_test never ran in the tests (the metadata services, Tautulli, Tracearr,
Kapowarr, Plex, Komga, Tdarr, Seerr and the error paths).
"""
import pytest

HEADERS = lambda csrf: {"X-CSRF-Token": csrf}  # noqa: E731


@pytest.fixture
def post(admin_session):
    client, csrf = admin_session

    def send(**body):
        response = client.post("/api/settings/test", json=body, headers=HEADERS(csrf))
        return response.status_code, response.get_json()

    return send


class TestAccess:
    def test_a_regular_account_cannot_use_it(self, app_module, client):
        from werkzeug.security import generate_password_hash
        app_module.CONFIG["users"] = [
            {"username": "boss", "password_hash": generate_password_hash("pw-pw-pw-1"), "role": "admin",
             "permissions": {"requesting": True, "searching": True}},
            {"username": "kid", "password_hash": generate_password_hash("pw-pw-pw-2"), "role": "user",
             "permissions": {"requesting": False, "searching": False}},
        ]
        app_module.USERS = app_module.CONFIG["users"]
        with client.session_transaction() as s:
            s["csrf_token"] = "tok"
            s["username"] = "kid"
        response = client.post("/api/settings/test", json={"category": "tmdb"}, headers=HEADERS("tok"))
        assert response.status_code == 403

    def test_a_missing_address_is_asked_for(self, post):
        assert post(category="instance", kind_or_type="movie", url="") == (200, {"ok": False, "error": "URL is required"})
        assert post(category="tautulli", url="")[1]["error"] == "URL is required"
        assert post(category="tracearr", url="")[1]["error"] == "URL is required"

    def test_an_unknown_type_is_named(self, post):
        assert post(category="mystery", url="http://x")[1] == {"ok": False, "error": "unknown settings type"}
        assert post(category="instance", kind_or_type="nonsense", url="http://x")[1] == {
            "ok": False, "error": "unknown instance kind"}


class TestMetadataServices:
    def test_tmdb(self, post, requests_mock):
        requests_mock.get("https://api.themoviedb.org/3/authentication", json={"success": True})
        assert post(category="tmdb", credential="k")[1] == {"ok": True}
        requests_mock.get("https://api.themoviedb.org/3/authentication", status_code=401, text="Invalid API key")
        result = post(category="tmdb", credential="bad")[1]
        assert result["ok"] is False and "HTTP 401" in result["error"]
        requests_mock.get("https://api.themoviedb.org/3/authentication", exc=__import__("requests").exceptions.ConnectTimeout)
        assert post(category="tmdb", credential="k")[1]["ok"] is False

    def test_tvdb_login(self, post, requests_mock):
        requests_mock.post("https://api4.thetvdb.com/v4/login", json={"data": {"token": "t"}})
        assert post(category="tvdb", credential="k", pin="1234")[1] == {"ok": True}
        assert requests_mock.last_request.json() == {"apikey": "k", "pin": "1234"}
        requests_mock.post("https://api4.thetvdb.com/v4/login", json={"data": {}})
        assert "no token" in post(category="tvdb", credential="k")[1]["error"]
        requests_mock.post("https://api4.thetvdb.com/v4/login", status_code=401, text="nope")
        assert "HTTP 401" in post(category="tvdb", credential="k")[1]["error"]

    def test_fanart_treats_a_404_as_a_good_key(self, post, requests_mock):
        url = "https://webservice.fanart.tv/v3/music/00000000-0000-0000-0000-000000000000"
        requests_mock.get(url, status_code=404)
        assert post(category="fanart", credential="k")[1] == {"ok": True}
        requests_mock.get(url, status_code=401)
        assert post(category="fanart", credential="bad")[1] == {"ok": False, "error": "Invalid API key"}

    def test_theaudiodb_needs_real_results(self, post, requests_mock):
        url = "https://www.theaudiodb.com/api/v1/json/k/search.php"
        requests_mock.get(url, json={"artists": [{"strArtist": "Coldplay"}]})
        assert post(category="theaudiodb", credential="k")[1] == {"ok": True}
        requests_mock.get(url, json={"artists": None})
        assert "may be invalid" in post(category="theaudiodb", credential="k")[1]["error"]


class TestStatsServices:
    def test_tautulli(self, post, requests_mock):
        requests_mock.get("http://tau/api/v2", json={"response": {"result": "success"}})
        assert post(category="tautulli", url="http://tau", credential="k")[1] == {"ok": True}
        requests_mock.get("http://tau/api/v2", json={"response": {"result": "error"}})
        assert "check the API key" in post(category="tautulli", url="http://tau", credential="k")[1]["error"]
        requests_mock.get("http://tau/api/v2", status_code=500)
        assert post(category="tautulli", url="http://tau", credential="k")[1]["ok"] is False

    def test_tracearr_sends_a_bearer_key(self, post, requests_mock):
        requests_mock.get("http://tr/api/v2/public/users", json={"data": []})
        assert post(category="tracearr", url="http://tr", credential="trr_k")[1] == {"ok": True}
        assert requests_mock.last_request.headers["Authorization"] == "Bearer trr_k"
        requests_mock.get("http://tr/api/v2/public/users", status_code=401)
        assert post(category="tracearr", url="http://tr", credential="bad")[1]["ok"] is False


class TestEachApp:
    def test_kapowarr_key_is_a_query_parameter(self, post, requests_mock):
        requests_mock.get("http://kap/api/system/status", json={"version": "V1.3.2"})
        assert post(category="instance", kind_or_type="comic", url="http://kap", credential="k")[1] == {"ok": True}
        assert requests_mock.last_request.qs == {"api_key": ["k"]}

    def test_a_music_instance_uses_the_v1_path(self, post, requests_mock):
        requests_mock.get("http://lid/api/v1/system/status", json={"version": "2.9.6.4552"})
        assert post(category="instance", kind_or_type="artist", url="http://lid", credential="k")[1] == {
            "ok": True, "version": "2.9.6.4552"}

    def test_seerr_uses_auth_me(self, post, requests_mock):
        requests_mock.get("http://seerr/api/v1/auth/me", json={"id": 1})
        assert post(category="requester", kind_or_type="seerr", url="http://seerr", credential="k")[1] == {"ok": True}
        assert requests_mock.last_request.headers["X-Api-Key"] == "k"

    def test_plex_sends_the_token_as_a_parameter(self, post, requests_mock):
        requests_mock.get("http://plex/library/sections", json={"MediaContainer": {}})
        assert post(category="media_server", kind_or_type="plex", url="http://plex", credential="tok")[1] == {"ok": True}
        assert requests_mock.last_request.qs == {"x-plex-token": ["tok"]}

    def test_komga(self, post, requests_mock):
        requests_mock.get("http://komga/api/v2/users/me", json={"id": "u"})
        assert post(category="media_server", kind_or_type="komga", url="http://komga", credential="k")[1] == {"ok": True}
        assert requests_mock.last_request.headers["X-API-Key"] == "k"

    def test_tdarr_with_and_without_a_key(self, post, requests_mock):
        requests_mock.get("http://td/api/v2/status", json={"status": "ok"})
        assert post(category="transcoder", kind_or_type="tdarr", url="http://td", credential="")[1] == {"ok": True}
        assert "x-api-key" not in requests_mock.last_request.headers
        assert post(category="transcoder", kind_or_type="tdarr", url="http://td", credential="k")[1] == {"ok": True}
        assert requests_mock.last_request.headers["x-api-key"] == "k"

    def test_sabnzbd_reports_its_own_error_inside_a_200(self, post, requests_mock):
        requests_mock.get("http://sab/api", json={"status": False, "error": "API Key Incorrect"})
        assert post(category="downloader", kind_or_type="sabnzbd", url="http://sab", credential="bad")[1] == {
            "ok": False, "error": "API Key Incorrect"}

    def test_an_http_error_shows_the_status_and_start_of_the_body(self, post, requests_mock):
        requests_mock.get("http://pr/api/v1/system/status", status_code=401, text="Unauthorized " + "x" * 400)
        status, result = post(category="indexerserver", kind_or_type="prowlarr", url="http://pr", credential="bad")
        assert status == 200 and result["ok"] is False
        assert result["error"].startswith("HTTP 401: Unauthorized") and len(result["error"]) < 230

    def test_jellyfin_rejection_says_where_to_make_a_key(self, post, requests_mock):
        requests_mock.get("http://jf/System/Info", status_code=401)
        error = post(category="media_server", kind_or_type="jellyfin", url="http://jf", credential="bad")[1]["error"]
        assert "API Keys" in error and "Jellyfin" in error

    def test_a_down_server_is_reported(self, post, requests_mock):
        import requests
        requests_mock.get("http://prowlarr/api/v1/system/status", exc=requests.exceptions.ConnectionError("refused"))
        assert post(category="indexerserver", kind_or_type="prowlarr", url="http://prowlarr", credential="k")[1]["ok"] is False

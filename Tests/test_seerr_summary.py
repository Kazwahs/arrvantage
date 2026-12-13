"""Seerr request counts for Home (GET /api/seerr/summary)."""
import pytest
import requests

URL = "http://seerr.test:5055"
COUNT = URL + "/api/v1/request/count"


@pytest.fixture
def seerr(app_module):
    app_module.REQUESTERS[:] = [{"name": "Seerr", "type": "overseerr", "url": URL, "credential": "k", "enabled": True}]
    app_module._SEERR_SUMMARY.clear()
    yield app_module
    app_module._SEERR_SUMMARY.clear()


class TestView:
    def test_overseerr_shape(self, app_module):
        view = app_module.seerr_summary_view({"total": 9, "movie": 5, "tv": 4, "pending": 2, "approved": 3,
                                              "declined": 1, "processing": 1, "available": 2})
        assert view["total"] == 9
        assert {c["key"]: c["value"] for c in view["counts"]} == {
            "pending": 2, "approved": 3, "processing": 1, "available": 2, "declined": 1}

    def test_a_completed_field_is_shown_when_it_arrives(self, app_module):
        view = app_module.seerr_summary_view({"total": 4, "completed": 3})
        assert [c["label"] for c in view["counts"]] == ["Completed"]

    def test_a_zero_available_beside_completed_is_left_out(self, app_module):
        view = app_module.seerr_summary_view({"total": 4, "available": 0, "completed": 3})
        assert [c["key"] for c in view["counts"]] == ["completed"]
        keep = app_module.seerr_summary_view({"total": 4, "available": 2, "completed": 3})
        assert [c["key"] for c in keep["counts"]] == ["available", "completed"]
        old = app_module.seerr_summary_view({"total": 4, "available": 0, "pending": 1})
        assert [c["key"] for c in old["counts"]] == ["pending", "available"]

    def test_wrong_types_are_skipped_never_shown_as_zero(self, app_module):
        view = app_module.seerr_summary_view({"total": "7", "pending": True, "approved": -1, "declined": 1.5, "available": 2})
        assert view["total"] is None
        assert [c["key"] for c in view["counts"]] == ["available"]

    def test_not_a_dict(self, app_module):
        assert app_module.seerr_summary_view([1, 2]) == {"total": None, "counts": []}


class TestEndpoint:
    def test_needs_a_signed_in_user(self, seerr, client):
        assert client.get("/api/seerr/summary").status_code in (302, 401)

    def test_no_requester(self, app_module, admin_session):
        client, _ = admin_session
        app_module.REQUESTERS[:] = []
        assert client.get("/api/seerr/summary").status_code == 404

    def test_answer_and_key_header(self, seerr, admin_session, requests_mock):
        client, _ = admin_session
        requests_mock.get(COUNT, json={"total": 3, "pending": 1})
        body = client.get("/api/seerr/summary").get_json()
        assert body["error"] is None and body["total"] == 3
        assert requests_mock.last_request.headers["X-Api-Key"] == "k"

    def test_success_is_cached(self, seerr, admin_session, requests_mock):
        client, _ = admin_session
        requests_mock.get(COUNT, json={"total": 3})
        client.get("/api/seerr/summary")
        client.get("/api/seerr/summary")
        assert requests_mock.call_count == 1

    def test_a_refused_key_is_plain_words_and_not_cached(self, seerr, admin_session, requests_mock):
        client, _ = admin_session
        requests_mock.get(COUNT, status_code=403)
        response = client.get("/api/seerr/summary")
        assert response.status_code == 502
        assert "check requester API key" in response.get_json()["error"]
        requests_mock.get(COUNT, json={"total": 1})
        assert client.get("/api/seerr/summary").status_code == 200

    def test_unreachable_gives_no_address(self, seerr, admin_session, requests_mock):
        client, _ = admin_session
        requests_mock.get(COUNT, exc=requests.exceptions.ConnectionError("boom http://seerr.test:5055"))
        body = client.get("/api/seerr/summary").get_json()
        assert body["error"] == "could not connect"

    def test_a_sign_in_page_instead_of_json(self, seerr, admin_session, requests_mock):
        client, _ = admin_session
        requests_mock.get(COUNT, text="<html>login</html>")
        assert client.get("/api/seerr/summary").get_json()["error"].startswith("unexpected answer")

    def test_an_answer_with_no_known_numbers_is_an_error(self, seerr, admin_session, requests_mock):
        client, _ = admin_session
        requests_mock.get(COUNT, json={"message": "cookie 'connect.sid' required"})
        assert client.get("/api/seerr/summary").status_code == 502

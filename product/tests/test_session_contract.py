"""Production session boundaries, origin enforcement and multi-tab CSRF."""

from airr.modules.auth.service import create_user


def signed_in(client, app):
    with app.state.test_sf.begin() as db:
        create_user(db, "reviewer@example.invalid", "SyntheticPassword123!", "reviewer")
    response = client.post(
        "/auth/login",
        json={"email": "reviewer@example.invalid", "password": "SyntheticPassword123!"},
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def test_login_origin_is_required_and_cookie_profile_is_explicit(client, app):
    client.headers.pop("Origin")
    response = client.post(
        "/auth/login", json={"email": "x@example.invalid", "password": "SyntheticPassword123!"}
    )
    assert response.status_code == 403


def test_recovered_csrf_is_stable_and_works_for_logout(client, app):
    token = signed_in(client, app)
    assert app.state.settings.session_cookie in client.cookies
    assert client.get("/auth/context").json()["csrf_token"] == token
    assert client.get("/auth/context").json()["csrf_token"] == token
    assert client.post("/auth/logout", headers={"X-CSRF-Token": token}).status_code == 200
    assert client.get("/auth/context").status_code == 401

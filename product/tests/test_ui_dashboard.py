"""Browser routes serve the same SPA; data is protected exclusively by named sessions."""


def test_dashboard_login_flow(client):
    response = client.get("/dashboard")
    assert response.status_code == 200
    assert 'id="root"' in response.text
    assert "/assets/" in response.text
    assert client.get("/api/v1/requests").status_code == 401
    assert client.get("/dashboard/api/data").status_code == 404


def test_dashboard_authenticated_data_flow(client, reviewer_headers):
    assert client.get("/api/v1/requests", headers=reviewer_headers).status_code == 200
    for path in [
        "/requests",
        "/requests/synthetic",
        "/admin/users",
        "/admin/destinations",
        "/demo",
        "/developers",
    ]:
        assert client.get(path).status_code == 200
    assert client.get("/api/v1/nonexistent").status_code == 404

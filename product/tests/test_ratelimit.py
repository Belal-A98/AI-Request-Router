"""Response headers defend the actual API and browser application."""


def test_security_headers_present_on_all_responses(client):
    response = client.get("/health/live")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "script-src 'self'" in response.headers["Content-Security-Policy"]
    assert "https://cdn." not in response.headers["Content-Security-Policy"]

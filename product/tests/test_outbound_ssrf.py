"""The actual production destination guard rejects private and mixed DNS answers."""

import socket
from unittest.mock import patch

import pytest

from airr.modules.destinations.validation import resolved_public_ips, validate_destination_url


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/hook",
        "https://169.254.169.254/hook",
        "https://localhost/hook",
        "https://example.com:8443/hook",
        "file:///tmp/test",
        "https://u:p@example.com/hook",
    ],
)
def test_production_guard_has_no_local_override(url):
    with pytest.raises(ValueError):
        validate_destination_url(url)


def test_any_private_dns_answer_blocks_the_destination():
    with patch(
        "socket.getaddrinfo",
        return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.1", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
        ],
    ):
        with pytest.raises(ValueError):
            resolved_public_ips("https://example.com/hook")


def test_dns_deadline_fails_before_any_send(monkeypatch):
    import threading
    import time

    from airr.modules.destinations import validation

    release = threading.Event()
    monkeypatch.setattr(validation, "DNS_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: release.wait(1))
    started = time.monotonic()
    try:
        with pytest.raises(ValueError):
            resolved_public_ips("https://example.com/hook")
        assert time.monotonic() - started < 0.5
    finally:
        release.set()

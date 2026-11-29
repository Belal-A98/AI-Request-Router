"""Pinned-IP HTTPS/TLS sender and connector transport. No redirects or unsafe hosts."""

import hashlib
import hmac
import http.client
import json
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit

from .validation import resolved_public_ips


class DeliveryUncertain(Exception):
    """The remote endpoint may have processed the request before a timeout."""


class DeliveryRejected(Exception):
    """A preflight failure confirms no outbound send occurred."""


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, hostname: str, pinned_ip: str, timeout: float = 8.0):
        super().__init__(hostname, port=443, timeout=timeout, context=ssl.create_default_context())
        self.pinned_ip = pinned_ip

    def connect(self):
        raw = socket.create_connection((self.pinned_ip, 443), timeout=self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


def _build_signed_headers(
    destination, delivery_id: str, payload: bytes, secret: str
) -> dict[str, str]:
    timestamp = str(int(time.time()))
    signature = hmac.new(
        secret.encode("utf-8"),
        timestamp.encode("ascii") + b"." + delivery_id.encode("ascii") + b"." + payload,
        hashlib.sha256,
    ).hexdigest()
    return {
        "X-Key-ID": destination.secret_ref or destination.id,
        "X-Timestamp": timestamp,
        "X-Signature": "sha256=" + signature,
    }


def _post_pinned_https(
    url: str,
    hostname: str,
    pinned_ip: str,
    payload: bytes,
    headers: dict[str, str],
    *,
    timeout_s: float = 8.0,
    total_deadline_s: float = 20.0,
) -> int:
    parsed = urlsplit(url)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    connection = PinnedHTTPSConnection(hostname, pinned_ip, timeout=timeout_s)
    expired = threading.Event()

    def expire():
        expired.set()
        sock = connection.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        connection.close()

    deadline = threading.Timer(total_deadline_s, expire)
    deadline.daemon = True
    deadline.start()
    try:
        connection.request(
            "POST",
            path,
            body=payload,
            headers={
                "Host": hostname,
                "Content-Type": "application/json",
                "Content-Length": str(len(payload)),
                "Accept": "application/json",
                "Connection": "close",
                **headers,
            },
        )
        response = connection.getresponse()
        # Read only a bounded body; unknown acknowledgments must not consume unbounded memory.
        if len(response.read(16385)) > 16384:
            raise DeliveryUncertain("Receiver response exceeded the protocol limit")
        if expired.is_set():
            raise DeliveryUncertain("Receiver response deadline exceeded")
        return int(response.status)
    except (TimeoutError, ConnectionError, OSError, http.client.HTTPException) as error:
        raise DeliveryUncertain("Remote delivery outcome is unknown") from error
    finally:
        deadline.cancel()
        connection.close()


def send_signed_webhook(
    destination,
    delivery_id: str,
    body: bytes,
    secret: str | None = None,
) -> int:
    """Send approved payload via destination connector; exceptions after connect mean unknown outcome."""
    connector_type = getattr(destination, "connector_type", "webhook") or "webhook"
    if not isinstance(body, bytes):
        raise DeliveryRejected("Only approved canonical bytes may be sent")
    if len(body) > 65536:
        raise DeliveryRejected("Delivery payload exceeds limit")

    if connector_type != "webhook":
        raise DeliveryRejected("Unsupported destination connector")
    if not secret or len(secret) < 32:
        raise DeliveryRejected("Destination signing secret is not configured")
    payload = body
    url = destination.url
    try:
        hostname, pinned_ip = resolved_public_ips(url)
    except ValueError as error:
        raise DeliveryRejected("Unsafe or unreachable destination") from error

    headers = {
        "X-Delivery-ID": delivery_id,
        "Idempotency-Key": delivery_id,
    }
    if secret and len(secret) >= 32:
        headers.update(_build_signed_headers(destination, delivery_id, payload, secret))
    return _post_pinned_https(url, hostname, pinned_ip, payload, headers)


def ping_webhook(
    destination,
    secret: str | None,
    *,
    probe_id: str,
) -> dict:
    """Send a synthetic ping probe via SSRF-pinned transport without customer data."""
    started = time.monotonic()
    connector_type = getattr(destination, "connector_type", "webhook") or "webhook"

    try:
        if connector_type != "webhook":
            raise ValueError("Unsupported connector")
        hostname, pinned_ip = resolved_public_ips(destination.url)
    except ValueError:
        return {
            "ok": False,
            "error_code": "SSRF_BLOCKED",
            "status_code": None,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "resolved_host": None,
            "resolved_ip": None,
            "signed_probe": False,
        }

    delivery_id = f"ping-{probe_id}"
    probe_snapshot = {
        "event": "airr.destination.ping",
        "delivery_id": delivery_id,
        "request_id": f"probe-{probe_id[:8]}",
        "source_id": "airr-probe",
        "category": "diagnostic",
        "priority": "normal",
        "destination_id": destination.id,
        "destination_revision": destination.revision,
        "probe_id": probe_id,
    }
    raw_probe = json.dumps(probe_snapshot, separators=(",", ":")).encode("utf-8")
    payload = raw_probe
    signed_probe = bool(secret and len(secret) >= 32)
    headers = {
        "X-Delivery-ID": delivery_id,
        "X-AIRR-Probe": "true",
    }
    if signed_probe and secret is not None:
        headers.update(_build_signed_headers(destination, delivery_id, payload, secret))

    try:
        status_code = _post_pinned_https(
            destination.url,
            hostname,
            pinned_ip,
            payload,
            headers,
            timeout_s=5.0,
            total_deadline_s=10.0,
        )
        ok = 200 <= status_code < 400
        return {
            "ok": ok,
            "error_code": None if ok else f"HTTP_{status_code}",
            "status_code": status_code,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "resolved_host": hostname,
            "resolved_ip": pinned_ip,
            "signed_probe": signed_probe,
        }
    except DeliveryUncertain:
        return {
            "ok": False,
            "error_code": "CONNECTION_FAILED",
            "status_code": None,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "resolved_host": hostname,
            "resolved_ip": pinned_ip,
            "signed_probe": signed_probe,
        }

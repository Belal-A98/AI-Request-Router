"""Real local HTTPS transport with test-only DNS/socket routing; no Internet receiver claim."""

import hashlib
import hmac
import json
import socket
import ssl
import subprocess
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from airr.modules.auth.service import create_user
from airr.modules.classification.worker import process_classification_once
from airr.modules.delivery.worker import process_delivery_once
from airr.modules.destinations import sender


def test_signed_webhook_reaches_tls_receiver_and_completes(
    client, app, source_headers, tmp_path, monkeypatch
):
    cert, key = tmp_path / "receiver.crt", tmp_path / "receiver.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=receiver.example.com",
            "-addext",
            "subjectAltName=DNS:receiver.example.com",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    received = []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((dict(self.headers), body))
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"OK")

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.load_cert_chain(cert, key)
    server.socket = server_context.wrap_socket(server.socket, server_side=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    real_connect = socket.create_connection
    trusted = ssl.create_default_context(cafile=str(cert))
    secret = "synthetic-local-https-signing-key-0123456789"
    try:
        monkeypatch.setattr(
            sender, "resolved_public_ips", lambda *a, **kw: ("receiver.example.com", "8.8.8.8")
        )
        monkeypatch.setattr(sender.ssl, "create_default_context", lambda *a, **kw: trusted)
        monkeypatch.setattr(
            sender.socket,
            "create_connection",
            lambda address, **kw: (
                real_connect(("127.0.0.1", server.server_port), **kw)
                if address == ("8.8.8.8", 443)
                else real_connect(address, **kw)
            ),
        )
        app.state.settings = replace(app.state.settings, enable_external_delivery=True)
        with app.state.test_sf.begin() as db:
            create_user(
                db, "transport-admin@example.invalid", "SyntheticTransportPass123!", "admin"
            )
        login = client.post(
            "/auth/login",
            json={
                "email": "transport-admin@example.invalid",
                "password": "SyntheticTransportPass123!",
            },
        )
        headers = {"X-CSRF-Token": login.json()["csrf_token"]}
        assert (
            client.post(
                "/auth/reauth", headers=headers, json={"password": "SyntheticTransportPass123!"}
            ).status_code
            == 200
        )
        dest = client.post(
            "/api/v1/destinations",
            headers=headers,
            json={
                "name": "Synthetic receiver",
                "url": "https://receiver.example.com/hooks",
                "host_approved": True,
                "signing_secret": secret,
            },
        ).json()
        enabled = client.post(
            "/api/v1/destinations/" + dest["id"] + "/enable",
            headers=headers,
            json={"expected_version": dest["version"]},
        )
        assert enabled.status_code == 200, enabled.text
        dest = enabled.json()
        submitted = client.post(
            "/api/v1/requests",
            headers=source_headers,
            json={
                "external_id": "tls-receiver",
                "subject": "Invoice copy",
                "message": "Please send invoice.",
            },
        )
        rid = submitted.json()["request_id"]
        assert process_classification_once(app.state.test_sf, settings=app.state.settings)
        detail = client.get("/api/v1/requests/" + rid).json()
        approved = client.post(
            "/api/v1/requests/" + rid + "/approve",
            headers=headers,
            json={
                "expected_version": detail["version"],
                "category": "billing",
                "priority": "normal",
                "destination_id": dest["id"],
                "destination_revision": dest["revision"],
            },
        )
        assert approved.status_code == 200, approved.text
        assert process_delivery_once(app.state.test_sf, settings=app.state.settings)
        completed = client.get("/api/v1/requests/" + rid).json()
        assert completed["status"] == "COMPLETED" and len(received) == 1
        fields, body = received[0]
        preimage = (
            fields["X-Timestamp"].encode() + b"." + fields["X-Delivery-ID"].encode() + b"." + body
        )
        expected = "sha256=" + hmac.new(secret.encode(), preimage, hashlib.sha256).hexdigest()
        assert hmac.compare_digest(fields["X-Signature"], expected)
        assert json.loads(body)["request_id"] == rid
        assert "subject" not in json.loads(body) and "message" not in json.loads(body)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

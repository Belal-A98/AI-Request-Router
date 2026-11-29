"""Single-operator local sessions; the commercial identity system is separate."""

import hashlib
import hmac
import secrets
import threading
import time
from collections import deque


class Auth:
    def __init__(self, password):
        if len(password) < 12 or len(password) > 128:
            raise ValueError("Choose a demo password containing 12–128 characters.")
        self.salt = secrets.token_bytes(16)
        self.password_hash = self.hash_password(password)
        self.sessions = {}
        self.attempts = {}
        self.lock = threading.Lock()

    def hash_password(self, password):
        return hashlib.scrypt(password.encode(), salt=self.salt, n=16384, r=8, p=1)

    def login(self, password, client):
        with self.lock:
            timestamp = time.monotonic()
            self.attempts = {
                k: q for k, q in self.attempts.items() if q and q[-1] > timestamp - 300
            }
            attempts = self.attempts.setdefault(client, deque())
            while attempts and attempts[0] < timestamp - 300:
                attempts.popleft()
            if len(attempts) >= 10 or len(self.attempts) > 1024:
                return None, "limited"
            attempts.append(timestamp)
            if not hmac.compare_digest(self.hash_password(password), self.password_hash):
                return None, "invalid"
            self.sessions = {k: v for k, v in self.sessions.items() if v["expires"] > timestamp}
            if len(self.sessions) >= 256:
                return None, "limited"
            token = secrets.token_urlsafe(32)
            key = hashlib.sha256(token.encode()).hexdigest()
            self.sessions[key] = {"csrf": secrets.token_urlsafe(32), "expires": timestamp + 1800}
            return token, self.sessions[key]

    def session(self, token):
        key = hashlib.sha256((token or "").encode()).hexdigest()
        with self.lock:
            value = self.sessions.get(key)
            if not value or value["expires"] <= time.monotonic():
                self.sessions.pop(key, None)
                return None
            return {**value, "actor": key}

    def logout(self, token):
        with self.lock:
            self.sessions.pop(hashlib.sha256((token or "").encode()).hexdigest(), None)

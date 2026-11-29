"""Authenticated encryption at rest for operator-managed integration credentials."""

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_SALT = b"airr-at-rest-v1"
_PREFIX = "v1:"
_NONCE_LEN = 12


def _derive_key(master_key: str, context: str) -> bytes:
    if not isinstance(master_key, str) or len(master_key) < 32:
        raise ValueError("Master protection key must be at least 32 characters")
    if not context:
        raise ValueError("Encryption context is required")
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_SALT,
        info=context.encode("utf-8"),
    ).derive(master_key.encode("utf-8"))


def encrypt_secret(plaintext: str, master_key: str, *, context: str) -> str:
    """Encrypt one secret using AES-256-GCM bound to context AAD."""
    if not isinstance(plaintext, str) or not plaintext:
        raise ValueError("Secret value must be non-empty")
    key = _derive_key(master_key, context)
    nonce = os.urandom(_NONCE_LEN)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), context.encode("utf-8"))
    return _PREFIX + base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt_secret(token: str, master_key: str, *, context: str) -> str:
    """Authenticate and decrypt one versioned encrypted secret."""
    if not isinstance(token, str) or not token.startswith(_PREFIX):
        raise ValueError("INVALID_ENCRYPTED_SECRET")
    try:
        raw = base64.urlsafe_b64decode(token[len(_PREFIX) :].encode("ascii"))
    except ValueError:
        raise ValueError("INVALID_ENCRYPTED_SECRET") from None
    if len(raw) <= _NONCE_LEN + 16:
        raise ValueError("INVALID_ENCRYPTED_SECRET")
    nonce, ct = raw[:_NONCE_LEN], raw[_NONCE_LEN:]
    key = _derive_key(master_key, context)
    try:
        plaintext = AESGCM(key).decrypt(nonce, ct, context.encode("utf-8"))
    except InvalidTag:
        raise ValueError("INVALID_ENCRYPTED_SECRET") from None
    return plaintext.decode("utf-8")

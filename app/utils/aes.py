from __future__ import annotations

import base64
import logging
import secrets
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

logger = logging.getLogger(__name__)

try:
    _CRYPTO_AVAILABLE = True
except Exception:  # pragma: no cover
    _CRYPTO_AVAILABLE = False


def generate_encryption_keys() -> dict[str, str]:
    return {"key": secrets.token_hex(32), "iv": secrets.token_hex(16)}


def shuffle_key(key: str, device_id: str) -> str:
    if not device_id:
        return key[:64]
    seed_index = 0
    new_key = ""
    for char in key:
        xor_value = ord(char) ^ ord(device_id[seed_index])
        new_key += format(xor_value, "x")
        seed_index += 1
        if seed_index == len(device_id):
            seed_index = 0
        if len(new_key) >= 64:
            break
    return new_key[:64]


def _normalize_cipher(cipher: str) -> str | None:
    cipher_upper = (cipher or "").upper()
    if cipher_upper in {"AES-256-CBC", "AES-128-CBC"}:
        return cipher_upper
    return None


def _default_cipher_from_settings() -> str | None:
    """
    Lazily load cipher from app settings.

    This is done inside a function (not at import time) so helper scripts like
    tests can still run even if pydantic isn't installed in the
    current Python environment.
    """
    try:
        from app.configurations.settings import get_settings  # local import (optional)

        return _normalize_cipher(get_settings().app_cipher)
    except Exception:
        return None


def encrypt_data(data: str, key: str, iv: str, cipher: str | None = None) -> str:
    if not _CRYPTO_AVAILABLE:
        logger.exception("cryptography is required for AES encryption")
        return ""
    normalized_cipher = _normalize_cipher(cipher) if cipher else _default_cipher_from_settings()
    if normalized_cipher is None:
        logger.exception("Unsupported cipher: %s", cipher or "<unset>")
        return ""
    try:
        key_bytes = bytes.fromhex(key)
        iv_bytes = bytes.fromhex(iv)
    except ValueError:
        logger.exception("Invalid AES key/iv hex")
        return ""

    padder = padding.PKCS7(128).padder()
    padded = padder.update(data.encode("utf-8")) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key_bytes), modes.CBC(iv_bytes)).encryptor()
    encrypted = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(encrypted).decode("ascii")


def decrypt_data(encrypted_data: str, key: str, iv: str, cipher: str | None = None) -> str | None:
    if not _CRYPTO_AVAILABLE:
        logger.exception("cryptography is required for AES decryption")
        return None
    normalized_cipher = _normalize_cipher(cipher) if cipher else _default_cipher_from_settings()
    if normalized_cipher is None:
        logger.exception("Unsupported cipher: %s", cipher or "<unset>")
        return None
    try:
        key_bytes = bytes.fromhex(key)
        iv_bytes = bytes.fromhex(iv)
        raw = base64.b64decode(encrypted_data)
    except Exception:
        return None

    try:
        decryptor = Cipher(algorithms.AES(key_bytes), modes.CBC(iv_bytes)).decryptor()
        padded = decryptor.update(raw) + decryptor.finalize()
        unpadder = padding.PKCS7(128).unpadder()
        data = unpadder.update(padded) + unpadder.finalize()
        return data.decode("utf-8", errors="ignore")
    except Exception:
        return None


def generate_user_crypto_material():
    return {
        "encryption_key": secrets.token_hex(32),  # 256-bit
        "encryption_iv": secrets.token_hex(16),   # 128-bit IV
        "access_key": secrets.token_hex(32),      # 256-bit
    }
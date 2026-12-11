from __future__ import annotations

import json
import re
import secrets
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.configurations.settings import get_settings

_MAGIC = b"HADOC\x00"
_VERSION_BYTES = 4
_NONCE_BYTES = 12
_LEGACY_CTR_NONCE = b"\x00" * 16
_HEX_KEY = re.compile(r"^[0-9a-fA-F]{64}$")
_IMAGE_SIGNATURES = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"BM",
    b"II*\x00",
    b"MM\x00*",
)


def _keyring(settings: Any) -> dict[int, bytes]:
    secret = settings.loan_document_encryption_keys
    raw = secret.get_secret_value() if hasattr(secret, "get_secret_value") else str(secret)
    if not raw:
        raise RuntimeError("Loan document encryption keys are not configured")
    try:
        configured = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError("Loan document encryption keys must be a JSON object") from exc
    if not isinstance(configured, dict) or not configured:
        raise RuntimeError("Loan document encryption keys must be a non-empty JSON object")

    keys: dict[int, bytes] = {}
    for version, value in configured.items():
        if not str(version).isdigit() or not 1 <= int(version) <= 65535:
            raise RuntimeError("Loan document key versions must be integers from 1 to 65535")
        if not isinstance(value, str) or not _HEX_KEY.fullmatch(value):
            raise RuntimeError("Each loan document encryption key must be 32-byte hexadecimal")
        keys[int(version)] = bytes.fromhex(value)
    return keys


def encrypt_document_bytes(data: bytes, settings: Any | None = None) -> bytes:
    config = settings or get_settings()
    version = int(config.loan_document_active_key_version)
    keys = _keyring(config)
    key = keys.get(version)
    if key is None:
        raise RuntimeError(f"Active loan document encryption key version {version} is unavailable")

    version_bytes = version.to_bytes(_VERSION_BYTES, "big")
    nonce = secrets.token_bytes(_NONCE_BYTES)
    associated_data = _MAGIC + version_bytes
    encrypted = AESGCM(key).encrypt(nonce, data, associated_data)
    return associated_data + nonce + encrypted


def decrypt_document_bytes(
    data: bytes,
    filename: str,
    settings: Any | None = None,
) -> bytes:
    config = settings or get_settings()
    header_length = len(_MAGIC) + _VERSION_BYTES
    if data.startswith(_MAGIC):
        if len(data) < header_length + _NONCE_BYTES + 16:
            raise ValueError("Loan document ciphertext is incomplete")
        version_bytes = data[len(_MAGIC):header_length]
        version = int.from_bytes(version_bytes, "big")
        key = _keyring(config).get(version)
        if key is None:
            raise RuntimeError(f"Loan document encryption key version {version} is unavailable")
        nonce = data[header_length:header_length + _NONCE_BYTES]
        try:
            return AESGCM(key).decrypt(
                nonce,
                data[header_length + _NONCE_BYTES:],
                data[:header_length],
            )
        except InvalidTag as exc:
            raise ValueError("Loan document failed authenticated decryption") from exc

    if _is_legacy_encrypted_image(data, filename):
        secret = config.loan_document_legacy_key
        legacy_key = (
            secret.get_secret_value()
            if hasattr(secret, "get_secret_value")
            else str(secret)
        )
        if not _HEX_KEY.fullmatch(legacy_key):
            raise RuntimeError("Legacy loan document decryption key is not configured")
        decryptor = Cipher(
            algorithms.AES(bytes.fromhex(legacy_key)),
            modes.CTR(_LEGACY_CTR_NONCE),
        ).decryptor()
        return decryptor.update(data) + decryptor.finalize()

    return data


def _is_legacy_encrypted_image(data: bytes, filename: str) -> bool:
    if Path(filename).suffix.lower() not in {
        ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff", ".webp"
    }:
        return False
    if data.startswith(_IMAGE_SIGNATURES):
        return False
    return not (data.startswith(b"RIFF") and data[8:12] == b"WEBP")

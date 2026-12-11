from __future__ import annotations

from pathlib import Path
from typing import Optional

from app.utils.document_encryption import (
    decrypt_document_bytes,
    encrypt_document_bytes,
)

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".tif", ".webp"
}


def is_image_file(filename: str) -> bool:
    """Check if a file is an image based on its extension."""
    return Path(filename).suffix.lower() in IMAGE_EXTENSIONS


def encrypt_image_bytes(data: bytes) -> bytes:
    """Encrypt image bytes using the authenticated server-side key ring."""
    return encrypt_document_bytes(data)


def decrypt_image_bytes(data: bytes) -> bytes:
    """Decrypt a new image or read a legacy fixed-nonce encrypted image."""
    return decrypt_document_bytes(data, "image.webp")


def encrypt_image_file(input_path: Path, output_path: Optional[Path] = None) -> Path:
    """Encrypt an image file in place (or to output_path)."""
    data = input_path.read_bytes()
    encrypted = encrypt_image_bytes(data)
    target = output_path or input_path
    target.write_bytes(encrypted)
    return target


def decrypt_image_file(input_path: Path, output_path: Optional[Path] = None) -> Path:
    """Decrypt an image file in place (or to output_path)."""
    data = input_path.read_bytes()
    decrypted = decrypt_image_bytes(data)
    target = output_path or input_path
    target.write_bytes(decrypted)
    return target

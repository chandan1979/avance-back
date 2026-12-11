from __future__ import annotations

import argparse
from io import BytesIO
import os
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

from app.configurations.settings import get_settings
from app.utils.attachment_encryption import is_image_file
from app.utils.constants import LoanDocumentConstants
from app.utils.document_encryption import (
    decrypt_document_bytes,
    encrypt_document_bytes,
)


def migrate_document_file(
    file_path: Path,
    *,
    apply: bool,
    settings: Any | None = None,
) -> str:
    config = settings or get_settings()
    stored_bytes = file_path.read_bytes()
    if stored_bytes.startswith(b"HADOC\x00"):
        _verify_document_plaintext(
            decrypt_document_bytes(stored_bytes, file_path.name, config),
            file_path,
        )
        return "already-encrypted"

    plaintext = decrypt_document_bytes(stored_bytes, file_path.name, config)
    _verify_document_plaintext(plaintext, file_path)
    encrypted = encrypt_document_bytes(plaintext, config)
    if decrypt_document_bytes(encrypted, file_path.name, config) != plaintext:
        raise ValueError("Migrated loan document failed verification")

    if apply:
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=file_path.parent,
                prefix=f".{file_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                temporary_file.write(encrypted)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, file_path)
        finally:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()
    return "migrated" if apply else "ready"


def _verify_document_plaintext(content: bytes, file_path: Path) -> None:
    if is_image_file(file_path.name):
        with Image.open(BytesIO(content)) as image:
            image.verify()
    elif file_path.suffix.lower() == ".pdf" and not content.startswith(b"%PDF-"):
        raise ValueError("Loan document is not a valid PDF")


def migrate_directory(directory: Path, *, apply: bool) -> dict[str, int]:
    root = directory.resolve()
    if not root.is_dir():
        raise ValueError("Loan document directory does not exist")

    counts = {"already-encrypted": 0, "ready": 0, "migrated": 0}
    for file_path in root.rglob("*"):
        if not file_path.is_file():
            continue
        resolved_path = file_path.resolve()
        try:
            resolved_path.relative_to(root)
        except ValueError as exc:
            raise ValueError("Loan document directory contains a path outside its root") from exc
        result = migrate_document_file(resolved_path, apply=apply)
        counts[result] += 1
    return counts


def main(argv: list[str] | None = None) -> int:
    default_directory = (
        Path(get_settings().storage_dir)
        / LoanDocumentConstants.DOCUMENT_STORAGE_SUBDIR
    )
    parser = argparse.ArgumentParser(
        description="Verify and migrate stored loan documents to versioned AES-GCM."
    )
    parser.add_argument("--directory", type=Path, default=default_directory)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Replace files after encryption and authenticated verification.",
    )
    args = parser.parse_args(argv)

    counts = migrate_directory(args.directory, apply=args.apply)
    mode = "Migrated" if args.apply else "Dry run"
    print(
        f"{mode}: migrated={counts['migrated']} "
        f"ready={counts['ready']} already-encrypted={counts['already-encrypted']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

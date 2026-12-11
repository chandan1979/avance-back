"""File name and path helpers shared by the upload and calling-batch services.

Kept separate from :mod:`app.utils.constants` because these are behaviours, not
values. The separators are handled explicitly rather than through ``pathlib``:
``pathlib`` only splits on the separator native to the running OS, so a
Windows-style path such as ``2026-09-28\\customers.csv`` would be treated as
one long file name when the app runs on Linux.
"""

from __future__ import annotations

import os
import re
from datetime import UTC, date, datetime
from typing import Optional

from app.utils.constants import UploadConstants

# Matches both Windows "\" and POSIX "/" separators.
_SEPARATOR_RE = re.compile(r"[/\\]")


def extract_file_name(value: Optional[str]) -> str:
    """Return the trailing file name from a path, ignoring the folders.

    Accepts Windows and POSIX separators regardless of the host OS, so a stored
    ``2026-09-28\\customers.csv`` always yields ``customers.csv``.

    >>> extract_file_name(r"2026-09-28\\customers.csv")
    'customers.csv'
    >>> extract_file_name("/var/data/2026-09-28/customers.csv")
    'customers.csv'
    """
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    parts = [part for part in _SEPARATOR_RE.split(text) if part]
    return parts[-1] if parts else ""


# A Windows drive prefix such as "E:" - such bases are stored with backslashes
# so they match the paths already held in calling_batches.
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _join_separator_for(base: str) -> str:
    """Pick the separator that matches the style of ``base``.

    Windows bases (drive letter, or one that already uses backslashes) are
    joined with backslashes so the result matches the paths already stored in
    ``calling_batches``. Anything else that uses forward slashes is left on
    forward slashes, which are valid on both Windows and POSIX. Anything with
    no separator at all uses the host separator.
    """
    if UploadConstants.SOURCE_FILE_SEPARATOR in base or _WINDOWS_DRIVE_RE.match(base):
        return UploadConstants.SOURCE_FILE_SEPARATOR
    if "/" in base:
        return "/"
    return os.sep


def _normalize_base(base: str) -> str:
    """Trim a base directory and make its separators internally consistent.

    ``E:/Customer-data`` becomes ``E:\\Customer-data`` so the joined path does
    not mix ``/`` and ``\\``; ``/var/data`` is left on forward slashes.
    """
    cleaned = base.strip().rstrip("/\\").strip()
    if not cleaned:
        return ""
    if UploadConstants.SOURCE_FILE_SEPARATOR in cleaned or _WINDOWS_DRIVE_RE.match(cleaned):
        return cleaned.replace("/", UploadConstants.SOURCE_FILE_SEPARATOR)
    return cleaned.replace("\\", "/")


def build_source_file(
    file_name: Optional[str],
    *,
    batch_id: int,
    base_dir: Optional[str] = None,
    when: Optional[datetime | date] = None,
) -> str:
    """Build the ``source_file`` value stored on a calling batch.

    Store each source under ``<base_dir>/<date>/<batch_id>/<file_name>`` so
    separate batches can retain a file with the same name.

    Only the file name of ``file_name`` is used, so any folder a client sent is
    discarded and the stored value is normalised to one consistent shape. The
    separator style follows ``base_dir`` so Windows and POSIX bases both stay
    readable. The date defaults to today in UTC.
    """
    name = extract_file_name(file_name) or UploadConstants.DEFAULT_FILE_NAME
    day = when or datetime.now(UTC)
    if isinstance(day, datetime):
        day = day.date()
    date_part = day.strftime(UploadConstants.SOURCE_FILE_DATE_FORMAT)

    base = _normalize_base(base_dir or "")
    separator = _join_separator_for(base)
    parts = [date_part, str(batch_id), name]
    if base:
        parts.insert(0, base)
    return separator.join(parts)

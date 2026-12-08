"""Đọc object ``ifc-files`` trong test: Storage lưu gzip (``database/storage_codec.py``)."""

from typing import Any

from database.storage_codec import decode_object


def stored_ifc(bucket: Any, path: str) -> bytes:
    """Nội dung IFC gốc của object ``path`` trong bucket ``ifc-files`` (``client.storage.from_``)."""
    return decode_object("ifc-files", bucket.download(path))

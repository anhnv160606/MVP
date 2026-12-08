"""Nén gzip trong suốt cho object IFC trên Storage (§4.4).

Gói Supabase Free giới hạn mỗi object 50 MB; IFC là văn bản STEP nên nén gzip ~4 lần. Object trong
bucket nén được ghi dạng gzip (``mtime=0`` → byte tất định) nhưng **giữ nguyên đường dẫn** ``.ifc``.
SHA-256, ``size_bytes`` trong ``project_files`` và ``model_revision`` luôn tính trên nội dung gốc.

Đọc: object bắt đầu bằng magic gzip thì giải nén, không thì trả nguyên (object cũ chưa nén vẫn đọc
được; tệp STEP luôn bắt đầu bằng ``ISO-10303-21`` nên không nhầm).
"""

from __future__ import annotations

import gzip

GZIP_MAGIC = b"\x1f\x8b"
COMPRESSED_BUCKETS = frozenset({"ifc-files"})
COMPRESS_LEVEL = 6


def is_compressed_bucket(bucket: str) -> bool:
    return bucket in COMPRESSED_BUCKETS


def encode_object(bucket: str, data: bytes) -> bytes:
    """Byte ghi lên Storage cho ``data`` gốc."""
    if not is_compressed_bucket(bucket):
        return data
    return gzip.compress(data, compresslevel=COMPRESS_LEVEL, mtime=0)


def decode_object(bucket: str, stored: bytes) -> bytes:
    """Nội dung gốc từ byte đọc về từ Storage."""
    if is_compressed_bucket(bucket) and stored[:2] == GZIP_MAGIC:
        return gzip.decompress(stored)
    return stored

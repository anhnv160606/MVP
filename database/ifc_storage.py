"""Đọc/ghi IFC trên Storage; nén gzip trong suốt qua ``database.storage_codec``."""

from pathlib import Path

from database.storage_codec import decode_object, encode_object
from supabase import Client


def upload_ifc(
    client: Client,
    bucket: str,
    object_path: str,
    local_path: Path,
) -> None:
    client.storage.from_(bucket).upload(
        object_path,
        encode_object(bucket, local_path.read_bytes()),
        {"content-type": "application/octet-stream", "upsert": "false"},
    )


def download_ifc(
    client: Client,
    bucket: str,
    object_path: str,
    local_path: Path,
) -> None:
    content = decode_object(bucket, client.storage.from_(bucket).download(object_path))

    local_path.parent.mkdir(parents=True, exist_ok=True)
    local_path.write_bytes(content)

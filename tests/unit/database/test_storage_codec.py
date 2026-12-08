"""Nén gzip trong suốt cho bucket ``ifc-files`` (``database/storage_codec.py``). Không mạng."""

import gzip
import hashlib

import pytest

from database.artifact_store import ArtifactStore
from database.errors import VersionConflict
from database.ifc_storage import download_ifc, upload_ifc
from database.storage_codec import GZIP_MAGIC, decode_object, encode_object
from tests.fakes.fake_supabase import FakeSupabase

IFC = (
    b"ISO-10303-21;\nHEADER;\n"
    + b"#1=IFCWALL('x',$,$,$,$,$,$,$,$);\n" * 2000
    + b"END-ISO-10303-21;\n"
)


def test_ifc_bucket_is_compressed_and_deterministic():
    first = encode_object("ifc-files", IFC)
    assert first[:2] == GZIP_MAGIC
    assert len(first) < len(IFC) // 4
    assert encode_object("ifc-files", IFC) == first  # mtime=0 → byte tất định
    assert decode_object("ifc-files", first) == IFC


def test_other_buckets_are_untouched():
    csv = b"a,b\n1,2\n"
    assert encode_object("artifacts", csv) == csv
    # Không giải nén object của bucket khác, kể cả khi trông như gzip.
    zipped = gzip.compress(csv)
    assert decode_object("artifacts", zipped) == zipped


def test_legacy_uncompressed_object_is_read_as_is():
    assert decode_object("ifc-files", IFC) == IFC


def test_artifact_store_stores_gzip_and_reports_raw_sha():
    client = FakeSupabase()
    result = ArtifactStore(client).upload("ifc-files", "p/architecture/f.ifc", IFC)
    stored = client.storage.buckets["ifc-files"]["p/architecture/f.ifc"]
    assert stored[:2] == GZIP_MAGIC
    assert result.sha256 == hashlib.sha256(IFC).hexdigest()
    assert result.size_bytes == len(IFC)
    assert result.status == "uploaded"


def test_artifact_store_rerun_is_idempotent_and_conflicts_on_other_content():
    client = FakeSupabase()
    store = ArtifactStore(client)
    store.upload("ifc-files", "p/layers/x.ifc", IFC)
    assert store.upload("ifc-files", "p/layers/x.ifc", IFC).status == "already_exists"
    with pytest.raises(VersionConflict):
        store.upload("ifc-files", "p/layers/x.ifc", IFC + b"\n")


def test_rerun_over_legacy_uncompressed_object_is_idempotent():
    client = FakeSupabase()
    client.storage.buckets["ifc-files"]["p/old.ifc"] = IFC
    assert ArtifactStore(client).upload("ifc-files", "p/old.ifc", IFC).status == "already_exists"


def test_upload_and_download_ifc_roundtrip(tmp_path):
    client = FakeSupabase()
    source = tmp_path / "in.ifc"
    source.write_bytes(IFC)
    upload_ifc(client, "ifc-files", "p/a.ifc", source)
    assert client.storage.buckets["ifc-files"]["p/a.ifc"][:2] == GZIP_MAGIC
    target = tmp_path / "cache" / "out.ifc"
    download_ifc(client, "ifc-files", "p/a.ifc", target)
    assert target.read_bytes() == IFC

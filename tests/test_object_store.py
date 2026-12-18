"""Offline contract checks. The boto3 client has no signing credentials or outbound requests."""

from contextlib import closing
from io import BytesIO
import sqlite3

import pytest

from src.health_monitor import backup_sqlite_db
from src.object_store import restore_object
from src.snapshots import Manifest, Rejected, digest, manifest_path

boto3 = pytest.importorskip("boto3")
from botocore import UNSIGNED  # noqa: E402
from botocore.config import Config  # noqa: E402
from botocore.response import StreamingBody  # noqa: E402
from botocore.stub import Stubber  # noqa: E402


@pytest.fixture
def storage(tmp_path, monkeypatch):
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "no-config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "no-credentials"))
    with closing(sqlite3.connect(tmp_path / "db")) as db:
        db.executescript("CREATE TABLE items(id INTEGER PRIMARY KEY); INSERT INTO items VALUES (42);")
    path = backup_sqlite_db(tmp_path / "db", tmp_path / "snapshots")
    client = boto3.client(
        "s3",
        region_name="ru-central1",
        endpoint_url="https://storage.example.invalid",
        config=Config(signature_version=UNSIGNED),
    )
    with closing(client), Stubber(client) as stub:
        yield client, stub, path
        stub.assert_no_pending_responses()


@pytest.mark.parametrize("result", ["ok", "short", "wrong-bytes", "different-version", "no-version"])
def test_get_object(storage, tmp_path, result):
    client, stub, path = storage
    data = path.read_bytes()
    if result == "short":
        data = data[:-10]
    if result == "wrong-bytes":
        data = b"!" + data[1:]
    body = BytesIO(data)
    request = {"Bucket": "demo-bucket", "Key": "orders/" + path.name}
    response = {"ContentLength": len(data), "Body": StreamingBody(body, len(data))}
    version = None if result == "no-version" else "v17"
    if version:
        request["VersionId"] = version
        response["VersionId"] = "v14" if result == "different-version" else version
    stub.add_response("get_object", response, request)
    target = tmp_path / "restored.db"

    def run():
        return restore_object(
            client,
            bucket=request["Bucket"],
            key=request["Key"],
            manifest=Manifest.load(manifest_path(path)),
            version=version,
            out=target,
        )

    if result in ("ok", "no-version"):
        assert digest(run()) == digest(path)
    else:
        with pytest.raises(Rejected):
            run()
        assert not target.exists()
    assert body.closed


def test_existing_destination_rejected_before_s3_call(storage):
    client, _, path = storage
    with pytest.raises(FileExistsError):
        restore_object(client, bucket="demo", key=path.name, manifest=Manifest.load(manifest_path(path)), out=path)

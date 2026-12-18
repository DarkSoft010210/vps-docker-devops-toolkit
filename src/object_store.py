"""Retrieve a previously stored snapshot via an injected, S3-compatible client."""

from contextlib import closing
from pathlib import Path

from .snapshots import Manifest, Rejected, require_new, restore_stream


def restore_object(client, *, bucket: str, key: str, manifest: Manifest, out: Path, version: str | None = None) -> Path:
    """Only GET the requested object. The caller supplies a trusted local manifest."""
    if not bucket.strip() or key.rsplit("/", 1)[-1] != manifest.filename:
        raise Rejected("manifest", "An object matching the manifest is required")
    require_new(out)
    request = {"Bucket": bucket, "Key": key}
    if version is not None:
        if not version.strip():
            raise ValueError("An object version must be nonempty")
        request["VersionId"] = version
    response = client.get_object(**request)
    with closing(response["Body"]) as body:
        if version is not None and response.get("VersionId") != version:
            raise Rejected("version", "The requested object version was not returned")
        if response["ContentLength"] != manifest.size:
            raise Rejected("size", "Object length differs from manifest")
        return restore_stream(body, manifest, out)

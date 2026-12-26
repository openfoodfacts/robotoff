"""Helpers to interact with the Scaleway Object Storage (S3-compatible).

Credentials are read from `settings.SCALEWAY_ACCESS_KEY` and
`settings.SCALEWAY_SECRET_KEY`, and the storage endpoint is derived from
`settings.SCALEWAY_REGION`.
"""

import io
from collections.abc import Iterable
from pathlib import Path

import orjson
from minio import Minio

from robotoff import settings


def get_minio_client() -> Minio:
    """Return a MinIO client configured for the Scaleway S3 endpoint."""
    if not settings.SCALEWAY_ACCESS_KEY or not settings.SCALEWAY_SECRET_KEY:
        raise ValueError(
            "SCALEWAY_ACCESS_KEY and SCALEWAY_SECRET_KEY envvars are required "
            "to access Scaleway Object Storage"
        )
    print(
        f"access_key: '{settings.SCALEWAY_ACCESS_KEY}', secret_key: '{settings.SCALEWAY_SECRET_KEY}'"
    )
    return Minio(
        settings.SCALEWAY_S3_ENDPOINT,
        access_key=settings.SCALEWAY_ACCESS_KEY,
        secret_key=settings.SCALEWAY_SECRET_KEY,
        secure=True,
        region="fr-par",
    )


def upload_file_to_scaleway(local_path: str | Path, object_name: str) -> str:
    """Upload a local file to the Scaleway batch bucket.

    The returned URL is the public-style URL expected by the Scaleway batch API
    for `input_file_id`. The batch bucket must therefore grant read access to
    the objects, but public *listing* of the bucket should stay disabled so
    batch manifests (lists of queued images) cannot be enumerated. The image
    URLs embedded in the manifests are already-public Open Food Facts product
    images.

    :param local_path: path to the local file to upload
    :param object_name: name of the object in the bucket
    :return: the public URL of the uploaded object
    """
    bucket = settings.SCALEWAY_BATCH_BUCKET
    if not bucket:
        raise ValueError("SCALEWAY_BATCH_BUCKET envvar is required")

    client = get_minio_client()
    print(f"bucket: {bucket}, object_name: {object_name}")
    client.fput_object(bucket, object_name, str(local_path))
    return f"https://{bucket}.s3.{settings.SCALEWAY_REGION}.scw.cloud/{object_name}"


def download_file_from_scaleway(object_name: str) -> io.BytesIO:
    """Download an object from the Scaleway batch bucket.

    :param object_name: name of the object in the bucket
    :return: the object content as a `BytesIO`
    """
    bucket = settings.SCALEWAY_BATCH_BUCKET
    if not bucket:
        raise ValueError("SCALEWAY_BATCH_BUCKET envvar is required")

    client = get_minio_client()
    response = client.get_object(bucket, object_name)
    try:
        return io.BytesIO(response.read())
    finally:
        response.close()


def jsonl_iter_from_scaleway(object_name: str) -> Iterable[str]:
    bucket = settings.SCALEWAY_BATCH_BUCKET
    if not bucket:
        raise ValueError("SCALEWAY_BATCH_BUCKET envvar is required")

    client = get_minio_client()
    response = client.get_object(bucket, object_name)

    try:
        for line in response:
            yield orjson.loads(line)
    finally:
        response.close()

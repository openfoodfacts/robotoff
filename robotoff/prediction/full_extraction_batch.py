"""Submit batch full ingredient extraction jobs to the Scaleway Generative API.

This mirrors the interactive `robotoff/prediction/full_extraction.py:extract()`
but for a batch of `ImageModel`s, using the OpenAI-compatible batch endpoint:
one JSONL input file is uploaded to Scaleway Object Storage and submitted via
`client.batches.create`.
"""

import datetime
import enum
import functools
import json
import tempfile
import uuid
from collections.abc import Iterable
from pathlib import Path
from typing import Literal, cast

import orjson
from openai import OpenAI

from robotoff import models, settings
from robotoff.models import BatchJob, BatchJobItem, ImageModel, batch_insert
from robotoff.prediction.full_extraction import FoodProductInfoExtractionResponseModel
from robotoff.utils import get_logger
from robotoff.utils.scaleway_object_storage import upload_file_to_scaleway

logger = get_logger(__name__)

BATCH_ENDPOINT: Literal["/v1/chat/completions"] = "/v1/chat/completions"
DEFAULT_INSTRUCTIONS = (
    "Extract all relevant information from this product packaging photo."
)


class BatchJobStatus(enum.StrEnum):
    pending = "pending"
    validating = "validating"
    in_progress = "in_progress"
    completed = "completed"
    failed = "failed"
    cancelling = "cancelling"
    cancelled = "cancelled"
    expired = "expired"


class BatchJobType(enum.StrEnum):
    full_extraction = "full_extraction"


@functools.lru_cache(maxsize=1)
def _build_system_prompt() -> str:
    """Build the system prompt embedding the output JSON schema, mirroring the
    `native_prompted` output mode of `full_extraction.py`."""
    base_output_type = FoodProductInfoExtractionResponseModel
    return (
        "The response must be formatted as JSON, and follow this JSON schema:\n"
        f"{json.dumps(base_output_type.model_json_schema())}"
    )


@functools.lru_cache(maxsize=1)
def _build_response_format() -> dict:
    """Build the `response_format` json_schema config from the output model."""
    base_output_type = FoodProductInfoExtractionResponseModel
    return {
        "type": "json_schema",
        "json_schema": {
            "name": base_output_type.__name__,
            "schema": base_output_type.model_json_schema(),
            "strict": True,
        },
    }


def build_ingredient_extraction_request(
    image: ImageModel, model: str, custom_id: str
) -> dict:
    """Build one JSONL request object for the given image."""
    user_content = [
        {"type": "text", "text": DEFAULT_INSTRUCTIONS},
        {"type": "image_url", "image_url": {"url": image.get_image_url()}},
    ]
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": _build_system_prompt()},
            {"role": "user", "content": user_content},
        ],
        "response_format": _build_response_format(),
    }
    return {
        "custom_id": custom_id,
        "method": "POST",
        "url": BATCH_ENDPOINT,
        "body": body,
    }


def write_jsonl(requests: Iterable[dict], path: str | Path) -> None:
    """Write request objects to a JSONL file, one per line."""
    with open(path, "w") as file:
        for request in requests:
            file.write(orjson.dumps(request).decode() + "\n")


def _update_job(
    batch_job: BatchJob,
    *,
    status: BatchJobStatus,
    scaleway_batch_id: str | None = None,
    input_file_url: str | None = None,
) -> None:
    with models.db.atomic():
        batch_job.status = status.value
        batch_job.updated_at = datetime.datetime.utcnow()
        if scaleway_batch_id is not None:
            batch_job.scaleway_batch_id = scaleway_batch_id
        if input_file_url is not None:
            batch_job.input_file_url = input_file_url
        batch_job.save()


def create_full_extraction_batch(
    images: list[ImageModel],
    *,
    model: str = settings.LLM_PRODUCT_EXTRACTION_MODEL,
) -> BatchJob:
    """Submit a batch ingredient extraction job for the given images.

    :param images: the images to extract ingredient lists from
    :param model: the LLM model to use
    :return: the created `BatchJob`
    :raises ValueError: if no valid image is provided
    """
    # Deduplicate on image id, and skip unsaved and deleted images.
    unique_images = {
        image.id: image
        for image in images
        if image.id is not None and not image.deleted
    }
    if not unique_images:
        raise ValueError("no valid image provided")

    requests = (
        build_ingredient_extraction_request(image, model, str(image.id))
        for image in unique_images.values()
    )
    object_name = f"{settings.SCALEWAY_BATCH_BUCKET_PREFIX}/{uuid.uuid4()}.jsonl"

    # Create the job and its items first, so that any later failure can be
    # recorded in the DB (audit trail) instead of leaving no trace.
    with models.db.atomic():
        batch_job = BatchJob.create(
            status=BatchJobStatus.pending.value,
            model_name=model,
            type=BatchJobType.full_extraction.value,
        )
        batch_insert(
            BatchJobItem,
            (
                {
                    "batch_job": batch_job.id,
                    "image": image.id,
                    "custom_id": str(image.id),
                    "status": BatchJobStatus.pending.value,
                }
                for image in unique_images.values()
            ),
        )

    with tempfile.TemporaryDirectory() as tmp_dir:
        local_path = Path(tmp_dir) / Path(object_name).name
        write_jsonl(requests, local_path)
        try:
            input_file_url = upload_file_to_scaleway(local_path, object_name)
        except Exception:
            _update_job(batch_job, status=BatchJobStatus.failed)
            logger.exception("failed to upload batch input file to object storage")
            raise

    _update_job(
        batch_job,
        status=BatchJobStatus.pending,
        input_file_url=input_file_url,
    )

    try:
        client = OpenAI(
            api_key=settings.OPENAI_API_KEY,
            base_url=settings.SCALEWAY_BATCH_API_BASE_URL,
        )
        batch = client.batches.create(
            input_file_id=input_file_url,
            endpoint=BATCH_ENDPOINT,
            completion_window=cast(
                Literal["24h"], settings.SCALEWAY_BATCH_COMPLETION_WINDOW
            ),
        )
    except Exception:
        _update_job(batch_job, status=BatchJobStatus.failed)
        logger.exception("failed to submit batch job to the Scaleway API")
        raise

    _update_job(
        batch_job,
        status=BatchJobStatus.validating,
        scaleway_batch_id=batch.id,
        input_file_url=input_file_url,
    )
    return batch_job

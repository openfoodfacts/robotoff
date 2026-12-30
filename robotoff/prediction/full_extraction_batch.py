"""Submit batch jobs for product info extraction to the Scaleway Generative API.

This mirrors the interactive `robotoff/prediction/full_extraction.py:extract()`
but for a batch of `ImageModel`s, using the OpenAI-compatible batch endpoint:
one JSONL input file is uploaded to Scaleway Object Storage and submitted via
`client.batches.create`.
"""

import enum
import functools
import json
import tempfile
import typing
import uuid
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlsplit

import orjson
from openai import OpenAI
from openai.types.chat import ChatCompletion
from openfoodfacts.types import JSONType
from pydantic import BaseModel

from robotoff import models, settings
from robotoff.insights.importer import import_insights
from robotoff.models import BatchJob, BatchJobItem, ImageModel, batch_insert
from robotoff.prediction.full_extraction import (
    LLM_SCHEMA_VERSION,
    FoodProductInfoExtractionResponseModel,
)
from robotoff.types import Prediction, PredictionType, ServerType
from robotoff.utils import dump_jsonl, get_logger, utcnow
from robotoff.utils.scaleway_object_storage import (
    download_file_from_scaleway,
    upload_file_to_scaleway,
)

logger = get_logger(__name__)

BATCH_ENDPOINT: Literal["/v1/chat/completions"] = "/v1/chat/completions"
DEFAULT_INSTRUCTIONS = (
    "Extract all relevant information from this product packaging photo."
)


class BatchJobStatus(enum.StrEnum):
    pending = enum.auto()
    validating = enum.auto()
    in_progress = enum.auto()
    completed = enum.auto()
    failed = enum.auto()
    cancelling = enum.auto()
    cancelled = enum.auto()
    expired = enum.auto()


class BatchJobType(enum.StrEnum):
    full_extraction = "full_extraction"


def _get_openai_client() -> OpenAI:
    return OpenAI(
        api_key=settings.OPENAI_API_KEY,
        base_url=settings.SCALEWAY_BATCH_API_BASE_URL,
    )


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
def _build_response_format() -> JSONType:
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
    image_url: str, model: str, custom_id: str
) -> JSONType:
    """Build one JSONL request object for the given image."""
    user_content = [
        {"type": "text", "text": DEFAULT_INSTRUCTIONS},
        {"type": "image_url", "image_url": {"url": image_url}},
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


def _update_job(
    batch_job: BatchJob,
    *,
    status: BatchJobStatus,
    scaleway_batch_id: str | None = None,
    input_file_url: str | None = None,
) -> None:
    batch_job.status = status.value  # type: ignore
    batch_job.updated_at = utcnow()  # type: ignore
    if scaleway_batch_id is not None:
        batch_job.scaleway_batch_id = scaleway_batch_id  # type: ignore
    if input_file_url is not None:
        batch_job.input_file_url = input_file_url  # type: ignore
    batch_job.save()


def create_full_extraction_batch(
    images: list[ImageModel],
    *,
    model: str = settings.LLM_PRODUCT_EXTRACTION_MODEL,
) -> BatchJob:
    """Submit a batch full extraction job for the given images.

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
        build_ingredient_extraction_request(
            # We use AWS S3 image to avoid overloading the image server
            image.get_aws_image_url(),
            model,
            str(image.id),
        )
        for image in unique_images.values()
    )
    object_name = f"{settings.SCALEWAY_BATCH_BUCKET_PREFIX}/{uuid.uuid4()}.jsonl"

    # Create the job and its items first, so that any later failure can be
    # recorded in the DB (audit trail) instead of leaving no trace.
    with models.db.atomic():
        batch_job = BatchJob.create(
            status=BatchJobStatus.pending.value,
            model_name=f"{model}:{LLM_SCHEMA_VERSION}",
            type=BatchJobType.full_extraction.value,
        )
        batch_insert(
            BatchJobItem,
            (
                {
                    "batch_job": batch_job.id,
                    "image_id": image.id,
                    "status": BatchJobStatus.pending.value,
                }
                for image in unique_images.values()
            ),
        )

    with tempfile.TemporaryDirectory() as tmp_dir:
        local_path = Path(tmp_dir) / Path(object_name).name
        dump_jsonl(local_path, requests)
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
        client = _get_openai_client()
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


def _build_output_object_name(input_file_url: str) -> str:
    """Derive the Scaleway output object name from the input file URL.

    Scaleway writes results to the same bucket as `{filename}_output.jsonl`.
    """
    parts = urlsplit(input_file_url)
    if parts.scheme != "https" or not parts.hostname or not parts.path:
        raise ValueError(f"malformed input file URL: {input_file_url!r}")
    object_name = parts.path.lstrip("/")
    if not object_name.endswith(".jsonl"):
        raise ValueError(f"malformed input file URL: {input_file_url!r}")
    return f"{object_name[: -len('.jsonl')]}_output.jsonl"


_REMOTE_TO_LOCAL_STATUS = {
    "validating": BatchJobStatus.validating,
    "in_progress": BatchJobStatus.in_progress,
    "finalizing": BatchJobStatus.in_progress,
    "completed": BatchJobStatus.completed,
    "failed": BatchJobStatus.failed,
    "cancelling": BatchJobStatus.cancelling,
    "cancelled": BatchJobStatus.cancelled,
    "expired": BatchJobStatus.expired,
}


def _map_remote_status(status: str) -> BatchJobStatus:
    """Map a remote (OpenAI/Scaleway) batch status to a local `BatchJobStatus`."""
    try:
        return _REMOTE_TO_LOCAL_STATUS[status]
    except KeyError:
        raise ValueError(f"unknown remote batch status: {repr(status)}") from None


def _update_item(
    batch_job_item: BatchJobItem,
    *,
    status: BatchJobStatus,
    result: JSONType | None = None,
    fail_reason: str | None = None,
) -> None:
    """Update a `BatchJobItem` status (and optional result).

    Must be called inside `models.db.atomic()`: callers batch all item updates
    of a job within a single transaction.
    """
    batch_job_item.status = status.value  # type: ignore
    if result is not None:
        batch_job_item.result = result  # type: ignore
    if fail_reason is not None:
        batch_job_item.fail_reason = fail_reason  # type: ignore
    batch_job_item.save()


def _validate_output_body(body: Any) -> JSONType | None:
    """Validate a single output line's `response.body` against the extraction
    response model, returning the validated dump or None on error."""
    base_model = FoodProductInfoExtractionResponseModel
    try:
        if isinstance(body, str):
            validated = base_model.model_validate_json(body)
        else:
            validated = base_model.model_validate(body)
    except Exception:
        logger.exception("failed to validate batch output body")
        return None
    return validated.model_dump()


class ScalewayBatchSingleResponse(BaseModel):
    request_id: uuid.UUID
    status_code: int
    body: ChatCompletion


class ScalewayBatchResponse(BaseModel):
    id: uuid.UUID
    custom_id: str
    response: ScalewayBatchSingleResponse


def _collect_results(batch_job: BatchJob) -> list[BatchJobItem]:
    """Download the output file of a `completed` batch job and collect results.

    Only still-pending items are resolved, each in isolation so a failure
    parsing one line does not prevent the others from being processed. Items
    without a matching output line are marked `failed` so a `completed` job
    never stays in the poll set forever.

    :param batch_job: The batch job to collect results from.
    :return: The list of completed task items.
    """
    if not batch_job.input_file_url:
        logger.warning("batch job %s has no input file URL", batch_job.id)
        return []

    pending_items: list[BatchJobItem] = list(
        BatchJobItem.select(BatchJobItem, ImageModel)
        .join(ImageModel)
        .where(
            BatchJobItem.batch_job == batch_job.id,
            BatchJobItem.status == BatchJobStatus.pending.value,
        )
        .iterator()
    )
    if not pending_items:
        return []

    object_name = _build_output_object_name(typing.cast(str, batch_job.input_file_url))
    try:
        output = download_file_from_scaleway(object_name)
    except Exception:
        logger.exception(
            "failed to download batch output %s for job %s", object_name, batch_job.id
        )
        return []

    # We use the image ID as Scaleway custom ID
    # The ID only has to be unique within a batch job
    pending_custom_ids = {str(item.image_id) for item in pending_items}
    lines_by_custom_id: dict[str, dict] = {}
    completed_items = []
    for raw_line in output:
        line_str = raw_line.decode("utf-8").strip()
        if not line_str:
            continue
        try:
            line = orjson.loads(line_str)
        except Exception:
            logger.exception("failed to parse output line for job %s", batch_job.id)
            continue
        custom_id = line.get("custom_id")
        if custom_id is not None and str(custom_id) in pending_custom_ids:
            lines_by_custom_id[str(custom_id)] = line

    with models.db.atomic():
        for item in pending_items:
            item_custom_id = str(item.image_id)
            line = lines_by_custom_id.get(item_custom_id)
            if line is None:
                logger.info(
                    "marking item %s of job %s failed (no output line)",
                    item_custom_id,
                    batch_job.id,
                )
                _update_item(
                    item, status=BatchJobStatus.failed, fail_reason="no_successful_line"
                )
                continue
            try:
                scaleway_batch_response = ScalewayBatchResponse.model_validate(line)
            except Exception:
                logger.exception(
                    "marking item %s of job %s failed (invalid output)",
                    item_custom_id,
                    batch_job.id,
                )
                _update_item(
                    item,
                    status=BatchJobStatus.failed,
                    fail_reason="invalid_scaleway_schema",
                )
                continue
            choice = scaleway_batch_response.response.body.choices[0]
            if choice.finish_reason == "length":
                logger.info(
                    "marking item %s of job %s failed (finish_reason=length)",
                    item_custom_id,
                    batch_job.id,
                )
                _update_item(
                    item, status=BatchJobStatus.failed, fail_reason="max_length"
                )
                continue
            result = _validate_output_body(choice.message.content)
            logger.info(
                "collecting result for item %s of job %s", item_custom_id, batch_job.id
            )
            success = result is not None
            status = BatchJobStatus.completed if success else BatchJobStatus.failed
            fail_reason = None if success else "invalid_output_schema"
            _update_item(
                item,
                status=status,
                fail_reason=fail_reason,
                result=result,
            )
            if success:
                completed_items.append(item)

    return completed_items


def _fail_pending_items(batch_job: BatchJob) -> None:
    """Mark all still-pending items of a terminally-failed job as `failed`."""
    with models.db.atomic():
        items = (
            BatchJobItem.select()
            .where(
                BatchJobItem.batch_job == batch_job.id,
                BatchJobItem.status == BatchJobStatus.pending.value,
            )
            .iterator()
        )
        for item in items:
            _update_item(item, status=BatchJobStatus.failed)


def generate_insights_from_batch_job_items(
    batch_job_items: list[BatchJobItem], model_name: str
) -> None:
    for batch_job_item in batch_job_items:
        ingredient_prediction_data = (
            FoodProductInfoExtractionResponseModel.model_validate(batch_job_item.result)
        )
        image = typing.cast(ImageModel, batch_job_item.image)
        predictions = []
        server_type = ServerType[typing.cast(str, image.server_type)]
        for ingredient_list in ingredient_prediction_data.ingredients:
            if ingredient_list.not_fully_readable or not ingredient_list.ingredients:
                continue
            lang = ingredient_list.language.lower()
            prediction_data = {
                "lang": {"lang": lang},
                "text": ingredient_list.ingredients,
                "comment": ingredient_prediction_data.comment,
            }
            prediction = Prediction(
                barcode=typing.cast(str, image.barcode),
                type=PredictionType.ingredient_detection,
                # We save the language code in the value_tag field
                value_tag=lang,
                value=None,
                automatic_processing=False,
                predictor="llm",
                predictor_version=model_name,
                data=prediction_data,
                confidence=None,
                server_type=server_type,
                source_image=typing.cast(str, image.source_image),
            )
            predictions.append(prediction)

        imported = import_insights(predictions, server_type=server_type)
        logger.info(imported)


def _update_single_job(batch_job: BatchJob) -> tuple[bool, list[BatchJobItem]]:
    """Query the remote status of one batch job and apply the transition.

    :return: True if the job status changed, False otherwise.
    """
    completed_items: list[BatchJobItem] = []
    if not batch_job.scaleway_batch_id:
        return False, completed_items

    client = _get_openai_client()
    batch = client.batches.retrieve(str(batch_job.scaleway_batch_id))
    remote_status = _map_remote_status(batch.status)

    if remote_status.value == batch_job.status:
        # Result collection is retryable: even if the job is already marked
        # completed, still-pending items may be collected on a later run.
        if remote_status is BatchJobStatus.completed:
            completed_items = _collect_results(batch_job)
        return False, completed_items

    logger.info(
        "batch job %s transitioning %s -> %s",
        batch_job.id,
        batch_job.status,
        remote_status.value,
    )
    if remote_status in (
        BatchJobStatus.completed,
        BatchJobStatus.failed,
        BatchJobStatus.cancelled,
        BatchJobStatus.expired,
    ):
        _update_job(batch_job, status=remote_status)
        if remote_status is BatchJobStatus.completed:
            completed_items = _collect_results(batch_job)
        else:
            _fail_pending_items(batch_job)
        return True, completed_items

    # In-flight transition (validating/in_progress/cancelling): just mirror it.
    _update_job(batch_job, status=remote_status)
    return True, completed_items


def update_batch_job_statuses() -> int:
    """Poll all in-flight full-extraction batch jobs and collect results.

    :return: the number of jobs whose status changed.
    """
    active_statuses = [
        BatchJobStatus.pending.value,
        BatchJobStatus.validating.value,
        BatchJobStatus.in_progress.value,
        BatchJobStatus.cancelling.value,
    ]

    jobs = typing.cast(
        BatchJob,
        BatchJob.select()
        .where(
            (BatchJob.type == BatchJobType.full_extraction.value)
            & (BatchJob.scaleway_batch_id.is_null(False))
            & (BatchJob.status.in_(active_statuses))
        )
        .iterator(),
    )

    updated = 0
    for batch_job in jobs:
        completed_items: list[BatchJobItem] = []
        try:
            updated_status, completed_items = _update_single_job(batch_job)
            if updated_status:
                updated += 1
        except Exception:
            # One bad job (network, parse, ...) must not abort the whole poll.
            logger.exception("failed to poll batch job %s", batch_job.id)
        if completed_items:
            try:
                generate_insights_from_batch_job_items(
                    completed_items, batch_job.model_name
                )
            except Exception:
                logger.exception("error during insight import from LLM batch items")
    return updated

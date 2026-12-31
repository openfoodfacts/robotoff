import io
import json

import pytest

from robotoff.models import BatchJob, BatchJobItem
from robotoff.prediction.full_extraction_batch import (
    BATCH_ENDPOINT,
    BatchJobStatus,
    BatchJobType,
    create_full_extraction_batch,
    update_batch_job_statuses,
)
from tests.integration.models_utils import ImageModelFactory, clean_db


@pytest.fixture(autouse=True)
def _set_up_and_tear_down(peewee_db):
    with peewee_db:
        # clean db
        clean_db()
        # Run the test case.
        yield
        clean_db()


_SCALEWAY_BATCH_ID = "74b27e34-bba0-4c68-9bba-0ae2f383f28e"


def _completion_body(content, *, finish_reason="stop"):
    """Return a valid `ChatCompletion` body with the given message content."""
    return {
        "id": "chatcmpl-abc123",
        "object": "chat.completion",
        "created": 1700000000,
        "model": "test-model",
        "choices": [
            {
                "finish_reason": finish_reason,
                "index": 0,
                "message": {"role": "assistant", "content": content},
            }
        ],
    }


def _output_line(image_id, body, *, status_code=200):
    """Return a full Scaleway batch output line for an `ImageModel`."""
    return json.dumps(
        {
            "id": "9f1a9b0a-3c4d-4e5f-8a9b-0c1d2e3f4a5b",
            "custom_id": str(image_id),
            "response": {
                "request_id": "3e8fe11d-ec2b-4f3f-9e9c-1a2b3c4d5e6f",
                "status_code": status_code,
                "body": body,
            },
        }
    )


def _mock_storage_and_api(mocker):
    input_file_url = (
        "https://bucket.s3.fr-par.scw.cloud/batch/full_extraction/input.jsonl"
    )
    mocker.patch(
        "robotoff.prediction.full_extraction_batch.upload_file_to_scaleway",
        return_value=input_file_url,
    )
    fake_batch = mocker.Mock()
    fake_batch.id = _SCALEWAY_BATCH_ID
    fake_client = mocker.Mock()
    fake_client.batches.create.return_value = fake_batch
    mocker.patch(
        "robotoff.prediction.full_extraction_batch.OpenAI",
        return_value=fake_client,
    )
    return input_file_url, fake_client


def test_create_full_extraction_batch(peewee_db, mocker):
    with peewee_db:
        image1 = ImageModelFactory()
        image2 = ImageModelFactory()
        deleted = ImageModelFactory(deleted=True)

        input_file_url, fake_client = _mock_storage_and_api(mocker)

        job = create_full_extraction_batch([image1, deleted, image2])

        assert job.status == BatchJobStatus.validating.value
        assert job.model_name == "deepseek-v4.1-flash-1214:1.0"
        assert job.type == BatchJobType.full_extraction.value
        assert str(job.scaleway_batch_id) == _SCALEWAY_BATCH_ID
        assert job.input_file_url == input_file_url

        fake_client.batches.create.assert_called_once()
        kwargs = fake_client.batches.create.call_args.kwargs
        assert kwargs["input_file_id"] == input_file_url
        assert kwargs["endpoint"] == BATCH_ENDPOINT
        assert kwargs["completion_window"] == "24h"

        db_job = BatchJob.get_by_id(job.id)
        assert db_job.status == BatchJobStatus.validating.value
        assert str(db_job.scaleway_batch_id) == _SCALEWAY_BATCH_ID

        items = list(
            BatchJobItem.select()
            .where(BatchJobItem.batch_job == job.id)
            .order_by(BatchJobItem.image)
        )
        assert len(items) == 2
        assert {item.image_id for item in items} == {image1.id, image2.id}
        assert all(item.status == BatchJobStatus.pending.value for item in items)
        assert all(item.result is None for item in items)


def test_update_batch_job_statuses_collects_results(peewee_db, mocker):
    """A `completed` remote job has its output collected and persisted."""
    with peewee_db:
        image1 = ImageModelFactory()
        image2 = ImageModelFactory()

        job = BatchJob.create(
            status=BatchJobStatus.in_progress.value,
            model_name="test-model",
            type=BatchJobType.full_extraction.value,
            scaleway_batch_id=_SCALEWAY_BATCH_ID,
            input_file_url=(
                "https://bucket.s3.fr-par.scw.cloud/full_extraction/abc123.jsonl"
            ),
        )
        item1 = BatchJobItem.create(
            batch_job=job.id,
            image=image1.id,
            status=BatchJobStatus.pending.value,
        )
        item2 = BatchJobItem.create(
            batch_job=job.id,
            image=image2.id,
            status=BatchJobStatus.pending.value,
        )

        payload = {
            "ingredients": [
                {
                    "language": "en",
                    "ingredients": "water, sugar",
                    "not_fully_readable": False,
                }
            ],
            "comment": None,
        }
        output_lines = "\n".join(
            [
                _output_line(image1.id, _completion_body(json.dumps(payload))),
                _output_line(image2.id, {"choices": None}),
            ]
        )

        fake_client = mocker.Mock()
        fake_client.batches.retrieve.return_value = mocker.Mock(status="completed")
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.OpenAI",
            return_value=fake_client,
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.download_file_from_scaleway",
            return_value=io.BytesIO(output_lines.encode()),
        )
        generate_insights_from_batch_job_items_mock = mocker.patch(
            "robotoff.prediction.full_extraction_batch.generate_insights_from_batch_job_items"
        )

        updated = update_batch_job_statuses()

        assert updated == 1
        assert BatchJob.get_by_id(job.id).status == BatchJobStatus.completed.value

        db_item1 = BatchJobItem.get_by_id(item1.id)
        assert db_item1.status == BatchJobStatus.completed.value
        assert db_item1.result["ingredients"][0]["ingredients"] == "water, sugar"
        assert db_item1.fail_reason is None

        db_item2 = BatchJobItem.get_by_id(item2.id)
        assert db_item2.status == BatchJobStatus.failed.value
        assert db_item2.result is None
        assert db_item2.fail_reason == "invalid_scaleway_schema"

        generate_insights_from_batch_job_items_mock.assert_called_once()


def _make_batch_job_with_items(image_ids):
    job = BatchJob.create(
        status=BatchJobStatus.in_progress.value,
        model_name="test-model",
        type=BatchJobType.full_extraction.value,
        scaleway_batch_id=_SCALEWAY_BATCH_ID,
        input_file_url=(
            "https://bucket.s3.fr-par.scw.cloud/full_extraction/abc123.jsonl"
        ),
    )
    items = [
        BatchJobItem.create(
            batch_job=job.id,
            image=image_id,
            status=BatchJobStatus.pending.value,
        )
        for image_id in image_ids
    ]
    return job, items


def test_update_batch_job_statuses_logs_item_fail_reasons(peewee_db, mocker):
    """Failure reasons are persisted on `BatchJobItem` rows."""
    with peewee_db:
        image1 = ImageModelFactory()
        image2 = ImageModelFactory()
        image3 = ImageModelFactory()
        image4 = ImageModelFactory()

        job, items = _make_batch_job_with_items(
            [image.id for image in (image1, image2, image3, image4)]
        )
        item1, item2, item3, item4 = items

        payload = {
            "ingredients": [
                {
                    "language": "en",
                    "ingredients": "water, sugar",
                    "not_fully_readable": False,
                }
            ],
            "comment": None,
        }
        output_lines = "\n".join(
            [
                # item1: an `error` field is not a valid Scaleway response.
                json.dumps({"custom_id": str(image1.id), "error": {"message": "boom"}}),
                # item2: truncated completion (finish_reason=length).
                _output_line(
                    image2.id,
                    _completion_body(json.dumps(payload), finish_reason="length"),
                ),
                # item3: valid completion but content is not valid for the output
                # model.
                _output_line(image3.id, _completion_body("not-valid-json")),
                # item4: no output line at all.
            ]
        )

        fake_client = mocker.Mock()
        fake_client.batches.retrieve.return_value = mocker.Mock(status="completed")
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.OpenAI",
            return_value=fake_client,
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.download_file_from_scaleway",
            return_value=io.BytesIO(output_lines.encode()),
        )

        updated = update_batch_job_statuses()

        assert updated == 1
        assert BatchJob.get_by_id(job.id).status == BatchJobStatus.completed.value

        expected_reasons = {
            item1.id: "invalid_scaleway_schema",
            item2.id: "max_length",
            item3.id: "invalid_output_schema",
            item4.id: "no_successful_line",
        }
        for item_id, reason in expected_reasons.items():
            db_item = BatchJobItem.get_by_id(item_id)
            assert db_item.status == BatchJobStatus.failed.value
            assert db_item.result is None
            assert db_item.fail_reason == reason

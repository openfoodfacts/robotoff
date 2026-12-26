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
        assert job.model_name == "deepseek-v4.1-flash-1214"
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
        assert {item.custom_id for item in items} == {
            str(image1.id),
            str(image2.id),
        }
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
            custom_id=str(image1.id),
            status=BatchJobStatus.pending.value,
        )
        item2 = BatchJobItem.create(
            batch_job=job.id,
            image=image2.id,
            custom_id=str(image2.id),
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
                json.dumps(
                    {
                        "custom_id": str(image1.id),
                        "response": {
                            "status_code": 200,
                            "body": {
                                "choices": [
                                    {"message": {"content": json.dumps(payload)}}
                                ]
                            },
                        },
                    }
                ),
                json.dumps(
                    {
                        "custom_id": str(image2.id),
                        "response": {"status_code": 500, "body": None},
                    }
                ),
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

        db_item2 = BatchJobItem.get_by_id(item2.id)
        assert db_item2.status == BatchJobStatus.failed.value
        assert db_item2.result is None

        generate_insights_from_batch_job_items_mock.assert_called_once()

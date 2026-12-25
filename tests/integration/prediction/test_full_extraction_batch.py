import pytest

from robotoff.models import BatchJob, BatchJobItem
from robotoff.prediction.full_extraction_batch import (
    BATCH_ENDPOINT,
    BatchJobStatus,
    BatchJobType,
    create_full_extraction_batch,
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


def _mock_storage_and_api(mocker):
    input_file_url = (
        "https://bucket.s3.fr-par.scw.cloud/batch/full_extraction/input.jsonl"
    )
    mocker.patch(
        "robotoff.prediction.full_extraction_batch.upload_file_to_scaleway",
        return_value=input_file_url,
    )
    fake_batch = mocker.Mock()
    fake_batch.id = "scw-batch-123"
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
        assert job.scaleway_batch_id == "scw-batch-123"
        assert job.input_file_url == input_file_url

        fake_client.batches.create.assert_called_once()
        kwargs = fake_client.batches.create.call_args.kwargs
        assert kwargs["input_file_id"] == input_file_url
        assert kwargs["endpoint"] == BATCH_ENDPOINT
        assert kwargs["completion_window"] == "24h"

        db_job = BatchJob.get_by_id(job.id)
        assert db_job.status == BatchJobStatus.validating.value
        assert db_job.scaleway_batch_id == "scw-batch-123"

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

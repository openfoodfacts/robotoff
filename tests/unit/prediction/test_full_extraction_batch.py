import json
from contextlib import nullcontext

import pytest

from robotoff.prediction.full_extraction_batch import (
    BATCH_ENDPOINT,
    DEFAULT_INSTRUCTIONS,
    BatchJobStatus,
    BatchJobType,
    build_ingredient_extraction_request,
    create_full_extraction_batch,
    write_jsonl,
)


class FakeImage:
    def __init__(self, image_id: int, deleted: bool = False):
        self.id = image_id
        self.deleted = deleted

    def get_image_url(self) -> str:
        return f"https://images.example/products/{self.id}/1.jpg"


class TestBuildIngredientExtractionRequest:
    def test_request_structure(self):
        image = FakeImage(42)
        request = build_ingredient_extraction_request(image, "test-model", "custom-42")

        assert request["custom_id"] == "custom-42"
        assert request["method"] == "POST"
        assert request["url"] == BATCH_ENDPOINT

        body = request["body"]
        assert body["model"] == "test-model"
        assert body["response_format"]["type"] == "json_schema"
        json_schema = body["response_format"]["json_schema"]
        assert json_schema["name"] == "FoodProductInfoExtractionResponseModel"

        messages = body["messages"]
        assert messages[0]["role"] == "system"
        assert "JSON schema" in messages[0]["content"]
        assert '"ingredients"' in messages[0]["content"]

        user = messages[1]
        assert user["role"] == "user"
        assert user["content"][0] == {"type": "text", "text": DEFAULT_INSTRUCTIONS}
        assert user["content"][1] == {
            "type": "image_url",
            "image_url": {"url": "https://images.example/products/42/1.jpg"},
        }

    def test_custom_id_is_unique_per_request(self):
        first = build_ingredient_extraction_request(FakeImage(1), "m", "1")
        second = build_ingredient_extraction_request(FakeImage(2), "m", "2")
        assert first["custom_id"] != second["custom_id"]
        assert first["url"] == second["url"]
        assert first["method"] == "POST"


class TestWriteJsonl:
    def test_one_json_per_line(self, tmp_path):
        requests = [
            {"custom_id": "1", "method": "POST"},
            {"custom_id": "2", "method": "POST"},
        ]
        path = tmp_path / "input.jsonl"
        write_jsonl(requests, path)

        lines = path.read_text().strip().split("\n")
        assert len(lines) == 2
        assert json.loads(lines[0]) == requests[0]
        assert json.loads(lines[1]) == requests[1]


class TestCreateFullExtractionBatch:
    def test_submission_flow(self, mocker):
        fake_batch_job = mocker.Mock()
        fake_batch_job.id = 1
        batch_job_create = mocker.patch(
            "robotoff.prediction.full_extraction_batch.BatchJob.create",
            return_value=fake_batch_job,
        )
        batch_insert = mocker.patch(
            "robotoff.prediction.full_extraction_batch.batch_insert"
        )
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
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.models.db.atomic",
            return_value=nullcontext(),
        )

        job = create_full_extraction_batch(
            [FakeImage(1), FakeImage(2)], model="test-model"
        )

        assert job is fake_batch_job

        batch_job_create.assert_called_once_with(
            status=BatchJobStatus.pending.value,
            model_name="test-model",
            type=BatchJobType.full_extraction.value,
        )

        batch_insert.assert_called_once()
        assert batch_insert.call_args.args[0].__name__ == "BatchJobItem"
        items = list(batch_insert.call_args.args[1])
        assert len(items) == 2
        assert {item["custom_id"] for item in items} == {"1", "2"}
        assert all(item["status"] == BatchJobStatus.pending.value for item in items)

        fake_client.batches.create.assert_called_once_with(
            input_file_id=input_file_url,
            endpoint=BATCH_ENDPOINT,
            completion_window="24h",
        )
        assert fake_batch_job.save.call_count == 2
        assert fake_batch_job.status == BatchJobStatus.validating.value
        assert fake_batch_job.scaleway_batch_id == "scw-batch-123"
        assert fake_batch_job.input_file_url == input_file_url

    def test_invalid_images_are_skipped_and_deduplicated(self, mocker):
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.BatchJob.create",
            return_value=mocker.Mock(id=1),
        )
        batch_insert = mocker.patch(
            "robotoff.prediction.full_extraction_batch.batch_insert"
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.upload_file_to_scaleway",
            return_value="https://bucket.s3.fr-par.scw.cloud/input.jsonl",
        )
        fake_client = mocker.Mock()
        fake_client.batches.create.return_value = mocker.Mock(id="scw-batch-123")
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.OpenAI",
            return_value=fake_client,
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.models.db.atomic",
            return_value=nullcontext(),
        )

        create_full_extraction_batch(
            [
                FakeImage(1),
                FakeImage(1),  # duplicate, should be skipped
                FakeImage(2, deleted=True),  # deleted, should be skipped
                FakeImage(None),  # unsaved, should be skipped
            ]
        )

        items = list(batch_insert.call_args.args[1])
        assert len(items) == 1
        assert items[0]["custom_id"] == "1"
        assert items[0]["image"] == 1

    def test_empty_list_raises_value_error(self, mocker):
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.models.db.atomic",
            return_value=nullcontext(),
        )
        with pytest.raises(ValueError, match="no valid image"):
            create_full_extraction_batch([])

    def test_only_deleted_images_raises_value_error(self, mocker):
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.models.db.atomic",
            return_value=nullcontext(),
        )
        with pytest.raises(ValueError, match="no valid image"):
            create_full_extraction_batch([FakeImage(1, deleted=True)])

    def test_api_failure_marks_job_failed_and_reraises(self, mocker):
        fake_batch_job = mocker.Mock()
        fake_batch_job.id = 1
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.BatchJob.create",
            return_value=fake_batch_job,
        )
        mocker.patch("robotoff.prediction.full_extraction_batch.batch_insert")
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.upload_file_to_scaleway",
            return_value="https://bucket.s3.fr-par.scw.cloud/input.jsonl",
        )
        fake_client = mocker.Mock()
        fake_client.batches.create.side_effect = RuntimeError("boom")
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.OpenAI",
            return_value=fake_client,
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.models.db.atomic",
            return_value=nullcontext(),
        )

        with pytest.raises(RuntimeError, match="boom"):
            create_full_extraction_batch([FakeImage(1)])

        assert fake_batch_job.status == BatchJobStatus.failed.value
        # input_file_url update + failed status update
        assert fake_batch_job.save.call_count == 2

    def test_upload_failure_marks_job_failed_and_reraises(self, mocker):
        fake_batch_job = mocker.Mock()
        fake_batch_job.id = 1
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.BatchJob.create",
            return_value=fake_batch_job,
        )
        mocker.patch("robotoff.prediction.full_extraction_batch.batch_insert")
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.upload_file_to_scaleway",
            side_effect=RuntimeError("upload boom"),
        )
        fake_client = mocker.Mock()
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.OpenAI",
            return_value=fake_client,
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.models.db.atomic",
            return_value=nullcontext(),
        )

        with pytest.raises(RuntimeError, match="upload boom"):
            create_full_extraction_batch([FakeImage(1)])

        assert fake_batch_job.status == BatchJobStatus.failed.value
        fake_batch_job.save.assert_called_once()
        fake_client.batches.create.assert_not_called()

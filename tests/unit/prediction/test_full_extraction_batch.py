import io
import json
from contextlib import nullcontext

import pytest

from robotoff.prediction.full_extraction_batch import (
    BATCH_ENDPOINT,
    DEFAULT_INSTRUCTIONS,
    BatchJobStatus,
    BatchJobType,
    _build_output_object_name,
    _collect_results,
    _map_remote_status,
    build_ingredient_extraction_request,
    create_full_extraction_batch,
    update_batch_job_statuses,
)


class FakeImage:
    def __init__(self, image_id: int, deleted: bool = False):
        self.id = image_id
        self.deleted = deleted

    def get_aws_image_url(self) -> str:
        return f"https://images.example/products/{self.id}/1.jpg"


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


def _output_line(custom_id, body, *, status_code=200, **extra):
    """Return a full Scaleway batch output line for a custom_id."""
    return json.dumps(
        {
            "id": "9f1a9b0a-3c4d-4e5f-8a9b-0c1d2e3f4a5b",
            "custom_id": custom_id,
            "response": {
                "request_id": "3e8fe11d-ec2b-4f3f-9e9c-1a2b3c4d5e6f",
                "status_code": status_code,
                "body": body,
            },
            **extra,
        }
    )


class TestBuildIngredientExtractionRequest:
    image_url = (
        "https://images.openfoodfacts.org/images/products/884/744/567/1080/1.jpg"
    )

    def test_request_structure(self):
        request = build_ingredient_extraction_request(
            self.image_url, "test-model", "custom-42"
        )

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
            "image_url": {"url": self.image_url},
        }

    def test_custom_id_is_unique_per_request(self):
        first = build_ingredient_extraction_request(self.image_url, "m", "1")
        second = build_ingredient_extraction_request(self.image_url, "m", "2")
        assert first["custom_id"] != second["custom_id"]
        assert first["url"] == second["url"]
        assert first["method"] == "POST"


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
            "https://bucket.s3.fr-par.scw.cloud/full_extraction/input.jsonl"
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
            model_name="test-model:1.0",
            type=BatchJobType.full_extraction.value,
        )

        batch_insert.assert_called_once()
        assert batch_insert.call_args.args[0].__name__ == "BatchJobItem"
        items = list(batch_insert.call_args.args[1])
        assert len(items) == 2
        assert {item["image_id"] for item in items} == {1, 2}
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
        assert items[0]["image_id"] == 1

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


INPUT_FILE_URL = "https://bucket.s3.fr-par.scw.cloud/full_extraction/abc123.jsonl"


class TestBuildOutputObjectName:
    def test_stem_is_replaced(self):
        assert (
            _build_output_object_name(INPUT_FILE_URL)
            == "full_extraction/abc123_output.jsonl"
        )

    def test_malformed_url_raises(self):
        with pytest.raises(ValueError, match="malformed"):
            _build_output_object_name("not-a-url")
        with pytest.raises(ValueError, match="malformed"):
            _build_output_object_name("https://bucket.s3.fr-par.scw.cloud/input.txt")


class TestMapRemoteStatus:
    @pytest.mark.parametrize(
        ("remote", "expected"),
        [
            ("validating", BatchJobStatus.validating),
            ("in_progress", BatchJobStatus.in_progress),
            ("finalizing", BatchJobStatus.in_progress),
            ("completed", BatchJobStatus.completed),
            ("failed", BatchJobStatus.failed),
            ("cancelling", BatchJobStatus.cancelling),
            ("cancelled", BatchJobStatus.cancelled),
            ("expired", BatchJobStatus.expired),
        ],
    )
    def test_known_statuses(self, remote, expected):
        assert _map_remote_status(remote) is expected

    def test_unknown_status_raises(self):
        with pytest.raises(ValueError, match="unknown remote batch status"):
            _map_remote_status("does_not_exist")


def _make_fake_job(mocker, **kwargs):
    job = mocker.Mock()
    job.id = 1
    job.status = BatchJobStatus.in_progress.value
    job.scaleway_batch_id = "scw-1"
    job.input_file_url = INPUT_FILE_URL
    for key, value in kwargs.items():
        setattr(job, key, value)
    return job


def _make_fake_item(mocker, image_id=1, status=None):
    item = mocker.Mock()
    item.status = status or BatchJobStatus.pending.value
    item.result = None
    item.fail_reason = None
    item.image_id = image_id
    return item


def _mock_status_poll(mocker, jobs, items):
    """Mock the poll query, the item query, db atomic and the OpenAI client."""
    job_query = mocker.Mock()
    job_query.where.return_value.iterator.return_value = iter(jobs)
    mocker.patch(
        "robotoff.prediction.full_extraction_batch.BatchJob.select",
        return_value=job_query,
    )
    item_query = mocker.Mock()
    item_query.join.return_value.where.return_value.iterator.return_value = iter(items)
    item_query.where.return_value.iterator.return_value = iter(items)

    mocker.patch(
        "robotoff.prediction.full_extraction_batch.BatchJobItem.select",
        return_value=item_query,
    )
    fake_client = mocker.Mock()
    fake_batch = mocker.Mock()
    fake_client.batches.retrieve.return_value = fake_batch
    mocker.patch(
        "robotoff.prediction.full_extraction_batch.OpenAI",
        return_value=fake_client,
    )
    mocker.patch(
        "robotoff.prediction.full_extraction_batch.models.db.atomic",
        return_value=nullcontext(),
    )
    return fake_client, fake_batch


class TestUpdateBatchJobStatuses:
    def test_skips_job_without_scaleway_batch_id(self, mocker):
        job = _make_fake_job(mocker, scaleway_batch_id=None)
        _, fake_batch = _mock_status_poll(mocker, [job], [])
        fake_batch.status = "completed"

        assert update_batch_job_statuses() == 0
        job.save.assert_not_called()

    def test_remote_completed_collects_results(self, mocker):
        job = _make_fake_job(mocker, status=BatchJobStatus.in_progress.value)
        item1 = _make_fake_item(mocker, 1)
        item2 = _make_fake_item(mocker, 2)
        _, fake_batch = _mock_status_poll(mocker, [job], [item1, item2])
        fake_batch.status = "completed"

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
                _output_line("1", _completion_body(json.dumps(payload))),
                # null response -> invalid_scaleway_schema
                json.dumps(
                    {
                        "id": "9f1a9b0a-3c4d-4e5f-8a9b-0c1d2e3f4a5b",
                        "custom_id": "2",
                        "response": None,
                    }
                ),
            ]
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.download_file_from_scaleway",
            return_value=__import__("io").BytesIO(output_lines.encode()),
        )

        assert update_batch_job_statuses() == 1

        assert job.status == BatchJobStatus.completed.value
        job.save.assert_called()
        assert item1.status == BatchJobStatus.completed.value
        assert item1.result["ingredients"][0]["language"] == "en"
        assert item1.fail_reason is None
        assert item2.status == BatchJobStatus.failed.value
        assert item2.result is None
        assert item2.fail_reason == "invalid_scaleway_schema"

    def test_remote_failed_marks_items_failed(self, mocker):
        job = _make_fake_job(mocker, status=BatchJobStatus.in_progress.value)
        item1 = _make_fake_item(mocker, 1)
        _, fake_batch = _mock_status_poll(mocker, [job], [item1])
        fake_batch.status = "failed"

        assert update_batch_job_statuses() == 1

        assert job.status == BatchJobStatus.failed.value
        job.save.assert_called()
        assert item1.status == BatchJobStatus.failed.value
        assert item1.result is None

    def test_remote_status_equal_current_is_noop(self, mocker):
        job = _make_fake_job(mocker, status=BatchJobStatus.in_progress.value)
        _, fake_batch = _mock_status_poll(mocker, [job], [])
        fake_batch.status = "in_progress"

        assert update_batch_job_statuses() == 0
        job.save.assert_not_called()

    def test_remote_finalizing_maps_to_in_progress(self, mocker):
        job = _make_fake_job(mocker, status=BatchJobStatus.validating.value)
        _, fake_batch = _mock_status_poll(mocker, [job], [])
        fake_batch.status = "finalizing"

        assert update_batch_job_statuses() == 1
        assert job.status == BatchJobStatus.in_progress.value
        job.save.assert_called()

    def test_job_exception_does_not_abort_other_jobs(self, mocker):
        job1 = _make_fake_job(mocker, status=BatchJobStatus.pending.value)
        job2 = _make_fake_job(mocker, status=BatchJobStatus.pending.value)
        _, fake_batch = _mock_status_poll(mocker, [job1, job2], [])
        fake_batch.status = "completed"
        fake_client = mocker.patch("robotoff.prediction.full_extraction_batch.OpenAI")
        fake_client.return_value.batches.retrieve.side_effect = [
            RuntimeError("boom"),
            mocker.Mock(status="completed"),
        ]
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.download_file_from_scaleway",
            return_value=__import__("io").BytesIO(b""),
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.models.db.atomic",
            return_value=nullcontext(),
        )

        assert update_batch_job_statuses() == 1
        assert job1.save.call_count == 0
        assert job2.save.call_count == 1

    def test_returns_count_of_transitions(self, mocker):
        job1 = _make_fake_job(mocker, status=BatchJobStatus.pending.value)
        job2 = _make_fake_job(mocker, status=BatchJobStatus.in_progress.value)
        _, fake_batch = _mock_status_poll(mocker, [job1, job2], [])
        fake_batch.status = "completed"
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.download_file_from_scaleway",
            return_value=__import__("io").BytesIO(b""),
        )

        assert update_batch_job_statuses() == 2


class TestCollectResults:
    def _mock_pending_items(self, mocker, items):
        item_query = mocker.Mock()
        item_query.where.return_value.iterator.return_value = iter(list(items))
        item_query.join.return_value.where.return_value.iterator.return_value = iter(
            list(items)
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.BatchJobItem.select",
            return_value=item_query,
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.models.db.atomic",
            return_value=nullcontext(),
        )

    def _make_job(self, mocker):
        return _make_fake_job(mocker, status=BatchJobStatus.completed.value)

    @staticmethod
    def _success_line(custom_id, body):
        return _output_line(custom_id, _completion_body(json.dumps(body)))

    def test_valid_body_string_stores_dump(self, mocker):
        job = self._make_job(mocker)
        item = _make_fake_item(mocker, 1)
        self._mock_pending_items(mocker, [item])
        payload = {
            "ingredients": [
                {
                    "language": "en",
                    "ingredients": "water",
                    "not_fully_readable": False,
                }
            ],
            "comment": None,
        }
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.download_file_from_scaleway",
            return_value=io.BytesIO(self._success_line("1", payload).encode()),
        )

        _collect_results(job)

        assert item.status == BatchJobStatus.completed.value
        assert item.result == {"ingredients": payload["ingredients"], "comment": None}
        assert item.fail_reason is None

    def test_error_line_marks_item_failed(self, mocker):
        job = self._make_job(mocker)
        item = _make_fake_item(mocker, 1)
        self._mock_pending_items(mocker, [item])
        # The `error` field is not part of the Scaleway response schema, so the
        # line fails schema validation and the item is marked failed.
        line = json.dumps({"custom_id": "1", "error": {"message": "boom"}})
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.download_file_from_scaleway",
            return_value=io.BytesIO(line.encode()),
        )

        _collect_results(job)

        assert item.status == BatchJobStatus.failed.value
        assert item.result is None
        assert item.fail_reason == "invalid_scaleway_schema"

    def test_missing_line_marks_item_failed(self, mocker):
        job = self._make_job(mocker)
        item = _make_fake_item(mocker, 1)
        self._mock_pending_items(mocker, [item])
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.download_file_from_scaleway",
            return_value=io.BytesIO(b""),
        )

        _collect_results(job)

        assert item.status == BatchJobStatus.failed.value
        assert item.result is None
        assert item.fail_reason == "no_successful_line"

    def test_malformed_line_does_not_abort_other_items(self, mocker):
        job = self._make_job(mocker)
        item1 = _make_fake_item(mocker, 1)
        item2 = _make_fake_item(mocker, 2)
        self._mock_pending_items(mocker, [item1, item2])
        payload = {
            "ingredients": [
                {
                    "language": "en",
                    "ingredients": "water",
                    "not_fully_readable": False,
                }
            ],
            "comment": None,
        }
        content = "\n".join(
            [
                "not-json {{{",
                self._success_line("2", payload),
            ]
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.download_file_from_scaleway",
            return_value=io.BytesIO(content.encode()),
        )

        _collect_results(job)

        # The malformed line is skipped; item 2 is still collected, item 1 has
        # no matching line so it is marked failed.
        assert item1.status == BatchJobStatus.failed.value
        assert item1.fail_reason == "no_successful_line"
        assert item2.status == BatchJobStatus.completed.value
        assert item2.result["ingredients"][0]["ingredients"] == "water"

    def test_invalid_body_marks_item_failed(self, mocker):
        job = self._make_job(mocker)
        item = _make_fake_item(mocker, 1)
        self._mock_pending_items(mocker, [item])
        # The response body is a plain string, not a `ChatCompletion`: it fails
        # the Scaleway response schema validation.
        line = json.dumps(
            {
                "custom_id": "1",
                "response": {"status_code": 200, "body": "not-a-completion"},
            }
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.download_file_from_scaleway",
            return_value=io.BytesIO(line.encode()),
        )

        _collect_results(job)

        assert item.status == BatchJobStatus.failed.value
        assert item.result is None
        assert item.fail_reason == "invalid_scaleway_schema"

    def test_invalid_output_body_marks_item_failed(self, mocker):
        job = self._make_job(mocker)
        item = _make_fake_item(mocker, 1)
        self._mock_pending_items(mocker, [item])
        # The line is a valid `ChatCompletion`, but its content cannot be parsed
        # by the extraction output model: marked failed with the output schema
        # reason.
        line = _output_line(
            "1", _completion_body("this is not valid JSON for the output model")
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.download_file_from_scaleway",
            return_value=io.BytesIO(line.encode()),
        )

        _collect_results(job)

        assert item.status == BatchJobStatus.failed.value
        assert item.result is None
        assert item.fail_reason == "invalid_output_schema"

    def test_finish_reason_length_marks_item_failed(self, mocker):
        job = self._make_job(mocker)
        item = _make_fake_item(mocker, 1)
        self._mock_pending_items(mocker, [item])
        payload = {
            "ingredients": [
                {
                    "language": "en",
                    "ingredients": "water",
                    "not_fully_readable": False,
                }
            ],
            "comment": None,
        }
        line = _output_line(
            "1", _completion_body(json.dumps(payload), finish_reason="length")
        )
        mocker.patch(
            "robotoff.prediction.full_extraction_batch.download_file_from_scaleway",
            return_value=io.BytesIO(line.encode()),
        )

        _collect_results(job)

        assert item.status == BatchJobStatus.failed.value
        assert item.result is None
        assert item.fail_reason == "max_length"

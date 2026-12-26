from contextlib import nullcontext

from robotoff.cli.main import init_elasticsearch, launch_full_extraction_batch_job
from robotoff.types import ServerType


def test_init_elasticsearch(mocker):
    fake_exporter = mocker.MagicMock()

    mocker.patch(
        "robotoff.elasticsearch.ElasticsearchExporter",
        return_value=fake_exporter,
    )

    init_elasticsearch()
    fake_exporter.load_all_indices.assert_has_calls([])


def test_launch_full_extraction_batch_job(mocker):
    fake_image = mocker.Mock()
    fake_image.id = 1
    fake_image.deleted = False

    images_query = mocker.MagicMock()
    images_query.join.return_value = images_query
    images_query.where.return_value = images_query
    images_query.order_by.return_value = images_query
    images_query.limit.return_value = images_query
    images_query.__iter__.return_value = iter([fake_image])

    mocker.patch("robotoff.models.db", nullcontext())
    mocker.patch("robotoff.models.ImageModel.select", return_value=images_query)
    mocker.patch("robotoff.cli.main.typer.confirm", return_value=True)
    create_batch = mocker.patch(
        "robotoff.prediction.full_extraction_batch.create_full_extraction_batch",
        return_value=mocker.Mock(id=1, scaleway_batch_id="scw-batch-1"),
    )

    launch_full_extraction_batch_job(
        server_type=ServerType.off, model="test-model", limit=10
    )
    images_query.order_by.assert_called_once_with(None)
    images_query.order_by.return_value.limit.assert_called_once_with(10)
    create_batch.assert_called_once()
    assert create_batch.call_args.args[0] == [fake_image]
    assert create_batch.call_args.kwargs["model"] == "test-model"


def test_launch_full_extraction_batch_job_no_images(mocker):
    images_query = mocker.MagicMock()
    images_query.join.return_value = images_query
    images_query.where.return_value = images_query
    images_query.limit.return_value = images_query
    images_query.__iter__.return_value = iter([])

    mocker.patch("robotoff.models.db", nullcontext())
    mocker.patch("robotoff.models.ImageModel.select", return_value=images_query)
    confirm = mocker.patch("robotoff.cli.main.typer.confirm")
    create_batch = mocker.patch(
        "robotoff.prediction.full_extraction_batch.create_full_extraction_batch"
    )

    launch_full_extraction_batch_job(server_type=ServerType.off)

    confirm.assert_not_called()
    create_batch.assert_not_called()

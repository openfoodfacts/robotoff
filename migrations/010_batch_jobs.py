"""Peewee migrations -- 010_batch_jobs.py."""

from contextlib import suppress

import peewee as pw
from peewee_migrate import Migrator

with suppress(ImportError):
    import playhouse.postgres_ext as pw_pext


def migrate(migrator: Migrator, database: pw.Database, *, fake=False):
    """Add tables for Scaleway Generative API batch jobs."""

    @migrator.create_model
    class BatchJob(pw.Model):
        id = pw.AutoField()
        created_at = pw.DateTimeField()
        updated_at = pw.DateTimeField()
        status = pw.CharField(index=True, max_length=30)
        model_name = pw.CharField(max_length=100)
        type = pw.CharField(index=True, max_length=100)
        scaleway_batch_id = pw.CharField(index=True, max_length=255, null=True)
        input_file_url = pw.TextField(null=True)
        output_file_url = pw.TextField(null=True)

        class Meta:
            table_name = "batch_job"

    @migrator.create_model
    class BatchJobItem(pw.Model):
        id = pw.AutoField()
        batch_job = pw.ForeignKeyField(
            column_name="batch_job_id",
            field="id",
            model=migrator.orm["batch_job"],
            on_delete="CASCADE",
        )
        image = pw.ForeignKeyField(
            column_name="image_id",
            field="id",
            model=migrator.orm["image"],
            on_delete="CASCADE",
        )
        custom_id = pw.CharField(max_length=255)
        status = pw.CharField(max_length=30)
        result = pw_pext.BinaryJSONField(null=True)
        created_at = pw.DateTimeField()

        class Meta:
            table_name = "batch_job_item"


def rollback(migrator: Migrator, database: pw.Database, *, fake=False):
    """Remove the batch job tables, in reverse creation order."""

    migrator.remove_model("batch_job_item")

    migrator.remove_model("batch_job")

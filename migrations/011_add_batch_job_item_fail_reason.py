"""Peewee migrations -- 011_add_batch_job_item_fail_reason.py."""

import peewee as pw
from peewee_migrate import Migrator


def migrate(migrator: Migrator, database: pw.Database, *, fake=False):
    migrator.add_fields(
        "batch_job_item", fail_reason=pw.CharField(max_length=30, null=True)
    )


def rollback(migrator: Migrator, database: pw.Database, *, fake=False):
    migrator.remove_fields("batch_job_item", "fail_reason")

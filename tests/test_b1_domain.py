from datetime import datetime, timezone
from pathlib import Path
from hashlib import sha256
import ast
import json
import tempfile
import unittest
from uuid import uuid4

from backend.app.domain import (
    DomainError, identifier, require_scope, require_write, require_admin,
    command_hash, inspect_payload, config_value, next_due, external_id, timezone_name,
)
from backend.app.datasets import DatasetError, source_schema, dataset_directory, inspect_dataset


class ScopePolicyTests(unittest.TestCase):
    def test_viewer_cannot_mutate_and_operator_cannot_admin(self):
        with self.assertRaises(DomainError):
            require_write({"role": "viewer"})
        with self.assertRaises(DomainError):
            require_admin({"role": "operator"})
        require_write({"role": "operator"})

    def test_every_non_admin_store_lookup_requires_scope(self):
        for role in ("viewer", "operator"):
            require_scope({"role": role}, "store-a", {"store-a"})
            with self.assertRaises(DomainError) as exc:
                require_scope({"role": role}, "store-b", {"store-a"})
            self.assertEqual(exc.exception.status, 404)
        require_scope({"role": "admin"}, "store-b", set())

    def test_command_fingerprint_binds_store_kind_and_payload(self):
        self.assertEqual(command_hash("a", "inspect", {"b": 2, "a": 1}),
                         command_hash("a", "inspect", {"a": 1, "b": 2}))
        baseline = command_hash("a", "inspect", {})
        self.assertNotEqual(baseline, command_hash("b", "inspect", {}))
        self.assertNotEqual(baseline, command_hash("a", "collect", {}))
        with self.assertRaises(DomainError):
            inspect_payload({"file": "/etc/passwd"})
        with self.assertRaises(DomainError):
            config_value({"execute_now": True})

    def test_schedule_rejects_bool_and_invalid_intervals(self):
        now = datetime(2026, 11, 12, 23, 55, tzinfo=timezone.utc)
        due = next_due(now, 30)
        self.assertEqual(due.isoformat(), "2026-11-13T00:25:00+00:00")
        for interval in (True, 0, 1441, "30"):
            with self.assertRaises(DomainError):
                next_due(now, interval)
        with self.assertRaises(DomainError):
            next_due(now.replace(tzinfo=None), 30)

    def test_identifiers_and_timezones_are_not_paths_or_scripts(self):
        for value in ("../../secret", "not-an-id", None):
            with self.assertRaises(DomainError):
                identifier(value)
        with self.assertRaises(DomainError):
            external_id("shop/../other")
        with self.assertRaises(DomainError):
            timezone_name("Invalid/Timezone")


class DatasetCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.workspace = str(uuid4())
        self.store_a, self.store_b = str(uuid4()), str(uuid4())

    def test_manifest_keeps_exact_original_table_names_columns_and_keys(self):
        manifest = source_schema()
        self.assertEqual([len(t["columns"]) for t in manifest["tables"]], [15, 17, 6])
        self.assertEqual([t["dedup_key"] for t in manifest["tables"]], [["ts"], ["ts"], ["ts", "sku_id"]])
        self.assertTrue(all("workspace_id" not in t["columns"] for t in manifest["tables"]))

    def test_no_data_inspection_does_not_create_empty_workbook(self):
        result = inspect_dataset(self.root, self.workspace, self.store_a)
        self.assertEqual(result["status"], "no_data")
        self.assertFalse(dataset_directory(self.root, self.workspace, self.store_a).exists())

    def test_cross_store_same_timestamp_remains_separate_and_source_bytes_unchanged(self):
        from openpyxl import Workbook
        manifest = source_schema()
        original = {}
        for store, count in ((self.store_a, 2), (self.store_b, 5)):
            directory = dataset_directory(self.root, self.workspace, store)
            directory.mkdir(parents=True)
            book = Workbook()
            book.remove(book.active)
            for table in manifest["tables"]:
                sheet = book.create_sheet(table["sheet_name"])
                sheet.append(table["columns"])
                for index in range(count):
                    row = {"ts": "2026-11-12 10:00", "date": "2026-11-12", "sku_id": str(index)}
                    sheet.append([row.get(column) for column in table["columns"]])
            path = directory / "meituan_data.xlsx"
            book.save(path)
            book.close()
            original[path] = sha256(path.read_bytes()).hexdigest()
        a = inspect_dataset(self.root, self.workspace, self.store_a)
        b = inspect_dataset(self.root, self.workspace, self.store_b)
        self.assertEqual([s["rows"] for s in a["sheets"]], [2, 2, 2])
        self.assertEqual([s["rows"] for s in b["sheets"]], [5, 5, 5])
        for path, digest in original.items():
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), digest)

    def test_mismatched_columns_are_reported_not_repaired(self):
        from openpyxl import Workbook
        directory = dataset_directory(self.root, self.workspace, self.store_a)
        directory.mkdir(parents=True)
        book = Workbook()
        book.active.title = source_schema()["tables"][0]["sheet_name"]
        book.active.append(["new_field", "workspace_id"])
        path = directory / "meituan_data.xlsx"
        book.save(path)
        book.close()
        before = path.read_bytes()
        result = inspect_dataset(self.root, self.workspace, self.store_a)
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["sheets"][0]["status"], "schema_mismatch")
        self.assertEqual(path.read_bytes(), before)

    def test_symlink_cannot_read_another_store(self):
        destination = self.root / "stores" / self.workspace
        destination.mkdir(parents=True)
        (destination / self.store_a).symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(DatasetError):
            inspect_dataset(self.root, self.workspace, self.store_a)


if __name__ == "__main__":
    unittest.main()

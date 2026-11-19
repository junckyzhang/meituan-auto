"""Read existing-format workbooks without creating, rewriting or migrating them."""

import ast
import json
from pathlib import Path
import time
from zipfile import ZipFile, BadZipFile

from backend.app.domain import identifier
from backend.app.settings import REPO_ROOT


class DatasetError(Exception):
    pass


def source_schema():
    tree = ast.parse((REPO_ROOT / "data_store.py").read_text(encoding="utf-8"))
    definitions = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in {"TRAFFIC_COLS", "PROMO_COLS", "PRODUCT_COLS"}:
                    definitions[target.id] = ast.literal_eval(node.value)
    manifest = json.loads((REPO_ROOT / "docs/b0/legacy-table-schema.json").read_text(encoding="utf-8"))
    if len(definitions) != 3 or len(manifest["tables"]) != 3:
        raise DatasetError("LEGACY_SCHEMA_INVALID")
    for table in manifest["tables"]:
        if table["columns"] != definitions.get(table["source_constant"]):
            raise DatasetError("LEGACY_SCHEMA_DRIFT")
    return manifest


def workbook_schema():
    """Versioned extension of legacy columns, without changing legacy scripts."""
    from backend.app.halfhour import SHARES, TABLE_COLUMNS, TABLE_SHEET
    manifest=source_schema()
    manifest['version']='halfhour-v1'
    for table in manifest['tables']:
        if table['sheet_name']=='推广数据':table['columns']+=list(SHARES)
    manifest['tables'].append({'sheet_name':TABLE_SHEET,'columns':TABLE_COLUMNS,'dedup_key':['ts']})
    return manifest


def dataset_directory(root, workspace_id, channel_store_id):
    root = Path(root).absolute()
    parts = ["stores", identifier(str(workspace_id)), identifier(str(channel_store_id))]
    path = root
    if root.is_symlink():
        raise DatasetError("UNSAFE_DATASET_PATH")
    for part in parts:
        path = path / part
        if path.is_symlink():
            raise DatasetError("UNSAFE_DATASET_PATH")
    if not path.resolve().is_relative_to(root.resolve()):
        raise DatasetError("UNSAFE_DATASET_PATH")
    return path


def inspect_dataset(root, workspace_id, channel_store_id, timeout=45):
    manifest = source_schema()
    directory = dataset_directory(root, workspace_id, channel_store_id)
    workbook = directory / manifest["workbook"]
    if workbook.is_symlink():
        raise DatasetError("UNSAFE_DATASET_PATH")
    result = {"schema_version": manifest["version"], "read_only": True,
              "workbook_exists": workbook.is_file(), "sheets": [], "status": "no_data"}
    if not workbook.is_file():
        result["sheets"] = [{"name": t["sheet_name"], "expected_columns": len(t["columns"]),
                             "status": "not_collected", "rows": None} for t in manifest["tables"]]
        return result
    if workbook.stat().st_size > 64 * 1024 * 1024:
        raise DatasetError("WORKBOOK_SIZE_LIMIT")
    try:
        with ZipFile(workbook) as archive:
            if sum(item.file_size for item in archive.infolist()) > 128 * 1024 * 1024:
                raise DatasetError("WORKBOOK_SIZE_LIMIT")
    except BadZipFile:
        raise DatasetError("WORKBOOK_INVALID") from None
    from openpyxl import load_workbook
    started = time.monotonic()
    book = load_workbook(workbook, read_only=True, data_only=True, keep_links=False)
    try:
        extended=workbook_schema()
        old_columns={table['sheet_name']:table['columns'] for table in manifest['tables']}
        tables=[table for table in extended['tables'] if table['sheet_name'] in old_columns or table['sheet_name'] in book.sheetnames]
        for table in tables:
            item = {"name": table["sheet_name"], "expected_columns": len(table["columns"])}
            if item["name"] not in book.sheetnames:
                result["sheets"].append(dict(item, status="missing_sheet", rows=None))
                continue
            sheet = book[item["name"]]
            sheet.reset_dimensions()
            iterator = sheet.iter_rows(values_only=True)
            actual = list(next(iterator, ()))
            while actual and actual[-1] is None:
                actual.pop()
            if actual != table["columns"] and actual != old_columns.get(table["sheet_name"]):
                result["sheets"].append(dict(item, status="schema_mismatch", rows=None))
                continue
            count = 0
            limited = False
            for row in iterator:
                if any(value is not None for value in row):
                    count += 1
                if count >= 200000 or time.monotonic() - started > timeout:
                    limited = True
                    break
            result["sheets"].append(dict(item, status="partial_count" if limited else "compatible",
                                         rows=count, count_complete=not limited))
        result["status"] = "compatible" if all(s["status"] == "compatible" for s in result["sheets"]) else "needs_review"
    finally:
        book.close()
    return result

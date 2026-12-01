
#!/usr/bin/env python3
"""
Migrate existing Airthings JSON history and ACP JSONL files into SQLite.

Examples:
    python migrate_history.py
    python migrate_history.py --source-dir history
    python migrate_history.py --database history/history.db
    python migrate_history.py --verify

Original JSON and JSONL files are never modified or deleted.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

from HistoryStore import HistoryStore


DEVICE_FILE_PATTERN = re.compile(
    r"^(?P<model>[^_]+)_(?P<serial>.+)\.json$"
)


def canonical_json(value) -> str:
    """Serialize JSON consistently for comparisons."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def load_json_file(path: Path):
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def load_acp_jsonl(path: Path) -> list[dict]:
    """Read ACP responses, reporting malformed lines clearly."""
    responses = []

    with path.open("r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if not line.strip():
                continue

            try:
                response = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"{path.name}, line {line_number}: {exc}"
                ) from exc

            if not isinstance(response, dict):
                raise ValueError(
                    f"{path.name}, line {line_number}: "
                    "expected a JSON object"
                )

            responses.append((line_number, response))

    return responses


def normalize_history_item(value):
    """Ignore collection timestamps when comparing stored history."""
    if isinstance(value, dict):
        return {
            key: normalize_history_item(item)
            for key, item in value.items()
            if key != "collected_at_utc"
        }

    if isinstance(value, list):
        return [
            normalize_history_item(item)
            for item in value
        ]

    return value



def history_source_matches(model_id, source, stored):
    """Verify that all source history exists in SQLite.

    SQLite may contain newer blocks and additional readings in existing
    blocks, so verification checks source data as a subset.
    """

    # Match every source block to its SQLite counterpart.
    source_blocks = {
        HistoryStore._block_key(model_id, block): block
        for block in source.get("blocks", [])
    }
    stored_blocks = {
        HistoryStore._block_key(model_id, block): block
        for block in stored.get("blocks", [])
    }

    if not source_blocks.keys() <= stored_blocks.keys():
        return False

    # These fields legitimately change as a block receives more readings.
    mutable_block_fields = {"raw_hex", "record_count", "records"}

    for key, source_block in source_blocks.items():
        stored_block = stored_blocks[key]

        source_metadata = {
            k: v for k, v in source_block.items()
            if k not in mutable_block_fields
        }
        stored_metadata = {
            k: v for k, v in stored_block.items()
            if k not in mutable_block_fields
        }

        if normalize_history_item(source_metadata) != normalize_history_item(stored_metadata):
            return False

    # Every source reading must exist and match exactly.
    source_records = {
        HistoryStore._record_key(model_id, record): record
        for record in source.get("records", [])
    }
    stored_records = {
        HistoryStore._record_key(model_id, record): record
        for record in stored.get("records", [])
    }

    if not source_records.keys() <= stored_records.keys():
        return False

    for key, source_record in source_records.items():
        if normalize_history_item(source_record) != normalize_history_item(stored_records[key]):
            return False

    return True



def find_history_files(source_dir: Path) -> list[Path]:
    """Find device history JSON files, excluding ACP files."""
    return [
        path
        for path in sorted(source_dir.glob("*.json"))
        if (
            not path.name.endswith("_acp.json")
            and DEVICE_FILE_PATTERN.match(path.name)
        )
    ]


def get_device_identity(path: Path, document: dict):
    """Get model and serial from the filename."""
    match = DEVICE_FILE_PATTERN.match(path.name)

    if not match:
        raise ValueError(
            f"Unrecognized history filename: {path.name}"
        )

    model_id = match.group("model")
    serial = match.group("serial")

    if model_id.isdigit():
        model_id = int(model_id)

    return model_id, serial


def make_store(model_id, serial, source_dir: Path, database: Path):
    return HistoryStore(
        model_id=model_id,
        serial=serial,
        storage_dir=source_dir,
        backend="sqlite",
        database_path=database,
    )


def migrate_device(
    history_path: Path,
    source_dir: Path,
    database: Path,
    verify_only: bool,
):
    document = load_json_file(history_path)

    if not isinstance(document, dict):
        raise ValueError(
            f"{history_path.name}: expected a JSON object"
        )

    model_id, serial = get_device_identity(history_path, document)
    store = make_store(model_id, serial, source_dir, database)

    print(f"\nDevice: {model_id} / {serial}")
    print(f"  History: {history_path.name}")

    if verify_only:
        if not store.has_history():
            print("  History: MISSING from SQLite")
            return False
    else:
        store.import_history_document(document)
        print("  History: imported/merged")

    stored_document = store.load_history()

    if not history_source_matches(
        model_id,
        document,
        stored_document,
    ):
        print("  History: VERIFICATION FAILED")
        return False

    print("  History: verified")

    acp_path = source_dir / f"{model_id}_{serial}_acp.json"

    if not acp_path.exists():
        print("  ACP: no source file")
        return True

    acp_entries = load_acp_jsonl(acp_path)
    print(f"  ACP: {len(acp_entries)} source responses")

    if not verify_only:
        before_count = len(store.load_acp_responses())

        for line_number, response in acp_entries:
            content_hash = hashlib.sha256(
                canonical_json(response).encode("utf-8")
            ).hexdigest()

            source_key = (
                f"{acp_path.name}:{line_number}:{content_hash}"
            )

            store.import_acp_response(response, source_key)

        after_count = len(store.load_acp_responses())
        imported = after_count - before_count

        print(
            f"  ACP: imported {imported}; "
            f"already present {len(acp_entries) - imported}"
        )

    stored_acp = store.load_acp_responses()

    source_counts = Counter(
        canonical_json(response)
        for _, response in acp_entries
    )
    stored_counts = Counter(
        canonical_json(response)
        for response in stored_acp
    )

    missing = source_counts - stored_counts

    if missing:
        print(
            f"  ACP: VERIFICATION FAILED "
            f"({sum(missing.values())} missing)"
        )
        return False

    print(f"  ACP: verified ({len(acp_entries)} source responses)")
    return True


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Migrate Airthings JSON history and ACP files to SQLite."
        )
    )

    parser.add_argument(
        "--source-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "history",
        help="Directory containing history JSON and ACP JSONL files.",
    )

    parser.add_argument(
        "--database",
        type=Path,
        default=None,
        help="SQLite database path. Defaults to SOURCE_DIR/history.db.",
    )

    parser.add_argument(
        "--verify",
        action="store_true",
        help="Only verify existing SQLite data; do not import anything.",
    )

    args = parser.parse_args()

    source_dir = args.source_dir.expanduser().resolve()
    database = (
        args.database.expanduser().resolve()
        if args.database
        else source_dir / "history.db"
    )

    if not source_dir.is_dir():
        print(f"Error: source directory does not exist: {source_dir}")
        return 1

    history_files = find_history_files(source_dir)

    if not history_files:
        print(f"No device history JSON files found in {source_dir}")
        return 1

    print("Airthings History Migration")
    print(f"Source:   {source_dir}")
    print(f"Database: {database}")
    print(f"Mode:     {'VERIFY ONLY' if args.verify else 'IMPORT + VERIFY'}")
    print(f"Devices:  {len(history_files)}")

    if not args.verify:
        database.parent.mkdir(parents=True, exist_ok=True)

    success = 0
    failed = 0

    for history_path in history_files:
        try:
            if migrate_device(
                history_path,
                source_dir,
                database,
                args.verify,
            ):
                success += 1
            else:
                failed += 1

        except Exception as exc:
            failed += 1
            print(
                f"\nERROR processing {history_path.name}: {exc}"
            )

    print("\nMigration summary")
    print(f"  Successful: {success}")
    print(f"  Failed:     {failed}")
    print(f"  Database:   {database}")

    if failed:
        print("\nMigration/verification completed with errors.")
        return 1

    print("\nAll devices verified successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

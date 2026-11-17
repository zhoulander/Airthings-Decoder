import json
from datetime import datetime, timezone
from pathlib import Path


class HistoryStore:
    """Persist and merge decoded device history."""

    def __init__(self, serial, storage_dir="history"):
        self.serial = str(serial)

        self.history_file = (
            Path(storage_dir) / f"{self.serial}.json"
        )

    @staticmethod
    def timestamp():
        """Return the current UTC timestamp."""
        return datetime.now(timezone.utc).isoformat()

    def merge_and_save_history(
        self,
        new_blocks,
        device,
        retrieval
    ):
        """
        Merge decoded history blocks into the existing history file.

        Blocks and records must use the normalized fields:
        - block_id
        - block_timestamp
        - records
        - record index
        """

        history_file = self.history_file

        history_file.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        if history_file.exists():
            existing = json.loads(
                history_file.read_text()
            )
        else:
            existing = {
                "blocks": [],
                "records": []
            }

        # Block ID wraps, so timestamp is part of its identity.
        block_map = {
            f"{block['block_id']}:{block['block_timestamp']}": block
            for block in existing.get("blocks", [])
        }

        # Timestamp + record index identifies a record slot.
        record_map = {
            f"{record['block_timestamp']}:{record['index']}": record
            for record in existing.get("records", [])
        }

        for block in new_blocks:

            block_key = (
                f"{block['block_id']}:{block['block_timestamp']}"
            )

            block_map[block_key] = block

            for record in block["records"]:

                record_key = (
                    f"{record['block_timestamp']}:{record['index']}"
                )

                record_map[record_key] = record

        blocks = sorted(
            block_map.values(),
            key=lambda block: block["block_timestamp"]
        )

        records = sorted(
            record_map.values(),
            key=lambda record: (
                record["block_timestamp"],
                record["index"]
            )
        )

        result = {
            "device": device,
            "retrieval": {
                "last_fetched_at_utc": self.timestamp(),
                **retrieval,
                "total_blocks": len(blocks),
                "total_records": len(records)
            },
            "blocks": blocks,
            "records": records
        }

        temp_file = history_file.with_suffix(".tmp")

        temp_file.write_text(
            json.dumps(result, indent=2)
        )

        temp_file.replace(history_file)

        return result

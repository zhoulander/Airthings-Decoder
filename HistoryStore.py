
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


class HistoryStore:
    """Persist and merge decoded Airthings history."""

    _default_backend = "json"
    _default_database_path = None

    MINI_MODEL_ID = 2920
    PLUS_MODEL_ID = 2930

    @classmethod
    def configure(cls, backend="json", database_path=None):
        backend = str(backend).strip().lower()

        if backend not in ("json", "sqlite"):
            raise ValueError("Storage backend must be 'json' or 'sqlite'.")

        cls._default_backend = backend
        cls._default_database_path = database_path

    def __init__(
        self,
        model_id,
        serial,
        storage_dir="history",
        backend=None,
        database_path=None,
    ):
        self.model_id = int(model_id)
        self.serial = str(serial).strip()
        self.storage_dir = Path(storage_dir)

        self.backend = (
            backend or self._default_backend
        ).strip().lower()

        if self.backend not in ("json", "sqlite"):
            raise ValueError("Storage backend must be 'json' or 'sqlite'.")

        self.database_path = database_path or self._default_database_path
        self.database_file = (
            Path(self.database_path)
            if self.database_path
            else self.storage_dir / "history.db"
        )

        self.history_file = (
            self.storage_dir / f"{self.model_id}_{self.serial}.json"
        )
        self.acp_file = (
            self.storage_dir / f"{self.model_id}_{self.serial}_acp.json"
        )

        if self.backend == "sqlite":
            self._initialize_database()

    @staticmethod
    def timestamp():
        return datetime.now(timezone.utc).isoformat()

    # --------------------------------------------------
    # Canonical history identities
    # --------------------------------------------------

    @staticmethod
    def _block_key(model_id, block):
        """Return the canonical identity for a decoded history block."""

        model_id = int(model_id)

        if model_id == HistoryStore.MINI_MODEL_ID:
            return (
                f"mini:{block['block_id']}:"
                f"{block['block_timestamp']}"
            )

        if model_id == HistoryStore.PLUS_MODEL_ID:
            return (
                f"plus:{block['series_start']}:"
                f"{block['record_number']}"
            )

        return (
            f"generic:{block['block_id']}:"
            f"{block['block_timestamp']}"
        )

    @staticmethod
    def _record_key(model_id, record):
        """Return the canonical identity for a flattened history reading."""

        model_id = int(model_id)

        if model_id == HistoryStore.MINI_MODEL_ID:
            return (
                f"mini:{record['block_id']}:"
                f"{record['block_timestamp']}:"
                f"{record['index']}"
            )

        if model_id == HistoryStore.PLUS_MODEL_ID:
            return (
                f"plus:{record['series_start']}:"
                f"{record['record_number']}:"
                f"{record['index']}"
            )

        return (
            f"generic:{record['block_timestamp']}:"
            f"{record['index']}"
        )

    # --------------------------------------------------
    # SQLite
    # --------------------------------------------------

    def _connect(self):
        connection = sqlite3.connect(self.database_file)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _backup_database(self):
        """Create a timestamped backup before a schema migration."""

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_file = self.database_file.with_name(
            f"{self.database_file.stem}-{stamp}.bak"
            f"{self.database_file.suffix}"
        )

        with sqlite3.connect(self.database_file) as source:
            with sqlite3.connect(backup_file) as destination:
                source.backup(destination)

        print(f"Database backup created: {backup_file}")
        return backup_file

    def _table_columns(self, db, table):
        return {
            row["name"]
            for row in db.execute(
                f"PRAGMA table_info({table})"
            ).fetchall()
        }

    def _migrate_history_tables(self):
        """Add canonical keys while preserving existing history payloads."""

        with self._connect() as db:
            block_columns = self._table_columns(db, "history_blocks")
            record_columns = self._table_columns(db, "history_records")

            needs_migration = (
                "block_key" not in block_columns
                or "record_key" not in record_columns
            )

            if not needs_migration:
                return

            row = db.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM history_blocks) +
                    (SELECT COUNT(*) FROM history_records)
                """
            ).fetchone()

        if row[0]:
            self._backup_database()

        with self._connect() as db:
            db.execute("DROP INDEX IF EXISTS idx_blocks_timestamp")
            db.execute("DROP INDEX IF EXISTS idx_records_timestamp")

            if "block_key" not in block_columns:
                db.execute(
                    "ALTER TABLE history_blocks "
                    "RENAME TO history_blocks_legacy"
                )

                db.execute("""
                    CREATE TABLE history_blocks (
                        model_id INTEGER NOT NULL,
                        serial TEXT NOT NULL,
                        block_key TEXT NOT NULL,
                        block_id INTEGER NOT NULL,
                        block_timestamp INTEGER NOT NULL,
                        payload_json TEXT NOT NULL,
                        PRIMARY KEY (model_id, serial, block_key)
                    )
                """)

                rows = db.execute(
                    """
                    SELECT model_id, serial, block_id,
                           block_timestamp, payload_json
                    FROM history_blocks_legacy
                    """
                ).fetchall()

                for row in rows:
                    block = json.loads(row["payload_json"])
                    key = self._block_key(row["model_id"], block)

                    db.execute(
                        """
                        INSERT OR REPLACE INTO history_blocks
                        (
                            model_id, serial, block_key,
                            block_id, block_timestamp, payload_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            row["model_id"],
                            row["serial"],
                            key,
                            row["block_id"],
                            row["block_timestamp"],
                            row["payload_json"],
                        ),
                    )

                db.execute("DROP TABLE history_blocks_legacy")

            if "record_key" not in record_columns:
                db.execute(
                    "ALTER TABLE history_records "
                    "RENAME TO history_records_legacy"
                )

                db.execute("""
                    CREATE TABLE history_records (
                        model_id INTEGER NOT NULL,
                        serial TEXT NOT NULL,
                        record_key TEXT NOT NULL,
                        block_timestamp INTEGER NOT NULL,
                        record_index INTEGER NOT NULL,
                        payload_json TEXT NOT NULL,
                        PRIMARY KEY (model_id, serial, record_key)
                    )
                """)

                rows = db.execute(
                    """
                    SELECT model_id, serial, block_timestamp,
                           record_index, payload_json
                    FROM history_records_legacy
                    """
                ).fetchall()

                for row in rows:
                    record = json.loads(row["payload_json"])
                    key = self._record_key(row["model_id"], record)

                    db.execute(
                        """
                        INSERT OR REPLACE INTO history_records
                        (
                            model_id, serial, record_key,
                            block_timestamp, record_index, payload_json
                        )
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            row["model_id"],
                            row["serial"],
                            key,
                            row["block_timestamp"],
                            row["record_index"],
                            row["payload_json"],
                        ),
                    )

                db.execute("DROP TABLE history_records_legacy")

            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_blocks_timestamp
                ON history_blocks (
                    model_id, serial, block_timestamp
                )
            """)

            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_records_timestamp
                ON history_records (
                    model_id, serial, block_timestamp
                )
            """)

    def _initialize_database(self):
        self.database_file.parent.mkdir(parents=True, exist_ok=True)

        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS devices (
                    model_id INTEGER NOT NULL,
                    serial TEXT NOT NULL,
                    device_json TEXT NOT NULL,
                    PRIMARY KEY (model_id, serial)
                );

                CREATE TABLE IF NOT EXISTS history_blocks (
                    model_id INTEGER NOT NULL,
                    serial TEXT NOT NULL,
                    block_id INTEGER NOT NULL,
                    block_timestamp INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (
                        model_id, serial, block_id, block_timestamp
                    )
                );

                CREATE TABLE IF NOT EXISTS history_records (
                    model_id INTEGER NOT NULL,
                    serial TEXT NOT NULL,
                    block_timestamp INTEGER NOT NULL,
                    record_index INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (
                        model_id, serial, block_timestamp, record_index
                    )
                );

                CREATE TABLE IF NOT EXISTS retrievals (
                    model_id INTEGER NOT NULL,
                    serial TEXT NOT NULL,
                    retrieval_json TEXT NOT NULL,
                    PRIMARY KEY (model_id, serial)
                );

                CREATE TABLE IF NOT EXISTS acp_responses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    model_id INTEGER NOT NULL,
                    serial TEXT NOT NULL,
                    response_timestamp TEXT,
                    source_key TEXT UNIQUE,
                    payload_json TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_acp_timestamp
                ON acp_responses (
                    model_id, serial, response_timestamp
                );
            """)

        self._migrate_history_tables()

    # --------------------------------------------------
    # Common history interface
    # --------------------------------------------------

    def has_history(self):
        if self.backend == "json":
            return self.history_file.exists()

        with self._connect() as db:
            row = db.execute(
                """
                SELECT 1 FROM devices
                WHERE model_id = ? AND serial = ?
                """,
                (self.model_id, self.serial),
            ).fetchone()

        return row is not None

    def load_history(self):
        """Return history using the existing JSON structure."""

        if self.backend == "json":
            if not self.history_file.exists():
                return None

            return json.loads(
                self.history_file.read_text(encoding="utf-8")
            )

        with self._connect() as db:
            device = db.execute(
                """
                SELECT device_json FROM devices
                WHERE model_id = ? AND serial = ?
                """,
                (self.model_id, self.serial),
            ).fetchone()

            if device is None:
                return None

            retrieval = db.execute(
                """
                SELECT retrieval_json FROM retrievals
                WHERE model_id = ? AND serial = ?
                """,
                (self.model_id, self.serial),
            ).fetchone()

            blocks = db.execute(
                """
                SELECT payload_json FROM history_blocks
                WHERE model_id = ? AND serial = ?
                ORDER BY block_timestamp, block_key
                """,
                (self.model_id, self.serial),
            ).fetchall()

            records = db.execute(
                """
                SELECT payload_json FROM history_records
                WHERE model_id = ? AND serial = ?
                ORDER BY block_timestamp, record_index
                """,
                (self.model_id, self.serial),
            ).fetchall()

        return {
            "device": json.loads(device["device_json"]),
            "retrieval": (
                json.loads(retrieval["retrieval_json"])
                if retrieval else None
            ),
            "blocks": [
                json.loads(row["payload_json"]) for row in blocks
            ],
            "records": [
                json.loads(row["payload_json"]) for row in records
            ],
        }

    def _save_history(self, result):
        """Persist a complete merged history result."""

        if self.backend == "json":
            self.storage_dir.mkdir(parents=True, exist_ok=True)
            temp_file = self.history_file.with_suffix(".tmp")

            temp_file.write_text(
                json.dumps(result, indent=2),
                encoding="utf-8",
            )
            temp_file.replace(self.history_file)
            return

        with self._connect() as db:
            db.execute(
                """
                INSERT OR REPLACE INTO devices
                (model_id, serial, device_json)
                VALUES (?, ?, ?)
                """,
                (
                    self.model_id,
                    self.serial,
                    json.dumps(result["device"]),
                ),
            )

            db.execute(
                """
                INSERT OR REPLACE INTO retrievals
                (model_id, serial, retrieval_json)
                VALUES (?, ?, ?)
                """,
                (
                    self.model_id,
                    self.serial,
                    json.dumps(result["retrieval"]),
                ),
            )

            db.execute(
                "DELETE FROM history_blocks "
                "WHERE model_id = ? AND serial = ?",
                (self.model_id, self.serial),
            )

            db.execute(
                "DELETE FROM history_records "
                "WHERE model_id = ? AND serial = ?",
                (self.model_id, self.serial),
            )

            db.executemany(
                """
                INSERT INTO history_blocks
                (
                    model_id, serial, block_key,
                    block_id, block_timestamp, payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        self.model_id,
                        self.serial,
                        self._block_key(self.model_id, block),
                        block["block_id"],
                        block["block_timestamp"],
                        json.dumps(block),
                    )
                    for block in result["blocks"]
                ],
            )

            db.executemany(
                """
                INSERT INTO history_records
                (
                    model_id, serial, record_key,
                    block_timestamp, record_index, payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        self.model_id,
                        self.serial,
                        self._record_key(self.model_id, record),
                        record["block_timestamp"],
                        record["index"],
                        json.dumps(record),
                    )
                    for record in result["records"]
                ],
            )

    def get_latest_history_block(self):
        history = self.load_history()

        if not history or not history.get("blocks"):
            return None

        return max(
            history["blocks"],
            key=lambda block: block["block_timestamp"],
        )

    # --------------------------------------------------
    # ACP storage
    # --------------------------------------------------

    def has_acp_responses(self):
        if self.backend == "json":
            return self.acp_file.exists()

        with self._connect() as db:
            row = db.execute(
                """
                SELECT 1 FROM acp_responses
                WHERE model_id = ? AND serial = ?
                LIMIT 1
                """,
                (self.model_id, self.serial),
            ).fetchone()

        return row is not None

    def append_acp_responses(self, responses, output_file=None):
        """Append ACP responses to the selected backend."""

        if not responses:
            return None

        if output_file is not None:
            path = Path(output_file)
            path.parent.mkdir(parents=True, exist_ok=True)

            with path.open("a", encoding="utf-8") as file:
                for response in responses:
                    file.write(json.dumps(response) + "\n")

            return path

        if self.backend == "json":
            self.acp_file.parent.mkdir(parents=True, exist_ok=True)

            with self.acp_file.open("a", encoding="utf-8") as file:
                for response in responses:
                    file.write(json.dumps(response) + "\n")

            return self.acp_file

        with self._connect() as db:
            db.executemany(
                """
                INSERT INTO acp_responses
                (
                    model_id, serial,
                    response_timestamp, payload_json
                )
                VALUES (?, ?, ?, ?)
                """,
                [
                    (
                        self.model_id,
                        self.serial,
                        response.get("response_timestamp"),
                        json.dumps(response),
                    )
                    for response in responses
                ],
            )

        return self.database_file

    def load_acp_responses(self):
        """Return ACP responses in their original JSON structure."""

        if self.backend == "json":
            if not self.acp_file.exists():
                return []

            with self.acp_file.open("r", encoding="utf-8") as file:
                return [
                    json.loads(line)
                    for line in file
                    if line.strip()
                ]

        with self._connect() as db:
            rows = db.execute(
                """
                SELECT payload_json FROM acp_responses
                WHERE model_id = ? AND serial = ?
                ORDER BY response_timestamp, id
                """,
                (self.model_id, self.serial),
            ).fetchall()

        return [
            json.loads(row["payload_json"])
            for row in rows
        ]

    # --------------------------------------------------
    # History merge
    # --------------------------------------------------

    @staticmethod
    def _without_collection_time(value):
        if isinstance(value, dict):
            return {
                key: HistoryStore._without_collection_time(item)
                for key, item in value.items()
                if key != "collected_at_utc"
            }

        if isinstance(value, list):
            return [
                HistoryStore._without_collection_time(item)
                for item in value
            ]

        return value

    def merge_and_save_history(self, new_blocks, device, retrieval):
        """Merge decoded history and report deduplication results."""

        existing = self.load_history() or {
            "blocks": [],
            "records": [],
        }

        existing_device = existing.get("device")

        if existing_device is not None:
            existing_model_id = existing_device.get("model_id")
            existing_serial = existing_device.get("serial")

            if (
                existing_model_id is not None
                and int(existing_model_id) != self.model_id
            ):
                raise ValueError(
                    "Existing history belongs to a different model. "
                    "Refusing to merge."
                )

            if (
                existing_serial is not None
                and str(existing_serial).strip() != self.serial
            ):
                raise ValueError(
                    "Existing history belongs to a different device. "
                    "Refusing to merge."
                )

        def valid_timestamp(value):
            return (
                isinstance(value, int)
                and not isinstance(value, bool)
                and value not in (0, 0xFFFFFFFF)
            )

        def valid_block(block):
            if not valid_timestamp(block.get("block_timestamp")):
                return False

            if (
                "series_start" in block
                and not valid_timestamp(block["series_start"])
            ):
                return False

            return True

        existing_blocks = [
            block for block in existing.get("blocks", [])
            if valid_block(block)
        ]

        existing_records = [
            record for record in existing.get("records", [])
            if (
                valid_timestamp(record.get("block_timestamp"))
                and (
                    "series_start" not in record
                    or valid_timestamp(record["series_start"])
                )
            )
        ]

        block_map = {
            self._block_key(self.model_id, block): block
            for block in existing_blocks
        }

        record_map = {
            self._record_key(self.model_id, record): record
            for record in existing_records
        }

        blocks_added = 0
        blocks_unchanged = 0
        blocks_updated = 0
        blocks_rejected = 0

        records_added = 0
        records_unchanged = 0
        records_updated = 0

        records_received = sum(
            len(block["records"]) for block in new_blocks
        )

        collection_time = self.timestamp()

        for incoming_block in new_blocks:
            if not valid_block(incoming_block):
                blocks_rejected += 1
                continue

            block = dict(incoming_block)
            block["collected_at_utc"] = collection_time

            block["records"] = [
                {
                    **record,
                    "collected_at_utc": collection_time,
                }
                for record in incoming_block["records"]
            ]

            block_key = self._block_key(self.model_id, block)
            existing_block = block_map.get(block_key)

            if existing_block is None:
                blocks_added += 1
            elif (
                self._without_collection_time(existing_block)
                == self._without_collection_time(block)
            ):
                blocks_unchanged += 1
            else:
                blocks_updated += 1

            block_map[block_key] = block

            for record in block["records"]:
                record_key = self._record_key(self.model_id, record)
                existing_record = record_map.get(record_key)

                if existing_record is None:
                    records_added += 1
                elif (
                    self._without_collection_time(existing_record)
                    == self._without_collection_time(record)
                ):
                    records_unchanged += 1
                else:
                    records_updated += 1

                record_map[record_key] = record

        blocks = sorted(
            block_map.values(),
            key=lambda block: block["block_timestamp"],
        )

        records = sorted(
            record_map.values(),
            key=lambda record: (
                record["block_timestamp"],
                record["index"],
            ),
        )

        result = {
            "device": device,
            "retrieval": {
                **retrieval,
                "last_fetched_at_utc": collection_time,
                "blocks_added": blocks_added,
                "blocks_unchanged": blocks_unchanged,
                "blocks_updated": blocks_updated,
                "blocks_rejected_invalid_timestamp": blocks_rejected,
                "records_received": records_received,
                "records_added": records_added,
                "records_unchanged": records_unchanged,
                "records_updated": records_updated,
                "total_blocks": len(blocks),
                "total_records": len(records),
            },
            "blocks": blocks,
            "records": records,
        }

        self._save_history(result)
        return result

    # --------------------------------------------------
    # Migration support
    # --------------------------------------------------

    def import_history_document(self, document):
        """Import or merge a JSON history document into SQLite."""

        if self.backend != "sqlite":
            raise ValueError(
                "import_history_document() requires the SQLite backend."
            )

        required = ("device", "retrieval", "blocks", "records")
        missing = [key for key in required if key not in document]

        if missing:
            raise ValueError(
                f"History document is missing required keys: {missing}"
            )

        if self.has_history():
            return self.merge_and_save_history(
                document["blocks"],
                document["device"],
                document["retrieval"],
            )

        self._save_history(document)
        return self.load_history()

    def import_acp_response(self, response, source_key):
        """Import one ACP response with a repeatable migration key."""

        if self.backend == "json":
            raise RuntimeError(
                "ACP import with source keys requires SQLite backend."
            )

        with self._connect() as db:
            db.execute(
                """
                INSERT OR IGNORE INTO acp_responses
                (
                    model_id, serial,
                    response_timestamp, source_key, payload_json
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    self.model_id,
                    self.serial,
                    response.get("response_timestamp"),
                    str(source_key),
                    json.dumps(response),
                ),
            )


#!/usr/bin/env python3
"""Read-only HTTP API for stored Airthings Wave data."""

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query

from HistoryStore import HistoryStore

API_TITLE = "Airthings API"
API_DESCRIPTION = "Read-only API for stored Airthings Wave data"
API_VERSION = "1.5.0"

PROJECT_DIR = Path(__file__).resolve().parent
DEVICES_FILE = PROJECT_DIR / "devices.json"
HISTORY_DIR = PROJECT_DIR / "history"


def load_registry():
    """Load the shared device registry."""

    if not DEVICES_FILE.exists():
        raise RuntimeError(
            f"Device registry not found: {DEVICES_FILE}"
        )

    with DEVICES_FILE.open("r", encoding="utf-8") as file:
        return json.load(file)


REGISTRY = load_registry()

STORAGE_BACKEND = str(
    REGISTRY.get("storage_backend", "json")
).strip().lower()

DATABASE_PATH = REGISTRY.get("database_path")

if DATABASE_PATH:
    DATABASE_PATH = Path(DATABASE_PATH)

    if not DATABASE_PATH.is_absolute():
        DATABASE_PATH = PROJECT_DIR / DATABASE_PATH

HistoryStore.configure(
    backend=STORAGE_BACKEND,
    database_path=DATABASE_PATH,
)

def utc_now():
    return datetime.now(timezone.utc).isoformat()


def load_devices():
    """Load registered devices."""

    return load_registry().get("devices", [])


def find_device(serial):
    """Find a registered device by serial number."""

    for device in load_devices():
        if str(device["serial"]) == str(serial):
            return device

    return None


def device_info(device):
    """Return public device metadata."""

    return {
        "serial": str(device["serial"]),
        "name": device.get("name", device["model"]),
        "model": device["model"],
        "model_id": device["model_id"],
        "mac": device.get("mac"),
    }

def get_store(device):
    """Return the configured HistoryStore for a device."""

    return HistoryStore(
        model_id=device["model_id"],
        serial=str(device["serial"]),
        storage_dir=HISTORY_DIR,
    )

def load_history(device):
    """Load stored sensor history and log backend and load performance."""

    store = get_store(device)

    started = time.perf_counter()
    started_at = datetime.now().astimezone().isoformat()

    source = (
        store.history_file
        if store.backend == "json"
        else store.database_file
    )

    logger.info(
        "HISTORY LOAD START | time=%s | backend=%s | device=%s | source=%s",
        started_at,
        store.backend.upper(),
        device["serial"],
        source,
    )

    try:
        if not store.has_history():
            elapsed = time.perf_counter() - started

            logger.warning(
                "HISTORY LOAD EMPTY | device=%s | elapsed=%.3fs",
                device["serial"],
                elapsed,
            )

            raise HTTPException(
                status_code=404,
                detail="No stored history for this device.",
            )

        history = store.load_history()

        if not history:
            elapsed = time.perf_counter() - started

            logger.warning(
                "HISTORY LOAD EMPTY | device=%s | elapsed=%.3fs",
                device["serial"],
                elapsed,
            )

            raise HTTPException(
                status_code=404,
                detail="No stored history for this device.",
            )

        elapsed = time.perf_counter() - started

        logger.info(
            "HISTORY LOAD COMPLETE | backend=%s | device=%s | "
            "blocks=%d | records=%d | elapsed=%.3fs",
            store.backend.upper(),
            device["serial"],
            len(history.get("blocks", [])),
            len(history.get("records", [])),
            elapsed,
        )

        return history

    except HTTPException:
        raise

    except Exception:
        elapsed = time.perf_counter() - started

        logger.exception(
            "HISTORY LOAD FAILED | backend=%s | device=%s | "
            "elapsed=%.3fs",
            store.backend.upper(),
            device["serial"],
            elapsed,
        )
        raise

def load_acp(device):
    """Load stored ACP responses through HistoryStore."""

    store = get_store(device)

    if not store.has_acp_responses():
        raise HTTPException(
            status_code=404,
            detail="No stored ACP history for this device.",
        )

    return store.load_acp_responses()


def parse_time(value):
    """Convert an ISO timestamp into a Unix timestamp."""

    try:
        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)

        return parsed.timestamp()

    except (ValueError, AttributeError):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid timestamp: {value}",
        )


def record_timestamp(record):
    """Return the individual reading timestamp, falling back to block time."""

    return record.get("timestamp") or record.get("block_timestamp")


app = FastAPI(
    title=API_TITLE,
    description=API_DESCRIPTION,
    version=API_VERSION,
)

logger = logging.getLogger(__name__)

logger.info(
    "Airthings API starting — storage backend: %s",
    STORAGE_BACKEND.upper(),
)
logger.info("History directory: %s", HISTORY_DIR)

if DATABASE_PATH:
    logger.info("Database path: %s", DATABASE_PATH)

@app.get("/health")
async def health():
    return {
        "status": "ok",
        "timestamp": utc_now(),
    }


@app.get("/api/devices")
async def get_devices():
    """List registered devices and available stored data."""

    devices = []

    for device in load_devices():
        store = get_store(device)

        devices.append({
            **device_info(device),
            "history_available": store.has_history(),
            "acp_available": store.has_acp_responses(),
        })

    return {"devices": devices}


@app.get("/api/devices/{serial}")
async def get_device(serial: str):
    """Return details for one registered device."""

    device = find_device(serial)

    if device is None:
        raise HTTPException(
            status_code=404,
            detail="Device not found.",
        )

    store = get_store(device)

    return {
        "device": {
            **device_info(device),
            "history_available": store.has_history(),
            "acp_available": store.has_acp_responses(),
        }
    }


@app.get("/api/devices/{serial}/history")
async def get_device_history(
    serial: str,
    start: str | None = None,
    end: str | None = None,
    limit: int = Query(default=1000, ge=1, le=10000),
    offset: int = Query(default=0, ge=0),
    order: Literal["asc", "desc"] = "asc",
):
    """
    Return stored history records.

    start: inclusive ISO timestamp
    end: exclusive ISO timestamp
    limit: maximum records returned
    offset: pagination offset
    """

    device = find_device(serial)

    if device is None:
        raise HTTPException(
            status_code=404,
            detail="Device not found.",
        )

    history = load_history(device)
    records = history.get("records", [])

    start_ts = parse_time(start) if start else None
    end_ts = parse_time(end) if end else None

    filtered = []

    for record in records:
        timestamp = record_timestamp(record)

        if timestamp is None:
            continue

        if start_ts is not None and timestamp < start_ts:
            continue

        if end_ts is not None and timestamp >= end_ts:
            continue

        filtered.append(record)

    filtered.sort(
        key=record_timestamp,
        reverse=(order == "desc"),
    )

    total = len(filtered)
    page = filtered[offset:offset + limit]

    return {
        "device": device_info(device),
        "total": total,
        "offset": offset,
        "limit": limit,
        "returned": len(page),
        "next_offset": (
            offset + len(page) if offset + len(page) < total else None
        ),
        "records": page,
    }


@app.get("/api/devices/{serial}/latest")
async def get_latest_readings(serial: str):
    """Return the most recent stored sensor record."""

    device = find_device(serial)

    if device is None:
        raise HTTPException(
            status_code=404,
            detail="Device not found.",
        )

    history = load_history(device)
    records = history.get("records", [])

    valid_records = [
        record for record in records
        if record_timestamp(record) is not None
    ]

    if not valid_records:
        raise HTTPException(
            status_code=404,
            detail="No valid stored readings for this device.",
        )

    latest = max(valid_records, key=record_timestamp)

    return {
        "device": device_info(device),
        "record": latest,
    }


@app.get("/api/devices/{serial}/blocks")
async def get_device_blocks(
    serial: str,
    limit: int = Query(default=1000, ge=1, le=10000),
    offset: int = Query(default=0, ge=0),
    order: Literal["asc", "desc"] = "asc",
):
    """Return stored history blocks."""

    device = find_device(serial)

    if device is None:
        raise HTTPException(
            status_code=404,
            detail="Device not found.",
        )

    history = load_history(device)
    blocks = history.get("blocks", [])

    blocks = sorted(
        blocks,
        key=lambda block: block["block_timestamp"],
        reverse=(order == "desc"),
    )

    total = len(blocks)
    page = blocks[offset:offset + limit]

    return {
        "device": device_info(device),
        "total": total,
        "offset": offset,
        "limit": limit,
        "returned": len(page),
        "next_offset": (
            offset + len(page) if offset + len(page) < total else None
        ),
        "blocks": page,
    }


@app.get("/api/devices/{serial}/retrieval")
async def get_retrieval_info(serial: str):
    """Return the latest history retrieval metadata."""

    device = find_device(serial)

    if device is None:
        raise HTTPException(
            status_code=404,
            detail="Device not found.",
        )

    history = load_history(device)

    return {
        "device": device_info(device),
        "retrieval": history.get("retrieval"),
    }


@app.get("/api/devices/{serial}/acp")
async def get_acp_history(
    serial: str,
    limit: int = Query(default=1000, ge=1, le=10000),
    offset: int = Query(default=0, ge=0),
    order: Literal["asc", "desc"] = "asc",
):
    """Return stored ACP responses."""

    device = find_device(serial)

    if device is None:
        raise HTTPException(
            status_code=404,
            detail="Device not found.",
        )

    responses = load_acp(device)

    responses.sort(
        key=lambda response: response["response_timestamp"],
        reverse=(order == "desc"),
    )

    total = len(responses)
    page = responses[offset:offset + limit]

    return {
        "device": device_info(device),
        "total": total,
        "offset": offset,
        "limit": limit,
        "returned": len(page),
        "next_offset": (
            offset + len(page) if offset + len(page) < total else None
        ),
        "responses": page,
    }


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        level=logging.INFO,
    )

    uvicorn.run(
        "AirthingsAPI:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        log_config=None,
    )

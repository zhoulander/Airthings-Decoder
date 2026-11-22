
#!/usr/bin/env python3
"""Read-only HTTP API for stored Airthings Wave history."""


import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query

PROJECT_DIR = Path(__file__).resolve().parent
DEVICES_FILE = PROJECT_DIR / "devices.json"
HISTORY_DIR = PROJECT_DIR / "history"


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def load_devices():
    with DEVICES_FILE.open("r", encoding="utf-8") as file:
        data = json.load(file)

    return [
        device for device in data["devices"]
        if device.get("enabled", False)
    ]


def find_device(serial):
    for device in load_devices():
        if str(device["serial"]) == str(serial):
            return device
    return None


def history_path(device):
    return HISTORY_DIR / (
        f"{device['model_id']}_{device['serial']}.json"
    )


def parse_time(value):
    """Convert an ISO timestamp into a Unix timestamp."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except (ValueError, AttributeError):
        raise HTTPException(
            status_code=400,
            detail=f"Invalid timestamp: {value}",
        )


app = FastAPI(
    title="Airthings API",
    description="Read-only API for stored Airthings Wave history",
    version="0.5.0",
)


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "timestamp": utc_now(),
    }


@app.get("/api/devices")
async def get_devices():
    """List configured devices and whether stored history exists."""

    devices = []

    for device in load_devices():
        path = history_path(device)

        devices.append({
            "serial": device["serial"],
            "name": device.get("name", device["model"]),
            "model": device["model"],
            "model_id": device["model_id"],
            "history_available": path.exists(),
        })

    return {"devices": devices}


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
            detail="Device not found or disabled",
        )

    path = history_path(device)

    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail="No stored history for this device",
        )

    with path.open("r", encoding="utf-8") as file:
        history = json.load(file)

    records = history.get("records", [])

    start_ts = parse_time(start) if start else None
    end_ts = parse_time(end) if end else None

    filtered = []

    for record in records:
        timestamp = record.get("timestamp")

        if timestamp is None:
            continue

        if start_ts is not None and timestamp < start_ts:
            continue

        if end_ts is not None and timestamp >= end_ts:
            continue

        filtered.append(record)

    filtered.sort(
        key=lambda record: record["timestamp"],
        reverse=(order == "desc"),
    )

    total = len(filtered)
    page = filtered[offset:offset + limit]

    return {
        "device": {
            "serial": device["serial"],
            "name": device.get("name", device["model"]),
            "model": device["model"],
            "model_id": device["model_id"],
        },
        "total": total,
        "offset": offset,
        "limit": limit,
        "returned": len(page),
        "next_offset": (
            offset + len(page) if offset + len(page) < total else None
        ),
        "records": page,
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
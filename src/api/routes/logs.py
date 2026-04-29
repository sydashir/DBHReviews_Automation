from __future__ import annotations

import json
from pathlib import Path

import csv
import io
from fastapi import APIRouter
from fastapi.responses import StreamingResponse

router = APIRouter(prefix="/api", tags=["logs"])

AUDIT_LOG = Path("data/audit_log.json")
RUN_CACHE = Path("data/run_cache")


@router.get("/logs")
async def get_logs():
    if not AUDIT_LOG.exists():
        return {"runs": []}
    try:
        data = json.loads(AUDIT_LOG.read_text())
        # Return newest first
        return {"runs": list(reversed(data))}
    except Exception:
        return {"runs": []}


@router.get("/logs/unmatched")
async def get_unmatched():
    if not AUDIT_LOG.exists():
        return {"unmatched": []}
    try:
        data = json.loads(AUDIT_LOG.read_text())
    except Exception:
        return {"unmatched": []}

    all_unmatched = []
    for run in data:
        for sender in run.get("unmatched_senders", []):
            all_unmatched.append({
                **sender,
                "run_id": run.get("run_id"),
                "month": run.get("month"),
            })

    # Deduplicate by phone
    seen = set()
    deduped = []
    for item in reversed(all_unmatched):
        phone = item.get("phone", "")
        if phone not in seen:
            seen.add(phone)
            deduped.append(item)

    return {"unmatched": deduped}


@router.get("/logs/export")
async def export_logs_csv():
    if not AUDIT_LOG.exists():
        data = []
    else:
        try:
            data = json.loads(AUDIT_LOG.read_text())
        except Exception:
            data = []

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Date", "Month", "Mode", "Messages Fetched", "Reviews Found", "Total Payout", "Status", "Errors"])
    for run in data:
        writer.writerow([
            run.get("started_at", "")[:10],
            run.get("month", ""),
            "Dry Run" if run.get("dry_run") else "Live Run",
            run.get("messages_fetched", ""),
            run.get("reviews_extracted", ""),
            f"${float(run.get('total_payout', 0)):.2f}" if run.get("total_payout") is not None else "",
            run.get("status", ""),
            len(run.get("errors", [])),
        ])

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=dbh_run_history.csv"},
    )


@router.get("/logs/{run_id}")
async def get_run_detail(run_id: str):
    if not AUDIT_LOG.exists():
        return {"run": None}
    try:
        data = json.loads(AUDIT_LOG.read_text())
    except Exception:
        return {"run": None}

    for run in data:
        if run.get("run_id") == run_id:
            return {"run": run}

    return {"run": None}

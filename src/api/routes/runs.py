from __future__ import annotations

import asyncio
import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import AsyncGenerator

from fastapi import APIRouter, HTTPException
from sse_starlette.sse import EventSourceResponse

from src.api.models import CommitRequest, RunRequest

router = APIRouter(prefix="/api", tags=["runs"])

_executor = ThreadPoolExecutor(max_workers=2)

# In-memory run state (keyed by run_id)
run_registry: dict[str, dict] = {}

# Concurrent run guard
_run_state_lock = threading.Lock()
_active_run: dict = {"active": False, "run_id": None, "started_at": None}

AUDIT_LOG = Path("data/audit_log.json")
RUN_CACHE = Path("data/run_cache")


def _append_audit(entry: dict) -> None:
    AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
    try:
        existing = json.loads(AUDIT_LOG.read_text()) if AUDIT_LOG.exists() else []
    except Exception:
        existing = []
    existing.append(entry)
    AUDIT_LOG.write_text(json.dumps(existing, indent=2, default=str))


def _save_run_cache(month: str, run_id: str, data: dict) -> None:
    RUN_CACHE.mkdir(parents=True, exist_ok=True)
    slug = month.replace(" ", "_")
    path = RUN_CACHE / f"{slug}_latest.json"
    data["run_id"] = run_id
    data["saved_at"] = datetime.utcnow().isoformat()
    path.write_text(json.dumps(data, indent=2, default=str))


@router.get("/run/active")
async def get_active_run():
    """Returns current run status — used by dashboard to block concurrent runs."""
    return {
        "active": _active_run["active"],
        "run_id": _active_run["run_id"],
        "started_at": _active_run["started_at"],
    }


@router.post("/run")
async def start_run(request: RunRequest):
    # Server-side CONFIRM guard for live runs
    if not request.dry_run and request.confirm_token != "CONFIRM":
        raise HTTPException(
            400,
            detail="Live run requires confirm_token='CONFIRM' in the request body.",
        )

    # Concurrent run guard
    with _run_state_lock:
        if _active_run["active"]:
            raise HTTPException(
                409,
                detail=(
                    f"A run is already in progress (run_id={_active_run['run_id']}). "
                    "Wait for it to complete before starting a new one."
                ),
            )
        run_id = str(uuid.uuid4())[:8]
        _active_run["active"] = True
        _active_run["run_id"] = run_id
        _active_run["started_at"] = datetime.utcnow().isoformat()

    loop = asyncio.get_event_loop()
    queue: asyncio.Queue = asyncio.Queue()

    run_registry[run_id] = {
        "queue": queue,
        "status": "running",
        "report": None,
        "month": request.month,
        "dry_run": request.dry_run,
        "started_at": _active_run["started_at"],
    }

    def _run_in_thread() -> None:
        from loguru import logger
        import src.utils.logger as _logger_module

        _orig_configure = _logger_module.configure_logger
        _sink_ids: list[int] = []

        def _sink(msg) -> None:
            record = msg.record
            loop.call_soon_threadsafe(queue.put_nowait, {
                "type": "log",
                "level": record["level"].name,
                "text": record["message"],
                "time": record["time"].strftime("%H:%M:%S"),
            })

        def _patched_configure(log_level: str = "INFO") -> None:
            _orig_configure(log_level)
            sid = logger.add(_sink, format="{message}", level="DEBUG", enqueue=False)
            _sink_ids.append(sid)

        _logger_module.configure_logger = _patched_configure

        try:
            from src.flows.monthly_run import run_monthly
            report = run_monthly(month=request.month, dry_run=request.dry_run)
            run_registry[run_id]["report"] = report
            run_registry[run_id]["status"] = "done"

            reviews_data = []
            for r in report.all_reviews:
                reviews_data.append({
                    "review": json.loads(r.model_dump_json()),
                    "staff_name": r.staff_id,
                })

            summary = {
                "run_id": run_id,
                "month": request.month,
                "dry_run": request.dry_run,
                "started_at": run_registry[run_id]["started_at"],
                "completed_at": datetime.utcnow().isoformat(),
                "messages_fetched": report.total_messages_fetched,
                "reviews_extracted": report.total_reviews_extracted,
                "matched_staff": len(report.staff_with_reviews),
                "unmatched_senders": report.unmatched_senders,
                "total_payout": report.total_payout_amount,
                "status": "completed",
                "errors": report.errors,
                "staff_with_reviews": report.staff_with_reviews,
                "reviews": reviews_data,
                "best_review_result": report.best_review_result,
            }
            _save_run_cache(request.month, run_id, summary)
            _append_audit(summary)

            loop.call_soon_threadsafe(queue.put_nowait, {
                "type": "done",
                "summary": {
                    "messages_fetched": report.total_messages_fetched,
                    "reviews_extracted": report.total_reviews_extracted,
                    "matched_staff": len(report.staff_with_reviews),
                    "unmatched": len(report.unmatched_senders),
                    "total_payout": report.total_payout_amount,
                    "errors": len(report.errors),
                    "dry_run": request.dry_run,
                },
            })
        except Exception as exc:
            import traceback
            run_registry[run_id]["status"] = "error"
            tb = traceback.format_exc()
            loop.call_soon_threadsafe(queue.put_nowait, {
                "type": "error",
                "message": str(exc),
                "traceback": tb,
            })
            _append_audit({
                "run_id": run_id,
                "month": request.month,
                "dry_run": request.dry_run,
                "started_at": run_registry[run_id]["started_at"],
                "completed_at": datetime.utcnow().isoformat(),
                "status": "error",
                "error": str(exc),
            })
        finally:
            with _run_state_lock:
                _active_run["active"] = False
                _active_run["run_id"] = None
                _active_run["started_at"] = None
            _logger_module.configure_logger = _orig_configure
            for sid in _sink_ids:
                try:
                    logger.remove(sid)
                except ValueError:
                    pass

    loop.run_in_executor(_executor, _run_in_thread)
    return {"run_id": run_id}


@router.get("/run/stream")
async def stream_run(run_id: str):
    if run_id not in run_registry:
        raise HTTPException(404, "Run not found")

    async def generator() -> AsyncGenerator:
        entry = run_registry[run_id]
        queue = entry["queue"]
        while True:
            try:
                msg = await asyncio.wait_for(queue.get(), timeout=60.0)
                yield json.dumps(msg)
                if msg.get("type") in ("done", "error"):
                    break
            except asyncio.TimeoutError:
                yield json.dumps({"type": "heartbeat"})

    return EventSourceResponse(generator())


@router.get("/run/status/{run_id}")
async def get_run_status(run_id: str):
    if run_id not in run_registry:
        raise HTTPException(404, "Run not found")
    entry = run_registry[run_id]
    return {
        "run_id": run_id,
        "status": entry["status"],
        "month": entry["month"],
        "dry_run": entry["dry_run"],
        "started_at": entry["started_at"],
    }


@router.post("/commit/{month}")
async def commit_dry_run(month: str, body: CommitRequest = None):
    if body is None:
        body = CommitRequest()

    slug = month.replace(" ", "_")
    cache_path = RUN_CACHE / f"{slug}_latest.json"
    if not cache_path.exists():
        raise HTTPException(404, f"No cached dry run found for {month}")

    try:
        cache = json.loads(cache_path.read_text())
    except Exception as exc:
        raise HTTPException(500, f"Failed to read cache: {exc}")

    if not cache.get("dry_run"):
        raise HTTPException(400, "Cached run was already a live run")

    # Load settings to determine sandbox vs production routing
    from src.api.routes.settings import _load as _load_settings
    settings = _load_settings()
    sandbox_mode: bool = settings.get("sandbox_mode", True)
    sandbox_sheet_id: str = settings.get("sandbox_sheet_id", "")

    # Require CONFIRM token for production commits
    if not sandbox_mode and body.confirm_token != "CONFIRM":
        raise HTTPException(
            400,
            detail="Production commit requires confirm_token='CONFIRM' in the request body.",
        )

    try:
        from src.config import load_config
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from src.clients import sheets_client
        from src.registry.staff_registry import StaffRegistry
        from src.writers.sheets_writer import write_review
        from src.models import ReviewEntry

        config = load_config()
        creds = Credentials.from_authorized_user_file(str(config.google_credentials_path))
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
        sheets_svc = sheets_client.build_service(creds)
        registry = StaffRegistry(config.staff_registry_path)
    except Exception as exc:
        raise HTTPException(500, f"Auth/config failed: {exc}")

    if sandbox_mode:
        from loguru import logger
        effective_sandbox_id = sandbox_sheet_id or config.sandbox_sheet_id
        logger.info(
            f"SANDBOX MODE: committing {month} to sandbox sheet {effective_sandbox_id}"
        )
    else:
        effective_sandbox_id = ""

    written = 0
    skipped = 0
    errors = []

    for item in cache.get("reviews", []):
        try:
            review = ReviewEntry(**item["review"])
            staff = registry.find_by_name(item["staff_name"])
            if not staff:
                skipped += 1
                continue
            success = write_review(
                sheets_svc, review, staff,
                dry_run=False,
                sandbox_mode=sandbox_mode,
                sandbox_sheet_id=effective_sandbox_id,
            )
            if success:
                written += 1
            else:
                skipped += 1
        except Exception as exc:
            errors.append(str(exc))

    cache["committed"] = True
    cache["committed_at"] = datetime.utcnow().isoformat()
    cache["commit_sandbox"] = sandbox_mode
    cache_path.write_text(json.dumps(cache, indent=2, default=str))

    return {
        "status": "committed",
        "sandbox_mode": sandbox_mode,
        "written": written,
        "skipped": skipped,
        "errors": errors,
    }

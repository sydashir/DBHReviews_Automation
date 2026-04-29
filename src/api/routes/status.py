from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from fastapi import APIRouter

router = APIRouter(prefix="/api", tags=["status"])
_executor = ThreadPoolExecutor(max_workers=3)
_CHECK_TIMEOUT = 5.0


def _load_creds():
    from src.config import load_config
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    config = load_config()
    creds = Credentials.from_authorized_user_file(str(config.google_credentials_path))
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    return creds, config


async def _run_check(fn):
    loop = asyncio.get_event_loop()
    return await asyncio.wait_for(loop.run_in_executor(_executor, fn), timeout=_CHECK_TIMEOUT)


@router.get("/status")
async def get_status():
    now = datetime.utcnow().isoformat() + "Z"
    results = []

    # Gmail API
    gmail_entry: dict = {"name": "Gmail API", "status": "error", "checked_at": now}
    def _check_gmail():
        creds, _ = _load_creds()
        from src.clients import gmail_client
        svc = gmail_client.build_service(creds)
        return svc.users().getProfile(userId="me").execute()

    try:
        profile = await _run_check(_check_gmail)
        gmail_entry["status"] = "connected"
        gmail_entry["detail"] = profile.get("emailAddress", "")
    except asyncio.TimeoutError:
        gmail_entry["error"] = "Check timed out — server may be slow"
    except FileNotFoundError:
        gmail_entry["error"] = "credentials.json not found — run setup_auth.py to re-authenticate"
        gmail_entry["needs_auth"] = True
    except Exception as exc:
        gmail_entry["error"] = str(exc)
    results.append(gmail_entry)

    # Sheets API
    sheets_entry: dict = {"name": "Google Sheets API", "status": "error", "checked_at": now}
    def _check_sheets():
        creds, config = _load_creds()
        from src.clients import sheets_client
        svc = sheets_client.build_service(creds)
        svc.spreadsheets().get(spreadsheetId=config.master_sheet_id).execute()
        return "ok"

    try:
        await _run_check(_check_sheets)
        sheets_entry["status"] = "connected"
        sheets_entry["detail"] = "Master sheet accessible"
    except asyncio.TimeoutError:
        sheets_entry["error"] = "Check timed out — server may be slow"
    except FileNotFoundError:
        sheets_entry["error"] = "credentials.json not found — run setup_auth.py to re-authenticate"
        sheets_entry["needs_auth"] = True
    except Exception as exc:
        sheets_entry["error"] = str(exc)
    results.append(sheets_entry)

    # Anthropic API
    anthropic_entry: dict = {"name": "Anthropic API", "status": "error", "checked_at": now}
    def _check_anthropic():
        import anthropic
        from src.config import load_config
        config = load_config()
        client = anthropic.Anthropic(api_key=config.anthropic_api_key)
        client.models.list()
        return config.anthropic_model_primary

    try:
        model = await _run_check(_check_anthropic)
        anthropic_entry["status"] = "connected"
        anthropic_entry["detail"] = f"Model: {model}"
    except asyncio.TimeoutError:
        anthropic_entry["error"] = "Check timed out"
    except Exception as exc:
        err = str(exc)
        if "credit" in err.lower() or "billing" in err.lower():
            anthropic_entry["error"] = "No credits remaining — top up your Anthropic account"
            anthropic_entry["no_credits"] = True
        elif "auth" in err.lower() or "invalid" in err.lower():
            anthropic_entry["error"] = "Invalid API key — check ANTHROPIC_API_KEY in .env"
        else:
            anthropic_entry["error"] = err
    results.append(anthropic_entry)

    return {"services": results}


@router.get("/last-run")
async def get_last_run():
    import json
    from pathlib import Path
    log_path = Path("data/audit_log.json")
    if not log_path.exists():
        return {"last_run": None}
    try:
        data = json.loads(log_path.read_text())
        if not data:
            return {"last_run": None}
        return {"last_run": data[-1]}
    except Exception:
        return {"last_run": None}

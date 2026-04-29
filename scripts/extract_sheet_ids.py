"""
Scans Gmail inbox of integrations@districtbehavioralhealth.com for onboarding
messages that contain Google Sheet URLs (payout tracker links sent to staff).
Fuzzy-matches extracted names to staff_registry.json and fills missing sheet IDs.

Run: python scripts/extract_sheet_ids.py [--dry-run]
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path

# ── path setup ────────────────────────────────────────────────────────────────
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from loguru import logger

REGISTRY_PATH = ROOT / "config" / "staff_registry.json"
UNMATCHED_PATH = ROOT / "data" / "unmatched_sheet_ids.json"

_SHEET_URL_RE = re.compile(
    r"https://docs\.google\.com/spreadsheets/d/([a-zA-Z0-9_\-]+)"
)
_GREETING_RE = re.compile(
    r"(?:Hi|Hey|Hello|Dear)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b",
    re.IGNORECASE,
)
_GMAIL_QUERIES = [
    "payout spreadsheet",
    "payout tracker",
    "payout sheet",
    "your payout",
    "spreadsheet",
]
MAX_RESULTS = 500


# ── Gmail helpers ─────────────────────────────────────────────────────────────

def _decode_body(payload: dict) -> str:
    """Recursively decode email body parts."""
    parts = payload.get("parts", [])
    if parts:
        return "\n".join(_decode_body(p) for p in parts)
    data = payload.get("body", {}).get("data", "")
    if not data:
        return ""
    try:
        return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="replace")
    except Exception:
        return ""


def _get_header(headers: list[dict], name: str) -> str:
    for h in headers:
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def _fetch_messages(gmail_svc, query: str, max_results: int) -> list[dict]:
    """Fetch all message stubs matching query, paginating as needed."""
    messages = []
    page_token = None
    while True:
        kwargs = {"userId": "me", "q": query, "maxResults": min(500, max_results - len(messages))}
        if page_token:
            kwargs["pageToken"] = page_token
        try:
            resp = gmail_svc.users().messages().list(**kwargs).execute()
        except Exception as exc:
            logger.warning(f"Gmail list failed for query '{query}': {exc}")
            break
        messages.extend(resp.get("messages", []))
        page_token = resp.get("nextPageToken")
        if not page_token or len(messages) >= max_results:
            break
    return messages


def _fetch_full_message(gmail_svc, msg_id: str) -> dict | None:
    try:
        return gmail_svc.users().messages().get(
            userId="me", id=msg_id, format="full"
        ).execute()
    except Exception as exc:
        logger.debug(f"Failed to fetch message {msg_id}: {exc}")
        return None


# ── Extraction logic ──────────────────────────────────────────────────────────

_SKIP_SUBJECTS = [
    "spreadsheet shared with you",
    "share request for",
    "has shared",
    "invited you to edit",
]

def _extract_from_message(msg: dict) -> list[dict]:
    """Return list of {sheet_id, name_hint, body_snippet, email_date}."""
    payload = msg.get("payload", {})
    headers = payload.get("headers", [])
    body = _decode_body(payload)
    subject = _get_header(headers, "subject").lower()
    date = _get_header(headers, "date")
    to_header = _get_header(headers, "to")
    subject_raw = _get_header(headers, "subject")

    # Skip Google Drive share-notification emails — not onboarding messages
    if any(p in subject for p in _SKIP_SUBJECTS):
        return []

    # Extract all sheet IDs from body + subject
    sheet_ids = list(dict.fromkeys(_SHEET_URL_RE.findall(body + " " + subject_raw)))
    if not sheet_ids:
        return []

    # Name hint: greeting in body > To header first name
    name_hint = ""
    m = _GREETING_RE.search(body)
    if m:
        name_hint = m.group(1).strip()
    elif to_header:
        # "Casey Coats <casey@...>" or "+16175551234"
        tm = re.match(r"([A-Za-z][A-Za-z\s]+?)\s*<", to_header)
        if tm:
            name_hint = tm.group(1).strip().split()[0]
        else:
            # phone → no name hint
            name_hint = ""

    snippet = (body[:200].replace("\n", " ").strip()) if body else ""

    return [
        {
            "sheet_id": sid,
            "name_hint": name_hint,
            "body_snippet": snippet,
            "email_date": date,
            "subject": subject,
        }
        for sid in sheet_ids
    ]


# ── Fuzzy matching ─────────────────────────────────────────────────────────────

def _fuzzy_match(name_hint: str, registry: list[dict], threshold: int = 70) -> list[tuple[int, str, int]]:
    """Return list of (registry_index, registry_name, score) above threshold."""
    if not name_hint:
        return []
    try:
        from rapidfuzz import fuzz
    except ImportError:
        # Fallback: simple startswith
        results = []
        hint_lower = name_hint.lower()
        for i, entry in enumerate(registry):
            for field in ("name", "display_name_master"):
                val = (entry.get(field) or "").lower()
                if val.startswith(hint_lower) or hint_lower in val:
                    results.append((i, entry["name"], 85))
                    break
        return results

    results = []
    for i, entry in enumerate(registry):
        best_score = 0
        for field in ("name", "display_name_master"):
            val = entry.get(field) or ""
            score = max(
                fuzz.token_sort_ratio(name_hint, val),
                fuzz.partial_ratio(name_hint, val.split("(")[0].strip()),
            )
            best_score = max(best_score, score)
        if best_score >= threshold:
            results.append((i, entry["name"], best_score))

    results.sort(key=lambda x: x[2], reverse=True)
    return results


# ── Interactive matcher ───────────────────────────────────────────────────────

def _interactive_match(unmatched: list[dict], registry: list[dict]) -> int:
    """Interactively assign unmatched sheet IDs to registry entries. Returns count matched."""
    if not unmatched:
        print("\n✅ No unmatched sheet IDs to review.")
        return 0

    print(f"\n{'─'*60}")
    print(f"INTERACTIVE MATCHER — {len(unmatched)} unmatched sheet URL(s)")
    print(f"{'─'*60}")

    matched = 0
    for item in unmatched:
        sid = item["sheet_id"]
        hint = item.get("name_hint") or "(no name hint)"
        snippet = item.get("body_snippet", "")[:120]

        print(f"\nUnmatched Sheet: {sid}")
        print(f"Name hint:       {hint}")
        print(f'Body preview:    "{snippet}..."')

        candidates = _fuzzy_match(hint, registry, threshold=50)[:3]
        if not candidates:
            # show first few names as fallback
            candidates = [(i, entry["name"], 0) for i, entry in enumerate(registry[:3])]

        print("\nBest registry matches:")
        for rank, (idx, name, score) in enumerate(candidates, 1):
            pct = f"{score}%" if score else "?"
            print(f"  {rank}. {name} — {pct}")
        print("  s. Skip")

        choice = input("\nEnter choice: ").strip().lower()
        if choice in ("s", "skip", ""):
            print("Skipped.")
            continue

        try:
            pick = int(choice) - 1
            if 0 <= pick < len(candidates):
                idx = candidates[pick][0]
                registry[idx]["individual_sheet_id"] = sid
                registry[idx]["individual_sheet_url"] = f"https://docs.google.com/spreadsheets/d/{sid}"
                print(f"✅ Assigned {sid} → {registry[idx]['name']}")
                matched += 1
        except (ValueError, IndexError):
            print("Invalid choice — skipped.")

    return matched


# ── Main ─────────────────────────────────────────────────────────────────────

def main(dry_run: bool = False, interactive: bool = True) -> None:
    from src.config import load_config
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    import google.auth.exceptions
    from src.clients import gmail_client

    config = load_config()
    creds = Credentials.from_authorized_user_file(str(config.google_credentials_path))
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except google.auth.exceptions.TransportError as exc:
            logger.error(f"Token refresh network error: {exc}")
            sys.exit(1)
        except google.auth.exceptions.RefreshError as exc:
            logger.error(f"Token refresh auth error: {exc}")
            sys.exit(1)

    gmail_svc = gmail_client.build_service(creds)

    # Load registry
    with open(REGISTRY_PATH) as f:
        registry: list[dict] = json.load(f)

    # Build set of already-known sheet IDs to avoid re-matching
    # Also exclude well-known system sheets (master, template, sandbox)
    system_ids = {
        config.master_sheet_id,
        getattr(config, "template_sheet_id", ""),
        getattr(config, "sandbox_sheet_id", ""),
    }
    known_ids = {e["individual_sheet_id"] for e in registry if e.get("individual_sheet_id")} | system_ids

    # Scan Gmail
    print("Scanning Gmail for onboarding messages with spreadsheet links...")
    seen_msg_ids: set[str] = set()
    all_extractions: list[dict] = []

    for query in _GMAIL_QUERIES:
        print(f"  Query: {query!r}")
        stubs = _fetch_messages(gmail_svc, query, MAX_RESULTS)
        print(f"    → {len(stubs)} message(s) found")
        for stub in stubs:
            mid = stub["id"]
            if mid in seen_msg_ids:
                continue
            seen_msg_ids.add(mid)
            msg = _fetch_full_message(gmail_svc, mid)
            if not msg:
                continue
            extracted = _extract_from_message(msg)
            all_extractions.extend(extracted)

    print(f"\nTotal emails scanned:  {len(seen_msg_ids)}")
    print(f"Total sheet URLs found: {len(all_extractions)}")

    # Dedupe by sheet_id (keep first occurrence)
    seen_sids: dict[str, dict] = {}
    for ex in all_extractions:
        sid = ex["sheet_id"]
        if sid not in seen_sids:
            seen_sids[sid] = ex

    unique_ids = list(seen_sids.values())
    print(f"Unique sheet IDs:      {len(unique_ids)}")

    # Separate new vs already-known
    new_ids = [x for x in unique_ids if x["sheet_id"] not in known_ids]
    print(f"New (not in registry): {len(new_ids)}")

    # Fuzzy match new IDs
    matched_count = 0
    unmatched: list[dict] = []
    UNMATCHED_PATH.parent.mkdir(parents=True, exist_ok=True)

    for item in new_ids:
        sid = item["sheet_id"]
        hint = item.get("name_hint", "")
        matches = _fuzzy_match(hint, registry, threshold=70)
        # Pick best match only if score >= 70 and staff doesn't already have this ID
        best = next(
            (m for m in matches if not registry[m[0]].get("individual_sheet_id")),
            None,
        )
        if best:
            idx, name, score = best
            registry[idx]["individual_sheet_id"] = sid
            registry[idx]["individual_sheet_url"] = f"https://docs.google.com/spreadsheets/d/{sid}"
            logger.info(f"MATCHED ({score}%): {name} → {sid}")
            matched_count += 1
        else:
            unmatched.append(item)
            logger.warning(f"UNMATCHED: {sid!r} (hint={hint!r})")

    print(f"\nAuto-matched: {matched_count}")
    print(f"Unmatched:    {len(unmatched)}")

    # Save unmatched
    if unmatched:
        UNMATCHED_PATH.write_text(json.dumps(unmatched, indent=2))
        print(f"Unmatched saved to: {UNMATCHED_PATH}")

    # Save registry
    if not dry_run and (matched_count > 0):
        with open(REGISTRY_PATH, "w") as f:
            json.dump(registry, f, indent=2)
        logger.info(f"Registry saved with {matched_count} new IDs")

    # Final stats
    with_id = sum(1 for e in registry if e.get("individual_sheet_id"))
    total = len(registry)
    missing = [e["name"] for e in registry if not e.get("individual_sheet_id")]

    print(f"\n{'═'*50}")
    print(f"✅ Sheet IDs matched:  {with_id} / {total}")
    print(f"⚠️  Unmatched URLs:    {len(unmatched)}")
    print(f"📋 Still missing:     {total - with_id}")
    if missing:
        print("   Missing staff:")
        for name in missing:
            print(f"     - {name}")
    print(f"{'═'*50}")

    # Interactive mode for unmatched
    if interactive and unmatched and sys.stdin.isatty():
        extra = _interactive_match(unmatched, registry)
        if extra > 0 and not dry_run:
            with open(REGISTRY_PATH, "w") as f:
                json.dump(registry, f, indent=2)
            with_id = sum(1 for e in registry if e.get("individual_sheet_id"))
            print(f"\n✅ Final: {with_id} / {total} staff have sheet IDs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Don't write changes")
    parser.add_argument("--no-interactive", action="store_true", help="Skip interactive matcher")
    args = parser.parse_args()
    main(dry_run=args.dry_run, interactive=not args.no_interactive)

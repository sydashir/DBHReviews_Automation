from __future__ import annotations

import sys
from pathlib import Path

import click
from loguru import logger


@click.group()
def cli() -> None:
    """DBH Review Payout Automation System"""
    from dotenv import load_dotenv
    load_dotenv(override=True)


@cli.command()
@click.option("--month", required=True, help="Month to process, e.g. 'Mar 2026'")
@click.option("--dry-run/--live", default=None, help="Override DRY_RUN env var")
def run(month: str, dry_run: bool | None) -> None:
    """Run the full monthly pipeline."""
    from src.flows.monthly_run import run_monthly
    report = run_monthly(month=month, dry_run=dry_run)
    click.echo(
        f"\nDone. Reviews={report.total_reviews_extracted} "
        f"Payout=${report.total_payout_amount:.2f} "
        f"Errors={len(report.errors)}"
    )
    if report.errors:
        sys.exit(1)


@cli.command("end-of-month")
@click.option("--month", required=True, help="Month to finalize, e.g. 'Mar 2026'")
@click.option("--dry-run/--live", default=True)
def end_of_month(month: str, dry_run: bool) -> None:
    """Freeze completed month tabs and create next-month tab."""
    from src.config import load_config
    from src.flows.end_of_month import finalize_month
    from src.models import MonthlyRunReport
    from datetime import datetime
    import uuid

    config = load_config()
    creds = _load_creds(config)

    from src.clients import gmail_client, sheets_client
    gmail_svc = gmail_client.build_service(creds)
    sheets_svc = sheets_client.build_service(creds)

    report = MonthlyRunReport(run_id=str(uuid.uuid4())[:8], month=month, started_at=datetime.utcnow())
    finalize_month(month=month, report=report, gmail_svc=gmail_svc, sheets_svc=sheets_svc, config=config, dry_run=dry_run)


@cli.command("auth-check")
def auth_check() -> None:
    """Verify all API credentials are working."""
    from src.config import load_config
    config = load_config()
    creds = _load_creds(config)

    from src.clients import gmail_client, sheets_client
    gmail_svc = gmail_client.build_service(creds)
    sheets_svc = sheets_client.build_service(creds)

    try:
        gmail_svc.users().getProfile(userId="me").execute()
        click.echo("✓ Gmail API")
    except Exception as exc:
        click.echo(f"✗ Gmail API: {exc}")

    try:
        sheets_svc.spreadsheets().get(spreadsheetId=config.master_sheet_id).execute()
        click.echo("✓ Sheets API — master sheet accessible")
    except Exception as exc:
        click.echo(f"✗ Sheets API: {exc}")

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=config.anthropic_api_key)
        client.models.list()
        click.echo("✓ Anthropic API")
    except Exception as exc:
        click.echo(f"✗ Anthropic API: {exc}")


@cli.command("gbp-check")
@click.option("--month", default=None, help="Month to preview, e.g. 'May 2026'. Defaults to current month.")
def gbp_check(month: str | None) -> None:
    """Test GBP API connectivity and preview reviews that would be pulled."""
    from src.config import load_config
    from src.flows.gbp_scanner import scan
    from src.registry.staff_registry import StaffRegistry
    from datetime import datetime

    config = load_config()
    registry = StaffRegistry(config.staff_registry_path)

    if not month:
        now = datetime.utcnow()
        month = now.strftime("%b %Y")

    click.echo(f"Scanning GBP profiles for {month} ...")
    results = scan(
        api_key=config.google_maps_api_key,
        registry=registry,
        month=month,
        run_id="gbp-check",
        profiles_path=config.project_root / "config" / "gbp_profiles.json",
    )
    if not results:
        click.echo("No attributed reviews found. Check logs above for details.")
        return
    click.echo(f"\nFound {len(results)} attributed reviews:")
    for review, staff in results:
        click.echo(
            f"  {staff.name:30s} | {review.reviewer_name:25s} | "
            f"{review.star_rating}★ | {review.facility_mentioned}"
        )


@cli.command("sync-registry")
def sync_registry() -> None:
    """Pull staff data from master sheet and update staff_registry.json."""
    from scripts.sync_staff_registry import sync
    from src.config import load_config
    config = load_config()
    creds = _load_creds(config)
    sync(config=config, creds=creds)


def _load_creds(config):
    import google.auth.exceptions
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    creds = Credentials.from_authorized_user_file(str(config.google_credentials_path))
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except google.auth.exceptions.TransportError as exc:
            logger.error(f"Token refresh failed (network error / HTTP 503): {exc}")
            raise
        except google.auth.exceptions.RefreshError as exc:
            logger.error(f"Token refresh failed (invalid credentials / HTTP 401): {exc}")
            raise
    return creds


if __name__ == "__main__":
    cli()

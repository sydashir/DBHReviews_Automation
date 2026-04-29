"""
Process historical months that were previously handled manually.
Useful for verifying accuracy against Rashid's manual entries.

Usage:
    python scripts/backfill_historical.py --month "Jan 2026" --dry-run
    python scripts/backfill_historical.py --month "Jan 2026" --dry-run --compare
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

sys.path.insert(0, str(Path(__file__).parent.parent))


@click.command()
@click.option("--month", required=True, help="Month to backfill, e.g. 'Jan 2026'")
@click.option("--dry-run/--live", default=True, help="Dry run mode (default: true)")
@click.option("--compare", is_flag=True, default=False, help="Compare output vs manual entries")
def backfill(month: str, dry_run: bool, compare: bool) -> None:
    """Backfill a historical month and optionally compare with manual records."""
    from src.flows.monthly_run import run_monthly

    click.echo(f"Backfilling {month} (dry_run={dry_run})")
    report = run_monthly(month=month, dry_run=dry_run)

    output_path = Path(f"/tmp/dbh_dry_run_{month.replace(' ', '_')}.json")
    output_path.write_text(
        json.dumps(
            {
                "run_id": report.run_id,
                "month": report.month,
                "total_reviews": report.total_reviews_extracted,
                "qualifying_reviews": report.total_qualifying_reviews,
                "total_payout": report.total_payout_amount,
                "staff_with_reviews": report.staff_with_reviews,
                "errors": report.errors,
            },
            indent=2,
        )
    )
    click.echo(f"Report saved: {output_path}")
    click.echo(f"Reviews extracted: {report.total_reviews_extracted}")
    click.echo(f"Qualifying reviews: {report.total_qualifying_reviews}")
    click.echo(f"Total payout: ${report.total_payout_amount:.2f}")

    if compare:
        click.echo("\nComparison mode: manually diff the output above against Rashid's entries in the individual staff sheets.")


if __name__ == "__main__":
    backfill()

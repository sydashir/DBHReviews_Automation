from __future__ import annotations

import shutil
import uuid
from datetime import datetime

import anthropic
from googleapiclient.discovery import Resource
from loguru import logger

from src.clients import gmail_client, sheets_client
from src.clients.anthropic_client import build_client
from src.config import Config, load_config
from src.flows import best_review, gbp_scanner
from src.api.routes.settings import _load as _load_settings
from src.models import AuditLogEntry, MessageType, MonthlyRunReport, ProcessedMessage, ReviewEntry
from src.processors import classifier, facility_validator, qualifier
from src.processors import vision_extractor, text_extractor
from src.registry.staff_registry import StaffRegistry
from src.utils.date_utils import format_sheet_date, gmail_date_format, month_tab_name, parse_month_range
from src.utils.logger import AuditLogger, configure_logger
from src.writers import sheets_writer


def run_monthly(month: str, dry_run: bool | None = None) -> MonthlyRunReport:
    config = load_config()
    if dry_run is not None:
        config = _override_dry_run(config, dry_run)

    configure_logger(config.log_level)
    logger.info(f"Starting monthly run: month={month} dry_run={config.dry_run}")

    run_id = str(uuid.uuid4())[:8]
    report = MonthlyRunReport(
        run_id=run_id,
        month=month,
        started_at=datetime.utcnow(),
    )

    creds = _load_credentials(config)
    gmail_svc = gmail_client.build_service(creds)
    sheets_svc = sheets_client.build_service(creds)

    from src.clients import drive_client
    drive_svc = drive_client.build_service(creds)

    anthropic_client = build_client(config.anthropic_api_key)
    logger.debug(f"DEBUG: Primary model in flow: {config.anthropic_model_primary}")
    registry = StaffRegistry(config.staff_registry_path)
    msg_classifier = classifier.MessageClassifier(config.spam_patterns_path)

    audit = AuditLogger(sheets_svc, config.audit_log_sheet_id, run_id)

    start_date, end_date = parse_month_range(month)
    start_str = gmail_date_format(start_date)
    end_str = gmail_date_format(end_date)

    settings = _load_settings()
    sandbox_mode: bool = settings.get("sandbox_mode", False)
    sandbox_sheet_id: str = config.sandbox_sheet_id

    monthly_counts: dict[str, int] = {}
    # Collect all (review, staff) pairs before writing — enables highest-payout dedup
    message_reviews: list[tuple[ReviewEntry, StaffMember]] = []

    run_completed = False
    try:
        # ── Phase 0: pull reviews directly from all GBP profiles ──
        gbp_results = gbp_scanner.scan(
            api_key=config.google_maps_api_key,
            registry=registry,
            month=month,
            run_id=run_id,
            profiles_path=config.project_root / "config" / "gbp_profiles.json",
        )
        for review, staff in gbp_results:
            review = qualifier.qualify(review, monthly_counts.get(staff.name, 0))
            if review.sub_total_payout > 0:
                monthly_counts[staff.name] = monthly_counts.get(staff.name, 0) + 1
            message_reviews.append((review, staff))
            if staff.name not in report.staff_with_reviews:
                report.staff_with_reviews.append(staff.name)
        logger.info(f"GBP scan added {len(gbp_results)} reviews to pipeline")

        # ── Phase 1: extract reviews from all messages (no sheet writes yet) ──
        for raw_msg in gmail_client.iter_voice_messages(gmail_svc, start_str, end_str):
            report.total_messages_fetched += 1
            processed = _process_message(
                raw_msg=raw_msg,
                gmail_svc=gmail_svc,
                sheets_svc=sheets_svc,
                drive_svc=drive_svc,
                anthropic_client=anthropic_client,
                registry=registry,
                msg_classifier=msg_classifier,
                config=config,
                run_id=run_id,
                monthly_counts=monthly_counts,
                report=report,
                audit=audit,
                dry_run=config.dry_run,
                month=month,
                sandbox_mode=sandbox_mode,
                sandbox_sheet_id=sandbox_sheet_id,
            )

            if processed is None:
                continue

            report.total_messages_processed += 1

            for review in processed.reviews_extracted:
                if processed.staff_member:
                    message_reviews.append((review, processed.staff_member))
                    if processed.staff_member.name not in report.staff_with_reviews:
                        report.staff_with_reviews.append(processed.staff_member.name)

        # ── Phase 2: deduplicate — keep highest-payout version per reviewer ──
        # Key: (staff_name, reviewer_name, date_str, facility, platform)
        # facility + platform included so same patient reviewing two GBP locations
        # (e.g. District Recovery Community AND RR) on the same day is NOT dropped.
        dedup_map: dict[tuple[str, str, str, str, str], tuple[ReviewEntry, StaffMember]] = {}
        for review, staff in message_reviews:
            date_str = format_sheet_date(review.review_date)
            key = (
                staff.name,
                review.reviewer_name,
                date_str,
                review.facility_mentioned or "",
                review.platform.value,
            )
            if key in dedup_map:
                kept_payout = dedup_map[key][0].sub_total_payout
                if review.sub_total_payout > kept_payout:
                    logger.info(
                        f"DEDUP upgrade: {review.reviewer_name} for {staff.name} "
                        f"[{review.platform.value}|{review.facility_mentioned or 'unknown'}] "
                        f"${kept_payout:.2f} → ${review.sub_total_payout:.2f}"
                    )
                    dedup_map[key] = (review, staff)
                else:
                    logger.info(
                        f"DEDUP discard: {review.reviewer_name} for {staff.name} "
                        f"[{review.platform.value}|{review.facility_mentioned or 'unknown'}] "
                        f"(kept ${kept_payout:.2f}, discarded ${review.sub_total_payout:.2f})"
                    )
            else:
                dedup_map[key] = (review, staff)

        # ── Phase 3: write the winning version of each review ──
        all_reviews: list[ReviewEntry] = []
        for review, staff in dedup_map.values():
            all_reviews.append(review)
            sheets_writer.write_review(
                sheets_svc, review, staff,
                dry_run=config.dry_run,
                sandbox_mode=sandbox_mode,
                sandbox_sheet_id=sandbox_sheet_id,
            )

        report.total_reviews_extracted = len(all_reviews)
        report.total_qualifying_reviews = sum(1 for r in all_reviews if r.sub_total_payout > 0)
        report.total_payout_amount = sum(r.sub_total_payout for r in all_reviews)
        report.all_reviews = all_reviews

        candidates = best_review.select_candidates(all_reviews)
        report.best_review_candidates = candidates

        br_result = best_review.select_best_review_with_ai(
            all_reviews, anthropic_client, model=config.best_review_model
        )
        if br_result:
            report.best_review_winner = br_result.winner
            report.best_review_result = br_result.to_dict()
            winner_staff = registry.find_by_name(br_result.winner.staff_id)
            winner_sheet_id = winner_staff.individual_sheet_id if winner_staff else ""
            # In sandbox mode route the winner write to the sandbox sheet
            if sandbox_mode and sandbox_sheet_id:
                winner_sheet_id = sandbox_sheet_id
            best_review.apply_winner(
                sheets_svc, br_result.winner, winner_sheet_id, month, dry_run=config.dry_run
            )
            sheets_writer.write_winner_to_master_sheet(
                sheets_svc, config.master_sheet_id, month,
                br_result.winner.staff_id, br_result.winner.reviewer_name,
                dry_run=config.dry_run,
            )
            best_review.send_notification_email(
                gmail_svc, br_result, month, config,
                total_payout=report.total_payout_amount,
                total_reviews=report.total_reviews_extracted,
            )

        run_completed = True

    except Exception as exc:
        logger.exception(f"Monthly run failed: {exc}")
        report.errors.append({"type": "fatal", "message": str(exc)})
        raise
    finally:
        # Completion flag in audit log — lets ops confirm the run finished cleanly
        audit.log(AuditLogEntry(
            run_id=run_id,
            action="run_completed" if run_completed else "run_failed",
            staff_name="SYSTEM",
            detail={
                "month": month,
                "total_reviews": report.total_reviews_extracted,
                "total_payout": report.total_payout_amount,
                "dry_run": config.dry_run,
                "completed": run_completed,
            },
            status="success" if run_completed else "error",
        ))
        report.completed_at = datetime.utcnow()
        audit.flush()
        _cleanup_temp(config)

    logger.info(
        f"Monthly run complete: month={month} reviews={report.total_reviews_extracted} "
        f"payout=${report.total_payout_amount:.2f} errors={len(report.errors)}"
    )
    return report


def _process_message(
    raw_msg: dict,
    gmail_svc: Resource,
    sheets_svc: Resource,
    drive_svc: Resource,
    anthropic_client: anthropic.Anthropic,
    registry: StaffRegistry,
    msg_classifier: classifier.MessageClassifier,
    config: Config,
    run_id: str,
    monthly_counts: dict[str, int],
    report: MonthlyRunReport,
    audit: AuditLogger,
    dry_run: bool,
    month: str,
    sandbox_mode: bool,
    sandbox_sheet_id: str,
) -> ProcessedMessage | None:
    msg_id = raw_msg["id"]
    received_at = gmail_client.parse_received_at(raw_msg)
    body_text, attachments = gmail_client.extract_body_and_attachments(raw_msg)

    sender_phone = gmail_client.parse_sender_phone(raw_msg)
    if not sender_phone:
        logger.debug(f"Could not parse sender phone from message {msg_id}")
        return None

    is_known = registry.is_known_phone(sender_phone)
    msg_type = msg_classifier.classify(body_text, bool(attachments), sender_phone, is_known)

    if msg_type == MessageType.SPAM:
        report.total_spam_filtered += 1
        logger.debug(f"Spam filtered: {sender_phone}")
        return None

    if msg_type == MessageType.NOISE:
        report.total_noise_filtered += 1
        logger.debug(f"Noise filtered: {sender_phone}")
        return None

    if msg_type == MessageType.ONBOARDING:
        logger.info(f"unmatched_sender: {sender_phone} — not in registry, logging and skipping")
        audit.log(AuditLogEntry(
            run_id=run_id,
            action="unmatched_sender",
            staff_name="UNKNOWN",
            detail={"phone": sender_phone, "msg_id": msg_id},
            source_message_id=msg_id,
            status="warning",
        ))
        report.unmatched_senders.append({
            "phone": sender_phone,
            "msg_id": msg_id,
            "received_at": received_at.isoformat(),
        })
        return None

    staff = registry.find_by_phone(sender_phone)
    if not staff:
        logger.warning(f"Known phone {sender_phone} not found in registry — skipping")
        return None

    processed = ProcessedMessage(
        gmail_message_id=msg_id,
        sender_phone=sender_phone,
        received_at=received_at,
        message_type=msg_type,
        staff_member=staff,
    )

    # Pre-populate monthly count from the sheet the first time we see this staff
    # member. This ensures the 15-cap is accurate even on a re-run of the same month.
    if staff.name not in monthly_counts and not dry_run:
        tab = month_tab_name(received_at)
        sheet_id = sandbox_sheet_id if (sandbox_mode and sandbox_sheet_id) else staff.individual_sheet_id
        if sheet_id:
            existing = sheets_writer.count_paid_rows_in_tab(sheets_svc, sheet_id, tab)
            monthly_counts[staff.name] = existing
            if existing:
                logger.info(
                    f"Pre-loaded {existing} existing paid rows for {staff.name} "
                    f"in '{tab}' (cap protection on re-run)"
                )
        else:
            monthly_counts[staff.name] = 0
    elif staff.name not in monthly_counts:
        monthly_counts[staff.name] = 0

    staff_count = monthly_counts.get(staff.name, 0)

    if msg_type == MessageType.IMAGE_REVIEW:
        for att_meta in attachments[:config.max_attachments_per_message]:
            try:
                att_bytes = gmail_client.download_attachment(gmail_svc, msg_id, att_meta["attachment_id"])
            except Exception as exc:
                logger.error(f"Failed to download attachment {att_meta['attachment_id']}: {exc}")
                continue

            reviews = vision_extractor.extract(
                image_bytes=att_bytes,
                client=anthropic_client,
                config=config,
                received_at=received_at,
                staff_id=staff.name,
                run_id=run_id,
                source_message_id=msg_id,
                source_attachment_id=att_meta["attachment_id"],
            )

            for review in reviews:
                fv = facility_validator.validate(review.facility_mentioned, staff.facility)
                if not fv.match and fv.note:
                    logger.debug(f"Facility mismatch for {staff.name}: {fv.note}")
                review = review.model_copy(update={"facility_match": fv.match})
                review = qualifier.qualify(review, staff_count)
                if review.sub_total_payout > 0:
                    staff_count += 1
                monthly_counts[staff.name] = staff_count
                processed.reviews_extracted.append(review)

    elif msg_type == MessageType.TEXT_REVIEW:
        review = text_extractor.extract(
            body=body_text,
            client=anthropic_client,
            config=config,
            received_at=received_at,
            staff_id=staff.name,
            run_id=run_id,
            source_message_id=msg_id,
        )
        if review:
            review = qualifier.qualify(review, staff_count)
            if review.sub_total_payout > 0:
                staff_count += 1
            monthly_counts[staff.name] = staff_count
            processed.reviews_extracted.append(review)

    audit.log(AuditLogEntry(
        run_id=run_id,
        action="message_processed",
        staff_name=staff.name,
        detail={
            "msg_type": msg_type.value,
            "reviews": len(processed.reviews_extracted),
            "payout": sum(r.sub_total_payout for r in processed.reviews_extracted),
        },
        source_message_id=msg_id,
        status="success" if not processed.error else "error",
    ))

    return processed


def _load_credentials(config: Config):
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


def _override_dry_run(config: Config, dry_run: bool) -> Config:
    import dataclasses
    fields = {f.name: getattr(config, f.name) for f in dataclasses.fields(config) if f.name != "dry_run"}
    return Config(**fields, dry_run=dry_run)


def _cleanup_temp(config: Config) -> None:
    try:
        shutil.rmtree(config.temp_attachment_dir, ignore_errors=True)
        config.temp_attachment_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        logger.warning(f"Temp cleanup failed: {exc}")

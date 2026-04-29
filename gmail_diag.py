#!/usr/bin/env python3
"""Gmail diagnostic — checks Google Voice forwarding status."""
from dotenv import load_dotenv
load_dotenv()

import os
from collections import defaultdict
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from src.clients import gmail_client

creds_path = os.getenv("GOOGLE_CREDENTIALS_PATH")
if not creds_path:
    print("ERROR: GOOGLE_CREDENTIALS_PATH not set in .env")
    raise SystemExit(1)

creds = Credentials.from_authorized_user_file(creds_path)
if creds.expired and creds.refresh_token:
    creds.refresh(Request())

service = gmail_client.build_service(creds)

queries = [
    "from:@txt.voice.google.com",
    "from:voice-noreply@google.com",
    "from:txt.voice.google.com",
    "subject:New text message",
]

print("=== QUERYING GMAIL FOR GOOGLE VOICE MESSAGES ===\n")
for q in queries:
    result = service.users().messages().list(userId="me", q=q, maxResults=200).execute()
    count = len(result.get("messages", []))
    print(f"  {q!r}: {count} messages")

print()
print("=== DEEP DIVE: from:@txt.voice.google.com ===")
result = service.users().messages().list(userId="me", q="from:@txt.voice.google.com", maxResults=200).execute()
messages = result.get("messages", [])
print(f"Total found: {len(messages)}")

if not messages:
    print("\nZERO messages found. Forwarding may not be active yet.")
    raise SystemExit(0)

by_month = defaultdict(int)
with_attachments = 0
phones_seen = defaultdict(int)

for stub in messages:
    full = service.users().messages().get(userId="me", id=stub["id"], format="full").execute()
    received_at = gmail_client.parse_received_at(full)
    month_key = received_at.strftime("%Y-%m")
    by_month[month_key] += 1
    phone = gmail_client.parse_sender_phone(full)
    if phone:
        phones_seen[phone] += 1
    body, attachments = gmail_client.extract_body_and_attachments(full)
    if attachments:
        with_attachments += 1

print("\n=== BY MONTH ===")
for month in sorted(by_month.keys()):
    print(f"  {month}: {by_month[month]} messages")

print(f"\nMessages with image attachments: {with_attachments}")
print(f"Messages without attachments:    {len(messages) - with_attachments}")

print("\n=== TOP SENDER PHONES ===")
for phone, count in sorted(phones_seen.items(), key=lambda x: -x[1])[:20]:
    print(f"  {phone}: {count} messages")

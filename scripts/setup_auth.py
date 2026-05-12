"""One-time OAuth 2.0 setup. Run this once to generate credentials/credentials.json."""

from __future__ import annotations

import json
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/business.manage",
]

CLIENT_SECRET = Path("credentials/client_secret.json")
OUTPUT = Path("credentials/credentials.json")


def setup() -> None:
    if not CLIENT_SECRET.exists():
        print(f"ERROR: {CLIENT_SECRET} not found.")
        print("Download it from Google Cloud Console → APIs & Services → Credentials → OAuth 2.0 Client IDs")
        return

    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
    creds = flow.run_local_server(port=0)

    OUTPUT.write_text(creds.to_json())
    print(f"Auth complete. Credentials saved to {OUTPUT}")
    print("Never commit this file to git.")


if __name__ == "__main__":
    setup()

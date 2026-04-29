from __future__ import annotations

from googleapiclient.discovery import Resource
from loguru import logger


def build_service(creds) -> Resource:
    from googleapiclient.discovery import build
    return build("drive", "v3", credentials=creds)


def copy_file(service: Resource, file_id: str, new_name: str) -> dict:
    result = service.files().copy(
        fileId=file_id,
        body={"name": new_name},
        fields="id,name,webViewLink",
    ).execute()
    logger.info(f"Copied file '{new_name}' -> id={result['id']}")
    return result


def share_file(service: Resource, file_id: str, email: str, role: str = "reader") -> None:
    service.permissions().create(
        fileId=file_id,
        body={"type": "user", "role": role, "emailAddress": email},
        sendNotificationEmail=True,
    ).execute()
    logger.info(f"Shared file {file_id} with {email} as {role}")


def get_file_metadata(service: Resource, file_id: str) -> dict:
    return service.files().get(
        fileId=file_id,
        fields="id,name,webViewLink",
    ).execute()

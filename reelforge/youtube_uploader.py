from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


@dataclass
class YouTubeUploadResult:
    video_path: str
    youtube_video_id: str
    title: str
    privacy_status: str
    uploaded_at: str
    watch_url: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _import_google_libs():
    try:
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
    except ImportError as exc:
        raise RuntimeError(
            "YouTube upload dependencies are not installed. Run: "
            "pip install google-api-python-client google-auth-oauthlib google-auth-httplib2"
        ) from exc
    return Credentials, InstalledAppFlow, Request, build, MediaFileUpload


def get_youtube_service(
    client_secrets_file: str | Path = "client_secrets.json",
    token_file: str | Path = "youtube_token.json",
):
    Credentials, InstalledAppFlow, Request, build, _ = _import_google_libs()
    client_secrets_file = Path(client_secrets_file)
    token_file = Path(token_file)

    if not client_secrets_file.exists():
        raise FileNotFoundError(
            f"Missing {client_secrets_file}. Create an OAuth Desktop client in Google Cloud, "
            "download the JSON, and save it as client_secrets.json in the project folder."
        )

    creds = None
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets_file), SCOPES)
            creds = flow.run_local_server(port=0)
        token_file.write_text(creds.to_json(), encoding="utf-8")

    return build("youtube", "v3", credentials=creds)


def upload_video_to_youtube(
    video_path: str | Path,
    *,
    title: str,
    description: str = "",
    tags: Optional[Iterable[str]] = None,
    privacy_status: str = "private",
    category_id: str = "22",
    made_for_kids: bool = False,
    client_secrets_file: str | Path = "client_secrets.json",
    token_file: str | Path = "youtube_token.json",
) -> YouTubeUploadResult:
    _, _, _, _, MediaFileUpload = _import_google_libs()
    video_path = Path(video_path)
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    service = get_youtube_service(client_secrets_file, token_file)
    body = {
        "snippet": {
            "title": title[:100] if title else video_path.stem[:100],
            "description": description or "",
            "tags": [tag.strip() for tag in (tags or []) if str(tag).strip()],
            "categoryId": str(category_id or "22"),
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": bool(made_for_kids),
        },
    }

    media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True)
    request = service.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"Upload progress: {int(status.progress() * 100)}%")

    video_id = response.get("id", "")
    return YouTubeUploadResult(
        video_path=str(video_path),
        youtube_video_id=video_id,
        title=body["snippet"]["title"],
        privacy_status=privacy_status,
        uploaded_at=datetime.now().isoformat(timespec="seconds"),
        watch_url=f"https://www.youtube.com/watch?v={video_id}" if video_id else "",
    )


def save_upload_results(results: List[YouTubeUploadResult], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps([r.to_dict() for r in results], indent=2), encoding="utf-8")
    return path

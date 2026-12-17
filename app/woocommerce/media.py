"""Upload product photos to WordPress media (needs an application password)."""

from __future__ import annotations

import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import httpx

from app.core.settings import get_settings


@dataclass
class UploadedMedia:
    media_id: int
    source_url: str


class WordPressMediaClient:
    def __init__(self, base_url: str, username: str, app_password: str, *, timeout: float = 120.0):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.app_password = app_password
        self.timeout = timeout

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.username and self.app_password)

    def upload(self, file_path: str | Path, *, title: Optional[str] = None) -> UploadedMedia:
        if not self.configured:
            raise RuntimeError(
                "WordPress media upload is not configured. "
                "Set WP_USERNAME and WP_APP_PASSWORD in .env."
            )
        path = Path(file_path)
        data = path.read_bytes()
        mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
        headers = {
            "Content-Disposition": f'attachment; filename="{path.name}"',
            "Content-Type": mime,
        }
        with httpx.Client(timeout=self.timeout) as client:
            res = client.post(
                f"{self.base_url}/wp-json/wp/v2/media",
                content=data,
                headers=headers,
                auth=(self.username, self.app_password),
            )
        if res.status_code >= 300:
            raise RuntimeError(f"WordPress media upload failed ({res.status_code}): {res.text[:300]}")
        body = res.json()
        media_id = int(body["id"])
        source_url = str(body.get("source_url") or "")
        if title:
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    client.post(
                        f"{self.base_url}/wp-json/wp/v2/media/{media_id}",
                        json={"title": title, "alt_text": title},
                        auth=(self.username, self.app_password),
                    )
            except Exception:  # noqa: BLE001 — cosmetic only
                pass
        return UploadedMedia(media_id=media_id, source_url=source_url)


def create_media_client() -> WordPressMediaClient:
    s = get_settings()
    return WordPressMediaClient(s.wc_base_url, s.wp_username, s.wp_app_password)

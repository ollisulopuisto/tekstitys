"""Talking to the review portal (portal/ in this repo) as its editor.

Plain urllib: a handful of JSON calls and one streamed upload, run from a
worker thread by the window.
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

CHUNK = 1024 * 1024


class PortalError(RuntimeError):
    pass


def _origin(url: str) -> tuple:
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    port = parts.port or {"http": 80, "https": 443}.get(scheme)
    return scheme, parts.hostname, port


class _SameServerOnly(urllib.request.HTTPRedirectHandler):
    """urllib sends every header along with a redirect, the admin token too.
    So a redirect may only lead to the same server."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if _origin(newurl) != _origin(req.full_url):
            host = urllib.parse.urlsplit(newurl).netloc
            raise PortalError(
                f"The portal sends on to another address ({host})."
                " Check the portal address in Settings."
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Portal:
    def __init__(self, url: str, token: str, timeout: float = 30.0):
        clean_url = url.rstrip("/")
        # Validate scheme and host to prevent SSRF or arbitrary local file access (e.g. file://).
        parts = urllib.parse.urlsplit(clean_url)
        if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
            raise PortalError("Portal URL must be an http or https address.")
        self.url = clean_url
        self.token = token
        self.timeout = timeout
        self._opener = urllib.request.build_opener(_SameServerOnly)

    def _request(
        self,
        method: str,
        path: str,
        body: Any = None,
        data: Any = None,
        headers: dict | None = None,
    ):
        all_headers = {"Authorization": f"Bearer {self.token}", **(headers or {})}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            all_headers["Content-Type"] = "application/json"
        # Enforce same-origin relative endpoints to prevent token leakage or SSRF.
        parts = urllib.parse.urlsplit(path)
        full_url = (
            path
            if parts.scheme or parts.netloc
            else urllib.parse.urljoin(self.url + "/", path)
        )
        base_parts = urllib.parse.urlsplit(self.url)
        target_parts = urllib.parse.urlsplit(full_url)
        if (
            target_parts.scheme.lower() != base_parts.scheme.lower()
            or target_parts.netloc.lower() != base_parts.netloc.lower()
        ):
            raise PortalError(f"Request path must be relative to {self.url}")
        request = urllib.request.Request(
            full_url, data=data, method=method, headers=all_headers
        )
        try:
            return self._opener.open(request, timeout=self.timeout)
        except urllib.error.HTTPError as err:
            try:
                reason = json.load(err).get("error") or err.reason
            except ValueError:
                reason = err.reason
            if err.code == 401:
                reason = "the portal refused the admin token"
            raise PortalError(f"Portal: {reason} ({err.code})") from err
        except (urllib.error.URLError, OSError) as err:
            raise PortalError(f"Can't reach the portal at {self.url}: {err}") from err

    def _json(self, method: str, path: str, body: Any = None) -> Any:
        with self._request(method, path, body=body) as response:
            return json.load(response)

    def series(self) -> list[dict]:
        """Every series with its episodes (id, title), for picking where to publish."""
        return self._json("GET", "/api/admin/series")

    def publish(
        self,
        series: str,
        episode: str,
        label: str,
        filename: str,
        captions: dict | None,
    ) -> dict:
        """Make the video's place (series and episode made when new); upload next."""
        return self._json(
            "POST",
            "/api/admin/publish",
            {
                "series": series,
                "episode": episode,
                "label": label,
                "filename": filename,
                "captions": captions,
            },
        )

    def upload(
        self,
        upload_url: str,
        path: str,
        progress: Callable[[float], None] | None = None,
    ) -> None:
        size = os.path.getsize(path)

        def chunks():
            sent = 0
            with open(path, "rb") as f:
                while block := f.read(CHUNK):
                    sent += len(block)
                    if progress:
                        progress(sent / size if size else 1.0)
                    yield block

        # Uploads of a big render take longer than any JSON call.
        saved, self.timeout = self.timeout, max(self.timeout, 600.0)
        try:
            with self._request(
                "PUT",
                upload_url,
                data=chunks(),
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(size),
                },
            ):
                pass
        finally:
            self.timeout = saved

    def latest_captions(self, video_id: int) -> dict:
        """The video's newest captions: the client's corrections, if any came."""
        return self._json("GET", f"/api/admin/videos/{video_id}/captions")

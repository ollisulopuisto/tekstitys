"""Talking to the review portal (portal/ in this repo) as its editor.

Plain urllib: a handful of JSON calls and one streamed upload, run from a
worker thread by the window.
"""

import http.client
import ipaddress
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

CHUNK = 1024 * 1024


class PortalError(RuntimeError):
    """Whatever went wrong with the portal, in words for the user. Nothing else is
    raised for what a server says, however odd."""


def _on_this_computer(host: str | None) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def _origin(url: str) -> tuple:
    parts = urllib.parse.urlsplit(url)
    scheme = parts.scheme.lower()
    port = parts.port or {"http": 80, "https": 443}.get(scheme)
    return scheme, parts.hostname, port


class _SameServerOnly(urllib.request.HTTPRedirectHandler):
    """urllib sends every header along with a redirect, the admin token too.
    So a redirect may only lead to the same server."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            elsewhere = _origin(newurl) != _origin(req.full_url)
            host = urllib.parse.urlsplit(newurl).netloc
        except ValueError:
            elsewhere, host = True, newurl[:80]
        if elsewhere:
            raise PortalError(
                f"The portal sends on to another address ({host})."
                " Check the portal address in Settings."
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Portal:
    def __init__(self, url: str, token: str, timeout: float = 30.0):
        clean_url = url.rstrip("/")
        # Validate scheme and host to prevent SSRF or arbitrary local file access (e.g. file://).
        try:
            scheme, host, _port = _origin(clean_url)
        except ValueError:
            scheme = host = None
        if scheme not in ("http", "https") or not host:
            raise PortalError("Portal URL must be an http or https address.")
        if scheme == "http" and not _on_this_computer(host):
            raise PortalError(
                "The portal's address must start with https:// so that nobody on"
                " the way can read the admin token."
            )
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
        try:
            full_url = urllib.parse.urljoin(self.url + "/", path)
            elsewhere = _origin(full_url) != _origin(self.url)
        except ValueError:
            elsewhere = True
        if elsewhere:
            raise PortalError(f"Request path must be relative to {self.url}")
        request = urllib.request.Request(
            full_url, data=data, method=method, headers=all_headers
        )
        try:
            return self._opener.open(request, timeout=self.timeout)
        except urllib.error.HTTPError as err:
            reason = err.reason
            try:
                said = json.load(err)
                if isinstance(said, dict) and isinstance(said.get("error"), str):
                    reason = said["error"] or reason
            except (ValueError, RecursionError, OSError, http.client.HTTPException):
                pass  # not the portal's own error; the status says enough
            if err.code == 401:
                reason = "the portal refused the admin token"
            raise PortalError(f"Portal: {reason} ({err.code})") from err
        except (OSError, http.client.HTTPException, ValueError) as err:
            raise PortalError(f"Can't reach the portal at {self.url}: {err}") from err

    def _json(self, method: str, path: str, body: Any = None) -> Any:
        try:
            with self._request(method, path, body=body) as response:
                return json.load(response)
        except (OSError, http.client.HTTPException) as err:
            raise PortalError(f"The portal's answer was cut off: {err}") from err
        except (ValueError, RecursionError) as err:
            raise self._odd() from err

    def _odd(self) -> PortalError:
        return PortalError(
            f"{self.url} did not answer as the portal does."
            " Check the portal address in Settings."
        )

    def series(self) -> list[dict]:
        """Every series with its episodes (id, title), for picking where to publish."""

        def titled(items: Any) -> bool:
            return isinstance(items, list) and all(
                isinstance(item, dict) and isinstance(item.get("title"), str)
                for item in items
            )

        found = self._json("GET", "/api/admin/series")
        if not titled(found) or not all(titled(s.get("episodes", [])) for s in found):
            raise self._odd()
        return found

    def publish(
        self,
        series: str,
        episode: str,
        label: str,
        filename: str,
        captions: dict | None,
    ) -> dict:
        """Make the video's place (series and episode made when new); upload next."""
        placed = self._json(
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
        match placed:
            case {
                "video": {"id": int(video_id), "uploadUrl": str(upload)},
                "episodeLink": str(link),
            } if 0 < video_id < 2**63 and upload[:1] == link[:1] == "/":
                return placed
        raise self._odd()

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
        captions = self._json("GET", f"/api/admin/videos/{video_id}/captions")
        if not isinstance(captions, dict):
            raise self._odd()
        return captions

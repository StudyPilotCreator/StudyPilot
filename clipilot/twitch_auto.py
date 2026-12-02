#!/usr/bin/env python3
"""Twitch channel/VOD discovery for ClipPilot 2.5.

This module only discovers public live-stream and archive metadata through the
official Twitch Helix API. It does not download VODs, create clips, or publish
to social platforms. Those actions need separate creator/editor authorization.
"""
from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from pathlib import Path
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

from fastapi import APIRouter, Header, HTTPException

ROOT = Path.home() / ".clippilot"
CONFIG_FILE = ROOT / "twitch_config.json"
STATE_FILE = ROOT / "twitch_state.json"
HISTORY_FILE = ROOT / "twitch_history.jsonl"

DEFAULT_CONFIG = {
    "client_id": "",
    "client_secret": "",
    "enabled": False,
    "interval_minutes": 120,
    "channels": [],
}
DEFAULT_STATE = {
    "last_scan": None,
    "next_scan_epoch": None,
    "channels_status": {},
    "queue": [],
    "seen_vod_ids": [],
}
_APP_TOKEN = None
_APP_TOKEN_CLIENT_ID = None
_APP_TOKEN_EXPIRES = 0.0
_SCAN_LOCK = threading.Lock()


def _read_json(path: Path, default: dict) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return {**default, **value} if isinstance(value, dict) else dict(default)
    except (OSError, ValueError, TypeError):
        return dict(default)


def _write_json(path: Path, value: dict) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    try:
        path.chmod(0o600)
        ROOT.chmod(0o700)
    except OSError:
        pass


def read_config() -> dict:
    config = _read_json(CONFIG_FILE, DEFAULT_CONFIG)
    config["channels"] = config.get("channels", []) if isinstance(config.get("channels"), list) else []
    return config


def read_state() -> dict:
    state = _read_json(STATE_FILE, DEFAULT_STATE)
    for key, default in DEFAULT_STATE.items():
        state.setdefault(key, default.copy() if isinstance(default, (list, dict)) else default)
    return state


def _log(event: str, **fields) -> None:
    ROOT.mkdir(parents=True, exist_ok=True)
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event, **fields}
    with HISTORY_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    try:
        HISTORY_FILE.chmod(0o600)
    except OSError:
        pass


def _channel_login(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        raise HTTPException(400, "Bitte einen Twitch-Kanal-Link eingeben.")
    if "://" not in raw:
        raw = "https://www.twitch.tv/" + raw.lstrip("@/")
    try:
        parsed = urlsplit(raw)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError as exc:
        raise HTTPException(400, "Der Twitch-Link ist ungültig.") from exc
    if parsed.scheme != "https" or host not in {"twitch.tv", "www.twitch.tv", "m.twitch.tv"}:
        raise HTTPException(400, "Bitte einen normalen https://www.twitch.tv/Kanal-Link verwenden.")
    if parsed.username or parsed.password or port not in (None, 443):
        raise HTTPException(400, "Dieser Twitch-Link wird aus Sicherheitsgründen nicht unterstützt.")
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 1 or not re.fullmatch(r"[A-Za-z0-9_]{1,25}", parts[0]):
        raise HTTPException(400, "Bitte direkt den Kanal-Link einfügen, nicht einen Clip oder eine VOD-Seite.")
    return parts[0].lower()


def _read_response(request: Request) -> dict:
    try:
        with urlopen(request, timeout=25) as response:
            payload = response.read()
        result = json.loads(payload.decode("utf-8"))
        return result if isinstance(result, dict) else {}
    except HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")[:400]
        except Exception:
            detail = str(exc)
        raise RuntimeError(f"Twitch API meldet HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        raise RuntimeError(f"Twitch API ist nicht erreichbar: {exc}") from exc


def _app_token() -> tuple[str, str]:
    global _APP_TOKEN, _APP_TOKEN_CLIENT_ID, _APP_TOKEN_EXPIRES
    config = read_config()
    client_id = str(config.get("client_id", "")).strip()
    client_secret = str(config.get("client_secret", "")).strip()
    if not client_id or not client_secret:
        raise RuntimeError("Bitte zuerst Twitch Client ID und Client Secret hinterlegen.")
    if _APP_TOKEN and _APP_TOKEN_CLIENT_ID == client_id and time.time() < _APP_TOKEN_EXPIRES - 90:
        return client_id, _APP_TOKEN

    body = urlencode({
        "client_id": client_id,
        "client_secret": client_secret,
        "grant_type": "client_credentials",
    }).encode("utf-8")
    request = Request(
        "https://id.twitch.tv/oauth2/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    token_data = _read_response(request)
    token = str(token_data.get("access_token", ""))
    if not token:
        raise RuntimeError("Twitch hat kein App-Token zurückgegeben. Prüfe Client ID und Secret.")
    _APP_TOKEN = token
    _APP_TOKEN_CLIENT_ID = client_id
    _APP_TOKEN_EXPIRES = time.time() + int(token_data.get("expires_in", 3600))
    return client_id, token


def _helix(path: str, params: dict) -> dict:
    client_id, token = _app_token()
    query = urlencode(params)
    request = Request(
        "https://api.twitch.tv/helix/" + path + ("?" + query if query else ""),
        headers={
            "Client-Id": client_id,
            "Authorization": "Bearer " + token,
            "Accept": "application/json",
        },
        method="GET",
    )
    return _read_response(request)


def _duration_seconds(value: str) -> Optional[int]:
    match = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", str(value or ""))
    if not match:
        return None
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    total = hours * 3600 + minutes * 60 + seconds
    return total if total > 0 else None


def scan_once() -> dict:
    """Check all configured channels and queue each newly published archive once."""
    if not _SCAN_LOCK.acquire(blocking=False):
        return {"ok": False, "busy": True, "message": "Ein Twitch-Scan läuft bereits."}
    try:
        config = read_config()
        if not config.get("client_id") or not config.get("client_secret"):
            raise RuntimeError("Twitch-App ist noch nicht eingerichtet.")
        if not config.get("channels"):
            raise RuntimeError("Bitte zuerst mindestens einen Twitch-Kanal hinzufügen.")

        state = read_state()
        seen = set(str(item) for item in state.get("seen_vod_ids", []))
        added = []
        statuses = {}
        for channel in config["channels"]:
            login = channel["login"]
            user_id = str(channel["user_id"])
            try:
                stream_response = _helix("streams", {"user_id": user_id, "first": 1})
                live_streams = stream_response.get("data", [])
                live = live_streams[0] if live_streams else None

                video_response = _helix("videos", {
                    "user_id": user_id,
                    "type": "archive",
                    "sort": "time",
                    "period": "week",
                    "first": 5,
                })
                videos = video_response.get("data", [])
                statuses[login] = {
                    "login": login,
                    "display_name": channel.get("display_name", login),
                    "user_id": user_id,
                    "live": bool(live),
                    "stream_title": live.get("title") if live else None,
                    "viewer_count": live.get("viewer_count") if live else None,
                    "started_at": live.get("started_at") if live else None,
                    "latest_vod_id": videos[0].get("id") if videos else None,
                    "latest_vod_title": videos[0].get("title") if videos else None,
                    "last_checked": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    "error": None,
                }
                # Add all new archives in the recent window, oldest first, so
                # downstream processing can preserve a chronological queue.
                for video in reversed(videos):
                    vod_id = str(video.get("id", ""))
                    if not vod_id or vod_id in seen:
                        continue
                    item = {
                        "vod_id": vod_id,
                        "channel_login": login,
                        "display_name": channel.get("display_name", login),
                        "title": str(video.get("title", "")),
                        "url": str(video.get("url", "")),
                        "created_at": video.get("created_at"),
                        "duration": video.get("duration"),
                        "duration_seconds": _duration_seconds(video.get("duration", "")),
                        "status": "detected",
                        "detected_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                        "note": "Neue VOD erkannt. Für Clip-Erstellung und Analyse ist zusätzlich eine autorisierte Twitch-Editor-Verbindung nötig.",
                    }
                    state["queue"].append(item)
                    seen.add(vod_id)
                    added.append(vod_id)
            except Exception as exc:
                statuses[login] = {
                    "login": login,
                    "display_name": channel.get("display_name", login),
                    "user_id": user_id,
                    "live": False,
                    "last_checked": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    "error": str(exc)[:350],
                }
                _log("channel_scan_failed", channel=login, error=str(exc)[:350])

        state["seen_vod_ids"] = list(seen)[-10000:]
        state["queue"] = state.get("queue", [])[-500:]
        state["channels_status"] = statuses
        state["last_scan"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        state["next_scan_epoch"] = time.time() + max(30, int(config.get("interval_minutes", 120))) * 60
        _write_json(STATE_FILE, state)
        _log("scan_finished", channels=len(config["channels"]), new_vods=len(added), vod_ids=added)
        return {
            "ok": True,
            "channels_checked": len(config["channels"]),
            "new_vods": len(added),
            "vod_ids": added,
            "last_scan": state["last_scan"],
            "next_scan_epoch": state["next_scan_epoch"],
        }
    finally:
        _SCAN_LOCK.release()


def public_status() -> dict:
    config = read_config()
    state = read_state()
    history = []
    if HISTORY_FILE.exists():
        try:
            history = [json.loads(line) for line in HISTORY_FILE.read_text(encoding="utf-8").splitlines()[-25:]]
        except Exception:
            history = []
    safe_channels = [
        {
            "login": item.get("login"),
            "display_name": item.get("display_name"),
            "url": item.get("url"),
            "rights_confirmed": bool(item.get("rights_confirmed")),
            "policy_note": item.get("policy_note", ""),
        }
        for item in config.get("channels", [])
    ]
    return {
        "version": "2.5.0-preview1",
        "configured": bool(config.get("client_id") and config.get("client_secret")),
        "enabled": bool(config.get("enabled")),
        "interval_minutes": int(config.get("interval_minutes", 120)),
        "channels": safe_channels,
        "channels_status": state.get("channels_status", {}),
        "queue": state.get("queue", [])[-100:],
        "last_scan": state.get("last_scan"),
        "next_scan_epoch": state.get("next_scan_epoch"),
        "analysis_enabled": False,
        "upload_enabled": False,
        "history": history,
    }


def create_router(auth_fn):
    router = APIRouter()

    @router.get("/api/twitch/status")
    def twitch_status(x_clippilot_token: Optional[str] = Header(None)):
        auth_fn(x_clippilot_token)
        return public_status()

    @router.post("/api/twitch/config")
    def twitch_config_update(payload: dict, x_clippilot_token: Optional[str] = Header(None)):
        auth_fn(x_clippilot_token)
        config = read_config()
        if "client_id" in payload:
            config["client_id"] = str(payload.get("client_id", "")).strip()
        if "client_secret" in payload and str(payload.get("client_secret", "")).strip():
            config["client_secret"] = str(payload["client_secret"]).strip()
        if "interval_minutes" in payload:
            config["interval_minutes"] = max(30, min(1440, int(payload["interval_minutes"])))
        if "enabled" in payload:
            config["enabled"] = bool(payload["enabled"])
        if config["enabled"] and (not config.get("client_id") or not config.get("client_secret")):
            raise HTTPException(400, "Bitte zuerst Twitch Client ID und Client Secret speichern.")
        if config["enabled"] and not config.get("channels"):
            raise HTTPException(400, "Bitte zuerst mindestens einen Twitch-Kanal hinzufügen.")
        if config["enabled"] and not read_state().get("next_scan_epoch"):
            state = read_state()
            state["next_scan_epoch"] = time.time()
            _write_json(STATE_FILE, state)
        if not config["enabled"]:
            state = read_state()
            state["next_scan_epoch"] = None
            _write_json(STATE_FILE, state)
        _write_json(CONFIG_FILE, config)
        return {"ok": True, "status": public_status()}

    @router.post("/api/twitch/channel")
    def twitch_channel_add(payload: dict, x_clippilot_token: Optional[str] = Header(None)):
        auth_fn(x_clippilot_token)
        if not payload.get("rights_confirmed"):
            raise HTTPException(400, "Bitte bestätige zuerst die konkrete Clipping-Erlaubnis dieses Streamers.")
        login = _channel_login(str(payload.get("url", "")))
        config = read_config()
        if not config.get("client_id") or not config.get("client_secret"):
            raise HTTPException(400, "Bitte zuerst Twitch Client ID und Client Secret speichern.")
        if any(item.get("login") == login for item in config["channels"]):
            raise HTTPException(409, "Dieser Twitch-Kanal ist bereits eingetragen.")
        try:
            result = _helix("users", {"login": login})
        except Exception as exc:
            raise HTTPException(502, str(exc)) from exc
        users = result.get("data", [])
        if not users:
            raise HTTPException(404, "Twitch-Kanal wurde nicht gefunden.")
        user = users[0]
        channel = {
            "login": str(user.get("login", login)).lower(),
            "display_name": str(user.get("display_name", login)),
            "user_id": str(user.get("id", "")),
            "url": "https://www.twitch.tv/" + str(user.get("login", login)),
            "rights_confirmed": True,
            "policy_note": str(payload.get("policy_note", "")).strip()[:500],
            "added_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        config["channels"].append(channel)
        _write_json(CONFIG_FILE, config)
        return {"ok": True, "channel": {k: v for k, v in channel.items() if k != "user_id"}}

    @router.delete("/api/twitch/channel/{channel_index}")
    def twitch_channel_delete(channel_index: int, x_clippilot_token: Optional[str] = Header(None)):
        auth_fn(x_clippilot_token)
        config = read_config()
        if channel_index < 0 or channel_index >= len(config["channels"]):
            raise HTTPException(404, "Twitch-Kanal nicht gefunden.")
        removed = config["channels"].pop(channel_index)
        _write_json(CONFIG_FILE, config)
        return {"ok": True, "removed": removed.get("login")}

    @router.post("/api/twitch/scan")
    async def twitch_scan_now(x_clippilot_token: Optional[str] = Header(None)):
        auth_fn(x_clippilot_token)
        try:
            result = await asyncio.to_thread(scan_once)
        except Exception as exc:
            raise HTTPException(502, str(exc)) from exc
        return result

    @router.post("/api/twitch/queue/{vod_id}/skip")
    def twitch_queue_skip(vod_id: str, x_clippilot_token: Optional[str] = Header(None)):
        auth_fn(x_clippilot_token)
        state = read_state()
        for item in state.get("queue", []):
            if str(item.get("vod_id")) == vod_id:
                item["status"] = "skipped"
                _write_json(STATE_FILE, state)
                _log("vod_skipped", vod_id=vod_id)
                return {"ok": True}
        raise HTTPException(404, "VOD-Eintrag nicht gefunden.")

    return router


async def scheduler_loop() -> None:
    """Run the metadata monitor at the configured interval while the server is alive."""
    while True:
        config = read_config()
        if config.get("enabled") and config.get("channels"):
            state = read_state()
            due = state.get("next_scan_epoch")
            if due is None or time.time() >= float(due):
                try:
                    await asyncio.to_thread(scan_once)
                except Exception as exc:
                    _log("scheduled_scan_failed", error=str(exc)[:400])
                    state = read_state()
                    state["next_scan_epoch"] = time.time() + max(30, int(config.get("interval_minutes", 120))) * 60
                    _write_json(STATE_FILE, state)
        await asyncio.sleep(15)

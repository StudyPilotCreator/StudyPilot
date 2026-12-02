#!/usr/bin/env python3
"""YouTube Germany Gaming trend metadata monitor for ClipPilot.

Uses only the official YouTube Data API mostPopular chart. It stores metadata
for a short rolling window, never downloads audiovisual content, and separates
trend discovery from creator-granted media rights.
"""
from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import APIRouter, Header, HTTPException

ROOT = Path.home() / ".clippilot"
CONFIG_FILE = ROOT / "youtube_trends_config.json"
STATE_FILE = ROOT / "youtube_trends_state.json"
HISTORY_FILE = ROOT / "youtube_trends_history.jsonl"

DEFAULT_CONFIG = {
    "api_key": "",
    "enabled": False,
    "interval_minutes": 120,
    "authorized_channels": [],
    "category_id": "20",
}
DEFAULT_STATE = {
    "last_scan": None,
    "next_scan_epoch": None,
    "candidates": [],
    "view_snapshots": {},
    "skipped_video_ids": [],
}
_SCAN_LOCK = threading.Lock()

GERMAN_MARKERS = {
    "der", "die", "das", "und", "ist", "ich", "nicht", "aber", "weil",
    "mit", "auf", "eine", "ein", "was", "wie", "warum", "doch", "dann",
    "heute", "wirklich", "haben", "hat", "einen", "einer", "für", "sind",
    "war", "wird", "ihr", "euch", "mega", "krass", "digga", "alter",
}
ENGLISH_MARKERS = {
    "the", "and", "is", "are", "was", "were", "i", "you", "not", "but",
    "because", "with", "on", "what", "how", "why", "then", "this",
    "that", "have", "has", "for", "they", "he", "she", "your",
}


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
    config["authorized_channels"] = (
        config.get("authorized_channels", [])
        if isinstance(config.get("authorized_channels"), list) else []
    )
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


def _youtube_get(path: str, params: dict) -> dict:
    config = read_config()
    key = str(config.get("api_key", "")).strip()
    if not key:
        raise RuntimeError("Bitte zuerst einen YouTube Data API-Schlüssel hinterlegen.")
    query = urlencode({**params, "key": key})
    request = Request(
        "https://www.googleapis.com/youtube/v3/" + path + "?" + query,
        headers={"Accept": "application/json", "User-Agent": "ClipPilot/2.6"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
        return result if isinstance(result, dict) else {}
    except HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8", "replace"))
            message = payload.get("error", {}).get("message", str(exc))
        except Exception:
            message = str(exc)
        raise RuntimeError(f"YouTube Data API HTTP {exc.code}: {str(message)[:350]}") from exc
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        raise RuntimeError(f"YouTube Data API ist nicht erreichbar: {exc}") from exc


def _language_for(snippet: dict) -> tuple[str, str]:
    audio = str(snippet.get("defaultAudioLanguage") or "").lower()
    declared = str(snippet.get("defaultLanguage") or "").lower()
    if audio.startswith("de") or declared.startswith("de"):
        return "de", "metadata"
    if audio.startswith("en") or declared.startswith("en"):
        return "en", "metadata"

    text = " ".join([
        str(snippet.get("title", "")),
        str(snippet.get("description", ""))[:1800],
        " ".join(str(tag) for tag in snippet.get("tags", [])[:30]),
    ]).lower()
    words = re.findall(r"\b[\wäöüß']+\b", text)
    de = sum(word in GERMAN_MARKERS for word in words)
    en = sum(word in ENGLISH_MARKERS for word in words)
    if de >= 2 and de >= en + 2:
        return "de", "text-heuristic"
    if en >= 2 and en >= de + 2:
        return "en", "text-heuristic"
    return "unknown", "uncertain"


def _parse_utc(value: str) -> float:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    except (TypeError, ValueError):
        return time.time()


def scan_once() -> dict:
    """Fetch current Germany gaming chart and calculate conservative growth signals."""
    if not _SCAN_LOCK.acquire(blocking=False):
        return {"ok": False, "busy": True, "message": "Ein YouTube-Trendscan läuft bereits."}
    try:
        config = read_config()
        if not config.get("api_key"):
            raise RuntimeError("YouTube Data API-Schlüssel fehlt.")
        category_id = str(config.get("category_id", "20"))
        params = {
            "part": "snippet,statistics,contentDetails",
            "chart": "mostPopular",
            "regionCode": "DE",
            "videoCategoryId": category_id,
            "maxResults": 50,
        }
        response = _youtube_get("videos", params)
        items = response.get("items", [])
        state = read_state()
        now = time.time()
        previous = state.get("view_snapshots", {})
        snapshots = {}
        candidates = []
        authorized = {
            str(channel.get("channel_id")): channel
            for channel in config.get("authorized_channels", [])
        }
        for item in items:
            video_id = str(item.get("id", ""))
            if not video_id:
                continue
            snippet = item.get("snippet") or {}
            stats = item.get("statistics") or {}
            lang, lang_source = _language_for(snippet)
            if lang != "de":
                continue

            try:
                views = int(stats.get("viewCount", 0))
            except (TypeError, ValueError):
                views = 0
            published_at = str(snippet.get("publishedAt", ""))
            age_hours = max((now - _parse_utc(published_at)) / 3600.0, 1.0)
            old = previous.get(video_id) or {}
            previous_views = int(old.get("views", views))
            elapsed_hours = max((now - float(old.get("seen_epoch", now))) / 3600.0, 0.05)
            growth_rate = max(0.0, (views - previous_views) / elapsed_hours) if old else 0.0
            lifetime_rate = views / age_hours
            trend_score = round(growth_rate * 0.7 + lifetime_rate * 0.3, 2)
            channel_id = str(snippet.get("channelId", ""))
            approved = authorized.get(channel_id)
            candidates.append({
                "video_id": video_id,
                "title": str(snippet.get("title", ""))[:240],
                "channel_id": channel_id,
                "channel_title": str(snippet.get("channelTitle", ""))[:160],
                "published_at": published_at,
                "url": "https://www.youtube.com/watch?v=" + video_id,
                "thumbnail": str((snippet.get("thumbnails") or {}).get("medium", {}).get("url", "")),
                "views": views,
                "likes": int(stats.get("likeCount", 0) or 0),
                "comments": int(stats.get("commentCount", 0) or 0),
                "age_hours": round(age_hours, 1),
                "view_growth_per_hour": round(growth_rate, 1),
                "lifetime_views_per_hour": round(lifetime_rate, 1),
                "trend_score": trend_score,
                "language": "de",
                "language_detection": lang_source,
                "authorized": bool(approved and approved.get("rights_confirmed") and approved.get("external_publish_confirmed")),
                "authorization_note": approved.get("policy_note", "") if approved else "",
                "media_source_required": True,
                "status": "approved_channel_media_needed" if approved else "permission_required",
            })
            snapshots[video_id] = {"views": views, "seen_epoch": now}

        # Keep only a rolling 7-day window of YouTube API metadata.
        previous_candidates = {
            str(item.get("video_id")): item for item in state.get("candidates", [])
        }
        merged = []
        for candidate in candidates:
            old = previous_candidates.get(candidate["video_id"], {})
            candidate["first_seen"] = old.get("first_seen") or time.strftime("%Y-%m-%dT%H:%M:%S%z")
            candidate["last_seen"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            candidate["seen_count"] = int(old.get("seen_count", 0)) + 1
            candidate["status"] = (
                old.get("status")
                if old.get("status") in {"skipped", "media_received", "processed"}
                else candidate["status"]
            )
            candidate["authorized"] = candidate["authorized"] or bool(old.get("authorized"))
            merged.append(candidate)
        existing_unseen = [
            item for video_id, item in previous_candidates.items()
            if video_id not in {candidate["video_id"] for candidate in candidates}
            and _parse_utc(item.get("last_seen", "")) >= now - 7 * 86400
        ]
        merged.extend(existing_unseen)
        merged.sort(key=lambda item: (
            item.get("status") == "skipped",
            item.get("trend_score", 0),
            item.get("views", 0),
        ), reverse=False)
        merged.sort(key=lambda item: float(item.get("trend_score", 0)), reverse=True)
        state["candidates"] = merged[:300]
        state["view_snapshots"] = snapshots
        state["last_scan"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        state["next_scan_epoch"] = now + max(30, int(config.get("interval_minutes", 120))) * 60
        _write_json(STATE_FILE, state)
        _log("trend_scan_finished", videos_in_chart=len(items), german_candidates=len(candidates))
        return {
            "ok": True,
            "videos_in_chart": len(items),
            "german_candidates": len(candidates),
            "authorized_candidates": sum(1 for item in candidates if item["authorized"]),
            "last_scan": state["last_scan"],
            "next_scan_epoch": state["next_scan_epoch"],
        }
    finally:
        _SCAN_LOCK.release()


def find_authorized_channel(channel_id: str) -> Optional[dict]:
    for channel in read_config().get("authorized_channels", []):
        if str(channel.get("channel_id")) == str(channel_id):
            return channel
    return None


def public_status() -> dict:
    config = read_config()
    state = read_state()
    history = []
    if HISTORY_FILE.exists():
        try:
            history = [json.loads(line) for line in HISTORY_FILE.read_text(encoding="utf-8").splitlines()[-25:]]
        except Exception:
            history = []
    return {
        "version": "2.6.0-preview1",
        "configured": bool(config.get("api_key")),
        "enabled": bool(config.get("enabled")),
        "interval_minutes": int(config.get("interval_minutes", 120)),
        "category_id": str(config.get("category_id", "20")),
        "authorized_channels": [
            {
                "channel_id": item.get("channel_id"),
                "channel_title": item.get("channel_title"),
                "url": item.get("url"),
                "rights_confirmed": bool(item.get("rights_confirmed")),
                "external_publish_confirmed": bool(item.get("external_publish_confirmed")),
                "policy_note": item.get("policy_note", ""),
            }
            for item in config.get("authorized_channels", [])
        ],
        "candidates": state.get("candidates", []),
        "last_scan": state.get("last_scan"),
        "next_scan_epoch": state.get("next_scan_epoch"),
        "history": history,
        "download_enabled": False,
        "note": "Trend-Metadaten werden angezeigt. Videodateien müssen vom Creator direkt bereitgestellt werden.",
    }


def create_router(auth_fn):
    router = APIRouter()

    @router.get("/api/youtube/status")
    def youtube_status(x_clippilot_token: Optional[str] = Header(None)):
        auth_fn(x_clippilot_token)
        return public_status()

    @router.post("/api/youtube/config")
    def youtube_config_update(payload: dict, x_clippilot_token: Optional[str] = Header(None)):
        auth_fn(x_clippilot_token)
        config = read_config()
        if "api_key" in payload and str(payload.get("api_key", "")).strip():
            config["api_key"] = str(payload["api_key"]).strip()
        if payload.get("clear_key"):
            config["api_key"] = ""
        if "enabled" in payload:
            config["enabled"] = bool(payload["enabled"])
        if "interval_minutes" in payload:
            config["interval_minutes"] = max(30, min(1440, int(payload["interval_minutes"])))
        if "category_id" in payload:
            config["category_id"] = "20"  # Gaming chart is the creator/streamer-relevant chart.
        if config["enabled"] and not config.get("api_key"):
            raise HTTPException(400, "Bitte zuerst einen YouTube Data API-Schlüssel speichern.")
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

    @router.post("/api/youtube/scan")
    async def youtube_scan_now(x_clippilot_token: Optional[str] = Header(None)):
        auth_fn(x_clippilot_token)
        try:
            result = await asyncio.to_thread(scan_once)
        except Exception as exc:
            raise HTTPException(502, str(exc)) from exc
        return result

    @router.post("/api/youtube/channel")
    def youtube_channel_add(payload: dict, x_clippilot_token: Optional[str] = Header(None)):
        auth_fn(x_clippilot_token)
        if not payload.get("rights_confirmed") or not payload.get("external_publish_confirmed"):
            raise HTTPException(
                400,
                "Der Creator muss die Clip-Erstellung und externe Veröffentlichung ausdrücklich erlauben.",
            )
        channel_id = str(payload.get("channel_id", "")).strip()
        if not channel_id or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", channel_id):
            raise HTTPException(400, "Ungültige YouTube Channel-ID.")
        config = read_config()
        if any(str(item.get("channel_id")) == channel_id for item in config["authorized_channels"]):
            raise HTTPException(409, "Dieser Kanal ist bereits freigegeben.")
        candidate = next(
            (item for item in read_state().get("candidates", []) if item.get("channel_id") == channel_id),
            None,
        )
        channel = {
            "channel_id": channel_id,
            "channel_title": str(payload.get("channel_title") or (candidate or {}).get("channel_title") or channel_id)[:160],
            "url": "https://www.youtube.com/channel/" + channel_id,
            "rights_confirmed": True,
            "external_publish_confirmed": True,
            "policy_note": str(payload.get("policy_note", "")).strip()[:500],
            "added_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        config["authorized_channels"].append(channel)
        _write_json(CONFIG_FILE, config)
        state = read_state()
        for item in state.get("candidates", []):
            if item.get("channel_id") == channel_id:
                item["authorized"] = True
                item["authorization_note"] = channel["policy_note"]
                item["status"] = "approved_channel_media_needed"
        _write_json(STATE_FILE, state)
        return {"ok": True, "channel": channel}

    @router.delete("/api/youtube/channel/{channel_index}")
    def youtube_channel_delete(channel_index: int, x_clippilot_token: Optional[str] = Header(None)):
        auth_fn(x_clippilot_token)
        config = read_config()
        if channel_index < 0 or channel_index >= len(config["authorized_channels"]):
            raise HTTPException(404, "Freigegebener YouTube-Kanal nicht gefunden.")
        removed = config["authorized_channels"].pop(channel_index)
        _write_json(CONFIG_FILE, config)
        state = read_state()
        for item in state.get("candidates", []):
            if item.get("channel_id") == removed.get("channel_id"):
                item["authorized"] = False
                item["status"] = "permission_required"
        _write_json(STATE_FILE, state)
        return {"ok": True, "removed": removed.get("channel_title")}

    @router.post("/api/youtube/candidate/{video_id}/skip")
    def youtube_candidate_skip(video_id: str, x_clippilot_token: Optional[str] = Header(None)):
        auth_fn(x_clippilot_token)
        state = read_state()
        for item in state.get("candidates", []):
            if item.get("video_id") == video_id:
                item["status"] = "skipped"
                skipped = set(state.get("skipped_video_ids", []))
                skipped.add(video_id)
                state["skipped_video_ids"] = list(skipped)[-5000:]
                _write_json(STATE_FILE, state)
                _log("candidate_skipped", video_id=video_id)
                return {"ok": True}
        raise HTTPException(404, "Trendvideo nicht gefunden.")

    return router


async def scheduler_loop() -> None:
    while True:
        config = read_config()
        if config.get("enabled"):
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

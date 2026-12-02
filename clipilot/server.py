#!/usr/bin/env python3
"""ClipPilot: create short vertical clips from a supported public YouTube URL."""
from __future__ import annotations

import json
import hashlib

import asyncio
import time
import os
import re
import secrets
import subprocess
import shutil
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from faster_whisper import WhisperModel

ROOT = Path.home() / ".clippilot"
INBOX = ROOT / "inbox"
OUT = ROOT / "clips"
TOKEN_FILE = ROOT / "token.txt"
ROOT.mkdir(parents=True, exist_ok=True)
INBOX.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)

TOKEN = os.environ.get("CLIPPILOT_TOKEN")
if not TOKEN:
    if TOKEN_FILE.exists():
        TOKEN = TOKEN_FILE.read_text(encoding="utf-8").strip()
    else:
        TOKEN = secrets.token_urlsafe(24)
        TOKEN_FILE.write_text(TOKEN, encoding="utf-8")
        try:
            TOKEN_FILE.chmod(0o600)
        except OSError:
            pass

print("\nClipPilot Verbindungstoken:")
print(TOKEN)
print("Dieses Token nur in deine eigene ClipPilot-Seite eintragen.\n")

app = FastAPI(title="ClipPilot")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

ALLOWED_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}
def resolve_homebrew_ffmpeg_tool(tool: str) -> Optional[str]:
    """Prefer Homebrew's keg-only ffmpeg-full; fall back to PATH."""
    brew = shutil.which("brew") or "/opt/homebrew/bin/brew"
    try:
        prefix = subprocess.run(
            [brew, "--prefix", "ffmpeg-full"],
            capture_output=True, text=True, timeout=10, check=True
        ).stdout.strip()
        candidate = Path(prefix) / "bin" / tool
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    except Exception:
        pass
    return shutil.which(tool)


FFMPEG_BIN = resolve_homebrew_ffmpeg_tool("ffmpeg")
FFPROBE_BIN = resolve_homebrew_ffmpeg_tool("ffprobe")

WHISPER_MODEL: Optional[WhisperModel] = None
WHISPER_MODEL_NAME: Optional[str] = None


def auth(token: Optional[str]) -> None:
    if not token or not secrets.compare_digest(token, TOKEN):
        raise HTTPException(401, "Verbindungstoken fehlt oder ist falsch. Bitte Token im Mac-Terminal prüfen.")


def validate_youtube_url(value: str) -> str:
    value = (value or "").strip()
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError:
        raise HTTPException(400, "Der YouTube-Link ist ungültig.")

    if parsed.scheme != "https" or host not in ALLOWED_YOUTUBE_HOSTS:
        raise HTTPException(400, "Bitte einen normalen YouTube-Link einfügen (youtube.com oder youtu.be).")
    if parsed.username or parsed.password or (port not in (None, 443)):
        raise HTTPException(400, "Dieser Link wird aus Sicherheitsgründen nicht unterstützt.")
    if parsed.path.startswith("/redirect"):
        raise HTTPException(400, "Weiterleitungslinks werden nicht unterstützt. Bitte den direkten YouTube-Link kopieren.")
    return value


@app.get("/")
def home():
    return FileResponse(Path(__file__).parent / "index.html", media_type="text/html")


@app.get("/mobile")
def mobile_page():
    return FileResponse(Path(__file__).parent / "mobile.html", media_type="text/html")


@app.get("/api/health")
def health(x_clippilot_token: Optional[str] = Header(None)):
    auth(x_clippilot_token)
    try:
        import yt_dlp
        yt_dlp_version = yt_dlp.version.__version__
    except Exception:
        yt_dlp_version = "unavailable"
    ffmpeg_bin = FFMPEG_BIN
    subtitles_available = False
    if ffmpeg_bin:
        try:
            filters = subprocess.run(
                [ffmpeg_bin, "-hide_banner", "-filters"],
                capture_output=True, text=True, timeout=15
            )
            subtitles_available = (
                filters.returncode == 0
                and re.search(r"\bass\b", filters.stdout) is not None
            )
        except Exception:
            subtitles_available = False
    return {
        "ok": True,
        "service": "ClipPilot",
        "version": "2.6.0-preview1",
        "title_generation": "bilingual-transcript-aware",
        "transcription_model": "small",
        "subtitle_mode": "word-highlight",
        "link_only": False,
        "source_modes": ["legacy_manual_url", "creator_supplied_original_file"],
        "yt_dlp_version": yt_dlp_version,
        "deno_available": bool(shutil.which("deno")),
        "ffmpeg_path": ffmpeg_bin,
        "ffmpeg_subtitles_available": subtitles_available,
    }


def safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name or "video")
    return cleaned[:100] or "video"


def get_whisper(model_name: str) -> WhisperModel:
    global WHISPER_MODEL, WHISPER_MODEL_NAME
    if model_name not in ("tiny", "base", "small"):
        model_name = "base"
    if WHISPER_MODEL is None or WHISPER_MODEL_NAME != model_name:
        WHISPER_MODEL = WhisperModel(model_name, device="cpu", compute_type="int8")
        WHISPER_MODEL_NAME = model_name
    return WHISPER_MODEL


def srt_time(seconds: float) -> str:
    ms = max(0, int(seconds * 1000))
    hours = ms // 3600000
    ms %= 3600000
    minutes = ms // 60000
    ms %= 60000
    secs = ms // 1000
    ms %= 1000
    return f"{hours:02}:{minutes:02}:{secs:02},{ms:03}"


def score_window(segments, start: float, end: float) -> float:
    """Rank clips using hook strength, story value, speech density and clean boundaries."""
    selected = [s for s in segments if s["start"] < end and s["end"] > start]
    if not selected:
        return -100.0

    text = " ".join(s["text"] for s in selected).lower()
    words = re.findall(r"\b[\w']+\b", text)
    word_count = len(words)
    duration = max(1.0, end - start)

    speech_seconds = sum(
        max(0.0, min(end, s["end"]) - max(start, s["start"])) for s in selected
    )
    speech_ratio = min(1.0, speech_seconds / duration)

    cues = {
        "reaction": [
            "wow", "wtf", "oh my god", "no way", "holy", "unglaublich",
            "krass", "geisteskrank", "niemals", "ernsthaft", "unfassbar",
            "was zur hölle", "das gibt's doch nicht",
        ],
        "emotion": [
            "ich liebe", "ich hasse", "verdammt", "geil", "crazy",
            "wild", "brutal", "absurd", "unglaublich", "schockiert",
            "ich kann nicht glauben",
        ],
        "turning": [
            "aber dann", "plötzlich", "auf einmal", "doch dann",
            "am ende", "actually", "finally", "suddenly", "turns out",
            "bis plötzlich", "das problem war",
        ],
        "reveal": [
            "das problem", "der grund", "die lösung", "geheimnis",
            "here's why", "deshalb", "darum", "because", "die wahrheit",
            "was wirklich passiert",
        ],
    }
    weights = {"reaction": 3.6, "emotion": 2.8, "turning": 3.0, "reveal": 2.8}
    cue_score = 0.0
    for category, phrases in cues.items():
        matches = sum(text.count(phrase) for phrase in phrases)
        cue_score += min(3, matches) * weights[category]

    opening_end = min(end, start + 6.0)
    opening_segments = [
        s for s in selected if s["start"] < opening_end and s["end"] > start
    ]
    opening_text = " ".join(s["text"] for s in opening_segments).lower()
    opening_words = re.findall(r"\b[\w']+\b", opening_text)
    hook_phrases = [
        "wait", "look at this", "watch this", "no way", "oh my god",
        "you won't believe", "you will not believe", "here's why",
        "wusstest du", "du glaubst nicht", "schau dir", "warte bis",
        "das ist", "warum", "wie kann", "unglaublich", "niemals",
        "krass", "was passiert", "stell dir vor", "das wirst du nicht",
        "der grund", "die wahrheit", "niemand hätte gedacht",
        "you have to see", "this is why", "i never expected",
    ]
    hook_matches = sum(opening_text.count(phrase) for phrase in hook_phrases)
    hook_score = min(13.0, hook_matches * 3.0)
    if 7 <= len(opening_words) <= 24:
        hook_score += 4.0
    elif len(opening_words) < 4:
        hook_score -= 4.0
    if "?" in opening_text or "!" in opening_text:
        hook_score += 2.5

    # Penalize generic intros, self-promotion and sponsor reads in the opening.
    weak_openers = [
        "hallo leute", "willkommen zurück", "willkommen auf meinem kanal",
        "hey guys", "hello everyone", "in diesem video", "heute schauen wir",
        "heute zeige ich euch", "abonnier meinen kanal", "lasst ein like da",
        "don't forget to subscribe", "like and subscribe", "sponsored by",
        "dieses video wird präsentiert",
    ]
    intro_penalty = min(12.0, sum(opening_text.count(p) for p in weak_openers) * 4.0)

    # Reward a clip that gets into speech quickly and does not begin mid-sentence.
    first_segment = selected[0]
    opening_delay = max(0.0, first_segment["start"] - start)
    opening_penalty = min(7.0, opening_delay * 3.0)
    starts_mid_segment = first_segment["start"] < start - 0.35
    cut_in_penalty = 4.5 if starts_mid_segment else 0.0
    first_text = first_segment["text"].strip()
    if starts_mid_segment and first_text and first_text[:1].islower():
        cut_in_penalty += 2.0

    last_segment = selected[-1]
    ending_gap = max(0.0, end - last_segment["end"])
    ending_penalty = min(5.0, max(0.0, ending_gap - 1.2) * 1.4)
    last_text = last_segment["text"].strip()
    ending_bonus = 2.0 if re.search(r"[.!?][\"')\]]*$", last_text) else 0.0

    punctuation = sum(
        s["text"].count("!") + 0.8 * s["text"].count("?") for s in selected
    )
    question_score = min(5.0, punctuation * 0.65)
    density = min(13.0, word_count / duration * 3.6)
    coverage = speech_ratio * 12.0
    length_quality = min(8.0, word_count / 11.0)
    diversity = min(4.0, len(set(words)) / max(1, word_count) * 12.0)

    contrast_words = (
        "aber", "doch", "trotzdem", "obwohl", "however", "but", "although",
        "instead", "despite", "instead of",
    )
    story_turn_score = min(5.0, sum(text.count(term) for term in contrast_words) * 1.1)
    number_score = 1.5 if re.search(r"\b\d+(?:[.,]\d+)?\b", text) else 0.0
    fragmentation_penalty = max(0, len(selected) - word_count / 9.0) * 0.3
    sparse_penalty = 7.0 if word_count < 8 else (3.0 if word_count < 18 else 0.0)

    return (
        density + coverage + length_quality + cue_score + question_score
        + diversity + hook_score + ending_bonus + story_turn_score + number_score
        - intro_penalty - opening_penalty - cut_in_penalty - ending_penalty
        - fragmentation_penalty - sparse_penalty
    )

def choose_windows(segments, duration: int, count: int, total: float):
    if not segments:
        return []
    duration = max(15, min(90, int(duration)))
    count = max(1, min(10, int(count)))
    max_start = max(0.0, total - duration)

    # Search more densely than before so strong moments between coarse scan points
    # are less likely to be missed, while keeping processing cost practical.
    step = max(5, min(9, duration // 8))
    starts = {0.0, float(max_start)}
    cursor = 0.0
    while cursor <= max_start:
        starts.add(round(cursor, 2))
        cursor += step

    # Place candidates just before transcript sentence/phrase starts so the clip
    # does not begin in the middle of a spoken word.
    for segment in segments:
        for offset in (-0.6, -1.5, -3.5, -6.5, -9.0):
            candidate = max(0.0, min(max_start, float(segment["start"]) + offset))
            starts.add(round(candidate, 2))

    candidates = [(score_window(segments, start, start + duration), start) for start in starts]
    candidates.sort(key=lambda item: item[0], reverse=True)

    # Keep the strongest moments apart, but preserve their ranking in the output:
    # clip_01 is the best-rated candidate and therefore the strongest opening clip.
    picked = []
    min_gap = duration * 0.35
    for score, start in candidates:
        if score <= -50:
            continue
        separated = all(
            start + duration <= previous_start - min_gap
            or start >= previous_start + duration + min_gap
            for _previous_score, previous_start in picked
        )
        if separated:
            picked.append((score, start))
            if len(picked) >= count:
                break

    if not picked and candidates:
        picked = [candidates[0]]
    return [
        (start, min(total, start + duration))
        for _score, start in picked
    ]


def ass_time(seconds: float) -> str:
    """Format seconds as ASS H:MM:SS.cc timestamps."""
    centiseconds = max(0, int(round(seconds * 100)))
    hours = centiseconds // 360000
    centiseconds %= 360000
    minutes = centiseconds // 6000
    centiseconds %= 6000
    secs = centiseconds // 100
    cs = centiseconds % 100
    return f"{hours}:{minutes:02}:{secs:02}.{cs:02}"


def ass_escape(value: str) -> str:
    """Escape plain transcript text for an ASS subtitle event."""
    return (
        str(value).replace("\\", r"\\")
        .replace("{", r"\{").replace("}", r"\}")
        .replace("\n", " ").replace("\r", " ")
    )


def clip_words(segments, start: float, end: float):
    """Return timestamped words, using proportional timing only as a fallback."""
    words = []
    for segment in segments:
        for word in segment.get("words", []):
            token = str(word.get("word", "")).strip()
            if not token:
                continue
            try:
                word_start = float(word["start"])
                word_end = float(word["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if word_end <= word_start:
                continue
            words.append({"start": word_start, "end": word_end, "text": token})

    # Compatibility fallback for engines that do not return word timestamps.
    if not words:
        for segment in segments:
            raw_tokens = segment["text"].split()
            if not raw_tokens:
                continue
            seg_start = float(segment["start"])
            seg_end = float(segment["end"])
            span = max(0.05, seg_end - seg_start)
            for i, token in enumerate(raw_tokens):
                words.append({
                    "start": seg_start + span * i / len(raw_tokens),
                    "end": seg_start + span * (i + 1) / len(raw_tokens),
                    "text": token,
                })

    visible = []
    for word in sorted(words, key=lambda item: (item["start"], item["end"])):
        a = max(start, word["start"])
        b = min(end, word["end"])
        if b <= a:
            continue
        visible.append({"start": a, "end": b, "text": word["text"]})
    return visible


def detect_title_language(segments, reported_language: Optional[str] = None) -> str:
    """Choose German or English for title phrasing, respecting Whisper's language detection."""
    text = " ".join(
        item.get("text", "") for item in segments
    ).lower()
    tokens = re.findall(r"\b[\w']+\b", text)

    german_markers = {
        "der", "die", "das", "und", "ist", "ich", "nicht", "aber", "weil",
        "mit", "auf", "eine", "ein", "was", "wie", "warum", "doch", "dann",
        "heute", "wirklich", "haben", "hat", "einen", "einer", "für",
    }
    english_markers = {
        "the", "and", "is", "are", "was", "were", "i", "you", "not", "but",
        "because", "with", "on", "what", "how", "why", "then", "this",
        "that", "have", "has", "for", "they", "he", "she",
    }
    german_score = sum(token in german_markers for token in tokens)
    english_score = sum(token in english_markers for token in tokens)

    # Clip-level wording can differ from the language of the full source video.
    if german_score >= english_score + 2:
        return "de"
    if english_score >= german_score + 2:
        return "en"
    if reported_language in ("de", "en"):
        return reported_language
    return "de" if german_score > english_score else "en"


def _clean_title_candidate(value: str, language: str) -> str:
    """Clean transcript fragments while keeping the speaker's original language."""
    candidate = re.sub(r"\s+", " ", (value or "")).strip(" \t\r\n-–—,;:")
    filler_starts = (
        {"äh", "ähm", "also", "okay", "ja", "so", "naja", "genau", "und"}
        if language == "de"
        else {"um", "uh", "well", "okay", "so", "yeah", "and", "basically"}
    )
    words = candidate.split()
    while words and re.sub(r"^[^\w]+|[^\w]+$", "", words[0].lower()) in filler_starts:
        words.pop(0)
    candidate = " ".join(words).strip(" ,;:-")
    if len(candidate) > 40:
        shortened = []
        for word in candidate.split():
            proposal = " ".join(shortened + [word])
            if len(proposal) > 37:
                break
            shortened.append(word)
        candidate = " ".join(shortened).rstrip(" ,;:-")
    if candidate:
        candidate = candidate[0].upper() + candidate[1:]
    return candidate


def make_clip_title(
    segments, start: float, end: float, reported_language: Optional[str] = None
) -> str:
    """Make a short, natural DE/EN title from the clip's strongest transcript idea."""
    clip_segments = [
        item for item in segments
        if item["start"] < end and item["end"] > start and item.get("text", "").strip()
    ]
    if not clip_segments:
        return "Dieser Moment" if reported_language == "de" else "That moment"

    language = detect_title_language(clip_segments, reported_language)
    transcript = " ".join(item["text"].strip() for item in clip_segments)
    lower = transcript.lower()

    # Only use a playful hook when the transcript itself contains a clear cue.
    awkward_cues = (
        ["peinlich", "unangenehm", "fremdscham", "cringe", "blamiert", "awkward", "embarrassing"]
        if language == "de"
        else ["awkward", "embarrassing", "cringe", "humiliating", "uncomfortable"]
    )
    fail_cues = (
        ["schief", "fehler", "kaputt", "verloren", "abgestürzt", "misslungen", "falsch", "daneben"]
        if language == "de"
        else ["failed", "fail", "mistake", "broke", "crashed", "lost", "wrong", "messed up"]
    )
    reveal_cues = (
        ["geheimnis", "wahrheit", "entlarvt", "herausgefunden", "stellt sich heraus", "in wirklichkeit"]
        if language == "de"
        else ["secret", "truth", "revealed", "exposed", "turns out", "actually"]
    )
    surprise_cues = (
        ["unerwartet", "plötzlich", "niemand", "unglaublich", "damit hat", "nicht gerechnet"]
        if language == "de"
        else ["unexpected", "suddenly", "nobody", "no one", "unbelievable", "never expected"]
    )
    humor_cues = (
        ["lustig", "lachen", "gelacht", "witz", "haha", "absurd"]
        if language == "de"
        else ["funny", "laugh", "laughed", "joke", "haha", "hilarious"]
    )

    def has_cue(cues) -> bool:
        return any(cue in lower for cue in cues)

    if has_cue(awkward_cues):
        return "Das wurde unangenehm" if language == "de" else "That got awkward"
    if has_cue(fail_cues):
        return "Das ging nach hinten los" if language == "de" else "That went sideways"
    if has_cue(reveal_cues):
        return "Die Wahrheit kommt raus" if language == "de" else "The truth comes out"
    if has_cue(surprise_cues) and has_cue(humor_cues):
        return "Damit hat keiner gerechnet" if language == "de" else "Nobody saw that coming"
    if has_cue(humor_cues):
        return "Das war so nicht geplant" if language == "de" else "That was not the plan"
    if has_cue(surprise_cues):
        return "Damit hat keiner gerechnet" if language == "de" else "Nobody saw that coming"

    # Find the most self-contained, informative sentence across the whole clip,
    # rather than blindly copying the first few spoken words.
    raw_candidates = []
    for item in clip_segments:
        for sentence in re.split(r"(?<=[.!?])\s+", item["text"].strip()):
            sentence = re.sub(r"\s+", " ", sentence).strip(" -–—,;:")
            if sentence:
                raw_candidates.append(sentence)

    # If Whisper emitted fragments without punctuation, combine adjacent segments
    # into usable phrase candidates as a second pass.
    if len(raw_candidates) <= 1:
        for index in range(len(clip_segments)):
            combined = []
            for item in clip_segments[index:index + 3]:
                combined.append(item["text"].strip())
                candidate = " ".join(combined)
                if len(candidate.split()) >= 5:
                    raw_candidates.append(candidate)
                    break

    stopwords = (
        {"der", "die", "das", "und", "oder", "aber", "ich", "du", "er", "sie", "es",
         "wir", "ihr", "ist", "sind", "war", "waren", "ein", "eine", "einer", "einen",
         "mit", "zu", "von", "im", "in", "am", "an", "auf", "für", "dass", "weil",
         "also", "dann", "ja", "nein", "halt", "man", "noch", "schon", "wie", "was"}
        if language == "de"
        else {"the", "a", "an", "and", "or", "but", "i", "you", "he", "she", "it",
              "we", "they", "is", "are", "was", "were", "to", "of", "in", "on",
              "for", "that", "this", "with", "so", "then", "just", "really"}
    )

    scored = []
    for candidate in raw_candidates:
        cleaned = _clean_title_candidate(candidate, language)
        words = re.findall(r"\b[\w']+\b", cleaned)
        if not (4 <= len(words) <= 16):
            continue
        content_words = [word for word in words if word.lower() not in stopwords]
        if len(content_words) < 2:
            continue
        diversity = len(set(word.lower() for word in content_words)) / max(1, len(content_words))
        score = (
            min(len(words), 10) * 1.1
            + diversity * 4.0
            + (2.0 if re.search(r"[.!?]$", candidate) else 0.0)
            + (2.0 if "?" in candidate or "!" in candidate else 0.0)
        )
        if words[0].lower() in stopwords and len(words) < 7:
            score -= 2.0
        scored.append((score, cleaned))

    if scored:
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return scored[0][1]

    # Last-resort fallback: use a short real phrase from the transcript, never invent a topic.
    words = clip_words(clip_segments, start, end)
    fallback = " ".join(item["text"] for item in words[:7])
    title = _clean_title_candidate(fallback, language)
    return title or ("Dieser Moment" if language == "de" else "That moment")

def write_ass(segments, start: float, end: float, title: str, path: Path) -> None:
    """Write readable single-line captions with exact per-word colour changes."""
    visible = clip_words(segments, start, end)
    header = [
        "[Script Info]",
        "Title: ClipPilot captions",
        "ScriptType: v4.00+",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Subtitle,Arial,42,&H00FFFFFF,&H00FFFFFF,&H00101010,&H64000000,-1,0,0,0,100,100,0,0,1,3,1,2,70,70,300,1",
        "Style: Title,Arial,52,&H00000000,&H00000000,&H00000000,&H106CF4A8,-1,0,0,0,100,100,0,0,3,0,0,8,90,90,0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    events = []
    clean_title = ass_escape(title[:48])
    if clean_title:
        events.append(
            "Dialogue: 1,0:00:00.00,0:00:04.20,Title,,0,0,0,,"
            + r"{\an8\pos(540,162)\fad(220,280)}" + clean_title
        )

    groups = []
    current = []
    current_chars = 0
    max_chars = 31
    max_caption_seconds = 2.8

    def flush_group():
        nonlocal current, current_chars
        if current:
            groups.append(current)
        current = []
        current_chars = 0

    for item in visible:
        token = item["text"]
        proposed_chars = current_chars + (1 if current else 0) + len(token)
        proposed_duration = item["end"] - (current[0]["start"] if current else item["start"])
        previous_ends_sentence = bool(
            current and re.search(r"[.!?][\"')\]]*$", current[-1]["text"])
        )
        if current and (
            proposed_chars > max_chars
            or proposed_duration > max_caption_seconds
            or previous_ends_sentence
        ):
            flush_group()
        current.append(item)
        current_chars += (1 if current_chars else 0) + len(token)
    flush_group()

    # Each word gets its own short event. The complete phrase stays readable,
    # while the currently spoken word changes to the lime accent colour.
    for group in groups:
        escaped_words = [ass_escape(item["text"]) for item in group]
        relative_starts = [max(0.0, item["start"] - start) for item in group]
        relative_ends = [max(0.0, item["end"] - start) for item in group]

        for index, item in enumerate(group):
            event_start = relative_starts[index]
            natural_end = max(event_start + 0.07, relative_ends[index] + 0.16)
            if index + 1 < len(group):
                event_end = min(natural_end, relative_starts[index + 1])
                event_end = max(event_start + 0.06, event_end)
            else:
                event_end = natural_end

            pieces = []
            for word_index, word_text in enumerate(escaped_words):
                if word_index == index:
                    pieces.append(r"{\1c&H006CF4A8&}" + word_text + r"{\1c&H00FFFFFF&}")
                else:
                    pieces.append(word_text)
            caption_text = " ".join(pieces)
            events.append(
                f"Dialogue: 0,{ass_time(event_start)},{ass_time(event_end)},Subtitle,,0,0,0,,"
                + r"{\an2\pos(540,1510)}" + caption_text
            )

    path.write_text("\n".join(header + events) + "\n", encoding="utf-8")

def ffmpeg_sub_path(path: Path) -> str:
    return str(path).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def inspect_media(path: Path) -> dict:
    """Read media streams and duration via ffprobe."""
    probe = subprocess.run(
        [
            FFPROBE_BIN or "ffprobe",
            "-v", "error",
            "-show_entries", "stream=codec_type,width,height:stream_disposition=attached_pic",
            "-show_entries", "format=duration",
            "-of", "json", str(path),
        ],
        capture_output=True, text=True, check=True,
    )
    return json.loads(probe.stdout or "{}")


def process_source(source: Path, count: int, duration: int, model_name: str):
    count = max(1, min(10, int(count)))
    duration = max(15, min(90, int(duration)))
    job_id = secrets.token_hex(8)
    job_dir = OUT / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    try:
        media_info = inspect_media(source)
        streams = media_info.get("streams", [])
        video_streams = [stream for stream in streams if stream.get("codec_type") == "video" and not stream.get("disposition", {}).get("attached_pic", 0)]
        if not video_streams:
            raise HTTPException(
                422,
                "Die abgerufene Datei enthält nur Audio und keine Videospur. "
                "ClipPilot hat sie deshalb nicht als Video-Clip exportiert. "
                "Bitte denselben Link erneut versuchen oder ein anderes öffentliches Video testen."
            )
        total = float(media_info["format"]["duration"])
        if total < 5:
            raise HTTPException(400, "Das Video ist zu kurz.")
        # No application-imposed maximum source duration. Very long videos can
        # take substantially longer to transcribe and require adequate disk space.

        whisper = get_whisper(model_name)
        transcribed, transcription_info = whisper.transcribe(
            str(source),
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 400, "speech_pad_ms": 250},
            word_timestamps=True,
            beam_size=5,
            best_of=5,
            temperature=0.0,
            condition_on_previous_text=True,
        )
        segments = []
        for item in transcribed:
            item_words = []
            for word in (getattr(item, "words", None) or []):
                if word.start is None or word.end is None:
                    continue
                item_words.append({
                    "start": float(word.start),
                    "end": float(word.end),
                    "word": word.word,
                })
            segments.append({
                "start": float(item.start),
                "end": float(item.end),
                "text": item.text.strip(),
                "words": item_words,
            })
        windows = choose_windows(segments, duration, count, total)
        if not windows:
            raise HTTPException(
                422,
                "Es wurde keine klare Sprache erkannt. Bitte ein Video mit verständlicher Sprache testen.",
            )

        results = []
        for index, (start, end) in enumerate(windows, 1):
            clip_name = f"clip_{index:02d}.mp4"
            clip_path = job_dir / clip_name
            ass_path = job_dir / f"clip_{index:02d}.ass"
            clip_title = make_clip_title(
                segments, start, end,
                getattr(transcription_info, "language", None),
            )
            write_ass(segments, start, end, clip_title, ass_path)

            video_filter = (
                "crop='min(iw,ih*9/16)':ih,"
                "scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920"
                f",ass='{ffmpeg_sub_path(ass_path)}'"
            )

            command = [
                FFMPEG_BIN or "ffmpeg", "-y", "-ss", str(start), "-i", str(source),
                "-t", str(end - start),
                "-map", "0:v:0", "-map", "0:a?",
                "-vf", video_filter,
                "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
                str(clip_path),
            ]
            encoded = subprocess.run(command, capture_output=True, text=True)
            if encoded.returncode != 0:
                details = (encoded.stderr or encoded.stdout or "Unbekannter FFmpeg-Fehler").strip()
                raise HTTPException(
                    500,
                    "FFmpeg konnte den Clip nicht exportieren. Technische Meldung: "
                    + details[-1800:]
                )
            output_info = inspect_media(clip_path)
            output_streams = output_info.get("streams", [])
            output_video = [stream for stream in output_streams if stream.get("codec_type") == "video" and not stream.get("disposition", {}).get("attached_pic", 0)]
            if not output_video:
                clip_path.unlink(missing_ok=True)
                raise HTTPException(
                    500,
                    "Der Export enthält keine Videospur. ClipPilot hat den Clip vorsichtshalber verworfen."
                )
            results.append({
                "name": f"Highlight {index}",
                "title": clip_title,
                "duration": round(end - start, 1),
                "start": round(start, 2),
                "end": round(end, 2),
                "quality_score": round(score_window(segments, start, end), 2),
                "file": f"{job_id}/{clip_name}",
                "has_video": True,
                "has_audio": any(stream.get("codec_type") == "audio" for stream in output_streams),
            })

        return {
            "job": job_id,
            "clips": results,
            "transcript_segments": len(segments),
            "processing": "local",
        }
    except HTTPException:
        raise
    except FileNotFoundError as exc:
        raise HTTPException(
            500,
            "FFmpeg oder FFprobe wurde nicht gefunden. Bitte Update_ClipPilot.command ausführen "
            "und danach Start_ClipPilot.command erneut starten."
        ) from exc
    except Exception as exc:
        if "metadata_errors" in str(exc):
            raise HTTPException(
                500,
                "Die Audio-Bibliothek ist nicht kompatibel. Bitte ClipPilot mit Update_ClipPilot.command aktualisieren; "
                "dadurch wird PyAV auf eine kompatible Version unter 19 gesetzt."
            ) from exc
        raise HTTPException(500, f"Verarbeitung fehlgeschlagen: {exc}") from exc


@app.post("/api/process-link")
async def process_link(
    url: str = Form(...),
    count: int = Form(3),
    duration: int = Form(45),
    model: str = Form("base"),
    x_clippilot_token: Optional[str] = Header(None),
):
    auth(x_clippilot_token)
    youtube_url = validate_youtube_url(url)
    temporary_prefix = INBOX / secrets.token_hex(8)
    output_template = str(temporary_prefix) + ".%(ext)s"

    try:
        import yt_dlp

        options = {
            # Prefer a video stream (with or without embedded audio), merge audio if needed.
            "format": "bv*[height<=1080]+ba/b[height<=1080]/bv*+ba/b",
            "format_sort": ["hasvid", "res:1080", "fps", "vcodec", "acodec"],
            "outtmpl": output_template,
            "merge_output_format": "mp4",
            "quiet": False,
            "no_warnings": False,
            "noplaylist": True,
            # No application-imposed maximum file size. Actual downloads remain
            # limited by available disk space, network stability and source availability.
            "socket_timeout": 60,
            "retries": 10,
            "fragment_retries": 10,
            "extractor_retries": 5,
            "force_ipv4": True,
            "sleep_interval_requests": 1,
        }

        # Use yt-dlp's regular Python download flow. Its returned metadata includes
        # the real final path after a possible video/audio merge.
        with yt_dlp.YoutubeDL(options) as downloader:
            downloaded_info = downloader.extract_info(youtube_url, download=True)

        requested = downloaded_info.get("requested_downloads", []) if isinstance(downloaded_info, dict) else []
        reported_paths = []
        for item in requested:
            candidate_path = item.get("filepath") or item.get("_filename")
            if candidate_path:
                reported_paths.append(Path(candidate_path))
        final_path = downloaded_info.get("filepath") if isinstance(downloaded_info, dict) else None
        if final_path:
            reported_paths.append(Path(final_path))

        candidates = []
        seen_paths = set()
        for candidate in reported_paths + list(INBOX.glob(temporary_prefix.name + ".*")):
            try:
                resolved = candidate.expanduser().resolve()
            except Exception:
                continue
            if resolved in seen_paths or not resolved.is_file() or resolved.name.endswith(".part"):
                continue
            seen_paths.add(resolved)
            candidates.append(resolved)

        if not candidates:
            raise HTTPException(
                422,
                "yt-dlp meldet keinen fertigen Downloadpfad. Prüfe im Terminal die yt-dlp-Meldungen direkt oberhalb dieses Fehlers."
            )

        video_candidates = []
        probe_errors = []
        for candidate in candidates:
            try:
                media_info = inspect_media(candidate)
                streams = media_info.get("streams", [])
                has_video = any(
                    item.get("codec_type") == "video"
                    and not item.get("disposition", {}).get("attached_pic", 0)
                    for item in streams
                )
                if has_video:
                    has_audio = any(item.get("codec_type") == "audio" for item in streams)
                    video_candidates.append((candidate, has_audio, media_info))
                else:
                    probe_errors.append(f"{candidate.name}: keine Videospur")
            except Exception as probe_exc:
                probe_errors.append(f"{candidate.name}: {str(probe_exc)[:180]}")

        if not video_candidates:
            raise HTTPException(
                422,
                "yt-dlp hat den Download beendet, aber in den gemeldeten Dateien wurde keine Videospur gefunden. "
                "Dateien: " + ("; ".join(probe_errors[:6]) or "keine prüfbaren Videodateien") +
                ". Bitte die yt-dlp-Ausgabe im Terminal prüfen."
            )

        downloaded_video, _has_audio, _info = max(
            video_candidates,
            key=lambda item: (
                item[1],
                item[0].suffix.lower() == ".mp4",
                item[0].stat().st_size,
            ),
        )
        print(f"[ClipPilot] Verwende Videodatei: {downloaded_video}")
        return process_source(downloaded_video, count, duration, model)
    except HTTPException:
        raise
    except Exception as exc:
        message = str(exc)
        lower_message = message.lower()
        if "page needs to be reloaded" in lower_message or "javascript challenge" in lower_message:
            explanation = (
                "YouTube hat die aktuelle Player-/JavaScript-Prüfung abgewiesen. "
                "Bitte ClipPilot mit Update_ClipPilot.command aktualisieren und neu starten. "
                "Falls der Fehler bleibt, kann YouTube den Abruf dieses Videos oder der Verbindung vorübergehend blockieren."
            )
        elif "failed to resolve" in lower_message or "name or service not known" in lower_message or "nodename nor servname" in lower_message:
            explanation = (
                "Dein Mac konnte den YouTube-Videoserver (googlevideo.com) gerade nicht per DNS finden. "
                "ClipPilot versucht Downloads jetzt öfter und bevorzugt IPv4. "
                "Wenn der Fehler bleibt: WLAN kurz trennen und verbinden, VPN/Proxy testweise ausschalten "
                "und denselben Link danach erneut versuchen."
            )
        elif "sign in to confirm" in lower_message or "age-restricted" in lower_message:
            explanation = (
                "YouTube verlangt eine Anmeldung oder Altersbestätigung. "
                "ClipPilot kann diese Zugangsbeschränkung nicht umgehen. Bitte einen anderen öffentlich erreichbaren Link testen."
            )
        else:
            explanation = (
                "Der YouTube-Link konnte nicht verarbeitet werden. Prüfe, ob das Video öffentlich erreichbar ist. "
                "Private, geschützte oder zugangsbeschränkte Videos werden nicht freigeschaltet."
            )
        raise HTTPException(
            422,
            f"{explanation} Technischer Hinweis: {message[:350]}",
        ) from exc
    finally:
        for item in INBOX.glob(temporary_prefix.name + ".*"):
            try:
                item.unlink(missing_ok=True)
            except OSError:
                pass


# Kept for compatibility with older local builds. The new interface only uses YouTube links.
@app.post("/api/process")
async def process_video(
    video: UploadFile = File(...),
    count: int = Form(3),
    duration: int = Form(45),
    model: str = Form("base"),
    x_clippilot_token: Optional[str] = Header(None),
):
    auth(x_clippilot_token)
    if not video.filename:
        raise HTTPException(400, "Videodatei fehlt.")
    source = INBOX / (secrets.token_hex(8) + "_" + safe_filename(video.filename))
    try:
        with source.open("wb") as target:
            while chunk := await video.read(1024 * 1024):
                target.write(chunk)
        return process_source(source, count, duration, model)
    finally:
        source.unlink(missing_ok=True)


@app.get("/api/download/{file_path:path}")
def download(file_path: str):
    target = (OUT / file_path).resolve()
    if not str(target).startswith(str(OUT.resolve()) + os.sep) or not target.is_file():
        raise HTTPException(404, "Clip nicht gefunden.")
    return FileResponse(target, filename=target.name, media_type="video/mp4")


# --- ClipPilot 2.4.7: persistent, rights-confirmed Auto processing ---
AUTO_CONFIG_FILE = ROOT / "auto_config.json"
AUTO_HISTORY_FILE = ROOT / "auto_history.jsonl"
AUTO_DEFAULTS = {
    "enabled": False,
    "interval_seconds": 3600,
    "clips_per_video": 2,
    "clip_duration": 45,
    "sources": [],
    "source_index": 0,
    "last_run": None,
    "next_run": None,
}
AUTO_LOCK = asyncio.Lock()
AUTO_TASK = None


def read_auto_config():
    try:
        stored = json.loads(AUTO_CONFIG_FILE.read_text(encoding="utf-8"))
        config = {**AUTO_DEFAULTS, **stored}
        config["sources"] = config.get("sources", []) if isinstance(config.get("sources"), list) else []
        return config
    except Exception:
        return dict(AUTO_DEFAULTS)


def write_auto_config(config):
    AUTO_CONFIG_FILE.write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        AUTO_CONFIG_FILE.chmod(0o600)
    except OSError:
        pass


def auto_log(entry):
    entry["time"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with AUTO_HISTORY_FILE.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")


async def auto_cycle(force=False):
    config = read_auto_config()
    sources = config.get("sources", [])
    if not sources:
        auto_log({"event": "skipped", "reason": "Keine freigegebenen Quellen hinterlegt."})
        return
    async with AUTO_LOCK:
        # Pick next unprocessed source URL; do not loop/repost the same source indefinitely.
        idx = int(config.get("source_index", 0))
        if idx >= len(sources):
            auto_log({"event": "complete", "reason": "Alle eingetragenen Quellen wurden verarbeitet."})
            config["enabled"] = False
            config["next_run"] = None
            write_auto_config(config)
            return
        source = sources[idx]
        config["source_index"] = idx + 1
        config["last_run"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        config["next_run"] = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() + int(config.get("interval_seconds", 3600))))
        write_auto_config(config)
        auto_log({"event": "started", "source_index": idx, "url": source.get("url")})
        try:
            # Uses the same tested manual processing pipeline, with a conservative sequential queue.
            result = await asyncio.to_thread(
                asyncio.run,
                process_link(
                    url=source["url"],
                    count=int(config.get("clips_per_video", 2)),
                    duration=int(config.get("clip_duration", 45)),
                    model="small",
                    x_clippilot_token=TOKEN,
                ),
            )
            auto_log({"event": "finished", "source_index": idx, "url": source.get("url"), "result": result})
        except Exception as exc:
            auto_log({"event": "failed", "source_index": idx, "url": source.get("url"), "error": str(exc)[:600]})
        finally:
            # Re-read so a user toggle made during processing is not overwritten.
            current = read_auto_config()
            if current.get("enabled") and current.get("source_index", 0) < len(current.get("sources", [])):
                current["next_run"] = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() + int(current.get("interval_seconds", 3600))))
            else:
                current["enabled"] = False
                current["next_run"] = None
            write_auto_config(current)


async def auto_scheduler():
    # 2.6 no longer automatically downloads arbitrary URLs. The old saved
    # 2.4.7 configuration is explicitly paused during upgrade.
    config = read_auto_config()
    if config.get("enabled"):
        config["enabled"] = False
        config["next_run"] = None
        write_auto_config(config)
        auto_log({"event": "legacy_worker_paused", "reason": "ClipPilot 2.6 uses creator-supplied original media."})
    while True:
        await asyncio.sleep(30)


@app.on_event("startup")
async def start_auto_scheduler():
    global AUTO_TASK
    AUTO_TASK = asyncio.create_task(auto_scheduler())


@app.on_event("shutdown")
async def stop_auto_scheduler():
    global AUTO_TASK
    if AUTO_TASK:
        AUTO_TASK.cancel()
        try:
            await AUTO_TASK
        except asyncio.CancelledError:
            pass


@app.get("/api/auto/status")
def auto_status(x_clippilot_token: Optional[str] = Header(None)):
    auth(x_clippilot_token)
    config = read_auto_config()
    history = []
    if AUTO_HISTORY_FILE.exists():
        try:
            history = [json.loads(line) for line in AUTO_HISTORY_FILE.read_text(encoding="utf-8").splitlines()[-30:]]
        except Exception:
            history = []
    return {"version": "2.5.0-preview1", "config": config, "history": history, "upload_enabled": False,
            "upload_note": "Upload automatique non configuré. Il faudra une intégration API officielle avec authentification et autorisation."}


@app.post("/api/auto/config")
async def auto_config_update(payload: dict, x_clippilot_token: Optional[str] = Header(None)):
    auth(x_clippilot_token)
    config = read_auto_config()
    if "enabled" in payload:
        config["enabled"] = bool(payload["enabled"])
    if "interval_seconds" in payload:
        config["interval_seconds"] = max(3600, min(86400, int(payload["interval_seconds"])))
    if "clips_per_video" in payload:
        config["clips_per_video"] = max(1, min(5, int(payload["clips_per_video"])))
    if "clip_duration" in payload:
        config["clip_duration"] = max(30, min(70, int(payload["clip_duration"])))
    if payload.get("reset_sources"):
        config["source_index"] = 0
    if config["enabled"] and not config["sources"]:
        raise HTTPException(400, "Bitte zuerst mindestens eine freigegebene Quelle hinzufügen.")
    if config["enabled"] and not config.get("next_run"):
        config["next_run"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    if not config["enabled"]:
        config["next_run"] = None
    write_auto_config(config)
    return {"ok": True, "config": config}


@app.post("/api/auto/source")
async def auto_source_add(payload: dict, x_clippilot_token: Optional[str] = Header(None)):
    auth(x_clippilot_token)
    if not payload.get("rights_confirmed"):
        raise HTTPException(400, "Bestätige bitte, dass du die Rechte oder Erlaubnis zur Verarbeitung und Veröffentlichung dieser Quelle hast.")
    url = validate_youtube_url(str(payload.get("url", "")))
    config = read_auto_config()
    if any(item.get("url") == url for item in config["sources"]):
        raise HTTPException(409, "Diese Quelle ist bereits eingetragen.")
    config["sources"].append({"url": url, "rights_confirmed": True, "added": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
    write_auto_config(config)
    return {"ok": True, "sources": config["sources"]}


@app.delete("/api/auto/source/{source_index}")
def auto_source_delete(source_index: int, x_clippilot_token: Optional[str] = Header(None)):
    auth(x_clippilot_token)
    config = read_auto_config()
    if source_index < 0 or source_index >= len(config["sources"]):
        raise HTTPException(404, "Quelle nicht gefunden.")
    config["sources"].pop(source_index)
    config["source_index"] = min(config.get("source_index", 0), len(config["sources"]))
    write_auto_config(config)
    return {"ok": True, "sources": config["sources"]}


@app.post("/api/auto/run-now")
async def auto_run_now(x_clippilot_token: Optional[str] = Header(None)):
    auth(x_clippilot_token)
    raise HTTPException(410, "Der alte URL-Autoworker ist in ClipPilot 2.6 deaktiviert. Verwende YouTube Trend Studio und Creator-Originaldateien.")
    config = read_auto_config()
    if not config.get("sources"):
        raise HTTPException(400, "Bitte zuerst eine freigegebene Quelle hinzufügen.")
    if AUTO_LOCK.locked():
        raise HTTPException(409, "ClipPilot verarbeitet bereits einen Auto-Job.")
    # Run the next source immediately; reset to the first source after list completion.
    config["enabled"] = True
    if config.get("source_index", 0) >= len(config.get("sources", [])):
        config["source_index"] = 0
    config["next_run"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    write_auto_config(config)
    return {"ok": True, "message": "Auto-Modus gestartet; der Worker verarbeitet die nächste Quelle."}


# --- ClipPilot 2.5: Twitch channel/VOD discovery ---
from twitch_auto import create_router as create_twitch_router, scheduler_loop as twitch_scheduler_loop

app.include_router(create_twitch_router(auth))
TWITCH_TASK = None


@app.on_event("startup")
async def start_twitch_auto_scheduler():
    global TWITCH_TASK
    TWITCH_TASK = asyncio.create_task(twitch_scheduler_loop())


@app.on_event("shutdown")
async def stop_twitch_auto_scheduler():
    global TWITCH_TASK
    if TWITCH_TASK:
        TWITCH_TASK.cancel()
        try:
            await TWITCH_TASK
        except asyncio.CancelledError:
            pass


# --- ClipPilot 2.6: YouTube trend metadata + creator-supplied media ---
from youtube_trends import (
    create_router as create_youtube_router,
    scheduler_loop as youtube_scheduler_loop,
    find_authorized_channel,
)

app.include_router(create_youtube_router(auth))
YOUTUBE_TASK = None
CREATOR_MEDIA_STATE_FILE = ROOT / "creator_media_state.json"
PUBLISH_QUEUE_FILE = ROOT / "publish_queue.json"


def _read_local_json(path: Path, default):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, type(default)) else default
    except (OSError, ValueError, TypeError):
        return default


def _write_local_json(path: Path, value) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    try:
        path.chmod(0o600)
    except OSError:
        pass


@app.on_event("startup")
async def start_youtube_trend_scheduler():
    global YOUTUBE_TASK
    YOUTUBE_TASK = asyncio.create_task(youtube_scheduler_loop())


@app.on_event("shutdown")
async def stop_youtube_trend_scheduler():
    global YOUTUBE_TASK
    if YOUTUBE_TASK:
        YOUTUBE_TASK.cancel()
        try:
            await YOUTUBE_TASK
        except asyncio.CancelledError:
            pass


@app.get("/api/publish-queue")
def publish_queue_status(x_clippilot_token: Optional[str] = Header(None)):
    auth(x_clippilot_token)
    queue = _read_local_json(PUBLISH_QUEUE_FILE, [])
    return {
        "queue": sorted(queue, key=lambda item: item.get("scheduled_epoch", 0)),
        "interval_minutes": 30,
        "automatic_upload_enabled": False,
        "note": "Geplante Export-Warteschlange. Veröffentlichung erfolgt nach Prüfung manuell in TikTok.",
    }


@app.post("/api/creator-media/process")
async def process_creator_supplied_media(
    channel_id: str = Form(...),
    video_id: str = Form(...),
    video: UploadFile = File(...),
    count: int = Form(5),
    duration: int = Form(45),
    rights_confirmed: bool = Form(False),
    x_clippilot_token: Optional[str] = Header(None),
):
    auth(x_clippilot_token)
    if not rights_confirmed:
        raise HTTPException(400, "Bitte bestätige, dass der Creator diese Originaldatei zur Bearbeitung und Veröffentlichung bereitgestellt hat.")
    channel = find_authorized_channel(channel_id)
    if not channel:
        raise HTTPException(403, "Dieser Kanal ist nicht in ClipPilot als ausdrücklich freigegeben gespeichert.")
    if not channel.get("rights_confirmed") or not channel.get("external_publish_confirmed"):
        raise HTTPException(403, "Für diesen Kanal fehlt die ausdrückliche Erlaubnis zur externen Veröffentlichung.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,32}", str(video_id or "")):
        raise HTTPException(400, "Bitte eine gültige YouTube-Video-ID aus dem Trend-Kandidaten eingeben.")
    if not video.filename:
        raise HTTPException(400, "Bitte die Original-Videodatei des Creators auswählen.")
    suffix = Path(video.filename).suffix.lower()
    if suffix not in {".mp4", ".mov", ".mkv", ".webm", ".m4v"}:
        raise HTTPException(400, "Unterstützte Originaldateien: MP4, MOV, MKV, WEBM oder M4V.")

    processed = _read_local_json(CREATOR_MEDIA_STATE_FILE, [])
    if any(item.get("video_id") == video_id for item in processed):
        raise HTTPException(409, "Dieses Video wurde bereits verarbeitet. ClipPilot verhindert so doppelte Clip-Sets.")
    source_path = INBOX / (secrets.token_hex(8) + safe_filename(video.filename))
    digest = hashlib.sha256()
    total_bytes = 0
    try:
        with source_path.open("wb") as target:
            while chunk := await video.read(1024 * 1024):
                total_bytes += len(chunk)
                if shutil.disk_usage(INBOX).free < 512 * 1024 * 1024:
                    raise HTTPException(507, "Nicht genügend freier Speicherplatz auf dem Mac. Bitte Speicher freigeben und erneut versuchen.")
                digest.update(chunk)
                target.write(chunk)
        if total_bytes == 0:
            raise HTTPException(400, "Die ausgewählte Datei ist leer.")
        source_hash = digest.hexdigest()
        if any(item.get("sha256") == source_hash for item in processed):
            raise HTTPException(409, "Diese Originaldatei wurde bereits verarbeitet (identischer Datei-Fingerabdruck).")

        result = await asyncio.to_thread(
            process_source,
            source_path,
            max(1, min(10, int(count))),
            max(15, min(90, int(duration))),
            "small",
        )
        clips = result.get("clips", [])
        if not clips:
            raise HTTPException(422, "ClipPilot hat in der Originaldatei keine verwendbaren Clips gefunden.")

        now = time.time()
        queue = _read_local_json(PUBLISH_QUEUE_FILE, [])
        future_slots = [
            float(item.get("scheduled_epoch", 0))
            for item in queue
            if item.get("status", "ready") == "ready"
        ]
        next_slot = (int(now // 1800) + 1) * 1800
        if future_slots:
            next_slot = max(next_slot, max(future_slots) + 1800)

        queued = []
        for clip in clips:
            clip_id = secrets.token_hex(8)
            scheduled_epoch = next_slot
            next_slot += 1800
            entry = {
                "clip_id": clip_id,
                "video_id": video_id,
                "channel_id": channel_id,
                "channel_title": channel.get("channel_title", channel_id),
                "title": clip.get("title", "Highlight"),
                "name": clip.get("name", "Highlight"),
                "file": clip.get("file"),
                "duration": clip.get("duration"),
                "start": clip.get("start"),
                "end": clip.get("end"),
                "quality_score": clip.get("quality_score"),
                "sha256_source": source_hash,
                "status": "ready",
                "scheduled_epoch": scheduled_epoch,
                "scheduled_at": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(scheduled_epoch)),
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "manual_publish_required": True,
            }
            queue.append(entry)
            queued.append(entry)
        _write_local_json(PUBLISH_QUEUE_FILE, queue[-500:])
        processed.append({
            "video_id": video_id,
            "channel_id": channel_id,
            "sha256": source_hash,
            "filename": safe_filename(video.filename),
            "processed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "clip_ids": [item["clip_id"] for item in queued],
        })
        _write_local_json(CREATOR_MEDIA_STATE_FILE, processed)

        state_path = ROOT / "youtube_trends_state.json"
        state = _read_local_json(state_path, {})
        for candidate in state.get("candidates", []):
            if candidate.get("video_id") == video_id:
                candidate["status"] = "processed"
        _write_local_json(state_path, state)

        return {
            "ok": True,
            "job": result.get("job"),
            "created": len(clips),
            "queued": queued,
            "message": f"{len(clips)} Clip(s) erstellt. Die Warteschlange plant je einen Clip alle 30 Minuten; TikTok-Veröffentlichung bleibt manuell.",
        }
    finally:
        source_path.unlink(missing_ok=True)
        await video.close()


@app.post("/api/publish-queue/{clip_id}/mark-posted")
def publish_queue_mark_posted(clip_id: str, x_clippilot_token: Optional[str] = Header(None)):
    auth(x_clippilot_token)
    queue = _read_local_json(PUBLISH_QUEUE_FILE, [])
    for item in queue:
        if item.get("clip_id") == clip_id:
            item["status"] = "posted_manual"
            item["posted_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
            _write_local_json(PUBLISH_QUEUE_FILE, queue)
            return {"ok": True, "item": item}
    raise HTTPException(404, "Clip-Warteschlangen-Eintrag nicht gefunden.")


@app.post("/api/publish-queue/{clip_id}/skip")
def publish_queue_skip(clip_id: str, x_clippilot_token: Optional[str] = Header(None)):
    auth(x_clippilot_token)
    queue = _read_local_json(PUBLISH_QUEUE_FILE, [])
    for item in queue:
        if item.get("clip_id") == clip_id:
            item["status"] = "skipped"
            _write_local_json(PUBLISH_QUEUE_FILE, queue)
            return {"ok": True}
    raise HTTPException(404, "Clip-Warteschlangen-Eintrag nicht gefunden.")

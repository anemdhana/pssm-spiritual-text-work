#!/usr/bin/env python3
"""
YouTube Captions / Transcript Extractor – Spiritual Edition
-----------------------------------------------------------
Extracts captions from a YouTube playlist (or single video).

Language behaviour
------------------
* Discovers every caption track YouTube exposes for a video
  (manual / original + auto-generated + any extra languages).
* Prefers official/manual tracks over auto-generated ones.
* Can download the original-language track, preferred languages,
  or every available language for each video.

When official captions are missing, optionally falls back to
local Whisper speech-to-text (the “other way”).

Usage examples:
  python youtube_captions_playlist.py PLXXXXXXXXXXXXXXXXXXXXXXXX
  python youtube_captions_playlist.py "https://www.youtube.com/playlist?list=PL..."
  python youtube_captions_playlist.py TaGRdJJ6no0
  python youtube_captions_playlist.py PL... -l te en -o ./transcripts
  python youtube_captions_playlist.py TaGRdJJ6no0 --list-langs
  python youtube_captions_playlist.py TaGRdJJ6no0 --original
  python youtube_captions_playlist.py TaGRdJJ6no0 --all-langs
  python youtube_captions_playlist.py PL... --whisper --model small
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Optional backends
# ---------------------------------------------------------------------------
try:
    from youtube_transcript_api import YouTubeTranscriptApi
    from youtube_transcript_api._errors import (
        TranscriptsDisabled,
        NoTranscriptFound,
        VideoUnavailable,
        RequestBlocked,
        IpBlocked,
    )
    HAS_YTA = True
except ImportError:
    HAS_YTA = False

try:
    import yt_dlp
    HAS_YTDLP = True
except ImportError:
    HAS_YTDLP = False

try:
    import whisper
    HAS_WHISPER = True
except ImportError:
    HAS_WHISPER = False


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def extract_video_id(url_or_id: str) -> str:
    patterns = [
        r"(?:v=|\/)([0-9A-Za-z_-]{11}).*",
        r"(?:youtu\.be\/)([0-9A-Za-z_-]{11})",
        r"(?:embed\/)([0-9A-Za-z_-]{11})",
        r"^([0-9A-Za-z_-]{11})$",
    ]
    for pattern in patterns:
        m = re.search(pattern, url_or_id)
        if m:
            return m.group(1)
    raise ValueError(f"Could not extract video ID from: {url_or_id}")


def extract_playlist_id(url_or_id: str) -> str | None:
    patterns = [
        r"(?:list=)([0-9A-Za-z_-]+)",
        r"^PL([0-9A-Za-z_-]+)$",
        r"^(UU[0-9A-Za-z_-]+)$",
        r"^(OL[0-9A-Za-z_-]+)$",
    ]
    for pattern in patterns:
        m = re.search(pattern, url_or_id)
        if m:
            pid = m.group(1)
            if not pid.startswith(("PL", "UU", "OL", "RD", "LL")):
                pid = "PL" + pid
            return pid
    return None


def sanitize_filename(name: str, max_len: int = 90) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:max_len] or "untitled"


def format_timestamp(seconds: float, ms: bool = True) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    milli = int(round((seconds - int(seconds)) * 1000))
    if ms:
        return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"
    return f"{h:02d}:{m:02d}:{s:02d}"


def format_timestamp_short(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    if h:
        return f"[{h}:{m:02d}:{s:02d}]"
    return f"[{m:02d}:{s:02d}]"


def normalize_lang_code(code: str | None) -> str:
    if not code:
        return "und"
    code = code.strip().lower().replace("_", "-")
    # keep primary subtag (te-IN → te) for filename stability
    return code.split("-")[0] if code else "und"


# ---------------------------------------------------------------------------
# Playlist / video discovery
# ---------------------------------------------------------------------------
def get_playlist_entries(playlist_id_or_url: str) -> list[dict[str, Any]]:
    if not HAS_YTDLP:
        raise RuntimeError("yt-dlp is required.  pip install yt-dlp")

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "skip_download": True,
        "ignoreerrors": True,
    }

    url = playlist_id_or_url
    if not url.startswith("http"):
        if extract_playlist_id(url):
            url = f"https://www.youtube.com/playlist?list={url}"
        else:
            url = f"https://www.youtube.com/watch?v={url}"

    entries = []
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if info is None:
            raise RuntimeError("Could not extract playlist/video info")

        if info.get("_type") != "playlist" and info.get("id"):
            entries.append({
                "id": info["id"],
                "title": info.get("title") or info["id"],
                "duration": info.get("duration"),
                "description": info.get("description") or "",
                "url": f"https://www.youtube.com/watch?v={info['id']}",
            })
            return entries

        for e in info.get("entries") or []:
            if not e or not e.get("id"):
                continue
            entries.append({
                "id": e["id"],
                "title": e.get("title") or e["id"],
                "duration": e.get("duration"),
                "description": e.get("description") or "",
                "url": f"https://www.youtube.com/watch?v={e['id']}",
            })
    return entries


def get_video_description(video_id: str) -> str:
    """Fetch full description when flat extraction did not provide it."""
    if not HAS_YTDLP:
        return ""
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True}) as ydl:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
            return (info or {}).get("description") or ""
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Language discovery
# ---------------------------------------------------------------------------
def list_available_transcripts(video_id: str) -> list[dict[str, Any]]:
    """
    Return every caption track YouTube exposes for this video.

    Each entry:
      {
        "language_code": "te",
        "language": "Telugu",
        "is_generated": False,   # True = auto-captions
        "is_translatable": True,
        "is_original": True,     # best-effort: first non-generated track
        "source": "youtube-transcript-api" | "yt-dlp",
      }
    Manual/official tracks are listed before auto-generated ones.
    """
    tracks: list[dict[str, Any]] = []
    seen: set[str] = set()

    # --- youtube-transcript-api (richest metadata) ---
    if HAS_YTA:
        try:
            api = YouTubeTranscriptApi()
            transcript_list = api.list(video_id)
            manual_first: list[dict[str, Any]] = []
            generated: list[dict[str, Any]] = []
            for t in transcript_list:
                code = normalize_lang_code(getattr(t, "language_code", None) or "")
                key = f"{code}:{'gen' if t.is_generated else 'man'}"
                if key in seen:
                    continue
                seen.add(key)
                entry = {
                    "language_code": code,
                    "language": getattr(t, "language", code) or code,
                    "is_generated": bool(t.is_generated),
                    "is_translatable": bool(getattr(t, "is_translatable", False)),
                    "is_original": False,  # set below
                    "source": "youtube-transcript-api",
                    "_raw": t,
                }
                if t.is_generated:
                    generated.append(entry)
                else:
                    manual_first.append(entry)
            # Mark the first manual track as original (YouTube's primary upload language)
            if manual_first:
                manual_first[0]["is_original"] = True
            elif generated:
                # no manual track — treat first auto track as best available
                generated[0]["is_original"] = True
            tracks.extend(manual_first)
            tracks.extend(generated)
        except (TranscriptsDisabled, NoTranscriptFound, VideoUnavailable,
                RequestBlocked, IpBlocked):
            pass
        except Exception:
            pass

    # --- yt-dlp subtitle catalogue (fills gaps / alternate codes) ---
    if HAS_YTDLP:
        try:
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True}) as ydl:
                info = ydl.extract_info(
                    f"https://www.youtube.com/watch?v={video_id}", download=False
                ) or {}
            for bucket, is_gen in (
                (info.get("subtitles") or {}, False),
                (info.get("automatic_captions") or {}, True),
            ):
                for code, _formats in bucket.items():
                    ncode = normalize_lang_code(code)
                    key = f"{ncode}:{'gen' if is_gen else 'man'}"
                    if key in seen:
                        continue
                    seen.add(key)
                    tracks.append({
                        "language_code": ncode,
                        "language": code,
                        "is_generated": is_gen,
                        "is_translatable": False,
                        "is_original": False,
                        "source": "yt-dlp",
                        "_raw": None,
                    })
            # if still no original flag, mark first non-generated
            if tracks and not any(t["is_original"] for t in tracks):
                for t in tracks:
                    if not t["is_generated"]:
                        t["is_original"] = True
                        break
                else:
                    tracks[0]["is_original"] = True
        except Exception:
            pass

    return tracks


def print_available_languages(video_id: str, title: str | None = None) -> list[dict[str, Any]]:
    tracks = list_available_transcripts(video_id)
    label = title or video_id
    print(f"\nAvailable caption tracks for: {label}")
    print(f"  Video: https://www.youtube.com/watch?v={video_id}")
    if not tracks:
        print("  (none found)")
        return tracks
    print(f"  {'Code':<8} {'Kind':<12} {'Original':<10} {'Language':<24} Source")
    print(f"  {'-'*8} {'-'*12} {'-'*10} {'-'*24} {'-'*16}")
    for t in tracks:
        kind = "auto" if t["is_generated"] else "manual"
        orig = "yes" if t["is_original"] else ""
        print(f"  {t['language_code']:<8} {kind:<12} {orig:<10} {t['language']:<24} {t['source']}")
    return tracks


def select_languages_to_fetch(
    tracks: list[dict[str, Any]],
    preferred: list[str],
    *,
    all_langs: bool = False,
    original_only: bool = False,
) -> list[str]:
    """
    Decide which language codes to download.

    Priority when not --all-langs / --original:
      1. Preferred list (te, en, …) matching available tracks (manual preferred)
      2. If none of preferred exist → original track
      3. Else first available track
    """
    if not tracks:
        return list(preferred)  # still try preferred; fetch may fail later

    by_code: dict[str, list[dict]] = {}
    for t in tracks:
        by_code.setdefault(t["language_code"], []).append(t)

    def best_code(code: str) -> str | None:
        c = normalize_lang_code(code)
        if c not in by_code:
            return None
        # prefer manual over generated for same code
        ordered = sorted(by_code[c], key=lambda x: (x["is_generated"],))
        return ordered[0]["language_code"]

    if original_only:
        for t in tracks:
            if t["is_original"]:
                return [t["language_code"]]
        return [tracks[0]["language_code"]]

    if all_langs:
        # unique codes, manual variants first in overall order
        codes: list[str] = []
        seen: set[str] = set()
        for t in tracks:
            c = t["language_code"]
            if c not in seen:
                seen.add(c)
                codes.append(c)
        return codes

    # preferred order
    selected: list[str] = []
    seen: set[str] = set()
    for pref in preferred:
        c = best_code(pref)
        if c and c not in seen:
            selected.append(c)
            seen.add(c)

    if selected:
        return selected

    # fallback: original then first
    for t in tracks:
        if t["is_original"]:
            return [t["language_code"]]
    return [tracks[0]["language_code"]]


# ---------------------------------------------------------------------------
# Subtitle backends
# ---------------------------------------------------------------------------
def fetch_with_ytdlp(video_id: str, languages: list[str], out_dir: Path) -> Path | None:
    if not HAS_YTDLP:
        return None

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": languages,
        "subtitlesformat": "srt",
        "outtmpl": str(out_dir / f"{video_id}.%(ext)s"),
    }
    url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
    except Exception:
        return None

    for lang in languages:
        candidate = out_dir / f"{video_id}.{lang}.srt"
        if candidate.exists():
            return candidate
    for p in out_dir.glob(f"{video_id}*.srt"):
        return p
    return None


def fetch_with_transcript_api(
    video_id: str,
    language: str,
    tracks: list[dict[str, Any]] | None = None,
) -> tuple[list[dict] | None, str | None]:
    """
    Fetch one language. Prefer manual track over auto-generated.
    Returns (snippets, resolved_lang_code).
    """
    if not HAS_YTA:
        return None, None

    lang = normalize_lang_code(language)
    api = YouTubeTranscriptApi()

    # Prefer the pre-discovered raw transcript object when available
    if tracks:
        candidates = [t for t in tracks if t["language_code"] == lang and t.get("_raw") is not None]
        candidates.sort(key=lambda t: t["is_generated"])  # manual first
        for t in candidates:
            try:
                data = t["_raw"].fetch()
                snippets = [
                    {
                        "text": s["text"] if isinstance(s, dict) else s.text,
                        "start": s["start"] if isinstance(s, dict) else s.start,
                        "duration": (
                            s.get("duration", 2.0) if isinstance(s, dict)
                            else getattr(s, "duration", 2.0)
                        ),
                    }
                    for s in data
                ]
                if snippets:
                    return snippets, lang
            except Exception:
                continue

    # Direct fetch by language list
    try:
        fetched = api.fetch(video_id, languages=[lang])
        snippets = [{"text": s.text, "start": s.start, "duration": s.duration} for s in fetched]
        if snippets:
            return snippets, lang
    except Exception:
        pass

    # list() walk
    try:
        transcript_list = api.list(video_id)
        transcript = None
        try:
            transcript = transcript_list.find_transcript([lang])
        except Exception:
            try:
                transcript = transcript_list.find_generated_transcript([lang])
            except Exception:
                transcript = None
        if transcript is None:
            return None, None
        data = transcript.fetch()
        snippets = [
            {
                "text": s["text"] if isinstance(s, dict) else s.text,
                "start": s["start"] if isinstance(s, dict) else s.start,
                "duration": (
                    s.get("duration", 2.0) if isinstance(s, dict)
                    else getattr(s, "duration", 2.0)
                ),
            }
            for s in data
        ]
        return (snippets or None), lang
    except (TranscriptsDisabled, NoTranscriptFound, VideoUnavailable, RequestBlocked, IpBlocked):
        return None, None
    except Exception:
        return None, None


def fetch_with_whisper(
    video_id: str,
    model_name: str = "base",
    language: str | None = "te",
    out_dir: Path | None = None,
) -> list[dict] | None:
    """
    Alternative method: download audio → transcribe with Whisper.
    Useful when the video has no official / auto captions.
    """
    if not HAS_WHISPER or not HAS_YTDLP:
        return None

    print(f"     … Whisper fallback ({model_name}) – downloading audio")
    tmpdir = Path(tempfile.mkdtemp(prefix="ytwhisper_"))

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "format": "bestaudio/best",
        "outtmpl": str(tmpdir / f"{video_id}.%(ext)s"),
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "128",
        }],
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([f"https://www.youtube.com/watch?v={video_id}"])
    except Exception as e:
        print(f"     ✗ Audio download failed: {e}")
        return None

    candidates = list(tmpdir.glob(f"{video_id}*.mp3"))
    if not candidates:
        return None
    audio_path = candidates[0]

    try:
        model = whisper.load_model(model_name)
        result = model.transcribe(
            str(audio_path),
            language=language if language and language != "auto" else None,
            verbose=False,
            fp16=False,
        )
    except Exception as e:
        print(f"     ✗ Whisper failed: {e}")
        return None
    finally:
        for f in tmpdir.glob("*"):
            try:
                f.unlink()
            except Exception:
                pass
        try:
            tmpdir.rmdir()
        except Exception:
            pass

    snippets = []
    for seg in result.get("segments") or []:
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        snippets.append({
            "text": text,
            "start": float(seg.get("start", 0)),
            "duration": float(seg.get("end", 0)) - float(seg.get("start", 0)),
        })
    return snippets or None


def parse_srt(path: Path) -> list[dict]:
    content = path.read_text(encoding="utf-8", errors="replace")
    blocks = re.split(r"\n\s*\n", content.strip())
    snippets = []
    for block in blocks:
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if len(lines) < 2:
            continue
        ts_line = None
        text_lines = []
        for line in lines:
            if "-->" in line:
                ts_line = line
            elif not line.isdigit():
                text_lines.append(line)
        if not ts_line or not text_lines:
            continue
        try:
            start_str, end_str = [x.strip() for x in ts_line.split("-->")]
            start = srt_time_to_seconds(start_str)
            end = srt_time_to_seconds(end_str)
            text = " ".join(text_lines)
            snippets.append({"text": text, "start": start, "duration": end - start})
        except Exception:
            continue
    return snippets


def srt_time_to_seconds(t: str) -> float:
    t = t.replace(",", ".")
    parts = t.split(":")
    if len(parts) == 3:
        h, m, s = parts
        return int(h) * 3600 + int(m) * 60 + float(s)
    if len(parts) == 2:
        m, s = parts
        return int(m) * 60 + float(s)
    return float(parts[0])


def snippets_to_srt(snippets: list[dict]) -> str:
    lines = []
    for i, s in enumerate(snippets, 1):
        start = s["start"]
        end = start + s.get("duration", 3.0)
        text = s["text"].strip().replace("\n", " ")
        if not text:
            continue
        lines.append(str(i))
        lines.append(f"{format_timestamp(start)} --> {format_timestamp(end)}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Spiritual-reading Markdown
# ---------------------------------------------------------------------------
def snippets_to_spiritual_md(
    snippets: list[dict],
    title: str,
    video_id: str,
    description: str = "",
    include_timestamps: bool = True,
    source_method: str = "",
    language: str = "",
) -> str:
    header = [
        f"# {title}",
        "",
        f"**Video:** https://www.youtube.com/watch?v={video_id}  ",
        f"**ID:** `{video_id}`",
    ]
    if language:
        header.append(f"**Language:** `{language}`")
    if source_method:
        header.append(f"**Transcript source:** {source_method}")
    header += ["", "---", ""]

    if description:
        desc = description.strip().split("\n\n")[0].strip()
        if len(desc) > 40:
            header += [f"> {desc}", "", "---", ""]

    if not snippets:
        header.append("*No transcript available for this video.*")
        return "\n".join(header)

    body: list[str] = []
    buffer: list[str] = []
    para_start = snippets[0]["start"]
    last_end = 0.0

    def flush():
        nonlocal buffer, para_start
        if not buffer:
            return
        text = " ".join(buffer)
        text = re.sub(r"\s+", " ", text).strip()
        text = re.sub(r"\b(uh|um|ah)\b", "", text, flags=re.I)
        text = re.sub(r"\s{2,}", " ", text).strip()
        if not text:
            buffer = []
            return
        if include_timestamps:
            body.append(f"{format_timestamp_short(para_start)}  {text}")
        else:
            body.append(text)
        body.append("")
        buffer = []

    for s in snippets:
        text = s["text"].strip().replace("\n", " ")
        if not text:
            continue
        start = s["start"]
        dur = s.get("duration", 2.0)
        gap = start - last_end
        if buffer and (gap > 2.8 or len(" ".join(buffer)) > 320):
            flush()
            para_start = start
        if not buffer:
            para_start = start
        buffer.append(text)
        last_end = start + dur

    flush()
    return "\n".join(header + body)


# ---------------------------------------------------------------------------
# Process one language for one video
# ---------------------------------------------------------------------------
def process_one_language(
    video: dict[str, Any],
    lang: str,
    tracks: list[dict[str, Any]],
    out_dir: Path,
    with_timestamps: bool = True,
    use_whisper: bool = False,
    whisper_model: str = "base",
    whisper_lang: str | None = "te",
    multi_lang: bool = False,
) -> dict[str, Any]:
    vid = video["id"]
    title = video.get("title") or vid
    safe_title = sanitize_filename(title)
    description = video.get("description") or ""

    result = {
        "id": vid,
        "title": title,
        "lang": lang,
        "status": "failed",
        "srt": None,
        "md": None,
        "method": None,
        "error": None,
    }

    snippets = None
    method = None
    resolved_lang = lang

    # 1. youtube-transcript-api
    snippets, resolved_lang = fetch_with_transcript_api(vid, lang, tracks)
    if snippets:
        method = "youtube-transcript-api"
        resolved_lang = resolved_lang or lang

    # 2. yt-dlp subtitles
    if not snippets:
        srt_path = fetch_with_ytdlp(vid, [lang], out_dir)
        if srt_path and srt_path.exists():
            snippets = parse_srt(srt_path)
            method = "yt-dlp"
            resolved_lang = srt_path.stem.split(".")[-1] if "." in srt_path.stem else lang
            # rename into final pattern below

    # 3. Whisper (only for the first/primary language attempt)
    if not snippets and use_whisper:
        wlang = whisper_lang or lang
        snippets = fetch_with_whisper(vid, model_name=whisper_model, language=wlang)
        if snippets:
            method = f"whisper-{whisper_model}"
            resolved_lang = wlang or "auto"

    if not snippets:
        result["error"] = f"No captions for language '{lang}'"
        return result

    lang_tag = normalize_lang_code(resolved_lang or lang)
    # Include language in filename when multi-lang run or non-default
    if multi_lang:
        stem = f"{safe_title}_{vid}_{lang_tag}"
    else:
        stem = f"{safe_title}_{vid}"

    # SRT
    srt_content = snippets_to_srt(snippets)
    srt_path = out_dir / f"{stem}.srt"
    srt_path.write_text(srt_content, encoding="utf-8")
    result["srt"] = str(srt_path)

    if not description:
        description = get_video_description(vid)

    md_content = snippets_to_spiritual_md(
        snippets,
        title=title,
        video_id=vid,
        description=description,
        include_timestamps=with_timestamps,
        source_method=method or "",
        language=lang_tag,
    )
    md_path = out_dir / f"{stem}.md"
    md_path.write_text(md_content, encoding="utf-8")
    result["md"] = str(md_path)
    result["method"] = method
    result["lang"] = lang_tag
    result["status"] = "ok"
    return result


def process_video(
    video: dict[str, Any],
    languages: list[str],
    out_dir: Path,
    with_timestamps: bool = True,
    use_whisper: bool = False,
    whisper_model: str = "base",
    whisper_lang: str | None = "te",
    all_langs: bool = False,
    original_only: bool = False,
    list_langs: bool = False,
) -> list[dict[str, Any]]:
    """
    Process one video. Returns a list of per-language result dicts.
    """
    vid = video["id"]
    title = video.get("title") or vid
    print(f"  → {title[:72]}")

    tracks = list_available_transcripts(vid)

    if list_langs:
        print_available_languages(vid, title)
        # still continue to download based on flags

    if tracks:
        kinds = []
        for t in tracks:
            tag = t["language_code"]
            if t["is_original"]:
                tag += "*"
            if t["is_generated"]:
                tag += "~"
            kinds.append(tag)
        print(f"     tracks: {', '.join(kinds)}  (* original, ~ auto)")

    selected = select_languages_to_fetch(
        tracks,
        preferred=languages,
        all_langs=all_langs,
        original_only=original_only,
    )
    multi = len(selected) > 1 or all_langs

    print(f"     downloading: {', '.join(selected)}")

    results: list[dict[str, Any]] = []
    for i, lang in enumerate(selected):
        # Whisper only on the first language if everything else failed
        allow_whisper = use_whisper and i == 0
        res = process_one_language(
            video,
            lang=lang,
            tracks=tracks,
            out_dir=out_dir,
            with_timestamps=with_timestamps,
            use_whisper=allow_whisper,
            whisper_model=whisper_model,
            whisper_lang=whisper_lang,
            multi_lang=multi,
        )
        results.append(res)
        if res["status"] == "ok":
            print(f"     ✓ [{res['method']}|{res['lang']}] → {Path(res['md']).name}")
        else:
            print(f"     ✗ {lang}: {res.get('error') or 'failed'}")

    # If nothing worked and whisper enabled but we didn't try (no tracks / all failed)
    if use_whisper and not any(r["status"] == "ok" for r in results):
        print("     … retrying with Whisper on primary language")
        res = process_one_language(
            video,
            lang=languages[0] if languages else "te",
            tracks=tracks,
            out_dir=out_dir,
            with_timestamps=with_timestamps,
            use_whisper=True,
            whisper_model=whisper_model,
            whisper_lang=whisper_lang,
            multi_lang=False,
        )
        results.append(res)
        if res["status"] == "ok":
            print(f"     ✓ [{res['method']}|{res['lang']}] → {Path(res['md']).name}")

    if not results:
        results.append({
            "id": vid,
            "title": title,
            "lang": None,
            "status": "failed",
            "srt": None,
            "md": None,
            "method": None,
            "error": "No captions available",
        })
    return results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract timestamped transcripts from a YouTube playlist/video. "
                    "Supports original language, preferred languages, or all available tracks.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples
--------
  # Preferred languages (Telugu first, then English)
  python youtube_captions_playlist.py PL9tY0BWXOZFjPukKYYZRPLCVscrBea0bN

  # List every caption language available for one video
  python youtube_captions_playlist.py TaGRdJJ6no0 --list-langs

  # Download only the original / primary language track
  python youtube_captions_playlist.py TaGRdJJ6no0 --original

  # Download every available language for each video
  python youtube_captions_playlist.py TaGRdJJ6no0 --all-langs

  # Preferred list + also list what exists
  python youtube_captions_playlist.py PL... -l te en hi --list-langs

  # Whisper fallback when no captions exist
  python youtube_captions_playlist.py PL... --whisper --model small
""",
    )
    parser.add_argument("playlist_or_video", help="Playlist ID/URL or single video ID/URL")
    parser.add_argument(
        "-l", "--languages", nargs="+", default=["te", "en", "en-orig"],
        help="Preferred language codes in priority order (default: te en en-orig). "
             "Used when neither --all-langs nor --original is set.",
    )
    parser.add_argument("-o", "--output", default=None, help="Output directory")
    parser.add_argument(
        "--no-timestamps", action="store_true",
        help="Omit timestamps from the Markdown reading version",
    )
    parser.add_argument("--list-only", action="store_true", help="Only list videos and exit")
    parser.add_argument(
        "--list-langs", action="store_true",
        help="Print all available caption languages for each video (still downloads unless combined with --list-only)",
    )
    parser.add_argument(
        "--original", action="store_true",
        help="Download only the original / primary language track for each video",
    )
    parser.add_argument(
        "--all-langs", action="store_true",
        help="Download every available caption language for each video",
    )
    parser.add_argument(
        "--whisper", action="store_true",
        help="Enable Whisper speech-to-text fallback when no captions exist",
    )
    parser.add_argument(
        "--model", default="base",
        choices=["tiny", "base", "small", "medium", "large", "large-v2", "large-v3"],
        help="Whisper model size (default: base). Larger = more accurate, slower.",
    )
    parser.add_argument(
        "--whisper-lang", default="te",
        help="Language hint for Whisper (default: te). Use 'auto' for detection.",
    )
    parser.add_argument(
        "--langs-json", action="store_true",
        help="With --list-langs, also write available languages to langs_<video_id>.json",
    )

    args = parser.parse_args()

    if args.original and args.all_langs:
        print("Use only one of --original or --all-langs.", file=sys.stderr)
        sys.exit(2)

    if not HAS_YTDLP and not HAS_YTA:
        print(
            "Error: need yt-dlp or youtube-transcript-api\n"
            "  pip install yt-dlp youtube-transcript-api",
            file=sys.stderr,
        )
        sys.exit(1)

    if args.whisper and not HAS_WHISPER:
        print("Whisper requested but not installed.\n  pip install openai-whisper", file=sys.stderr)
        print("Continuing without Whisper fallback…")
        args.whisper = False

    print("Discovering videos…")
    try:
        entries = get_playlist_entries(args.playlist_or_video)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if not entries:
        print("No videos found.", file=sys.stderr)
        sys.exit(1)

    print(f"Found {len(entries)} video(s).\n")

    if args.list_only and not args.list_langs:
        for i, e in enumerate(entries, 1):
            dur = f"{int(e['duration']//60)}:{int(e['duration']%60):02d}" if e.get("duration") else "?"
            print(f"{i:3d}. [{e['id']}] ({dur}) {e['title']}")
        return

    # list-only + list-langs → just catalogue languages
    if args.list_only and args.list_langs:
        for i, e in enumerate(entries, 1):
            print(f"\n[{i}/{len(entries)}]")
            tracks = print_available_languages(e["id"], e.get("title"))
            if args.langs_json:
                out = Path(args.output) if args.output else Path(".")
                out.mkdir(parents=True, exist_ok=True)
                payload = [{k: v for k, v in t.items() if k != "_raw"} for t in tracks]
                (out / f"langs_{e['id']}.json").write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
                )
        return

    if args.output:
        out_dir = Path(args.output)
    else:
        pid = extract_playlist_id(args.playlist_or_video) or extract_video_id(args.playlist_or_video)
        out_dir = Path(f"transcripts_{sanitize_filename(pid)}")
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"Output folder: {out_dir.resolve()}\n")

    mode = "all languages" if args.all_langs else (
        "original only" if args.original else f"preferred ({', '.join(args.languages)})"
    )
    print(f"Language mode: {mode}\n")

    all_results: list[dict[str, Any]] = []
    for i, video in enumerate(entries, 1):
        print(f"[{i}/{len(entries)}]")
        if args.langs_json:
            tracks = list_available_transcripts(video["id"])
            payload = [{k: v for k, v in t.items() if k != "_raw"} for t in tracks]
            (out_dir / f"langs_{video['id']}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        batch = process_video(
            video,
            languages=args.languages,
            out_dir=out_dir,
            with_timestamps=not args.no_timestamps,
            use_whisper=args.whisper,
            whisper_model=args.model,
            whisper_lang=None if args.whisper_lang == "auto" else args.whisper_lang,
            all_langs=args.all_langs,
            original_only=args.original,
            list_langs=args.list_langs,
        )
        all_results.extend(batch)

    # Master index
    index_lines = [
        "# Transcript Index – Spiritual Edition",
        "",
        f"**Source:** `{args.playlist_or_video}`  ",
        f"**Videos:** {len(entries)}  ",
        f"**Language mode:** {mode}  ",
        f"**Whisper fallback:** {'enabled (' + args.model + ')' if args.whisper else 'disabled'}",
        "",
        "| # | Status | Lang | Method | Title | Files |",
        "|---|--------|------|--------|-------|-------|",
    ]
    for i, r in enumerate(all_results, 1):
        status = "✅" if r["status"] == "ok" else "❌"
        method = r.get("method") or "-"
        lang = r.get("lang") or "-"
        title = (r.get("title") or "").replace("|", "\\|")
        files = []
        if r.get("md"):
            files.append(f"[MD]({Path(r['md']).name})")
        if r.get("srt"):
            files.append(f"[SRT]({Path(r['srt']).name})")
        files_str = " ".join(files) if files else (r.get("error") or "")
        index_lines.append(
            f"| {i} | {status} | {lang} | {method} | {title} | {files_str} |"
        )

    index_path = out_dir / "00_INDEX.md"
    index_path.write_text("\n".join(index_lines), encoding="utf-8")

    ok = sum(1 for r in all_results if r["status"] == "ok")
    print("\n" + "=" * 60)
    print(f"Done.  {ok}/{len(all_results)} transcript(s) saved.")
    print(f"Index : {index_path}")
    print(f"Folder: {out_dir.resolve()}")
    print("=" * 60)


if __name__ == "__main__":
    main()

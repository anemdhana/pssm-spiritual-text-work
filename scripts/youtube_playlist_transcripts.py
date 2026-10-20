#!/usr/bin/env python3
"""
YouTube Playlist Transcript Extractor
-------------------------------------
Fetches every video in a playlist, extracts captions (manual preferred,
auto-generated as fallback), saves each transcript, and writes a clear log
of what succeeded and what failed.

Enhancements:
- Skip videos whose transcript (or audio fallback) already exists.
- When captions are disabled / missing, optionally download audio instead
  (same approach as yt_download_audio.py: bestaudio via yt-dlp + optional convert).
- Filenames always include both video title and videoId.

Dependencies:
    pip install -U youtube-transcript-api yt-dlp
    # ffmpeg required only when using --audio-fallback with conversion

Usage:
    python youtube_playlist_transcripts.py PLo3bMp8-JBuhgYEF4j8QYfJq5KnBduf5u
    python youtube_playlist_transcripts.py "https://www.youtube.com/playlist?list=PLxxxx"
    python youtube_playlist_transcripts.py PLxxxx -l en hi --timestamps -o ./my_transcripts
    python youtube_playlist_transcripts.py PLxxxx --audio-fallback
    python youtube_playlist_transcripts.py PLxxxx --audio-fallback --force
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, asdict, field
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Dependencies
# ---------------------------------------------------------------------------
try:
    from youtube_transcript_api import YouTubeTranscriptApi
    from youtube_transcript_api._errors import (
        TranscriptsDisabled,
        NoTranscriptFound,
        VideoUnavailable,
        RequestBlocked,
        IpBlocked,
        AgeRestricted,
        CouldNotRetrieveTranscript,
    )
except ImportError:
    print(
        "Missing dependency: youtube-transcript-api\n"
        "  pip install -U youtube-transcript-api",
        file=sys.stderr,
    )
    sys.exit(1)

try:
    import yt_dlp
except ImportError:
    print(
        "Missing dependency: yt-dlp\n"
        "  pip install -U yt-dlp",
        file=sys.stderr,
    )
    sys.exit(1)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class VideoResult:
    index: int
    video_id: str
    title: str
    status: str
    # status values:
    #   saved | skipped | disabled | missing | unavailable | blocked | error
    #   audio_saved | audio_skipped | audio_failed
    message: str
    output_file: str | None = None
    language: str | None = None
    segment_count: int | None = None
    audio_file: str | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def extract_playlist_id(url_or_id: str) -> str:
    patterns = [
        r"[?&]list=([0-9A-Za-z_-]+)",
        r"^((?:PL|UU|LL|FL|OL)[0-9A-Za-z_-]+)$",
    ]
    for pat in patterns:
        m = re.search(pat, url_or_id.strip())
        if m:
            return m.group(1)
    raise ValueError(f"Could not extract playlist ID from: {url_or_id}")


def sanitize_filename(name: str, max_len: int = 80) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    name = re.sub(r"\s+", " ", name).strip(" ._")
    if len(name) > max_len:
        name = name[:max_len].rstrip(" ._")
    return name or "untitled"


def transcript_path(output_dir: Path, index: int, video_id: str, title: str) -> Path:
    safe = sanitize_filename(title)
    return output_dir / f"{index:03d}_{video_id}_{safe}.txt"


def audio_path(output_dir: Path, index: int, video_id: str, title: str, ext: str = "m4a") -> Path:
    safe = sanitize_filename(title)
    return output_dir / "audio" / f"{index:03d}_{video_id}_{safe}.{ext}"


def list_playlist_videos(playlist_id: str, logger: logging.Logger) -> list[dict]:
    url = f"https://www.youtube.com/playlist?list={playlist_id}"
    ydl_opts = {
        "extract_flat": "in_playlist",
        "skip_download": True,
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": True,
        "extractor_args": {
            "youtube": {"player_client": ["tv", "android", "web_safari"]}
        },
    }
    logger.info("Fetching playlist metadata: %s", url)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if not info:
        raise RuntimeError("yt-dlp returned no playlist information")

    entries = info.get("entries") or []
    videos = []
    for i, entry in enumerate(entries, start=1):
        if not entry:
            continue
        vid = entry.get("id")
        if not vid:
            continue
        title = entry.get("title") or entry.get("url") or vid
        videos.append({"id": vid, "title": title, "playlist_index": i})

    logger.info("Found %d video(s) in playlist", len(videos))
    return videos


def fetch_transcript(
    video_id: str,
    languages: list[str],
    with_timestamps: bool,
) -> tuple[str, str, int]:
    """Returns (text, language_code, segment_count). Raises on failure.

    Language values may include:
      - 'original' / 'auto': use the video's first available transcript language
      - 'all': try any available transcript language for this video
      - explicit codes like 'en', 'hi', 'te', etc.
    """
    api = YouTubeTranscriptApi()
    transcript_list = api.list(video_id)
    available_codes = []
    for transcript in transcript_list:
        code = getattr(transcript, "language_code", None)
        if code and code not in available_codes:
            available_codes.append(code)

    requested = [str(lang).strip() for lang in (languages or ["original"]) if str(lang).strip()]
    attempts: list[str] = []
    seen: set[str] = set()

    for lang in requested:
        key = lang.lower()
        if key in {"original", "auto"}:
            if available_codes:
                attempts.append(available_codes[0])
                seen.add(available_codes[0])
            continue
        if key == "all":
            for code in available_codes:
                if code not in seen:
                    attempts.append(code)
                    seen.add(code)
            continue
        if lang not in seen:
            attempts.append(lang)
            seen.add(lang)

    for code in available_codes:
        if code not in seen:
            attempts.append(code)
            seen.add(code)

    last_error: Exception | None = None
    for code in attempts:
        try:
            transcript = transcript_list.find_transcript([code])
            if transcript is None:
                try:
                    transcript = transcript_list.find_manually_created_transcript([code])
                except Exception:
                    transcript = None
            if transcript is None:
                try:
                    transcript = transcript_list.find_generated_transcript([code])
                except Exception:
                    transcript = None
            if transcript is None:
                try:
                    transcript = next(iter(transcript_list))
                except StopIteration:
                    raise NoTranscriptFound(f"No transcript available for {video_id}")
            fetched = transcript.fetch()
            lang_code = getattr(transcript, "language_code", code)
            break
        except Exception as exc:  # pragma: no cover - fallback path
            last_error = exc
            continue
    else:
        raise last_error or NoTranscriptFound(f"No transcript available for {video_id}")

    lines: list[str] = []
    count = 0
    for snippet in fetched:
        text = (snippet.text or "").strip().replace("\n", " ")
        if not text:
            continue
        count += 1
        if with_timestamps:
            total = int(snippet.start)
            h, rem = divmod(total, 3600)
            m, s = divmod(rem, 60)
            ts = f"[{h:02d}:{m:02d}:{s:02d}]" if h else f"[{m:02d}:{s:02d}]"
            lines.append(f"{ts} {text}")
        else:
            lines.append(text)

    body = "\n".join(lines) if with_timestamps else " ".join(lines)
    return body, lang_code, count


# ---------------------------------------------------------------------------
# Audio fallback (when captions are not available)
# ---------------------------------------------------------------------------

def download_audio_fallback(
    video_id: str,
    out_file: Path,
    logger: logging.Logger,
    quality_bitrate: str = "96k",
) -> bool:
    """
    Download audio (prefer pure audio tracks) then convert to small AAC m4a.
    Uses a resilient format selector so 'Requested format is not available' is rare.
    ffmpeg -vn always strips video, so even a muxed fallback stays audio-only & small.
    """
    out_file.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://www.youtube.com/watch?v={video_id}"
    ffmpeg = shutil.which("ffmpeg")

    # Prefer pure audio; fall back carefully if bestaudio is missing for this video.
    format_selector = (
        "bestaudio[ext=m4a]/"
        "bestaudio[ext=webm]/"
        "bestaudio/"
        "bestaudio*/"
        "best[height<=360]/"
        "worst"
    )

    with tempfile.TemporaryDirectory(prefix="ytpl_audio_") as tmp:
        tmp_path = Path(tmp)
        ydl_opts: dict = {
            "format": format_selector,
            "outtmpl": str(tmp_path / f"{video_id}.%(ext)s"),
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "extractor_args": {
                "youtube": {
                    "player_client": ["android", "tv", "mweb", "web_safari"],
                }
            },
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
        except Exception as exc:
            logger.error("    audio download failed: %s", exc)
            return False

        candidates = [
            p for p in tmp_path.iterdir()
            if p.is_file() and p.stem.startswith(video_id)
        ]
        if not candidates:
            logger.error("    no file produced by yt-dlp")
            return False
        raw = candidates[0]
        logger.info("    raw download: %s (%s bytes)", raw.name, raw.stat().st_size)

        if not ffmpeg:
            dest = out_file.with_suffix(raw.suffix)
            shutil.copy2(raw, dest)
            logger.info("    audio saved (no ffmpeg): %s", dest.name)
            return True

        # Re-encode to small AAC m4a; always drop video
        cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(raw),
            "-vn",
            "-c:a", "aac",
            "-b:a", quality_bitrate,
            "-ar", "44100",
            "-ac", "1",
            "-movflags", "+faststart",
            str(out_file),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            logger.error("    ffmpeg convert failed: %s", result.stderr[-500:])
            return False

        logger.info(
            "    audio saved: %s (%s bytes)",
            out_file.name,
            out_file.stat().st_size,
        )
        return True


# ---------------------------------------------------------------------------
# Main processing
# ---------------------------------------------------------------------------

def process_playlist(
    playlist_id: str,
    languages: list[str],
    with_timestamps: bool,
    output_dir: Path,
    sleep_s: float,
    audio_fallback: bool,
    force: bool,
    logger: logging.Logger,
) -> list[VideoResult]:
    output_dir.mkdir(parents=True, exist_ok=True)
    videos = list_playlist_videos(playlist_id, logger)
    results: list[VideoResult] = []

    for i, video in enumerate(videos, start=1):
        vid = video["id"]
        title = video["title"]
        logger.info("[%d/%d] %s  (%s)", i, len(videos), title, vid)

        out_txt = transcript_path(output_dir, i, vid, title)
        out_audio = audio_path(output_dir, i, vid, title, "m4a")

        result = VideoResult(
            index=i,
            video_id=vid,
            title=title,
            status="error",
            message="",
        )

        # ---- Skip if transcript already present ----
        if out_txt.exists() and not force:
            result.status = "skipped"
            result.message = "Transcript already exists"
            result.output_file = str(out_txt)
            logger.info("    → SKIPPED (transcript exists): %s", out_txt.name)
            results.append(result)
            continue

        # ---- Try captions ----
        try:
            text, lang, seg_count = fetch_transcript(vid, languages, with_timestamps)
            header = (
                f"Video ID : {vid}\n"
                f"Title    : {title}\n"
                f"Language : {lang}\n"
                f"Segments : {seg_count}\n"
                f"URL      : https://www.youtube.com/watch?v={vid}\n"
                f"{'=' * 60}\n\n"
            )
            out_txt.write_text(header + text, encoding="utf-8")

            result.status = "saved"
            result.message = "OK"
            result.output_file = str(out_txt)
            result.language = lang
            result.segment_count = seg_count
            logger.info("    → saved (%s, %d segments) → %s", lang, seg_count, out_txt.name)
            results.append(result)

        except TranscriptsDisabled:
            result.status = "disabled"
            result.message = "Captions are disabled for this video"
            logger.warning("    → DISABLED")
            _maybe_audio_fallback(result, vid, out_audio, audio_fallback, force, logger)
            results.append(result)

        except NoTranscriptFound:
            result.status = "missing"
            result.message = "No transcript found for the requested languages"
            logger.warning("    → MISSING")
            _maybe_audio_fallback(result, vid, out_audio, audio_fallback, force, logger)
            results.append(result)

        except VideoUnavailable:
            result.status = "unavailable"
            result.message = "Video unavailable (private / deleted / region-blocked)"
            logger.warning("    → UNAVAILABLE")
            results.append(result)

        except AgeRestricted:
            result.status = "unavailable"
            result.message = "Age-restricted – cannot fetch without auth"
            logger.warning("    → AGE-RESTRICTED")
            results.append(result)

        except (RequestBlocked, IpBlocked):
            result.status = "blocked"
            result.message = "IP / request blocked by YouTube"
            logger.error("    → BLOCKED (wait or change network)")
            results.append(result)

        except CouldNotRetrieveTranscript as e:
            result.status = "error"
            result.message = str(e)[:200]
            logger.error("    → ERROR: %s", result.message)
            _maybe_audio_fallback(result, vid, out_audio, audio_fallback, force, logger)
            results.append(result)

        except Exception as e:
            result.status = "error"
            result.message = f"{type(e).__name__}: {e}"[:200]
            logger.error("    → ERROR: %s", result.message)
            _maybe_audio_fallback(result, vid, out_audio, audio_fallback, force, logger)
            results.append(result)

        if sleep_s > 0 and i < len(videos):
            time.sleep(sleep_s)

    return results


def _maybe_audio_fallback(
    result: VideoResult,
    video_id: str,
    out_audio: Path,
    audio_fallback: bool,
    force: bool,
    logger: logging.Logger,
) -> None:
    if not audio_fallback:
        return

    if out_audio.exists() and not force:
        result.status = "audio_skipped"
        result.message = (result.message + " | audio already exists").strip(" |")
        result.audio_file = str(out_audio)
        logger.info("    → audio SKIPPED (exists): %s", out_audio.name)
        return

    logger.info("    → captions unavailable – downloading audio fallback …")
    ok = download_audio_fallback(video_id, out_audio, logger)
    if ok:
        result.status = "audio_saved"
        result.message = (result.message + " | audio downloaded as fallback").strip(" |")
        result.audio_file = str(out_audio)
    else:
        result.status = "audio_failed"
        result.message = (result.message + " | audio fallback failed").strip(" |")


def write_summary(results: list[VideoResult], output_dir: Path, playlist_id: str) -> Path:
    saved = [r for r in results if r.status == "saved"]
    skipped = [r for r in results if r.status == "skipped"]
    disabled = [r for r in results if r.status == "disabled"]
    missing = [r for r in results if r.status == "missing"]
    unavailable = [r for r in results if r.status == "unavailable"]
    blocked = [r for r in results if r.status == "blocked"]
    errors = [r for r in results if r.status == "error"]
    audio_saved = [r for r in results if r.status == "audio_saved"]
    audio_skipped = [r for r in results if r.status == "audio_skipped"]
    audio_failed = [r for r in results if r.status == "audio_failed"]

    lines: list[str] = []
    lines.append("=" * 70)
    lines.append("YOUTUBE PLAYLIST TRANSCRIPT EXTRACTION LOG")
    lines.append("=" * 70)
    lines.append(f"Playlist ID : {playlist_id}")
    lines.append(f"URL         : https://www.youtube.com/playlist?list={playlist_id}")
    lines.append(f"Finished at : {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}")
    lines.append(f"Output dir  : {output_dir.resolve()}")
    lines.append("")
    lines.append("SUMMARY")
    lines.append("-" * 40)
    lines.append(f"  Total videos          : {len(results)}")
    lines.append(f"  Transcripts saved     : {len(saved)}")
    lines.append(f"  Already had transcript: {len(skipped)}")
    lines.append(f"  Captions disabled     : {len(disabled)}")
    lines.append(f"  No transcript         : {len(missing)}")
    lines.append(f"  Audio fallback saved  : {len(audio_saved)}")
    lines.append(f"  Audio already existed : {len(audio_skipped)}")
    lines.append(f"  Audio fallback failed : {len(audio_failed)}")
    lines.append(f"  Unavailable           : {len(unavailable)}")
    lines.append(f"  Blocked               : {len(blocked)}")
    lines.append(f"  Other errors          : {len(errors)}")
    lines.append("")

    def section(title: str, items: list[VideoResult]) -> None:
        if not items:
            return
        lines.append(title)
        lines.append("-" * 40)
        for r in items:
            lines.append(f"  [{r.index:03d}] {r.video_id}  {r.title}")
            if r.output_file:
                lines.append(f"         transcript → {r.output_file}")
            if r.audio_file:
                lines.append(f"         audio      → {r.audio_file}")
            if r.message and r.status not in {"saved", "skipped"}:
                lines.append(f"         {r.message}")
        lines.append("")

    section("TRANSCRIPTS SAVED", saved)
    section("SKIPPED (already had transcript)", skipped)
    section("CAPTIONS DISABLED", disabled)
    section("NO TRANSCRIPT FOUND", missing)
    section("AUDIO FALLBACK SAVED", audio_saved)
    section("AUDIO ALREADY EXISTED", audio_skipped)
    section("AUDIO FALLBACK FAILED", audio_failed)
    section("UNAVAILABLE / PRIVATE / AGE-RESTRICTED", unavailable)
    section("BLOCKED BY YOUTUBE", blocked)
    section("OTHER ERRORS", errors)

    log_path = output_dir / "extraction_log.txt"
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    json_path = output_dir / "extraction_log.json"
    payload = {
        "playlist_id": playlist_id,
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "output_dir": str(output_dir.resolve()),
        "totals": {
            "total": len(results),
            "saved": len(saved),
            "skipped": len(skipped),
            "disabled": len(disabled),
            "missing": len(missing),
            "audio_saved": len(audio_saved),
            "audio_skipped": len(audio_skipped),
            "audio_failed": len(audio_failed),
            "unavailable": len(unavailable),
            "blocked": len(blocked),
            "error": len(errors),
        },
        "results": [asdict(r) for r in results],
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return log_path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract transcripts for every video in a YouTube playlist. "
                    "Skips existing files. Optionally downloads audio when captions are missing."
    )
    parser.add_argument(
        "playlist",
        help="Playlist URL or playlist ID",
    )
    parser.add_argument(
        "-l", "--languages",
        nargs="+",
        default=["original", "en"],
        help="Preferred transcript languages for each video, in order. Use 'original' or 'auto' for the video's native caption language, 'all' to fall back to any available language, or explicit codes like 'en hi te'.",
    )
    parser.add_argument(
        "-t", "--timestamps",
        action="store_true",
        help="Include [MM:SS] timestamps in each transcript",
    )
    parser.add_argument(
        "-o", "--output-dir",
        type=Path,
        default=None,
        help="Directory for transcripts + log (default: ./playlist_transcripts_<id>)",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=1.0,
        help="Seconds between videos (default: 1.0)",
    )
    parser.add_argument(
        "--audio-fallback",
        action="store_true",
        help="When captions are disabled/missing, download audio instead "
             "(uses yt-dlp + ffmpeg, same idea as yt_download_audio.py)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-download even if transcript/audio already exists",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Debug logging",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )
    logger = logging.getLogger("playlist_transcripts")

    try:
        playlist_id = extract_playlist_id(args.playlist)
    except ValueError as e:
        logger.error("%s", e)
        return 1

    output_dir = args.output_dir or Path(f"playlist_transcripts_{playlist_id}")

    logger.info("Playlist       : %s", playlist_id)
    logger.info("Languages      : %s", args.languages)
    logger.info("Output         : %s", output_dir.resolve())
    logger.info("Audio fallback : %s", args.audio_fallback)
    logger.info("Force          : %s", args.force)
    logger.info("-" * 60)

    try:
        results = process_playlist(
            playlist_id=playlist_id,
            languages=args.languages,
            with_timestamps=args.timestamps,
            output_dir=output_dir,
            sleep_s=args.sleep,
            audio_fallback=args.audio_fallback,
            force=args.force,
            logger=logger,
        )
    except Exception as e:
        logger.error("Failed to process playlist: %s", e)
        return 1

    log_path = write_summary(results, output_dir, playlist_id)

    saved = sum(1 for r in results if r.status == "saved")
    audio_ok = sum(1 for r in results if r.status in {"audio_saved", "audio_skipped"})
    skipped = sum(1 for r in results if r.status == "skipped")
    failed = len(results) - saved - skipped - audio_ok

    print()
    print("=" * 60)
    print(f"Done.  Transcripts saved: {saved}   Skipped: {skipped}   "
          f"Audio fallback: {audio_ok}   Failed: {failed}")
    print(f"Output : {output_dir.resolve()}")
    print(f"Log    : {log_path}")
    print("=" * 60)

    return 0


if __name__ == "__main__":
    sys.exit(main())

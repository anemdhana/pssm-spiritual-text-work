#!/usr/bin/env python3
"""
YouTube Captions / Transcript Extractor
---------------------------------------
Extracts captions (manual or auto-generated) from any public YouTube video.
Saves the transcript into the user's Downloads folder by default.
"""

import argparse
import re
import sys
from pathlib import Path

from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    TranscriptsDisabled,
    NoTranscriptFound,
    VideoUnavailable,
    RequestBlocked,
    IpBlocked,
)


def extract_video_id(url_or_id: str) -> str:
    """Extract the 11-character video ID from a URL or return the ID itself."""
    patterns = [
        r"(?:v=|\/)([0-9A-Za-z_-]{11}).*",          # normal watch URL
        r"(?:youtu\.be\/)([0-9A-Za-z_-]{11})",      # short URL
        r"(?:embed\/)([0-9A-Za-z_-]{11})",          # embed
        r"^([0-9A-Za-z_-]{11})$",                   # bare ID
    ]
    for pattern in patterns:
        match = re.search(pattern, url_or_id)
        if match:
            return match.group(1)
    raise ValueError(f"Could not extract video ID from: {url_or_id}")


def get_transcript(
    video_id: str,
    languages: list[str] | None = None,
    with_timestamps: bool = False,
) -> str:
    """Fetch the transcript and return it as a single string."""
    if languages is None:
        languages = ["en"]

    api = YouTubeTranscriptApi()

    try:
        fetched = api.fetch(video_id, languages=languages)
    except NoTranscriptFound:
        transcript_list = api.list(video_id)
        try:
            transcript = transcript_list.find_manually_created_transcript(languages)
        except Exception:
            try:
                transcript = transcript_list.find_generated_transcript(languages)
            except Exception:
                transcript = next(iter(transcript_list))
        fetched = transcript.fetch()

    lines = []
    for snippet in fetched:
        text = snippet.text.strip().replace("\n", " ")
        if not text:
            continue
        if with_timestamps:
            minutes = int(snippet.start // 60)
            seconds = int(snippet.start % 60)
            lines.append(f"[{minutes:02d}:{seconds:02d}] {text}")
        else:
            lines.append(text)

    return "\n".join(lines) if with_timestamps else " ".join(lines)


def list_available_languages(video_id: str) -> None:
    """Print all available caption tracks for a video."""
    api = YouTubeTranscriptApi()
    transcript_list = api.list(video_id)

    print(f"\nAvailable transcripts for video {video_id}:\n")
    for t in transcript_list:
        kind = "auto-generated" if t.is_generated else "manual"
        print(f"  • {t.language} ({t.language_code})  [{kind}]")
        if t.is_translatable:
            print(f"      → can be translated to many languages")


def main():
    parser = argparse.ArgumentParser(
        description="Extract captions/transcript from a YouTube video and save to Downloads"
    )
    parser.add_argument(
        "url",
        help="YouTube video URL or video ID",
    )
    parser.add_argument(
        "-l", "--languages",
        nargs="+",
        default=["en"],
        help="Preferred language codes (default: en). Example: -l en hi es",
    )
    parser.add_argument(
        "-t", "--timestamps",
        action="store_true",
        help="Include timestamps in the output",
    )
    parser.add_argument(
        "-o", "--output",
        help="Custom output file path (overrides default Downloads location)",
    )
    parser.add_argument(
        "--list-langs",
        action="store_true",
        help="Only list available languages and exit",
    )
    parser.add_argument(
        "--print",
        action="store_true",
        help="Also print the transcript to the terminal",
    )

    args = parser.parse_args()

    try:
        video_id = extract_video_id(args.url)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if args.list_langs:
        try:
            list_available_languages(video_id)
        except Exception as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
        return

    try:
        text = get_transcript(
            video_id,
            languages=args.languages,
            with_timestamps=args.timestamps,
        )
    except TranscriptsDisabled:
        print("Error: Captions are disabled for this video.", file=sys.stderr)
        sys.exit(1)
    except NoTranscriptFound:
        print("Error: No transcript found for the requested languages.", file=sys.stderr)
        sys.exit(1)
    except VideoUnavailable:
        print("Error: Video is unavailable (private, deleted, or region-blocked).", file=sys.stderr)
        sys.exit(1)
    except (RequestBlocked, IpBlocked):
        print(
            "Error: Your IP is temporarily blocked by YouTube.\n"
            "Try again later or use a residential proxy.",
            file=sys.stderr,
        )
        sys.exit(1)
    except Exception as e:
        print(f"Unexpected error: {e}", file=sys.stderr)
        sys.exit(1)

    # ---------- Save to Downloads by default ----------
    if args.output:
        output_path = Path(args.output)
    else:
        downloads_folder = Path.home() / "Downloads"
        downloads_folder.mkdir(parents=True, exist_ok=True)  # create if missing
        output_path = downloads_folder / f"youtube_transcript_{video_id}.txt"

    try:
        output_path.write_text(text, encoding="utf-8")
        print(f"✅ Transcript saved to:\n   {output_path}")
    except Exception as e:
        print(f"Error saving file: {e}", file=sys.stderr)
        sys.exit(1)

    if args.print:
        print("\n" + "="*60)
        print(text)
        print("="*60)


if __name__ == "__main__":
    main()
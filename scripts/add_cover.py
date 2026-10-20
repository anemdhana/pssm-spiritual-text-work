#!/usr/bin/env python3
"""
Embed a JPG image as cover art into an MP3 file.
Usage:
    python add_cover.py song.mp3 cover.jpg
    python add_cover.py song.mp3 cover.jpg output.mp3   # optional output path
"""

import sys
from pathlib import Path
from mutagen.mp3 import MP3
from mutagen.id3 import ID3, APIC, error

def add_cover_art(mp3_path: str, image_path: str, output_path: str | None = None) -> None:
    mp3_path = Path(mp3_path)
    image_path = Path(image_path)

    if not mp3_path.exists():
        raise FileNotFoundError(f"MP3 not found: {mp3_path}")
    if not image_path.exists():
        raise FileNotFoundError(f"Image not found: {image_path}")

    # Load the MP3 and ensure it has ID3 tags
    audio = MP3(mp3_path, ID3=ID3)

    try:
        audio.add_tags()
    except error:
        pass  # tags already exist

    # Remove any existing cover art so we don't end up with duplicates
    audio.tags.delall("APIC")

    # Read the image and embed it as front cover
    with open(image_path, "rb") as img:
        audio.tags.add(
            APIC(
                encoding=3,          # UTF-8
                mime="image/jpeg",   # for .jpg / .jpeg
                type=3,              # 3 = front cover
                desc="Cover",
                data=img.read(),
            )
        )

    # Decide where to save
    if output_path:
        out = Path(output_path)
        audio.save(out)
        print(f"Saved with cover art → {out}")
    else:
        audio.save()                 # overwrites the original
        print(f"Cover art added to → {mp3_path}")

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python add_cover.py <mp3_file> <jpg_file> [output_mp3]")
        sys.exit(1)

    mp3 = sys.argv[1]
    jpg = sys.argv[2]
    out = sys.argv[3] if len(sys.argv) > 3 else None

    add_cover_art(mp3, jpg, out)
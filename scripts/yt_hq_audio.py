from __future__ import annotations

"""yt_hq_audio.py — Download the best YouTube audio with yt-dlp and ffmpeg.

The default keeps the original audio stream. YouTube's best track is usually
Opus; an already-AAC track stays AAC. Nothing is re-encoded in that mode.
Ask for m4a, mp3, opus, flac, or wav when you need a specific file type.
Those conversions use ffmpeg at its highest quality setting.

Usage:
    python scripts/yt_hq_audio.py https://www.youtube.com/watch?v=VIDEO_ID
    python scripts/yt_hq_audio.py VIDEO_ID --format m4a
    python scripts/yt_hq_audio.py VIDEO_ID --start 00:05:00 --end 00:20:00
    python scripts/yt_hq_audio.py VIDEO_ID --output D:\\audio
"""

import argparse
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

_DEFAULT_CONFIG = Path(__file__).parent.parent / "config" / "media-config.properties"
_SPRING_PLACEHOLDER = re.compile(r"\$\{([^}]+)\}")
_VIDEO_ID_IN_URL = re.compile(
    r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})"
)
_BARE_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_FORMATS = ("best", "m4a", "opus", "mp3", "flac", "wav")


def load_properties(props_path: Path) -> dict[str, str]:
    props: dict[str, str] = {}
    if not props_path.exists():
        return props
    for line in props_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        props[key.strip()] = value.strip().strip('"')
    return props


def resolve_placeholders(value: str, props: dict[str, str]) -> str:
    def _replace(match: re.Match) -> str:
        key = match.group(1)
        if key == "user.home":
            return str(Path.home())
        return props.get(key, os.environ.get(key, match.group(0)))

    return _SPRING_PLACEHOLDER.sub(_replace, value)


def resolve_tool(tools_dir: Path, name: str) -> str:
    for candidate in (tools_dir / name, tools_dir / f"{name}.exe"):
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name) or shutil.which(f"{name}.exe")
    return found or name


def resolve_ytdlp(tools_dir: Path) -> list[str]:
    """Prefer the Python package, then a repo venv, then yt-dlp on disk."""
    try:
        import yt_dlp  # noqa: F401

        return [sys.executable, "-m", "yt_dlp"]
    except ImportError:
        pass

    repo_root = Path(__file__).resolve().parents[1]
    for candidate in (
        repo_root / ".venv" / "Scripts" / "python.exe",
        repo_root / ".venv" / "bin" / "python",
    ):
        if not candidate.is_file():
            continue
        test = subprocess.run(
            [str(candidate), "-c", "import yt_dlp"],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if test.returncode == 0:
            return [str(candidate), "-m", "yt_dlp"]

    return [resolve_tool(tools_dir, "yt-dlp")]


def youtube_url(value: str) -> str:
    text = value.strip()
    if _BARE_VIDEO_ID.match(text):
        return f"https://www.youtube.com/watch?v={text}"
    if _VIDEO_ID_IN_URL.search(text) or text.startswith(("http://", "https://")):
        return text
    raise ValueError(
        f"Not a YouTube URL or video id: {value}. "
        "Pass a watch URL, youtu.be link, or an 11-character video id."
    )


def section_arg(start: str, end: str) -> str | None:
    start = start.strip()
    end = end.strip()
    if not start and not end:
        return None
    return f"*{start or '0'}-{end or 'inf'}"


def ffmpeg_dir(ffmpeg: str) -> str | None:
    path = Path(ffmpeg)
    if path.is_file():
        return str(path.parent)
    return None


def run_and_stream(command: list[str], logger: logging.Logger) -> tuple[int, str]:
    logger.debug("cmd: %s", " ".join(command))
    proc = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert proc.stdout is not None
    lines: list[str] = []
    for raw_line in proc.stdout:
        line = raw_line.rstrip("\r\n")
        if not line:
            continue
        lines.append(line)
        logger.info("%s", line)
    return proc.wait(), "\n".join(lines)


def newest_audio(directory: Path, since: float) -> Path | None:
    suffixes = {".m4a", ".opus", ".ogg", ".mp3", ".flac", ".wav", ".webm", ".aac"}
    found = [
        path
        for path in directory.iterdir()
        if path.is_file()
        and path.suffix.lower() in suffixes
        and path.stat().st_mtime >= since - 1
        and path.stat().st_size > 0
    ]
    if not found:
        return None
    return max(found, key=lambda path: path.stat().st_mtime)


def describe_audio(audio: Path, ffprobe: str, logger: logging.Logger) -> None:
    if not Path(ffprobe).is_file() and not shutil.which(ffprobe):
        return
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_name,bit_rate,sample_rate,channels",
            "-show_entries",
            "format=duration,size",
            "-of",
            "default=noprint_wrappers=1",
            str(audio),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        logger.warning("ffprobe could not read %s", audio.name)
        return
    details = {
        line.split("=", 1)[0]: line.split("=", 1)[1]
        for line in result.stdout.splitlines()
        if "=" in line
    }
    bitrate = details.get("bit_rate", "")
    if bitrate.isdigit():
        bitrate = f"{int(bitrate) // 1000} kbps"
    logger.info(
        "Audio: %s, %s, %s Hz, %s ch, %s sec, %s bytes",
        details.get("codec_name", "?"),
        bitrate or "vbr",
        details.get("sample_rate", "?"),
        details.get("channels", "?"),
        details.get("duration", "?"),
        details.get("size", "?"),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Download high-quality YouTube audio with yt-dlp and ffmpeg.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "url",
        nargs="+",
        help="YouTube URL or 11-character video id. Repeat to download several.",
    )
    parser.add_argument(
        "--format",
        dest="audio_format",
        default="best",
        choices=_FORMATS,
        help="best keeps the original stream. Other choices convert with ffmpeg quality 0.",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Output file (one URL) or directory. Default is media_dir from config.",
    )
    parser.add_argument("--config", default=str(_DEFAULT_CONFIG), help="Properties file for tools_dir and media_dir")
    parser.add_argument("--start", default="", help="Keep audio from this time (HH:MM:SS or seconds)")
    parser.add_argument("--end", default="", help="Keep audio until this time")
    parser.add_argument(
        "--accurate-cut",
        action="store_true",
        help="Re-encode the trim so the cut is exact. The default trim keeps the original stream.",
    )
    parser.add_argument("--playlist", action="store_true", help="Download every video when the URL is a playlist")
    parser.add_argument("--cookies-from-browser", default="", help="Browser to read cookies from, such as edge or firefox")
    parser.add_argument("--cookies-file", default="", help="Netscape cookies.txt for yt-dlp")
    parser.add_argument("--no-thumbnail", action="store_true", help="Skip cover-art embedding")
    parser.add_argument("--list", action="store_true", help="Show available formats and exit")
    parser.add_argument("--verbose", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )
    logger = logging.getLogger("yt_hq_audio")

    props = load_properties(Path(args.config).expanduser())
    tools_dir = Path(resolve_placeholders(props.get("tools_dir", ""), props)).expanduser()
    media_dir = Path(
        resolve_placeholders(props.get("media_dir", str(Path.home() / "media-files")), props)
    ).expanduser()

    ytdlp = resolve_ytdlp(tools_dir)
    ffmpeg = resolve_tool(tools_dir, "ffmpeg")
    ffprobe = resolve_tool(tools_dir, "ffprobe")
    ffmpeg_location = ffmpeg_dir(ffmpeg)
    if ffmpeg_location is None:
        logger.error("ffmpeg was not found. Set tools_dir or add ffmpeg to PATH.")
        return 1
    if len(ytdlp) == 1 and not Path(ytdlp[0]).is_file() and not shutil.which(ytdlp[0]):
        logger.error("yt-dlp was not found. Install it with pip install -U yt-dlp, or set tools_dir.")
        return 1

    try:
        urls = [youtube_url(item) for item in args.url]
    except ValueError as exc:
        logger.error("%s", exc)
        return 1

    output_arg = Path(args.output).expanduser() if args.output else None
    single_file = (
        output_arg is not None
        and output_arg.suffix.lower() in {".m4a", ".opus", ".ogg", ".mp3", ".flac", ".wav", ".aac"}
    )
    if single_file and len(urls) != 1:
        logger.error("A single output file only works with one URL.")
        return 1
    if single_file:
        out_dir = output_arg.parent
        out_template = str(output_arg.with_suffix(".%(ext)s"))
    elif output_arg is not None:
        out_dir = output_arg
        out_template = str(out_dir / "%(title).180B [%(id)s].%(ext)s")
    else:
        out_dir = media_dir
        out_template = str(out_dir / "%(title).180B [%(id)s].%(ext)s")
    out_dir.mkdir(parents=True, exist_ok=True)

    js_args: list[str] = []
    if shutil.which("node") or shutil.which("node.exe"):
        # Node plus yt-dlp's solver script is what unlocks the higher-bitrate audio formats.
        js_args = ["--js-runtimes", "node", "--remote-components", "ejs:github"]

    if args.list:
        code, _output = run_and_stream(
            [*ytdlp, *js_args, "--ffmpeg-location", ffmpeg_location, "-F", "--no-playlist", urls[0]],
            logger,
        )
        return code

    section = section_arg(args.start, args.end)
    saved: list[Path] = []
    for url in urls:
        before = time.time()
        command = [
            *ytdlp,
            *js_args,
            "--ffmpeg-location",
            ffmpeg_location,
            "--no-update",
            "--windows-filenames",
            "--retries",
            "3",
            "--fragment-retries",
            "3",
            "-f",
            "bestaudio/best",
            "-x",
            "--audio-format",
            args.audio_format,
            "--audio-quality",
            "0",
            "--embed-metadata",
            "-o",
            out_template,
            "--print",
            "after_move:filepath",
        ]
        if args.playlist:
            command.append("--yes-playlist")
        else:
            command.append("--no-playlist")
        if not args.no_thumbnail:
            command += ["--embed-thumbnail", "--convert-thumbnails", "jpg"]
        if args.cookies_file:
            command += ["--cookies", args.cookies_file]
        elif args.cookies_from_browser:
            command += ["--cookies-from-browser", args.cookies_from_browser]
        if section:
            command += ["--download-sections", section]
        if args.accurate_cut:
            command.append("--force-keyframes-at-cuts")
        command.append(url)

        logger.info("Downloading %s as %s", url, args.audio_format)
        code, output = run_and_stream(command, logger)
        if code != 0:
            logger.error("yt-dlp failed for %s (exit %d)", url, code)
            return code

        printed = [
            Path(line.strip())
            for line in output.splitlines()
            if line.strip() and Path(line.strip()).is_file()
        ]
        audio = printed[-1] if printed else newest_audio(out_dir, before)
        if audio is None:
            logger.error("yt-dlp finished but no audio file was found in %s", out_dir)
            return 1
        describe_audio(audio, ffprobe, logger)
        logger.info("Saved %s", audio)
        saved.append(audio)

    logger.info("Done. %d file(s).", len(saved))
    return 0


if __name__ == "__main__":
    sys.exit(main())

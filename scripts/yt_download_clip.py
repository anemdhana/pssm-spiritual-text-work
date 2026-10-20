from __future__ import annotations

"""yt_download_clip.py — Download one time range from a long YouTube video as a small phone MP4.

The full video is not downloaded. yt-dlp seeks to --start and stops at --end, so only
that span is fetched, then ffmpeg writes a compact H.264 file.

Default layout is an upright 9:16 picture (720x1280 at medium). A landscape source is
center-cropped, not rotated, so the clip fills a phone held the normal way.

Usage:
    python scripts/yt_download_clip.py --video-id VIDEO_ID --start 00:12:00 --end 00:15:30
    python scripts/yt_download_clip.py --video-id VIDEO_ID --start 00:12:00 --end 00:15:30 --quality small
    python scripts/yt_download_clip.py --video-id VIDEO_ID --start 01:00:00 --end 01:04:00 --layout fit
    python scripts/yt_download_clip.py --video-id VIDEO_ID --start 00:20:00 --end 00:22:00 --pan left
"""

import argparse
import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path

_DEFAULT_CONFIG = Path(__file__).parent.parent / "config" / "media-config.properties"
_SPRING_PLACEHOLDER = re.compile(r"\$\{([^}]+)\}")
_UNSAFE_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_MULTI_DASH = re.compile(r"-{2,}")

# portrait: width x height. source_height caps the YouTube stream that is fetched.
QUALITY_PRESETS = {
    "small": {"portrait": (540, 960), "landscape_height": 480, "crf": "28", "audio": "64k", "source_height": 720},
    "medium": {"portrait": (720, 1280), "landscape_height": 720, "crf": "23", "audio": "96k", "source_height": 1080},
    "large": {"portrait": (1080, 1920), "landscape_height": 1080, "crf": "21", "audio": "128k", "source_height": 1440},
}

PAN_X = {
    "left": "0",
    "center": "(in_w-out_w)/2",
    "right": "in_w-out_w",
}


def load_properties(props_path: Path) -> dict[str, str]:
    props: dict[str, str] = {}
    for line in props_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            key, _, value = line.partition("=")
            props[key.strip()] = value.strip()
    return props


def resolve_placeholders(value: str, props: dict[str, str]) -> str:
    def _replace(m: re.Match) -> str:
        key = m.group(1)
        if key == "user.home":
            return str(Path.home())
        return props.get(key, os.environ.get(key, m.group(0)))

    return _SPRING_PLACEHOLDER.sub(_replace, value)


def resolve_all(props: dict[str, str]) -> dict[str, str]:
    return {k: resolve_placeholders(v, props) for k, v in props.items()}


def resolve_tool(tools_dir: Path, name: str) -> str:
    for candidate in (tools_dir / name, tools_dir / f"{name}.exe"):
        if candidate.exists():
            return str(candidate)
    return name


def resolve_ytdlp(tools_dir: Path) -> list[str]:
    """Prefer the Python package so the script works in virtual environments."""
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
        if candidate.exists():
            test = subprocess.run(
                [str(candidate), "-c", "import yt_dlp; print('ok')"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            if test.returncode == 0:
                return [str(candidate), "-m", "yt_dlp"]

    return [resolve_tool(tools_dir, "yt-dlp")]


def parse_ts(ts: str) -> float:
    """Parse HH:MM:SS[.mmm], MM:SS, or seconds → seconds."""
    ts = ts.strip().replace(",", ".")
    parts = ts.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        if len(parts) == 1 and parts[0]:
            return float(parts[0])
    except ValueError:
        pass
    raise ValueError(f"Invalid time '{ts}'. Use HH:MM:SS, MM:SS, or seconds.")


def slugify(title: str, max_len: int = 80) -> str:
    slug = _UNSAFE_CHARS.sub("-", title)
    slug = _MULTI_DASH.sub("-", slug).strip("- ")
    return slug[:max_len]


def time_tag(ts: str) -> str:
    return ts.strip().replace(":", "-").replace(".", "_")


def fetch_video_title(video_id: str, ytdlp: list[str], logger: logging.Logger) -> str:
    url = f"https://www.youtube.com/watch?v={video_id}"
    try:
        result = subprocess.run(
            [*ytdlp, "--print", "title", "--no-playlist", "--no-update", url],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode == 0 and result.stdout.strip():
            title = result.stdout.strip().splitlines()[0]
            logger.info("  Title: %s", title)
            return title
        logger.debug("yt-dlp title stderr: %s", result.stderr.strip())
    except Exception as exc:  # noqa: BLE001
        logger.debug("Title fetch error: %s", exc)
    return ""


def run_logged_command(
    command: list[str],
    logger: logging.Logger,
    label: str,
) -> int:
    """Run a command while streaming output to the log in real time."""
    logger.info("[%s] %s", label, " ".join(command))
    proc = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert proc.stdout is not None

    for raw_line in proc.stdout:
        line = raw_line.rstrip("\r\n")
        if line:
            logger.info("[%s] %s", label, line)

    return proc.wait()


def phone_filter(quality: str, layout: str, pan: str) -> str:
    preset = QUALITY_PRESETS[quality]
    if layout == "landscape":
        height = preset["landscape_height"]
        return f"scale=-2:{height},setsar=1,format=yuv420p"

    width, height = preset["portrait"]
    if layout == "fit":
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
            "setsar=1,format=yuv420p"
        )

    return (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height}:{PAN_X[pan]}:0,"
        "setsar=1,format=yuv420p"
    )


def section_format(source_height: int) -> str:
    """DASH video+audio only. A single progressive file would fetch the whole video."""
    cap = f"height<={source_height}"
    return (
        f"bv*[{cap}][ext=mp4]+ba[ext=m4a]/"
        f"bv*[{cap}]+ba[ext=m4a]/"
        f"bv*[{cap}]+ba"
    )


def download_phone_clip(
    video_id: str,
    output_path: Path,
    ytdlp: list[str],
    ffmpeg_location: str,
    start_time: str,
    end_time: str,
    quality: str,
    layout: str,
    pan: str,
    logger: logging.Logger,
) -> bool:
    preset = QUALITY_PRESETS[quality]
    url = f"https://www.youtube.com/watch?v={video_id}"
    video_filter = phone_filter(quality, layout, pan)
    encode_args = (
        f"-vf {video_filter} "
        f"-c:v libx264 -preset faster -crf {preset['crf']} "
        "-pix_fmt yuv420p -profile:v main "
        f"-c:a aac -b:a {preset['audio']} -ar 44100 -ac 2 "
        "-movflags +faststart"
    )
    cmd = [*ytdlp]
    if ffmpeg_location:
        cmd += ["--ffmpeg-location", ffmpeg_location]
    cmd += [
        "--no-playlist",
        "--no-update",
        "--socket-timeout",
        "30",
        "--retries",
        "3",
        "--force-overwrites",
        "-f",
        section_format(preset["source_height"]),
        "--merge-output-format",
        "mp4",
        "--download-sections",
        f"*{start_time}-{end_time}",
        "--force-keyframes-at-cuts",
        "--downloader-args",
        f"ffmpeg_o:{encode_args}",
        "-o",
        str(output_path),
        url,
    ]

    logger.info("[1/2] Fetching %s → %s only (source up to %dp) …", start_time, end_time, preset["source_height"])
    return_code = run_logged_command(cmd, logger, "yt-dlp")
    if return_code != 0:
        logger.error("yt-dlp failed (exit %d)", return_code)
        return False
    if not output_path.exists():
        logger.error("yt-dlp finished but the clip was not written: %s", output_path)
        return False
    return True


def probe_video(video_file: Path, ffprobe: str, logger: logging.Logger) -> dict | None:
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration,size:stream=codec_type,width,height,codec_name",
        "-of",
        "json",
        str(video_file),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        logger.error("ffprobe validation failed: %s", result.stderr.strip())
        return None
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        logger.error("ffprobe returned unreadable output")
        return None


def validate_clip(
    video_file: Path,
    ffprobe: str,
    expected_seconds: float,
    layout: str,
    logger: logging.Logger,
) -> bool:
    probed = probe_video(video_file, ffprobe, logger)
    if probed is None:
        return False

    duration = float(probed.get("format", {}).get("duration") or 0)
    size_bytes = int(probed.get("format", {}).get("size") or video_file.stat().st_size)
    video_stream = next(
        (stream for stream in probed.get("streams", []) if stream.get("codec_type") == "video"),
        {},
    )
    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    codec = video_stream.get("codec_name") or "?"

    logger.info(
        "  %dx%d %s | %.1fs | %.1f MB",
        width,
        height,
        codec,
        duration,
        size_bytes / (1024 * 1024),
    )

    if duration <= 0 or width <= 0 or height <= 0:
        logger.error("Clip has no playable video")
        return False

    # A full-video download would be far longer than the requested range.
    if duration > expected_seconds + 5:
        logger.error(
            "Clip is %.1fs, but the requested range is %.1fs. The full video was not kept.",
            duration,
            expected_seconds,
        )
        video_file.unlink(missing_ok=True)
        return False

    if layout != "landscape" and height <= width:
        logger.error("Expected an upright picture (%dx%d). The phone would still need to be turned.", width, height)
        video_file.unlink(missing_ok=True)
        return False

    return True


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Download one YouTube time range as a small upright phone MP4.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--config", default=str(_DEFAULT_CONFIG), help="Properties config path")
    p.add_argument("--video-id", dest="video_id", default="", help="YouTube video ID or URL")
    p.add_argument(
        "--quality",
        default="",
        help="small (540x960), medium (720x1280), large (1080x1920). Default: medium",
    )
    p.add_argument(
        "--layout",
        default="",
        help="crop (default): fill the upright screen from the center; fit: whole frame with black bars; landscape: keep 16:9",
    )
    p.add_argument(
        "--pan",
        default="",
        help="Horizontal crop window when --layout crop: left, center (default), or right",
    )
    p.add_argument("--start", default="", help="Start time HH:MM:SS")
    p.add_argument("--end", default="", help="End time HH:MM:SS")
    p.add_argument("--verbose", action="store_true", help="Enable DEBUG logs")
    return p


def main() -> int:
    args = build_arg_parser().parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s  %(levelname)-8s  %(message)s",
        datefmt="%H:%M:%S",
    )
    logger = logging.getLogger("yt_download_clip")

    config_path = Path(args.config).expanduser().resolve()
    if not config_path.exists():
        logger.error("Config file not found: %s", config_path)
        return 1

    raw_props = load_properties(config_path)
    cfg = resolve_all(raw_props)

    def prop(key: str, cli_val: str, fallback: str = "") -> str:
        if cli_val:
            return cli_val
        return cfg.get(key, fallback)

    tools_dir = Path(prop("tools_dir", "")).expanduser()
    media_dir = Path(prop("media_dir", str(Path.home() / "media-files"))).expanduser()
    media_dir.mkdir(parents=True, exist_ok=True)

    ytdlp = resolve_ytdlp(tools_dir)
    ffprobe = resolve_tool(tools_dir, "ffprobe")
    ffmpeg_location = str(tools_dir) if (tools_dir / "ffmpeg.exe").exists() or (tools_dir / "ffmpeg").exists() else ""

    video_id = prop("videoId", args.video_id).strip().strip('"')
    url_match = re.search(r"(?:v=|youtu\.be/|shorts/)([A-Za-z0-9_-]{11})", video_id)
    if url_match:
        video_id = url_match.group(1)
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        logger.error("No video ID provided. Set videoId in config or pass --video-id.")
        return 1

    if args.quality:
        quality = args.quality.strip().lower()
        if quality not in QUALITY_PRESETS:
            logger.error("Invalid quality '%s'. Allowed: %s", quality, ", ".join(sorted(QUALITY_PRESETS)))
            return 1
    else:
        cfg_quality = cfg.get("quality", "").strip().lower()
        quality = cfg_quality if cfg_quality in QUALITY_PRESETS else "medium"

    layout = prop("clipLayout", args.layout, "crop").strip().lower()
    if layout not in ("crop", "fit", "landscape"):
        logger.error("Invalid layout '%s'. Allowed: crop, fit, landscape", layout)
        return 1

    pan = prop("clipPan", args.pan, "center").strip().lower()
    if pan not in PAN_X:
        logger.error("Invalid pan '%s'. Allowed: left, center, right", pan)
        return 1

    start_time = prop("startTime", args.start).strip()
    end_time = prop("endTime", args.end).strip()
    try:
        start_s = parse_ts(start_time) if start_time else -1
        end_s = parse_ts(end_time) if end_time else -1
    except ValueError as exc:
        logger.error("%s", exc)
        return 1
    if start_s < 0 or end_s < 0:
        logger.error("Both --start and --end are required. This script does not download the full video.")
        return 1
    if end_s <= start_s:
        logger.error("End time must be after the start time.")
        return 1

    logger.info("Video ID    : %s", video_id)
    logger.info("Section     : %s → %s (%.0fs)", start_time, end_time, end_s - start_s)
    logger.info("Quality     : %s", quality)
    logger.info("Layout      : %s", layout)
    if layout == "crop":
        logger.info("Pan         : %s", pan)
    elif pan != "center":
        logger.info("Pan is used only with --layout crop")

    title = fetch_video_title(video_id, ytdlp, logger)
    stem = slugify(title) if title else video_id
    output_path = media_dir / f"{stem}-{time_tag(start_time)}_to_{time_tag(end_time)}-{quality}.mp4"

    if not download_phone_clip(
        video_id=video_id,
        output_path=output_path,
        ytdlp=ytdlp,
        ffmpeg_location=ffmpeg_location,
        start_time=start_time,
        end_time=end_time,
        quality=quality,
        layout=layout,
        pan=pan,
        logger=logger,
    ):
        return 1

    logger.info("[2/2] Checking the clip …")
    if not validate_clip(output_path, ffprobe, end_s - start_s, layout, logger):
        return 1

    logger.info("Done: %s", output_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Sync local blogger-posts/ HTML files to a Blogger blog.

Walks ``blogger-posts/<Author>/<YYYY-MM-DD>/posts.txt`` (format:
``Title -> file.html``) and for each entry:

  - updates the matching Blogger post (saved post id, then title), or
  - creates a new post if none exists.

Default blog dashboard:
  https://www.blogger.com/blog/posts/3857376615755631581

Setup (one-time, same as ``publish_to_blogger.py``):
  1. pip install -r scripts/blogger_requirements.txt
  2. Enable Blogger API v3, create an OAuth Desktop client, save it as
     config/blogger-client-secret.json (gitignored).
  3. First run opens a browser for Google login. The token is cached at
     config/blogger-token.json.

Safety:
  - New posts are drafts unless you pass --publish.
  - Existing posts are updated in place; Blogger keeps their live/draft state.
  - --dry-run prints the plan without calling the API.

Usage:
  python scripts/sync_blogger_posts.py --dry-run
  python scripts/sync_blogger_posts.py
  python scripts/sync_blogger_posts.py --publish
  python scripts/sync_blogger_posts.py --author CaptainRita
  python scripts/sync_blogger_posts.py --folder MaitreyaDadashreeji/2026-08-09
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import publish_to_blogger as p2b

BLOGGER_POSTS_ROOT = p2b.BLOGGER_POSTS_ROOT
DEFAULT_BLOG_ID = p2b.DEFAULT_BLOG_ID
DEFAULT_STATE_PATH = BLOGGER_POSTS_ROOT / "blogger-sync-state.json"
DATE_FOLDER_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
IST = timezone(timedelta(hours=5, minutes=30))

log = logging.getLogger("sync_blogger_posts")


@dataclass(frozen=True)
class LocalPost:
    author: str
    date: str
    title: str
    html_path: Path
    relative_key: str
    index_in_day: int

    @property
    def labels(self) -> list[str]:
        return [self.author]

    @property
    def published(self) -> str:
        base = datetime.strptime(self.date, "%Y-%m-%d").replace(
            hour=8, minute=0, second=0, tzinfo=IST
        )
        return (base + timedelta(minutes=self.index_in_day)).isoformat()


def discover_local_posts(
    posts_root: Path,
    *,
    author: str | None = None,
    folder: Path | None = None,
) -> list[LocalPost]:
    """Collect posts.txt entries under author/date folders."""
    if folder is not None:
        author_dirs = [folder.parent]
        date_dirs_by_author = {folder.parent: [folder]}
    else:
        author_dirs = sorted(
            path for path in posts_root.iterdir() if path.is_dir()
        )
        date_dirs_by_author = None

    found: list[LocalPost] = []
    for author_dir in author_dirs:
        if not author_dir.is_dir():
            continue
        if author and author_dir.name != author:
            continue
        date_dirs = (
            date_dirs_by_author[author_dir]
            if date_dirs_by_author is not None
            else sorted(path for path in author_dir.iterdir() if path.is_dir())
        )
        for date_dir in date_dirs:
            if not DATE_FOLDER_RE.match(date_dir.name):
                log.debug("Skipping non-date folder %s", date_dir)
                continue
            posts_txt = date_dir / "posts.txt"
            if not posts_txt.exists():
                log.warning("Skipping %s: posts.txt not found", date_dir)
                continue
            for index, (title, html_path) in enumerate(p2b.parse_posts_txt(date_dir)):
                try:
                    relative_key = html_path.relative_to(posts_root).as_posix()
                except ValueError:
                    relative_key = f"{author_dir.name}/{date_dir.name}/{html_path.name}"
                found.append(
                    LocalPost(
                        author=author_dir.name,
                        date=date_dir.name,
                        title=title,
                        html_path=html_path,
                        relative_key=relative_key,
                        index_in_day=index,
                    )
                )
    return found


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"blog_id": "", "posts": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        log.warning("Ignoring unreadable state file %s: %s", path, exc)
        return {"blog_id": "", "posts": {}}
    if not isinstance(data, dict):
        return {"blog_id": "", "posts": {}}
    data.setdefault("blog_id", "")
    data.setdefault("posts", {})
    if not isinstance(data["posts"], dict):
        data["posts"] = {}
    return data


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def list_remote_posts(service, blog_id: str) -> list[dict]:
    items: list[dict] = []
    for status in ("live", "draft"):
        request = service.posts().list(
            blogId=blog_id, fetchBodies=False, maxResults=500, status=status
        )
        while request is not None:
            response = request.execute()
            items.extend(response.get("items", []))
            request = service.posts().list_next(request, response)
    return items


def index_remote_posts(posts: list[dict]) -> dict[str, dict]:
    indexed: dict[str, dict] = {}
    for item in posts:
        title = item.get("title", "").strip().lower()
        if title and title not in indexed:
            indexed[title] = item
    return indexed


def resolve_existing(
    local: LocalPost,
    state_posts: dict[str, Any],
    remote_by_id: dict[str, dict],
    remote_by_title: dict[str, dict],
) -> dict | None:
    saved = state_posts.get(local.relative_key) or {}
    saved_id = str(saved.get("post_id", "")).strip()
    if saved_id and saved_id in remote_by_id:
        return remote_by_id[saved_id]
    return remote_by_title.get(local.title.strip().lower())


def record_state_entry(post: dict, local: LocalPost) -> dict[str, str]:
    return {
        "post_id": str(post.get("id", "")),
        "title": local.title,
        "url": post.get("url", ""),
        "status": post.get("status", ""),
        "author": local.author,
        "date": local.date,
    }


def sync_posts(
    *,
    posts_root: Path,
    blog_id: str,
    client_secret_path: Path,
    token_path: Path,
    state_path: Path,
    author: str | None,
    folder: Path | None,
    publish_new: bool,
    dry_run: bool,
) -> int:
    local_posts = discover_local_posts(posts_root, author=author, folder=folder)
    if not local_posts:
        log.warning("No local posts found under %s", posts_root)
        return 0

    state = load_state(state_path)
    service = None
    remote_by_id: dict[str, dict] = {}
    remote_by_title: dict[str, dict] = {}

    if not dry_run:
        service = p2b.get_blogger_service(client_secret_path, token_path)
        remote_posts = list_remote_posts(service, blog_id)
        remote_by_id = {str(item.get("id", "")): item for item in remote_posts if item.get("id")}
        remote_by_title = index_remote_posts(remote_posts)
        log.info("Loaded %d remote post(s) from blog %s", len(remote_posts), blog_id)

    created = updated = skipped = 0
    for local in local_posts:
        content = p2b.extract_post_content(local.html_path)
        existing = None if dry_run else resolve_existing(
            local, state.get("posts", {}), remote_by_id, remote_by_title
        )
        action = "update" if existing or (
            dry_run and local.relative_key in state.get("posts", {})
        ) else "create"
        if dry_run and action == "create":
            # Title match cannot be confirmed without the API; say "create or update".
            action = "sync"

        log.info(
            "%s %s  %s  (%s)",
            "[dry-run]" if dry_run else "        ",
            action.ljust(6),
            local.title,
            local.relative_key,
        )

        if dry_run:
            skipped += 1
            continue

        body = {
            "title": local.title,
            "content": content,
            "labels": local.labels,
            "published": local.published,
        }
        if existing:
            result = service.posts().patch(
                blogId=blog_id, postId=existing["id"], body=body
            ).execute()
            updated += 1
        else:
            result = service.posts().insert(
                blogId=blog_id, body=body, isDraft=not publish_new
            ).execute()
            created += 1

        state.setdefault("posts", {})[local.relative_key] = record_state_entry(result, local)

    if not dry_run:
        state["blog_id"] = blog_id
        save_state(state_path, state)
        log.info("Wrote sync state to %s", state_path)

    log.info(
        "Done. created=%d updated=%d %s=%d",
        created,
        updated,
        "planned" if dry_run else "unchanged",
        skipped,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--folder",
        help="Limit to one date folder, e.g. CaptainRita/2026-08-01 "
        "(relative to blogger-posts/, or a full/relative path)",
    )
    parser.add_argument("--author", help="Limit to one author folder, e.g. CaptainRita")
    parser.add_argument(
        "--blog-id",
        help=f"Blogger numeric blog ID (default: {DEFAULT_BLOG_ID})",
    )
    parser.add_argument("--config", default=str(p2b.DEFAULT_CONFIG_PATH), help="Path to blogger-config.properties")
    parser.add_argument(
        "--client-secret",
        default=str(p2b.DEFAULT_CLIENT_SECRET_PATH),
        help="OAuth client secret JSON path",
    )
    parser.add_argument("--token", default=str(p2b.DEFAULT_TOKEN_PATH), help="Cached OAuth token JSON path")
    parser.add_argument(
        "--state",
        default=str(DEFAULT_STATE_PATH),
        help="JSON file mapping local HTML paths to Blogger post ids",
    )
    parser.add_argument(
        "--posts-root",
        default=str(BLOGGER_POSTS_ROOT),
        help="Root folder of local posts (default: blogger-posts/)",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Publish newly created posts immediately instead of saving as drafts",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview actions without calling the Blogger API")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(message)s",
    )

    posts_root = Path(args.posts_root)
    if not posts_root.is_absolute():
        posts_root = (REPO_ROOT / posts_root).resolve()
    if not posts_root.exists():
        raise SystemExit(f"Posts root not found: {posts_root}")

    folder = p2b.resolve_folder(args.folder, None, None) if args.folder else None

    cfg = p2b.load_properties(Path(args.config))
    blog_id = args.blog_id or cfg.get("blog_id", "").strip() or DEFAULT_BLOG_ID
    if not blog_id:
        raise SystemExit(
            f"No blog_id set. Pass --blog-id or add blog_id=... to {args.config}"
        )

    return sync_posts(
        posts_root=posts_root,
        blog_id=blog_id,
        client_secret_path=Path(args.client_secret),
        token_path=Path(args.token),
        state_path=Path(args.state),
        author=args.author,
        folder=folder,
        publish_new=args.publish,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    sys.exit(main())

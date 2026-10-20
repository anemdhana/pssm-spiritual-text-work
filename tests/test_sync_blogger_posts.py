import tempfile
import unittest
from pathlib import Path

from scripts.sync_blogger_posts import LocalPost, discover_local_posts


class DiscoverLocalPostsTests(unittest.TestCase):
    def test_discovers_author_date_posts_txt_entries(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            day = root / "CaptainRita" / "2026-07-31"
            day.mkdir(parents=True)
            html = day / "laugh-lightly-live-fully.html"
            html.write_text("<html><body>hello</body></html>", encoding="utf-8")
            (day / "posts.txt").write_text(
                "Laugh Lightly. Live Fully. -> laugh-lightly-live-fully.html\n",
                encoding="utf-8",
            )
            (root / "CaptainRita" / "notes").mkdir()
            (root / "CaptainRita" / "notes" / "posts.txt").write_text(
                "Ignored -> missing.html\n", encoding="utf-8"
            )

            posts = discover_local_posts(root)

            self.assertEqual(len(posts), 1)
            post = posts[0]
            self.assertEqual(post.author, "CaptainRita")
            self.assertEqual(post.date, "2026-07-31")
            self.assertEqual(post.title, "Laugh Lightly. Live Fully.")
            self.assertEqual(post.relative_key, "CaptainRita/2026-07-31/laugh-lightly-live-fully.html")
            self.assertEqual(post.labels, ["CaptainRita"])
            self.assertEqual(post.published, "2026-07-31T08:00:00+05:30")

    def test_filters_by_author_and_preserves_same_day_order(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            day = root / "MaitreyaDadashreeji" / "2026-08-09"
            day.mkdir(parents=True)
            (day / "a.html").write_text("<html><body>a</body></html>", encoding="utf-8")
            (day / "b.html").write_text("<html><body>b</body></html>", encoding="utf-8")
            (day / "posts.txt").write_text(
                "First -> a.html\nSecond -> b.html\n",
                encoding="utf-8",
            )
            other = root / "CaptainRita" / "2026-08-01"
            other.mkdir(parents=True)
            (other / "c.html").write_text("<html><body>c</body></html>", encoding="utf-8")
            (other / "posts.txt").write_text("Other -> c.html\n", encoding="utf-8")

            posts = discover_local_posts(root, author="MaitreyaDadashreeji")

            self.assertEqual([post.title for post in posts], ["First", "Second"])
            self.assertEqual(posts[1].published, "2026-08-09T08:01:00+05:30")
            self.assertEqual(posts[1].index_in_day, 1)

    def test_folder_limit_uses_that_date_only(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            first = root / "CaptainRita" / "2026-07-31"
            second = root / "CaptainRita" / "2026-08-01"
            for folder, name in ((first, "one.html"), (second, "two.html")):
                folder.mkdir(parents=True)
                (folder / name).write_text("<html><body>x</body></html>", encoding="utf-8")
                (folder / "posts.txt").write_text(f"Title {name} -> {name}\n", encoding="utf-8")

            posts = discover_local_posts(root, folder=second)
            self.assertEqual(len(posts), 1)
            self.assertEqual(posts[0].date, "2026-08-01")


class LocalPostTests(unittest.TestCase):
    def test_published_stamps_use_ist_and_index(self):
        post = LocalPost(
            author="CaptainRita",
            date="2026-07-31",
            title="Hello",
            html_path=Path("x.html"),
            relative_key="CaptainRita/2026-07-31/x.html",
            index_in_day=3,
        )
        self.assertEqual(post.published, "2026-07-31T08:03:00+05:30")


if __name__ == "__main__":
    unittest.main()

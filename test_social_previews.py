"""Preview parity, fallback behavior and sitemap isolation."""
from pathlib import Path
import json
import unittest
from social_preview import catalog, verified, with_preview, semantic_head
from build_route_registry import _semantic_html_bytes


class PreviewTests(unittest.TestCase):
    def test_registry_and_card_tags(self):
        root = Path(__file__).parent
        routes = json.loads((root / "route_registry.json").read_text("utf8"))["routes"]
        for row in routes:
            item = catalog().get(row["path"])
            if not item or item["title"] != row["title"]:
                continue
            with self.subTest(path=row["path"]):
                page = (root / row["source_file"]).read_text("utf8")
                url = verified(item["file"], item["sha256"])
                for key in ['property="og:image"', 'name="twitter:image"']:
                    self.assertEqual(page.count(f'{key} content="{url}"'), 1)
                self.assertEqual(page.count('property="og:image:alt"'), 1)
                self.assertEqual(page.count('name="twitter:image:alt"'), 1)
                original = semantic_head(page)
                self.assertEqual(with_preview(original), page)
                self.assertEqual(_semantic_html_bytes(page.encode()), _semantic_html_bytes(original.encode()))

    def test_stale_unknown_and_corrupt_assets(self):
        row = catalog()["/analyses/"]
        self.assertTrue(row["file"].startswith("analysis-fr-"))
        original = semantic_head((Path(__file__).parent / "analyses/index.html").read_text("utf8"))
        for stale in [original.replace("<title>", "<title>Changed "), original.replace("/analyses/", "/else/")]:
            self.assertEqual(with_preview(stale), stale)
        with self.assertRaises(ValueError):
            verified(row["file"], "0"*64)
        self.assertNotIn("/sondages/", catalog())
        self.assertNotIn("/", catalog())

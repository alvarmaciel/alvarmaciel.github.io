"""Offline checks for the shared structure of the published podcast posts."""

from datetime import date
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit


EPISODES = Path(__file__).resolve().parent.parent / "content/media/lento_es_normal"


class PodcastContentTests(unittest.TestCase):
    def test_excerpt_excludes_dates_and_player_without_summary_field(self):
        for path in EPISODES.rglob("*.md"):
            if path.name.startswith("_index"):
                continue
            with self.subTest(post=str(path.relative_to(EPISODES))):
                _, header, body = path.read_text().split("---\n", 2)
                self.assertNotRegex(header, r'(?m)^summary:')
                self.assertEqual(body.count('<!--more-->'), 1)
                excerpt = body.split('<!--more-->', 1)[0]
                for value in ('episodedates', 'archiveaudio', 'podcastlinks'):
                    self.assertNotIn(value, excerpt)

    def test_episode_structure_and_audio_metadata(self):
        posts = [path for path in sorted(EPISODES.rglob("*.md")) if not path.name.startswith("_index")]
        self.assertTrue(posts)
        for path in posts:
            with self.subTest(post=str(path.relative_to(EPISODES))):
                _, header, body = path.read_text().split("---\n", 2)
                self.assertLess(body.index('<!--more-->'), body.index('{{< episodedates >}}'))
                self.assertEqual(body.count("{{< episodedates >}}"), 1)
                self.assertEqual(body.count("{{< podcastlinks >}}"), 1)
                self.assertTrue(body.rstrip().endswith('{{< podcastlinks >}}'))
                closing_lines = [line.strip() for line in body[body.index('{{< episodedates >}}'):].splitlines()
                                 if line.strip()]
                self.assertNotIn("podcast-badge.svg", body)
                for field in ("date", "emission_date"):
                    value = re.search(r"^" + field + r':\s*["\']?(\d{4}-\d{2}-\d{2})', header, re.M)
                    if field == "date":
                        self.assertIsNotNone(value)
                    if value:
                        date.fromisoformat(value[1])
                image = re.search(r'^featureimage:\s*["\']?([^\n"\']+)', header, re.M)
                if image:
                    self.assertTrue((path.parent / image[1].strip()).is_file())
                audio = re.search(r'^audio:\s*\n\s*- "([^"\n]+)"', header, re.M)
                if not audio:
                    self.assertEqual(closing_lines, ['{{< episodedates >}}', '{{< podcastlinks >}}'])
                    self.assertNotIn("archiveaudio", body)
                    self.assertNotRegex(header, r"(?m)^(enclosures|duration):")
                    continue
                _, _, identifier, filename = urlsplit(audio[1]).path.split("/", 3)
                self.assertIn(f'archive:\n  id: "{unquote(identifier)}"', header)
                player = '{{< archiveaudio id="' + unquote(identifier) + '" >}}'
                self.assertEqual(closing_lines, ['{{< episodedates >}}', '{{< podcastlinks >}}'])
                self.assertTrue(body.split('<!--more-->', 1)[1].lstrip().startswith(player))
                self.assertEqual(body.count(player), 1)
                self.assertEqual(body.count("archiveaudio"), 1)
                self.assertLess(body.index(player), body.index("{{< podcastlinks >}}"))
                if "<!--more-->" in body:
                    self.assertEqual(body.count("<!--more-->"), 1)
                    self.assertLess(body.index("<!--more-->"), body.index(player))
                    self.assertLess(body.index("<!--more-->"), body.index("{{< podcastlinks >}}"))
                self.assertIn('enclosures:\n  - url: "' + audio[1] + '"', header)
                mime = "audio/mp4" if unquote(filename).lower().endswith(".m4a") else "audio/mpeg"
                self.assertIn('    type: "' + mime + '"', header)
                self.assertRegex(header, r"(?m)^    length: [1-9]\d*$")
                self.assertRegex(header, r'(?m)^duration: "(?:\d+:)?\d+:\d{2}"$')


if __name__ == "__main__":
    unittest.main()

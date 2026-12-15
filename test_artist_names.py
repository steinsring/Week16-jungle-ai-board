import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import artist_names as names


class ArtistTests(unittest.TestCase):
    def test_public_spellings(self):
        for row in json.loads(names.BASE.read_text()):
            index = names.build_directory([row], {})
            for alias in row["searchAliases"]:
                with self.subTest(alias=alias):
                    self.assertEqual(index[1][names.normalized_name(alias)], row["name"])

    def test_sync_replaces_only_explicit_public_lists(self):
        with tempfile.TemporaryDirectory(dir=names.BASE.parent) as tmp, \
                patch.object(names, "CACHE", Path(tmp) / "aliases.json"), \
                patch.object(names, "urlopen") as request:
            data = {"slug": "DAY6", "name": "DAY6"}

            def sync(**fields):
                response = request.return_value.__enter__.return_value
                response.read.return_value = json.dumps({"artists": [{**data, **fields}]}).encode()
                return names.sync_aliases("https://example.org/index.json")

            self.assertEqual(names.alias_owner("데식이들"), "DAY6")
            self.assertEqual(sync(searchAliases=["새별칭"]), 1)
            self.assertEqual(names.alias_owner("새별칭"), "DAY6")
            self.assertIsNone(names.alias_owner("데식이들"))
            self.assertEqual(sync(), 0)
            self.assertEqual(sync(private=True, searchAliases=["비공개"]), 0)
            self.assertEqual(sync(searchAliases=[None]), 0)
            self.assertEqual(names.alias_owner("새별칭"), "DAY6")
            self.assertEqual(sync(searchAliases=[]), 1)
            self.assertIsNone(names.alias_owner("새별칭"))
            self.assertEqual(names.alias_owner("데이6"), "DAY6")
            self.assertEqual(names.alias_owner("이지금"), "아이유")

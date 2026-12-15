import unittest
from unittest.mock import Mock
from song_catalog import SongCatalog


class QualifiedNames(unittest.TestCase):
    def test_artist_filters_ambiguous_spelling_without_erasing_comparison(self):
        catalog = SongCatalog(Mock())
        catalog.list_songs = Mock(return_value=[
            dict(id="first", artist="i-dle", title="Tomboy(i-dle)", aliases=["Tomboy", "톰보이"]),
            dict(id="Tomboy", artist="혁오", title="Tomboy", aliases=["톰보이"]),
            dict(id="third", artist="DAY6", title="예뻤어"),
        ])
        self.assertEqual([s["id"] for s in catalog.mentioned_songs("아이들 톰보이랑 예뻤어")], ["first", "third"])
        self.assertEqual(len(catalog.mentioned_songs("톰보이")), 2)
        self.assertEqual(catalog.scoped_songs("Tomboy", "아이들")[0]["id"], "first")
        self.assertEqual(catalog.scoped_songs("톰보이", "혁오님")[0]["id"], "Tomboy")

    def test_catalog_search_accepts_artist_alias_and_song_alias_together(self):
        from artist_names import matches_song, directory, normalized_name
        row = dict(artist="DAY6", title="한 페이지가 될 수 있게")
        self.assertTrue(matches_song(normalized_name("데식님의 한페될"), row, directory(), ["한페될"]))
        self.assertFalse(matches_song(normalized_name("루시 한페될"), row, directory(), ["한페될"]))

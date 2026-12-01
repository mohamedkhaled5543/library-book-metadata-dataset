import unittest
from unittest.mock import Mock
from src.api_collection.author_lookup import collect_authors, select_pilot, validate_refs
from src.api_collection.open_library import BASE, FetchError


def ref(candidate, olkey):
    return {"query_id": "q1", "candidate_id": candidate, "author_key": f"/authors/{olkey}",
            "primary_raw_file": "data/raw/open_library/isbn/source.json",
            "work_raw_file": "data/raw/open_library/works/work.json"}


def author(olkey, name="Sample author", raw="data/raw/open_library/authors/author.json"):
    return "ok", {"key": f"/authors/{olkey}", "name": name, "alternate_names": ["Alternative"]}, {"file": raw}


class TestAuthorLookup(unittest.TestCase):
    def test_duplicate_author_requested_once(self):
        client = Mock()
        client.get.side_effect = [author("OL1A"), author("OL2A")]
        rows, links, stats = collect_authors(client, [ref("c1", "OL1A"), ref("c2", "OL1A"), ref("c2", "OL2A")])
        self.assertEqual(client.get.call_count, 2)
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(links), 3)
        self.assertEqual(rows[0]["reference_count"], 2)
        self.assertEqual(stats["duplicate_author_lookups_avoided"], 1)
        self.assertEqual(links[0]["author_raw_file"], links[1]["author_raw_file"])
        client.get.assert_any_call(f"{BASE}/authors/OL1A.json", "authors")

    def test_not_found_preserved(self):
        client = Mock()
        client.get.return_value = ("not_found", None, {"file": "missing.body"})
        rows, links, stats = collect_authors(client, [ref("c1", "OL1A"), ref("c2", "OL1A")])
        self.assertEqual(client.get.call_count, 1)
        self.assertEqual(rows[0]["status"], "not_found")
        self.assertEqual([r["author_status"] for r in links], ["not_found"] * 2)
        self.assertEqual(stats["status_counts"], {"not_found": 1})

    def test_transport_error_recorded_not_dropped(self):
        client = Mock()
        client.get.side_effect = FetchError("HTTP 429")
        rows, links, stats = collect_authors(client, [ref("c1", "OL1A")])
        self.assertEqual(rows[0]["status"], "error")
        self.assertIn("429", rows[0]["notes"])
        self.assertEqual(links[0]["author_status"], "error")
        self.assertEqual(stats["status_counts"], {"error": 1})

    def test_canonical_alias_reused(self):
        client = Mock()
        client.get.return_value = author("OL2A")
        rows, links, stats = collect_authors(client, [ref("c1", "OL1A"), ref("c2", "OL2A")])
        self.assertEqual(client.get.call_count, 1)
        self.assertEqual([r["resolved_author_key"] for r in rows], ["/authors/OL2A"] * 2)
        self.assertEqual(stats["canonical_alias_lookups_avoided"], 1)
        self.assertEqual(len(links), 2)

    def test_missing_name_is_not_invented(self):
        client = Mock()
        client.get.return_value = author("OL1A", "")
        rows, links, _ = collect_authors(client, [ref("c1", "OL1A")])
        self.assertEqual(rows[0]["status"], "missing_name")
        self.assertEqual(links[0]["author_name"], "")

    def test_bad_key_rejected(self):
        with self.assertRaises(ValueError):
            validate_refs([ref("c1", "../../bad")])

    def test_duplicate_candidate_author_link_rejected(self):
        with self.assertRaises(ValueError):
            validate_refs([ref("c1", "OL1A"), ref("c1", "OL1A")])

    def test_pilot_keeps_all_links_for_selected_keys(self):
        refs = [ref("c1", "OL1A"), ref("c2", "OL2A"), ref("c3", "OL3A"),
                ref("c4", "OL4A"), ref("c5", "OL1A")]
        selected = select_pilot(refs)
        self.assertEqual(len(selected), 4)
        self.assertEqual(len({r["author_key"] for r in selected}), 3)
        self.assertNotIn("c4", [r["candidate_id"] for r in selected])


if __name__ == "__main__":
    unittest.main()

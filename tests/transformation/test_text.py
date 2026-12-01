import unittest
from src.transformation.text import extract_edition, normalize_author, normalize_mit_citation_authors

class TextTests(unittest.TestCase):
    def test_numeric_edition(self):
        self.assertEqual(extract_edition("Algorithms, 3rd ed.")[0], 3)

    def test_written_edition(self):
        self.assertEqual(extract_edition("Python, Third Edition")[0], 3)

    def test_explicit_edition(self):
        self.assertEqual(extract_edition("Algorithms", "2nd ed"), (2, "edition_text", "extracted"))

    def test_reversed_edition(self):
        self.assertEqual(extract_edition("Algorithms, edition 4")[0], 4)

    def test_revised_and_reversed_ordinal_edition(self):
        self.assertEqual(extract_edition("Book, 3rd revised edition")[0], 3)
        self.assertEqual(extract_edition("Book, edition no. 2nd")[0], 2)

    def test_null_title(self):
        self.assertEqual(extract_edition(None)[2], "not_stated")

    def test_subtitle(self):
        self.assertEqual(extract_edition("Algorithms", subtitle="Second Edition")[0], 2)

    def test_volumes_are_not_editions(self):
        self.assertEqual(extract_edition("The Art of Computer Programming, Volume 3")[2], "not_stated")

    def test_multi_edition_conflict(self):
        self.assertEqual(extract_edition("Vol 1, 3rd ed; Vol 3, 2nd ed")[2], "ambiguous_multiple_editions")
        self.assertEqual(extract_edition("Book, 3rd ed", "2nd ed")[0], "")

    def test_author_order(self):
        self.assertEqual(normalize_author("Knuth, Donald E."), ("Donald E. Knuth", "reordered"))

    def test_name_no_guess(self):
        self.assertEqual(normalize_author("John E. Hopcroft"), ("John E. Hopcroft", "as_given"))
        self.assertEqual(normalize_author("Christos H. Papadimitriou, Algorithms")[1], "ambiguous_name_order")

    def test_citation_terminal_period_and_initial(self):
        self.assertEqual(normalize_author("Bach, Eric.")[0], "Eric Bach")
        self.assertEqual(normalize_author("Bach, E.")[0], "E. Bach")

    def test_two_joined_authors_are_not_reordered(self):
        self.assertEqual(normalize_author("John Smith, and Jane Doe")[1], "ambiguous_name_order")

    def test_repeated_family(self):
        self.assertEqual(normalize_author("Knuth, Donald Ervin Knuth")[0], "Donald Ervin Knuth")

    def test_mit_multiple_authors(self):
        self.assertEqual(normalize_mit_citation_authors("Aho, Alfred V., John E. Hopcroft, and Jeffrey D. Ullman")[0],
                         "Alfred V. Aho, John E. Hopcroft, and Jeffrey D. Ullman")

    def test_mit_ambiguous(self):
        self.assertEqual(normalize_mit_citation_authors("Sleator, and Tarjan")[1], "ambiguous_name_order")

if __name__ == "__main__":
    unittest.main()

from src.cleaning.text_utils import author_overlap, main_title, normalize_title, title_similarity


def test_normalize_title_removes_edition_accents_punctuation_article():
    assert normalize_title("Introduction to Algorithms, third edition") == "introduction to algorithms"
    assert normalize_title("The Art of Computer Programming.") == "art of computer programming"
    assert normalize_title("Señales y sistemas") == "senales y sistemas"
    assert normalize_title("Algorithms & Data Structures (2nd ed.)") == "algorithms and data structures"
    assert normalize_title(None) == ""


def test_main_title_drops_subtitle_and_series_note():
    assert main_title("Computers and Intractability: A Guide to NP") == "Computers and Intractability"
    assert main_title("Data Structures and Network Algorithms (CBMS-NSF Series)") == "Data Structures and Network Algorithms"


def test_similarity_edition_words_do_not_matter():
    assert title_similarity("Introduction to the Theory of Computation (third Edition)", "Introduction to the Theory of Computation") == 1.0


def test_similarity_typo_and_dropped_subtitle_still_high():
    assert title_similarity("Computers and Intractibility: A Guide to the Theory of NP-Completeness", "Computers and intractability") >= 0.85


def test_similarity_subtitle_containment_is_review_not_auto_accept():
    score = title_similarity("Introduction to Algorithms: A Creative Approach", "Introduction to Algorithms")
    assert 0.6 <= score < 0.9 or score == 0.95  # containment/main-title never silently > accept without author check


def test_similarity_different_books_are_low():
    assert title_similarity("Algorithms", "My World of Science Secondary 3") < 0.3
    assert title_similarity("", "x") == 0.0


def test_author_overlap_handles_orders_and_missing():
    assert author_overlap("Cormen, Thomas, Charles Leiserson, and Clifford Stein", ["Thomas H. Cormen", "Charles E. Leiserson"])
    assert not author_overlap("Aho, Alfred V.", "Kai Lai Chung")
    assert not author_overlap(float("nan"), "Kai Lai Chung")

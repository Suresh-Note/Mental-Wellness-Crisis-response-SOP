from sop_pipeline.models import Passage
from sop_pipeline.retrieval import PassageIndex, search
from sop_pipeline.vector_store import VectorStore


def test_vector_search_finds_alias_without_shared_keywords():
    privacy = Passage(id="p", source_id="s", locator="Annex", excerpt="Respect privacy")
    other = privacy.model_copy(update={"id": "q", "excerpt": "Contact a doctor"})
    assert search("secrecy", [other, privacy]) == [privacy]
    assert search("physician", [other, privacy]) == [other]
    assert search("secrecy", [other]) == []
    assert search("secrecy", []) == []


def test_cosine_ranks_matching_concepts():
    first = Passage(id="a", source_id="s", locator="Annex", excerpt="Respect boundaries")
    second = first.model_copy(update={"id": "b", "excerpt": "Respect privacy"})
    assert search("respect secrecy", [first, second]) == [second, first]


def test_vector_ranking():
    first = Passage(id="a", source_id="s", locator="paragraph 1", excerpt="discharge planning")
    other = first.model_copy(update={"id": "b", "excerpt": "planning"})
    assert search("discharge planning", [other, first]) == [first, other]
    assert search("unrelated", [first]) == []


def test_vector_match_can_outrank_a_literal_word():
    literal = Passage(id="a", source_id="s", locator="Annex", excerpt="Physician reviews privacy records")
    closer = literal.model_copy(update={"id": "b", "excerpt": "Doctor"})
    assert search("physician", [literal, closer], limit=1) == [closer]


def test_no_vector_match_cannot_fall_back_to_word_overlap(monkeypatch):
    passage = Passage(id="WHO-PFA-PRIVACY", source_id="s", locator="Annex", excerpt="Respect privacy")
    index = PassageIndex([passage])
    monkeypatch.setattr(VectorStore, "nearest", lambda self, terms, limit: [])
    assert index.search("respect privacy") == []
    assert index.search("WHO-PFA-PRIVACY") == [passage]


def test_ties_across_top_k_are_stable_and_zero_similarity_is_excluded():
    base = Passage(id="z", source_id="s", locator="Annex", excerpt="Contact a doctor")
    copies = [base.model_copy(update={"id": key}) for key in "abcdefgh"]
    index = PassageIndex([*copies, base.model_copy(update={"excerpt": "Privacy"})])
    assert index.search("doctor", 2) == copies[:2]
    assert index.search("doctor", 20) == copies
    assert index.search("doctor", 0) == []
    assert index.search("the and") == []


def test_exact_subsection_beats_a_keyword_rich_neighbor():
    exact = Passage(id="law-23-2b", source_id="s", locator="Section 23(2)(b)", excerpt="Exchange with receiving professionals.")
    neighbor = Passage(
        id="law-23-2a",
        source_id="s",
        locator="Section 23(2)(a)",
        excerpt="A disclosure provision with repeated confidentiality and release terminology.",
    )
    query = "Confidentiality release under sec. 23 (2) (b)"
    assert search(query, [neighbor, exact], limit=1) == [exact]
    assert search("look up LAW-23-2B", [neighbor, exact], limit=1) == [exact]


def test_ranking_prioritizes_rare_terms_and_resolves_ties_by_id():
    common = Passage(id="A", source_id="s", locator="Paragraph 1", excerpt="usual discharge discharge")
    exact = common.model_copy(update={"id": "B", "excerpt": "statutory discharge consultation"})
    equivalent = exact.model_copy(update={"id": "C"})
    assert search("discharge consultation", [common, equivalent, exact]) == [exact, equivalent, common]


def test_standalone_citation_lookups_respect_scope():
    target = Passage(id="MHCA-98-3", source_id="s", locator="Section 98(3)", excerpt="Discharge planning")
    sibling = target.model_copy(update={"id": "MHCA-98-2", "locator": "Section 98(2)"})
    unrelated = target.model_copy(update={"id": "MHCA-980-3", "locator": "Section 980(3)"})
    corpus = [sibling, unrelated, target]

    assert search("Section 98(9)", corpus) == []
    assert search("MHCA-98-9", corpus) == []
    assert search("mhca-98-3", corpus) == [target]
    assert search("§ 98 (3).", corpus) == [target]
    assert {item.id for item in search("Section 98", corpus)} == {target.id, sibling.id}


def test_missing_text_only_id_does_not_match_its_words():
    other = Passage(id="WHO-MH-ACCESS", source_id="s", locator="Annex", excerpt="Privacy of records")
    assert search("who-pfa-privacy", [other]) == []
    assert search("privacy", [other]) == [other]

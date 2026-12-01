import pytest

from tests.fixtures import make_cv_pdf, make_notes_docx

from rtda.analysis.text import analyse
from rtda.documents.store import DocumentStore
from rtda.search.index import SearchIndex

pytestmark = pytest.mark.slow


@pytest.fixture
def index(tmp_path, embedder):
    store = DocumentStore(tmp_path / "store")
    index = SearchIndex(embedder, store)
    for path in (make_cv_pdf(tmp_path), make_notes_docx(tmp_path)):
        index.add(store.add(path.read_bytes(), path.name))
    index.vocabulary = {word.casefold() for _d, segment in index._segments for word in segment.search_text.split()}
    return index


@pytest.mark.parametrize("question, expected", [
    ("Welche Erfahrung haben Sie mit SAP im Einkauf?", "SAP-S/4HANA-Migration"),
    ("Wie gehen Sie mit Lieferanten um, die zu spät liefern?", "Lieferverzug"),
    ("Was sind Ihre Gehaltsvorstellungen?", "58.000 Euro"),
    ("Erzählen Sie mir von Ihren Automatisierungsprojekten.", "ServiceNow"),
    ("Welche Fremdsprachen sprechen Sie?", "Muttersprache"),
    ("Wann könnten Sie bei uns anfangen?", "Monatsersten"),
])
def test_the_fitting_passage_comes_first(index, question, expected):
    matches = index.search(question, limit=3, min_score=0.45, keywords=analyse(question, index.vocabulary).keywords)
    assert matches and expected in matches[0].text, [m.text[:60] for m in matches]
    assert matches == sorted(matches, key=lambda m: m.score, reverse=True)


def test_an_unrelated_question_finds_nothing_above_the_threshold(index):
    assert index.search("Wie ist das Wetter heute in Hamburg?", min_score=0.45) == []


def test_only_passages_close_to_the_best_one_are_shown(index):
    question = "Welche Erfahrung haben Sie mit SAP im Einkauf?"
    matches = index.search(question, min_score=0.45, keywords=analyse(question, index.vocabulary).keywords)
    assert matches[0].score - matches[-1].score <= 0.25
    assert not any("strukturiert" in match.text for match in matches)


def test_small_talk_is_not_searched():
    from rtda.analysis.text import worth_searching
    vocabulary = {"sap", "einkauf", "lieferanten"}
    assert not worth_searching(analyse("Ja, genau, das sehe ich auch so.", vocabulary), vocabulary)
    assert not worth_searching(analyse("Guten Tag, schön dass es klappt.", vocabulary), vocabulary)
    assert worth_searching(analyse("Bei uns läuft viel über SAP.", vocabulary), vocabulary)
    assert worth_searching(analyse("Wann könnten Sie anfangen?", vocabulary), vocabulary)


def test_removing_a_document_removes_its_passages(index):
    document_id = index._segments[0][0]
    before = index.size
    index.remove(document_id)
    assert index.size < before and all(doc != document_id for doc, _s in index._segments)

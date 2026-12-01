"""Questions, key terms and topics in German speech (rule based, local, fast).

Questions: a sentence ending in "?" (Whisper sets it), starting with a question word ("Wie",
"Welche", "Warum" ...), or an invitation such as "Erzählen Sie ...", "Beschreiben Sie ...".

Key terms: words that also occur in the imported documents count most (they are what the search
can find); further capitalised words (German nouns), abbreviations (SAP, ERP) and technical words.
Stop words and words of the question itself ("Erfahrung", "Beispiel") do not count.

Topics: the key terms of the last ``window`` seconds of the conversation, weighted by how often and
how recently they were said.
"""

from __future__ import annotations

import re
import time
from collections import Counter, deque
from dataclasses import dataclass, field

QUESTION_WORDS = {
    "wer", "wen", "wem", "wessen", "was", "wann", "wo", "woher", "wohin", "wie", "wieso", "weshalb", "warum",
    "welche", "welcher", "welches", "welchen", "welchem", "inwiefern", "inwieweit", "wodurch", "womit",
    "wofür", "woran", "worauf", "worin", "worüber", "wozu", "weswegen",
}
INVITATIONS = re.compile(
    r"(?i)^(erzählen|beschreiben|schildern|nennen|erklären|erläutern|stellen|zeigen|sagen|geben)\s+sie\b"
    r"|^(können|könnten|würden|haben|hatten|sind|waren|kennen|wissen|arbeiten|nutzen|möchten)\s+sie\b"
    r"|^(kannst|könntest|hast|bist|würdest)\s+du\b|^(gibt es|hat es)\b")

STOPWORDS = set("""
aber alle allem allen aller alles also als am an andere anderen anderer anderes auch auf aus bei beim bin bis
bist bitte da dabei dadurch dafür dagegen daher damit dann darauf darum das dass dein deine dem den denn der
des dessen deshalb die dies diese diesem diesen dieser dieses doch dort du durch ein eine einem einen einer
eines einige einmal er es etwa etwas euch euer für gab gegen gibt hab habe haben hat hatte hätte hier hin
hinter ich ihm ihn ihnen ihr ihre ihrem ihren ihrer im immer in ins ist ja jede jedem jeden jeder jedes jetzt
kann kein keine können könnte könnten machen man mehr mein meine meinem meinen meiner mich mir mit muss müssen
nach nicht nichts noch nun nur ob oder ohne schon sehr sein seine sich sie sind so solche sollen sollte sondern
sonst über um und uns unser unsere unter viel vom von vor wann war waren warum was weil welche welchem welchen
welcher welches wenn wer werde werden wie wieder will wir wird wo wollen würde würden zu zum zur zwar zwischen
mal ganz gut gerne genau eigentlich also ok okay ähm äh hm na ja nein danke bitte schön super prima gesagt sagen
erzählen beschreiben nennen erklären schildern bisschen beispiel beispiele erfahrung erfahrungen frage fragen
thema themen sache sachen dinge ding art weise mal zeit jahr jahre heute gestern morgen dann bereits wirklich
vielleicht natürlich einfach eher besonders bitte herr frau sie ihnen ihrer ihre ihr
hallo guten tag morgen abend willkommen freut freue schön toll prima klappt hören sehen verstehe verstanden
""".split())


@dataclass
class Analysis:
    questions: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)


def sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+", text) if part.strip()]


def is_question(sentence: str) -> bool:
    sentence = sentence.strip()
    if not sentence:
        return False
    if sentence.endswith("?"):
        return True
    first = re.split(r"\W+", sentence.casefold(), maxsplit=1)[0]
    return first in QUESTION_WORDS or bool(INVITATIONS.search(sentence))


def questions(text: str) -> list[str]:
    return [sentence for sentence in sentences(text) if is_question(sentence)]


def keywords(text: str, vocabulary: set[str] | None = None, limit: int = 8) -> list[str]:
    """The key terms of ``text``; words that occur in the documents (``vocabulary``, case-folded) first."""
    found: Counter[str] = Counter()
    spelling: dict[str, str] = {}
    for index, match in enumerate(re.finditer(r"[A-Za-zÄÖÜäöüß][\wÄÖÜäöüß/+#.-]*[\wÄÖÜäöüß+#]|[A-Z]{2,}", text)):
        word = match.group(0).strip(".-")
        folded = word.casefold()
        if len(word) < 3 and not word.isupper() or folded in STOPWORDS:
            continue
        at_start = match.start() == 0 or text[:match.start()].rstrip().endswith((".", "?", "!"))
        weight = 0.0
        if vocabulary and folded in vocabulary:
            weight += 3.0
        if word.isupper() and len(word) >= 2:  # SAP, ERP, KPI
            weight += 2.0
        elif word[0].isupper() and not at_start:  # German nouns
            weight += 1.0
        elif any(char in word for char in "/+#") or any(char.isdigit() for char in word):
            weight += 1.0
        if len(word) >= 10:
            weight += 0.5
        if weight > 0:
            found[folded] += weight
            spelling.setdefault(folded, word)
    return [spelling[word] for word, _weight in found.most_common(limit)]


def analyse(text: str, vocabulary: set[str] | None = None) -> Analysis:
    return Analysis(questions=questions(text), keywords=keywords(text, vocabulary))


def worth_searching(analysis: Analysis, vocabulary: set[str] | None = None) -> bool:
    """Search the documents for a question, a term that occurs in them, or two key terms - not for
    small talk ("Ja, genau.", "Guten Tag, schön dass es klappt.")."""
    if analysis.questions:
        return True
    in_documents = [word for word in analysis.keywords if vocabulary and word.casefold() in vocabulary]
    return bool(in_documents) or len(analysis.keywords) >= 2


class TopicTracker:
    """The topics of the last ``window`` seconds: key terms weighted by frequency and recency."""

    def __init__(self, window: float = 90.0, clock=time.monotonic):
        self.window = window
        self.clock = clock
        self._entries: deque[tuple[float, list[str]]] = deque()
        self.recent_questions: deque[dict] = deque(maxlen=8)

    def add(self, analysis: Analysis, speaker: str = "") -> None:
        now = self.clock()
        self._entries.append((now, analysis.keywords))
        for question in analysis.questions:
            self.recent_questions.appendleft({"text": question, "speaker": speaker, "time": time.time()})
        self._expire(now)

    def _expire(self, now: float) -> None:
        while self._entries and now - self._entries[0][0] > self.window:
            self._entries.popleft()

    def topics(self, limit: int = 8) -> list[dict]:
        now = self.clock()
        self._expire(now)
        weights: Counter[str] = Counter()
        spelling: dict[str, str] = {}
        for when, words in self._entries:
            recency = 1.0 - 0.6 * (now - when) / self.window
            for rank, word in enumerate(words):
                weights[word.casefold()] += recency * (1.0 - 0.08 * rank)
                spelling.setdefault(word.casefold(), word)
        top = weights.most_common(limit)
        highest = top[0][1] if top else 1.0
        return [{"term": spelling[word], "weight": round(weight / highest, 2)} for word, weight in top]

    def clear(self) -> None:
        self._entries.clear()
        self.recent_questions.clear()

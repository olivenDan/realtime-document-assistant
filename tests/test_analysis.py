from rtda.analysis.text import TopicTracker, analyse, is_question, keywords


def test_questions_are_recognised_in_german():
    assert is_question("Welche Erfahrung haben Sie mit SAP")
    assert is_question("Erzählen Sie mir etwas über Ihre Projekte.")
    assert is_question("Haben Sie schon mit ServiceNow gearbeitet")
    assert is_question("Das klingt gut?")
    assert not is_question("Ich habe fünf Jahre im Einkauf gearbeitet.")
    assert analyse("Gut. Wie gehen Sie mit Stress um? Danke.").questions == ["Wie gehen Sie mit Stress um?"]


def test_key_terms_prefer_words_of_the_documents():
    found = keywords("Welche Erfahrung haben Sie mit SAP und der Migration im Einkauf?", {"migration", "einkauf"})
    assert found[:2] == ["Migration", "Einkauf"] and "SAP" in found
    assert "Erfahrung" not in found and "Welche" not in found


def test_topics_follow_the_recent_conversation():
    clock = [0.0]
    tracker = TopicTracker(window=60, clock=lambda: clock[0])
    tracker.add(analyse("Wir sprechen über SAP und Einkauf.", {"sap"}), "Gegenüber")
    clock[0] = 30
    tracker.add(analyse("Wie lief die SAP Migration?", {"sap"}), "Gegenüber")
    topics = tracker.topics()
    assert topics[0]["term"] == "SAP" and topics[0]["weight"] == 1.0
    assert tracker.recent_questions[0]["text"] == "Wie lief die SAP Migration?"
    clock[0] = 200  # everything older than the window is gone
    assert tracker.topics() == []

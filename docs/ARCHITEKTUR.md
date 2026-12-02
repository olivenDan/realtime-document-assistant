# Architektur und Entscheidungen

## Überblick

```
PipeWire/PulseAudio ──parec──▶ Capture ──100-ms-Blöcke──▶ Segmenter (Sprechpausen)
                                                            │ Äußerung (im RAM)
                                                            ▼
                                     Transcriber (faster-whisper, 1 Worker-Thread)
                                                            │ Text
                                                            ▼
     Dokumente (PDF/DOCX) ─▶ Abschnitte + Positionen   Analyse (Fragen, Begriffe, Themen)
              │                                             │ nur Fragen / Fachbegriffe
              ▼                                             ▼
     Embeddings (e5-small, Cache) ◀──────────────────  Suche (Kosinus + Begriffsbonus)
                                                            │ Treffer mit Seite/Rechtecken
                                                            ▼
                                  EventBus ──WebSocket /ws──▶ Nuxt-Dashboard
```

| Modul | Aufgabe |
|---|---|
| `rtda/config.py` | Einstellungen (Standard < `config.toml` < `RTDA_*`), Logging (Konsole + rotierende Datei) |
| `rtda/audio/sources.py` | Quellen: Linux über `pactl -f json`, Windows/macOS über `soundcard` (WASAPI-Loopback = „Gegenüber“, Mikrofone = „Ich“) |
| `rtda/audio/capture.py` | `parec`-Subprozess, `SoundcardCapture` (16/48/44,1 kHz, umgerechnet), Audiodatei (WAV direkt, sonst ffmpeg) → 16 kHz mono float32, nur im RAM |
| `rtda/stt/segmenter.py` | Äußerungen per Energie gegen adaptives Grundrauschen; Teil- und Endergebnisse |
| `rtda/stt/engine.py` | faster-whisper int8 auf der CPU, Warteschlange (Endergebnisse vor veralteten Teilergebnissen), Halluzinationsfilter, Fachbegriffe als `hotwords` |
| `rtda/documents/` | PyMuPDF (Zeilen-Rechtecke je Seite, Seitenbilder), python-docx (Absätze inkl. Tabellen), ODT (content.xml direkt: Absätze, Überschriften, Listen, Tabellen, Textrahmen), TXT (Absätze zwischen Leerzeilen, UTF-8/Windows-1252); Zeichenbereiche je Absatz, Überschriften als Kontext |
| `rtda/search/index.py` | Sentence-Transformers, Relevanz 0–1, Begriffsbonus, relativer Filter, Duplikate |
| `rtda/analysis/text.py` | Fragen, Schlüsselbegriffe, Themenfenster (90 s); `worth_searching` filtert Smalltalk |
| `rtda/analysis/claude.py` | optional: Antwort-Stichpunkte über API oder Claude Code |
| `rtda/pipeline.py` | verbindet alles; Zustand nur im Speicher |
| `rtda/main.py` | FastAPI: REST, `/ws`, statisches Dashboard |
| `frontend/` | Nuxt 4 (SPA): `useLive` (WebSocket, Reconnect), `useHighlights` (Stärke nach Relevanz und Alter), Komponenten je Bereich |

## Entscheidungen

1. **Python 3.13 statt System-Python 3.15.** Für 3.15 gibt es kein `onnxruntime`-Wheel; faster-whisper
   braucht es (Silero-VAD). 3.13 kommt als Fedora-Paket.
2. **Aufnahme mit `parec` statt PortAudio/sounddevice.** Keine zusätzliche C-Bibliothek, versteht
   PipeWire-Quellen inkl. Monitoren direkt, Quellenname wie in `pactl`. Gemessen: der Monitor
   liefert den Programmton nach dessen Lautstärke – deshalb adaptive Pausenerkennung und
   Lautstärkeangleichung (max. ×30) vor der Erkennung.
3. **Zwei Quellen = zwei Sprecher.** Statt aufwendiger Sprechertrennung: Monitor = Gegenüber,
   Mikrofon = Ich. Fragen des Gegenübers sind der Hauptauslöser der Suche.
4. **faster-whisper `small` als Standard.** Gemessen auf Core Ultra 5 125H (18 Threads, CPU, int8),
   11,6 s deutsche Testsprache:

   | Modell | Rechenzeit | Faktor | Fehler (espeak-Stimme) |
   |---|---|---|---|
   | small | 6,8 s | 0,6 × Echtzeit | 1 Wort |
   | medium | 19,5 s | 1,7 × | 2 kleine |
   | large-v3-turbo | 25,4 s | 2,2 × | 0 |

   Nur `small` hält mit einem Gespräch Schritt; die anderen sind wählbar.
5. **Eigene Pausenerkennung + Whisper-VAD.** Energie gegen adaptives Grundrauschen (12 dB darüber)
   schneidet Äußerungen live; Whisper-VAD (Silero) entfernt Reste von Stille. Teilergebnisse alle
   1,5 s mit Beam 1, Endergebnisse mit Beam 5.
6. **Suchmodell `intfloat/multilingual-e5-small`.** Klein (470 MB), deutsch-tauglich, für Frage→Passage
   trainiert. Kalibrierung gemessen: Ähnlichkeit 0,74 → Relevanz 0, 0,88 → 1; dazu bis +0,25 für
   Schlüsselbegriffe im Abschnitt; gezeigt wird nur, was ≥ Schwelle (0,45) und ≤ 0,25 hinter dem
   besten Treffer liegt. Smalltalk wird gar nicht gesucht.
7. **Abschnitte statt ganzer Seiten.** PDF: Zeilen eines Textblocks bis ~320 Zeichen, mit
   Zeilen-Rechtecken → präzise Markierung auf dem Seitenbild. DOCX: Sätze bis ~320 Zeichen mit
   Zeichenbereich im Absatz. Überschriften sind Kontext (fließen in die Suche, werden nicht
   markiert).
8. **Vorschau als Seitenbild + Overlay.** PDF-Seiten werden einmal als PNG (115 dpi) gerendert;
   die Markierungen sind Rechtecke in Prozent der Seite → unabhängig von der Anzeigegröße, kein
   PDF.js nötig.
9. **Ein Prozess, ein Port.** Das Dashboard wird statisch gebaut (`nuxt generate`) und vom
   FastAPI-Server ausgeliefert → Start mit einem Befehl/Knopf, keine Node-Laufzeit im Betrieb.
10. **Datenschutz als Standard.** Audio nur im RAM, Transkript nur im RAM, Logs ohne Inhalt,
    Bindung an 127.0.0.1, Claude aus. Der Integrationstest prüft, dass keine Audiodatei entsteht.
11. **Windows über `soundcard` (WASAPI).** Unter Windows gibt es weder `pactl` noch `parec`. `soundcard`
    (reines Python) nimmt im geteilten Modus auf, auch als Loopback eines Lautsprechers/Headsets –
    das Gegenstück zum PipeWire-Monitor, ohne „Stereomix“. Liefert ein Gerät keine 16 kHz, wird mit
    48/44,1 kHz aufgenommen und mit Tiefpass umgerechnet. WAV-Dateien werden ohne ffmpeg gelesen; der
    System-Prompt für Claude Code geht als Datei (`claude.cmd` verträgt keine Zeilenumbrüche in
    Argumenten); alle Prozessausgaben fest als UTF-8; Datenordner `%LOCALAPPDATA%\rtda`.
12. **Beenden über `/api/shutdown` statt Signale.** Funktioniert auf beiden Systemen und stoppt die
    Aufnahme sauber; nur der Starter darf es (Header `X-RTDA-Launcher`, den keine Webseite setzen
    kann). Alle Anfragen mit fremdem `Origin` werden abgewiesen (Schutz vor Webseiten, die über den
    Browser auf `127.0.0.1` zugreifen).
13. **Eigenes Projekt.** Getrennt vom Job Scraper (eigenes venv mit Python 3.13 und ML-Paketen);
    der Job Scraper startet es nur (`jobscraper/rtda_launcher.py`).

## Ereignisse über `/ws`

| Typ | Inhalt |
|---|---|
| `snapshot` | beim Verbinden: Status, Dokumente, Transkript, Themen, letzte Treffer |
| `status` | Aufnahme, Transkription (`loading`/`ready`/`error`), Modell, Latenz, Warteschlange |
| `level` | Pegel je Quelle, alle 0,2 s |
| `transcript.partial` / `transcript.final` | Teil-/Endergebnis mit Sprecher |
| `topics` | Themen (Begriff, Gewicht) und letzte Fragen |
| `matches` | Treffer zur Äußerung: Dokument, Seite + Rechtecke bzw. Absatz + Zeichenbereich, Relevanz, Text |
| `insight` | optional: Claude-Stichpunkte |
| `documents`, `cleared`, `source_ended`, `error` | Verwaltung, Hinweise |

Der Client kann `{"type": "search", "text": "…"}` senden (manuelle Suche).

## Grenzen

* Gescannte PDFs ohne Textebene werden abgelehnt (keine Texterkennung eingebaut).
* Sprechertrennung nur über die Quelle (Monitor/Mikrofon), nicht innerhalb einer Quelle.
* Auf CPUs ohne viele Kerne kann `small` hinter dem Gespräch zurückfallen – dann `base` wählen.

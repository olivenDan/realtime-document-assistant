# Real-Time Document Assistant

Hört während eines Microsoft-Teams-Gesprächs (oder jedes anderen Gesprächs am Rechner) mit,
schreibt das Gesagte live mit, erkennt Fragen und Themen und markiert in Ihren vorher importierten
Dokumenten (PDF, Word, LibreOffice, Text) die Stellen, die dazu passen – zum Beispiel im Bewerbungsgespräch die
passende Station im Lebenslauf, sobald danach gefragt wird.

Alles läuft **lokal** auf Ihrem Rechner. Audio wird **nicht gespeichert**.

![Dashboard: links Dokumente, Mitte Vorschau mit Markierung, rechts Transkript, Themen, Antwortbausteine](docs/dashboard.png)

---

Läuft unter **Linux** (PipeWire/PulseAudio) und **Windows 10/11** (WASAPI) – mit jeder Gesprächs-App,
deren Ton über den Rechner läuft (Teams, Zoom, Meet, Webex, Discord …).

## Installation (einmalig, Fedora Linux)

Voraussetzungen: PipeWire oder PulseAudio (Standard unter Fedora), Node.js ≥ 20, ffmpeg, ca. 3 GB Platz.

1. **Python 3.13** (die Spracherkennung braucht 3.12 oder 3.13; für 3.15 fehlt das Paket `onnxruntime`):

   ```bash
   sudo dnf install python3.13
   ```

2. **Projekt einrichten** (im Projektordner):

   ```bash
   python3.13 -m venv .venv
   .venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu   # CPU-Version, spart ~2 GB
   .venv/bin/pip install -e ".[test]"
   ```

   Optional für Claude-Stichpunkte über die API: `.venv/bin/pip install -e ".[claude]"`.

3. **Dashboard bauen:**

   ```bash
   cd frontend && npm install && npm run generate
   ```

4. **Erster Start mit Internet:** Beim ersten Start werden die Modelle einmalig von Hugging Face
   geladen – das Suchmodell (`multilingual-e5-small`, ~470 MB) gleich beim Start, die
   Spracherkennung (Whisper `small`, ~480 MB) bei der ersten Aufnahme. Danach funktioniert alles
   offline; wer sicher gehen will, setzt in `~/.local/share/rtda/config.toml` die Zeile
   `offline = true`.

## Installation unter Windows 10/11

1. **Programme** (PowerShell oder Eingabeaufforderung):

   ```powershell
   winget install Python.Python.3.13
   winget install OpenJS.NodeJS.LTS
   ```

   ffmpeg ist nicht nötig (nur zum Einspielen von MP3/OGG statt WAV: `winget install Gyan.FFmpeg`).

2. **Projekt einrichten** (im Projektordner):

   ```powershell
   py -3.13 -m venv .venv
   .venv\Scripts\pip install torch --index-url https://download.pytorch.org/whl/cpu
   .venv\Scripts\pip install -e ".[test]"
   ```

   Unter Windows wird dabei automatisch `soundcard` installiert: es nimmt über **WASAPI** auf – das
   Mikrofon und als **Loopback** das, was Lautsprecher oder Headset abspielen. Ein „Stereomix“ muss
   nicht aktiviert werden.

3. **Dashboard bauen:** `cd frontend`, dann `npm install` und `npm run generate`.

4. **Starten:** Doppelklick auf **`run.bat`** (oder `powershell -ExecutionPolicy Bypass -File run.ps1`),
   bzw. im Job Scraper der Knopf „Real-Time Document Assistant“.

Unterschiede zu Linux:

| | Linux | Windows |
|---|---|---|
| Ton des Gesprächs („Gegenüber“) | „Monitor of …“ | „… (Wiedergabe)“ – Loopback des Lautsprechers / Headsets |
| Daten, Einstellungen, Log | `~/.local/share/rtda/` | `%LOCALAPPDATA%\rtda\` |
| Audio-Technik | `pactl` / `parec` | `soundcard` (WASAPI, geteilter Modus – Teams nutzt das Gerät weiter) |

Erzwingen lässt sich ein Weg mit `audio_backend = "soundcard"` bzw. `"pulse"` in `config.toml`
(oder `RTDA_AUDIO_BACKEND`). Die Windows-Teile sind mit nachgebildeten Windows-Geräten getestet und
der `soundcard`-Weg läuft unter Linux echt; auf einem echten Windows-Rechner wurde es noch nicht
ausprobiert.

## Starten

* Im **Job Scraper**: Knopf **„Real-Time Document Assistant“** (zweite Werkzeugzeile). Er startet den
  Assistenten und öffnet das Dashboard im Browser; läuft er schon, öffnet er nur den Browser.
* Oder im Terminal: `./run.sh` – startet den Server und öffnet `http://127.0.0.1:8765`.
* Oder nur den Server: `.venv/bin/python -m rtda`.

Beenden: Terminal mit Strg+C schließen bzw. den Prozess beenden (Linux: `pkill -f "m rtda"`).
Wurde der Assistent aktualisiert, startet der Knopf im Job Scraper eine noch laufende alte Version neu –
hat sie ein Transkript (das nur im Arbeitsspeicher liegt), fragt er vorher.

## Bedienung

1. **Dokumente importieren** (linke Spalte): PDF-, DOCX-, ODT- oder TXT-Dateien hineinziehen oder „+ Import“.
   Bei TXT-Dateien trennt eine Leerzeile die Absätze; Umlaute werden aus UTF-8 und Windows-1252 erkannt.
   Sinnvoll: Lebenslauf, Anschreiben, Stellenanzeige, eigene Notizen mit vorbereiteten Antworten.
   Die Dokumente bleiben gespeichert, bis Sie sie mit ✕ entfernen.
2. **Aufnahme starten** (oben rechts): Audioquellen wählen.
   * **Gegenüber** = der **Monitor** der Ausgabe, über die Teams spielt (z. B. „Monitor of … Speaker“
     oder des Headsets). Damit hört der Assistent, was die anderen sagen.
   * **Ich** = Ihr Mikrofon (optional). Die Auswahl wird gemerkt.
3. Während des Gesprächs:
   * **Rechts oben – Live-Transkript:** was gesagt wird, je Sprecher; Fragen sind farbig hinterlegt;
     „spricht…“ zeigt den Satz, während er noch gesprochen wird.
   * **Rechts Mitte – Themen & Fragen:** die Schlüsselbegriffe der letzten 90 Sekunden (größer =
     wichtiger) und die letzten Fragen.
   * **Rechts unten – Antwortbausteine:** die passenden Textstellen zur letzten Frage, nach
     Relevanz (0–100) sortiert. Ein Klick springt zur Stelle. Oben im Feld können Sie auch selbst
     suchen.
   * **Mitte – Vorschau:** das Dokument mit den markierten Stellen (kräftig = relevant, verblasst =
     ältere Frage; orange umrandet = bester Treffer der letzten Frage). Mit „dem Gespräch folgen“
     springt die Vorschau automatisch zum besten Treffer.
4. **Aufnahme beenden.** Das Transkript bleibt sichtbar, bis Sie „Leeren“ klicken oder den
   Assistenten beenden; „Export“ speichert es auf Wunsch als Textdatei.

Gesucht wird bei **Fragen** und bei **Fachbegriffen**, die auch in Ihren Dokumenten stehen –
Smalltalk („Ja, genau.“, „Guten Tag“) löst keine Suche aus.

### Einstellungen (⚙)

| Einstellung | Bedeutung |
|---|---|
| Whisper-Modell | `small` (Standard) ist auf einem Core Ultra 5 schneller als Echtzeit (~2–4 s Verzögerung). `medium` / `large-v3-turbo` erkennen genauer, sind aber langsamer als das Gespräch. |
| Zwischenergebnisse | Satz schon während des Sprechens zeigen (kostet CPU). |
| Mindest-Relevanz | Stellen darunter werden nicht gezeigt (Standard 45 %). |
| Treffer je Frage | höchstens so viele Antwortbausteine. |
| Transkript ins Log | nur zur Fehlersuche; standardmäßig aus. |
| Claude-Stichpunkte | optional: 2–3 Stichpunkte zur Antwort aus den gefundenen Stellen. **Sendet die Frage, die letzte Minute Transkript und die Stellen an Anthropic.** Nutzt den API-Schlüssel (`ANTHROPIC_API_KEY`), sonst Claude Code (`claude`-Befehl mit Ihrem Claude-Abo). Standardmäßig aus. |

Alle Einstellungen stehen in `~/.local/share/rtda/config.toml`; jede kann auch per
Umgebungsvariable gesetzt werden, z. B. `RTDA_WHISPER_MODEL=medium`, `RTDA_PORT=8800`.

## Datenschutz

* **Kein Audio auf der Platte:** der Ton geht von PipeWire direkt in den Arbeitsspeicher und wird
  nach der Erkennung verworfen.
* **Transkript nur im Arbeitsspeicher**, Export nur auf Knopfdruck; das Logfile enthält keine
  Gesprächsinhalte (außer Sie schalten es ein).
* Der Server hört nur auf **127.0.0.1** – andere Rechner im Netz erreichen ihn nicht. Anfragen, die
  eine fremde Webseite über Ihren Browser schickt, werden abgewiesen (nur `localhost` darf).
* Spracherkennung und Suche laufen **lokal**; Claude ist aus, bis Sie es einschalten.
* Gespeichert werden nur Ihre importierten Dokumente (mit Suchindex und Seitenbildern) in
  `~/.local/share/rtda/documents/` – „Entfernen“ löscht sie vollständig.
* Bitte beachten Sie, dass das Mitschreiben eines Gesprächs die Zustimmung der Beteiligten
  erfordern kann.

## Fehlerbehebung

| Problem | Lösung |
|---|---|
| Pegel „Gegenüber“ bleibt leer | Teams spielt über eine andere Ausgabe (z. B. Headset): deren **Monitor** wählen. Lautstärke in Teams nicht auf 0. |
| „Audio nicht verfügbar“ | `pactl info` muss laufen: `sudo dnf install pipewire-pulseaudio`. |
| Transkript kommt verzögert | In den Einstellungen `small` wählen, Zwischenergebnisse abschalten; die Warteschlange steht in der Statusleiste. |
| Falsche Wörter bei Fachbegriffen | Die Begriffe in einem importierten Dokument erwähnen – sie werden der Spracherkennung als Hinweis gegeben. |
| Keine Treffer | Mindest-Relevanz senken; prüfen, ob das Dokument Text enthält (gescannte PDFs brauchen erst eine Texterkennung). |
| Start schlägt fehl | Log ansehen: `~/.local/share/rtda/logs/rtda.log`. |

## Tests

```bash
.venv/bin/python -m pytest            # alle (laden beim ersten Mal die Modelle)
.venv/bin/python -m pytest -m "not slow"   # ohne Modelle, in Sekunden
```

Der Integrationstest erzeugt deutsche Sprache mit `espeak-ng`, spielt sie als Audiodatei ein und
prüft den ganzen Weg bis zur markierten Stelle über den WebSocket – und dass dabei keine
Audiodatei geschrieben wird.

## Entwicklung

* Backend: `.venv/bin/python -m rtda` (Port 8765)
* Frontend mit Hot Reload: `cd frontend && npm run dev` → http://localhost:3000 (leitet `/api` und
  `/ws` an das Backend weiter)

Architektur und Entscheidungen: [docs/ARCHITEKTUR.md](docs/ARCHITEKTUR.md).

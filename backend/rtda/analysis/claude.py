"""Optional: answer building blocks from Claude for a question of the conversation (off by default).

Sends the question, the last minute of the transcript and the passages found to Claude and gets
2-3 short points for the answer, based only on those passages. Two ways, tried in this order:

1. the Claude API with ``ANTHROPIC_API_KEY`` (billed to that API account),
2. Claude Code (``claude -p``) with the user's own Claude login (their subscription).

Privacy: this sends conversation text to Anthropic, so it only runs when switched on in the settings.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

log = logging.getLogger(__name__)

SYSTEM = """\
Du hilfst einer Person live in einem Gespräch (z. B. Bewerbungsgespräch). Du bekommst die zuletzt gestellte \
Frage, den Gesprächsverlauf der letzten Minute und passende Textstellen aus ihren eigenen Unterlagen. \
Gib 2 bis 3 kurze Stichpunkte (je höchstens 15 Wörter) auf Deutsch, die sie in ihrer Antwort nennen kann. \
Verwende nur Fakten aus den Textstellen; erfinde nichts. Wenn die Textstellen nicht passen, schreibe nur: \
"Keine passende Stelle in den Unterlagen." Antworte nur mit den Stichpunkten, jeder in einer Zeile mit "- "."""


class ClaudeUnavailable(RuntimeError):
    pass


def _prompt(question: str, context: str, passages: list[str]) -> str:
    found = "\n".join(f"<stelle>{text}</stelle>" for text in passages[:5])
    return f"<frage>{question}</frage>\n<verlauf>{context}</verlauf>\n<unterlagen>\n{found}\n</unterlagen>"


def _points(text: str) -> list[str]:
    points = [line.strip().lstrip("-•* ").strip() for line in text.splitlines() if line.strip()]
    return [point for point in points if point][:3]


def claude_code_path() -> str | None:
    """The ``claude`` command: on the PATH (also ``claude.cmd`` / ``claude.exe`` on Windows), else where
    its installers put it (a launcher may start the app without these folders on the PATH)."""
    found = shutil.which("claude")
    if found:
        return found
    home = Path.home()
    candidates = [home / ".local" / "bin" / "claude", home / ".claude" / "local" / "claude",
                  home / ".local" / "bin" / "claude.exe", home / ".claude" / "local" / "claude.exe"]
    if os.environ.get("APPDATA"):
        candidates.append(Path(os.environ["APPDATA"]) / "npm" / "claude.cmd")
    return next((str(path) for path in candidates if path.is_file()), None)


def answer_points(question: str, context: str, passages: list[str], model: str = "claude-opus-5-5",
                  timeout: int = 90) -> tuple[list[str], str]:
    """(points, "Claude API" / "Claude Code"); raises ClaudeUnavailable when neither works."""
    prompt = _prompt(question, context, passages)
    problems = []
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            import anthropic

            client = anthropic.Anthropic()
            response = client.messages.create(model=model, max_tokens=2000, system=SYSTEM,
                                              output_config={"effort": "low"},
                                              messages=[{"role": "user", "content": prompt}])
            if response.stop_reason == "refusal":
                raise ClaudeUnavailable("Claude declined")
            return _points("\n".join(b.text for b in response.content if b.type == "text")), "Claude API"
        except ImportError:
            problems.append("anthropic package not installed")
        except Exception as error:  # noqa: BLE001 - no credit, network ...: try Claude Code
            problems.append(f"API: {error}")
    claude = claude_code_path()
    if claude:
        environment = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
        with tempfile.TemporaryDirectory(prefix="rtda-claude-") as folder:
            # The instructions go in a file: on Windows "claude" is a .cmd script, and cmd.exe cuts an
            # argument with line breaks.
            system_file = Path(folder) / "system.txt"
            system_file.write_text(SYSTEM, encoding="utf-8")
            try:
                done = subprocess.run(
                    [claude, "-p", "--model", model, "--effort", "low", "--tools", "", "--system-prompt-file",
                     str(system_file), "--output-format", "json", "--no-session-persistence", "--strict-mcp-config",
                     "--disable-slash-commands"], input=prompt, capture_output=True, text=True, encoding="utf-8",
                    errors="replace", cwd=folder, env=environment, timeout=timeout)
            except (OSError, subprocess.TimeoutExpired) as error:
                raise ClaudeUnavailable(f"Claude Code: {error}") from error
        try:
            answer = json.loads(done.stdout)
        except ValueError:
            answer = {}
        if done.returncode == 0 and not answer.get("is_error") and answer.get("result"):
            return _points(str(answer["result"])), "Claude Code"
        problems.append(f"Claude Code: {str(answer.get('result') or done.stderr)[-200:]}")
    raise ClaudeUnavailable("; ".join(problems) or "no Claude API key and no Claude Code")

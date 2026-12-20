"""The ``Transcriber`` port on Whisper, on this computer (package ``faster-whisper``). No sound
leaves the computer.

The result has the shape of an Amazon Transcribe result, so everything after it is the same code:
words with their own times and confidence, and punctuation as items of its own.

- The language is always given as Hindi. Left to itself, Whisper takes spoken Hindi for Urdu now
  and then and writes it in another script. English words inside Hindi come out in Devanagari.
- Silence and kitchen noise are cut out first (``vad_filter``), and each piece is heard without the
  text before it. Both keep Whisper from inventing or repeating sentences.
- It gets no list of cooking words. With one (``hotwords``) it spelled better in a trial, but it
  also wrote "oil" where nothing was said, and a recipe may hold only what was said. Spelling is
  corrected afterwards (speech/normalize_llm.py); a larger WHISPER_MODEL helps as well.
- The model is loaded for one job and let go after it, because the vision model needs the memory.
"""

from __future__ import annotations

import importlib.util
import re
import tempfile
import threading
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Protocol

from backend.app.pipeline.agents.ollama import missing_package
from backend.app.pipeline.config import WHISPER_BEAM
from backend.app.pipeline.speech.transcribe import PollStatus, job_name

LANGUAGE = "hi"
_WORD = re.compile(r"^(?P<word>.*?)(?P<mark>[।.,?!;:…]*)$", re.DOTALL)
_OPENING = " \t\n\"'“”‘’([{-–—।.,?!;:…"
_CLOSING = " \t\n\"'“”‘’)]}-–—"


class FileStore(Protocol):
    """The part of the ``ObjectStore`` port (INTEGRATION_CONTRACT §8.1) used here."""

    def download(self, key: str, path: Path) -> None: ...


Hear = Callable[[Path], Iterable[Any]]  # an audio file → faster-whisper's words


def whisper(model: str) -> Hear:
    """``model`` is a size (``small``, ``medium``, ``large-v3-turbo``) or a folder."""
    if importlib.util.find_spec("faster_whisper") is None:
        raise missing_package("faster-whisper")

    def hear(audio: Path) -> list[Any]:
        from faster_whisper import (  # type: ignore[import-untyped,import-not-found,unused-ignore]
            WhisperModel,
        )

        segments, _ = WhisperModel(model, device="cpu", compute_type="int8").transcribe(
            str(audio),
            language=LANGUAGE,
            beam_size=WHISPER_BEAM,
            word_timestamps=True,
            vad_filter=True,
            condition_on_previous_text=False,
        )
        return [word for segment in segments for word in segment.words or []]

    return hear


def as_transcribe_result(words: Iterable[Any]) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for w in words:
        found = _WORD.match(str(w.word).strip().lstrip(_OPENING).rstrip(_CLOSING))
        text = found["word"].rstrip(_CLOSING) if found else ""
        if not text:
            continue
        start = max(0.0, float(w.start))
        items.append(
            {
                "type": "pronunciation",
                "start_time": f"{start:.3f}",
                "end_time": f"{max(start, float(w.end)):.3f}",
                "language_code": "hi-IN",
                "alternatives": [
                    {
                        "content": text,
                        "confidence": f"{min(1.0, max(0.0, float(w.probability))):.3f}",
                    }
                ],
            }
        )
        if found and found["mark"]:
            items.append({"type": "punctuation", "alternatives": [{"content": found["mark"]}]})
    return {"results": {"language_code": "hi-IN", "items": items}}


class _Run:
    def __init__(self) -> None:
        self.result: dict[str, Any] | None = None
        self.failed: str | None = None


class WhisperTranscriber:
    """One per worker. ``start`` hears the audio in a thread, so the stage can notice in the
    meantime that the job was cancelled or that its time is up. Starting a job that is still being
    heard joins it, like Amazon Transcribe does."""

    def __init__(self, store: FileStore, hear: Hear) -> None:
        self._store, self._hear = store, hear
        self._lock = threading.Lock()
        self._one_at_a_time = threading.Lock()
        self._runs: dict[str, _Run] = {}

    def start(self, job_id: str, media_key: str, language_hint: str) -> str:
        if language_hint not in ("hi-en", "hi"):
            raise ValueError(f"language_hint must be 'hi-en' or 'hi', not {language_hint!r}")
        name = job_name(job_id, 1)
        with self._lock:
            known = self._runs.get(name)
            if known is not None and known.failed is None:
                return name
            run = self._runs[name] = _Run()
        threading.Thread(target=self._work, args=(run, media_key), daemon=True).start()
        return name

    def _work(self, run: _Run, media_key: str) -> None:
        try:
            with self._one_at_a_time, tempfile.TemporaryDirectory() as folder:
                audio = Path(folder) / "audio.flac"
                self._store.download(media_key, audio)
                run.result = as_transcribe_result(self._hear(audio))
        except Exception as exc:  # the stage reports it as a failed transcription
            run.failed = type(exc).__name__

    def poll(self, transcription_job_name: str) -> PollStatus:
        run = self._runs[transcription_job_name]
        if run.failed is not None:
            return "FAILED"
        return "IN_PROGRESS" if run.result is None else "COMPLETED"

    def failure_reason(self, transcription_job_name: str) -> str | None:
        return self._runs[transcription_job_name].failed

    def fetch(self, transcription_job_name: str) -> dict[str, Any]:
        with self._lock:
            result = self._runs.pop(transcription_job_name).result
        if result is None:
            raise RuntimeError("fetch before the transcription was complete")
        return result

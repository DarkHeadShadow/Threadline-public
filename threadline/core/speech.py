"""Speech in voice messages written out (speech-to-text), so what was said becomes searchable.

The engine is Whisper through the faster-whisper package (CTranslate2 on the processor, no graphics card needed). It
decodes the recordings itself (WhatsApp's Opus/OGG, AAC, MP3, WAV, the sound of an MP4), so nothing else has to be
installed. The model is not part of the program: it is a folder under the user's data folder (models/<name>/), put there
once by the Download button (the only time Threadline goes to the internet, and only to Hugging Face for the model) or
copied there by hand on a machine that must stay offline. Transcription itself never leaves the machine.

Each stored audio file is transcribed once (by its SHA-256); the transcript is kept in audio_text with the engine, the
model, the language and the timestamped segments, and is searchable through audio_text_fts. It is derived data, a lead
and not evidence: the recogniser mishears words and names and, on noise or silence, can write a sentence nobody said, so
a hit is a recording to listen to, and the recording is what counts.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from .media import media_kind
from .ocr import REVIEW_KEEP

# The models offered for download: name → (Hugging Face repository, size in MB, note).
MODELS: dict[str, tuple[str, int, str]] = {
    "large-v3-turbo": ("mobiuslabsgmbh/faster-whisper-large-v3-turbo", 1620, "ajánlott: jó magyar felismerés, közepes sebesség"),
    "medium": ("Systran/faster-whisper-medium", 1530, "lassabb, magyarul gyengébb a turbónál"),
    "small": ("Systran/faster-whisper-small", 490, "gyors, de magyarul sokat téveszt"),
}
MODEL_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.*", "preprocessor_config.json")
LANGUAGES = ["hu", "auto", "en", "de", "ro", "sk", "uk", "ru", "sr", "hr"]
MIN_SIZE = 1024                 # smaller "recordings" are broken or empty


@dataclass
class Engine:
    key: str                    # 'whisper'
    name: str
    version: str
    models: list[dict]          # installed: [{"name", "size_mb", "path"}]
    languages: list[str]
    default_language: str
    note: str = ""


@dataclass
class Transcript:
    sha256: str
    text: str = ""
    segments: list[dict] = field(default_factory=list)   # [{"start": ms, "end": ms, "text": "…"}]
    detected_language: str = ""
    duration_ms: int | None = None
    error: str = ""


# ---- models -------------------------------------------------------------------------------------------------------

def models_dir() -> Path:
    from ..paths import data_dir
    return data_dir() / "models"


def _is_model(folder: Path) -> bool:
    return folder.is_dir() and (folder / "model.bin").exists() and (folder / "config.json").exists() and (folder / "tokenizer.json").exists()


def _folder_mb(folder: Path) -> int:
    return round(sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) / 1e6) if folder.exists() else 0


def installed_models() -> list[dict]:
    """The usable model folders, the recommended one first."""
    base = models_dir()
    if not base.is_dir():
        return []
    found = [{"name": f.name, "size_mb": _folder_mb(f), "path": str(f)} for f in base.iterdir() if _is_model(f)]
    order = list(MODELS)
    return sorted(found, key=lambda m: (order.index(m["name"]) if m["name"] in order else len(order), m["name"]))


def _package_version() -> str | None:
    try:
        import faster_whisper
    except ImportError:
        return None
    return f"faster-whisper {getattr(faster_whisper, '__version__', '')}".strip()


def whisper_engine() -> Engine | None:
    """The engine when the package is present (with or without a model: the page then offers the download)."""
    version = _package_version()
    if version is None:
        return None
    models = installed_models()
    note = "" if models else "Még nincs letöltött beszédfelismerő modell: töltsd le alább (egyszeri, kb. 1,6 GB), utána internet nélkül működik."
    return Engine("whisper", "Whisper (faster-whisper)", version, models, LANGUAGES, "hu", note)


@dataclass
class Download:
    model: str
    size_mb: int
    done_mb: int = 0
    status: str = "running"             # running | done | error
    error: str = ""
    started_at: int = field(default_factory=lambda: int(time.time() * 1000))
    finished_at: int | None = None


def fetch_model(repository: str, folder: Path) -> None:
    """The model's files from Hugging Face (a stopped download continues where it was left)."""
    from huggingface_hub import constants, snapshot_download
    from huggingface_hub.utils import disable_progress_bars
    # Plain HTTP instead of the Xet protocol: that one assembles the file elsewhere and writes it at the end, so the page's
    # progress (the size of the folder) would stand still until then. Same speed (measured: 490 MB in 44 s either way).
    constants.HF_HUB_DISABLE_XET = True
    disable_progress_bars()                     # console bars: there is no console, they would only fill the log
    snapshot_download(repository, local_dir=str(folder), allow_patterns=list(MODEL_FILES))


def download_model(name: str, job: Download, fetch: Callable[[str, Path], None] | None = None) -> Download:
    """Downloads a model from Hugging Face into models/<name>.part, renamed to models/<name> only when complete (a broken
    download never shows up as a model). `job.done_mb` follows the folder as it fills."""
    repo = MODELS[name][0]
    base = models_dir()
    target, part = base / name, base / f"{name}.part"
    part.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()

    def watch() -> None:
        while not stop.wait(0.5):
            job.done_mb = _folder_mb(part)

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        (fetch or fetch_model)(repo, part)
        if not _is_model(part):
            raise RuntimeError("A letöltött mappából hiányzik a modell egy része.")
        shutil.rmtree(part / ".cache", ignore_errors=True)
        if target.exists():
            shutil.rmtree(target)
        part.rename(target)
        job.status = "done"
    except Exception as error:  # noqa: BLE001 - shown to the user; the partial folder stays for a retry to continue
        job.status = "error"
        job.error = str(error)[:300]
    finally:
        stop.set()
        job.done_mb = _folder_mb(target if job.status == "done" else part)
        job.finished_at = int(time.time() * 1000)
    return job


# ---- transcribing ---------------------------------------------------------------------------------------------------

Transcriber = Callable[[str, Path, str, threading.Event], Transcript]


def load_whisper(model_path: str, threads: int | None = None) -> Transcriber:
    """Loads the model once (a few seconds) and returns the function that transcribes one file with it."""
    from faster_whisper import WhisperModel
    threads = threads or max(1, (os.cpu_count() or 2) // 2)
    model = WhisperModel(model_path, device="cpu", compute_type="int8", cpu_threads=threads, local_files_only=True)

    def transcribe(sha: str, path: Path, language: str, stop: threading.Event) -> Transcript:
        try:
            audio = decode_audio(path)
            if audio.size == 0:
                return Transcript(sha, duration_ms=0)
            segments, info = model.transcribe(
                audio, language=None if language == "auto" else language, beam_size=5,
                vad_filter=True,                       # leaves out silence: less made-up text, less work
                condition_on_previous_text=False)      # one misheard sentence does not drag the next ones along
            parts = []
            for s in segments:                         # the work happens while iterating
                if stop.is_set():
                    return Transcript(sha, error="megállítva")
                text = s.text.strip()
                if text:
                    parts.append({"start": round(s.start * 1000), "end": round(s.end * 1000), "text": text})
        except Exception as error:  # noqa: BLE001 - recorded with the file
            return Transcript(sha, error=_error_text(error))
        return Transcript(sha, " ".join(p["text"] for p in parts), parts, info.language or "", round((info.duration or 0) * 1000))

    return transcribe


SAMPLE_RATE = 16000


def decode_audio(path: Path):
    """The first sound track of the file as 16 kHz mono float32 samples (what Whisper takes). Done here and not by
    faster-whisper's own decoder, which passes an option newer PyAV versions no longer accept."""
    import av
    import numpy as np
    chunks = []
    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
    with av.open(str(path), mode="r") as container:
        if not container.streams.audio:
            raise ValueError("a fájlban nincs hangsáv")
        for frame in _valid_frames(container.decode(audio=0)):
            frame.pts = None                                      # broken timestamps in phone recordings are common
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):                      # flush
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def _valid_frames(frames):
    """Skips the frames the decoder rejects (a damaged spot in a recording should not lose the rest of it)."""
    import av
    while True:
        try:
            yield next(frames)
        except StopIteration:
            return
        except av.error.InvalidDataError:
            continue


def _error_text(error: Exception) -> str:
    text = str(error).strip() or type(error).__name__
    if "Invalid data found" in text or "InvalidDataError" in type(error).__name__:
        return "sérült vagy nem hangfájl"
    return text[:300]


# ---- what to transcribe, storing --------------------------------------------------------------------------------------

def recordings(db: sqlite3.Connection, *, include_video: bool = False) -> list[str]:
    """The distinct stored audio files (sha256) – with `include_video` the videos too –, in the order they first appear."""
    out, seen = [], set()
    kinds = {"audio", "video"} if include_video else {"audio"}
    for sha, name, mime, size in db.execute(
            "SELECT blob_sha256, name, mime, size FROM attachment WHERE blob_sha256 IS NOT NULL ORDER BY id"):
        if sha in seen:
            continue
        seen.add(sha)
        if media_kind(mime or "", name or "", True) not in kinds or (size is not None and size < MIN_SIZE):
            continue
        out.append(sha)
    return out


def to_transcribe(db: sqlite3.Connection, *, include_video: bool = False, redo: bool = False, retry_errors: bool = True) -> list[str]:
    shas = recordings(db, include_video=include_video)
    if redo:
        return shas
    done = {sha for sha, error in db.execute("SELECT blob_sha256, error FROM audio_text") if not (retry_errors and error)}
    return [s for s in shas if s not in done]


def store(db: sqlite3.Connection, engine: Engine, model: str, language: str, transcripts: Iterable[Transcript]) -> int:
    now = int(time.time() * 1000)
    rows = [(t.sha256, engine.key, engine.version, model, language, t.detected_language, t.duration_ms, t.text, t.text,
             json.dumps(t.segments, ensure_ascii=False), t.error, now) for t in transcripts]
    db.executemany(
        """INSERT INTO audio_text(blob_sha256, engine, engine_version, model, language, detected_language, duration_ms, text,
                                  machine_text, segments, error, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(blob_sha256) DO UPDATE SET engine = excluded.engine, engine_version = excluded.engine_version,
               model = excluded.model, language = excluded.language, detected_language = excluded.detected_language,
               duration_ms = excluded.duration_ms, segments = excluded.segments, error = excluded.error,
               created_at = excluded.created_at, """ + REVIEW_KEEP, rows)
    db.commit()
    return len(rows)


def status(db: sqlite3.Connection, *, include_video: bool = False) -> dict:
    shas = recordings(db, include_video=include_video)
    known = {sha: (text, error, ms) for sha, text, error, ms in db.execute("SELECT blob_sha256, text, error, duration_ms FROM audio_text")}
    done = [known[s] for s in shas if s in known]
    return {
        "recordings": len(shas),
        "transcribed": sum(1 for t, e, _ in done if not e),
        "with_text": sum(1 for t, e, _ in done if t and not e),
        "errors": sum(1 for t, e, _ in done if e),
        "pending": sum(1 for s in shas if s not in known),
        "seconds": round(sum(ms or 0 for t, e, ms in done if not e) / 1000),
        "engines_used": [dict(r) for r in db.execute(
            "SELECT engine, engine_version, model, language, COUNT(*) AS recordings, MAX(created_at) AS last FROM audio_text "
            "GROUP BY engine, engine_version, model, language ORDER BY last DESC")],
    }


@dataclass
class SpeechJob:
    engine: str
    model: str
    language: str
    total: int
    done: int = 0
    with_text: int = 0
    errors: int = 0
    seconds: float = 0.0                # length of the audio transcribed so far
    status: str = "loading"             # loading (the model) | running | done | stopped | error
    error: str = ""
    started_at: int = field(default_factory=lambda: int(time.time() * 1000))
    finished_at: int | None = None
    stop: threading.Event = field(default_factory=threading.Event, repr=False)


def run(db: sqlite3.Connection, blobs, engine: Engine, model: dict, language: str, shas: list[str], job: SpeechJob,
        loader: Callable[[str], Transcriber] | None = None) -> SpeechJob:
    """Transcribes `shas` one by one, storing each as it is done; a stop takes effect within the file being transcribed
    (that one is left for the next run)."""
    try:
        transcribe = (loader or load_whisper)(model["path"])
        job.status = "running"
        for sha in shas:
            if job.stop.is_set():
                break
            path = blobs.path_for(sha)
            result = transcribe(sha, path, language, job.stop) if path.exists() else Transcript(sha, error="a fájl hiányzik a tárolóból")
            if job.stop.is_set():
                break
            store(db, engine, model["name"], language, [result])
            job.done += 1
            job.with_text += 1 if result.text and not result.error else 0
            job.errors += 1 if result.error else 0
            job.seconds += (result.duration_ms or 0) / 1000
        job.status = "stopped" if job.stop.is_set() else "done"
    except Exception as error:  # noqa: BLE001 - reported to the user, the stored transcripts stay
        job.status = "error"
        job.error = str(error)[:300]
    job.finished_at = int(time.time() * 1000)
    return job

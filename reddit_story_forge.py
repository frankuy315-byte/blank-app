"""Core pipeline: Ollama stories, gTTS voice, Whisper captions, FFmpeg video."""

from __future__ import annotations

import json
import random
import re
import shutil
import subprocess
import textwrap
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

# ---------------------------------------------------------------------------
# Paths & constants
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = PROJECT_ROOT / "output"
BACKGROUNDS_DIR = PROJECT_ROOT / "backgrounds"

OLLAMA_URL = "http://127.0.0.1:11434"
OLLAMA_MODEL = "llama3.2"

GENRES: dict[str, str] = {
    "AITA": "Am I The Asshole — moral dilemma, Reddit verdict bait, first-person confession.",
    "TIFU": "Today I Fucked Up — embarrassing mishap with escalating consequences.",
    "Relationship Drama": "Cheating, breakups, in-laws, trust issues — emotional and messy.",
    "Horror": "Creepy, unsettling true-story vibe — slow dread, plausible twist ending.",
    "ProRevenge": "Patient, satisfying revenge — the narrator wins cleverly.",
}

MIN_WORDS = 300
MAX_WORDS = 3000
CHUNK_TARGET_WORDS = 450

ProgressCallback = Callable[[str, float], None]


@dataclass
class StoryResult:
    story_id: str
    genre: str
    prompt: str
    title: str
    body: str
    word_count: int
    paths: dict[str, Path] = field(default_factory=dict)


@dataclass
class MediaResult:
    story_id: str
    audio_path: Path
    srt_path: Path
    video_path: Path


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------


def _noop_progress(_msg: str, _pct: float) -> None:
    pass


def ensure_dirs() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    BACKGROUNDS_DIR.mkdir(parents=True, exist_ok=True)


def story_workspace(story_id: str) -> Path:
    path = OUTPUT_DIR / story_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def count_words(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text))


def _slug(text: str, max_len: int = 48) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return slug[:max_len] or "story"


def new_story_id(title: str = "") -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    suffix = uuid.uuid4().hex[:6]
    if title:
        return f"{stamp}_{_slug(title)}_{suffix}"
    return f"{stamp}_{suffix}"


# ---------------------------------------------------------------------------
# FFmpeg discovery (Windows-friendly)
# ---------------------------------------------------------------------------


def find_ffmpeg() -> Optional[str]:
    found = shutil.which("ffmpeg")
    if found:
        return found
    # Common winget / manual install locations on Windows
    candidates = [
        Path(r"C:\ffmpeg\bin\ffmpeg.exe"),
        Path(r"C:\Program Files\ffmpeg\bin\ffmpeg.exe"),
        Path.home() / "scoop" / "shims" / "ffmpeg.exe",
        Path(os_environ_localappdata()) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe",
    ]
    for p in candidates:
        if p.is_file():
            return str(p)
    return None


def os_environ_localappdata() -> str:
    import os

    return os.environ.get("LOCALAPPDATA", "")


def verify_ffmpeg() -> str:
    exe = find_ffmpeg()
    if not exe:
        raise RuntimeError(
            "ffmpeg not found. Run .\\install-ffmpeg.ps1 or add ffmpeg to PATH."
        )
    try:
        subprocess.run(
            [exe, "-version"],
            capture_output=True,
            check=True,
            text=True,
            timeout=30,
        )
    except (subprocess.CalledProcessError, OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"ffmpeg found at {exe} but failed verification: {exc}") from exc
    return exe


def run_ffmpeg(args: list[str], cwd: Optional[Path] = None) -> None:
    """Run ffmpeg; on Windows subtitle-filter failures, retry with shell fallback."""
    ffmpeg = verify_ffmpeg()
    base = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
    cmd = base + args
    try:
        subprocess.run(cmd, check=True, cwd=cwd, capture_output=True, text=True)
        return
    except subprocess.CalledProcessError as first_err:
        stderr = (first_err.stderr or "") + (first_err.stdout or "")
        # Windows often chokes on absolute paths inside subtitles= filter
        if "subtitles=" not in " ".join(args):
            raise RuntimeError(f"FFmpeg failed:\n{stderr}") from first_err
        if not _is_windows():
            raise RuntimeError(f"FFmpeg failed:\n{stderr}") from first_err
        # Subprocess shell fallback with forward-slash relative paths
        shell_cmd = _build_shell_ffmpeg_command(ffmpeg, args, cwd)
        try:
            subprocess.run(shell_cmd, check=True, cwd=cwd, shell=True, capture_output=True, text=True)
        except subprocess.CalledProcessError as second_err:
            err = (second_err.stderr or "") + (second_err.stdout or "")
            raise RuntimeError(
                f"FFmpeg failed (direct and shell fallback):\n{stderr}\n---\n{err}"
            ) from second_err


def _is_windows() -> bool:
    import sys

    return sys.platform == "win32"


def _build_shell_ffmpeg_command(ffmpeg: str, args: list[str], cwd: Optional[Path]) -> str:
    fixed: list[str] = []
    for arg in args:
        if arg.startswith("subtitles="):
            raw = arg.split("=", 1)[1]
            p = Path(raw)
            if not p.is_absolute() and cwd:
                p = (cwd / p).resolve()
            rel = p
            if cwd:
                try:
                    rel = p.relative_to(cwd.resolve())
                except ValueError:
                    rel = p
            sub_path = str(rel).replace("\\", "/")
            fixed.append(f"subtitles={sub_path}")
        else:
            fixed.append(arg)
    quoted = " ".join(_quote_for_cmd(a) for a in [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *fixed])
    return quoted


def _quote_for_cmd(arg: str) -> str:
    if re.search(r'[\s;"\'()]', arg):
        return f'"{arg}"'
    return arg


# ---------------------------------------------------------------------------
# Ollama story generation (chunked continuation)
# ---------------------------------------------------------------------------


def ollama_available() -> bool:
    try:
        req = urllib.request.Request(f"{OLLAMA_URL}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=3) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def _ollama_generate(prompt: str, system: str = "", temperature: float = 0.85) -> str:
    payload: dict[str, Any] = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": temperature, "num_predict": 900},
    }
    if system:
        payload["system"] = system
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/generate",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Cannot reach Ollama at {OLLAMA_URL}. Start it and run: ollama pull {OLLAMA_MODEL}"
        ) from exc
    return (body.get("response") or "").strip()


def _parse_title_and_body(raw: str) -> tuple[str, str]:
    text = raw.strip()
    title = "Untitled Reddit Story"
    body = text

    title_match = re.search(r"(?im)^title:\s*(.+)$", text)
    if title_match:
        title = title_match.group(1).strip().strip('"').strip("'")
        body = text[title_match.end() :].strip()
    else:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if lines and len(lines[0]) < 120 and not lines[0].endswith("."):
            title = lines[0].lstrip("#").strip()
            body = "\n".join(lines[1:]).strip()

    body = re.sub(r"(?im)^body:\s*", "", body).strip()
    return title, body


def _genre_system(genre: str) -> str:
    blurb = GENRES.get(genre, genre)
    return textwrap.dedent(
        f"""\
        You write viral long-form Reddit posts in the "{genre}" style.
        Tone: {blurb}
        Rules:
        - First person, conversational Reddit voice.
        - Paragraph breaks, no bullet lists unless natural.
        - No meta commentary about being an AI.
        - Output format:
          TITLE: <catchy title>
          Then the story body paragraphs.
        """
    )


def generate_story(
    genre: str,
    user_prompt: str,
    target_words: int = 800,
    progress: ProgressCallback = _noop_progress,
) -> StoryResult:
    ensure_dirs()
    target_words = max(MIN_WORDS, min(MAX_WORDS, target_words))
    genre = genre if genre in GENRES else "AITA"
    system = _genre_system(genre)

    progress("Starting story with Ollama…", 0.05)
    opener = textwrap.dedent(
        f"""\
        Genre: {genre}
        User idea: {user_prompt or "surprise me with a compelling original scenario"}

        Write the opening section (~{CHUNK_TARGET_WORDS} words). Hook the reader fast.
        End mid-flow so the story can continue naturally.
        """
    )
    raw = _ollama_generate(opener, system=system)
    title, body = _parse_title_and_body(raw)
    story_id = new_story_id(title)

    words = count_words(body)
    chunk_num = 1
    progress(f"Opening section ~{words} words", 0.15)

    while words < target_words:
        remaining = target_words - words
        chunk_goal = min(CHUNK_TARGET_WORDS, remaining)
        if remaining <= 80:
            break
        chunk_num += 1
        pct = 0.15 + 0.45 * min(1.0, words / target_words)
        progress(f"Continuing chunk {chunk_num}… ({words}/{target_words} words)", pct)

        tail = "\n".join(body.splitlines()[-8:])
        continuation_prompt = textwrap.dedent(
            f"""\
            Continue this {genre} Reddit story seamlessly.
            Title: {title}
            Target: add ~{chunk_goal} more words (total story cap {target_words}).
            Do NOT repeat the title. Do NOT restart the story.

            Story so far (ending):
            ...
            {tail}

            Continue with the next paragraphs only.
            """
        )
        more = _ollama_generate(continuation_prompt, system=system, temperature=0.8)
        _, more_body = _parse_title_and_body(more)
        if not more_body:
            break
        body = f"{body.rstrip()}\n\n{more_body.lstrip()}"
        words = count_words(body)
        if words >= MAX_WORDS:
            break

    if words > MAX_WORDS:
        body = _trim_to_word_count(body, MAX_WORDS)

    ws = story_workspace(story_id)
    meta = {
        "story_id": story_id,
        "genre": genre,
        "prompt": user_prompt,
        "title": title,
        "word_count": count_words(body),
    }
    (ws / "story.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    (ws / "story.txt").write_text(f"{title}\n\n{body}", encoding="utf-8")

    progress("Story complete", 0.6)
    return StoryResult(
        story_id=story_id,
        genre=genre,
        prompt=user_prompt,
        title=title,
        body=body,
        word_count=count_words(body),
        paths={"workspace": ws, "text": ws / "story.txt"},
    )


def _trim_to_word_count(text: str, limit: int) -> str:
    words = re.findall(r"\S+", text)
    if len(words) <= limit:
        return text
    trimmed = " ".join(words[:limit])
    return trimmed.rstrip() + "…"


# ---------------------------------------------------------------------------
# gTTS voiceover
# ---------------------------------------------------------------------------


def synthesize_voice(
    story: StoryResult,
    lang: str = "en",
    progress: ProgressCallback = _noop_progress,
) -> Path:
    from gtts import gTTS

    progress("Generating voiceover (gTTS)…", 0.65)
    ws = story_workspace(story.story_id)
    narration = f"{story.title}. {story.body}"
    audio_path = ws / "voiceover.mp3"
    tts = gTTS(text=narration, lang=lang, slow=False)
    tts.save(str(audio_path))
    progress("Voiceover saved", 0.72)
    return audio_path


# ---------------------------------------------------------------------------
# faster-whisper captions
# ---------------------------------------------------------------------------


def transcribe_captions(
    audio_path: Path,
    story_id: str,
    model_size: str = "base",
    progress: ProgressCallback = _noop_progress,
) -> Path:
    from faster_whisper import WhisperModel

    progress("Transcribing captions (faster-whisper)…", 0.75)
    ws = story_workspace(story_id)
    srt_path = ws / "captions.srt"

    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(str(audio_path), beam_size=5, word_timestamps=False)

    lines: list[str] = []
    idx = 1
    for seg in segments:
        text = (seg.text or "").strip()
        if not text:
            continue
        lines.append(str(idx))
        lines.append(f"{_srt_time(seg.start)} --> {_srt_time(seg.end)}")
        lines.append(text)
        lines.append("")
        idx += 1

    srt_path.write_text("\n".join(lines), encoding="utf-8")
    progress("Captions saved", 0.82)
    return srt_path


def _srt_time(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


# ---------------------------------------------------------------------------
# Background video + FFmpeg compose
# ---------------------------------------------------------------------------


def list_backgrounds() -> list[Path]:
    ensure_dirs()
    exts = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
    files = [p for p in BACKGROUNDS_DIR.iterdir() if p.suffix.lower() in exts and p.is_file()]
    return sorted(files)


def pick_background(preferred: Optional[str] = None) -> Path:
    choices = list_backgrounds()
    if not choices:
        raise RuntimeError(
            f"No background videos in {BACKGROUNDS_DIR}. Add at least one .mp4 loop clip."
        )
    if preferred:
        for p in choices:
            if p.name == preferred:
                return p
    return random.choice(choices)


def _audio_duration_seconds(audio_path: Path) -> float:
    ffmpeg = verify_ffmpeg()
    cmd = [
        ffmpeg,
        "-i",
        str(audio_path),
        "-f",
        "null",
        "-",
    ]
    # ffmpeg prints duration to stderr
    proc = subprocess.run(cmd, capture_output=True, text=True)
    stderr = proc.stderr or ""
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
    if not m:
        return 60.0
    h, mnt, sec = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return h * 3600 + mnt * 60 + sec


def compose_video(
    story: StoryResult,
    audio_path: Path,
    srt_path: Path,
    background: Optional[Path] = None,
    progress: ProgressCallback = _noop_progress,
) -> Path:
    progress("Composing video (FFmpeg)…", 0.85)
    ws = story_workspace(story.story_id)
    bg = background or pick_background()
    video_path = ws / "final.mp4"

    duration = _audio_duration_seconds(audio_path)
    # Use relative SRT path from workspace — critical for Windows FFmpeg subtitles filter
    rel_srt = srt_path.name
    if srt_path.parent.resolve() != ws.resolve():
        rel_srt_path = ws / srt_path.name
        shutil.copy2(srt_path, rel_srt_path)
        rel_srt = rel_srt_path.name

    # Escape path for filter — forward slashes, no drive colon issues when relative
    sub_filter = f"subtitles={rel_srt.replace(chr(92), '/')}"

    args = [
        "-stream_loop",
        "-1",
        "-i",
        str(bg.resolve()),
        "-i",
        str(audio_path.resolve()),
        "-t",
        f"{duration:.3f}",
        "-vf",
        f"scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,{sub_filter}",
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "23",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        str(video_path.name),
    ]
    run_ffmpeg(args, cwd=ws)
    progress("Video ready", 1.0)
    return video_path


def build_media(
    story: StoryResult,
    *,
    whisper_model: str = "base",
    background: Optional[Path] = None,
    progress: ProgressCallback = _noop_progress,
) -> MediaResult:
    audio = synthesize_voice(story, progress=progress)
    srt = transcribe_captions(audio, story.story_id, model_size=whisper_model, progress=progress)
    video = compose_video(story, audio, srt, background=background, progress=progress)
    return MediaResult(
        story_id=story.story_id,
        audio_path=audio,
        srt_path=srt,
        video_path=video,
    )


def load_story_from_workspace(story_id: str) -> Optional[StoryResult]:
    ws = story_workspace(story_id)
    meta_path = ws / "story.json"
    text_path = ws / "story.txt"
    if not meta_path.exists() or not text_path.exists():
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    raw = text_path.read_text(encoding="utf-8")
    parts = raw.split("\n\n", 1)
    body = parts[1] if len(parts) > 1 else raw
    return StoryResult(
        story_id=story_id,
        genre=meta.get("genre", "AITA"),
        prompt=meta.get("prompt", ""),
        title=meta.get("title", parts[0]),
        body=body,
        word_count=meta.get("word_count", count_words(body)),
        paths={"workspace": ws, "text": text_path},
    )

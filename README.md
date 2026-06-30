# Reddit Story Forge

Windows-first Streamlit app that generates long Reddit-style stories with **Ollama (llama3.2)**, narrates them with **gTTS**, captions with **faster-whisper**, and renders vertical MP4s with **FFmpeg** over looped background clips.

## Features

- **Genres:** AITA, TIFU, Relationship Drama, Horror, ProRevenge
- **Story length:** 300–3,000 words via chunked Ollama continuation
- **Pipeline:** story → voiceover (MP3) → captions (SRT) → video (MP4)
- **Session state:** story, voice, and video outputs keyed by story ID
- **Windows fixes:** relative SRT paths for FFmpeg, subprocess shell fallback, winget FFmpeg installer

## Requirements

- Windows 10/11
- Python **3.10–3.12** (project `.venv` only)
- [Ollama](https://ollama.com/) with `llama3.2` pulled
- FFmpeg (install script included)
- Background loop clips in `backgrounds/`

## Quick start (PowerShell)

```powershell
# 1. Virtual environment
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Ollama model
ollama pull llama3.2

# 3. FFmpeg (once)
.\install-ffmpeg.ps1

# 4. Add at least one .mp4 to backgrounds/

# 5. Run
.\run.ps1
```

## Project layout

| File | Purpose |
|------|---------|
| `reddit_story_forge_streamlit.py` | Streamlit UI |
| `reddit_story_forge.py` | Core generation & media pipeline |
| `env_check.py` | Blocks wrong Python / non-.venv interpreters |
| `run.ps1` | `.venv`-only launcher |
| `install-ffmpeg.ps1` | `winget install Gyan.FFmpeg.Essentials`, refresh PATH, verify |
| `backgrounds/` | Looped background videos |
| `output/` | Per-story workspace (created at runtime) |

## Usage

1. Pick a genre and optional premise.
2. Set target word count (300–3,000).
3. **Generate story** — Ollama writes in chunks until the target length is reached.
4. **Create voiceover** / **Create captions** / **Create video**, or run the **Full pipeline** button.
5. Download MP3, SRT, or MP4 from the active story panel.

Outputs are stored under `output/<story_id>/`.

## Troubleshooting

| Issue | Fix |
|-------|-----|
| `env_check` fails | Use `py -3.11 -m venv .venv` and activate before running |
| Ollama offline | Start Ollama; run `ollama pull llama3.2` |
| FFmpeg missing | Run `.\install-ffmpeg.ps1`, then open a new terminal |
| No backgrounds | Add `.mp4` files to `backgrounds/` |
| Subtitle burn-in fails | App retries with relative-path shell fallback on Windows |

## License

See [LICENSE](LICENSE).

"""Reddit Story Forge — Streamlit UI (Windows + Ollama + FFmpeg)."""

from __future__ import annotations

import importlib
from pathlib import Path

import streamlit as st

# Block wrong Python / non-.venv before heavy imports
import env_check

env_check.enforce()

import reddit_story_forge as rsf


def _init_session() -> None:
    defaults = {
        "active_story_id": None,
        "story_cache": {},  # story_id -> StoryResult
        "voice_cache": {},  # story_id -> Path
        "video_cache": {},  # story_id -> Path
        "last_error": None,
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def _progress_bar(label: str) -> tuple:
    bar = st.progress(0.0, text=label)

    def update(msg: str, pct: float) -> None:
        bar.progress(min(1.0, max(0.0, pct)), text=msg)

    return bar, update


def _cache_story(story: rsf.StoryResult) -> None:
    st.session_state.active_story_id = story.story_id
    st.session_state.story_cache[story.story_id] = story
    # New story invalidates prior media for this id
    st.session_state.voice_cache.pop(story.story_id, None)
    st.session_state.video_cache.pop(story.story_id, None)


def _active_story() -> rsf.StoryResult | None:
    sid = st.session_state.active_story_id
    if not sid:
        return None
    return st.session_state.story_cache.get(sid)


def main() -> None:
    st.set_page_config(
        page_title="Reddit Story Forge",
        page_icon="📖",
        layout="wide",
    )
    _init_session()
    rsf.ensure_dirs()

    st.title("Reddit Story Forge")
    st.caption(
        "Long-form Reddit-style stories via Ollama (llama3.2), gTTS voiceover, "
        "Whisper captions, and FFmpeg video with looped backgrounds."
    )

    # Status row
    col_a, col_b, col_c = st.columns(3)
    with col_a:
        st.metric("Ollama", "Online" if rsf.ollama_available() else "Offline")
    with col_b:
        ffmpeg_ok = rsf.find_ffmpeg() is not None
        st.metric("FFmpeg", "Found" if ffmpeg_ok else "Missing")
    with col_c:
        bgs = rsf.list_backgrounds()
        st.metric("Backgrounds", str(len(bgs)))

    if not rsf.ollama_available():
        st.warning(
            f"Start Ollama and pull the model: `ollama pull {rsf.OLLAMA_MODEL}`"
        )
    if not ffmpeg_ok:
        st.warning("Run `.\\install-ffmpeg.ps1` to install FFmpeg via winget.")

    with st.sidebar:
        st.header("Story settings")
        genre = st.selectbox("Genre", list(rsf.GENRES.keys()))
        user_prompt = st.text_area(
            "Premise (optional)",
            placeholder="e.g. My roommate ate my wedding cake the night before…",
            height=100,
        )
        target_words = st.slider(
            "Target length (words)",
            min_value=rsf.MIN_WORDS,
            max_value=rsf.MAX_WORDS,
            value=800,
            step=50,
        )
        whisper_model = st.selectbox(
            "Whisper model",
            ["tiny", "base", "small"],
            index=1,
        )
        bg_names = [p.name for p in bgs]
        bg_choice = st.selectbox(
            "Background clip",
            ["(random)"] + bg_names,
            disabled=not bg_names,
        )

        generate_btn = st.button("Generate story", type="primary", use_container_width=True)

    if generate_btn:
        if not rsf.ollama_available():
            st.error("Ollama is not reachable. Start the Ollama service first.")
        else:
            bar, progress = _progress_bar("Generating story…")
            try:
                story = rsf.generate_story(
                    genre=genre,
                    user_prompt=user_prompt,
                    target_words=target_words,
                    progress=progress,
                )
                _cache_story(story)
                st.session_state.last_error = None
                st.success(f"Story ready — {story.word_count} words")
            except Exception as exc:
                st.session_state.last_error = str(exc)
                st.error(str(exc))
            finally:
                bar.empty()

    story = _active_story()
    if story:
        st.subheader(story.title)
        st.caption(
            f"ID: `{story.story_id}` · Genre: **{story.genre}** · "
            f"{story.word_count} words"
        )
        st.text_area("Story", story.body, height=360, disabled=True)

        m1, m2, m3 = st.columns(3)

        with m1:
            if st.button("Create voiceover", use_container_width=True):
                bar, progress = _progress_bar("Voiceover…")
                try:
                    audio = rsf.synthesize_voice(story, progress=progress)
                    st.session_state.voice_cache[story.story_id] = audio
                    st.session_state.last_error = None
                    st.success("Voiceover created")
                except Exception as exc:
                    st.session_state.last_error = str(exc)
                    st.error(str(exc))
                finally:
                    bar.empty()

        with m2:
            voice_path = st.session_state.voice_cache.get(story.story_id)
            captions_disabled = voice_path is None
            if st.button("Create captions", use_container_width=True, disabled=captions_disabled):
                bar, progress = _progress_bar("Captions…")
                try:
                    srt = rsf.transcribe_captions(
                        voice_path,
                        story.story_id,
                        model_size=whisper_model,
                        progress=progress,
                    )
                    st.session_state.setdefault("srt_cache", {})[story.story_id] = srt
                    st.session_state.last_error = None
                    st.success("Captions created")
                except Exception as exc:
                    st.session_state.last_error = str(exc)
                    st.error(str(exc))
                finally:
                    bar.empty()

        with m3:
            make_video_disabled = not (
                st.session_state.voice_cache.get(story.story_id)
                and st.session_state.get("srt_cache", {}).get(story.story_id)
            )
            if st.button("Create video", use_container_width=True, disabled=make_video_disabled):
                importlib.reload(rsf)
                bar, progress = _progress_bar("Video…")
                try:
                    voice_path = st.session_state.voice_cache[story.story_id]
                    srt_path = st.session_state.get("srt_cache", {})[story.story_id]
                    bg_path = None
                    if bg_choice != "(random)" and bgs:
                        bg_path = next((p for p in bgs if p.name == bg_choice), None)
                    video = rsf.compose_video(
                        story,
                        voice_path,
                        srt_path,
                        background=bg_path,
                        progress=progress,
                    )
                    st.session_state.video_cache[story.story_id] = video
                    st.session_state.last_error = None
                    st.success("Video created")
                except Exception as exc:
                    st.session_state.last_error = str(exc)
                    st.error(str(exc))
                finally:
                    bar.empty()

        # One-shot pipeline
        if st.button("Full pipeline (voice + captions + video)", type="secondary"):
            importlib.reload(rsf)
            bar, progress = _progress_bar("Full pipeline…")
            try:
                bg_path = None
                if bg_choice != "(random)" and bgs:
                    bg_path = next((p for p in bgs if p.name == bg_choice), None)
                media = rsf.build_media(
                    story,
                    whisper_model=whisper_model,
                    background=bg_path,
                    progress=progress,
                )
                st.session_state.voice_cache[story.story_id] = media.audio_path
                st.session_state.setdefault("srt_cache", {})[story.story_id] = media.srt_path
                st.session_state.video_cache[story.story_id] = media.video_path
                st.session_state.last_error = None
                st.success("Pipeline complete")
            except Exception as exc:
                st.session_state.last_error = str(exc)
                st.error(str(exc))
            finally:
                bar.empty()

        # Downloads tied to active story id
        sid = story.story_id
        dl1, dl2, dl3 = st.columns(3)
        voice_p = st.session_state.voice_cache.get(sid)
        srt_p = st.session_state.get("srt_cache", {}).get(sid)
        video_p = st.session_state.video_cache.get(sid)

        with dl1:
            if voice_p and Path(voice_p).is_file():
                st.download_button(
                    "Download MP3",
                    data=Path(voice_p).read_bytes(),
                    file_name=f"{sid}.mp3",
                    mime="audio/mpeg",
                    use_container_width=True,
                )
        with dl2:
            if srt_p and Path(srt_p).is_file():
                st.download_button(
                    "Download SRT",
                    data=Path(srt_p).read_text(encoding="utf-8"),
                    file_name=f"{sid}.srt",
                    mime="text/plain",
                    use_container_width=True,
                )
        with dl3:
            if video_p and Path(video_p).is_file():
                st.video(str(video_p))
                st.download_button(
                    "Download MP4",
                    data=Path(video_p).read_bytes(),
                    file_name=f"{sid}.mp4",
                    mime="video/mp4",
                    use_container_width=True,
                )

    with st.expander("Recent stories on disk"):
        if rsf.OUTPUT_DIR.is_dir():
            ids = sorted(
                [p.name for p in rsf.OUTPUT_DIR.iterdir() if p.is_dir()],
                reverse=True,
            )[:12]
            for sid in ids:
                loaded = rsf.load_story_from_workspace(sid)
                if loaded and st.button(f"Load {loaded.title[:60]}", key=f"load_{sid}"):
                    st.session_state.story_cache[sid] = loaded
                    st.session_state.active_story_id = sid
                    ws = rsf.story_workspace(sid)
                    mp3 = ws / "voiceover.mp3"
                    srt = ws / "captions.srt"
                    mp4 = ws / "final.mp4"
                    if mp3.is_file():
                        st.session_state.voice_cache[sid] = mp3
                    if srt.is_file():
                        st.session_state.setdefault("srt_cache", {})[sid] = srt
                    if mp4.is_file():
                        st.session_state.video_cache[sid] = mp4
                    st.rerun()
        else:
            st.write("No saved stories yet.")


if __name__ == "__main__":
    main()

import os
import shutil
import uuid
import logging
import re
import requests
import json
import ast
import time
import sys
import subprocess
from pathlib import Path
from urllib.parse import quote, unquote, urlparse
from typing import Optional, List, Dict
from fastapi import APIRouter, UploadFile, File, HTTPException, Body, Request, Form, BackgroundTasks
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import torch
import numpy as np
import librosa
import soundfile as sf
from pydub import AudioSegment

from core.config import settings
from core.state import tasks
from core.utils import resolve_web_path, download_audio_from_url, parse_subtitle_to_lyrics, structure_whisper_output
from lyrics_ja import normalize_lyrics
from mix_utils import limit_true_peak
from separation import SeparationResult, separate_vocals
import acestep_service

def to_web_path(path: Path) -> str:
    try:
        rel = path.relative_to(settings.upload_dir)
        return f"/uploads/{rel.as_posix()}"
    except ValueError:
        pass

    try:
        rel = path.relative_to(settings.output_dir)
        return f"/outputs/{rel.as_posix()}"
    except ValueError:
        pass

    return str(path)

logger = logging.getLogger("SunoArchitect.AceStep")

def transcode_to_mp3(src_path: Path, dst_path: Optional[Path] = None, bitrate: str = "320k") -> Path:
    """
    Convert audio file to MP3 using pydub/ffmpeg.
    If src is already mp3, returns src_path unless dst_path is specified.
    P1: Now checks if source is newer than existing destination.
    """
    src_path = Path(src_path)

    if dst_path is None:
        dst_path = src_path.with_suffix(".mp3")
    else:
        dst_path = Path(dst_path)

    dst_path.parent.mkdir(parents=True, exist_ok=True)

    # Return if destination already exists, is not empty, and is newer than source
    if dst_path.exists() and dst_path.stat().st_size > 0:
        if dst_path.suffix.lower() == ".mp3" and dst_path.stat().st_mtime >= src_path.stat().st_mtime:
            return dst_path

    # If already mp3, just copy to destination and return
    if src_path.suffix.lower() == ".mp3":
        if src_path.resolve() == dst_path.resolve():
            return src_path
        shutil.copy2(src_path, dst_path)
        return dst_path

    # Transcode using pydub
    try:
        audio = AudioSegment.from_file(str(src_path))
        audio.export(str(dst_path), format="mp3", bitrate=bitrate)
        return dst_path
    except Exception:
        logger.exception(f"Error transcoding to mp3: {src_path} -> {dst_path}")
        raise


router = APIRouter(prefix="/acestep", tags=["acestep"])
ACESTEP_LOCAL_DIR = settings.output_dir / "acestep_generated"
ACESTEP_LOCAL_DIR.mkdir(parents=True, exist_ok=True)

@router.get("/health")
async def acestep_health():
    """
    Proxy health check to the ACE-Step API Server (Port 8101).
    Used by the frontend to prevent generating before models are loaded.
    Preserve upstream HTTP status code.
    """
    try:
        r = requests.get(f"{acestep_service.ACESTEP_API_URL}/health", timeout=3)
        try:
            content = r.json()
        except Exception:
            content = {"status": "error", "detail": r.text}
        
        return JSONResponse(status_code=r.status_code, content=content)
    except Exception as e:
        raise HTTPException(status_code=503, detail=str(e))

# Models
class AceStepRequest(BaseModel):
    prompt: str = ""
    lyrics: str = ""
    thinking: bool = False
    inference_steps: int = 8
    guidance_scale: float = 7.0
    use_random_seed: bool = True
    seed: int = -1
    batch_size: int = 1
    duration: float = -1
    language: str = "en"
    model: str = "acestep-v15-turbo"
    sample_mode: bool = False
    sample_query: str = ""
    task_type: str = "text2music"
    audio_cover_strength: float = 0.8
    repainting_start: Optional[float] = None
    repainting_end: Optional[float] = None
    src_audio_path: Optional[str] = None
    use_adg: bool = False
    reference_audio_path: Optional[str] = None
    track_name: Optional[str] = None
    shift: float = 1.0
    infer_method: str = "ode"
    # Optional musical metadata locks (constrained decoding injects them into the LM plan)
    bpm: Optional[int] = None
    key_scale: Optional[str] = None
    time_signature: Optional[str] = None

class PostProcessRequest(BaseModel):
    file_url: str
    fade_duration: float = 3.0
    auto_trim: bool = True

class ExtractLyricsRequest(BaseModel):
    url: Optional[str] = None
    audio_path: Optional[str] = None
    language: str = "ja"

class SeparateRequest(BaseModel):
    file_url: str

class AnalyzeRequest(BaseModel):
    file_path: str

class CLAPSearchRequest(BaseModel):
    file_path: str
    query: str
    window_sec: float = 5.0
    top_k: int = 5

class MinimaxRequest(BaseModel):
    lyrics: str
    prompt: str

class VocalOverlayRequest(BaseModel):
    """Add AI-generated singing to an instrumental while keeping the ORIGINAL
    instrumental untouched as the mix base (vocals are layered on top)."""
    instrumental_url: str
    prompt: str = ""
    lyrics: str = ""
    language: str = "ja"
    # Ignored: lego always runs at 1.0 (0.5 / 0.8 / 1.0 measured the same, 2026-11-15).
    # Kept so that older clients which still send it are accepted.
    audio_cover_strength: float = 1.0
    # lego results depend mostly on the seed, so several takes are generated and the best one
    # (server/take_scoring.py) is mixed. seed >= 0 makes the takes seed, seed+1, ...
    takes: int = 4
    # "sections" (default): the song is cut into the lyric sections and each one gets its own
    # takes; the best take of every section is assembled (server/overlay_sections.py). On a
    # 3 min instrumental with 24 lyric lines (2026-11-15) whole-song takes sang 11 lines at best,
    # sections 15+. `takes` is then the number of takes per section and round; sections still
    # under target_score get more rounds, up to max_takes takes each. "whole": one pass over the
    # whole song, `takes` times (faster, used automatically when the lyrics are one short block).
    mode: str = "sections"
    max_takes: int = 16
    # Whole-song takes made first in "sections" mode: where they sing each lyric line decides
    # where the sections are (instead of splitting the song by lyric length), and their pieces
    # are candidates too. 0 turns this off.
    guide_takes: int = 2
    target_score: float = 0.8
    # Volume of the overlaid vocal relative to the instrumental
    vocal_gain: float = 0.95
    # Optional matchering master pass (off by default: reference is vocal-less)
    master: bool = False
    inference_steps: int = 8
    guidance_scale: float = 7.0
    shift: float = 1.0
    infer_method: str = "ode"
    seed: int = -1
    # thinking=False (default): DiT listens to the instrumental directly and composes
    # vocals aligned to it (official lego behavior). thinking=True: the 5Hz LM plans the
    # song blind and its codes steer generation (more creative, less aligned).
    thinking: bool = False
    # Voice conversion (Seed-VC): replace the AI-drafted vocal's synthetic timbre with a
    # user-supplied reference voice, while keeping the AI-composed melody/pitch intact
    # (f0_condition=True on the conversion call preserves pitch - only timbre changes).
    use_voice_conversion: bool = False
    reference_audio_path: Optional[str] = None  # pre-uploaded via /acestep/upload-source
    vc_diffusion_steps: int = 50
    vc_pitch_shift: int = 0
    # Japanese lyric preprocessing (server/lyrics_ja.py), applied only to what the model sees:
    # particles は/へ/を sung as わ/え/お, digits read in kana. lyrics_script: auto (keep kanji),
    # kana (all hiragana) or romaji (Hepburn). kana is the default: on a 40 s instrumental
    # (2026-11-15) 7 of 12 seeds sang at least half of the lyrics with kana, 2 of 12 with kanji.
    normalize_lyrics: bool = True
    lyrics_script: str = "kana"

# Directories
UPLOAD_DIR = settings.upload_dir
OUTPUT_DIR = settings.output_dir
ACESTEP_SOURCE_DIR = UPLOAD_DIR / "acestep_source"
ACESTEP_SOURCE_DIR.mkdir(parents=True, exist_ok=True)
MERGED_DIR = OUTPUT_DIR / "merged"
MERGED_DIR.mkdir(parents=True, exist_ok=True)
SEPARATION_DIR = settings.separation_dir
SEPARATION_DIR.mkdir(parents=True, exist_ok=True)
VC_DIR = OUTPUT_DIR / "voice_converted"
VC_DIR.mkdir(parents=True, exist_ok=True)
OVERLAY_DIR = OUTPUT_DIR / "vocal_overlay"
OVERLAY_DIR.mkdir(parents=True, exist_ok=True)

# Background Tasks
def run_separation_task(task_id: str, input_path: Path):
    try:
        from audio_separator.separator import Separator
        output_dir = SEPARATION_DIR / task_id
        output_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info(f"Starting separation task {task_id} for {input_path}")
        separator = Separator(output_dir=str(output_dir), output_format="wav")
        tasks[task_id]["progress"] = 15
        
        if tasks[task_id].get("status") == "cancelled": return
        
        # Using htdemucs_ft as default for high quality 4-stem
        model_name = "htdemucs_ft.yaml"
        separator.load_model(model_filename=model_name)
        tasks[task_id]["progress"] = 25
        
        output_files = separator.separate(str(input_path))
        logger.info(f"Separation completed. Output files: {output_files}")
        
        vocals_path = output_dir / "vocals.wav"
        inst_path = output_dir / "instrumental.wav"
        
        found_vocals = None
        found_inst = None
        other_stems = []
        
        for fname in output_files:
            fpath = output_dir / fname
            fname_lower = fname.lower()
            if "vocals" in fname_lower:
                found_vocals = fpath
            elif any(x in fname_lower for x in ["instrumental", "karaoke", "backing", "no_vocals"]):
                found_inst = fpath
            else:
                other_stems.append(fpath)
        
        # 1. Process Vocals
        if found_vocals:
            if vocals_path.exists(): vocals_path.unlink()
            found_vocals.rename(vocals_path)
            logger.info(f"Saved vocals to {vocals_path}")
        else:
            logger.warning("No vocals found in separation output!")
            
        # 2. Process Instrumental
        if found_inst:
            if inst_path.exists(): inst_path.unlink()
            found_inst.rename(inst_path)
            logger.info(f"Saved instrumental to {inst_path}")
        elif other_stems:
            # If no direct instrumental, mix all other stems
            logger.info(f"No direct instrumental found. Mixing {len(other_stems)} stems: {[s.name for s in other_stems]}")
            mixed_audio = None
            target_sr = None
            
            for stem_path in other_stems:
                try:
                    # Load audio (preserve sr and channels)
                    y, sr = librosa.load(str(stem_path), sr=None, mono=False)
                    
                    # Normalize to (channels, samples)
                    if y.ndim == 1:
                        y = y[np.newaxis, :]
                    
                    if mixed_audio is None:
                        mixed_audio = y
                        target_sr = sr
                    else:
                        # Match sample rate if necessary
                        if sr != target_sr:
                            y = librosa.resample(y, orig_sr=sr, target_sr=target_sr)
                        
                        # Match channels if necessary
                        if mixed_audio.shape[0] != y.shape[0]:
                            if mixed_audio.shape[0] == 1: # mixed is mono, y is stereo
                                mixed_audio = np.repeat(mixed_audio, y.shape[0], axis=0)
                            elif y.shape[0] == 1: # y is mono, mixed is stereo
                                y = np.repeat(y, mixed_audio.shape[0], axis=0)
                        
                        # Match length
                        min_len = min(mixed_audio.shape[1], y.shape[1])
                        mixed_audio = mixed_audio[:, :min_len] + y[:, :min_len]
                        
                except Exception as mix_err:
                    logger.error(f"Failed to mix stem {stem_path.name}: {mix_err}")
            
            if mixed_audio is not None:
                # Clipping prevention: normalize to -1.0 to 1.0 range
                max_val = np.max(np.abs(mixed_audio))
                if max_val > 1.0:
                    mixed_audio = mixed_audio / (max_val + 1e-6)
                    logger.info(f"Normalized mixed audio to prevent clipping (max was {max_val})")
                
                # soundfile expects (samples, channels)
                sf.write(str(inst_path), mixed_audio.T, target_sr)
                logger.info(f"Created combined instrumental at {inst_path}")
        
        # Final validation: Both stems are mandatory for Music Architect pipeline
        if not vocals_path.exists() or not inst_path.exists():
            missing = []
            if not vocals_path.exists(): missing.append("vocals")
            if not inst_path.exists(): missing.append("instrumental")
            raise Exception(f"Separation failed: Missing required stems: {', '.join(missing)}")
        
        # Transcode results to MP3 for UI/Browser usage
        vocals_mp3 = transcode_to_mp3(vocals_path)
        inst_mp3 = transcode_to_mp3(inst_path)

        tasks[task_id]["result"] = {
            "vocals_url": f"/outputs/separated/{task_id}/vocals.mp3" if vocals_mp3.exists() else None,
            "instrumental_url": f"/outputs/separated/{task_id}/instrumental.mp3" if inst_mp3.exists() else None,
            # Keep WAV URLs for internal/high-quality use
            "vocals_wav_url": f"/outputs/separated/{task_id}/vocals.wav" if vocals_path.exists() else None,
            "instrumental_wav_url": f"/outputs/separated/{task_id}/instrumental.wav" if inst_path.exists() else None,
            "original_path": to_web_path(input_path)
        }
        tasks[task_id]["status"] = "completed"
        tasks[task_id]["progress"] = 100
        logger.info(f"Separation task {task_id} finished successfully with MP3 output.")
        
    except Exception as e:
        logger.error(f"Separation failed for {task_id}: {e}")
        import traceback
        logger.error(traceback.format_exc())
        tasks[task_id]["status"] = "failed"
        tasks[task_id]["error"] = str(e)



def run_voice_conversion_task(
    task_id: str, 
    instrumental_path: Path, 
    vocals_path: Path, 
    reference_path: Path,
    original_path: Path = None,
    diffusion_steps: int = 50,
    f0_condition: bool = True,
    auto_f0_adjust: bool = False,
    pitch_shift: int = 0
):
    try:
        from pedalboard import Pedalboard, Compressor, HighpassFilter, Reverb, PeakFilter
        import matchering as mg
        
        if tasks[task_id].get("status") == "cancelled": return
        
        start_time_vc = time.time()
        tasks[task_id]["status"] = "processing"
        tasks[task_id]["progress"] = 5
        
        output_dir = VC_DIR / task_id
        converted_vocal_path = run_seed_vc_conversion(
            source_path=vocals_path,
            reference_path=reference_path,
            output_dir=output_dir,
            diffusion_steps=diffusion_steps,
            f0_condition=f0_condition,
            auto_f0_adjust=auto_f0_adjust,
            pitch_shift=pitch_shift,
        )
        tasks[task_id]["progress"] = 85

        if not converted_vocal_path: raise Exception("Converted vocal file not found")
        
        # Pro Mixing
        vox_converted, sr = librosa.load(str(converted_vocal_path), sr=None, mono=False)
        if vox_converted.ndim == 1: vox_converted = vox_converted[np.newaxis, :]
        
        inst_audio, _ = librosa.load(str(instrumental_path), sr=sr, mono=False)
        if inst_audio.ndim == 1: inst_audio = inst_audio[np.newaxis, :]
        
        # Pre-process vocals
        vocal_proc = Pedalboard([
            Compressor(threshold_db=-20.0, ratio=3.0, attack_ms=10.0, release_ms=150.0),
            HighpassFilter(cutoff_frequency_hz=80.0)
        ])
        vox_processed = vocal_proc(vox_converted, sr)
        
        min_len = min(vox_processed.shape[1], inst_audio.shape[1])
        mixed = vox_processed[:, :min_len] * 0.95 + inst_audio[:, :min_len]
        
        pre_master = output_dir / "pre_master.wav"
        sf.write(str(pre_master), mixed.T, sr)
        
        final_output = output_dir / "merged_output.wav"
        if original_path and original_path.exists():
            try:
                mg.process(target=str(pre_master), reference=str(original_path), results=[mg.pcm24(str(final_output))])
            except Exception as m_err:
                logger.warning(f"Mastering failed, using unmastered mix: {m_err}")
                shutil.copy(pre_master, final_output)
        else:
            shutil.copy(pre_master, final_output)

        # Final MP3 Transcoding
        final_mp3 = transcode_to_mp3(final_output)
        if not final_mp3.exists():
            raise Exception(f"MP3 transcoding produced no file: {final_mp3}")

        tasks[task_id]["status"] = "completed"
        tasks[task_id]["progress"] = 100
        tasks[task_id]["result"] = {
            "merged_url": f"/outputs/voice_converted/{task_id}/merged_output.mp3",
            "merged_wav_url": f"/outputs/voice_converted/{task_id}/merged_output.wav",
            "processing_time": round(time.time() - start_time_vc, 2),
            "format": "mp3",
            "bitrate": "320k"
        }
    except Exception as e:
        logger.error(f"VC failed: {e}")
        tasks[task_id]["status"] = "failed"
        tasks[task_id]["error"] = str(e)

def run_seed_vc_conversion(
    source_path: Path,
    reference_path: Path,
    output_dir: Path,
    diffusion_steps: int = 50,
    f0_condition: bool = True,
    auto_f0_adjust: bool = False,
    pitch_shift: int = 0,
    timeout: Optional[int] = None,
) -> Optional[Path]:
    """Run Seed-VC (subprocess CLI) to convert source_path's timbre to reference_path's voice.

    f0_condition=True selects Seed-VC's singing-conversion checkpoint + an RMVPE F0
    extractor, which preserves the source's pitch/melody contour and converts only
    timbre - exactly what's needed here (and by the existing voice-change feature),
    since the melody must stay intact and only the voice color should change.

    timeout=None (default) matches the original run_voice_conversion_task behavior:
    unbounded, since conversion time scales with song length/diffusion_steps and an
    arbitrary cap could turn a legitimately slow-but-successful run into a failure.
    """
    seed_vc_dir = settings.project_dir / "seed-vc"
    output_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "inference.py",
        "--source", str(source_path),
        "--target", str(reference_path),
        "--output", str(output_dir),
        "--diffusion-steps", str(diffusion_steps),
        "--f0-condition", str(f0_condition),
        "--auto-f0-adjust", str(auto_f0_adjust),
        "--semi-tone-shift", str(pitch_shift),
        "--fp16", "True",
    ]
    try:
        subprocess.run(cmd, cwd=str(seed_vc_dir), check=True, capture_output=True, text=True, timeout=timeout)
    except subprocess.CalledProcessError as e:
        logger.error(f"Seed-VC conversion failed (exit {e.returncode}): {e.stderr[-2000:] if e.stderr else '(no stderr)'}")
        raise
    except subprocess.TimeoutExpired as e:
        stderr = e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        logger.error(f"Seed-VC conversion timed out after {e.timeout}s: {stderr[-2000:] if stderr else '(no stderr)'}")
        raise
    return next(output_dir.glob("vc_*.wav"), None)


def separate_vocals_stem(input_path: Path, output_dir: Path) -> Optional[SeparationResult]:
    """Isolate ONLY the vocal stem (default Mel-Band RoFormer, falling back to htdemucs_ft).

    See server/separation.py; returns None when every model in the chain failed.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        return separate_vocals(input_path, output_dir)
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Vocal separation failed: {exc}")
        return None


def _extract_acestep_output_path(result_field) -> Optional[Path]:
    """Extract a local filesystem path from an ACE-Step query_result 'result' field.

    ACE-Step returns results in several shapes (JSON string, list of dicts, dict).
    Mirrors the tolerant extraction used by /status but resolves to a real file path.
    """
    res = result_field
    if isinstance(res, str):
        try:
            res = json.loads(res)
        except Exception:
            try:
                res = ast.literal_eval(res)
            except Exception:
                res = result_field

    files = []
    if isinstance(res, list):
        files = res
    elif isinstance(res, dict):
        if isinstance(res.get("result"), list):
            files = res["result"]
        elif isinstance(res.get("data"), list):
            files = res["data"]
        else:
            files = [res]

    for f in files:
        raw = None
        if isinstance(f, str):
            raw = f
        elif isinstance(f, dict):
            raw = (f.get("url") or f.get("file") or f.get("audio_url")
                   or f.get("audio") or f.get("path") or f.get("output"))
        if not raw:
            continue
        for candidate in (str(raw), normalize_acestep_audio_url(str(raw))):
            try:
                p = resolve_web_path(candidate)
                if p and Path(p).exists():
                    return Path(p)
            except Exception:
                continue
    return None


def analyze_music_profile(audio_path: Path):
    """Estimate (bpm, key_scale, duration_sec) of an audio file.

    The ACE-Step 5Hz LM plans vocals WITHOUT hearing the source audio, so we lock
    tempo/key/duration via request metadata (constrained decoding) to make the
    planned vocals fit the uploaded instrumental.
    """
    duration = None
    try:
        try:
            duration = float(librosa.get_duration(path=str(audio_path)))
        except TypeError:
            # Older librosa uses filename= instead of path=
            duration = float(librosa.get_duration(filename=str(audio_path)))
    except Exception as e:
        logger.warning(f"Duration analysis failed for {audio_path}: {e}")

    bpm = None
    key_scale = None
    try:
        analysis_window = min(duration, 120.0) if duration else 120.0
        y, sr = librosa.load(str(audio_path), sr=22050, mono=True, duration=analysis_window)

        tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
        tempo = float(np.atleast_1d(tempo)[0])
        if 30 <= tempo <= 300:
            bpm = int(round(tempo))

        # Krumhansl-Schmuckler key estimation from averaged chroma
        chroma = librosa.feature.chroma_cqt(y=y, sr=sr).mean(axis=1)
        major_profile = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
        minor_profile = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
        pitch_names = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
        best_corr, best_key = -2.0, None
        for i in range(12):
            rotated = np.roll(chroma, -i)
            corr_major = float(np.corrcoef(rotated, major_profile)[0, 1])
            corr_minor = float(np.corrcoef(rotated, minor_profile)[0, 1])
            if corr_major > best_corr:
                best_corr, best_key = corr_major, f"{pitch_names[i]} major"
            if corr_minor > best_corr:
                best_corr, best_key = corr_minor, f"{pitch_names[i]} minor"
        key_scale = best_key
    except Exception as e:
        logger.warning(f"Tempo/key analysis failed for {audio_path}: {e}")

    return bpm, key_scale, duration


OVERLAY_MAX_TAKES = 8
OVERLAY_TASK_ID = re.compile(r"^ov_[0-9a-f]{8}$")
# Below this share of the lyrics recognised in the best take, tell the user the result is weak.
OVERLAY_WEAK_COVERAGE = 0.4


def _generate_lego_take(task_id: str, instrumental_path: Path, prompt: str, lyrics: str, seed: int,
                        gen_kwargs: Dict, timeout: float, on_progress) -> Optional[Path]:
    """Run one ACE-Step lego generation and return the generated audio file.

    Returns None when the overlay task was cancelled while waiting.
    """
    release = acestep_service.release_task(
        prompt, lyrics,
        task_type="lego",
        src_audio_path=str(instrumental_path),
        track_name="vocals",
        model="acestep-v15-base",
        seed=seed,
        # Lossless hand-off: the stem is separated and mixed again, so an MP3 here would be
        # one lossy generation for nothing.
        audio_format="wav",
        **gen_kwargs,
    )
    if release.get("error"):
        raise Exception(f"ACE-Step generation failed to start: {release.get('error')}")
    ace_task_id = release.get("task_id") or (release.get("data") or {}).get("task_id")
    if not ace_task_id:
        raise Exception("ACE-Step did not return a task_id")

    deadline = time.time() + timeout
    while time.time() < deadline:
        if tasks[task_id].get("status") == "cancelled":
            return None
        info = acestep_service.query_result(ace_task_id)
        st = info.get("status")
        if st == 1:
            ace_output = _extract_acestep_output_path(info.get("result"))
            if ace_output is None or not ace_output.exists():
                raise Exception("ACE-Step finished but its output file was not found")
            return ace_output
        if st in (-1, 2):
            raise Exception(f"ACE-Step generation failed: {info.get('error')}")
        try:
            on_progress(float(info.get("progress") or 0.0))
        except (TypeError, ValueError):
            pass
        time.sleep(3)
    raise Exception("ACE-Step generation timed out")


def _mix_overlay(vocal_path: Path, instrumental_path: Path, output_dir: Path,
                 vocal_gain: float, master: bool) -> Path:
    """Layer `vocal_path` onto the untouched instrumental and write merged_output.wav / .mp3."""
    from pedalboard import Pedalboard, Compressor, HighpassFilter

    output_dir.mkdir(parents=True, exist_ok=True)
    vox, sr = librosa.load(str(vocal_path), sr=None, mono=False)
    if vox.ndim == 1:
        vox = vox[np.newaxis, :]
    inst_audio, _ = librosa.load(str(instrumental_path), sr=sr, mono=False)
    if inst_audio.ndim == 1:
        inst_audio = inst_audio[np.newaxis, :]

    # Clean the vocal: gentle compression + high-pass to drop low-end bleed.
    vocal_proc = Pedalboard([
        Compressor(threshold_db=-20.0, ratio=3.0, attack_ms=10.0, release_ms=150.0),
        HighpassFilter(cutoff_frequency_hz=80.0),
    ])
    vox = vocal_proc(vox, sr)

    # Match channel counts (vocal may be mono, instrumental stereo or vice versa).
    if vox.shape[0] != inst_audio.shape[0]:
        if inst_audio.shape[0] == 1:
            inst_audio = np.repeat(inst_audio, vox.shape[0], axis=0)
        elif vox.shape[0] == 1:
            vox = np.repeat(vox, inst_audio.shape[0], axis=0)

    # The instrumental sets the length: a vocal stem that ends early must not cut the song short.
    length = inst_audio.shape[1]
    if vox.shape[1] < length:
        vox = np.pad(vox, ((0, 0), (0, length - vox.shape[1])))
    mixed = vox[:, :length] * float(vocal_gain) + inst_audio

    # Prevent clipping without altering the instrumental's balance: a uniform gain only,
    # judged on the 4x-oversampled true peak (inter-sample peaks clip on MP3 decode / D/A).
    mixed, _peak_gain, _peak_db = limit_true_peak(mixed, sr, settings.mix_true_peak_ceiling_db)

    pre_master = output_dir / "pre_master.wav"
    sf.write(str(pre_master), mixed.T, sr)

    final_output = output_dir / "merged_output.wav"
    if master:
        try:
            import matchering as mg
            mg.process(
                target=str(pre_master),
                reference=str(instrumental_path),
                results=[mg.pcm24(str(final_output))],
            )
        except Exception as m_err:
            logger.warning(f"Mastering failed, using unmastered mix: {m_err}")
            shutil.copy(pre_master, final_output)
    else:
        # Without mastering the two files would be the same 10 MB per minute twice.
        final_output.unlink(missing_ok=True)
        shutil.move(str(pre_master), str(final_output))

    overlay_mp3 = transcode_to_mp3(final_output)
    if not overlay_mp3.exists():
        raise Exception(f"MP3 transcoding produced no file: {overlay_mp3}")
    return final_output


def _overlay_urls(task_id: str) -> Dict[str, str]:
    # The file names are fixed, so a re-mix needs a cache-buster for the player to reload.
    stamp = int(time.time())
    return {
        "merged_url": f"/outputs/vocal_overlay/{task_id}/merged_output.mp3?v={stamp}",
        "merged_wav_url": f"/outputs/vocal_overlay/{task_id}/merged_output.wav?v={stamp}",
    }


OVERLAY_SECTION_MAX_TAKES = 24
# A take whose voice is this far from the anchor voice loses this much score (see _overlay_sections).
OVERLAY_VOICE_MIN_SIMILARITY = 0.90
OVERLAY_VOICE_PENALTY = 0.15
# Below this score no take is trusted as the voice every other section has to follow.
OVERLAY_ANCHOR_MIN_SCORE = 0.5
OVERLAY_EDGE_PENALTY = 0.03
# Stems kept per section for "use another take" (the one in the mix is always kept). A stem is
# about 10 MB per 30 s; 60 takes of a 3 min song were 660 MB before the rest was deleted.
OVERLAY_KEEP_TAKES = 4
# Longest window (previous section + this one) used when a section is generated with its lead-in.
OVERLAY_CONTEXT_MAX_SECONDS = 80.0
# Guide takes run the whole song at once; 180 s peaked at 12.1 GB of the RTX 3060's 12.3 GB.
OVERLAY_GUIDE_MAX_SECONDS = 240.0


def _drop_head(path: Path, seconds: float) -> None:
    """Rewrite an audio file without its first `seconds`."""
    audio, sr = sf.read(str(path), always_2d=True)
    sf.write(str(path), audio[int(round(seconds * sr)):], sr)


def _score_generated(task_id: str, item: Dict, stem_dir: Path, lyrics: str, language: str,
                     warnings: List[str], lead_in_seconds: float = 0.0) -> Optional[Dict]:
    """Isolate the vocal stem of one generated take and score it. The raw take is deleted.

    lead_in_seconds: the take starts this long before the part that is wanted (it was generated
    together with the previous section); that head is cut off the stem before scoring.
    Returns None (and adds a warning) when the stem could not be isolated.
    """
    from take_scoring import score_take

    try:
        separation = separate_vocals_stem(item["raw_path"], stem_dir)
        if separation is None or not separation.vocal_path.exists():
            raise Exception("Failed to isolate vocal stem from generated audio")
        if lead_in_seconds > 0:
            _drop_head(Path(item["raw_path"]), lead_in_seconds)
            _drop_head(separation.vocal_path, lead_in_seconds)
        for w in separation.warnings:
            if w not in warnings:
                warnings.append(w)
        score = score_take(item["raw_path"], separation.vocal_path, lyrics, language or "ja")
    except Exception as take_err:  # noqa: BLE001 - one bad take must not lose the others
        logger.warning(f"[{task_id}] take {item['take']} could not be scored: {take_err}")
        warnings.append(f"テイク {item['take']} は歌声を取り出せなかったため除外しました（{str(take_err)[:120]}）。")
        return None
    finally:
        # Only the stem is kept; the lossless raw take (about 11 MB per minute) would
        # otherwise pile up in ACE-Step's temp folder with every take.
        try:
            Path(item["raw_path"]).unlink()
        except OSError:
            pass
    logger.info(f"[{task_id}] take {item['take']} seed={item['seed']} score={score.score:.3f} "
                f"coverage={score.lyric_coverage} bleed={score.bleed_db:.1f}dB sung={score.sung_fraction:.2f}")
    return {
        "take": item["take"], "seed": item["seed"], "separator": separation.label,
        "vocal_path": str(separation.vocal_path), "vocal_url": to_web_path(separation.vocal_path),
        **score.to_dict(),
    }


def _unload_whisper() -> None:
    try:
        import whisper_service
        whisper_service.get_whisper_service().unload()
    except Exception:  # noqa: BLE001
        pass


def _overlay_whole(task_id: str, instrumental_path: Path, prompt: str, lyrics: str, lyrics_original: str,
                   language: str, gen_kwargs: Dict, gen_timeout: float, n_takes: int, base_seed: int,
                   output_dir: Path, warnings: List[str]) -> Optional[Dict]:
    """Whole-song takes: generate `n_takes`, score them, pick the best. None when cancelled."""
    # Phase 1: generate every take first. Separation and Whisper run in this process and
    # ACE-Step in another; interleaving them made the two fight over the 12 GB of VRAM and
    # generation fell from 4.7 steps/s to 0.8 steps/s (measured 2026-11-15).
    generated: List[Dict] = []
    gen_lo, gen_hi, score_hi = 3.0, 42.0, 62.0
    per_gen = (gen_hi - gen_lo) / n_takes
    for k in range(n_takes):
        if tasks[task_id].get("status") == "cancelled":
            return None
        seed_k = base_seed + k
        lo = gen_lo + per_gen * k
        tasks[task_id]["stage"] = f"Generating vocals with ACE-Step (take {k + 1}/{n_takes})"
        tasks[task_id]["progress"] = int(lo)

        def _on_progress(frac: float, _lo: float = lo) -> None:
            tasks[task_id]["progress"] = int(_lo + max(0.0, min(1.0, frac)) * per_gen)

        try:
            ace_output = _generate_lego_take(task_id, instrumental_path, prompt, lyrics, seed_k,
                                             gen_kwargs, gen_timeout, _on_progress)
        except Exception as take_err:  # noqa: BLE001 - one bad take must not lose the others
            logger.warning(f"[{task_id}] take {k + 1}/{n_takes} failed to generate: {take_err}")
            if not generated and k == n_takes - 1:
                raise
            warnings.append(f"テイク {k + 1} は生成に失敗したため除外しました（{str(take_err)[:120]}）。")
            continue
        if ace_output is None:
            return None  # cancelled
        generated.append({"take": k + 1, "seed": seed_k, "raw_path": ace_output})

    # Phase 2: isolate each take's vocal stem and score it.
    takes: List[Dict] = []
    per_score = (score_hi - gen_hi) / max(1, len(generated))
    for i, item in enumerate(generated):
        if tasks[task_id].get("status") == "cancelled":
            return None
        tasks[task_id]["stage"] = f"Separating and scoring the vocal (take {item['take']}/{n_takes})"
        tasks[task_id]["progress"] = int(gen_hi + per_score * i)
        scored = _score_generated(task_id, item, output_dir / "takes" / f"take_{item['take']}",
                                  lyrics_original, language, warnings)
        if scored:
            takes.append(scored)
    _unload_whisper()
    if not takes:
        raise Exception("No usable take was produced (generation or vocal isolation failed for every take)")

    best = max(takes, key=lambda t: t["score"])
    for t in takes:
        t["selected"] = t is best
    coverage = best.get("lyric_coverage")
    if coverage is not None and coverage < OVERLAY_WEAK_COVERAGE:
        warnings.append(
            f"どのテイクも歌詞を十分に歌えませんでした（最良のテイク {best['take']} で歌詞の {round(coverage * 100)}% を認識）。"
            "テイク数を増やすか、歌詞の量を曲の長さに合わせて調整してください。")
    return {"takes": takes, "vocal_path": Path(best["vocal_path"]), "separator": best["separator"],
            "selected_take": best["take"], "sections": None}


def _effective_score(take: Dict) -> float:
    """Score used to choose between the takes of one section: the lyric score, lowered for a
    take whose voice differs from the anchor voice (a song must not change singer mid-way)."""
    score = float(take["score"])
    similarity = take.get("voice_similarity")
    if similarity is not None and similarity < OVERLAY_VOICE_MIN_SIMILARITY:
        score -= OVERLAY_VOICE_PENALTY
    # A take that is still singing at the section border gets cut there: between two takes
    # that sing the lyrics equally well, the one that ends inside its section wins.
    score -= OVERLAY_EDGE_PENALTY * sum(flag in ("cut_start", "cut_end") for flag in take.get("flags", []))
    return score


def _select_section_takes(takes: List[Dict], n_sections: int) -> List[Optional[Dict]]:
    chosen: List[Optional[Dict]] = []
    for t in takes:
        t["selected"] = False
    for s in range(1, n_sections + 1):
        pool = [t for t in takes if t["section"] == s]
        best = max(pool, key=_effective_score) if pool else None
        if best is not None:
            best["selected"] = True
        chosen.append(best)
    return chosen


def _overlay_guides(task_id: str, instrumental_path: Path, prompt: str, lyrics: str, lyrics_original: str,
                    language: str, gen_kwargs: Dict, gen_timeout: float, n_guides: int, base_seed: int,
                    output_dir: Path, warnings: List[str]) -> Optional[List[Dict]]:
    """Guide takes: whole-song takes whose only jobs are to show WHERE each lyric line is sung
    (the model hears the intro and the interludes; the lyric text does not say how long they
    are) and to offer their own pieces as candidates for each section. None when cancelled.

    Each returned guide has "line_times": {lyric line index: (start, end) seconds}.
    """
    from vocal_align import lyric_lines, match_lines_global, whisper_words_cached

    generated: List[Dict] = []
    for k in range(n_guides):
        if tasks[task_id].get("status") == "cancelled":
            return None
        tasks[task_id]["stage"] = f"Generating a guide take of the whole song ({k + 1}/{n_guides})"
        tasks[task_id]["progress"] = 3
        seed = base_seed + 900_000 + k
        try:
            ace_output = _generate_lego_take(task_id, instrumental_path, prompt, lyrics, seed, gen_kwargs,
                                             gen_timeout, lambda _f: None)
        except Exception as take_err:  # noqa: BLE001 - sections can still be placed by lyric length
            logger.warning(f"[{task_id}] guide take {k + 1} failed to generate: {take_err}")
            break  # a failure here is usually memory (the whole song at once); do not retry
        if ace_output is None:
            return None
        generated.append({"take": f"guide {k + 1}", "seed": seed, "raw_path": ace_output})
    guides: List[Dict] = []
    lines = lyric_lines(lyrics_original)
    for item in generated:
        if tasks[task_id].get("status") == "cancelled":
            return None
        tasks[task_id]["stage"] = f"Separating and scoring the guide take ({item['take']})"
        scored = _score_generated(task_id, item, output_dir / "guides" / item["take"].replace(" ", "_"),
                                  lyrics_original, language, warnings)
        if not scored:
            continue
        try:
            words = whisper_words_cached(Path(scored["vocal_path"]), language=(language or None))
            scored["line_times"] = {m.line: (m.start, m.end) for m in match_lines_global(lines, words)}
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"[{task_id}] guide {item['take']} could not be aligned: {exc}")
            scored["line_times"] = {}
        guides.append(scored)
    _unload_whisper()
    return guides


def _guide_piece(guide: Dict, plan, target: Path, language: str) -> Optional[Dict]:
    """The part of a guide take that falls into one section, scored against that section's lyrics."""
    from take_scoring import score_stem

    try:
        audio, sr = sf.read(guide["vocal_path"], always_2d=True)
        piece = audio[int(round(plan.start * sr)):int(round(plan.end * sr))]
        if len(piece) < sr:
            return None
        target.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(target), piece, sr)
        score = score_stem(target, plan.lyrics, language or "ja", guide["bleed_db"])
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"Guide piece for section {plan.index + 1} failed: {exc}")
        return None
    return {"seed": guide["seed"], "separator": guide["separator"], "vocal_path": str(target),
            "vocal_url": to_web_path(target), **score.to_dict()}


def _overlay_sections(task_id: str, plans: List, instrumental_path: Path, prompt: str, language: str,
                      gen_kwargs: Dict, gen_timeout: float, req: "VocalOverlayRequest", base_seed: int,
                      output_dir: Path, warnings: List[str], inst_duration: float,
                      normalize, guides: Optional[List[Dict]] = None) -> Optional[Dict]:
    """Section-by-section takes (server/overlay_sections.py). None when cancelled.

    Round 1 generates `takes` takes of every section. The best-scoring take of the song becomes
    the anchor voice: from round 2 on every generation gets its stem as reference_audio, which
    keeps the singer the same across sections. Sections whose best take is still under
    `target_score` get further rounds until `max_takes` takes of that section exist.
    """
    from overlay_sections import assemble_stem, cut_section_audio, cut_window, voice_embedding, voice_similarity

    n_sections = len(plans)
    per_round = max(1, min(OVERLAY_MAX_TAKES, int(req.takes)))
    max_takes = max(per_round, min(OVERLAY_SECTION_MAX_TAKES, int(req.max_takes)))
    target = max(0.0, min(1.0, float(req.target_score)))
    sections_dir = output_dir / "sections"
    inst_paths = cut_section_audio(instrumental_path, plans, sections_dir)
    model_lyrics = [normalize(p.lyrics) for p in plans]

    takes: List[Dict] = []
    embeddings: Dict[int, object] = {}
    counts = [0] * n_sections
    state = {"next_take": 1, "done": 0, "planned": n_sections * per_round * 2}
    anchor: Optional[Dict] = None

    def _progress() -> int:
        # Never goes back: a new round raises "planned", which would otherwise drop the bar.
        value = int(3 + 59 * min(1.0, state["done"] / max(1, state["planned"])))
        state["shown"] = max(state.get("shown", 0), value)
        return state["shown"]

    def _best(section: int) -> Optional[Dict]:
        pool = [t for t in takes if t["section"] == section]
        return max(pool, key=_effective_score) if pool else None

    def _lead_in(s: int) -> float:
        """Seconds of the previous section to generate together with section s (0 = on its own).

        A section that keeps failing on its own is generated as the continuation of the one
        before it: on 2026-11-15 the 30-60 s section of the test song sang 0 of its 4 lines in
        all 12 takes that started at 30 s (or 22 s), and 3 of 4 takes of 0-60 s sang them.
        """
        if s == 0 or counts[s] < 2 * per_round:
            return 0.0
        lead = plans[s].start - plans[s - 1].start
        return lead if plans[s].end - plans[s - 1].start <= OVERLAY_CONTEXT_MAX_SECONDS else 0.0

    def _round(round_no: int, section_ids: List[int], n: int) -> bool:
        """Generate n takes of each listed section, then score them. False when cancelled."""
        reference = anchor["vocal_path"] if anchor else None
        jobs = [(s, j) for s in section_ids for j in range(min(n, max_takes - counts[s]))]
        leads = {s: _lead_in(s) for s in section_ids}  # decided once per round, not per take
        state["planned"] = max(state["planned"], state["done"] + len(jobs) * 2)
        generated: List[Dict] = []
        for s, j in jobs:
            if tasks[task_id].get("status") == "cancelled":
                return False
            plan = plans[s]
            take_id = state["next_take"]
            state["next_take"] += 1
            counts[s] += 1
            tasks[task_id]["stage"] = (f"Generating vocals with ACE-Step (round {round_no}, section {s + 1}/{n_sections}"
                                       f" [{plan.label}], take {counts[s]}/{max_takes})")
            tasks[task_id]["progress"] = _progress()
            lead = leads[s]
            src_path, src_lyrics = inst_paths[s], model_lyrics[s]
            if lead > 0:
                src_path = sections_dir / f"section_{s + 1}" / "instrumental_with_previous.wav"
                if not src_path.exists():
                    cut_window(instrumental_path, plans[s - 1].start, plan.end, src_path)
                src_lyrics = f"{model_lyrics[s - 1]}\n{model_lyrics[s]}"
            kwargs = dict(gen_kwargs, audio_duration=round(plan.duration + lead, 2))
            if reference:
                kwargs["reference_audio_path"] = reference
            try:
                ace_output = _generate_lego_take(task_id, src_path, prompt, src_lyrics,
                                                 base_seed + take_id - 1, kwargs, gen_timeout, lambda _f: None)
            except Exception as take_err:  # noqa: BLE001
                logger.warning(f"[{task_id}] section {s + 1} take {take_id} failed to generate: {take_err}")
                warnings.append(f"区間 {s + 1} のテイク {take_id} は生成に失敗したため除外しました（{str(take_err)[:120]}）。")
                state["done"] += 2
                continue
            if ace_output is None:
                return False
            state["done"] += 1
            generated.append({"take": take_id, "seed": base_seed + take_id - 1, "raw_path": ace_output,
                              "section": s, "reference": bool(reference), "lead_in": lead})
        for item in generated:
            if tasks[task_id].get("status") == "cancelled":
                return False
            s = item["section"]
            tasks[task_id]["stage"] = (f"Separating and scoring the vocal (round {round_no}, section {s + 1}/{n_sections},"
                                       f" take {item['take']})")
            tasks[task_id]["progress"] = _progress()
            scored = _score_generated(task_id, item, sections_dir / f"section_{s + 1}" / f"take_{item['take']}",
                                      plans[s].lyrics, language, warnings, lead_in_seconds=item["lead_in"])
            state["done"] += 1
            if not scored:
                continue
            scored.update(section=s + 1, reference=item["reference"], voice_similarity=None,
                          with_previous=item["lead_in"] > 0)
            if scored["score"] >= 0.3:  # a voice comparison of a take that will not be used is wasted time
                embeddings[scored["take"]] = voice_embedding(Path(scored["vocal_path"]))
                if anchor is not None:
                    sim = voice_similarity(embeddings.get(anchor["take"]), embeddings[scored["take"]])
                    scored["voice_similarity"] = round(sim, 3) if sim is not None else None
            takes.append(scored)
        _unload_whisper()
        return True

    # The guide takes sang the whole song: their part of each section competes with the takes
    # made for that section alone.
    for guide in guides or []:
        for s, plan in enumerate(plans):
            name = guide["take"].replace(" ", "_")
            piece = _guide_piece(guide, plan, sections_dir / f"section_{s + 1}" / f"{name}.wav", language)
            if piece is None:
                continue
            piece.update(take=state["next_take"], section=s + 1, reference=False, voice_similarity=None,
                         with_previous=False, guide=True)
            state["next_take"] += 1
            if piece["score"] >= 0.3:
                embeddings[piece["take"]] = voice_embedding(Path(piece["vocal_path"]))
            takes.append(piece)
    _unload_whisper()

    if not _round(1, list(range(n_sections)), per_round):
        return None
    if not takes:
        raise Exception("No usable take was produced (generation or vocal isolation failed for every take)")

    candidate = max(takes, key=lambda t: t["score"])
    if candidate["score"] >= OVERLAY_ANCHOR_MIN_SCORE:
        anchor = candidate
        anchor["anchor"] = True
        for t in takes:
            sim = voice_similarity(embeddings.get(anchor["take"]), embeddings.get(t["take"]))
            t["voice_similarity"] = round(sim, 3) if sim is not None else None
        logger.info(f"[{task_id}] anchor voice: take {anchor['take']} (section {anchor['section']}, score {anchor['score']})")
    else:
        warnings.append("基準にできる歌声が最初の一巡で得られなかったため、区間ごとの声質をそろえずに進めました。")

    round_no = 2
    pending = [s for s in range(n_sections) if anchor is None or s != anchor["section"] - 1]
    while True:
        # Round 2 covers every section but the anchor's (their round-1 takes have other voices);
        # after that only the sections still under the target.
        if round_no > 2 or anchor is None:
            pending = [s for s in range(n_sections)
                       if (_best(s + 1) is None or _effective_score(_best(s + 1)) < target)]
        pending = [s for s in pending if counts[s] < max_takes]
        if not pending:
            break
        if not _round(round_no, pending, per_round):
            return None
        round_no += 1

    chosen = _select_section_takes(takes, n_sections)
    pieces = [(plans[s], Path(t["vocal_path"])) for s, t in enumerate(chosen) if t is not None]
    if not pieces:
        raise Exception("No usable take was produced for any section")
    tasks[task_id]["stage"] = "Assembling the sections"
    assembled = assemble_stem(pieces, inst_duration, output_dir / "vocal_assembled.wav")

    # How much of the singing sits on the song's scale: information for the user, measured on
    # the takes in the mix only (see take_scoring.measure_in_key for why it does not select).
    from take_scoring import measure_in_key
    for t in chosen:
        if t is not None:
            try:
                value = measure_in_key(Path(t["vocal_path"]), gen_kwargs.get("key_scale"))
            except Exception:  # noqa: BLE001
                value = None
            t["in_key"] = round(value, 3) if value is not None else None

    # Disk: keep the best few stems of every section, delete the rest and the working files.
    for s in range(1, n_sections + 1):
        ranked = sorted((t for t in takes if t["section"] == s),
                        key=lambda t: (bool(t.get("selected")), _effective_score(t)), reverse=True)
        for t in ranked[OVERLAY_KEEP_TAKES:]:
            stem = Path(t["vocal_path"])
            try:
                if stem.parent.name.startswith("take_"):
                    shutil.rmtree(stem.parent, ignore_errors=True)
                else:
                    stem.unlink(missing_ok=True)
                    stem.with_suffix(".words.json").unlink(missing_ok=True)
            except OSError:
                pass
            t.update(vocal_path=None, vocal_url=None, pruned=True)
    for leftover in list(sections_dir.glob("*/instrumental*.wav")):
        leftover.unlink(missing_ok=True)
    shutil.rmtree(output_dir / "guides", ignore_errors=True)

    sections: List[Dict] = []
    weak: List[str] = []
    for s, t in enumerate(chosen):
        info = plans[s].to_dict()
        info.update(selected_take=t["take"] if t else None, score=t["score"] if t else None,
                    matched_lines=t.get("matched_lines") if t else None, in_key=t.get("in_key") if t else None,
                    total_lines=t.get("total_lines") if t else None, takes_generated=counts[s])
        sections.append(info)
        if t is None or (t.get("lyric_coverage") is not None and t["lyric_coverage"] < OVERLAY_WEAK_COVERAGE):
            weak.append(f"{s + 1}（{plans[s].label}）")
    if weak:
        warnings.append(
            f"区間 {'、'.join(weak)} は {max_takes} テイクまで作っても歌詞を十分に歌えませんでした。"
            "歌詞のタグに開始時刻を書いて区間の位置を合わせる（例: [Verse 2 @0:45]）か、その区間の歌詞の量を見直してください。")
    separators = sorted({t["separator"] for t in chosen if t})
    return {"takes": takes, "vocal_path": assembled, "separator": " / ".join(separators),
            "selected_take": None, "sections": sections}


def run_vocal_overlay_task(task_id: str, instrumental_path: Path, req: VocalOverlayRequest):
    """Generate AI singing for an instrumental, keeping the ORIGINAL instrumental
    as the exact mix base.

    Pipeline:
      1. ACE-Step 'lego' generates the vocal track `takes` times with different seeds.
      2. Each take's vocal stem is isolated (the model sometimes adds accompaniment of its own)
         and scored: how much of the lyrics is sung, accompaniment bleed, time spent singing.
      3. Optional: Seed-VC converts the best take's timbre to a user-supplied reference
         voice, keeping the AI-composed melody/pitch intact (f0_condition=True).
      4. The best take is laid onto the ORIGINAL uploaded instrumental (never re-rendered).
    """
    import random
    from overlay_sections import beat_times_of, plan_sections, strip_time_tags

    try:
        start_t = time.time()
        tasks[task_id]["status"] = "processing"
        tasks[task_id]["progress"] = 2
        tasks[task_id]["stage"] = "Analyzing instrumental (BPM/key)"

        language = req.language
        prompt = req.prompt
        # Japanese lyric preprocessing: only the text sent to ACE-Step changes; the result
        # keeps both versions so the UI can show what was sung.
        # Section start times written in the tags ("[Verse 1 @0:15]") are for the planner only.
        lyrics_original = strip_time_tags(req.lyrics)
        lyric_changes: List[str] = []
        normalize_ja = req.normalize_lyrics and (language or "").lower().startswith("ja")

        def _model_lyrics(text: str, changes: Optional[List[str]] = None) -> str:
            if not (normalize_ja and text.strip()):
                return text
            try:
                normalized = normalize_lyrics(
                    text, particles=True, numbers=True,
                    kana=(req.lyrics_script == "kana"), romaji=(req.lyrics_script == "romaji"))
            except Exception as norm_err:  # noqa: BLE001 - never block generation on preprocessing
                logger.warning(f"[{task_id}] Lyrics normalization skipped: {norm_err}")
                return text
            if changes is not None:
                changes.extend(normalized.changes)
            return normalized.text

        lyrics = _model_lyrics(lyrics_original, lyric_changes)
        logger.info(f"[{task_id}] Lyrics prepared (script={req.lyrics_script}, changes={len(lyric_changes)})")

        # Tempo, key and length of the instrumental go into the request metadata so the
        # generated track is described as belonging to this song.
        inst_bpm, inst_key, inst_duration = analyze_music_profile(instrumental_path)
        logger.info(f"[{task_id}] Instrumental profile: bpm={inst_bpm}, key={inst_key}, duration={inst_duration}")

        # This pipeline always runs the BASE model; turbo-oriented defaults from the
        # frontend (8 steps, shift=1.0) leave the output under-denoised and vocals
        # never materialize. Clamp to base-sane sampling values.
        inference_steps = req.inference_steps
        shift = req.shift
        if inference_steps < 16:
            logger.info(f"[{task_id}] inference_steps={inference_steps} too low for base model, raising to 32")
            inference_steps = 32
        if shift <= 1.0:
            shift = 3.0

        gen_kwargs = dict(
            # lego runs at full strength. Lower values hand the last diffusion steps to the
            # text2music instruction; 0.5 / 0.8 / 1.0 measured the same on 2026-11-15, so the
            # official value is used and the request field is ignored.
            audio_cover_strength=1.0,
            vocal_language=language,
            inference_steps=inference_steps,
            guidance_scale=req.guidance_scale,
            shift=shift,
            infer_method=req.infer_method,
            audio_duration=inst_duration if inst_duration and inst_duration > 0 else -1,
            bpm=inst_bpm,
            key_scale=inst_key,
            thinking=req.thinking,
        )
        # A 40 s take generates in about 12 s on the RTX 3060; the ceiling is generous because
        # the first request also loads the model.
        gen_timeout = max(900, int((inst_duration or 240) * 8))

        n_takes = max(1, min(OVERLAY_MAX_TAKES, int(req.takes)))
        if req.seed is not None and int(req.seed) >= 0:
            base_seed = int(req.seed)
        else:
            base_seed = random.randrange(2 ** 31 - 1000)
        output_dir = OVERLAY_DIR / task_id
        output_dir.mkdir(parents=True, exist_ok=True)

        warnings: List[str] = []
        plans: List = []
        if req.mode == "sections" and lyrics_original.strip() and inst_duration:
            beats = beat_times_of(instrumental_path)
            plans = plan_sections(req.lyrics, inst_duration, beats)
            if len(plans) < 2:
                plans = []  # one section is the whole song: nothing to split

        guides: List[Dict] = []
        placement = "lyrics"
        if plans:
            n_guides = max(0, min(4, int(req.guide_takes)))
            if n_guides and inst_duration > OVERLAY_GUIDE_MAX_SECONDS:
                n_guides = 0
                warnings.append(
                    f"曲が {round(OVERLAY_GUIDE_MAX_SECONDS / 60)} 分を超えるため、下歌による区間の位置決めを省きました"
                    "（区間は歌詞の量から割り振っています。ずれる場合はタグに開始時刻を書いてください）。")
            if n_guides:
                found = _overlay_guides(task_id, instrumental_path, prompt, lyrics, lyrics_original, language,
                                        gen_kwargs, gen_timeout, n_guides, base_seed, output_dir, warnings)
                if found is None:
                    return  # cancelled
                guides = found
            # The guide that placed the most lyric lines decides where the sections are.
            n_lines = sum(p.n_lines for p in plans)
            best_guide = max(guides, key=lambda g: (len(g["line_times"]), g["score"]), default=None)
            if best_guide and len(best_guide["line_times"]) * 2 >= n_lines:
                guided = plan_sections(req.lyrics, inst_duration, beats, line_times=best_guide["line_times"])
                if len(guided) >= 2:
                    plans, placement = guided, "guide"
            elif n_guides:
                warnings.append("下歌で歌詞の位置を十分に読み取れなかったため、区間は歌詞の量から割り振りました。")
            logger.info(f"[{task_id}] {len(plans)} sections (placed by {placement}): "
                        + ", ".join(f"{p.label} {p.start:.1f}-{p.end:.1f}s" for p in plans))
            outcome = _overlay_sections(task_id, plans, instrumental_path, prompt, language, gen_kwargs,
                                        gen_timeout, req, base_seed, output_dir, warnings, inst_duration,
                                        _model_lyrics, guides)
            if outcome is not None:
                outcome["placement"] = placement
        else:
            outcome = _overlay_whole(task_id, instrumental_path, prompt, lyrics, lyrics_original, language,
                                     gen_kwargs, gen_timeout, n_takes, base_seed, output_dir, warnings)
        if outcome is None:
            return  # cancelled
        takes = outcome["takes"]
        vocals_stem = outcome["vocal_path"]

        # 3) Optional voice conversion: swap the AI draft's synthetic timbre for a
        # user-supplied reference voice. Best-effort - if it fails, keep singing with
        # the AI draft's own timbre rather than failing the whole task, but tell the
        # user via result["warnings"] (a silent fallback looks like a successful conversion).
        vocal_for_mix = vocals_stem
        vc_applied = False
        if req.use_voice_conversion and req.reference_audio_path:
            ref_path = Path(req.reference_audio_path)
            if ref_path.exists():
                tasks[task_id]["progress"] = 64
                tasks[task_id]["stage"] = "Converting vocal to reference voice"
                try:
                    converted = run_seed_vc_conversion(
                        source_path=vocals_stem,
                        reference_path=ref_path,
                        output_dir=output_dir / "voice_conversion",
                        diffusion_steps=req.vc_diffusion_steps,
                        f0_condition=True,
                        auto_f0_adjust=False,
                        pitch_shift=req.vc_pitch_shift,
                        # Conversion time scales with track length, like generation above;
                        # a flat cap would turn slow-but-successful runs into fallbacks.
                        timeout=gen_timeout,
                    )
                    if converted and converted.exists():
                        vocal_for_mix = converted
                        vc_applied = True
                    else:
                        logger.warning(f"[{task_id}] Voice conversion produced no output; using AI draft vocal timbre.")
                        warnings.append("声質変換の出力が得られなかったため、AI の歌声のまま仕上げました。")
                except Exception as vc_err:
                    logger.warning(f"[{task_id}] Voice conversion failed, falling back to AI draft vocal: {vc_err}")
                    # str(CalledProcessError) is the whole command line; show the last stderr line instead.
                    detail = getattr(vc_err, "stderr", None)
                    reason = detail.strip().splitlines()[-1] if isinstance(detail, str) and detail.strip() \
                        else type(vc_err).__name__
                    warnings.append(f"声質変換に失敗したため、AI の歌声のまま仕上げました（{reason}）。")
            else:
                logger.warning(f"[{task_id}] Reference audio not found: {req.reference_audio_path}; skipping voice conversion.")
                warnings.append("参照音声が見つからなかったため、声質変換をせずに AI の歌声のまま仕上げました。")

        tasks[task_id]["progress"] = 78
        tasks[task_id]["stage"] = "Mixing onto original instrumental"

        # 4) Overlay the vocal onto the ORIGINAL instrumental (untouched base).
        _mix_overlay(vocal_for_mix, instrumental_path, output_dir, req.vocal_gain, req.master)

        public_takes = [{key: value for key, value in t.items() if key != "vocal_path"} for t in takes]
        result = {
            **_overlay_urls(task_id),
            "processing_time": round(time.time() - start_t, 2),
            "format": "mp3",
            "bitrate": "320k",
            "voice_conversion_applied": vc_applied,
            "separator": outcome["separator"],
            "lyrics_used": lyrics,
            "lyrics_original": lyrics_original,
            "lyrics_changes": lyric_changes,
            "takes": public_takes,
            "selected_take": outcome["selected_take"],
            "mode": "sections" if outcome["sections"] else "whole",
            "sections": outcome["sections"],
            "section_placement": outcome.get("placement"),
            "matched_lines": sum(t.get("matched_lines") or 0 for t in takes if t.get("selected")),
            "total_lines": sum(t.get("total_lines") or 0 for t in takes if t.get("selected")),
            "warnings": warnings,
        }
        # What a later "use another take" needs (see /vocals-overlay/{task_id}/select-take).
        (output_dir / "overlay.json").write_text(json.dumps({
            "instrumental_path": str(instrumental_path), "vocal_gain": req.vocal_gain, "master": req.master,
            "takes": takes, "result": result, "duration": inst_duration,
        }, ensure_ascii=False, indent=1), encoding="utf-8")

        tasks[task_id]["status"] = "completed"
        tasks[task_id]["progress"] = 100
        tasks[task_id]["result"] = result
    except Exception as e:
        logger.error(f"Vocal overlay failed for {task_id}: {e}")
        import traceback
        logger.error(traceback.format_exc())
        tasks[task_id]["status"] = "failed"
        tasks[task_id]["error"] = str(e)


# Endpoints
@router.post("/upload-source")
async def acestep_upload_source(file: UploadFile = File(...)):
    # Legacy wrapper
    try:
        # P2: Handle None content_type
        content_type = file.content_type or ""
        # P1: Preserve original extension or guess from content type
        orig_ext = Path(file.filename or "").suffix
        if not orig_ext:
            if "audio/mpeg" in content_type:
                ext = ".mp3"
            elif "audio/wav" in content_type or "audio/x-wav" in content_type:
                ext = ".wav"
            else:
                ext = ".mp3" # Default fallback
        else:
            ext = orig_ext

        file_id = str(uuid.uuid4())
        filename = f"{file_id}{ext}"
        filepath = ACESTEP_SOURCE_DIR / filename
        with open(filepath, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        return {"status": "success", "path": str(filepath.resolve())}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/download-url")
async def acestep_download_url(request: Request):
    # Legacy wrapper
    body = await request.json()
    url = body.get("url")
    if not url: raise HTTPException(status_code=400, detail="URL is required")
    try:
        final_path = await download_audio_from_url(url, ACESTEP_SOURCE_DIR)
        return {"path": str(final_path.resolve())}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

from urllib.parse import quote

def normalize_acestep_audio_url(raw_url: str) -> str:
    """
    Normalize ACE-Step audio output into playable absolute URL.
    Supports: http://..., /v1/audio?path=..., and local filesystem paths.
    """
    if not raw_url:
        return ""

    raw_url = str(raw_url).strip()
    base_url = getattr(settings, "acestep_api_url", "http://127.0.0.1:8101").rstrip("/")

    if raw_url.startswith(("http://", "https://", "/outputs/", "/uploads/")):
        return raw_url


    if raw_url.startswith("/v1/audio"):
        return f"{base_url}{raw_url}"

    if raw_url.startswith("v1/audio"):
        return f"{base_url}/{raw_url}"

    # Windows absolute path or normal filesystem path
    if re.match(r"^[A-Za-z]:\\", raw_url) or raw_url.startswith("/"):
        return f"{base_url}/v1/audio?path={quote(raw_url, safe='')}"

    # Fallback: treat as ACE-Step audio path
    return f"{base_url}/v1/audio?path={quote(raw_url, safe='')}"

@router.post("/generate")
async def acestep_generate(request: AceStepRequest):
    # Handle source audio localization
    if request.src_audio_path:
        if request.src_audio_path.startswith("http"):
            parsed = urlparse(request.src_audio_path)
            # Resolve relative to backend if local
            if parsed.netloc == "localhost:8100" or not parsed.netloc:
                local_path = resolve_web_path(parsed.path)
                if local_path and os.path.exists(local_path):
                    request.src_audio_path = str(local_path)
        elif not os.path.isabs(request.src_audio_path):
            # Try to resolve as local relative path
            local_path = settings.upload_dir / request.src_audio_path
            if os.path.exists(local_path):
                request.src_audio_path = str(local_path)

    # Handle reference audio localization
    if request.reference_audio_path:
        if request.reference_audio_path.startswith("http"):
            parsed = urlparse(request.reference_audio_path)
            if parsed.netloc == "localhost:8100" or not parsed.netloc:
                local_path = resolve_web_path(parsed.path)
                if local_path and os.path.exists(local_path):
                    request.reference_audio_path = str(local_path)
        elif not os.path.isabs(request.reference_audio_path):
            local_path = settings.upload_dir / request.reference_audio_path
            if os.path.exists(local_path):
                request.reference_audio_path = str(local_path)

    logger.info(f"Starting ACE-Step generation: model={request.model}, type={request.task_type}, prompt={request.prompt[:50]}...")
    result = acestep_service.release_task(
        request.prompt, request.lyrics, thinking=request.thinking,
        inference_steps=request.inference_steps, batch_size=request.batch_size,
        audio_duration=request.duration, vocal_language=request.language,
        model=request.model, sample_mode=request.sample_mode,
        sample_query=request.sample_query, seed=request.seed,
        task_type=request.task_type, audio_cover_strength=request.audio_cover_strength,
        repainting_start=request.repainting_start, repainting_end=request.repainting_end,
        src_audio_path=request.src_audio_path, use_adg=request.use_adg,
        reference_audio_path=request.reference_audio_path, track_name=request.track_name,
        shift=request.shift, infer_method=request.infer_method,
        guidance_scale=request.guidance_scale,
        bpm=request.bpm, key_scale=request.key_scale, time_signature=request.time_signature
    )
    if "error" in result and result["error"]:
        logger.error(f"ACE-Step generation error: {result['error']}")
        # P2: Use 503 if starting up or explicitly specified by service
        status_code = result.get("code", 500)
        if "starting up" in result["error"].lower() or "loading" in result["error"].lower():
            status_code = 503
        raise HTTPException(status_code=status_code, detail=result["error"])
    
    # Normalize response shape for frontend
    # Expected: { "task_id": "..." }
    task_id = result.get("task_id") or (result.get("data", {}) if isinstance(result.get("data"), dict) else {}).get("task_id")
    logger.info(f"ACE-Step task created: {task_id}")
    
    return {
        "task_id": task_id,
        "data": result.get("data") if isinstance(result.get("data"), dict) else result,
        "raw": result
    }

@router.post("/minimax/generate")
async def generate_minimax(request: MinimaxRequest):
    from minimax_service import generate_music_minimax
    try:
        return generate_music_minimax(request.lyrics, request.prompt)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/status/{task_id}")
async def get_acestep_status(task_id: str):
    """
    Get the status of an ACE-Step task with normalized output files.
    Robustly handles JSON string, list, and dictionary result formats.
    """
    result = acestep_service.query_result(task_id)
    
    if not result:
        # Check local task store fallback
        if task_id in tasks:
            result = tasks[task_id]
        else:
            raise HTTPException(status_code=404, detail="Task not found")
    
    # Map status from external service (raw_status is int) or local (status is str)
    raw_status = result.get("status")
    if isinstance(raw_status, int):
        if raw_status == 1:
            status = "completed"
        elif raw_status in [-1, 2]:
            status = "failed"
        else:
            status = "processing"
    else:
        status = raw_status or "processing"

    
    # Normalize output files for frontend
    output_files = []

    if status == "completed":
        res_data = result.get("result")

        if isinstance(res_data, str):
            try:
                res_data = json.loads(res_data)
            except Exception:
                try:
                    res_data = ast.literal_eval(res_data)
                except Exception as e:
                    logger.warning(f"Failed to parse ACE-Step result: {e}, raw={res_data[:500] if isinstance(res_data, str) else res_data}")

        files = []

        if isinstance(res_data, list):
            files = res_data

        elif isinstance(res_data, dict):
            # Check for nested result first
            if "result" in res_data:
                nested = res_data["result"]
                if isinstance(nested, list):
                    files = nested
                elif isinstance(nested, dict):
                    files = [nested]
                elif isinstance(nested, str):
                    try:
                        nested = json.loads(nested)
                    except Exception:
                        try:
                            nested = ast.literal_eval(nested)
                        except Exception:
                            nested = None
                    if isinstance(nested, list):
                        files = nested
                    elif isinstance(nested, dict):
                        files = [nested]

            if not files and "data" in res_data:
                data = res_data["data"]

                if isinstance(data, list):
                    files = data
                elif isinstance(data, dict):
                    files = (
                        data.get("output_files")
                        or data.get("files")
                        or data.get("audios")
                        or []
                    )

            elif "files" in res_data:
                files = res_data.get("files") or []

            elif "merged_url" in res_data:
                files = [{"url": res_data["merged_url"], "label": "Merged Output"}]

            elif "vocals_url" in res_data:
                files = [{"url": res_data["vocals_url"], "label": "Vocals", "type": "vocals"}]
                if "instrumental_url" in res_data:
                    files.append({"url": res_data["instrumental_url"], "label": "Instrumental", "type": "instrumental"})
            
            else:
                # Single dict output case
                files = [res_data]

        # Step 1: Initial normalization (convert everything to dicts with labels)
        for f in files:
            raw = None
            label = "Generated Audio"
            file_type = None

            if isinstance(f, str):
                raw = f
            elif isinstance(f, dict):
                raw = (
                    f.get("url")
                    or f.get("file")
                    or f.get("audio_url")
                    or f.get("audio")
                    or f.get("path")
                    or f.get("output")
                )
                label = f.get("label") or f.get("name") or f.get("filename") or label
                file_type = f.get("type")

            if raw:
                item = {
                    "url": normalize_acestep_audio_url(str(raw)),
                    "label": label
                }
                if file_type:
                    item["type"] = file_type
                output_files.append(item)

        # Step 2: Localization (Copy to local outputs folder to prevent link expiration)
        task_output_dir = ACESTEP_LOCAL_DIR / task_id
        localized_results = []
        
        for idx, item in enumerate(output_files):
            url = item["url"]
            actual_path = None
            if "path=" in url:
                try:
                    actual_path = url.split("path=")[1]
                    actual_path = unquote(actual_path)
                except: pass
            elif url.startswith("/") or re.match(r"^[A-Za-z]:\\", url):
                actual_path = url
            
            if actual_path and os.path.exists(actual_path):
                try:
                    task_output_dir.mkdir(parents=True, exist_ok=True)
                    src_path = Path(actual_path)
                    src_ext = src_path.suffix.lower()
                    
                    local_filename = f"generated_{idx}.mp3"
                    local_dest = task_output_dir / local_filename
                    
                    if not local_dest.exists():
                        if src_ext == ".mp3":
                            shutil.copy2(src_path, local_dest)
                        else:
                            try:
                                transcode_to_mp3(src_path, local_dest)
                            except Exception as trans_err:
                                # P1: Don't fake .mp3 if transcode fails. Outer catch will handle.
                                logger.error(f"Transcode failed during localization: {trans_err}")
                                raise
                    
                    item["url"] = f"/outputs/acestep_generated/{task_id}/{local_filename}"
                    item["format"] = local_filename.split(".")[-1]
                except Exception as e:
                    logger.error(f"Failed to localize file {actual_path}: {e}")
            
            localized_results.append(item)
            
        output_files = localized_results

        if not output_files:
            logger.error(f"ACE-Step completed but no output files parsed. task_id={task_id}")

    logger.debug(f"Task {task_id} status: {status}, files: {len(output_files)}")

    # Pass real generation progress through to the UI (ACE-Step reports 0..1).
    if status == "completed":
        progress_pct = 100
    else:
        try:
            progress_pct = int(max(0.0, min(1.0, float(result.get("progress") or 0.0))) * 100)
        except (TypeError, ValueError):
            progress_pct = 0

    return {
        "task_id": task_id,
        "status": status,
        "progress": progress_pct,
        "stage": result.get("stage"),
        "output_files": output_files,
        "result": result.get("result"),
        "error": result.get("error")
    }

@router.post("/separate")
async def acestep_separate(background_tasks: BackgroundTasks, file: UploadFile = File(...)):
    try:
        # Save uploaded file
        ext = Path(file.filename or "").suffix or ".mp3"
        file_id = str(uuid.uuid4())
        filepath = ACESTEP_SOURCE_DIR / f"sep_input_{file_id}{ext}"
        with open(filepath, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
            
        task_id = f"sep_{uuid.uuid4().hex[:8]}"
        tasks[task_id] = {"status": "processing", "progress": 0, "type": "separation"}
        background_tasks.add_task(run_separation_task, task_id, filepath)
        return {"task_id": task_id}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/separate-url")
async def acestep_separate_url(request: SeparateRequest, background_tasks: BackgroundTasks):
    try:
        # Handle source audio localization
        file_url = request.file_url
        if file_url.startswith("http"):
            parsed = urlparse(file_url)
            if parsed.netloc == "localhost:8100" or not parsed.netloc:
                local_path = resolve_web_path(parsed.path)
            else:
                local_path = await download_audio_from_url(file_url, ACESTEP_SOURCE_DIR)
        else:
            local_path = resolve_web_path(file_url)
            
        if not local_path or not local_path.exists():
            raise HTTPException(status_code=404, detail="Audio file not found")
            
        task_id = f"sep_{uuid.uuid4().hex[:8]}"
        tasks[task_id] = {"status": "processing", "progress": 0, "type": "separation"}
        background_tasks.add_task(run_separation_task, task_id, local_path)
        return {"task_id": task_id}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Separate URL error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/voice-convert")
async def acestep_voice_convert(
    background_tasks: BackgroundTasks,
    instrumental_url: str = Form(...),
    vocals_url: str = Form(...),
    reference_audio: UploadFile = File(...),
    original_url: Optional[str] = Form(None),
    diffusion_steps: int = Form(50),
    f0_condition: bool = Form(True),
    auto_f0_adjust: bool = Form(False),
    pitch_shift: int = Form(0)
):
    try:
        inst_path = resolve_web_path(instrumental_url)
        vox_path = resolve_web_path(vocals_url)
        orig_path = resolve_web_path(original_url) if original_url else None
        
        if not inst_path or not inst_path.exists():
            raise HTTPException(status_code=404, detail="Instrumental file not found")
        if not vox_path or not vox_path.exists():
            raise HTTPException(status_code=404, detail="Vocals file not found")
        if orig_path and not orig_path.exists():
            orig_path = None
        
        ref_suffix = Path(reference_audio.filename or "").suffix or ".wav"
        ref_path = ACESTEP_SOURCE_DIR / f"ref_{uuid.uuid4().hex[:8]}{ref_suffix}"
        with open(ref_path, "wb") as buffer:
            shutil.copyfileobj(reference_audio.file, buffer)
            
        task_id = f"vc_{uuid.uuid4().hex[:8]}"
        tasks[task_id] = {"status": "processing", "progress": 0, "type": "voice_conversion"}
        
        background_tasks.add_task(
            run_voice_conversion_task, 
            task_id, inst_path, vox_path, ref_path, orig_path,
            diffusion_steps, f0_condition, auto_f0_adjust, pitch_shift
        )
        return {"task_id": task_id}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/generate-vocals-overlay")
async def acestep_generate_vocals_overlay(request: VocalOverlayRequest, background_tasks: BackgroundTasks):
    """Add AI singing to an instrumental while keeping the original instrumental
    byte-exact as the mix base. Returns a task_id polled via /task/{task_id}."""
    raw = request.instrumental_url
    inst_path = None
    if raw:
        if os.path.isabs(raw) and os.path.exists(raw):
            inst_path = Path(raw)
        else:
            inst_path = resolve_web_path(raw)

    if not inst_path or not inst_path.exists():
        raise HTTPException(
            status_code=404,
            detail="Instrumental audio not found. Upload or provide the instrumental first."
        )

    task_id = f"ov_{uuid.uuid4().hex[:8]}"
    tasks[task_id] = {"status": "processing", "progress": 0, "type": "vocal_overlay"}
    background_tasks.add_task(run_vocal_overlay_task, task_id, inst_path, request)
    return {"task_id": task_id}


class SelectTakeRequest(BaseModel):
    take: int


@router.post("/vocals-overlay/{task_id}/select-take")
def acestep_overlay_select_take(task_id: str, request: SelectTakeRequest):
    """Re-mix a finished 歌付与 with another of its takes (the automatic pick is only a score).

    The stored stem of that take is laid onto the original instrumental again; nothing is
    regenerated. Voice conversion is not re-applied: the take is mixed with its own timbre.
    """
    if not OVERLAY_TASK_ID.match(task_id):
        raise HTTPException(status_code=404, detail="Task not found")
    output_dir = OVERLAY_DIR / task_id
    meta_path = output_dir / "overlay.json"
    if not meta_path.exists():
        raise HTTPException(status_code=404, detail="This task has no stored takes")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    chosen = next((t for t in meta["takes"] if t["take"] == request.take), None)
    if chosen is None:
        raise HTTPException(status_code=404, detail=f"Take {request.take} not found")
    if not chosen.get("vocal_path"):
        raise HTTPException(status_code=410, detail="The audio of this take was not kept (only the best takes of each section are)")
    vocal_path, instrumental_path = Path(chosen["vocal_path"]), Path(meta["instrumental_path"])
    if not vocal_path.exists() or not instrumental_path.exists():
        raise HTTPException(status_code=410, detail="The stored audio of this take is no longer available")
    sections = meta["result"].get("sections")
    try:
        if sections:
            # Only the section this take belongs to changes; the stem is assembled again.
            from overlay_sections import SectionPlan, assemble_stem
            for t in meta["takes"]:
                if t["section"] == chosen["section"]:
                    t["selected"] = t["take"] == request.take
            pieces = []
            for sec in sections:
                picked = next((t for t in meta["takes"] if t["section"] == sec["section"] and t.get("selected")), None)
                if picked is None:
                    continue
                if not Path(picked["vocal_path"]).exists():
                    raise HTTPException(status_code=410, detail="The stored audio of a section is no longer available")
                pieces.append((SectionPlan(index=sec["section"] - 1, start=sec["start"], end=sec["end"],
                                           lyrics=sec["lyrics"], n_lines=sec["n_lines"], label=sec["label"]),
                               Path(picked["vocal_path"])))
                if sec["section"] == chosen["section"]:
                    sec.update(selected_take=picked["take"], score=picked["score"], in_key=picked.get("in_key"),
                               matched_lines=picked.get("matched_lines"), total_lines=picked.get("total_lines"))
            vocal_path = assemble_stem(pieces, meta["duration"], output_dir / "vocal_assembled.wav")
        else:
            for t in meta["takes"]:
                t["selected"] = t["take"] == request.take
        _mix_overlay(vocal_path, instrumental_path, output_dir, meta["vocal_gain"], meta["master"])
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Re-mix of {task_id} with take {request.take} failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

    result = dict(meta["result"])
    result.update(_overlay_urls(task_id))
    result["takes"] = [{key: value for key, value in t.items() if key != "vocal_path"} for t in meta["takes"]]
    if sections:
        result["sections"] = sections
        result["matched_lines"] = sum(t.get("matched_lines") or 0 for t in meta["takes"] if t.get("selected"))
    else:
        result["selected_take"] = request.take
        result["separator"] = chosen["separator"]
    if result.get("voice_conversion_applied"):
        result["voice_conversion_applied"] = False
        result["warnings"] = list(result.get("warnings", [])) + [
            "テイクを差し替えたため、声質変換はかかっていません（このテイク本来の歌声です）。"]
    meta["result"] = result
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    if task_id in tasks:
        tasks[task_id]["result"] = result
    return result

class ResingRequest(BaseModel):
    # 歌っている区間で、歌を伴奏よりどれだけ上に置くか (dB)
    vocal_level_db: float = 3.0


@router.post("/vocals-overlay/{task_id}/resing")
def acestep_overlay_resing(task_id: str, request: ResingRequest):
    """Re-sing a finished 歌付与 with the DiffSinger voice (CPU only; see server/resing.py).

    The selected takes lend their melody and timing; the lyrics are sung as written.
    The result is kept beside the original mix (resing/), which stays untouched.
    """
    if not OVERLAY_TASK_ID.match(task_id):
        raise HTTPException(status_code=404, detail="Task not found")
    output_dir = OVERLAY_DIR / task_id
    if not (output_dir / "overlay.json").exists():
        raise HTTPException(status_code=404, detail="This task has no stored takes")
    if not -6.0 <= request.vocal_level_db <= 9.0:
        raise HTTPException(status_code=400, detail="vocal_level_db は -6 〜 9 の範囲です")
    import resing
    from routers.svs import svs_service
    if not svs_service.voice.is_ready():
        raise HTTPException(status_code=409, detail="DiffSinger の音源が導入されていません（Vocal Studio の案内を参照）。")
    return resing.start(task_id, output_dir, svs_service.voice,
                        voice_name=settings.diffsinger_voice_name,
                        range_low=settings.diffsinger_range_low, range_high=settings.diffsinger_range_high,
                        expressiveness=settings.diffsinger_expressiveness, level_db=request.vocal_level_db)


@router.get("/vocals-overlay/{task_id}/resing")
def acestep_overlay_resing_status(task_id: str):
    """Progress / result of the re-sing; {"status": "none"} when it has never been run."""
    if not OVERLAY_TASK_ID.match(task_id):
        raise HTTPException(status_code=404, detail="Task not found")
    import resing
    return resing.status(task_id, OVERLAY_DIR / task_id)


class AnalyzeProfileRequest(BaseModel):
    """Estimate BPM / key / duration of an audio file (for metadata locking)."""
    audio_path: Optional[str] = None
    url: Optional[str] = None


@router.post("/analyze-profile")
async def acestep_analyze_profile(request: AnalyzeProfileRequest):
    """Analyze an uploaded/downloaded audio source and return its musical profile.
    The frontend uses this to auto-fill BPM / key so the LM plan matches the source."""
    try:
        audio_path = None
        if request.audio_path:
            if os.path.isabs(request.audio_path) and os.path.exists(request.audio_path):
                audio_path = Path(request.audio_path)
            else:
                audio_path = resolve_web_path(request.audio_path)
        elif request.url:
            audio_path = await download_audio_from_url(request.url, ACESTEP_SOURCE_DIR)

        if not audio_path or not Path(audio_path).exists():
            raise HTTPException(status_code=404, detail="Audio file not found")

        bpm, key_scale, duration = analyze_music_profile(Path(audio_path))
        return {
            "bpm": bpm,
            "key_scale": key_scale,
            "duration": round(duration, 2) if duration else None,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/extract-lyrics")
async def acestep_extract_lyrics(request: ExtractLyricsRequest):
    try:
        audio_path = None
        if request.url:
            audio_path = await download_audio_from_url(request.url, ACESTEP_SOURCE_DIR)
        elif request.audio_path:
            audio_path = resolve_web_path(request.audio_path)
            
        if not audio_path or not audio_path.exists():
            raise HTTPException(status_code=404, detail="Audio file not found")
            
        import whisper_service
        result = whisper_service.get_whisper_service().transcribe(str(audio_path), language=request.language)
        return {"lyrics": result.get("text", ""), "segments": result.get("segments", [])}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/llm-proxy")
async def acestep_llm_proxy(request: Request):
    body = await request.json()
    import gemini_service
    return await gemini_service.llm_proxy(body)

@router.post("/analyze")
async def acestep_analyze(request: AnalyzeRequest):
    fs_path = resolve_web_path(request.file_path)
    if not fs_path.exists(): raise HTTPException(status_code=404, detail="File not found")
    import audio_analysis
    return audio_analysis.get_analyzer().analyze(str(fs_path))

@router.post("/clap/search")
async def acestep_clap_search(request: CLAPSearchRequest):
    fs_path = resolve_web_path(request.file_path)
    if not fs_path.exists(): raise HTTPException(status_code=404, detail="File not found")
    import clap_service
    return clap_service.get_clap_service().search_by_text(str(fs_path), request.query, window_sec=request.window_sec, top_k=request.top_k)

@router.get("/clap/presets")
async def get_clap_presets():
    """Return standard presets for CLAP search from service"""
    import clap_service
    presets = clap_service.get_clap_service().get_preset_queries()
    return {"presets": presets}

@router.post("/post-process")
async def acestep_post_process(request: PostProcessRequest):
    try:
        local_path = resolve_web_path(request.file_url)
        if not local_path.exists():
            raise HTTPException(status_code=404, detail="File not found")
            
        y, sr = librosa.load(str(local_path), sr=None, mono=False)
        
        # P2: Auto Trim (Simple silence removal)
        if request.auto_trim:
            y, _ = librosa.effects.trim(y, top_db=30)

        # P1: Fade out (Clamped to avoid crash for short audio)
        total_samples = y.shape[-1] if y.ndim > 1 else len(y)
        fade_samples = min(int(request.fade_duration * sr), total_samples)
        
        if fade_samples > 0:
            fade_curve = np.linspace(1.0, 0.0, fade_samples) ** 2
            if y.ndim > 1:
                # Multiply fade curve across all channels
                y[:, -fade_samples:] *= fade_curve[np.newaxis, :]
            else:
                y[-fade_samples:] *= fade_curve
            
        processed_wav = MERGED_DIR / f"proc_{uuid.uuid4().hex[:8]}.wav"
        sf.write(str(processed_wav), y.T if y.ndim > 1 else y, sr)

        processed_mp3 = transcode_to_mp3(processed_wav)
        
        return {
            "status": "success", 
            "url": f"/outputs/merged/{processed_mp3.name}",
            "wav_url": f"/outputs/merged/{processed_wav.name}"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

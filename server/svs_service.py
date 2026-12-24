"""Vocal Studio のサービス層 — 楽譜どおりに歌わせる歌声合成 (SVS) でインストに歌を付ける。

    インスト音源
      → SheetSage2 で旋律・拍・小節・構成を採譜 (原曲の絶対時刻つき。結果は音源ごとに再利用)
      → 歌詞をモーラに分け、小節の枠へ割り当てて歌メロを作る (svs_melody)
      → DiffSinger 音源で歌わせる (diffsinger_engine。CPU)
      → 元インストは加工せず、歌だけを重ねる

生成モデルに歌わせる経路 (ACE-Step lego / YuE2) と違い、音符の時刻が原曲の採譜から来るので
歌は最初から原曲に同期し、発音も音素単位で指定どおりになる。歌声の分離 (Demucs) も要らない。
"""
import asyncio
import hashlib
import json
import logging
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import librosa
import soundfile as sf

from core.config import settings
from core.jobs import find_job
from core.state import tasks
from diffsinger_engine import DiffSingerNotInstalled, DiffSingerVoice
from svs_lyrics import LyricsError, has_reader, parse_lyrics
from svs_melody import MelodyError, load_sheetsage, plan_vocal_line
from yue2_service import Yue2NotInstalled, yue2_service

logger = logging.getLogger(__name__)

MELODY_SOURCES = ("auto", "instrumental", "vocal")
# 歌声 (有声区間の RMS) を伴奏よりどれだけ前に出すか。合成歌声は伴奏に埋もれやすく、
# 同じレベルだと聞き取れなかった (2026-07 の検証で +4dB を採用)。
DEFAULT_VOCAL_LEVEL_DB = 4.0
DEFAULT_PRESENCE_DB = 4.0


class _Cancelled(Exception):
    pass


class SVSService:
    def __init__(self, upload_dir: str, output_dir: str):
        self.upload_dir = Path(upload_dir)
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        # The app-wide store, so that cancelling also reaches the transcription process
        # (yue2_service watches it) and finished jobs survive a restart.
        self.tasks: Dict[str, Any] = tasks
        self._transcribing = threading.Lock()
        self.voice = DiffSingerVoice(settings.diffsinger_voicebank_dir, settings.diffsinger_vocoder_path)

    def health(self) -> Dict[str, Any]:
        """UI が生成前に出す導入状況。"""
        return {
            "voice_ready": self.voice.is_ready(),
            "voice_name": settings.diffsinger_voice_name,
            "voice_missing": self.voice.missing_files(),
            "sheetsage2_ready": yue2_service.install_state()["sheetsage2_ready"],
            "kanji_reader": has_reader(),
        }

    def is_cancelled(self, task_id: str) -> bool:
        """Helper to check if a task is cancelled."""
        return self.tasks.get(task_id, {}).get("status") == "cancelled"

    def _stage(self, task_id: str, status: str, progress: int, stage: str) -> None:
        """工程の境界。キャンセル済みならここで抜ける (終了状態を上書きしない)。"""
        if self.is_cancelled(task_id):
            raise _Cancelled()
        self.tasks[task_id].update({"status": status, "progress": progress, "stage": stage})

    # ── 採譜 (音源ごとに 1 回) ───────────────────────────────────────────────
    def _transcription_dir(self, audio_path: Path, task_id: Optional[str] = None) -> Path:
        """SheetSage2 の出力フォルダ。同じ音源は内容のハッシュで引き当てて再採譜しない
        (歌詞だけ直して作り直すとき、GPU を使う採譜を飛ばせる)。"""
        digest = hashlib.sha1()
        with open(audio_path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        name = digest.hexdigest()[:16]
        # 上限より長い曲は先頭だけの採譜になる。上限を変えたら作り直せるように、名前に入れておく。
        limit = settings.yue2_sheetsage_max_seconds
        if limit and limit > 0 and librosa.get_duration(path=str(audio_path)) > limit + 0.5:
            name += f"_{limit:.0f}s"
        directory = self.output_dir / "svs_cache" / name / "transcription"
        with self._transcribing:                              # 同じ曲を 2 回押しても採譜は 1 回
            if not (directory / "beat.lab").exists():
                part = directory.with_name("transcription.part")
                shutil.rmtree(part, ignore_errors=True)
                try:
                    yue2_service.transcribe_instrumental(audio_path, part, melody_only=True,
                                                         task_id=task_id, progress=(10, 38))
                except RuntimeError as exc:
                    # ここで使うのは拍と旋律 (.lab) だけ。ABC 譜にできなかっただけなら続けられる。
                    if not (part / "beat.lab").exists():
                        raise
                    logger.warning(f"No ABC score for {audio_path.name}, using the .lab files: {exc}")
                shutil.rmtree(directory, ignore_errors=True)
                part.replace(directory)
        return directory

    # ── パイプライン ────────────────────────────────────────────────────────
    def run_pipeline(self, task_id: str, file_path: str, lyrics: str, melody_source: str = "auto",
                     bars_per_line: Optional[int] = None,
                     vocal_level_db: float = DEFAULT_VOCAL_LEVEL_DB) -> Dict[str, Any]:
        """Runs the SVS pipeline synchronously (should be called in a background thread)."""
        started = time.time()
        audio_path = Path(file_path)
        task_dir = self.output_dir / task_id
        try:
            # 歌詞の誤り (読めない漢字など) は、GPU を使う採譜の前に見つける。
            self._stage(task_id, "planning", 3, "歌詞を解析中")
            lines = parse_lyrics(lyrics, self.voice.phonemes_for)

            self._stage(task_id, "transcribing", 8, "SheetSage2 で旋律と拍を採譜中")
            transcription = load_sheetsage(self._transcription_dir(audio_path, task_id), prefer=melody_source,
                                           time_offset=settings.svs_timing_offset_ms / 1000.0)

            self._stage(task_id, "planning", 40, "歌詞を旋律に割り当て中")
            plan = plan_vocal_line(transcription, lines, range_low=settings.diffsinger_range_low,
                                   range_high=settings.diffsinger_range_high,
                                   bars_per_line=bars_per_line)
            warnings: List[str] = list(plan.warnings)
            # m4a など libsndfile が読めない形式もあるので、尺は librosa (ffmpeg 経由) で取る。
            instrumental_seconds = float(librosa.get_duration(path=str(audio_path)))
            if instrumental_seconds - transcription.duration > 2.0:
                warnings.append(
                    f"インストは {instrumental_seconds:.0f}秒 ありますが、採譜は先頭 "
                    f"{transcription.duration:.0f}秒 までです（.env の YUE2_SHEETSAGE_MAX_SECONDS）。")

            def on_phrase(index: int, total: int) -> None:
                self._stage(task_id, "vocal_synthesis", 45 + int(40 * index / max(1, total)),
                            f"歌声を合成中 {index + 1}/{total} 行")

            vocal = self.voice.render_song(plan.phrases, instrumental_seconds, on_phrase=on_phrase,
                                           expressiveness=settings.diffsinger_expressiveness)
            task_dir.mkdir(parents=True, exist_ok=True)
            vocal_path = task_dir / "vocal.wav"
            sf.write(str(vocal_path), vocal, self.voice.sample_rate, subtype="PCM_24")
            midi_path = self._write_midi(plan.phrases, transcription, task_dir / "vocal_line.mid")
            score = [{
                "line": index + 1, "start": round(phrase[0].start, 3), "end": round(phrase[-1].end, 3),
                "text": "".join(note.kana for note in phrase),
                "notes": [{"kana": n.kana, "pitch": n.pitch, "start": round(n.start, 3),
                           "end": round(n.end, 3)} for n in phrase],
            } for index, phrase in enumerate(plan.phrases)]
            (task_dir / "score.json").write_text(json.dumps(score, ensure_ascii=False, indent=1),
                                                 encoding="utf-8")

            self._stage(task_id, "mixing", 88, "元インストに歌を重ねてミックス中")
            # 歌の時刻は採譜由来で原曲に合っているので、頭出し (align_onset) はしない。
            mix = yue2_service.overlay_on_instrumental(
                vocal_path=vocal_path, instrumental_path=audio_path, out_path=task_dir / "mix.wav",
                align_onset=False, auto_level=True, level_ratio=10 ** (vocal_level_db / 20.0),
                presence_db=DEFAULT_PRESENCE_DB)
            playable = yue2_service.to_mp3(mix["path"]) or mix["path"]
            # マスタリングをしないので pre_master.wav は mix.wav と同じ中身。残すと容量が倍になる。
            (task_dir / "pre_master.wav").unlink(missing_ok=True)

            self._stage(task_id, "mixing", 99, "仕上げ中")
            result = {
                "midi_url": f"/outputs/{task_id}/{midi_path.name}" if midi_path else None,
                "vocal_url": f"/outputs/{task_id}/{vocal_path.name}",
                "mix_url": f"/outputs/{task_id}/{playable.name}",
                "mix_wav_url": f"/outputs/{task_id}/{mix['path'].name}",
                "score": score,
                "info": {**plan.info, "voice": settings.diffsinger_voice_name,
                         "vocal_gain": mix["total_gain"],
                         "processing_time": round(time.time() - started, 1)},
                "warnings": warnings,
            }
            self.tasks[task_id].update({"progress": 100, "status": "completed", "stage": "完了",
                                        "result": result})
            return result
        except (_Cancelled, InterruptedError):
            logger.info(f"[{task_id}] Cancelled.")
            return {}
        except (LyricsError, MelodyError, Yue2NotInstalled, DiffSingerNotInstalled) as exc:
            # 利用者が直せる失敗。メッセージをそのまま出す (スタックトレースは要らない)。
            if not self.is_cancelled(task_id):
                self.tasks[task_id].update({"status": "error", "error": str(exc)})
            return {}
        except Exception as exc:
            if not self.is_cancelled(task_id):
                logger.exception(f"[{task_id}] Error in SVS pipeline: {exc}")
                self.tasks[task_id].update({"status": "error", "error": str(exc)})
            return {}

    @staticmethod
    def _write_midi(phrases, transcription, path: Path) -> Optional[Path]:
        """歌メロを歌詞つき MIDI に書き出す (Synthesizer V など他の歌声合成ソフトへ渡せる)。

        補助的な出力なので、失敗しても歌の生成は止めない。
        """
        try:
            import mido

            beats = [t for t, _ in transcription.beats]
            gaps = sorted(b - a for a, b in zip(beats, beats[1:]))
            bpm = 60.0 / gaps[len(gaps) // 2] if gaps else 120.0
            ticks_per_beat = 480

            def tick(seconds: float) -> int:
                return int(round(seconds * bpm / 60.0 * ticks_per_beat))

            # 同じ時刻では「前の音を止める → 歌詞 → 次の音を鳴らす」の順に並べる。
            events = []
            for phrase in phrases:
                for note in phrase:
                    on = tick(note.start)
                    events.append((on, 1, mido.MetaMessage("lyrics", text=note.kana)))
                    events.append((on, 2, mido.Message("note_on", note=int(note.pitch), velocity=96)))
                    events.append((max(tick(note.end), on + 1), 0,
                                   mido.Message("note_off", note=int(note.pitch), velocity=0)))
            events.sort(key=lambda event: event[:2])
            # mido の既定 (latin-1) では日本語の歌詞を書けないので UTF-8 にする。
            midi = mido.MidiFile(ticks_per_beat=ticks_per_beat, charset="utf-8")
            track = mido.MidiTrack()
            midi.tracks.append(track)
            track.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm), time=0))
            track.append(mido.MetaMessage("track_name", name="Vocal", time=0))
            previous = 0
            for at, _, message in events:
                track.append(message.copy(time=at - previous))
                previous = at
            midi.save(str(path))
            return path
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Could not write the vocal-line MIDI: {exc}")
            return None

    async def start_task(self, file_path: str, lyrics: str, **options: Any) -> str:
        """Starts the workflow in a background thread and returns the task ID."""
        task_id = f"svs_{uuid.uuid4().hex[:8]}"
        self.tasks[task_id] = {"status": "queued", "progress": 0, "stage": "待機中", "type": "svs"}
        asyncio.create_task(asyncio.to_thread(self.run_pipeline, task_id, file_path, lyrics, **options))
        return task_id

    def get_task_status(self, task_id: str) -> Optional[Dict[str, Any]]:
        """
        Returns the status and progress of a background task.
        """
        return find_job(task_id)

    def cancel_task(self, task_id: str) -> bool:
        """
        Marks a task as cancelled.
        """
        if task_id in self.tasks:
            # 終わったタスクを cancelled に書き換えると、完成した結果が隠れてしまう。
            if self.tasks[task_id].get("status") not in ("completed", "error", "cancelled"):
                self.tasks[task_id]["status"] = "cancelled"
                logger.info(f"[{task_id}] Task marked as cancelled.")
            return True
        return False

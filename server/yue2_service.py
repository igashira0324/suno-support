"""YuE2 Studio サービス層 — 公式 YuE2 (m-a-p/YuE2-3B) を実際に動かす。

公式ランタイム `yue2-infer` 0.1.6 と SheetSage2 は torch / transformers / numpy のピンが
本アプリの server venv と衝突するため、公式の指示どおり **専用 venv のサブプロセス**として
呼び出し、音声ファイルと ABC 譜だけを受け渡す。導入は `scripts/setup_yue2.py` が行う。

    インスト音源
      → librosa 解析 (BPM / キー / 尺 — スタイルプロンプトと UI 表示用)
      → SheetSage2  melody_only=True → score.abc (メロディ譜)
      → YuE2-3B     cot="melody" + 上記 ABC + 歌詞 + スタイル
      → YuE2-Vae    48kHz ステレオ audio.flac
      → 仕上げ: reimagine (そのまま) / hybrid (歌声だけ分離して元インストに重ねる。
                 分離は server/separation.py: 既定 Mel-Band RoFormer、失敗時 htdemucs_ft)
                 / vocal_only (抜いた歌声ステム)

GPU は 1 枚しかないので、採譜・プラン・生成は `_GPU_LOCK` で直列化する
(公式 models-and-setup.md「Run the stages sequentially to release GPU memory」)。
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np

from abc_score import (adopt_instrumental_melody, compare_lyrics_to_score, midi_name, vocal_note_counts,
                       vocal_target_midi)
from core.config import settings
from core.state import tasks
from lyrics_ja import lyric_sections, reader_available
from mix_utils import limit_true_peak
from separation import SeparationResult, separate_vocals
from vocal_align import AlignmentPlan, apply_alignment, plan_alignment, transcription_abc_offset, whisper_words_cached

logger = logging.getLogger("SunoArchitect.YuE2Service")

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUTS_DIR = settings.output_dir / "yue2"
UPLOADS_DIR = settings.upload_dir / "yue2"
OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

KEY_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# SongRequest.seed 自体は 0 <= seed < 2**63 を受け付けるが、シードは JSON 数値で UI と
# 往復するため、ブラウザの倍精度で丸められない 2**53 未満 (Number.MAX_SAFE_INTEGER 以下) に限る。
SEED_MAX = 2 ** 53
# GPU を使う工程はすべてこのロックで直列化する。
_GPU_LOCK = threading.Lock()

# 公式 yue2 のプログレスは stderr に `[YuE2] <状態> <ラベル>: <内容>` 形式で出る。
# ラベルごとにアプリ側の進捗レンジと、トークン系ステージの想定上限を割り当てる。
# (想定上限は protocol.py の Sampling.max_tokens: abc=4096 / semantic=9000)
_PROGRESS_LINE = re.compile(r"^\[YuE2\]\s+(?P<state>.+?)\s+(?P<label>[^:]+):\s*(?P<body>.*)$")
_STAGES_GENERATE = {
    "Resolving model files": (2, 3, None),
    "Verifying model files": (3, 6, None),
    "Loading model": (6, 12, None),
    "Using provided score": (12, 14, None),
    "Planning score": (12, 24, 4096),
    "Generating song": (24, 62, 9000),
    "Generating audio tokens": (24, 62, 9000),
    "Synthesizing audio": (62, 82, None),
    "Loading audio decoder": (82, 85, None),
    "Decoding audio": (85, 96, None),
}
_STAGES_PLAN = {
    "Resolving model files": (3, 5, None),
    "Verifying model files": (5, 9, None),
    "Loading model": (9, 18, None),
    "Using provided score": (18, 20, None),
    "Planning score": (20, 95, 4096),
}
# scripts/yue2_transcribe.py が出す `[SheetSage2] Window i/n`。
_SHEETSAGE_LINE = re.compile(r"^\[SheetSage2\]\s+Window\s+(\d+)\s*/\s*(\d+)")
_STAGES_TRANSCRIBE = {"Window": (15, 90, None)}

PRESETS: List[Dict[str, Any]] = [
    {
        "id": "jpop_female_idol",
        "name": "J-Pop / アニソン 女性ボーカル",
        "description": "明るく澄んだ女性ボーカル。キャッチーなサビとエネルギッシュなメロディ",
        "style": "Japanese, bright crystal female vocal, anime pop, sparkling synth, upbeat and emotional melody",
        "vocal_gender": "female",
        "recommended_cot": "melody",
    },
    {
        "id": "rock_male_raspy",
        "name": "エモーショナル・ロック 男性ボーカル",
        "description": "力強くハスキーな男性ロックボーカル。歪みギターとドライブ感のあるグルーヴ",
        "style": "Japanese, emotive raspy male vocal, modern rock, overdrive guitars, punchy drums, passionate chorus",
        "vocal_gender": "male",
        "recommended_cot": "melody",
    },
    {
        "id": "rnb_soul_diva",
        "name": "R&B / ソウル 女性ボーカル",
        "description": "グルーヴィーで深みのあるソウルフルな女性ボーカル。豊かなフェイクとハーモニー",
        "style": "English, smooth expressive female soul voice, neo soul, Rhodes piano, deep bass, rich vocal runs",
        "vocal_gender": "female",
        "recommended_cot": "full",
    },
    {
        "id": "acoustic_ballad",
        "name": "アコースティック・バラード",
        "description": "アコギやピアノに寄り添う、温かみのあるメロディアスなボーカル",
        "style": "Japanese, warm gentle vocal, acoustic folk pop, fingerpicked acoustic guitar, subtle strings, gentle vibrato",
        "vocal_gender": "female",
        "recommended_cot": "full",
    },
    {
        "id": "citypop_groove",
        "name": "80s シティポップ",
        "description": "煌びやかなシティポップサウンド。都会的でノスタルジックなメロディライン",
        "style": "Japanese, nostalgic soothing voice, 80s city pop, funk bassline, brass hits, breezy melody",
        "vocal_gender": "female",
        "recommended_cot": "melody",
    },
]


class Yue2NotInstalled(RuntimeError):
    """YuE2 / SheetSage2 の専用 venv や重みが未導入。UI にセットアップ手順を出させる。"""


@dataclass
class Yue2Paths:
    kit: Path

    @property
    def venv_yue2(self) -> Path:
        return self.kit / ".venv-yue2" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    @property
    def venv_sheetsage2(self) -> Path:
        return self.kit / ".venv-sheetsage2" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    @property
    def sheetsage2_model(self) -> Path:
        return self.kit / "models" / "SheetSage2"

    @property
    def sheetsage2_infer(self) -> Path:
        return self.sheetsage2_model / "infer.py"

    @property
    def mert_model(self) -> Path:
        return self.kit / "models" / "MERT-v2-FullSong"

    @property
    def yue2_weights(self) -> Path:
        return self.kit / "models" / "YuE2-3B"

    @property
    def vae_weights(self) -> Path:
        return self.kit / "models" / "YuE2-Vae"


def _weights_ready(directory: Path) -> bool:
    return (directory / "config.json").exists() and any(directory.glob("*.safetensors"))


def raise_if_cancelled(task_id: Optional[str]) -> None:
    """`POST /task/{id}/cancel` で中断されていたら工程の境界で抜ける (後工程に進ませない)。"""
    if task_id and tasks.get(task_id, {}).get("status") == "cancelled":
        raise InterruptedError("キャンセルされました")


@contextmanager
def _gpu_slot(task_id: Optional[str]):
    """GPU 工程の直列化。すでに埋まっているときは待機中だと UI に伝えてから待つ。"""
    if not _GPU_LOCK.acquire(blocking=False):
        if task_id and task_id in tasks:
            tasks[task_id]["stage"] = "GPU の空き待ち (別のタスクが実行中)"
        _GPU_LOCK.acquire()
    try:
        # 待っている間に中断されたら GPU を使わずに抜ける (Demucs は途中で止められない)。
        raise_if_cancelled(task_id)
        yield
    finally:
        _GPU_LOCK.release()


class Yue2Service:
    def __init__(self) -> None:
        self.paths = Yue2Paths(kit=Path(settings.yue2_kit_dir))
        self._doctor_cache: Optional[Dict[str, Any]] = None
        self._abc_tools_module: Any = None

    def _parse_abc(self, abc_score: str):
        """公式スキル同梱の abc_tools (標準ライブラリのみ) で ABC を解析する。

        返り値は (モジュール, Score)。キットが無い、またはネイティブ方言でない
        (手書きで崩れた) 譜面のときは (None, None) を返し、検査を諦める。
        """
        if self._abc_tools_module is None:
            path = self.paths.kit / "YuE" / "skills" / "yue2-music" / "scripts" / "abc_tools.py"
            if not path.exists():
                return None, None
            spec = importlib.util.spec_from_file_location("yue2_abc_tools", path)
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module  # dataclass が自モジュールを引けるように先に登録する
            spec.loader.exec_module(module)
            self._abc_tools_module = module
        try:
            return self._abc_tools_module, self._abc_tools_module.parse_abc(abc_score)
        except Exception as exc:  # noqa: BLE001 - 非ネイティブ方言は検査対象外
            logger.info(f"ABC score is not in the native dialect; skipping checks: {exc}")
            return None, None

    # ── 環境 ────────────────────────────────────────────────────────────────
    def install_state(self) -> Dict[str, Any]:
        """重い診断を走らせずに導入状況だけを返す (UI 初期表示用)。"""
        p = self.paths
        yue2_ready = p.venv_yue2.exists() and _weights_ready(p.yue2_weights) and _weights_ready(p.vae_weights)
        ss2_ready = (p.venv_sheetsage2.exists() and p.sheetsage2_infer.exists()
                     and _weights_ready(p.sheetsage2_model))
        return {
            "kit_dir": str(p.kit),
            "yue2_ready": yue2_ready,
            "sheetsage2_ready": ss2_ready,
            "components": {
                "yue2_venv": p.venv_yue2.exists(),
                "yue2_weights": _weights_ready(p.yue2_weights),
                "vae_weights": _weights_ready(p.vae_weights),
                "sheetsage2_venv": p.venv_sheetsage2.exists(),
                "sheetsage2_weights": _weights_ready(p.sheetsage2_model),
                "mert_weights": _weights_ready(p.mert_model),
            },
            "setup_command": "py -3.12 scripts/setup_yue2.py",
            "runtime": {
                "budget_gib": settings.yue2_budget_gib,
                "offload_ar": settings.yue2_offload_ar,
                "quantization": settings.yue2_quantization,
                "backend": settings.yue2_backend,
                "offline": settings.yue2_offline,
            },
        }

    def doctor(self, refresh: bool = False) -> Dict[str, Any]:
        """`yue2 doctor` の JSON レポート (GPU/依存関係) を返す。数秒かかるのでキャッシュする。"""
        if self._doctor_cache is not None and not refresh:
            return self._doctor_cache
        state = self.install_state()
        report: Dict[str, Any] = {"install": state, "doctor": None, "warnings": []}
        if not self.paths.venv_yue2.exists():
            report["warnings"].append(
                "YuE2 専用 venv が未作成です。`py -3.12 scripts/setup_yue2.py` を実行してください。")
            self._doctor_cache = report
            return report
        try:
            completed = subprocess.run(
                [str(self.paths.venv_yue2), "-m", "yue2.cli", "doctor",
                 "--budget", str(settings.yue2_budget_gib)],
                cwd=str(self.paths.kit), env=self._yue2_env(), capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=300,
            )
            if completed.stdout:
                # doctor は成功/失敗どちらでも JSON を stdout に出す。
                report["doctor"] = json.loads(completed.stdout[completed.stdout.index("{"):])
            if completed.returncode != 0 and report["doctor"] is None:
                report["warnings"].append(f"yue2 doctor が失敗しました: {completed.stderr[-500:]}")
        except Exception as exc:  # noqa: BLE001 - 診断は失敗しても UI を殺さない
            report["warnings"].append(f"yue2 doctor を実行できませんでした: {exc}")

        doc = report.get("doctor") or {}
        for device in doc.get("cuda", []):
            memory = float(device.get("memory_gib", 0))
            capability = tuple(device.get("compute_capability", [0, 0]))
            if memory < 23.0:
                report["warnings"].append(
                    f"{device.get('name')} は {memory:.1f}GB です。公式要件は 24GB のため、"
                    f"budget={settings.yue2_budget_gib:g} / offload_ar={settings.yue2_offload_ar} "
                    "でも生成中に VRAM 不足になる場合があります。")
            if capability < (8, 9) and settings.yue2_quantization == "fp8":
                report["warnings"].append(
                    "fp8 量子化は compute capability 8.9 以上が必須です。"
                    "この GPU では quantization=none (bf16) で動かしてください。")
        if not doc.get("cuda"):
            report["warnings"].append("CUDA GPU が検出されませんでした。YuE2 は GPU 必須です。")
        if os.name == "nt" and settings.yue2_backend == "torch":
            report["warnings"].append(
                "Windows では backend=torch (CUDA グラフ) は Flash Attention 未搭載ビルドのため失敗します。"
                "YUE2_BACKEND=torch-eager を使ってください。")
        self._doctor_cache = report
        return report

    def get_presets(self) -> List[Dict[str, Any]]:
        return PRESETS

    def _yue2_env(self) -> Dict[str, str]:
        # YUE2_KIT を渡すと CLI が models/YuE2-3B・models/YuE2-Vae をローカル検出する。
        return {
            **os.environ,
            "YUE2_KIT": str(self.paths.kit),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        }

    # ── インスト解析 (librosa / in-process) ──────────────────────────────────
    def analyze_instrumental(self, path: Path) -> Dict[str, Any]:
        """BPM・キー・コード進行・尺を推定する。YuE2 のスタイルプロンプト補助と UI 表示用。"""
        duration = 0.0
        bpm = 120.0
        key = "C Major"
        chords: List[str] = []
        status = "ok"
        warning: Optional[str] = None

        try:
            import librosa

            # 尺はファイル全体から取る (解析自体は先頭 ANALYZE_SECONDS 秒で足りる)。
            duration = float(librosa.get_duration(path=str(path)))
            y, sr = librosa.load(str(path), sr=22050, duration=min(duration, 120.0) or 120.0)
            tempo, _ = librosa.beat.beat_track(y=y, sr=sr)
            tempo = float(np.atleast_1d(tempo)[0])
            bpm = round(tempo, 1) if tempo > 0 else 120.0

            chroma = librosa.feature.chroma_cens(y=y, sr=sr)
            chroma_avg = np.mean(chroma, axis=1)
            root = int(np.argmax(chroma_avg))
            major = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
            minor = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
            is_minor = (np.corrcoef(chroma_avg, np.roll(minor, root))[0, 1]
                        > np.corrcoef(chroma_avg, np.roll(major, root))[0, 1])
            key = f"{KEY_NAMES[root]} {'minor' if is_minor else 'Major'}"
            chords = self._estimate_chords(chroma, is_minor, root)
        except ImportError:
            status = "fallback"
            warning = "librosa が未導入のため BPM・キーを推定できませんでした (既定値を表示しています)。"
            logger.warning("librosa unavailable; skipping instrumental analysis")
        except Exception as exc:  # noqa: BLE001 - 解析失敗で機能全体を止めない
            status = "fallback"
            warning = f"音響解析に失敗したため既定値を使用します: {exc}"
            logger.warning(f"Instrumental analysis failed: {exc}", exc_info=True)

        return {
            "file_name": path.name,
            "duration": round(duration, 2),
            "bpm": bpm,
            "key": key,
            "chords": chords,
            "analysis_status": status,
            "warning": warning,
        }

    @staticmethod
    def _estimate_chords(chroma: np.ndarray, is_minor: bool, root_idx: int) -> List[str]:
        frames = chroma.shape[1]
        if frames == 0:
            return []
        segments = min(8, max(4, frames // 50))
        seg_len = max(1, frames // segments)
        chords: List[str] = []
        for i in range(segments):
            chunk = chroma[:, i * seg_len:(i + 1) * seg_len]
            if chunk.shape[1] == 0:
                continue
            degree = int(np.argmax(np.mean(chunk, axis=1)))
            name = KEY_NAMES[degree]
            if (degree - root_idx) % 12 in (2, 4, 9):
                name += "m"
            chords.append(name)
        return chords

    @staticmethod
    def abc_tempo(abc_score: Optional[str]) -> Optional[float]:
        """ABC 譜の `Q:1/4=156` からテンポを取り出す。"""
        if not abc_score:
            return None
        match = re.search(r"^Q:\s*\d+/\d+\s*=\s*(\d+(?:\.\d+)?)", abc_score, re.MULTILINE)
        return float(match.group(1)) if match else None

    def suggest_style(self, base_style: str, analysis: Optional[Dict[str, Any]],
                      abc_score: Optional[str] = None) -> str:
        """テンポをスタイルプロンプトに追記する。

        公式の style 例は "..., 88 BPM" のようにテンポを文字列で含めるので、それに倣う。
        ABC 譜がある場合は譜面の `Q:` を優先する: librosa の推定値と譜面のテンポは
        ずれることがあり (実測で 152 vs 156)、プロンプトと譜面でテンポが矛盾するのを避ける。
        キーは追記しない: melody / full では ABC の `K:` が正で重複になるうえ、
        公式のスタイル例にもキー表記は無い (勝手な記法を足さない)。
        """
        style = (base_style or "").strip()
        bpm = self.abc_tempo(abc_score) or (analysis or {}).get("bpm")
        if bpm and not re.search(r"\d+\s*BPM", style, re.IGNORECASE):
            return f"{style}, {int(round(float(bpm)))} BPM"
        return style

    # ── サブプロセス実行 + 進捗 ─────────────────────────────────────────────
    def _run_staged(
        self,
        cmd: List[str],
        *,
        cwd: Path,
        env: Dict[str, str],
        task_id: Optional[str],
        stages: Dict[str, tuple],
        log_path: Path,
        timeout: Optional[float] = None,
    ) -> str:
        """公式 CLI を走らせ、進捗行 (`[YuE2] ...` / `[SheetSage2] ...`) から tasks を更新する。

        進捗行は stderr に出るので stdout に合流させて 1 本で読む。行が来ない限り
        判定できない作りだと無出力でハングしたときに GPU ロックを握り続けるため、
        キャンセルと制限時間はウォッチドッグスレッドで監視して確実に打ち切る。
        """
        logger.info("YuE2 exec: %s", " ".join(cmd))
        log_path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.time() + timeout if timeout else None
        collected: List[str] = []
        process = subprocess.Popen(
            cmd, cwd=str(cwd), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
        )
        aborted: Dict[str, str] = {}

        def watchdog() -> None:
            while process.poll() is None:
                if task_id and tasks.get(task_id, {}).get("status") == "cancelled":
                    aborted["reason"] = "cancelled"
                elif deadline and time.time() > deadline:
                    aborted["reason"] = "timeout"
                if aborted:
                    logger.info(f"[{task_id}] terminating YuE2 ({aborted['reason']})")
                    process.terminate()
                    return
                time.sleep(2.0)

        monitor = threading.Thread(target=watchdog, name="yue2-watchdog", daemon=True)
        monitor.start()
        try:
            with open(log_path, "w", encoding="utf-8") as log_file:
                assert process.stdout is not None
                for raw in process.stdout:
                    line = raw.rstrip("\r\n")
                    collected.append(line)
                    log_file.write(line + "\n")
                    log_file.flush()
                    self._apply_progress(task_id, line, stages)
        finally:
            if process.stdout:
                process.stdout.close()
            code = process.wait()
            monitor.join(timeout=5.0)
        if aborted.get("reason") == "cancelled":
            raise InterruptedError("キャンセルされました")
        if aborted.get("reason") == "timeout":
            raise TimeoutError(f"YuE2 が制限時間 {timeout:.0f}s を超えたため打ち切りました")
        output = "\n".join(collected)
        if code != 0:
            raise RuntimeError(self._explain_failure(output, code))
        return output

    def _apply_progress(self, task_id: Optional[str], line: str, stages: Dict[str, tuple]) -> None:
        if not task_id or task_id not in tasks:
            return
        window = _SHEETSAGE_LINE.match(line)
        if window and "Window" in stages:
            start, end, _ = stages["Window"]
            done, total = int(window.group(1)), max(1, int(window.group(2)))
            entry = tasks[task_id]
            entry["progress"] = max(int(entry.get("progress", 0)),
                                    int(start + (end - start) * min(1.0, done / total)))
            entry["stage"] = f"採譜中 {done}/{total} ウィンドウ"
            return
        match = _PROGRESS_LINE.match(line)
        if not match:
            return
        label = match.group("label").strip()
        body = match.group("body")
        window = stages.get(label)
        if window is None:
            return
        start, end, expected = window
        ratio = 0.0
        fraction = re.search(r"(\d+)\s*/\s*(\d+)", body)
        if fraction and int(fraction.group(2)) > 0:
            ratio = min(1.0, int(fraction.group(1)) / int(fraction.group(2)))
        elif expected:
            counted = re.search(r"(\d+)\s+tokens", body)
            if counted:
                ratio = min(1.0, int(counted.group(1)) / expected)
        if match.group("state").startswith(("Completed", "Finished")):
            ratio = 1.0
        entry = tasks[task_id]
        progress = int(start + (end - start) * ratio)
        # 進捗は単調増加させる (ステージ跨ぎで戻ると UI がちらつく)。
        entry["progress"] = max(int(entry.get("progress", 0)), progress)
        entry["stage"] = label

    @staticmethod
    def _explain_failure(output: str, code: int) -> str:
        tail = output[-1500:]
        lowered = output.lower()
        if "out of memory" in lowered or "outofmemoryerror" in lowered:
            return (
                "VRAM 不足で YuE2 が停止しました。公式要件は 24GB です。"
                f"現在 budget={settings.yue2_budget_gib:g}GiB / offload_ar={settings.yue2_offload_ar}。"
                "他の GPU プロセス(ComfyUI・ACE-Step 等)を終了するか、"
                ".env の YUE2_BUDGET_GIB を下げて再試行してください。\n" + tail
            )
        if "use_flash_attention was not enabled" in lowered:
            return (
                "この torch ビルドには Flash Attention が含まれていません"
                "(Windows 版 torch では標準)。YuE2 の CUDA グラフ経路は使えないため、"
                ".env に YUE2_BACKEND=torch-eager を設定して再試行してください"
                f"(現在 backend={settings.yue2_backend})。\n" + tail
            )
        if "compute capability" in lowered and "8.9" in output:
            return ("fp8 量子化はこの GPU では使用できません (compute capability 8.9 以上が必須)。"
                    "YUE2_QUANTIZATION=none に設定してください。\n" + tail)
        if "local_files_only" in lowered or ("offline" in lowered and "not found" in lowered):
            return ("モデル重みがローカルに見つかりません。`py -3.12 scripts/setup_yue2.py` で "
                    "重みを取得してください。\n" + tail)
        return f"YuE2 が異常終了しました (exit {code})。\n{tail}"

    @staticmethod
    def _read_failure_json(run_dir: Path) -> Optional[str]:
        failure = run_dir / "failure.json"
        if not failure.exists():
            return None
        try:
            data = json.loads(failure.read_text(encoding="utf-8"))
            return f"{data.get('type')}: {data.get('reason') or data.get('error')}"
        except Exception:  # noqa: BLE001
            return failure.read_text(encoding="utf-8", errors="replace")[:500]

    # ── SheetSage2: インスト → メロディ ABC ─────────────────────────────────
    def transcribe_instrumental(
        self,
        audio_path: Path,
        out_dir: Path,
        *,
        melody_only: bool = True,
        task_id: Optional[str] = None,
        max_seconds: Optional[float] = None,
        adopt_melody: bool = True,
        vocal_octave_shift: Optional[int] = None,
        style: Optional[str] = None,
    ) -> Dict[str, Any]:
        """SheetSage2 でインストを採譜し ABC 譜を得る (公式カバー手順のステップ1)。

        adopt_melody: 歌の無いインスト (Vocal 声部が全休符) では、Ins 声部の旋律を Vocal 声部へ
        自動で写す (SheetSage2 の仕様で旋律は Ins に入る)。vocal_octave_shift を省くと自動調整。
        """
        state = self.install_state()
        if not state["sheetsage2_ready"]:
            raise Yue2NotInstalled(
                "SheetSage2 (インスト採譜) が未導入です。"
                "`py -3.12 scripts/setup_yue2.py --stage sheetsage2` を実行してください。")
        if out_dir.exists():
            shutil.rmtree(out_dir)  # infer.py は空のディレクトリを要求する
        out_dir.parent.mkdir(parents=True, exist_ok=True)

        cmd = [
            str(self.paths.venv_sheetsage2), str(BASE_DIR / "scripts" / "yue2_transcribe.py"),
            str(audio_path),
            "--model", str(self.paths.sheetsage2_model),
            "--output", str(out_dir),
        ]
        if _weights_ready(self.paths.mert_model):
            # 親エンコーダをローカルスナップショットから読ませる (再ダウンロード回避)。
            cmd += ["--base-model", str(self.paths.mert_model)]
        if melody_only:
            cmd.append("--melody-only")
        limit = max_seconds if max_seconds is not None else settings.yue2_sheetsage_max_seconds
        if limit and limit > 0:
            cmd += ["--max-seconds", str(limit)]

        if task_id and task_id in tasks:
            tasks[task_id]["stage"] = "SheetSage2 でインストを採譜中"
            tasks[task_id]["progress"] = max(int(tasks[task_id].get("progress", 0)), 10)

        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
               "HF_HOME": str(self.paths.kit / ".hf-cache")}
        with _gpu_slot(task_id):
            self._run_staged(cmd, cwd=self.paths.sheetsage2_model, env=env, task_id=task_id,
                             stages=_STAGES_TRANSCRIBE, log_path=out_dir.parent / "sheetsage2.log",
                             timeout=3600)

        score = out_dir / "score.abc"
        if not score.exists():
            detail = self._read_failure_json(out_dir) or "score.abc が生成されませんでした"
            raise RuntimeError(f"インストの採譜に失敗しました: {detail}")
        warnings: List[str] = []
        manifest = out_dir / "transcription_manifest.json"
        if manifest.exists():
            try:
                warnings = json.loads(manifest.read_text(encoding="utf-8")).get("warnings", []) or []
            except Exception:  # noqa: BLE001
                pass
        warnings = [str(w) for w in warnings]
        abc_score = score.read_text(encoding="utf-8")
        if limit and limit > 0:
            # SheetSage2 は --max-seconds で音声を切るが、切ったことを warnings に出さない。
            try:
                import librosa
                duration = float(librosa.get_duration(path=str(audio_path)))
            except Exception:  # noqa: BLE001 - 尺が読めなくても採譜結果は返す
                duration = 0.0
            if duration > limit + 0.5:
                warnings.append(
                    f"インストが {duration:.0f}秒 あるため、先頭 {limit:.0f}秒 だけを採譜しました"
                    "（.env の YUE2_SHEETSAGE_MAX_SECONDS）。それ以降の区間には譜面がありません。")
        adoption: Dict[str, Any] = {"adopted": False}
        _, parsed = self._parse_abc(abc_score)
        if parsed is not None and not parsed.voices["Vocal"].notes:
            # 歌の無いインストでは旋律がすべて Ins 声部に入り、Vocal は休符だけになる。
            if adopt_melody:
                abc_score, adoption, adopt_warnings = self.adopt_melody(
                    abc_score, octave_shift=vocal_octave_shift, style=style)
                warnings += adopt_warnings
                if adoption.get("adopted"):
                    (out_dir / "score_vocal.abc").write_bytes(abc_score.encode("utf-8"))
            else:
                warnings.append(self._NO_VOCAL_MESSAGE)
        # ABC の時刻と音声の時刻のずれ。SheetSage2 の ABC は拍グリッドの小節頭を 0 とするので、
        # 音声が小節の途中から始まると ABC が遅れる (実測 -0.27 秒)。歌詞基準の整列で補正する。
        abc_offset: Optional[float] = None
        _, parsed_final = self._parse_abc(abc_score)
        if parsed_final is not None:
            try:
                abc_offset = transcription_abc_offset(out_dir, parsed_final)
            except Exception as exc:  # noqa: BLE001 - 測れなくても採譜結果は返す
                logger.info(f"ABC offset not measured: {exc}")
        if abc_offset is not None and abs(abc_offset) >= 0.05:
            warnings.append(
                f"譜面の時刻は音声より {abc_offset:+.2f}秒 ずれています（拍グリッドの小節頭が基準のため）。"
                "歌詞基準の整列ではこの値を自動で補正します。")
        return {
            "abc_score": abc_score,
            "score_path": str(score),
            "melody_only": melody_only,
            "warnings": warnings,
            "melody_adoption": adoption,
            "abc_offset_seconds": abc_offset,
        }

    _NO_VOCAL_MESSAGE = (
        "Vocal 声部に音符がありません（歌の旋律が検出されず、旋律はすべて Ins 声部に入っています）。"
        "このまま生成すると歌う旋律が無いため、歌がほとんど乗らないことがあります。"
        "Ins の旋律を Vocal 声部へ書き写すか、YuE2 プランナで譜面を作ってください。")

    def adopt_melody(self, abc_score: str, *, octave_shift: Optional[int] = None,
                     style: Optional[str] = None) -> tuple[str, Dict[str, Any], List[str]]:
        """Vocal が全休符で Ins に旋律があるとき、Ins の旋律を Vocal 声部へ写す。(譜面, 情報, 警告) を返す。

        オクターブは、スタイル文の性別 (female → F4 / male → A3 / 不明 → D4) に旋律の中央値が
        最も近づくように選ぶ。octave_shift を渡せばそれを使う。
        """
        warnings: List[str] = []
        try:
            new_score, info = adopt_instrumental_melody(abc_score, octave_shift=octave_shift,
                                                        target_midi=vocal_target_midi(style))
        except Exception as exc:  # noqa: BLE001 - 方言外の譜面は触らない
            warnings.append(f"Ins 旋律の自動採用をスキップしました（譜面の構造を解釈できません: {exc}）。")
            return abc_score, {"adopted": False, "reason": "structure_error"}, warnings
        if not info.get("adopted"):
            reason = info.get("reason")
            if reason == "vocal_has_chords":
                warnings.append(
                    "Vocal 声部に音符が無く、コード記号が Vocal 声部に付いているため Ins 旋律を自動採用しませんでした。"
                    "cot=melody（メロディのみ）で採譜し直すか、譜面を手で編集してください。")
            elif reason == "ins_has_no_notes":
                warnings.append(self._NO_VOCAL_MESSAGE)
            return abc_score, info, warnings
        _, parsed = self._parse_abc(new_score)
        if parsed is None or not parsed.voices["Vocal"].notes:
            warnings.append("Ins 旋律を Vocal 声部へ写した譜面が公式パーサを通らなかったため、採譜結果をそのまま返しました。")
            return abc_score, {"adopted": False, "reason": "validation_failed"}, warnings
        shift = int(info.get("octave_shift") or 0)
        median = info.get("median_midi")
        shift_text = "オクターブ調整なし" if shift == 0 else f"オクターブ {shift:+d}"
        if isinstance(median, (int, float)):
            shift_text += (f"、旋律の中央値 {midi_name(median)}→{midi_name(median + 12 * shift)}"
                           f"（目標 {midi_name(info.get('target_midi', 62))} 付近）")
        skipped = info.get("skipped") or []
        skipped_text = f"／{'・'.join(skipped)} は休符のまま" if skipped else ""
        warnings.append(
            f"歌の無いインストのため、Ins 声部の旋律を Vocal 声部へ自動採用しました"
            f"（{'・'.join(info.get('sections') or [])}{skipped_text}／{shift_text}）。"
            "楽器の旋律は音域や跳躍が歌向きでないことがあるので、譜面を確認してから生成してください。")
        return new_score, info, warnings

    def check_lyrics_fit(self, abc_score: str, lyrics: str) -> tuple[List[str], Dict[str, Any]]:
        """歌詞のモーラ数と譜面の Vocal 音符数を節ごとに突き合わせ、合わない節を警告する。

        YuE2 は音節が音符に乗る前提で歌うので、数が大きく違うと行が伸びたり、別の節に流れ込む
        (公式の cover 手順: "new ones need the same syllables line by line")。
        """
        warnings: List[str] = []
        if not reader_available():
            return warnings, {"available": False, "reason": "janome がありません"}
        try:
            score_counts = vocal_note_counts(abc_score)
            sections = lyric_sections(lyrics)
        except Exception as exc:  # noqa: BLE001 - 検査は任意。生成は止めない
            logger.info(f"Lyrics fit check skipped: {exc}")
            return warnings, {"available": False, "reason": str(exc)}
        result = compare_lyrics_to_score(score_counts, [(s.name, s.morae) for s in sections])
        result["available"] = True
        result["score_sections"] = [name or "(無題)" for name, _ in score_counts]
        bad = [row for row in result["rows"] if not row["ok"]]
        if bad:
            parts = []
            for row in bad:
                pct = f"（{row['ratio']:+.0%}）" if row["ratio"] is not None else ""
                if row["score_section"] == row["lyric_section"]:
                    label = row["score_section"]
                else:
                    label = f"{row['score_section']}←歌詞 {row['lyric_section'] or '(タグなし)'}"
                parts.append(f"{label or '(無題)'}: 歌詞 {row['morae']} モーラ / Vocal 音符 {row['notes']}{pct}")
            warnings.append(
                "歌詞と譜面の音数が合っていません: " + "、".join(parts) +
                "。YuE2 は音節数と音符数が近いほどズレにくいので、歌詞の文字数を調整するか譜面を編集してください"
                f"（譜面のセクション順: {' → '.join(result['score_sections']) or 'なし'}）。")
        elif result["total_notes"]:
            warnings.append(
                f"歌詞 {result['total_morae']} モーラ に対して譜面の Vocal 音符は {result['total_notes']} 個で、"
                "ほぼ釣り合っています。")
        return warnings, result

    # ── YuE2: プランと生成 ──────────────────────────────────────────────────
    def _write_request(
        self, run_root: Path, song_id: str, style: str, lyrics: str, cot: str,
        seed: Optional[int], cfg_scale: Optional[float],
    ) -> tuple[Path, int]:
        if cot not in ("full", "melody", "off"):
            raise ValueError("cot は full / melody / off のいずれかです")
        if not style.strip():
            raise ValueError("スタイルプロンプトが空です")
        if not lyrics.strip():
            raise ValueError("歌詞が空です")
        if seed is None:
            resolved_seed = int.from_bytes(os.urandom(8), "big") % SEED_MAX
        elif 0 <= int(seed) < SEED_MAX:
            resolved_seed = int(seed)
        else:
            # 黙ってランダムに差し替えると「同じ値で再現」の期待を裏切るので拒否する。
            raise ValueError(f"seed は 0 以上 {SEED_MAX} 未満の整数で指定してください")
        request = {"id": song_id, "style": style.strip(), "lyrics": lyrics, "cot": cot,
                   "seed": resolved_seed}
        if cfg_scale is not None:
            request["cfg_scale"] = float(cfg_scale)
        run_root.mkdir(parents=True, exist_ok=True)
        request_path = run_root / "request.json"
        request_path.write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding="utf-8")
        return request_path, resolved_seed

    def _cli_command(self, request_path: Path, out_root: Path, *, stage: str,
                     abc_path: Optional[Path]) -> List[str]:
        cmd = [
            str(self.paths.venv_yue2), "-m", "yue2.cli", "generate",
            "--request", str(request_path),
            "--output", str(out_root),
            "--stage", stage,
            "--budget", str(settings.yue2_budget_gib),
            "--quantization", settings.yue2_quantization,
            "--backend", settings.yue2_backend,
        ]
        if settings.yue2_offload_ar:
            cmd.append("--offload-ar")
        if settings.yue2_offline:
            cmd.append("--offline")
        if abc_path is not None:
            cmd += ["--abc-file", str(abc_path)]
        return cmd

    def _require_yue2(self) -> None:
        if not self.install_state()["yue2_ready"]:
            raise Yue2NotInstalled(
                "YuE2 本体が未導入です。`py -3.12 scripts/setup_yue2.py` を実行してください。")

    def plan_score(
        self, *, style: str, lyrics: str, cot: str, seed: Optional[int],
        cfg_scale: Optional[float], run_dir: Path, task_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """YuE2 のプランナで ABC 譜 (メロディ/コード) を新規生成する。

        外部 ABC はあえて渡さない: `--stage plan` に譜面を与えると YuE2 はそれを
        「採用する譜面」として書き戻すだけで、プランを作り直さない。呼んだのに
        中身が変わらない挙動になるため、譜面を使うのは生成側 (generate) に限定する。
        """
        self._require_yue2()
        if cot == "off":
            raise ValueError("cot=off ではシンボリックプランを生成しません")
        song_id = "plan"
        request_path, resolved_seed = self._write_request(run_dir, song_id, style, lyrics, cot,
                                                         seed, cfg_scale)
        out_root = run_dir / "out"
        target = out_root / song_id
        if target.exists():
            shutil.rmtree(target)
        cmd = self._cli_command(request_path, out_root, stage="plan", abc_path=None)
        with _gpu_slot(task_id):
            self._run_staged(cmd, cwd=self.paths.kit, env=self._yue2_env(), task_id=task_id,
                             stages=_STAGES_PLAN, log_path=run_dir / "plan.log", timeout=3600)
        score = target / "score.abc"
        if not score.exists():
            detail = self._read_failure_json(target) or "score.abc が生成されませんでした"
            raise RuntimeError(f"プラン生成に失敗しました: {detail}")
        plan_meta = {}
        if (target / "plan.json").exists():
            plan_meta = json.loads((target / "plan.json").read_text(encoding="utf-8"))
        return {
            "abc_score": score.read_text(encoding="utf-8"),
            "cot_mode": cot,
            "seed": resolved_seed,
            "truncated": bool(plan_meta.get("truncated")),
            "timing": plan_meta.get("timing", {}),
        }

    def generate_song(
        self, *, style: str, lyrics: str, cot: str, seed: Optional[int],
        cfg_scale: Optional[float], abc_score: Optional[str], run_dir: Path,
        task_id: Optional[str] = None, adopt_melody: bool = True,
        vocal_octave_shift: Optional[int] = None,
    ) -> Dict[str, Any]:
        """YuE2 本体で 48kHz ステレオ楽曲を生成する。"""
        self._require_yue2()
        song_id = "song"
        if cot == "off" and abc_score and abc_score.strip():
            raise ValueError("ABC 譜を渡す場合は cot=melody または full を指定してください")
        request_path, resolved_seed = self._write_request(run_dir, song_id, style, lyrics, cot,
                                                         seed, cfg_scale)
        warnings: List[str] = []
        abc_path: Optional[Path] = None
        if cot != "off" and abc_score and abc_score.strip():
            tools, parsed = self._parse_abc(abc_score)
            if parsed is not None and cot == "melody" and any(v.chords for v in parsed.voices.values()):
                # melody の指示文は「コード記号なし」の譜面を前提にする (公式 run_yue2.py も拒否する)。
                # 公式の strip_chords は旋律が変わらないことを検証してからコードだけを消す。
                abc_score = tools.strip_chords(abc_score)
                warnings.append("cot=melody のため、ABC 譜のコード記号を除去してから生成しました。")
                parsed = tools.parse_abc(abc_score)
            if parsed is not None and not parsed.voices["Vocal"].notes and adopt_melody:
                abc_score, adoption, adopt_warnings = self.adopt_melody(
                    abc_score, octave_shift=vocal_octave_shift, style=style)
                warnings += adopt_warnings
                if adoption.get("adopted"):
                    _, parsed = self._parse_abc(abc_score)
            if parsed is not None and not parsed.voices["Vocal"].notes:
                warnings.append(
                    "ABC 譜の Vocal 声部に音符が無い（休符だけの）譜面で生成しました。"
                    "歌う旋律が無いため、歌がほとんど乗っていない可能性があります。")
            abc_path = run_dir / "input.abc"
            # 公式 CLI は --abc-file をバイト列のまま読むので、write_text (Windows では CRLF)
            # を使うとモデルに \r\n が渡る。SheetSage2 / プランナと同じ LF で書く。
            abc_path.write_bytes(abc_score.replace("\r\n", "\n").encode("utf-8"))
        out_root = run_dir / "out"
        target = out_root / song_id
        if target.exists():
            shutil.rmtree(target)
        cmd = self._cli_command(request_path, out_root, stage="audio", abc_path=abc_path)
        with _gpu_slot(task_id):
            self._run_staged(cmd, cwd=self.paths.kit, env=self._yue2_env(), task_id=task_id,
                             stages=_STAGES_GENERATE, log_path=run_dir / "generate.log",
                             timeout=7200)
        audio = target / "audio.flac"
        if not audio.exists():
            detail = self._read_failure_json(target) or "audio.flac が生成されませんでした"
            raise RuntimeError(f"楽曲生成に失敗しました: {detail}")
        result: Dict[str, Any] = {}
        if (target / "result.json").exists():
            result = json.loads((target / "result.json").read_text(encoding="utf-8"))
        score = target / "score.abc"
        return {
            "audio_path": audio,
            "abc_score": score.read_text(encoding="utf-8") if score.exists() else (abc_score or ""),
            "seed": resolved_seed,
            "cot_mode": cot,
            "sample_rate": result.get("sample_rate", 48000),
            "audio_seconds": result.get("audio_seconds"),
            "truncated": result.get("truncated", {}),
            "timing": result.get("timing", {}),
            "weights": result.get("weights", {}),
            "warnings": warnings,
        }

    # ── 仕上げ (ステム分離 / ミックス / 配信用変換) ──────────────────────────
    def separate_vocal(self, mixed_path: Path, out_dir: Path,
                       task_id: Optional[str] = None) -> Optional[SeparationResult]:
        """YuE2 が作った完成曲から歌声だけを取り出す (既定 Mel-Band RoFormer、失敗時は htdemucs_ft へ)。

        分離モデルも GPU を使うので YuE2 と同じスロットで直列化する
        (YuE2 が 11.7GB 使う環境では同時実行すると VRAM が足りない)。
        失敗したら None (呼び出し側が reimagine へ落とす)。
        """
        out_dir.mkdir(parents=True, exist_ok=True)
        with _gpu_slot(task_id):
            try:
                return separate_vocals(mixed_path, out_dir)
            except Exception as exc:  # noqa: BLE001
                logger.error(f"Vocal separation failed: {exc}")
                return None

    @staticmethod
    def _vocal_envelope(vox: np.ndarray, sr: int, frame_seconds: float = 0.05):
        """歌声のモノラル短時間 RMS 包絡と、有声判定のしきい値を返す。"""
        mono = vox.mean(axis=0) if vox.ndim == 2 else vox
        frame = max(1, int(sr * frame_seconds))
        count = len(mono) // frame
        if count == 0:
            return np.zeros(0), 0.0, frame
        env = np.sqrt((mono[: count * frame].reshape(count, frame) ** 2).mean(axis=1))
        peak = float(env.max()) if env.size else 0.0
        # 絶対しきい値と相対しきい値の大きい方: Demucs の分離残渣 (微小ノイズ) を有声扱いしない。
        threshold = max(0.004, 0.06 * peak) if peak > 0 else 0.0
        return env, threshold, frame

    def _plan_lyric_alignment(
        self, *, vocal_path: Path, abc_score: str, lyrics: str, abc_offset_seconds: float,
        tempo_correction: bool, stem_seconds: float, task_id: Optional[str],
    ) -> tuple[Optional[AlignmentPlan], List[str]]:
        """歌詞基準の整列計画 (server/vocal_align.py)。Whisper は GPU を使うので YuE2 と同じスロットで直列化する。"""
        warnings: List[str] = []
        _, parsed = self._parse_abc(abc_score)
        if parsed is None or not parsed.voices["Vocal"].notes:
            warnings.append(
                "歌詞基準の整列をスキップしました（譜面を解釈できないか、Vocal 声部に音符がありません）。"
                "無声部トリムで代用します。")
            return None, warnings
        language = "ja" if re.search(r"[ぁ-ゖァ-ヺ一-龥]", lyrics) else None
        try:
            with _gpu_slot(task_id):
                try:
                    words = whisper_words_cached(vocal_path, language=language)
                finally:
                    # small でも約 1GB の VRAM を持つ。次の YuE2 (別プロセス) のために返す。
                    try:
                        import whisper_service
                        whisper_service.get_whisper_service().unload()
                    except Exception:  # noqa: BLE001
                        pass
        except InterruptedError:
            raise
        except Exception as exc:  # noqa: BLE001 - Whisper が無くても従来の整列で続ける
            warnings.append(f"歌詞基準の整列をスキップしました（Whisper の実行に失敗: {exc}）。無声部トリムで代用します。")
            return None, warnings
        plan = plan_alignment(parsed=parsed, lyrics=lyrics, words=words, stem_seconds=stem_seconds,
                              abc_offset_seconds=abc_offset_seconds, tempo_correction=tempo_correction)
        warnings += plan.warnings
        return (plan if plan.matched else None), warnings

    def overlay_on_instrumental(
        self, *, vocal_path: Path, instrumental_path: Path, out_path: Path,
        vocal_gain: float = 1.0, master: bool = False,
        align_onset: bool = True, vocal_offset: float = 0.0,
        auto_level: bool = True, level_ratio: float = 1.0, presence_db: float = 0.0,
        align_mode: str = "onset", lyrics: Optional[str] = None, abc_score: Optional[str] = None,
        abc_offset_seconds: Optional[float] = None, tempo_correction: bool = True,
        task_id: Optional[str] = None, aligned_vocal_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """元インストは一切再生成せず、歌声だけを重ねる。

        YuE2 は元インストの波形に同期して歌わない (譜面経由の再生成) ので、生成物には
        独自のイントロや間奏が入る。そのまま t=0 から重ねると「サビの冒頭が無声」になる。
        align_mode="lyrics" (歌詞と譜面がある場合) は Whisper で歌詞の歌い出しを探して譜面上の
        時刻へ揃え、テンポのずれも一様に補正する。"onset" は先頭の無声部をトリムして歌い出しを
        t=0 に置く (有声の前奏には効かない)。どちらも vocal_offset を最後に足す。
        レベルも Demucs 分離後の歌声は控えめなので、有声区間の RMS をインストに対して
        level_ratio 倍に自動整合したうえで vocal_gain を掛ける。
        presence_db は歌声の 2.5kHz 以上を持ち上げる量 (dB)。合成歌声 (DiffSinger) は
        この帯域が伴奏に埋もれやすいので Vocal Studio が指定する。
        """
        import librosa
        import soundfile as sf
        from pedalboard import Compressor, HighpassFilter, HighShelfFilter, Pedalboard

        # 基準は「元インストのサンプリングレート」。Demucs は 44.1kHz で書き出すため、
        # 歌声側に合わせると 48kHz の元インストをわざわざ劣化させてしまう。
        # 手を入れない約束があるのはインスト側なので、歌声を合わせてリサンプルする。
        inst, sr = librosa.load(str(instrumental_path), sr=None, mono=False)
        if inst.ndim == 1:
            inst = inst[np.newaxis, :]
        vox, _ = librosa.load(str(vocal_path), sr=sr, mono=False)
        if vox.ndim == 1:
            vox = vox[np.newaxis, :]
        vocal_seconds = vox.shape[1] / sr
        inst_seconds = inst.shape[1] / sr

        # ① 歌い出しを揃える。
        #   lyrics: Whisper で歌詞の行がどこで歌われたかを探し、譜面上の時刻へ平行移動 (+ テンポ補正)。
        #           YuE2 が歌い出しの前に「ララ」を歌う場合に必要 (無声部トリムは有声の前奏に効かない)。
        #   onset : 先頭の無声部 (YuE2 のイントロ) をトリムして歌い出しを t=0 に置く。
        warnings: List[str] = []
        trimmed_lead = 0.0
        alignment: Dict[str, Any] = {"method": "none"}
        if align_mode == "lyrics" and lyrics and abc_score:
            plan, align_warnings = self._plan_lyric_alignment(
                vocal_path=vocal_path, abc_score=abc_score, lyrics=lyrics,
                abc_offset_seconds=abc_offset_seconds or 0.0, tempo_correction=tempo_correction,
                stem_seconds=vocal_seconds, task_id=task_id)
            warnings += align_warnings
            if plan is not None:
                vox = apply_alignment(vox, sr, plan)
                alignment = plan.summary()
                trimmed_lead = max(0.0, -plan.shift_seconds)
                tempo_text = (f"、テンポを {plan.stretch_factor:.3f} 倍に補正"
                              if abs(plan.stretch_factor - 1.0) > 1e-3 else "")
                warnings.append(
                    f"歌詞 {plan.matches[0].line + 1} 行目の歌い出し（ステム {plan.sung_first:.1f}秒）を"
                    f"譜面の {plan.score_first_note:.2f}秒 に揃えました"
                    f"（{len(plan.matches)} 行を認識{tempo_text}）。")
        if alignment["method"] == "none" and align_onset and align_mode != "none":
            env, threshold, frame = self._vocal_envelope(vox, sr)
            voiced = env > threshold if env.size else np.zeros(0, dtype=bool)
            if voiced.any():
                first = int(np.argmax(voiced))
                start = max(0, first - 1) * frame  # 1 フレーム (50ms) のプリロールを残す
                trimmed_lead = start / sr
                vox = vox[:, start:]
            alignment = {"method": "onset", "shift_seconds": round(-trimmed_lead, 3)}
        # 手動オフセット: 正で遅らせる (先頭に無音を足す)、負で早める。
        shift = int(round(float(vocal_offset) * sr))
        if shift > 0:
            vox = np.pad(vox, ((0, 0), (shift, 0)), mode="constant")
        elif shift < 0:
            vox = vox[:, min(-shift, vox.shape[1]):]
        if aligned_vocal_path is not None:
            # 整列済みの歌声 (無加工) を DAW 用に残す。
            aligned_vocal_path.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(aligned_vocal_path), vox.T, sr, subtype="PCM_24")

        chain = [
            Compressor(threshold_db=-20.0, ratio=3.0, attack_ms=10.0, release_ms=150.0),
            HighpassFilter(cutoff_frequency_hz=80.0),
        ]
        if presence_db:
            chain.append(HighShelfFilter(cutoff_frequency_hz=2500.0, gain_db=float(presence_db)))
        vox = Pedalboard(chain)(vox, sr)

        if vox.shape[0] != inst.shape[0]:
            if inst.shape[0] == 1:
                inst = np.repeat(inst, vox.shape[0], axis=0)
            elif vox.shape[0] == 1:
                vox = np.repeat(vox, inst.shape[0], axis=0)

        # 出力長は常に元インストの長さ: 歌が短ければ無音で埋め、長ければ切る
        # (min() で揃えるとトリムした分だけ元インストの末尾が黙って欠ける)。
        placed_seconds = vox.shape[1] / sr  # トリム・オフセット後の歌声の長さ
        length = inst.shape[1]
        if vox.shape[1] < length:
            vox = np.pad(vox, ((0, 0), (0, length - vox.shape[1])), mode="constant")
        vox_part = vox[:, :length]
        inst_part = inst

        # ② レベル整合: 有声区間の歌声 RMS を、インスト RMS × level_ratio に合わせる。
        auto_gain = 1.0
        env2, thr2, frame2 = self._vocal_envelope(vox_part, sr)
        voiced2 = env2 > thr2 if env2.size else np.zeros(0, dtype=bool)
        covered_seconds = float(voiced2.sum() * frame2 / sr) if voiced2.size else 0.0
        if auto_level and voiced2.any():
            voiced_rms = float(np.sqrt((env2[voiced2] ** 2).mean()))
            inst_rms = float(np.sqrt((inst_part.mean(axis=0) ** 2).mean())) if length else 0.0
            if voiced_rms > 0 and inst_rms > 0:
                auto_gain = float(np.clip(inst_rms * float(level_ratio) / voiced_rms, 0.5, 8.0))
        total_gain = auto_gain * float(vocal_gain)

        mixed = (vox_part * total_gain + inst_part).astype(np.float32)
        # pedalboard の Limiter はメイクアップゲイン (最大 +4.75dB) と圧縮を元インストにも
        # 掛けてしまうので使わない。クリップしそうなときだけ全体を一律に下げる
        # (音色・ダイナミクスは変えず、下げ幅も必要最小限)。判定はサンプル値ではなく
        # 4 倍オーバーサンプリングの true peak (MP3 化や D/A でのサンプル間クリップ対策)。
        mixed, peak_gain, peak_before_db = limit_true_peak(mixed, sr, settings.mix_true_peak_ceiling_db)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        pre_master = out_path.with_name("pre_master.wav")
        # float のまま書くと WAV 既定の 16bit に落ちるので 24bit を明示する。
        sf.write(str(pre_master), mixed.T, sr, subtype="PCM_24")
        if master:
            try:
                import matchering as mg
                mg.process(target=str(pre_master), reference=str(instrumental_path),
                           results=[mg.pcm24(str(out_path))])
            except Exception as exc:  # noqa: BLE001 - マスタリング失敗は致命的でない
                logger.warning(f"Mastering failed, using unmastered mix: {exc}")
                shutil.copy(pre_master, out_path)
        else:
            shutil.copy(pre_master, out_path)

        mixed_seconds = length / sr
        if alignment.get("method") == "onset" and trimmed_lead > 0.5:
            warnings.append(
                f"YuE2 出力の先頭 {trimmed_lead:.1f}秒 は無声 (イントロ) だったためトリムし、"
                f"歌い出しを {max(0.0, float(vocal_offset)):.1f}秒 に揃えました。")
        if mixed_seconds > 0 and covered_seconds < 0.6 * mixed_seconds:
            warnings.append(
                f"歌声はミックス {mixed_seconds:.1f}秒 のうち {covered_seconds:.1f}秒 しかカバーしていません。"
                "歌詞を増やす (旋律の音数に近い音節数にする) と歌唱区間が伸びます。")
        if placed_seconds > inst_seconds + 2.0:
            warnings.append(
                f"歌声 (配置後 {placed_seconds:.1f}秒) が元インスト {inst_seconds:.1f}秒 より長いため、"
                "インストの長さで切りました。")
        elif placed_seconds < inst_seconds - 2.0:
            warnings.append(
                f"歌声は {placed_seconds:.1f}秒 で終わり、それ以降 ({inst_seconds:.1f}秒 まで) は"
                "元インストのみです。")
        return {
            "path": out_path, "sample_rate": sr, "warnings": warnings,
            "vocal_seconds": round(vocal_seconds, 2), "inst_seconds": round(inst_seconds, 2),
            "mixed_seconds": round(mixed_seconds, 2),
            "trimmed_lead_seconds": round(trimmed_lead, 2),
            "vocal_offset": float(vocal_offset),
            "vocal_coverage_seconds": round(covered_seconds, 2),
            "auto_gain": round(auto_gain, 3), "total_gain": round(total_gain, 3),
            "true_peak_before_db": round(peak_before_db, 2) if np.isfinite(peak_before_db) else None,
            "peak_gain": round(peak_gain, 3),
            "alignment": alignment,
            "aligned_vocal_path": str(aligned_vocal_path) if aligned_vocal_path is not None else None,
        }

    @staticmethod
    def to_mp3(src: Path, dst: Optional[Path] = None, bitrate: str = "320k") -> Optional[Path]:
        """ブラウザ再生/配布用の MP3 を作る。失敗しても元ファイルで再生できるので致命的でない。"""
        dst = dst or src.with_suffix(".mp3")
        try:
            from pydub import AudioSegment

            AudioSegment.from_file(str(src)).export(str(dst), format="mp3", bitrate=bitrate)
            return dst
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"MP3 transcode failed for {src.name}: {exc}")
            return None

    @staticmethod
    def sample_rate_of(path: Path) -> Optional[int]:
        """実ファイルのサンプリングレート (配信レートを推測せずに報告するため)。"""
        try:
            import soundfile as sf
            return int(sf.info(str(path)).samplerate)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"Could not read sample rate of {path.name}: {exc}")
            return None

    @staticmethod
    def web_url(path: Path) -> str:
        """outputs/ 配下の実パスを静的配信 URL に変換する。"""
        return "/outputs/" + path.resolve().relative_to(settings.output_dir.resolve()).as_posix()

    @staticmethod
    def new_task_id(prefix: str) -> str:
        return f"{prefix}_{uuid.uuid4().hex[:8]}"


yue2_service = Yue2Service()

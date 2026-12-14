"""歌付与 v2 試作の共通部品（CPU だけで動く）。

方針（2026-12-10、memory: suno-level-review-2026-12）:
    生成モデル (ACE-Step lego) の仮歌から「旋律とタイミング」だけを借り、
    利用者の歌詞を DiffSinger で楽譜どおりに歌い直し、元インストは加工せずに重ねる。

素材は 2026-11-15 の実曲の歌付与 (outputs/vocal_overlay/ov_91ccaa64) に残っている
区間ごとの採用テイク (歌声ステム + Whisper の単語時刻) を使う。GPU は使わない。
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

ROOT = Path(__file__).resolve().parents[2]          # F:\AI-i-m-s\suno-ai
SERVER = ROOT / "server"
if str(SERVER) not in sys.path:
    sys.path.insert(0, str(SERVER))

HERE = Path(__file__).resolve().parent
WORK = HERE / "work"                                 # 生成物 (git 管理外)
RUN_DIR = ROOT / "outputs" / "vocal_overlay" / "ov_91ccaa64"
WHISPER_DIR = Path.home() / ".cache" / "whisper"


def load_run(run_dir: Path = RUN_DIR) -> Dict:
    return json.loads((run_dir / "overlay.json").read_text(encoding="utf-8"))


@dataclass
class SectionSource:
    index: int            # 1 始まり
    label: str
    start: float          # 曲頭からの秒
    end: float
    lyrics: str           # タグ行つきの原文
    stem: Path            # 採用テイクの歌声ステム (区間の頭が 0 秒)
    words: Optional[Path]  # Whisper の単語時刻 (.words.json)


def section_sources(run: Dict, run_dir: Path = RUN_DIR) -> List[SectionSource]:
    takes = {(t["section"], t["take"]): t for t in run["takes"]}
    out: List[SectionSource] = []
    for s in run["result"]["sections"]:
        t = takes.get((s["section"], s["selected_take"]))
        if t is None or not t.get("vocal_url"):
            raise FileNotFoundError(f"section {s['section']}: selected take has no stem")
        stem = ROOT / t["vocal_url"].split("?")[0].lstrip("/")
        words = stem.with_suffix(".words.json")
        out.append(SectionSource(s["section"], s["label"], float(s["start"]), float(s["end"]),
                                 s["lyrics"], stem, words if words.exists() else None))
    return out


def voice(fix_mel_base: bool = False):
    """DiffSinger の音源。換算はアプリ本体 (diffsinger_engine) に入った (2026-12-10)。
    fix_mel_base=True は本体の修正前に使っていた二重換算になるので使わない。

    2026-12-10 の発見: コシラズの acoustic.onnx は自然対数のメル (dsconfig の mel_base: e) を出すが、
    コミュニティボコーダー (nsf_hifigan 2022 / 2024.02) は常用対数のメルを受け取る (OpenUtau は
    vocoder 側の mel_base の既定を 10 として換算している)。換算しないと高域が 20-30 dB 落ちて
    こもった声になる。自然な歌声 2 例をメル → ボコーダーで再合成した帯域誤差:
        ln のまま 12.2 / 11.6 dB   log10 に換算 0.7 / 0.6 dB
    """
    from core.config import settings
    from diffsinger_engine import DiffSingerVoice

    v = DiffSingerVoice(settings.diffsinger_voicebank_dir, settings.diffsinger_vocoder_path)
    if fix_mel_base:
        original = v._run

        def run(name, feeds):
            if name == "vocoder":
                feeds = dict(feeds, mel=(feeds["mel"] * np.float32(np.log10(np.e))).astype(np.float32))
            return original(name, feeds)
        v._run = run
    return v


def kana_of(text: str) -> str:
    """比較用のかな (vocal_align の正規化と同じ: ひらがな、記号なし、長音は母音に)。"""
    from vocal_align import _kana
    return _kana(text)


def edit_distance(a: str, b: str) -> int:
    """Levenshtein 距離 (置換・挿入・削除すべて 1)。"""
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        prev = cur
    return prev[-1]


def midi_of_hz(hz: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return 69.0 + 12.0 * np.log2(hz / 440.0)


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1, default=float), encoding="utf-8")

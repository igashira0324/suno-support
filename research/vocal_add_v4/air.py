"""歌声に息の成分を足す。合成の声の「きれいすぎる高い倍音」を人の声に近づけるのと、指定した行をささやき声にするのに使う。CPU だけ、1 曲 20 秒ほど。

    server/venv air.py ov_xxxxxxxx 版の名前 --out 名前 [--air 1.0] [--whisper 100 402] [--from v3|v4]

息の音 = 声のスペクトルの形 (口の形) をまねた雑音。声帯の開閉に合わせて強弱を付けるので、声とは別の「サー」という音に聞こえにくい。
  --air      3.5 kHz より上に足す量 (1 = 人の歌のふつうの割合。buzz_check.py で測ったもの)
  --whisper  ささやく行。声そのものを下げて、全部の高さに息を足す
"""
from __future__ import annotations

from typing import Optional, Sequence, Tuple

import numpy as np

SIZE, HOP = 2048, 256


def envelope(S: np.ndarray, sr: int, quefrency: float = 0.0022) -> np.ndarray:
    """スペクトルの形 (倍音の山と谷をならしたもの)。山の高さに合わせて、少し持ち上げる。"""
    log = np.log(np.abs(S) + 1e-7)
    full = np.concatenate([log, log[-2:0:-1]], axis=0)
    c = np.fft.ifft(full, axis=0).real
    keep = int(quefrency * sr)
    c[keep:-keep] = 0.0
    return np.exp(np.fft.fft(c, axis=0).real[: S.shape[0]])


def breath(voice: np.ndarray, sr: int, f0: np.ndarray, rate: float, weight: np.ndarray, *, seed: int = 1) -> np.ndarray:
    """voice と同じ長さの息の音。weight = (周波数, コマ) ごとの量 (0〜)。声の出ていない所では、子音や息がもう雑音なので足さない。"""
    import librosa
    rng = np.random.default_rng(seed)
    S = librosa.stft(voice, n_fft=SIZE, hop_length=HOP)
    N = librosa.stft(rng.standard_normal(len(voice)).astype(np.float32), n_fft=SIZE, hop_length=HOP)
    N /= np.sqrt(np.mean(np.abs(N) ** 2)) + 1e-9
    w = weight[:, : S.shape[1]]
    out = librosa.istft(envelope(S, sr)[:, : w.shape[1]] * w * N[:, : w.shape[1]], hop_length=HOP, length=len(voice))
    t = np.arange(len(voice)) / sr
    at = np.arange(len(f0)) / rate
    live = f0 > 0
    if live.sum() < 2:
        return np.zeros_like(voice)
    hz = np.interp(t, at[live], f0[live])
    on = np.interp(t, at, live.astype(float))
    pulse = 1.0 + 0.55 * np.cos(2 * np.pi * np.cumsum(hz) / sr)                # 声帯が開くときに息が強くなる
    return (out * pulse * on).astype(np.float32)


def curves(spans: Sequence[Tuple[float, float]], sr: int, frames: int, air: float, whisper: float = 1.0) -> Tuple[np.ndarray, np.ndarray]:
    """(周波数, コマ) ごとの息の量と、コマごとの声の量 (倍率)。spans = ささやく所 [(始まり, 終わり), …] 秒。"""
    f = np.linspace(0, sr / 2, SIZE // 2 + 1)
    t = np.arange(frames) * HOP / sr
    soft = np.zeros(frames)
    for a, b in spans:
        soft = np.maximum(soft, np.clip(np.minimum(t - (a - 0.08), (b + 0.08) - t) / 0.08, 0, 1))
    high = np.clip((f - 2800) / 3200, 0, 1) ** 1.2                             # 高い帯ほど息が多い
    wide = np.clip((f - 400) / 900, 0, 1)
    return air * 1.5 * high[:, None] * (1 - soft)[None] + whisper * 0.75 * wide[:, None] * soft[None], 1.0 - 0.55 * whisper * soft


def breathe(voice: np.ndarray, sr: int, f0: np.ndarray, rate: float, *, air: float = 1.0, spans: Sequence[Tuple[float, float]] = (), whisper: float = 1.0, seed: int = 1) -> np.ndarray:
    frames = len(voice) // HOP + 1
    weight, keep = curves(spans, sr, frames, air, whisper)
    dry = voice * np.interp(np.arange(len(voice)) / HOP, np.arange(frames), keep).astype(np.float32)
    return dry + breath(voice, sr, f0, rate, weight, seed=seed)


def main() -> None:
    import argparse
    import json
    import shutil
    import sys
    from pathlib import Path

    import soundfile as sf
    here = Path(__file__).resolve().parent
    sys.path[:0] = [str(here), str(here.parents[1] / "server")]
    from f0_track import track
    from follow_check import voice_path
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("name")
    ap.add_argument("--out", required=True)
    ap.add_argument("--air", type=float, default=1.0)
    ap.add_argument("--whisper", nargs="*", type=int, default=[])
    ap.add_argument("--file", default="", help="voice.wav など。省くと、測るときと同じファイル")
    a = ap.parse_args()
    source = voice_path(a.task, a.name)
    source = source.parent / a.file if a.file else source
    v3 = here.parent / "vocal_add_v3" / "work" / f"fs_{a.task}"
    score: Optional[dict] = None
    for folder in (source.parent, v3 / a.name):
        if (folder / "score.json").exists():
            score = json.loads((folder / "score.json").read_text(encoding="utf-8"))
    if score is None:
        job = json.loads((source.parent / "job.json").read_text(encoding="utf-8"))
        score = json.loads((v3 / job["voice"] / "score.json").read_text(encoding="utf-8"))
    rows = [n for s in score["sections"] for n in s["notes"]]
    spans = [(min(n["start"] for n in rows if n["line"] == k), max(n["end"] for n in rows if n["line"] == k)) for k in a.whisper]
    x, sr = sf.read(str(source), dtype="float32", always_2d=True)
    f0, rate = track(source)
    out = np.stack([breathe(x[:, c], sr, f0, rate, air=a.air, spans=spans, seed=c + 1) for c in range(x.shape[1])], 1)
    folder = here / "work" / a.task / a.out
    folder.mkdir(parents=True, exist_ok=True)
    sf.write(str(folder / "render.wav"), out, sr, subtype="PCM_24")
    (folder / "score.json").write_text(json.dumps(score, ensure_ascii=False), encoding="utf-8")
    if (source.parent / "job.json").exists():
        shutil.copy(source.parent / "job.json", folder / "job.json")
    print(folder)


if __name__ == "__main__":
    main()

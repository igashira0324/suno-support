"""歌の音作り (ボーカルチェーン) を何通りも作り、数値で絞る。元インストは一切加工しない。

    歌 (モノラル) → ハイパス → ディエッサー (高域だけ圧縮) → コンプ → EQ (ローミッド削り・存在感)
       → 拍に合わせたディレイと短いリバーブ (送り) → 音量を合わせる → 元インストに足す
       → true peak が -1 dBTP を超えたら全体を一律に下げる (インストの形は変えない)

各案について測るもの (CPU、数秒):
    band_snr_db   歌っている区間の 1-4 kHz で、歌がインストより何 dB 上か (言葉の聞こえやすさの目安)
    level_db      歌っている区間の全帯域で、歌がインストより何 dB 上か
    sibilance     歌の 6-10 kHz の割合 (dB)。大きいと「サ行が刺さる」
    null_db       書き出した 2 つのファイルの差 (ミックス − 歌) と、元インスト × 一律ゲインの差。-90 dB 以下なら「インストは無加工」
選び方: band_snr_db が 4-8 dB、level_db が +1〜+5 dB に入る案のうち、両者の中心に近いもの。
上位だけを evaluate.py で書き起こして最終判断する (聴取ページは listen_page.py)。

使い方: python mixchain.py --vocal work/vocal_dry.wav --tag v2 [--top 4]
"""
from __future__ import annotations

import argparse
import itertools
import json
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf
from pedalboard import (Compressor, Delay, Gain, HighpassFilter, HighShelfFilter, LowpassFilter,
                        PeakFilter, Pedalboard, Reverb)

from v2lib import WORK, load_run, save_json

SR = 44100


def load_inst(path: str) -> np.ndarray:
    y, _ = librosa.load(path, sr=SR, mono=False)
    return np.atleast_2d(y).astype(np.float32)


def deess(v: np.ndarray, amount_db: float) -> np.ndarray:
    """6 kHz 以上だけを強めに圧縮して戻す簡易ディエッサー。"""
    if amount_db <= 0:
        return v
    hi = Pedalboard([HighpassFilter(6000)])(v, SR)
    lo = v - hi
    comp = Pedalboard([Compressor(threshold_db=-30 - amount_db, ratio=6, attack_ms=1, release_ms=40)])(hi, SR)
    return lo + comp


CARVE: list = []   # (中心周波数, 持ち上げ dB)。main() が歌とインストのスペクトルから決める


def carve_bands(v: np.ndarray, inst: np.ndarray, mask: np.ndarray, max_db: float = 4.0) -> list:
    """歌っている区間で、1/3 オクターブ帯ごとに (インスト − 歌) の差を測り、歌が負けている帯域を返す。
    全体の音量差は差し引く (帯域の形だけを見る)。"""
    centres = [800 * 2 ** (k / 3) for k in range(0, 10)]          # 800 Hz 〜 5 kHz
    diffs = []
    for c in centres:
        lo, hi = c / 2 ** (1 / 6), c * 2 ** (1 / 6)
        diffs.append(band_db(inst, lo, hi, mask) - band_db(v, lo, hi, mask))
    diffs = np.array(diffs) - np.median(diffs)
    return [(round(c), round(float(min(max_db, d)), 2)) for c, d in zip(centres, diffs) if d > 1.0]


def chain(v: np.ndarray, p: dict, beat: float) -> np.ndarray:
    """モノラルの歌 → ステレオの歌 (ドライ + 送り)。"""
    dry = Pedalboard([HighpassFilter(p["hpf"])])(v, SR)
    dry = deess(dry, p["deess"])
    dry = Pedalboard([
        Compressor(threshold_db=-22, ratio=p["ratio"], attack_ms=8, release_ms=120),
        PeakFilter(cutoff_frequency_hz=320, gain_db=-2.5, q=1.0),
        PeakFilter(cutoff_frequency_hz=3000, gain_db=p["presence"], q=0.9),
        HighShelfFilter(cutoff_frequency_hz=10000, gain_db=p["air"]),
    ])(dry, SR)
    if p.get("carve"):
        # インストに埋もれる帯域だけ歌を持ち上げる (インストは触らない)
        dry = Pedalboard([PeakFilter(cutoff_frequency_hz=f, gain_db=g * p["carve"], q=2.0)
                          for f, g in CARVE])(dry, SR)
    send = Pedalboard([HighpassFilter(250), LowpassFilter(7000)])(dry, SR)
    wet = np.zeros_like(dry)
    if p["delay"]:
        wet += Pedalboard([Delay(delay_seconds=beat * p["delay"], feedback=0.25, mix=1.0),
                           Gain(-12)])(send, SR)
    if p["reverb"] > 0:
        rv = Pedalboard([Reverb(room_size=p["room"], damping=0.5, wet_level=1.0, dry_level=0.0,
                                width=1.0)])(np.stack([send, send]), SR)
        rev = rv * p["reverb"]
    else:
        rev = np.zeros((2, len(dry)), dtype=np.float32)
    left = dry + wet * 0.9
    right = dry + wet * 1.1          # ディレイは左右で少し差をつけて広げる
    return np.stack([left, right]).astype(np.float32) + rev.astype(np.float32)


def band_db(x: np.ndarray, lo: float, hi: float, mask: np.ndarray) -> float:
    S = np.abs(librosa.stft(x, n_fft=2048, hop_length=512)) ** 2
    f = librosa.fft_frequencies(sr=SR, n_fft=2048)
    band = S[(f >= lo) & (f < hi)].sum(0)[: len(mask)]
    return 10 * np.log10(band[mask[: len(band)]].mean() + 1e-12)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--vocal", default=str(WORK / "vocal_dry.wav"))
    ap.add_argument("--tag", default="v2")
    ap.add_argument("--top", type=int, default=4)
    ap.add_argument("--grid", default="", help='JSON で探索範囲を上書き (例 {"level":[3,5]})')
    args = ap.parse_args()

    from mix_utils import limit_true_peak
    run = load_run()
    inst = load_inst(run["instrumental_path"])
    v, vsr = sf.read(args.vocal, dtype="float32")
    if v.ndim > 1:
        v = v.mean(1)
    if vsr != SR:
        v = librosa.resample(v, orig_sr=vsr, target_sr=SR)
    n = inst.shape[1]
    v = np.pad(v, (0, max(0, n - len(v))))[:n]
    beat = json.loads((WORK / "melody.json").read_text(encoding="utf-8"))["tempo_beat_gap"]

    # 歌っている区間 (歌の RMS が最大から -30 dB 以内のフレーム)
    rms = librosa.feature.rms(y=v, frame_length=2048, hop_length=512)[0]
    mask = 20 * np.log10(rms + 1e-9) > 20 * np.log10(rms.max()) - 30
    inst_m = inst.mean(0)
    inst_band = band_db(inst_m, 1000, 4000, mask)
    inst_all = band_db(inst_m, 60, 16000, mask)

    grid = {
        "hpf": [110], "deess": [0, 4], "ratio": [3.0], "presence": [2.0, 4.0], "air": [1.5],
        "delay": [0, 0.5], "reverb": [0.10, 0.20], "room": [0.35], "level": [1.0, 3.0, 5.0],
    }
    grid["carve"] = [0]
    if args.grid:
        grid.update(json.loads(args.grid))
    CARVE[:] = carve_bands(v, inst_m, mask)
    print("carve bands", CARVE)
    keys = list(grid)
    out_dir = WORK / f"mix_{args.tag}"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for combo in itertools.product(*grid.values()):
        p = dict(zip(keys, combo))
        voc = chain(v, p, beat)
        vm = voc.mean(0)
        # 音量: 歌っている区間で、歌 (全帯域) がインストより level dB 上になるように
        gain_db = p["level"] - (band_db(vm, 60, 16000, mask) - inst_all)
        voc = voc * 10 ** (gain_db / 20)
        vm = voc.mean(0)
        rows.append({**p, "gain_db": round(gain_db, 2),
                     "band_snr_db": round(band_db(vm, 1000, 4000, mask) - inst_band, 2),
                     "level_db": round(band_db(vm, 60, 16000, mask) - inst_all, 2),
                     "sibilance": round(band_db(vm, 6000, 10000, mask) - band_db(vm, 60, 16000, mask), 2),
                     "_voc": voc})

    def badness(r):
        return abs(r["band_snr_db"] - 6.0) / 2.0 + abs(r["level_db"] - 3.0) / 2.0 \
            + max(0.0, r["sibilance"] + 12.0) / 3.0
    rows.sort(key=badness)
    summary = []
    for rank, r in enumerate(rows):
        voc = r.pop("_voc")
        r["badness"] = round(badness(r), 3)
        if rank < args.top:
            mix = inst + voc
            mix, g, before = limit_true_peak(mix, SR, -1.0)
            r["peak_gain_db"] = round(20 * np.log10(g), 2)
            name = f"{args.tag}_mix{rank + 1}"
            sf.write(out_dir / f"{name}.wav", mix.T, SR, subtype="PCM_24")
            sf.write(out_dir / f"{name}_vocal.wav", (voc * g).T, SR, subtype="PCM_24")
            # 無加工の確認: 書き出したミックスから書き出した歌を引くと、元インスト × 同じゲインに戻るはず
            alone = sf.read(out_dir / f"{name}.wav")[0].T - sf.read(out_dir / f"{name}_vocal.wav")[0].T
            r["null_db"] = round(20 * np.log10(np.max(np.abs(alone - inst * g)) + 1e-12), 1)
            r["file"] = str(out_dir / f"{name}.wav")
        summary.append(r)
    save_json(out_dir / "variants.json", summary)
    for r in summary[: args.top]:
        print(json.dumps({k: r[k] for k in ("file", "level", "presence", "deess", "delay", "reverb", "carve",
                                            "band_snr_db", "level_db", "sibilance", "null_db", "badness")},
                         ensure_ascii=False, default=float))
    print(len(summary), "variants ->", out_dir / "variants.json")


if __name__ == "__main__":
    main()

"""Flash に歌わせた音声 (flash_song.py) から歌を取り出し、フレーズごとに元の伴奏の拍へ合わせて重ねる。

    server/venv flash_fit.py ov_xxxxxxxx band_1 [band_2 …] [--level 3.0] [--keep]

1. 歌を分離する (solo のように伴奏の無いものはそのまま使う)
2. 楽譜の音符と実際に歌われた音程を時間の流れに沿って対応させる
3. フレーズごとに「楽譜の時刻 = a + b × 歌われた時刻」を当てはめ、わずかな伸縮 (±3% まで) とずらしで元の伴奏の小節に乗せる
4. 元の伴奏はそのまま、歌だけを足す。音程・時刻のずれと、休みの所に残った音の大きさを測る
出力: work/fs_<ov_…>/<名前>/{vocals.wav, voice.wav, vocal.wav, mix.wav, fit.json, score.json}
      (vocals = 分離したまま、voice = 拍に合わせたまま、vocal = 音量などを整えて伴奏に重ねたもの)
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import time
import warnings
from pathlib import Path
from typing import Dict, List, Tuple

warnings.filterwarnings("ignore")
if os.name == "nt":
    ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "server")]

import numpy as np  # noqa: E402

SR, HOP, OUT_SR = 22050, 256, 48000
FT = HOP / SR
SOUNDING = -12                  # 楽譜は、実際に歌われる高さより 1 オクターブ上に書いてある
REST = 0.18                     # これより長い休みでフレーズを分ける (秒)
MAX_STRETCH = 0.03
ALONE_DB = -20.0                # 歌以外の音が、歌よりこれ以上小さければ独唱とみなす


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


# ── 歌を取り出して音程を測る ─────────────────────────────────────────────
def take_voice(folder: Path) -> Path:
    """歌だけの音声。分離してみて歌以外がほとんど無ければ、元の音をそのまま使う (分離で音が傷むため)。
    前に取り出したものがあれば使うが、そのあとで歌わせ直していたら (元の音のほうが新しければ)、取り出し直す。"""
    vocals, music = folder / "vocals.wav", folder / "music.wav"
    if vocals.exists() and not (music.exists() and music.stat().st_mtime > vocals.stat().st_mtime):
        return vocals
    from flash_song import Lease
    from separation import separate_vocals
    with Lease():
        found = separate_vocals(music, folder / "sep")
    import librosa
    import soundfile as sf
    whole, sr = sf.read(str(music), dtype="float32", always_2d=True)
    voice, _ = librosa.load(str(found.vocal_path), sr=sr, mono=False)
    voice = np.atleast_2d(voice).T[:len(whole)]
    other = 10 * np.log10(np.mean((whole[:len(voice)] - voice) ** 2) / np.mean(voice ** 2))
    alone = other < ALONE_DB
    if alone:
        sf.write(str(vocals), whole, sr, subtype="PCM_24")
    else:
        found.vocal_path.replace(vocals)
    print(f"  分離 {found.model_key} {found.seconds}s 歌以外の音 {other:.1f} dB{' → 分離せずに使う' if alone else ''} {found.warnings or ''}", flush=True)
    return vocals


def pitch_track(path: Path) -> Tuple[np.ndarray, np.ndarray]:
    """(MIDI 音高、歌っていない所は NaN) と音量 (dB)。結果は隣に保存する。"""
    cache = path.with_suffix(".f0.npz")
    if cache.exists() and cache.stat().st_mtime > path.stat().st_mtime:
        d = np.load(cache)
        return d["midi"], d["level"]
    import librosa
    y, _ = librosa.load(str(path), sr=SR, mono=True)
    f0, voiced, _ = librosa.pyin(y, fmin=130, fmax=1000, sr=SR, hop_length=HOP, frame_length=2048)
    midi = np.where(voiced, librosa.hz_to_midi(np.nan_to_num(f0, nan=440.0)), np.nan)
    level = 20 * np.log10(librosa.feature.rms(y=y, frame_length=1024, hop_length=HOP)[0][:len(midi)] + 1e-9)
    midi[level < np.percentile(level, 95) - 32] = np.nan
    np.savez(cache, midi=midi, level=level)
    return midi, level


# ── 楽譜と対応させる ─────────────────────────────────────────────────────
def rough_path(want: np.ndarray, midi: np.ndarray) -> np.ndarray:
    """楽譜の時刻 (フレーム) → 歌われた時刻のおおよその対応。曲の途中でテンポが変わっていくテイク (110 → 119 BPM など) も追う。"""
    from librosa.sequence import dtw
    step = 4
    a, b = want[::step, None], midi[None, ::step]
    both = ~np.isnan(a) & ~np.isnan(b)
    cost = np.where(both, np.minimum(np.abs(np.nan_to_num(a - b)), 3.0) / 3.0, np.where(np.isnan(a) & np.isnan(b), 0.0, 0.5))
    _, path = dtw(C=cost, step_sizes_sigma=np.array([[1, 1], [1, 2], [2, 1]]), weights_add=np.array([0.0, 0.1, 0.1]))
    x, y = path[::-1, 0] * step, path[::-1, 1] * step
    keep = ~np.isnan(want[np.minimum(x, len(want) - 1)])       # 休みの所は対応がはっきりしないので、歌の所だけでならす
    x, y = x[keep], y[keep]
    nodes, at = np.arange(0, len(want) + 170, 170), []         # 約 2 秒ごとに、前後 6 秒の直線で
    for n in nodes:
        near = np.abs(x - n) < 517
        if near.sum() > 40 and np.ptp(x[near]) > 250:
            slope, start = np.polyfit(x[near], y[near], 1)
            at.append((n, slope * n + start, slope))
    known = np.array(at)
    out = np.interp(np.arange(len(want)), known[:, 0], known[:, 1])
    first, last = known[0], known[-1]                          # 歌の始まる前と終わった後は、端の傾きのまま延ばす
    u = np.arange(len(want))
    out = np.where(u < first[0], first[1] + (u - first[0]) * first[2], out)
    return np.where(u > last[0], last[1] + (u - last[0]) * last[2], out)


def follow(notes: List[Tuple[float, float, int]], midi: np.ndarray, total: float) -> Tuple[np.ndarray, Dict]:
    """notes = (楽譜の始まり, 終わり, 鳴る高さ) 秒。楽譜の時刻 (FT ごと) → 歌われた時刻の対応を返す。"""
    frames = int(np.ceil(total / FT)) + 1
    want = np.full(frames, np.nan)
    for a, b, p in notes:
        want[int(round(a / FT)):max(int(round(a / FT)) + 1, int(round(b / FT)))] = p

    def cost(at: np.ndarray, score: np.ndarray) -> np.ndarray:
        inside = (at >= 0) & (at < len(midi))
        sung = np.where(inside, midi[np.clip(at, 0, len(midi) - 1)], np.nan)
        both = ~np.isnan(sung) & ~np.isnan(score)
        out = np.where(both, np.minimum(np.abs(np.nan_to_num(sung - score)), 3.0) / 3.0, 0.0)
        out = np.where(np.isnan(sung) & ~np.isnan(score), 0.5, out)        # 子音・息継ぎ
        return np.where(~np.isnan(sung) & np.isnan(score), 0.5, out)

    # まずおおよその対応 (テンポの違いと、その移り変わり) を出し、次に、そのまわりで少しずつ動くずれを追う
    rough = rough_path(want, midi)
    middle = np.round(rough).astype(int)
    reach = int(0.7 / FT)
    lags = np.arange(-reach, reach + 1)
    move = 0.25
    best, back = cost(middle[0] + lags, np.full(len(lags), want[0])) + 0.002 * np.abs(lags), []
    for n in range(1, frames):
        options = np.stack([np.concatenate([[np.inf], best[:-1]]) + move, best, np.concatenate([best[1:], [np.inf]]) + move])
        choice = np.argmin(options, axis=0)
        back.append(choice)
        best = options[choice, np.arange(len(lags))] + cost(middle[n] + lags, np.full(len(lags), want[n])) + 0.0002 * np.abs(lags) * FT
    path = [int(np.argmin(best))]
    for choice in reversed(back):
        path.append(path[-1] + int(choice[path[-1]]) - 1)
    at = middle + lags[np.array(path[::-1])]
    slopes = np.diff(rough[::860]) / 860                       # 約 10 秒ごとの、歌われた長さ ÷ 楽譜の長さ
    return at * FT, {"speed": round(float((rough[-1] - rough[0]) / (frames - 1)), 4), "speed_range": [round(float(x), 3) for x in (slopes.min(), slopes.max())],
                     "cost": round(float(cost(at, want)[~np.isnan(want)].mean()), 3)}


def phrases(notes: List[dict]) -> List[List[dict]]:
    out: List[List[dict]] = []
    for n in notes:
        if out and n["score"][0] - out[-1][-1]["score"][1] < REST and n["section"] == out[-1][-1]["section"]:
            out[-1].append(n)
        else:
            out.append([n])
    return out


def fit_line(sung: np.ndarray, target: np.ndarray, usual: float) -> Tuple[float, float]:
    """target ≈ a + b·sung。音符が少ない・短いフレーズでは、曲全体のテンポ比をそのまま使う。"""
    b = usual
    if len(sung) >= 6 and sung[-1] - sung[0] > 1.5:
        i, j = np.triu_indices(len(sung), 1)
        far = sung[j] - sung[i] > 0.6
        b = float(np.median((target[j] - target[i])[far] / (sung[j] - sung[i])[far]))
        b = float(np.clip(b, usual * (1 - MAX_STRETCH), usual * (1 + MAX_STRETCH)))
    return float(np.median(target - b * sung)), b


# ── 1 テイク ────────────────────────────────────────────────────────────
def fit(task: str, name: str, level_db: float) -> dict:
    import compose_song as C
    folder = HERE / "work" / f"fs_{task}" / name
    lay = read(folder / "layout.json")
    plan, drafts = read(HERE / "work" / f"cs_{task}" / "plan.json"), read(HERE / "work" / f"cs_{task}" / "drafts.json")
    score = C.build_score(plan, drafts)
    score["sections"] = [score["sections"][s["section"]] for s in lay["sections"]]
    (folder / "score.json").write_text(json.dumps(score, ensure_ascii=False), encoding="utf-8")
    unit = 60.0 / lay["tempo"] / 4
    notes = []
    for sec in lay["sections"]:
        times = plan["sections"][sec["section"]]["times"]
        for s, n, p in sec["notes"]:
            at = sec["at"] * 16 + s
            notes.append({"section": sec["section"], "score": (at * unit, (at + n) * unit), "pitch": p + SOUNDING,
                          "target": (times[s], times[s + n])})
    return fit_notes(folder, plan, lay, notes, level_db)


def fit_notes(folder: Path, plan: dict, lay: dict, notes: List[dict], level_db: float) -> dict:
    """notes = [{"section", "score": (楽譜の始まり, 終わり) 秒, "pitch": 鳴る高さ, "target": (伴奏の上の始まり, 終わり) 秒}, …] 時刻順。"""
    import librosa
    import pedalboard
    import soundfile as sf

    import resing

    t0, name = time.time(), folder.name
    vocals = take_voice(folder)
    midi, level = pitch_track(vocals)
    sung_at, found = follow([(n["score"][0], n["score"][1], n["pitch"]) for n in notes], midi, lay["seconds"])

    # 音程: 音符の中ほどの高さと、曲全体の調律のずれ
    gaps = []
    for n in notes:
        a, b = (sung_at[min(int(round(x / FT)), len(sung_at) - 1)] for x in n["score"])
        n["sung"] = (float(a), float(max(b, a + 0.03)))
        part = midi[int(a / FT) + 1:max(int(b / FT), int(a / FT) + 3)] if a >= 0 else np.array([])
        part = part[~np.isnan(part)] if len(part) else part
        n["gap"] = float(np.median(part) - n["pitch"]) if len(part) >= 3 else None
        if n["gap"] is not None and abs(n["gap"]) < 0.6:
            gaps.append(n["gap"])
    tuning = float(np.median(gaps)) if gaps else 0.0
    inst, _ = librosa.load(plan["instrumental"], sr=SR, mono=True, offset=30, duration=60)
    inst_tuning = float(librosa.estimate_tuning(y=librosa.effects.harmonic(inst), sr=SR))
    shift = inst_tuning - tuning
    shift = shift if abs(shift) > 0.08 else 0.0             # 8 セント以内なら触らない

    audio, sr = sf.read(str(vocals), dtype="float32", always_2d=True)
    audio = audio.mean(1)
    if sr != OUT_SR:
        audio = librosa.resample(audio, orig_sr=sr, target_sr=OUT_SR)
    pace = np.array([(a["target"][0], (b["target"][0] - a["target"][0]) / (b["sung"][0] - a["sung"][0]))
                     for a, b in zip(notes, notes[8:]) if b["section"] == a["section"] and b["sung"][0] > a["sung"][0]])
    usual = float(np.median(pace[:, 1]))
    groups = phrases(notes)
    out = np.zeros(int(plan["duration"] * OUT_SR) + OUT_SR, np.float32)
    timing, rows, placed = [], [], []
    for k, group in enumerate(groups):
        sung = np.array([n["sung"][0] for n in group])
        target = np.array([n["target"][0] for n in group])
        near = pace[(pace[:, 0] > target[0] - 12) & (pace[:, 0] < target[-1] + 8), 1]           # このあたりでのテンポ比
        a, b = fit_line(sung, target, float(np.median(near)) if len(near) >= 5 else usual)
        timing += list(a + b * sung - target)
        placed += [[n["section"], round(n["target"][0], 3), n["gap"] and round(n["gap"], 2), round(float(x) * 1000)]
                   for n, x in zip(group, a + b * sung - target)]
        before = groups[k - 1][-1]["sung"][1] if k else 0.0
        after = groups[k + 1][0]["sung"][0] if k + 1 < len(groups) else len(audio) / OUT_SR
        first, last = group[0]["sung"][0], group[-1]["sung"][1]
        start = max(first - 0.45, (before + first) / 2 if k else 0.0, 0.0)      # 子音と息継ぎを残す
        end = min(last + 0.7, max(last + 0.02, after - min(0.45, (after - last) / 2)))
        piece = audio[int(start * OUT_SR):int(end * OUT_SR)]
        if abs(b - 1) > 0.002 or shift:
            piece = pedalboard.time_stretch(piece[None], OUT_SR, stretch_factor=1 / b, pitch_shift_in_semitones=shift)[0]
        fade = min(int(0.015 * OUT_SR), len(piece) // 3)
        piece = piece.copy()
        piece[:fade] *= np.linspace(0, 1, fade)
        piece[-fade:] *= np.linspace(1, 0, fade)
        at = int((a + b * start) * OUT_SR)
        skip = max(0, -at)
        piece = piece[skip:len(out) - at]
        out[at + skip:at + skip + len(piece)] += piece
        rows.append({"section": group[0]["section"], "at": round(float(target[0]), 2), "notes": len(group), "stretch": round(b, 4),
                     "shift": round(a + b * float(sung[0]) - float(sung[0]), 2)})
    sf.write(str(folder / "voice.wav"), out, OUT_SR, subtype="PCM_24")
    mixed = resing.mix_over(out, OUT_SR, plan["instrumental"], level_db)
    sf.write(str(folder / "vocal.wav"), mixed["vocal"].T, resing.MIX_SR, subtype="PCM_24")
    sf.write(str(folder / "mix.wav"), mixed["mix"].T, resing.MIX_SR, subtype="PCM_24")

    known = [n for n in notes if n["gap"] is not None]
    right = [abs(n["gap"] - tuning) < 0.6 for n in known]
    rest = np.ones(len(level), bool)
    for n in notes:
        rest[max(0, int(n["sung"][0] / FT) - 12):int(n["sung"][1] / FT) + 40] = False
    singing = np.percentile(level[~rest], 60)
    timing = np.array(timing)
    result = {"name": name, **found, "notes": len(notes), "clear": round(len(known) / len(notes), 3),
              "right": round(float(np.mean(right)), 3), "wrong_notes": [round(n["gap"], 1) for n, r in zip(known, right) if not r],
              "tuning": round(tuning, 3), "inst_tuning": round(inst_tuning, 3), "stretch": round(usual, 4),
              "timing_ms": [round(float(x) * 1000) for x in np.percentile(timing, [10, 50, 90])],
              "residue_db": round(float(np.percentile(level[rest], 75) - singing), 1) if rest.sum() > 20 else None,
              "gain_db": mixed["vocal_gain_db"], "word_band_db": mixed["word_band_db"], "phrases": rows,
              "each": placed}                               # 音符ごとの [セクション, 時刻, 音程のずれ (半音), 時刻のずれ (ms)]
    (folder / "fit.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{name}: {result['notes']} 音符, 音程が取れた {result['clear']}, うち楽譜どおり {result['right']}, "
          f"時刻のずれ 10/50/90% {result['timing_ms']} ms, 伸縮 {usual:.4f}, 調律 {tuning:+.2f} (伴奏 {inst_tuning:+.2f}), "
          f"休みの残り音 {result['residue_db']} dB, 対応 {found}, {time.time() - t0:.0f}s", flush=True)
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--level", type=float, default=3.0)
    args = ap.parse_args()
    for item in args.names:
        fit(args.task, item, args.level)

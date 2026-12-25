"""歌 (+ ハモリ) と伴奏を混ぜる。伴奏は、歌っている瞬間に、歌と重なる高さの音だけを少し下げて場所を譲る。CPU だけ、1 曲 20 秒ほど。

    server/venv mixdown.py ov_xxxxxxxx --voice <v4 か v3 の版の名前> --out <名前> [--make-room 5] [--piano 4] [--piano-lead 8] [--space 0.10] [--level 3] [--harmony 版:dB:左右 …]

  --make-room  歌と重なる高さの音を下げる最大の量 (dB)。0 なら伴奏には触らない
  --piano      歌っているあいだ、主旋律を弾いている楽器 (ピアノなど) だけを下げる量 (dB)。hear.py が選んだ楽器の音 (song.json) を使う。--stem で替えられる
  --piano-lead 歌っているあいだ、その楽器の主旋律の音だけを下げる量 (dB)。歌が同じ旋律を歌うときに、ガイドメロディーのように重なるのを避ける。伴奏の和音は残る
  --space      歌に足す残響の量。0.35 秒の短い部屋ではなく、曲の広さに合わせた 1.5 秒ほどの響き
  --arc        曲全体の抑揚。区間ごとの力の入れ方 (singing_style.py) に合わせて、静かな区間を下げ、最後のサビを上げる幅 (dB)
  --phrase     フレーズの中の抑揚。山へ向けて少し大きくし、終わりで引く (音量だけ。音程と声の質には触らないので、雑音が出ない)。1 = 設計どおり、0.3 前後がひかえめ
  --harmony    例: harm_low:-9:-0.6 take2:-13:0.8  (主旋律からの大きさ dB、左右 −1〜1)。1 本ごとに 7 ms ずつ遅らせる。
               ふつうはサビだけ。4 つ目に、鳴らす所と大きさの加減を書ける。例: sop:-14:0.3:3=-6,501=-8,6=0  (3 = 区間 3 の全部、501 = 区間 5 の 2 行目、数字は dB。書かない所は鳴らさない)
  --behind     コーラスを主役の後ろへ置く量 (dB)。5 kHz より上 (さ行の息など) をこれだけ下げ、低い響きを切る
  --layer      サビに足す楽器の音 (rerender.py --mode layer の render.wav)。例: strings/render.wav:-8  (伴奏からの大きさ dB)
出力: work/<ov_…>/<out>/{render.wav, vocals.wav, instrumental.wav, mix.json}。すべて同じ大きさの基準 (−14 LUFS、真のピーク −1 dB) にそろえる
"""
from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

import numpy as np

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V3 = ROOT / "research" / "vocal_add_v3" / "work"
sys.path[:0] = [str(ROOT / "server")]
SR = 48000


def load(path) -> np.ndarray:
    import librosa
    y, _ = librosa.load(str(path), sr=SR, mono=False)
    y = np.atleast_2d(y)
    return (np.repeat(y, 2, axis=0) if len(y) == 1 else y[:2]).astype(np.float32)


def voice_file(task: str, name: str) -> Path:
    new, old = HERE / "work" / task / name, V3 / f"fs_{task}" / name
    job = json.loads((new / "job.json").read_text(encoding="utf-8")) if (new / "job.json").exists() else {}
    if job.get("mode") == "voice":
        return new / "render.wav"
    return next(p for p in (new / "vocals.wav", new / "render.wav", old / "vocal.wav") if p.exists())


def score_of(task: str, name: str) -> dict:
    """その歌の元になった楽譜 (いつ、どの行を歌っているか)。"""
    job = HERE / "work" / task / name / "job.json"
    sung = json.loads(job.read_text(encoding="utf-8"))["voice"] if job.exists() else name
    return json.loads((V3 / f"fs_{task}" / sung / "score.json").read_text(encoding="utf-8"))


def fit_length(x: np.ndarray, n: int) -> np.ndarray:
    return x[:, :n] if x.shape[1] >= n else np.pad(x, ((0, 0), (0, n - x.shape[1])))


def make_room(backing: np.ndarray, voice: np.ndarray, depth_db: float) -> np.ndarray:
    """歌と重なる帯だけ、歌っているあいだ伴奏を下げる。真ん中の音は depth_db まで、左右の広がりはその半分まで。"""
    import librosa
    from scipy.ndimage import gaussian_filter1d
    n_fft, hop = 2048, 512
    f = librosa.fft_frequencies(sr=SR, n_fft=n_fft)
    centers = np.geomspace(180, 9000, 26)                       # 聴覚の帯に近い幅 (1/4 オクターブ弱)
    width = np.log2(centers[1] / centers[0])
    shape = np.exp(-0.5 * ((np.log2(np.maximum(f, 1)[None]) - np.log2(centers)[:, None]) / (0.6 * width)) ** 2)
    mid, side = (backing[0] + backing[1]) / 2, (backing[0] - backing[1]) / 2
    M, S, V = (librosa.stft(np.ascontiguousarray(x), n_fft=n_fft, hop_length=hop) for x in (mid, side, voice.mean(0)))
    db = lambda X: 10 * np.log10(shape @ (np.abs(X) ** 2) + 1e-9)  # noqa: E731
    v, b = db(V), db(M)
    here = v > np.percentile(v.max(0), 95) - 40                 # その帯に歌の音があるか
    need = np.clip((v - b + 14) / 12, 0, 1) * here              # 伴奏より 14 dB 以上小さい帯は、下げても歌は聞こえないので触らない
    rate = SR / hop
    held = need.copy()                                          # 歌が切れても 0.2 秒ほどかけて戻す
    keep = np.exp(-1 / (0.20 * rate))
    for t in range(1, held.shape[1]):
        held[:, t] = np.maximum(held[:, t], held[:, t - 1] * keep)
    held = gaussian_filter1d(gaussian_filter1d(held, 0.02 * rate, axis=1), 1.0, axis=0)
    # 帯ごとの下げ幅を、周波数ごとになめらかにつなぐ。端 (180 Hz 未満・9 kHz 以上) は下げない
    curve = np.stack([np.interp(np.log2(np.maximum(f, 1)), np.r_[np.log2(120), np.log2(centers), np.log2(13000)], np.r_[0, col, 0])
                      for col in held.T], axis=1)
    lower = lambda X, d: librosa.istft(X * 10 ** (-d * curve / 20), hop_length=hop, length=backing.shape[1])  # noqa: E731
    m, s = lower(M, depth_db), lower(S, depth_db / 2)
    return np.stack([m + s, m - s]).astype(np.float32)


def only_lead(piano: np.ndarray, lead: list) -> np.ndarray:
    """ピアノの音から、主旋律 [(始まり, 終わり, 高さ), …] の倍音だけを取り出す。音の余韻 0.25 秒も含める。"""
    import librosa
    n_fft, hop = 4096, 1024
    f = librosa.fft_frequencies(sr=SR, n_fft=n_fft)
    frames = piano.shape[1] // hop + 1
    mask = np.zeros((len(f), frames), np.float32)
    for a, b, p in lead:
        hz = 440 * 2 ** ((p - 69) / 12)
        comb = np.zeros(len(f), np.float32)
        for k in range(1, 13):
            wide = max(1.6 * SR / n_fft, k * hz * (2 ** (30 / 1200) - 1))           # ±30 セント。低い倍音では FFT の幅まで
            comb = np.maximum(comb, np.exp(-0.5 * ((f - k * hz) / wide) ** 2))
        i, j, tail = int((a - 0.03) * SR / hop), int(np.ceil(b * SR / hop)), int(0.25 * SR / hop)
        shape = np.r_[np.ones(max(1, j - max(0, i))), np.linspace(1, 0, tail)]
        span = np.arange(max(0, i), min(frames, max(0, i) + len(shape)))
        mask[:, span] = np.maximum(mask[:, span], comb[:, None] * shape[None, :len(span)])
    return np.stack([librosa.istft(librosa.stft(np.ascontiguousarray(x), n_fft=n_fft, hop_length=hop) * mask, hop_length=hop, length=piano.shape[1])
                     for x in piano]).astype(np.float32)


def thin_piano(backing: np.ndarray, piano: np.ndarray, notes: list, depth_db: float) -> np.ndarray:
    """歌っているあいだだけ、伴奏から piano の音を少し引く。フレーズの 0.3 秒前から下げ、歌い終わりから 1.2 秒かけて戻す。"""
    from scipy.ndimage import gaussian_filter1d
    rate = 100
    on = np.zeros(backing.shape[1] * rate // SR + 1, np.float32)
    for a, b in notes:
        on[max(0, int((a - 0.15) * rate)):int((b + 0.45) * rate)] = 1
    on = gaussian_filter1d(on, 0.12 * rate)
    keep = np.exp(-1 / (0.6 * rate))
    for t in range(1, len(on)):
        on[t] = max(on[t], on[t - 1] * keep)
    gain = np.interp(np.arange(backing.shape[1]) / SR, np.arange(len(on)) / rate, 1 - 10 ** (-depth_db * on / 20)).astype(np.float32)
    return backing - piano * gain


def add_layer(layer: np.ndarray, backing: np.ndarray, sections: list, db: float) -> np.ndarray:
    """サビだけに、伴奏から db だけ小さい音で足す。頭は 1.5 秒かけて入れ、次の区間の直前で引く。低音は伴奏に任せる。"""
    from pedalboard import HighpassFilter, HighShelfFilter, Pedalboard
    layer = Pedalboard([HighpassFilter(220), HighShelfFilter(6000, -3.0)])(layer, SR)
    out = np.zeros_like(layer)
    for sec in sections:
        if sec["kind"] != "chorus":
            continue
        a, b = int(sec["start"] * SR), min(layer.shape[1], int((sec["end"] - 0.05) * SR))
        t = np.arange(b - a) / SR
        shape = np.minimum(np.clip(0.35 + 0.65 * t / 1.5, 0, 1), np.clip((t[-1] - t) / 0.5, 0, 1)) * np.clip(t / 0.02, 0, 1)
        level = np.sqrt((backing[:, a:b] ** 2).mean() / max(1e-12, (layer[:, a:b] ** 2).mean())) * 10 ** (db / 20)
        out[:, a:b] = layer[:, a:b] * (shape * level).astype(np.float32)
    return out


def arc(plan: dict, n: int, width: float) -> np.ndarray:
    """曲全体の抑揚: 時刻ごとの倍率。力の入れ方 0.3 (静かな A メロ) と 1.0 (最後のサビ) の差が width dB。区間の境は 1 秒かけて移す。"""
    from scipy.ndimage import gaussian_filter1d
    sys.path.insert(0, str(HERE))
    from singing_style import moods_of
    rate, points = 20, []
    for sec, (power, _) in zip(plan["sections"], moods_of([s["kind"] for s in plan["sections"]])):
        points += [(sec["start"], power[0]), (sec["end"] - 0.01, power[1])]
    t = np.arange(n // SR * rate + 2 * rate) / rate
    curve = gaussian_filter1d(np.interp(t, *zip(*points)), 0.5 * rate)
    return (10 ** (width * (np.interp(np.arange(n) / SR, t, curve) - 0.65) / 0.7 / 20)).astype(np.float32)


def twins(job: dict, name: str, score: dict, here: np.ndarray, sr: int = SR) -> list:
    """重ねる声 name が、主役 (comp.py の版の job.json) と同じテイクになっている行。同じ声が少しずれて重なると、こもった響きになる。"""
    takes, out = job.get("takes") or [], []
    for sec in score["sections"]:
        for line in dict.fromkeys(n["line"] for n in sec["notes"]):
            rows = [n for n in sec["notes"] if n["line"] == line]
            k = (job.get("chosen") or {}).get(str(line))
            middle = int((rows[0]["start"] + rows[-1]["end"]) / 2 * sr)
            if k is not None and takes[k] == name and middle < len(here) and here[middle] > 0.01:
                out.append(line)
    return out


def phrasing(score: dict, plan: dict, n: int, amount: float) -> np.ndarray:
    """フレーズの中の抑揚: サンプルごとの倍率。singing_style.py の強弱の設計だけを使う。区間ごとの大きさは変えない (arc の仕事)。"""
    from scipy.ndimage import gaussian_filter1d
    sys.path.insert(0, str(HERE))
    from singing_style import Style
    rate = 100
    style = Style(score, [s["kind"] for s in plan["sections"]], [plan["family"] + s["transpose"] for s in plan["sections"]], use=(),
                  beat=60 / plan["tempo"], starts=[s["times"][0] for s in plan["sections"]])
    t = np.arange(n * rate // SR + 2) / rate
    gain = style.gain(t).astype(np.float64)
    gain -= gaussian_filter1d(gain, 6.0 * rate)
    return (10 ** (amount * np.interp(np.arange(n) / SR, t, gain) / 20)).astype(np.float32)


def hall(voice: np.ndarray, amount: float) -> np.ndarray:
    """曲の広さに合わせた響きだけを返す (元の声は含まない)。言葉をぼかさないよう 28 ms 遅らせ、低音と高音を落とす。"""
    from pedalboard import HighpassFilter, LowpassFilter, Pedalboard, Reverb
    late = np.pad(voice, ((0, 0), (int(0.028 * SR), 0)))[:, : voice.shape[1]]
    wet = Pedalboard([HighpassFilter(300), LowpassFilter(6500),
                      Reverb(room_size=0.72, damping=0.45, wet_level=1.0, dry_level=0.0, width=1.0)])(late, SR)
    loud = np.sqrt((voice ** 2).mean()) / max(1e-9, np.sqrt((wet ** 2).mean()))
    return (wet * loud * amount).astype(np.float32)


def places(where: str, sections: list, score: dict, n: int) -> np.ndarray:
    """ハモリの 1 本を、どこでどの大きさで鳴らすか (サンプルごとの倍率)。

    where = "3=-6,501=-8,6=0": 1〜2 桁は区間 (1 から)、3 桁は行。行の指定が区間より優先。書いていない所は鳴らさない。空なら、サビだけを同じ大きさで。
    """
    from scipy.ndimage import gaussian_filter1d
    rate = 100
    curve = np.zeros(n * rate // SR + 2, np.float32)
    if not where:
        for sec in sections:
            if sec["kind"] == "chorus":
                curve[int((sec["start"] - 0.6) * rate):int((sec["end"] + 0.6) * rate)] = 1
    else:
        want = {int(k): 10 ** (float(db) / 20) for k, db in (x.split("=") for x in where.split(","))}
        spans = {}
        for note in (x for sec in score["sections"] for x in sec["notes"]):
            a, b = spans.get(note["line"], (1e9, 0.0))
            spans[note["line"]] = (min(a, note["start"]), max(b, note["end"]))
        order = sorted(spans.items(), key=lambda kv: kv[1])
        for i, (line, (a, b)) in enumerate(order):                             # 行と行のあいだは、休みのまん中で切り替える
            lo = max(a - 0.2, (order[i - 1][1][1] + a) / 2) if i else a - 0.2
            hi = min(b + 0.6, (b + order[i + 1][1][0]) / 2) if i + 1 < len(order) else b + 0.6
            curve[max(0, int(lo * rate)):int(np.ceil(hi * rate))] = want.get(line, want.get(line // 100, 0.0))
    return np.interp(np.arange(n) / SR, np.arange(len(curve)) / rate, gaussian_filter1d(curve, 0.03 * rate)).astype(np.float32)


def finish(mix: np.ndarray, parts: list, lufs: float = -14.0) -> tuple:
    """大きさをそろえる。山は先読みのリミッターで抑え、同じ倍率を parts (歌・伴奏) にも掛ける。"""
    import pyloudnorm
    from mix_utils import limit_true_peak
    from scipy.ndimage import gaussian_filter1d, minimum_filter1d
    gain = 10 ** ((lufs - pyloudnorm.Meter(SR).integrated_loudness(mix.T.astype(np.float64))) / 20)
    for _ in range(2):                                          # リミッターで下がったぶんを 1 回だけ足し直す
        hop = 48
        n = -(-mix.shape[1] // hop)
        peak = np.abs(np.pad(mix * gain, ((0, 0), (0, n * hop - mix.shape[1])))).reshape(2, n, hop).max(axis=(0, 2))
        need = np.minimum(1.0, 0.87 / np.maximum(peak, 1e-9))
        ride = gaussian_filter1d(minimum_filter1d(need, 11), 2.5)
        slow = np.minimum(ride, gaussian_filter1d(minimum_filter1d(need, 121), 40))                 # 戻りはゆっくり (歪みを避ける)
        curve = np.interp(np.arange(mix.shape[1]), (np.arange(n) + 0.5) * hop, slow).astype(np.float32) * np.float32(gain)
        got = pyloudnorm.Meter(SR).integrated_loudness((mix * curve).T.astype(np.float64))
        gain *= 10 ** ((lufs - got) / 20)
    out, g, _ = limit_true_peak((mix * curve).astype(np.float32), SR, -1.0)
    return out, [(p * curve * np.float32(g)).astype(np.float32) for p in parts], float(got)


def arguments() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--voice", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--backing", type=Path, help="伴奏を差し替える (rerender.py --mode band の render.wav)。大きさは元の伴奏に合わせる")
    ap.add_argument("--make-room", type=float, default=5.0)
    ap.add_argument("--piano", type=float, default=0.0)
    ap.add_argument("--piano-lead", type=float, default=0.0)
    ap.add_argument("--stem", type=Path, help="主旋律を弾いている楽器の WAV。省くと song.json のもの")
    ap.add_argument("--space", type=float, default=0.10)
    ap.add_argument("--level", type=float, default=3.0)
    ap.add_argument("--arc", type=float, default=0.0)
    ap.add_argument("--phrase", type=float, default=0.0)
    ap.add_argument("--harmony", nargs="*", default=[])
    ap.add_argument("--behind", type=float, default=0.0)
    ap.add_argument("--layer", nargs="*", default=[])
    return ap


def main(given: list = None) -> None:
    """given = コマンドの引数の並び。balance.py からは、同じプロセスのまま呼ぶ。"""
    a = arguments().parse_args(given)
    import soundfile as sf
    from mix_utils import band_db, place_voice
    plan = json.loads((V3 / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))
    backing = load(plan["instrumental"])
    n = backing.shape[1]
    if a.backing:
        new = fit_length(load(a.backing), n)
        backing = new * np.float32(np.sqrt((backing ** 2).mean() / max(1e-12, (new ** 2).mean())))
    lead = fit_length(load(voice_file(a.task, a.voice)), n)
    lead, info = place_voice(lead, backing, SR, a.level)
    if a.arc:
        lead = lead * arc(plan, n, a.arc)
    if a.phrase:
        shaped = lead * phrasing(score_of(a.task, a.voice), plan, n, a.phrase)
        lead = shaped * np.float32(np.sqrt((lead ** 2).mean() / max(1e-12, (shaped ** 2).mean())))       # 歌全体の大きさは変えない
    singing = np.abs(lead).max(0) > 10 ** (-45 / 20) * np.abs(lead).max()
    loud = lambda x, m: np.sqrt((x[:, m] ** 2).mean()) if m.any() else 1e-9  # noqa: E731
    voices, chorus = lead + hall(lead, a.space), np.zeros_like(lead)
    made = HERE / "work" / a.task / a.voice / "job.json"
    job = json.loads(made.read_text(encoding="utf-8")) if made.exists() else {}
    for k, spec in enumerate(a.harmony, 1):
        name, db, pan, where = (spec + ":").split(":")[:4]
        here = places(where, plan["sections"], score_of(a.task, name) if where else {}, n)
        same = twins(job, name, score_of(a.task, a.voice), here) if job.get("chosen") else []
        if same:
            print(f"注意: {name} は、行 {same} で主役と同じテイク。同じ声がずれて重なり、こもった響きになるので、使っていないテイクに替える")
        h = fit_length(load(voice_file(a.task, name)), n).mean(0) * (here > 0.01)
        if a.behind:
            from pedalboard import HighpassFilter, HighShelfFilter, Pedalboard
            h = Pedalboard([HighpassFilter(160), HighShelfFilter(5000, -a.behind)])(h, SR)
        on = np.abs(h) > 10 ** (-45 / 20) * np.abs(h).max()
        h = h * here * loud(lead, on & singing) / max(1e-9, np.sqrt((h[on] ** 2).mean())) * 10 ** (float(db) / 20)
        h = np.pad(h, (int(0.007 * k * SR), 0))[:n]             # 同じ見本から作った声どうしが、ぴったり重なって濁るのを避ける
        angle = (float(pan) + 1) * np.pi / 4
        h = np.stack([h * np.cos(angle), h * np.sin(angle)]).astype(np.float32) * np.float32(np.sqrt(2) / 1.0)
        voices, chorus = voices + h + hall(h, a.space * 1.8), chorus + h
    bed = backing
    if a.piano > 0 or a.piano_lead > 0:
        spans = [(n_["start"], n_["end"]) for sec in score_of(a.task, a.voice)["sections"] for n_ in sec["notes"]]
        song = HERE / "work" / a.task / "_lead" / "song.json"
        piano = fit_length(load(a.stem or json.loads(song.read_text(encoding="utf-8"))["stem"]), n)
        if a.piano > 0:
            bed = thin_piano(bed, piano, spans, a.piano)
        if a.piano_lead > 0:
            sys.path.insert(0, str(HERE))
            from follow_lead import lead_of
            keep = 10 ** (-a.piano / 20)                        # --piano で下げた残りから引く
            bed = thin_piano(bed, only_lead(piano, lead_of(a.task)) * np.float32(keep), spans, a.piano_lead)
    for spec in a.layer:
        name, db = spec.rsplit(":", 1)
        bed = bed + add_layer(fit_length(load(name), n), backing, plan["sections"], float(db))
    if a.make_room > 0:
        bed = make_room(bed, voices, a.make_room)
    mix, (v, b), lufs = finish(voices + bed, [voices, bed])
    behind = []                                                 # 重ねた声が主役よりどれだけ小さいか (dB)、区間ごと
    for sec in plan["sections"]:
        x, y = (np.sqrt((s[:, int(sec["start"] * SR):int(sec["end"] * SR)] ** 2).mean()) for s in (chorus, lead))
        if x > 0.03 * y > 0:
            behind.append([sec["label"], round(float(20 * np.log10(x / y)), 1)])
    out = HERE / "work" / a.task / a.out
    out.mkdir(parents=True, exist_ok=True)
    for name, x in (("render", mix), ("vocals", v), ("instrumental", b)):
        sf.write(out / f"{name}.wav", x.T, SR, subtype="PCM_24")
    import librosa
    rms = librosa.feature.rms(y=v.mean(0), frame_length=2048, hop_length=512)[0]
    mask = rms > rms.max() * 0.03
    gap = {k: round(float(band_db(v.mean(0), SR, lo, hi, mask) - band_db(b.mean(0), SR, lo, hi, mask)), 1)
           for k, (lo, hi) in {"all": (60, 16000), "words": (1000, 4000)}.items()}
    (out / "mix.json").write_text(json.dumps({**{k: str(x) if isinstance(x, Path) else x for k, x in vars(a).items()}, "voice_minus_backing": gap, "lufs": round(lufs, 1),
                                              "chorus_minus_lead": behind}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{a.out}: 歌 − 伴奏 {gap['all']:+.1f} dB (言葉の帯 {gap['words']:+.1f})、{lufs:.1f} LUFS" + ("  重ねた声 − 主役 " + " / ".join(f"{s} {d:+.1f}" for s, d in behind) if behind else ""))


if __name__ == "__main__":
    main()

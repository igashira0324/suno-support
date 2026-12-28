"""rerender.py などで作った版を測る。

    server/venv judge.py ov_xxxxxxxx 名前 [名前 …] [--split] [--words] [--models small]

  近さ   元の伴奏との近さ (%)。和音 (クロマ)・リズム (立ち上がり)・音色の動き (メル) の 3 つを、同じ曲 = 100、別の曲 = 0 に直した平均
         --split を付けると、歌を分離した残りの伴奏どうしで比べる (付けないときは「伴奏 + 歌」どうし)
  言葉   1 行ずつ書き起こした、かなの誤り率。ミックスのまま / 歌だけ
結果は work/<ov_…>/<名前>/judge.json に足していく。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import warnings
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import List, Sequence, Tuple

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V3 = ROOT / "research" / "vocal_add_v3"
sys.path[:0] = [str(ROOT / "server"), str(V3.parent / "vocal_add_v2"), str(V3)]


def features(path: Path, seconds: float = 0.0) -> dict:
    """比べるための 3 つの特徴。一度計算したら横に残す。"""
    import librosa
    import numpy as np
    keep = path.with_suffix(".feat.npz")
    if keep.exists() and keep.stat().st_mtime > path.stat().st_mtime:
        return dict(np.load(keep))
    y, sr = librosa.load(str(path), sr=22050, mono=True)
    hop = 1024
    mel = librosa.power_to_db(librosa.feature.melspectrogram(y=y, sr=sr, n_fft=2048, hop_length=hop, n_mels=48, fmin=40, fmax=10000), top_db=70)
    onset = librosa.onset.onset_strength(S=librosa.power_to_db(librosa.feature.melspectrogram(y=y, sr=sr, n_fft=1024, hop_length=512, n_mels=96)), sr=sr)
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=2048, n_octaves=6)
    got = {"mel": mel.astype(np.float32), "onset": onset.astype(np.float32), "chroma": chroma.astype(np.float32)}
    np.savez(keep, **got)
    return got


def raw_likeness(a: dict, b: dict, spans=None) -> dict:
    """spans = [(始まり, 終わり)] を渡すと、その間だけで比べる。"""
    import numpy as np

    def cut(x, rate):
        n = min(a[x].shape[-1], b[x].shape[-1])
        p, q = a[x][..., :n], b[x][..., :n]
        if spans:
            keep = np.zeros(n, bool)
            for s, e in spans:
                keep[int(s * rate):int(e * rate)] = True
            p, q = p[..., keep], q[..., keep]
        return p, q
    p, q = cut("chroma", 22050 / 2048)
    live = (p.max(0) > 0) & (q.max(0) > 0)
    harmony = float(np.mean(np.sum(p * q, 0)[live] / (np.linalg.norm(p, axis=0) * np.linalg.norm(q, axis=0))[live]))
    p, q = cut("onset", 22050 / 512)
    rhythm = float(np.corrcoef(p, q)[0, 1])
    p, q = cut("mel", 22050 / 1024)
    p, q = p - p.mean(1, keepdims=True), q - q.mean(1, keepdims=True)          # 帯ごとの平均 (音量と音質の差) は除く
    motion = float(np.sum(p * q) / np.sqrt(np.sum(p ** 2) * np.sum(q ** 2)))
    return {"harmony": harmony, "rhythm": rhythm, "motion": motion}


def likeness(a: dict, b: dict, others: list, spans=None) -> dict:
    """同じ曲 = 100、別の曲 (others の平均) = 0 に直した近さ。"""
    import numpy as np
    got = raw_likeness(a, b, spans)
    base = {k: float(np.mean([raw_likeness(a, o, spans)[k] for o in others])) for k in got}
    out = {k: round(100 * max(0.0, (got[k] - base[k]) / (1 - base[k])), 1) for k in got}
    out["all"] = round(sum(out[k] for k in got) / 3, 1)
    return {**out, "raw": {k: round(v, 3) for k, v in got.items()}, "other_song": {k: round(v, 3) for k, v in base.items()}}


def lines_of(score: dict) -> dict:
    lines = defaultdict(list)
    for sec in score["sections"]:
        for n in sec["notes"]:
            lines[n["line"]].append(n)
    return dict(sorted(lines.items()))


def score_of(task: str, name: str) -> Path:
    """その版が歌っている楽譜。混ぜた版 (mix.json) → つないだ版・テイク (job.json) → 歌わせた版 (v3 の fs_…) とたどる。行の時刻が違う楽譜で測ると、誤りが 5 割近くに見える。"""
    for _ in range(5):
        kept = [HERE / "work" / task / name / x for x in ("mix.json", "job.json")]
        found = next((v for v in (json.loads(x.read_text(encoding="utf-8")).get("voice") for x in kept if x.exists()) if v), None)
        if not found or found == name:
            break
        name = found
    path = V3 / "work" / f"fs_{task}" / name / "score.json"
    if not path.exists():
        raise SystemExit(f"{name} の楽譜が見つかりません。--voice で楽譜のある版の名前を渡してください。")
    return path


# 書き方が違っても、同じ音
SAME_SOUND = str.maketrans("ぁぃぅぇぉづぢを", "あいうえおずじお")
VOWEL = {kana: vowel for vowel, row in (("あ", "あかがさざただなはばぱまやゃらわ"), ("い", "いきぎしじちぢにひびぴみり"), ("う", "うくぐすずつづぬふぶぷむゆゅるゔ"),
                                        ("え", "えけげせぜてでねへべぺめれ"), ("お", "おこごそぞとどのほぼぽもよょろを")) for kana in row}


def spelled(kana: str, before: str = "") -> List[str]:
    """のばす音「ー」の書き方の違い。無いもの (カテン) と、前の文字の母音 (さー = さあ) の、どちらとしても比べる。before = 前の語。"""
    out = [""]
    for c in kana.translate(SAME_SOUND):
        out = [o + x for o in out for x in ({"", VOWEL.get((before + o)[-1:], "")} if c == "ー" else (c,))][:16]
    return out


def nearest(want: str, words: Sequence[Sequence[str]]) -> Tuple[int, str]:
    """語ごとの読みの候補 (words) から、歌詞のかな want にいちばん近くなる読みを選ぶ → (違う文字の数, 選んだかな)。
    1 行の誤りは、その行の長さまで (歌になっていない行で、同じ言葉をくり返し「聞き取る」ことがある)。"""
    want, before = want.replace("ー", "").translate(SAME_SOUND), ""
    first = lambda *ways: min(ways, key=lambda way: way[0])  # noqa: E731                       同じ数なら、先に書いたもの (いつもの読み)
    row = [(k, "") for k in range(len(want) + 1)]                                                # row[k] = 歌詞の k 文字目までを、ここまでに聞こえた文字と合わせたときの (違い, かな)
    for word in words:
        ends = []
        for kana in dict.fromkeys(way for reading in word for way in spelled(reading, before)):
            now = row
            for c in kana:
                new = [(now[0][0] + 1, now[0][1] + c)]
                for k, w in enumerate(want, 1):
                    new.append(first((now[k - 1][0] + (w != c), now[k - 1][1] + c), (now[k][0] + 1, now[k][1] + c), (new[k - 1][0] + 1, new[k - 1][1])))
                now = new
            ends.append(now)
        row, before = [first(*ways) for ways in zip(*ends)], word[0] or before
    return min(len(want), row[-1][0]), row[-1][1]


def kana_errors(want: str, heard: str) -> int:
    """歌詞のかなと、聞き取ったかなの違い (文字数)。のばす音 (カーテン・カテン) と、同じ音の書き分け (つまずく・つまづく) は数えない。"""
    return nearest(want, [(heard,)])[0]


@lru_cache(maxsize=None)
def counted(want: str, text: str) -> Tuple[int, str]:
    from lyrics_ja import readings
    return nearest(want, readings(text))


def compare(want: str, text: str) -> dict:
    """聞き取った文 (漢字まじり) を、歌詞のかなと比べる。漢字の読みは、辞書にあるもののうち、歌詞にいちばん近いもの (身体 = からだ・しんたい、灯 = とう・あかり)。"""
    err, heard = counted(want, text.strip())
    return {"want": want, "heard": heard, "err": err, "text": text.strip()}


def recount(found: dict) -> dict:
    """前に聴き取った結果 {cer, lines} を、いまの読み方 (lyrics_ja.py) と比べ方で数え直す。聞き取った文を残していない古い結果は、そのまま。"""
    if not all("text" in r for r in found["lines"]):
        return found
    rows = [{**r, **compare(r["want"], r["text"])} for r in found["lines"]]
    return {**found, "lines": rows, "cer": round(sum(r["err"] for r in rows) / max(1, sum(len(r["want"]) for r in rows)), 3)}


def windows(lines: dict, room: float = 0.3) -> dict:
    """行ごとの、聞き取らせる範囲 (秒)。前後に room 秒の余裕を取るが、となりの行にはかからないようにする。
    行が続けて歌われる曲では、次の行の頭まで入れると、その文字が「余計な言葉」に数えられた (誤り 2 % が 6 % に見えた)。子音は音の頭より 0.1 秒ほど早く鳴り始める。"""
    ids = list(lines)
    first, last = ([pick(n[key] for n in lines[i]) for i in ids] for pick, key in ((min, "start"), (max, "end")))
    out = {}
    for k, i in enumerate(ids):
        before = first[k] - last[k - 1] if k else room
        after = first[k + 1] - 0.1 - last[k] if k + 1 < len(ids) else room
        out[i] = (max(0.0, first[k] - min(room, max(0.1, before))), last[k] + min(room, max(0.0, after)))
    return out


_listeners: dict = {}                    # 読み込んである聴き取りモデル {名前: モデル}


def listener(name: str):
    """聴き取りモデル。重みはファイルのものですぐ上書きされるので、先に乱数で埋める手間 (読み込みの半分の時間) を省く。"""
    import torch
    import whisper
    from v2lib import WHISPER_DIR
    if name not in _listeners:
        kinds = (torch.nn.Linear, torch.nn.Conv1d, torch.nn.Embedding)
        before = [kind.reset_parameters for kind in kinds]
        try:
            for kind in kinds:
                kind.reset_parameters = lambda self: None
            _listeners[name] = whisper.load_model(name, device="cuda", download_root=str(WHISPER_DIR))      # 足りない重みがあれば、ここで止まる
        finally:
            for kind, was in zip(kinds, before):
                kind.reset_parameters = was
    return _listeners[name]


def read_words(files: list, score: dict, models: list, say=print, batch: int = 16) -> dict:
    """files = [(名前, WAV)] を 1 行ずつ書き起こす → {名前: {モデル: {cer, lines}}}。行をまとめて GPU に渡すので、1 本 5 秒ほど。"""
    import torch
    import whisper
    from concurrent.futures import ThreadPoolExecutor
    lines, found = lines_of(score), {name: {} for name, _ in files}
    with ThreadPoolExecutor(4) as pool:                                 # 1 本ずつ読むと、8 本で 4 秒 GPU を待たせる
        audio = dict(zip((name for name, _ in files), pool.map(lambda f: whisper.load_audio(str(f[1])), files)))
    wants = {lid: "".join(n["kana"] for n in ns if n["kana"] != "ー") for lid, ns in lines.items()}       # 歌ったかなのまま。もう一度読ませると、「瞳で橋を」が「ひとみでわしお」になった
    spans = windows(lines)
    jobs = [(name, lid) for name, _ in files for lid in lines]
    options = whisper.DecodingOptions(language="ja", temperature=0.0, fp16=True)         # 32 ビットと同じ文になり、3 倍速い

    def texts(model_name: str) -> list:                                 # モデルごとに 1 本。GPU の空きを使って同時に読む
        model, out = loaded[model_name], []
        for i in range(0, len(jobs), batch):
            clips = [audio[name][int(spans[lid][0] * 16000):int(spans[lid][1] * 16000)] for name, lid in jobs[i:i + batch]]
            mel = torch.stack([whisper.log_mel_spectrogram(whisper.pad_or_trim(torch.from_numpy(c)), model.dims.n_mels) for c in clips])
            with torch.inference_mode():
                got = model.decode(mel.to(model.device), options)
            out += ["" if r.no_speech_prob > 0.6 and r.avg_logprob < -1 else r.text for r in got]      # 歌がない所の思い込みは捨てる
        return out

    loaded = {m: listener(m) for m in models}
    with ThreadPoolExecutor(len(models)) as pool:
        heard_by = dict(zip(models, pool.map(texts, models)))
    loaded.clear()
    if os.environ.get("VOCAL_ADD_GPU_HELD") != "1":                     # 親が GPU を持っているあいだは、次の聴き取りのために残しておく
        _listeners.clear()
        torch.cuda.empty_cache()
    for model_name, heard_all in heard_by.items():
        rows = {name: [] for name, _ in files}
        for (name, lid), text in zip(jobs, heard_all):
            rows[name].append({"line": lid, **compare(wants[lid], text)})
        for name, rs in rows.items():
            rate = sum(r["err"] for r in rs) / sum(len(r["want"]) for r in rs)
            found[name][model_name] = {"cer": round(rate, 3), "lines": rs}
            say(f"{name} {model_name}: 誤り {100 * rate:.1f}%  間違いの多い行 " +
                ", ".join(f"{r['line']}({r['err']}/{len(r['want'])})" for r in rs if r["err"] >= 3), flush=True)
    return found


def update(path: Path, more: dict) -> dict:
    now = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for k, v in more.items():
        now[k] = {**now.get(k, {}), **v} if isinstance(v, dict) else v
    path.write_text(json.dumps(now, ensure_ascii=False, indent=1), encoding="utf-8")
    return now


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--split", action="store_true", help="歌と伴奏に分けて測る")
    ap.add_argument("--words", action="store_true")
    ap.add_argument("--models", nargs="+", default=["small"])
    ap.add_argument("--no-like", action="store_true")
    ap.add_argument("--voice", help="行の時刻を読む楽譜の版。省くと、それぞれの版が歌っている楽譜を自動でたどる")
    a = ap.parse_args()
    base = HERE / "work" / a.task
    plan = json.loads((V3 / "work" / f"cs_{a.task}" / "plan.json").read_text(encoding="utf-8"))
    names = [n for n in a.names if (base / n / "render.wav").exists()]
    t0 = time.time()
    if a.split or a.words:
        from flash_song import Lease
        lease = Lease()
        lease.__enter__()
    try:
        if a.split:
            from separation import split_song
            for name in names:
                into = base / name
                if not (into / "instrumental.wav").exists():
                    split_song(into / "render.wav", into)
                    print(f"{name}: 分離 {time.time() - t0:.0f}s", flush=True)
        if a.words:
            files = [(n, base / n / "render.wav") for n in names]
            files += [(f"{n}#voice", base / n / "vocals.wav") for n in names if (base / n / "vocals.wav").exists()]
            groups = defaultdict(list)
            for n, path in files:
                groups[V3 / "work" / f"fs_{a.task}" / a.voice / "score.json" if a.voice else score_of(a.task, n.partition("#")[0])].append((n, path))
            for score, group in groups.items():
                for name, got in read_words(group, json.loads(score.read_text(encoding="utf-8")), a.models).items():
                    name, _, only = name.partition("#")
                    update(base / name / "judge.json", {"words_voice" if only else "words_mix": got})
    finally:
        if a.split or a.words:
            lease.__exit__()
    if a.no_like:
        return
    spans = [(s["start"], s["end"]) for s in plan["sections"]]
    refs = reference(a.task, plan)
    for name in names:
        into = base / name
        alone = into / "instrumental.wav"
        of = "backing" if alone.exists() or name.startswith("band_") else "mix"         # band_ は伴奏だけの作り直し
        got = features(alone if alone.exists() else into / "render.wav")
        ref = refs[of]
        found = {"whole": likeness(ref, got, refs["others"]), "sung": likeness(ref, got, refs["others"], spans),
                 "of": of}
        update(into / "judge.json", {"likeness": found})
        w = found["whole"]
        print(f"{name}: 元との近さ 全体 {w['all']}% (和音 {w['harmony']} リズム {w['rhythm']} 動き {w['motion']}) 歌の区間 {found['sung']['all']}% [{found['of']}]", flush=True)


def reference(task: str, plan: dict) -> dict:
    """比べる相手。backing = 元の伴奏 (分離器に同じだけ通したもの)、mix = 今の G、others = 別の曲の伴奏。"""
    refs = HERE / "work" / task / "_ref"
    refs.mkdir(parents=True, exist_ok=True)
    import soundfile as sf
    import librosa

    def bring(name: str, source: Path) -> dict:
        path = refs / f"{name}.wav"
        if not path.exists():
            y, sr = librosa.load(str(source), sr=44100, mono=False)
            sf.write(path, y.T, sr)
        return features(path)
    others = []
    for other in sorted((V3 / "work").glob("cs_*")):
        if other.name != f"cs_{task}" and (other / "plan.json").exists():
            others.append(bring(other.name, Path(json.loads((other / "plan.json").read_text(encoding="utf-8"))["instrumental"])))
    return {"backing": bring("backing", Path(plan["instrumental"])),
            "mix": bring("mix", V3 / "work" / f"fs_{task}" / "vc_compose" / "mix.wav"), "others": others}


if __name__ == "__main__":
    main()

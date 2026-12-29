"""できた歌を、これまでに分かっている失敗の形に照らして確かめる。CPU だけ、1 曲 1 分ほど。

    server/venv check_song.py <曲> song_v5 [ほかの版 …] [--score lead_words]

合格線は、利用者が「どれも素晴らしい、雑音もない」と認めた 3 つの版 (曲 1 の 3・4・5 番) がすべて通り、断られた版が落ちるように決めた (HARNESS.md の表)。
どの値も、耳の代わりにはならない。落ちた所を探して直すためのもので、最後は人が聞いて決める。
出力: 画面と、work/<曲>/<版>/check.json {"ok": 全部合格か, "checks": [{key, title, ok, value, line, said, where, fix}]}
where (どこが) と fix (直し方) は、アプリの画面にもそのまま出る。プログラムの側の直し方は HARNESS.md の 3 と 4。
"""
from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
V3 = HERE.parent / "vocal_add_v3" / "work"
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "server")]

MELODY = 0.80                                    # 主旋律と同じ高さで歌っている時間。利用者の注文 (80 % 以上)
NOTES, SHORT = 0.90, 0.10                        # 音の数で数えた割合。音から音へ移る時間を含まない。短い音の多い速い曲は、時間が MELODY に SHORT まで足りなくても、こちらで合格にする
RESTS = 0.05                                     # 主旋律が休んでいる所で歌っている時間が、これより長ければ、合わない理由として知らせる (認められた版は 0 %)
WORDS = {"large-v3-turbo": 0.02, "small": 0.03}  # 仮名の誤り。モデルごとに聞き取りの癖があるので、線も別
NOISE = 0.16                                     # 雑音が目立つ時間 (主役だけ)。仕上がっている市販曲で 8〜16 %。低い声ほど息っぽくなる
LOW = 64                                         # 歌のまん中の高さがこれ (ミ4) より低い曲は、息の音が多くなる (曲 1 はソ♯4 で 0.3 %、レ4 の曲で 7〜18 %)
LEAD_HEARD = 0.80                                # コーラスの中で、主役の旋律が聞こえる時間
OTHER_WORDS, OTHER = 0.05, 0.5                   # コーラスの 4 本の行のうち、違う言葉 (仮名の誤りが、どのモデルでも OTHER を超える) の割合。0.34〜0.5 の行は、同じ言葉の発音が不明瞭なだけのことが多い
OFF = 0.04                                       # 楽譜から半音の半分以上はずれた音
MUTE = 0.02                                      # 声の出ていない音
BUZZ = 18.0                                      # 6〜9 kHz の、倍音と間の差 (dB)。大きいほどブザーに近い
BUZZ_CHARACTER = 21.0                            # VOICEVOX のキャラクターの声の線。ずんだもんは、VOICEVOX の標準の歌い方でも 20.4 (声の個性)。それより悪くしていないかを見る
BUZZ_LIKED = {"pro": 21.0}                       # 利用者が選んだ声の線。曲 9 のプロ・深みは 20.4 で、17.6 のプロ・艶やかより「こちらの方がいい」(2026-12-27)
BREATHLESS = 12.0                                # 息を継がずに続けて歌う長さ (秒)。人が楽に歌えるのは 10 秒ほどまで。認められた版は 5.3 秒、ほかの曲も 7.5 秒まで
UNSUNG = 0.20                                    # 行のあいだで、主旋律は鳴っているのに歌が黙っている時間 (区間ごと)。認められた版は 13 % まで、「とぎれとぎれ」と言われたサビは 28 %
LOUD, LOUD_ROOM, PEAK = -14.0, 0.5, -0.9         # LUFS、その幅、山 (dBFS)


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def row(key: str, title: str, ok: bool, value: float, line: float, said: str, fix: str = "", where: Sequence[str] = ()) -> dict:
    return {"key": key, "title": title, "ok": bool(ok), "value": round(float(value), 4), "line": line, "said": said, "where": list(where)[:12], "fix": "" if ok else fix}


def misheard(heard: Dict[str, dict], notes: List[dict]) -> List[str]:
    """歌詞と違って聞こえる行。誤りの多い順。"""
    from follow_lead import clock
    begins: Dict[int, float] = {}
    for n in notes:
        begins.setdefault(n["line"], n["start"])
    worst: Dict[int, dict] = {}
    for found in heard.values():
        for r in found["lines"]:
            if r["err"] > worst.get(r["line"], {"err": 0})["err"]:
                worst[r["line"]] = r
    return [f"{clock(begins[i])} 「{r['want']}」が「{r.get('text') or r['heard']}」と聞こえる" for i, r in sorted(worst.items(), key=lambda x: (-x[1]["err"], x[0]))]


def notes_in(score: dict) -> List[dict]:
    return [n for s in score["sections"] for n in s["notes"]]


def right_notes(same: np.ndarray, sung: np.ndarray, rate: float, notes: List[dict]) -> float:
    """音の数で数えた、旋律の一致。1 音のうち歌っている時間の半分以上が、主旋律と同じ高さならよい。認められた版 99 %、文字が多すぎた歌 78 %、断られた版 23 %。"""
    hits = []
    for n in notes:
        at = slice(int((n["start"] + 0.02) * rate), int((n["end"] - 0.01) * rate))
        live = int(np.isfinite(sung[at]).sum())
        if n["kana"] != "っ" and live >= 4:
            hits.append(same[at].sum() >= live / 2)
    return float(np.mean(hits)) if hits else 0.0


def flips(f0: np.ndarray, rate: float, notes: List[dict]) -> List[Tuple[int, str, float]]:
    """歌っている途中で、楽譜から 6 半音以上はずれたまま 0.05 秒以上続く所 (声が裏返った、オクターブを間違えた)。[(行, 文字, 秒)]"""
    want, who = np.full(len(f0), np.nan), np.full(len(f0), -1)
    for k, n in enumerate(notes):
        a, b = int(n["start"] * rate), int(n["end"] * rate) + 1
        want[a:b], who[a:b] = n["pitch"], k
    sung = np.where(f0 > 0, 69 + 12 * np.log2(np.maximum(f0, 1) / 440), np.nan)
    off = np.nan_to_num(np.abs(sung - want) >= 6).astype(bool)
    edge = np.flatnonzero(np.diff(np.r_[0, off, 0]))
    return [(notes[who[a]]["line"], notes[who[a]]["kana"], round(a / rate, 1)) for a, b in zip(edge[::2], edge[1::2]) if (b - a) / rate >= 0.05]


def off_notes(f0: np.ndarray, rate: float, notes: List[dict]) -> Tuple[list, list]:
    """1 音ごとの高さの中央値が、楽譜から半音の半分以上ずれた音と、声の出ていない音。"""
    off, mute = [], []
    for n in notes:
        if n["kana"] == "っ":
            continue
        x = f0[int((n["start"] + 0.02) * rate):int((n["end"] - 0.01) * rate)]
        x = x[x > 0]
        if len(x) < 4:
            mute.append((n["line"], n["kana"], round(n["start"], 1)))
            continue
        gap = float(np.median(69 + 12 * np.log2(x / 440)) - n["pitch"])
        if abs(gap) >= 0.5:
            off.append((n["line"], n["kana"], round(n["start"], 1), round(gap, 1)))
    return off, mute


def unsung(sections: List[dict], lead: Sequence[Tuple[float, float, int]]) -> List[Tuple[float, float, str, List[Tuple[float, float]]]]:
    """区間ごとの、行のあいだで主旋律を歌わずに飛ばした時間の割合。[(割合, 始まり秒, 見出し, [(歌が止まる時刻, 飛ばした秒数), …長い順]), …]。3 行より少ない区間は、割合が大きく揺れるので見ない。"""
    out = []
    for s in sections:
        lines: Dict[int, List[dict]] = {}
        for n in s["notes"]:
            lines.setdefault(n["line"], []).append(n)
        rows = sorted((min(n["start"] for n in ns), max(n["end"] for n in ns)) for ns in lines.values())
        if len(rows) < 3:
            continue
        missed = [(end, sum(max(0.0, min(b, begin) - max(a, end)) for a, b, _ in lead)) for (_, end), (begin, _) in zip(rows, rows[1:])]
        out.append((sum(m for _, m in missed) / (rows[-1][1] - rows[0][0]), rows[0][0], s.get("label", ""), sorted(missed, key=lambda m: -m[1])))
    return out


def buzz_line(voice: str, character: bool = False) -> Tuple[float, str]:
    """機械っぽい響きの線と、比べるための目安。声の個性として高めに出る声は、認められた版に合わせる。voice = 歌の名前 (best_pro_flow_e)"""
    if character:
        return BUZZ_CHARACTER, "VOICEVOX のキャラクターの声そのものが 15〜20"
    liked = next((line for who, line in BUZZ_LIKED.items() if f"_{who}_" in f"_{voice}_"), None)
    return (liked, "人の歌 4〜12。この声は、好まれた版で 20") if liked else (BUZZ, "人の歌 4〜12、認められた版 17 前後")


def check_voice(task: str, voice: str, score_name: str = "") -> List[dict]:
    """歌だけで分かること。混ぜる前にも使う (more_takes.py が、歌い直しを足すかどうかを決める)。"""
    import soundfile as sf
    import buzz_check
    import noise_check
    import phrase_check
    from f0_track import track
    from follow_check import measure, voice_path
    from follow_lead import clock, lead_of
    from judge import recount
    base, plan = HERE / "work" / task, read(V3 / f"cs_{task}" / "plan.json")
    made = read(base / voice / "job.json") if (base / voice / "job.json").exists() else {}
    sung = made.get("voice", voice)
    score = read(V3 / f"fs_{task}" / (score_name or sung) / "score.json")
    notes, path = notes_in(score), voice_path(task, voice)
    y, sr = sf.read(str(path), dtype="float32", always_2d=True)
    f0, rate = track(path)
    out = []

    m = measure(task, voice, plan, lead_of(task))
    by_note = right_notes(m["same"], m["sung"], rate, notes)
    good = m["pitch"] >= MELODY or (by_note >= NOTES and m["pitch"] >= MELODY - SHORT)
    weak = [] if good else [f"{clock(start)} {label} {share:.0%}" for label, start, share in m["parts"] if share < MELODY]
    out.append(row("melody", "インストの旋律をなぞる", good, m["pitch"], MELODY, f"主旋律と同じ高さで歌っている時間 {m['pitch']:.0%} (でたらめに歌うと {m['chance']:.0%})、音の数では {by_note:.0%}"
                   + (f"。主旋律が休んでいる所で歌っている時間 {m['rest']:.0%}" if m["rest"] >= RESTS else ""),
                   "歌い出しの位置か、主旋律の読み取りが合っていない。「歌う位置を確かめる」で、その区間の位置を見る" if m["rest"] < RESTS else
                   "歌詞の文字が、主旋律の音より多い。「歌う位置を確かめる」が示す音の数に合わせて、その区間の文字を減らす", weak))

    heard = read(base / voice / "judge.json")["words_mix"] if (base / voice / "judge.json").exists() else {}
    if heard:
        heard = {k: recount(v) for k, v in heard.items()}
        wrong = {k: heard[k]["cer"] for k in sorted(heard, key=lambda k: [*WORDS, k].index(k))}      # いつも turbo、small の順
        out.append(row("words", "歌詞どおりに聞こえる", all(wrong.get(k, 0) <= line for k, line in WORDS.items()), max(wrong.values()), WORDS["small"],
                       "書き起こしの誤り " + "、".join(f"{v:.1%}" for v in wrong.values()) + f" (聞き取りのモデル {len(wrong)} つ)", "その行を、歌いやすい言葉に替える。「っ」や、同じ母音の続く所は聞き取りにくい", misheard(heard, notes)))

    ratio = noise_check.between(y.mean(1), sr, f0, rate)[:, 1]
    found = noise_check.spots(ratio)
    share = sum(q - p for p, q in found) / max(noise_check.HOP, noise_check.HOP * np.isfinite(ratio).sum())
    out.append(row("noise", "「ジー」という雑音がない", share <= NOISE, share, NOISE, f"雑音が目立つ時間 {share:.1%} (認められた版 1 % 以下、市販曲 8〜16 %、断られた版 27 % 以上)",
                   "低い声が続く曲では、息の音が多くなる (速い曲ではとくに)。示した所を聴いて、気にならなければ、そのままでよい" if np.median([n["pitch"] for n in notes]) < LOW else
                   "歌ったあとの声に何か足していないか、声の見本に雑音がないかを見る", [clock(p) for p, _ in found]))

    b = buzz_check.study(path)[(6000, 9000)]
    line, usual = buzz_line(voice, made.get("mode") == "voicevox")
    out.append(row("buzz", "機械っぽい響きでない", b <= line, b, line, f"高い成分の、倍音とそのあいだの差 {b:.1f} dB ({usual})",
                   "声の変換か、歌い直しをやり直す"))

    turned = flips(f0, rate, notes)
    off, mute = off_notes(f0, rate, notes)
    out.append(row("flips", "声が裏返らない", not turned, len(turned), 0, f"楽譜から半オクターブ以上はずれた所 {len(turned)} か所", "楽譜が、1 音ごとにオクターブを跳んでいないか見る",
                   [f"{clock(t)} 「{kana}」" for _, kana, t in turned]))
    out.append(row("pitch", "音を外さない", len(off) <= OFF * len(notes), len(off) / len(notes), OFF, f"半音の半分以上ずれた音 {len(off)} / {len(notes)}", "歌い直しを足す。高すぎる音や低すぎる音がないか見る",
                   [f"{clock(t)} 「{kana}」 {gap:+.1f} 半音" for _, kana, t, gap in off]))
    out.append(row("mute", "音が抜けない", len(mute) <= max(1, MUTE * len(notes)), len(mute) / len(notes), MUTE, f"声の出ていない音 {len(mute)} / {len(notes)}", "短すぎる音がないか見る。その行の文字を減らすと直ることが多い",
                   [f"{clock(t)} 「{kana}」" for _, kana, t in mute]))

    p = phrase_check.study(path, score)
    out.append(row("phrase", "言葉の途中で切れない", not p["long"], len(p["long"]), 0, f"言葉の途中ではっきり切れた所 {len(p['long'])} / {p['inside']}", "歌い直しを足す。いつも同じ所で切れるなら、楽譜の、その言葉のあいだに休みが入っていないか見る",
                   ["{} 「{}」と「{}」のあいだ".format(clock(t), *between.split("|")) for _, between, t, _ in p["long"]]))
    worst = max(unsung(score["sections"], lead_of(task)), default=(0.0, 0.0, "", []))
    out.append(row("flow", "歌がつながっている", worst[0] <= UNSUNG, worst[0], UNSUNG, "旋律が鳴っているのに、行のあいだで歌が黙っている時間、" + (f"いちばん多い区間 ({clock(worst[1])} {worst[2]}) で {worst[0]:.0%}" if worst[3] else "なし"),
                   "番号 6 (歌をつなげる) で作り直す。または、短い行をつないで、旋律の音の数だけ文字を入れる", [f"{clock(t)} で止まり、{m:.1f} 秒黙る" for t, m in worst[3] if m >= 0.5]))
    longest = p["runs"][0][0]
    out.append(row("breath", "息継ぎがある", longest <= BREATHLESS, longest, BREATHLESS, f"息を継がずに続けて歌う長さ、最長 {longest} 秒 (行のあいだに間のない所 {len(p['tight'])} / {p['lines']})",
                   "その行を短くするか、2 行に分ける", [f"{clock(t)} から {d:.0f} 秒間" for d, t in p["runs"] if d > BREATHLESS]))
    return out


def other_words(task: str, voices: Sequence[str]) -> Tuple[List[Tuple[float, str]], int]:
    """コーラスの声が、主役と違う言葉を歌っている行の (始まり, 声) と、聞き取った行の数。聞き取りの記録が無い版 (2026-12-28 より前) は、0 行。"""
    if str(V3.parent) not in sys.path:
        sys.path.append(str(V3.parent))
    from flash_words import wrong_lines
    found, total = [], 0
    for v in voices:
        folder = V3 / f"fs_{task}" / v
        if (folder / "words.json").exists():
            begins: Dict[int, float] = {}
            for n in notes_in(read(folder / "score.json")):
                begins.setdefault(n["line"], n["start"])
            total += len(begins)
            found += [(begins[k], v) for k in wrong_lines(read(folder / "words.json"), OTHER) if k in begins]
    return sorted(found), total


def in_time(task: str, voice: str, keep: Path) -> List[dict]:
    """歌を置いた拍が正しいか、声の歌い始めが、その拍に乗っているか (time_ear.py)。拍は、途中で速さの変わる曲では見ない。コーラスは、物差しの歌が残っている曲 (作り方 2 から) だけ。
    旋律の強い音を過ぎてから入る言葉の数は、参考に書く。合否には使わない (認められた版 0〜23 %、断られた版 7〜16 % で、分かれない)。"""
    import time_ear as t
    from follow_lead import clock
    found = t.study(task, voice, keep)
    late, lead, choir, out = found.get("late", []), found["voices"].get("lead", {}), t.together(found), []
    if found.get("beats"):
        bad, share = found["misread"], len(found["misread"]) / found["beats"]
        out.append(row("grid", "歌を置いた拍が、伴奏の拍と合う", share <= t.MISREAD, share, t.MISREAD, f"伴奏から拍を読み直すと、40 ミリ秒より離れている拍 {len(bad)} / {found['beats']}",
                       "拍の読み違い。「新しい作り方で作り直す」か、plan からやり直す", t.runs(bad, clock)))
    if "off" not in lead:
        return out
    worst = max(lead["off"], choir or 0.0)
    said = f"拍から 25 ミリ秒より大きくずれて始まる文字 主役 {lead['off']:.0%}" + ("" if choir is None else f"、コーラス {choir:.0%} (合わせる前は、どの曲も 5〜7 割)") + (f"。参考: 旋律の強い音を過ぎてから入る言葉 {len(late)} / {found['words']}" if late else "")
    return [*out, row("timing", "声が拍とそろう", worst <= t.LOOSE, worst, t.LOOSE, said, "前の作り方の曲なら「新しい作り方で作り直す」。新しい曲なら、コーラスを拍に合わせる工程 (pick) からやり直す",
                [f"{clock(at)} {t.NAMES[k.split()[0]]} 「{kana}」 {lag:+d} ミリ秒" for k, v in found["voices"].items() if v.get("off", 0) > t.LOOSE for at, kana, lag in v["worst"][:4]])]


def check(task: str, name: str, score_name: str = "") -> dict:
    """できあがり全体。歌だけの検査に、コーラスとの重なりと、仕上げの音量を足す。"""
    import soundfile as sf
    base = HERE / "work" / task
    voice = read(base / name / "mix.json")["voice"]
    out = [*check_voice(task, voice, score_name), *in_time(task, voice, base / voice / "timing.json")]
    side = base / name / "balance.json"
    rows = read(side)["lead_heard"] if side.exists() else []
    if rows:
        low = min(rows, key=lambda r: r["lead"])
        out.append(row("lead", "コーラスに主役が埋もれない", low["lead"] >= LEAD_HEARD, low["lead"], LEAD_HEARD, "主役の旋律が聞こえる時間 " + "、".join(f"{r['label']} {r['lead']:.0%}" for r in rows),
                       "前に出ているコーラスを下げて混ぜ直す (自動で 5 回まで試したあと)", [r["label"] for r in rows if r["lead"] < LEAD_HEARD]))
    found, total = other_words(task, read(side)["voices"]) if side.exists() else ([], 0)
    if total:
        from follow_lead import clock
        out.append(row("choir", "コーラスが主役と同じ言葉を歌う", len(found) / total <= OTHER_WORDS, len(found) / total, OTHER_WORDS, f"違う言葉に聞こえる行 {len(found)} / {total} (コーラスの声 4 本の合計)",
                       "コーラスを、もう一度歌わせる", [f"{clock(t)} {'アルト' if 'alto' in v else 'ソプラノ'}" for t, v in found]))

    import pyloudnorm
    mix, sr = sf.read(str(base / name / "render.wav"), dtype="float32", always_2d=True)
    lufs = pyloudnorm.Meter(sr).integrated_loudness(mix.astype(np.float64))
    top = 20 * np.log10(float(np.abs(mix).max()) + 1e-9)
    out.append(row("loud", "音量がそろい、音割れがない", abs(lufs - LOUD) <= LOUD_ROOM and top <= PEAK, lufs, LOUD, f"{lufs:.1f} LUFS、いちばん大きい所 {top:.1f} dB", "仕上げの音量を合わせ直す"))
    return {"task": task, "name": name, "voice": voice, "ok": all(r["ok"] for r in out), "checks": out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("names", nargs="+")
    ap.add_argument("--score", default="", help="歌の楽譜 (v3 の版の名前)。省くと、歌を作り直す前の声に付いていた楽譜")
    a = ap.parse_args()
    for name in a.names:
        r = check(a.task, name, a.score)
        (HERE / "work" / a.task / name / "check.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{name} ({r['voice']}): {'すべて合格' if r['ok'] else '確かめてほしい所があります'}")
        for x in r["checks"]:
            print(f"  {'合格' if x['ok'] else '不合格'}  {x['title']}: {x['said']}" + ("" if x["ok"] else "".join(f"\n         {place}" for place in x["where"]) + f"\n         直し方: {x['fix']}"))


if __name__ == "__main__":
    main()

"""つないだ歌を検査して、テイクを替えれば直りそうな所 (言葉の誤り・雑音・機械っぽい響き・外れた音・裏返り・抜けた音・言葉の途中の切れ) が残っていたら、選び直す。
残っていなければ、そのまま写すだけ (10 秒ほど)。

    server/venv more_takes.py <曲> --of comp_words_e --out best_words_e [--seeds 5 6 7 8] [--caption "…"]

1. 言葉の誤りか外れた音か機械っぽい響きなら、まず、いまあるテイクから選び直す (1 分)。はじめの選び方は、聞き取りモデルを 1 つしか使わず、外れた音の数も見ていない
   外れた音が線を超えているあいだは、どの選び直しでも、その数を減点する (MISS)。いつも減点すると、言葉の誤りが少し増える (10 件で試して、2 件が言葉の線を超えた)
   機械っぽい響きは、一度でも線を超えた曲では、最後まで数える (BUZZ)。直ったからと数えるのをやめると、次の選び直しで元に戻る。同じ行でも、テイクによって 5 dB 以上違う
   息継ぎも同じ。楽譜では休む所で、前の行の声の尾が残って休めていないテイクがある (曲 8 は、8 本のうち 6 本で休めている所を、残りから選んでいた)。
   一度でも線を超えた曲では、休めていない行を減点する (GASP)。息継ぎだけのためには、歌い直しは足さない (楽譜に休みが無ければ、何本歌っても直らない)
2. それでも残っていたら、歌い直しを足して、全部から選び直す (8 本で 6 分ほど)。足すのは同じ設定で、種だけを変えたもの。良かった行はそのまま残る
3. 雑音が残ったら、深めの (元の声から、より離れる) 歌い直しを足して、選び直す (4 分ほど)。低く短い音の続く速い曲で起きる。深いほど雑音は減るが、音程が外れるので、良い行だけを使う
4. 雑音だけがまだ残ったら、雑音を 2 倍重く見て、もう一度だけ選び直す (1 分)。言葉と音程に余裕があるとき
5. 言葉を直したせいで、外れた音だけが残ったら、その数を減点して、もう一度だけ選び直す (1 分)
6. 言葉か機械っぽい響きがまだ残ったら、ここまでにつないだ版どうしを比べて、行ごとに良いほうを取る (30 秒)。つないだあとは、1 本ずつ聴いたときと少し違って聞き取られるので、つないだ版の聞き取りで選ぶと、残った誤りが減る
   ここで比べる版には、外れた音の多い版も混ざるので、その数はいつも減点する
7. 機械っぽい響きだけがまだ残ったら、響きを 2 倍重く見て、全部のテイクからもう一度だけ選び直す (1 分)。言葉と音程に余裕があるとき
どれも、2 つの聞き取りモデルの両方で正しく聞こえる行を選ぶ。良くならなかったときは、前のほうを使う。
出力: work/<曲>/<out>/{render.wav, job.json, judge.json, more.json}
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import warnings
from pathlib import Path
from typing import List, Sequence, Tuple

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent / "vocal_add_v3"), str(ROOT / "server")]
ACESTEP = ROOT / "ace-step" / ".venv" / "Scripts" / "python.exe"
DEEP = 0.80                                                          # 深めの歌い直しの始め方 (ふだんは 0.65 と 0.72)。0.76 では雑音がほとんど減らず、0.88 では旋律も言葉も崩れる
MISS = 0.1                                                           # 外れた音 1 つの減点。曲 5 で 19 → 8 音、言葉の誤りは 0.6・0.8 → 0.8・0.8 %
BUZZ = 0.3                                                           # 機械っぽい響きの重み。3 dB の差が、かな 12 文字の行で 1 文字の聞き違いと同じくらい
GASP = 0.15                                                          # 楽譜では休む所で、息を継がなかった行 1 つの減点
BY_TAKE = ("words", "noise", "buzz", "flips", "pitch", "mute", "phrase", "breath")      # テイクを替えれば直るかもしれないもの。旋律は、楽譜で決まる


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def left_over(rows: List[dict]) -> List[dict]:
    return [r for r in rows if not r["ok"] and r["key"] in BY_TAKE]


def badness(rows: List[dict]) -> Tuple[int, float]:
    """落ちた数と、線をどれだけ超えたか。小さいほど良い。"""
    bad = left_over(rows)
    return len(bad), sum(r["value"] / r["line"] if r["line"] else r["value"] for r in bad)


def said(rows: List[dict]) -> str:
    return "、".join(f"{r['title']} ({r['said']})" for r in rows)


def sing_again(task: str, takes: List[str], seeds: List[int], caption: str, starts: Sequence[float] = ()) -> List[str]:
    """前のテイクと同じ設定で、種だけを変えて歌い直す (starts があれば、深さも変える)。返すのは、足したテイクの名前。"""
    from gpu_turn import make_room
    jobs = [read(HERE / "work" / task / t / "job.json") for t in takes]
    first, starts = jobs[0], starts or sorted({j["start"] for j in jobs})
    before = {p.name for p in (HERE / "work" / task).glob(f"voice_*_{first['voice']}_*")}
    make_room(9500)
    subprocess.run([str(ACESTEP), "-X", "utf8", str(HERE / "rerender.py"), task, *(["--kana"] if first["kana"] else []), "--mode", first["mode"], "--model", first["model"],
                    "--voice", first["voice"], "--start", *map(str, starts), "--steps", str(first["steps"]), "--guidance", str(first["guidance"]),
                    "--seeds", *map(str, seeds), *(["--caption", caption] if caption else [])], check=True)
    made = [f"{first['mode']}_{first['model']}_{first['voice']}_t{s:.2f}_g{first['guidance']:g}_s{seed}" for s in starts for seed in seeds]
    missing = [m for m in made if not (HERE / "work" / task / m / "render.wav").exists()]
    if missing:
        raise SystemExit(f"歌い直しができていません: {missing[:3]} (前からあったもの {len(before)} 本)")
    return made


def main() -> None:
    from check_song import WORDS, check_voice
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--of", required=True, help="つないだ歌 (comp.py の --out)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", nargs="+", type=int, default=[5, 6, 7, 8])
    ap.add_argument("--deep", nargs="+", type=int, default=[1, 2, 3, 4, 5, 6], help="雑音が残ったときに足す、深めの歌い直しの種")
    ap.add_argument("--caption", default="")
    a = ap.parse_args()
    base = HERE / "work" / a.task
    takes, rows = read(base / a.of / "job.json")["takes"], check_voice(a.task, a.of)
    once_failed = lambda key: any(r["key"] == key for t in kept["tried"] for r in left_over(t["checks"]))  # noqa: E731
    counted = False                                                     # 最後の選び直しで、外れた音の数を減点したか
    kept = {"used": a.of, "added": [], "tried": [{"name": a.of, "takes": len(takes), "checks": rows}]}

    def choose(name: str, *weights: str, among: Sequence[str] = ()) -> List[dict]:
        """いまの takes (among があれば、そちら) から選び直す。返すのは、使うほうの検査の答え。"""
        nonlocal counted
        counted = bool(among) or any(r["key"] == "pitch" for r in left_over(rows))
        among = among or takes
        once = "--buzz" not in weights and once_failed("buzz")
        weights = (*weights, *(("--miss", str(MISS)) if counted else ()), *(("--buzz", str(BUZZ)) if once else ()), *(("--gasp", str(GASP)) if once_failed("breath") else ()))
        subprocess.run([sys.executable, "-X", "utf8", "-W", "ignore", str(HERE / "comp.py"), a.task, *among, "--out", name, "--pick", *WORDS, *weights], check=True)
        now = check_voice(a.task, name)
        kept["tried"].append({"name": name, "takes": len(among), "checks": now})
        better = badness(now) < badness(rows)
        print(f"{len(among)} 本から選び直しました。" + ("残り: " + (said(left_over(now)) or "なし") if better else "良くならなかったので、前のほうを使います"), flush=True)
        if better:
            kept["used"] = name
        return now if better else rows

    print("直したい所: " + said(left_over(rows)) if left_over(rows) else "直したい所はありません。そのまま使います", flush=True)
    held = once_failed("breath")                                        # はじめから息継ぎを数えて選ぶか
    if any(r["key"] in ("words", "pitch", "buzz", "breath") for r in left_over(rows)):
        rows = choose(a.out + "_again")
    if [r["key"] for r in left_over(rows)] == ["breath"] and not held:
        rows = choose(a.out + "_breath")
    if any(r["key"] != "breath" for r in left_over(rows)):
        kept["added"] = sing_again(a.task, takes, a.seeds, a.caption)
        takes = [*takes, *kept["added"]]
        rows = choose(a.out + "_all")
    if any(r["key"] == "noise" for r in left_over(rows)):
        deep = sing_again(a.task, takes, a.deep, a.caption, [DEEP])
        kept["added"], takes = [*kept["added"], *deep], [*takes, *deep]
        rows = choose(a.out + "_deep")
    if [r["key"] for r in left_over(rows)] == ["noise"]:
        rows = choose(a.out + "_quiet", "--noise", "1.0")
    if [r["key"] for r in left_over(rows)] == ["pitch"] and not counted:
        rows = choose(a.out + "_tune")
    if any(r["key"] in ("words", "buzz") for r in left_over(rows)) and len(kept["tried"]) > 1:
        rows = choose(a.out + "_merge", among=[t["name"] for t in kept["tried"]])
    if [r["key"] for r in left_over(rows)] == ["buzz"]:
        rows = choose(a.out + "_mild", "--buzz", str(2 * BUZZ), among=takes)
    into = base / a.out
    into.mkdir(parents=True, exist_ok=True)
    for name in ("render.wav", "job.json", "judge.json", "render.f0.npy"):                  # 高さの読み取りは、写した WAV より新しくないと使われないので最後に写す
        shutil.copyfile(base / kept["used"] / name, into / name)
    (into / "more.json").write_text(json.dumps(kept, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()

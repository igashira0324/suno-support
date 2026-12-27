"""歌付与のしくみを直したあとに回す、まとめての確かめ。CPU だけ、1 分半ほど。

    server/venv harness_check.py [--quick]

  1. 単体テスト (歌詞の置き場所・楽譜・工程・検査の道具・公開前の検査・アプリの受け口)
  2. 歌詞の割り付けと楽譜の再現: 認められた版のものが、今のプログラムでも 1 音も違わずに出るか
  3. 合格線の確かめ: 認められた版が全部通り、断られた版が、断られた理由の項目で落ちるか
2 と 3 は、手元の曲の作業データを使う (公開しない)。どの版が認められたかは work/_references.json に書いておく。無ければ 1 だけを行う。
    {"plans": [曲], "scores": [{"task": 曲, "name": 楽譜, "args": [follow_lead.py の引数]}],
     "approved": [[曲, 版, 楽譜]], "rejected": [[曲, 版, 楽譜, [落ちるはずの項目]]]}
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Tuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V3 = HERE.parent / "vocal_add_v3" / "work"
KNOWN = HERE / "work" / "_references.json"
AT_ONCE = 3                                       # 同時に動かす数。これより増やすと、ほかの作業の邪魔になる
ENV = {**os.environ, "PYTHONUTF8": "1", "PYTHONWARNINGS": "ignore", "CUDA_VISIBLE_DEVICES": "-1", "OMP_NUM_THREADS": "2"}


def python(*command, cwd: Path = HERE) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-X", "utf8", "-W", "ignore", *map(str, command)], cwd=str(cwd), env=ENV, capture_output=True, text=True, encoding="utf-8", errors="replace")


def tests(name: str) -> Tuple[bool, str]:
    folder = ROOT / "server" if name.startswith("server/") else HERE
    done = python("-m", "unittest", name.split("/")[-1], cwd=folder)
    last = [x for x in done.stderr.splitlines() if x.strip()]
    ran = next((x for x in last if x.startswith("Ran ")), "")
    fell = [x.split(" ")[1] for x in last if x.startswith(("FAIL: ", "ERROR: "))]
    return done.returncode == 0, f"テスト {name}: {ran} {last[-1] if last else done.stdout[-200:]}" + (f"  落ちたもの: {'、'.join(fell)}" if fell else "")


def plan(task: str) -> Tuple[bool, str]:
    """歌詞を曲のどこに置くか。plan.json は書きかえず、同じものが出るかだけを見る。"""
    code = ("import io, json, sys; from contextlib import redirect_stdout; import compose_song as cs; got = []; cs.write_json = lambda path, value: got.append(value)\n"
            "with redirect_stdout(io.StringIO()): cs.plan(sys.argv[1])\n"
            "print(json.dumps(got[0]))")
    done = python("-c", code, task, cwd=V3.parent)
    if done.returncode:
        return False, f"歌詞の割り付け {task}: 動きませんでした: {done.stderr[-300:]}"
    now, before = json.loads(done.stdout.strip().splitlines()[-1]), json.loads((V3 / f"cs_{task}" / "plan.json").read_text(encoding="utf-8"))
    at = lambda made: [(s["label"], s["bar"], s["per"]) for s in made["sections"]]  # noqa: E731
    moved = [f"{a[0]} {b[1]}→{a[1]} 小節" for a, b in zip(at(now), at(before)) if a != b]
    return now["sections"] == before["sections"], f"歌詞の割り付け {task}: " + ("認められた版と同じ" if now["sections"] == before["sections"] else f"違います {moved or '(位置は同じ。中身が違う)'}")


def notes_of(task: str, name: str) -> list:
    return [n for s in json.loads((V3 / f"fs_{task}" / name / "score.json").read_text(encoding="utf-8"))["sections"] for n in s["notes"]]


def score(known: dict) -> Tuple[bool, str]:
    task, name = known["task"], known["name"]
    done = python("follow_lead.py", task, "--name", f"_again_{name}", *known.get("args", []))
    if done.returncode:
        return False, f"楽譜 {task}/{name}: 書けませんでした: {(done.stderr or done.stdout)[-300:]}"
    now, before = notes_of(task, f"_again_{name}"), notes_of(task, name)
    different = [(p["kana"], round(p["start"], 2)) for p, q in zip(now, before) if p != q]
    return now == before, f"楽譜 {task}/{name}: " + ("認められた版と同じ" if now == before else f"{len(now)} 音 / もとは {len(before)} 音、違う所 {different[:5]}")


def judged(rows: List[list]) -> List[Tuple[bool, str]]:
    """rows = [[曲, 版, 楽譜, [落ちるはずの項目]], …]。項目が空なら、全部通るはず。道具の読み込みに 5 秒かかるので、いくつかを 1 つのプログラムで続けて調べる。"""
    code = ("import json, sys; from check_song import check\n"
            "for row in json.loads(sys.argv[1]):\n"
            "    try: got = check(*row[:3])\n"
            "    except (Exception, SystemExit) as e: got = {'error': repr(e)}\n"
            "    print('=' + json.dumps(got), flush=True)")
    done = python("-c", code, json.dumps(rows))
    found = [json.loads(x[1:]) for x in done.stdout.splitlines() if x.startswith("={")]
    out = []
    for (task, name, _, expect), got in zip(rows, found):
        if "error" in got:
            out.append((False, f"検査 {task}/{name}: 動きませんでした: {got['error'][:300]}"))
            continue
        failed = [r["key"] for r in got["checks"] if not r["ok"]]
        good = set(expect) <= set(failed) if expect else not failed
        out.append((good, f"検査 {task}/{name} ({'断られた' if expect else '認められた'}版): 落ちた項目 {'・'.join(failed) or 'なし'}" + ("" if good else f"  ← {'・'.join(expect)} で落ちるはず" if expect else "  ← 全部通るはず")))
    return out + [(False, f"検査 {row[0]}/{row[1]}: 動きませんでした: {done.stderr[-300:]}") for row in rows[len(found):]]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="単体テストだけ")
    a = ap.parse_args()
    began = time.time()
    jobs = [(tests, (name,)) for name in ("test_follow_lead", "test_lead_fix", "test_make_song", "test_song_key", "test_band", "test_checks", "test_hear", "test_sing_voicevox", "test_sing_koshirazu", "test_publish_check", "server/test_lyrics_ja", "server/test_beats", "server/test_song_map", "server/test_lead_placement", "server/test_song_vocal")]
    if not a.quick and KNOWN.exists():
        known = json.loads(KNOWN.read_text(encoding="utf-8"))
        rows = [[*x[:3], []] for x in known.get("approved", [])] + known.get("rejected", [])
        jobs += [(judged, (rows[k:k + 3],)) for k in range(0, len(rows), 3)]
        jobs += [(plan, (x,)) for x in known.get("plans", [])] + [(score, (x,)) for x in known.get("scores", [])]
    elif not a.quick:
        print("手元に参照する版が無いので、単体テストだけを行います")
    with ThreadPoolExecutor(AT_ONCE) as pool:
        results = []
        for got in pool.map(lambda job: job[0](*job[1]), jobs):
            for good, text in got if isinstance(got, list) else [got]:
                print(("○ " if good else "× ") + text, flush=True)
                results.append(good)
    print(f"{'すべて通りました' if all(results) else f'{results.count(False)} 件、確かめてください'} ({time.time() - began:.0f} 秒)")
    raise SystemExit(0 if all(results) else 1)


if __name__ == "__main__":
    main()

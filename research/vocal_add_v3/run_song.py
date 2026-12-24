"""伴奏と歌詞から、「Flash に自作の楽譜を歌わせる」版の歌付与を最後まで作る。

    server/venv run_song.py ov_xxxxxxxx [--seeds 1 2 3] [--from fit] [--cores 8]          保存してある歌付与と同じ伴奏・歌詞で
    server/venv run_song.py mysong --instrumental 伴奏.mp3 --lyrics 歌詞.txt              好きな伴奏と歌詞で (名前は英数字)
                                   歌い出しの時刻は、アプリで確かめて歌詞のタグに書いておける ([Verse 1 @0:15])
    server/venv run_song.py ov_xxxxxxxx --from synth                                     作ってある旋律を、歌声合成でも歌う

plan  伴奏の小節・和音・構成を読み、歌詞を置く                      CPU
write その上の旋律を ACE Music v1 Flash の言語モデルに書かせて選ぶ      GPU
sing  その楽譜を Flash に seeds の数だけ歌わせる                    GPU
fit   歌を分離し、フレーズごとに元の伴奏の拍へ合わせる                GPU (分離だけ) + CPU
words 1 行ずつ書き起こして歌詞と比べる                            GPU
pick  行ごとに良いテイクを選んでつなぎ、元の伴奏に重ねる              CPU
again つないだ歌に言葉の崩れた行が残るセクションだけを、単独で歌わせ直して選び直す (rounds 回まで)   GPU
      (曲全体を歌わせると、前のセクションの歌う速さを引きずって、後の行が 1 フレーズずつ遅れることがある。
       ほかのテイクが正しく歌えた行でも、声のつながりを優先して選ばれないことがあるので、つないだ後の歌で判断する)
check できた歌を、選ぶのに使っていない方のモデルも含めて測る           GPU
synth 同じ旋律を歌声合成 (DiffSinger コシラズ) でも歌う。言葉がいちばんはっきりする (--synth を付けたとき)       CPU
swap  その声だけを、Flash の歌った声に変える (Seed-VC)。言葉は歌声合成のまま (--synth を付けたとき)           GPU
出力: work/fs_<ov_…>/{pick, ds_compose, vc_compose}/{mix.wav, vocal.wav, voice.wav, score.json, words.json}
      (pick = Flash の歌、ds_compose = 歌声合成、vc_compose = 歌声合成の声を変えたもの)
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SERVER = ROOT / "server/venv/Scripts/python.exe"
FLASH = ROOT / "acemusic/.venv/Scripts/python.exe"
STEPS = ("plan", "write", "sing", "fit", "words", "pick", "again", "check", "synth", "swap")
SYNTH = ("synth", "swap")
JUDGE = "large-v3-turbo"            # 歌わせ直しとテイク選びに使う書き起こしのモデル。出来を読むときは、もう片方 (small) の数字で
WRONG = 0.12                        # 1 行の仮名のうち、これより多く違えば「言葉の崩れた行」


def stay_calm(cores: int) -> None:
    """使う論理コアを絞り、優先度を下げる。子プロセスにも引き継がれる。"""
    if os.name != "nt" or not cores:
        return
    k = ctypes.WinDLL("kernel32")
    k.GetCurrentProcess.restype = ctypes.c_void_p
    me = ctypes.c_void_p(k.GetCurrentProcess())
    k.SetProcessAffinityMask(me, ctypes.c_size_t((1 << cores) - 1))
    k.SetPriorityClass(me, 0x4000)


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def weak_sections(base: Path, name: str) -> List[int]:
    """つないだ歌 (pick) に、言葉の崩れた行が残っているセクション。name は曲全体を歌ったテイク。"""
    wrong = {row["line"] for row in read(base / "pick" / "pick.json")["lines"] if row["words"] > WRONG}
    whole = zip(read(base / name / "layout.json")["sections"], read(base / name / "score.json")["sections"])
    return [where["section"] for where, section in whole if any(n["line"] in wrong for n in section["notes"])]


def retakes(base: Path, style: str) -> Dict[str, int]:
    """これまでに単独で歌わせ直して採点まで済んだテイク → その seed。"""
    found = {p.parent.name: re.fullmatch(rf"s\d+_{re.escape(style)}_(\d+)", p.parent.name) for p in base.glob("s*/words.json")}
    return {name: int(m.group(1)) for name, m in sorted(found.items()) if m}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--instrumental", type=Path)
    ap.add_argument("--lyrics", type=Path, help="[Verse 1] [Chorus] のようなタグで区切った歌詞 (UTF-8)")
    ap.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3])
    ap.add_argument("--style", default="piano")
    ap.add_argument("--again", type=int, default=3, help="歌わせ直すときの 1 回ぶんのテイク数")
    ap.add_argument("--rounds", type=int, default=2, help="歌わせ直す回数の上限。0 なら歌わせ直さない")
    ap.add_argument("--drafts", type=int, default=24)
    ap.add_argument("--from", dest="first", choices=STEPS, default="plan")
    ap.add_argument("--synth", action="store_true", help="同じ旋律を歌声合成でも歌い、その声を変えた版も作る")
    ap.add_argument("--cores", type=int, default=8)
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", a.task) or bool(a.instrumental) != bool(a.lyrics):
        ap.error("名前は英数字で。--instrumental と --lyrics は両方そろえて渡します")
    if a.instrumental:
        for path in (a.instrumental, a.lyrics):
            if not path.is_file():
                ap.error(f"ファイルが見つかりません: {path}")
        given = HERE / "work" / f"cs_{a.task}" / "source.json"
        given.parent.mkdir(parents=True, exist_ok=True)
        given.write_text(json.dumps({"instrumental": str(a.instrumental.resolve()), "lyrics": a.lyrics.read_text(encoding="utf-8-sig")},
                                    ensure_ascii=False, indent=1), encoding="utf-8")
    stay_calm(a.cores)
    names = [f"full_{a.style}_{s}" for s in a.seeds]
    base = HERE / "work" / f"fs_{a.task}"
    log = base / "logs"
    log.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONWARNINGS": "ignore", "HF_HUB_OFFLINE": "1", "OMP_NUM_THREADS": "2"}

    def run(step: str, python: Path, script: str, *rest, show: bool = True) -> None:
        started, out = time.time(), log / f"{step}.log"
        with open(out, "w", encoding="utf-8") as f:
            code = subprocess.run([str(python), str(HERE / script), *map(str, rest)], cwd=str(ROOT), env=env,
                                  stdout=f, stderr=subprocess.STDOUT).returncode
        lines = [x for x in out.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
        print(f"[{step}] {time.time() - started:.0f}s {'' if code == 0 else f'失敗 (exit {code}) {out}'}", flush=True)
        if show or code:
            keep = [x for x in lines if x.startswith((*names, "pick", "行ごと", "GPU", "ds_compose", "vc_compose"))] if code == 0 else lines[-6:]
            print("\n".join("  " + x[:420] for x in keep), flush=True)
        if code:
            sys.exit(1)

    def pick() -> None:
        run("pick", SERVER, "flash_pick.py", a.task, *names, *retakes(base, a.style), "--by", JUDGE)

    if STEPS.index(a.first) <= STEPS.index("write"):          # 旋律が変わるので、前の旋律で歌わせ直したものは使えない
        for old in retakes(base, a.style):
            shutil.rmtree(base / old)
    for step in STEPS[STEPS.index(a.first):]:
        if step in SYNTH and not (a.synth or a.first in SYNTH):
            break
        if step == "plan":
            run(step, SERVER, "compose_song.py", "plan", a.task, show=False)
        elif step == "write":
            run(step, FLASH, "compose_song.py", "write", a.task, "-n", a.drafts, "--gpu", show=False)
        elif step == "sing":
            run(step, FLASH, "flash_song.py", a.task, "--styles", a.style, "--seeds", *a.seeds, "--name", "full_", show=False)
        elif step == "fit":
            run(step, SERVER, "flash_fit.py", a.task, *names)
        elif step == "words":
            run(step, SERVER, "flash_words.py", a.task, *names)
        elif step == "pick":
            pick()
        elif step == "again":
            for _ in range(a.rounds):
                weak = weak_sections(base, names[0])
                print(f"言葉の崩れた行が残るセクション: {weak or 'なし'}", flush=True)
                if not weak:
                    break
                first = max([10, *retakes(base, a.style).values()]) + 1
                seeds = range(first, first + a.again)
                more = [f"s{k}_{a.style}_{s}" for k in weak for s in seeds]
                run("again_sing", FLASH, "flash_song.py", a.task, "--styles", a.style, "--seeds", *seeds, "--sections", *weak, "--each", show=False)
                run("again_fit", SERVER, "flash_fit.py", a.task, *more)
                run("again_words", SERVER, "flash_words.py", a.task, *more)
                pick()
        elif step == "check":
            run(step, SERVER, "flash_words.py", a.task, "pick")
        elif step == "synth":
            run(step, SERVER, "compose_song.py", "sing", a.task, show=False)
        elif step == "swap":
            run(step, SERVER, "voice_swap.py", a.task, show=False)
            run("synth_check", SERVER, "flash_words.py", a.task, "ds_compose", "vc_compose")


if __name__ == "__main__":
    main()

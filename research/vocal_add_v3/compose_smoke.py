"""作曲モデルの試し書き: 8 小節のサビに 4 行の歌詞。速さ・メモリー・骨組みどおりに書けるかを見る。"""
import argparse, json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import flash_lm as F

ap = argparse.ArgumentParser(); ap.add_argument("--threads", type=int, default=3); ap.add_argument("-n", type=int, default=6)
a = ap.parse_args()
lyrics = "[chorus]\n走り出そう 風の中へ\nどこまでも行ける気がする\n朝の光が窓をたたく\n新しい一日が始まる"
morae = [12, 13, 13, 14]
chords = [["Em", "C"], ["D7", "Bm7"], ["Em", "C"], ["D7", "G"]] * 2
head = ('X:1\nT:\nM:4/4\nL:1/16\nQ:1/4=110\nV: Vocal clef=treble name="Vocal Melody" snm="Vocal"\n'
        'V: Ins clef=treble name="Ins Melody" snm="Inst."\nK:Em\n')
parts, prefix = [], head + "% chorus\nV: Vocal\n"
literal = ""
for b, row in enumerate(chords):
    g = b // 2
    for h, ch in enumerate(row):
        literal += f'"{ch}"'
        parts += [literal, F.Cell(8, group=g, after=(1 - b % 2) * 16 + (1 - h) * 8, ends_group=(b % 2 == 1 and h == 1), key="Em")]
        literal = ""
    literal = "|"
    if b % 4 == 3:
        literal += "\nV: Ins\nZ4|\n" + ("V: Vocal\n" if b < 7 else "")
parts.append(literal)
sk = F.Skeleton(parts, counts={g: (m, m + 1) for g, m in enumerate(morae)}, low=60, high=76, max_leap=9, min_units=1.0)
lm = F.FlashLM(threads=a.threads)
import psutil
print("RSS GB", round(psutil.Process().memory_info().rss / 2**30, 2), flush=True)
prompt = lm.prompt("J-pop, female vocal, emotional, driving drums and piano", lyrics,
                   {"bpm": 110, "caption": "An emotional J-pop song with a clear female lead vocal over driving drums and bright piano.",
                    "duration": 18, "keyscale": "E minor", "language": "ja", "timesignature": "4"}, prefix)
t = time.time()
drafts = F.compose(lm, prompt, sk, n=a.n, seed=1, verbose=True)
for d in sorted(drafts, key=lambda d: -d.kept):
    notes = F.read_voice(head + "% chorus\nV: Vocal\n" + d.text, "Vocal")
    print(round(d.logp, 3), round(d.kept, 3), d.tokens, d.finished, len(notes), [n[2] for n in notes][:60])
    print(d.text)
print("compose", round(time.time() - t, 1), "s; peak GB", round(psutil.Process().memory_info().peak_wset / 2**30, 2))

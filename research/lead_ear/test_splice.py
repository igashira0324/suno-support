"""自分の書きまちがいから戻る教材 (own.py、splice.py) の試験 (yue2/.venv-sheetsage2、CPU、10 秒)。  python research/lead_ear/test_splice.py"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ear  # noqa: E402
import own  # noqa: E402
import splice  # noqa: E402
import torch  # noqa: E402
from test_answers import READER, song  # noqa: E402

T = READER.tokenizer


def misread(info: dict, late: int = 0) -> dict:
    """わざとまちがえた読み: ところどころの小節で、旋律の代わりに同じ音を刻む。late = 頭に余分な拍があると読んだ (16 分の数)"""
    rng, tune = np.random.default_rng(3), []
    bad = [bool(rng.random() < 0.4) for _ in range(info["bars"])]
    for u, d, p in info["tune"]:
        if not bad[u // 16]:
            tune.append((u, d, p))
    tune += [(16 * b + s, 1, 61) for b, wrong in enumerate(bad) if wrong for s in range(0, 16, 2)]
    clock, end = info["clock"], 16 * info["bars"]
    unit = clock[1] - clock[0]
    return {**info, "tune": sorted((u + late, d, p) for u, d, p in tune if u + late + d <= end), "clock": [clock[0] + (u - late) * unit + 0.02 for u in range(end + 1)] if late else [t + 0.02 for t in clock],
            "chords": [(u + late if u else 0, n) for u, n in info["chords"] if u + late < end], "sections": [(u + late if u else 0, n) for u, n in info["sections"] if u + late < end]}


class Splice(unittest.TestCase):
    def test_grammar_table_is_the_same_as_the_kit(self):
        legal, then, kind = own.grammar(T)
        for seed in (1, 2):
            tokens = ear.answer(T, song(seed))[0]
            state, now = READER.gen.PromptGrammarState(T), 0
            first = tokens.index(T.out_token) + 1
            for k, token in enumerate(tokens[first:first + 500] + tokens[-1:]):
                if k % 7 == 0 or k < 60:
                    self.assertTrue(np.array_equal(state.allowed(torch.device("cpu")).numpy(), legal[now]), (seed, k, T.describe(token)))
                state.update(token)
                now = then[now, kind[token]]

    def test_the_rest_stays_right(self):
        rng, changed = np.random.default_rng(0), 0
        for seed in range(8):
            for late in (0, 4, 16):
                info = song(seed)
                if late * (info["clock"][1] - info["clock"][0]) > info["clock"][0] - 0.02:      # 曲の頭より前に、余分な拍は置けない
                    info["clock"] = [t + 3 for t in info["clock"]]
                tokens, marks = ear.answer(T, info)
                right = splice.Rows(T, tokens)
                wrong = splice.Rows(T, ear.answer(T, misread(info, late))[0])
                gap, bad = splice.plan(right, wrong)
                self.assertGreater((gap == late).mean(), 0.9)
                self.assertTrue(0.1 < bad.mean() < 0.9)
                out, signs = splice.splice(rng, T, right, np.array(marks, np.int8), wrong, gap, bad)
                self.assertEqual(len(out), len(signs))
                decoded = T.decode_sequence(out)                                                  # 決まりどおりに読める
                times = [e["values"]["timestamp"] for e in decoded["events"] if "timestamp" in e["values"]]
                self.assertTrue(all(a < b for a, b in zip(times, times[1:])), (seed, late))
                new = splice.Rows(T, out)
                given = np.array([signs[k] for k in new.body]) == splice.SKIP
                changed += given.sum()
                notes = lambda rows, keep: {(int(e), int(p)) for e, p in zip(rows.note_step, rows.note_tone) if keep(int(e))}  # noqa: E731
                inside = {int(s) for s, g in zip(new.step, given) if g}
                span = lambda e: any(a <= e < b for a, b in blocks)  # noqa: E731
                blocks, order = [], sorted(inside)
                for s in order:                                                                    # 差し替えた所を、続きごとにまとめる (拍ごとに出来事がある)
                    if blocks and s - blocks[-1][1] < 4:
                        blocks[-1][1] = s + 1
                    else:
                        blocks.append([s, s + 1])
                blocks = [(a, a + -(-(b - a) // 4) * 4) for a, b in blocks]
                self.assertEqual(notes(right, lambda e: not span(e)), notes(new, lambda e: not span(e)), (seed, late))
                self.assertEqual(int(new.step[-1]), int(right.step[-1]))
        self.assertGreater(changed, 500)

    def test_nothing_to_borrow(self):
        info = song(4)
        tokens, marks = ear.answer(T, info)
        right = splice.Rows(T, tokens)
        other = splice.Rows(T, ear.answer(T, {**info, "clock": [t * 1.37 + 9 for t in info["clock"]]})[0])
        gap, bad = splice.plan(right, other)
        out, signs = splice.splice(np.random.default_rng(1), T, right, np.array(marks, np.int8), right, *splice.plan(right, right))
        self.assertEqual(out.tolist(), tokens)
        self.assertEqual(int((signs == splice.SKIP).sum()), 0)


if __name__ == "__main__":
    unittest.main()

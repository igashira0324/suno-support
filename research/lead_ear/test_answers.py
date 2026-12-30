"""練習曲の答えが、採譜の AI の書き方で正しく書けているか (yue2/.venv-sheetsage2、CPU、数秒)。

  yue2/.venv-sheetsage2/Scripts/python.exe -X utf8 research/lead_ear/test_answers.py"""
import sys
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ear  # noqa: E402
import tunes  # noqa: E402


class Reader:
    """モデル本体を読まずに、記号の表と、記号を読み戻す部品だけを使う"""

    def __init__(self):
        from transformers import AutoConfig
        from transformers.dynamic_module_utils import get_class_from_dynamic_module
        kit = str(ear.KIT / "models/SheetSage2")
        config = AutoConfig.from_pretrained(kit, trust_remote_code=True, local_files_only=True)
        make = get_class_from_dynamic_module("tokenization_sheetsage2.SheetSage2Tokenizer", kit, local_files_only=True)
        self.gen = sys.modules[get_class_from_dynamic_module("generation_sheetsage2.decode_generated_tokens", kit, local_files_only=True).__module__]
        self.tokenizer = make(config.input_audio_length, config.time_hz, config.tokenizer_schema_version, expected_fingerprint=config.tokenizer_fingerprint)


READER = Reader()


def song(seed: int) -> dict:
    """音は作らずに、答えだけを作る (テンポは一定)"""
    rng = np.random.default_rng(seed)
    made, bpm = tunes.invent(rng), float(rng.uniform(70, 180))
    bars = min(made["bars"], int(284 / (240 / bpm)))
    end = 16 * bars
    clock = [0.31 + u * 15 / bpm for u in range(end + 1)]
    return {**made, "bars": bars, "clock": clock, "tune": [(u, min(d, end - u), p) for u, d, p in made["tune"] if u < end],
            "chords": [c for c in made["chords"] if c[0] < end], "sections": [(a, name) for a, name, _ in made["sections"] if a < end]}


class Answers(unittest.TestCase):
    def test_what_is_written_reads_back_the_same(self):
        for seed in range(12):
            info = song(seed)
            tokens, marks = ear.answer(READER.tokenizer, info)
            self.assertEqual((len(tokens), all(marks)), (len(marks), True))
            self.assertLess(len(tokens), 5120)
            decoded, _ = READER.gen.decode_generated_tokens(READER.tokenizer, tokens, "audio")
            back = [(e["subbeat"], n["duration_steps"], n["pitch"]) for e in decoded["events"] for n in e["values"].get("melody") or []]
            self.assertEqual([(u - 0, p) for u, _, p in info["tune"]], [(u, p) for u, _, p in back])
            self.assertLess(np.mean([abs(a[1] - b[1]) for a, b in zip(info["tune"], back)]), 0.35)      # 長さは 24 段に丸められる
            chords, now = [], "N"
            for u, name in info["chords"]:
                if name != now:
                    chords.append((u, name))
                    now = name
            told, now = [], "N"
            for e in decoded["events"]:
                if "chord" in e["values"] and e["values"]["chord"] != now:
                    now = e["values"]["chord"]
                    told.append((e["subbeat"], now))
            self.assertEqual(chords, told)

    def test_turned_answers_move_pitch_and_time_together(self):
        import turn
        info = song(5)
        tokens = ear.answer(READER.tokenizer, info)[0]
        for k in (-2, 1):
            decoded, _ = READER.gen.decode_generated_tokens(READER.tokenizer, turn.turned_tokens(READER.tokenizer, tokens, k), "audio")
            self.assertEqual([p + k for *_, p in info["tune"]], [n["pitch"] for e in decoded["events"] for n in e["values"].get("melody") or []])
            beats = [e["values"]["timestamp"] for e in decoded["events"] if "timestamp" in e["values"]]
            self.assertAlmostEqual(beats[40], info["clock"][160] * turn.SPEED[k][0] / turn.SPEED[k][1], delta=0.011)
            self.assertEqual(next(e["values"]["key"] for e in decoded["events"] if "key" in e["values"]), __import__("tunes").moved(info["key"], k))

    def test_only_one_note_at_a_time(self):
        for seed in range(40):
            tune = tunes.invent(np.random.default_rng(seed))["tune"]
            self.assertTrue(all(a[0] + a[1] <= b[0] for a, b in zip(tune, tune[1:])))

    def test_score(self):
        true = [(0.0, 1.0, 60), (1.0, 1.5, 62), (2.0, 2.2, 64)]
        self.assertEqual(ear.score(true, true)["f1"], 100)
        cut = [(0.0, 0.5, 60), (0.5, 1.0, 60)] + true[1:]
        self.assertEqual(ear.score(cut, true)["cut"], 0.5)                                            # 0.4 秒以上の音 2 つのうち 1 つを、1 回弾き直した
        up = [(a, b, p + 12) for a, b, p in true]
        self.assertEqual((ear.score(up, true)["f1"], ear.score(up, true)["octave"]), (0, 100))


if __name__ == "__main__":
    unittest.main()

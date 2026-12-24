"""歌声合成エンジンが、作りの違う 2 種類の音源を同じように扱えるか (モデルは偽物。実際の音源は要らない)。

    server/venv python -m unittest test_diffsinger
"""
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import yaml

from diffsinger_engine import DiffSingerNotInstalled, DiffSingerVoice, SungNote
from svs_lyrics import parse_lyrics

HIDDEN = 4


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".yaml":
        path.write_text(yaml.safe_dump(value, allow_unicode=True), encoding="utf-8")
    elif path.suffix == ".json":
        path.write_text(json.dumps(value), encoding="utf-8")
    else:
        path.write_bytes(value if isinstance(value, bytes) else value.encode("utf-8"))


def dictionary(prefix: str) -> dict:
    vowels, others = ("a", "i", "o", "N"), ("k", "s", "w")
    kana = {"か": ("k", "a"), "さ": ("s", "a"), "い": ("i",), "お": ("o",), "を": ("w", "o"), "ん": ("N",)}
    return {"symbols": [{"symbol": prefix + s, "type": "vowel"} for s in vowels] + [{"symbol": prefix + s, "type": "stop"} for s in others],
            "entries": [{"grapheme": g, "phonemes": [prefix + p for p in ps]} for g, ps in kana.items()] + [{"grapheme": "っ", "phonemes": ["cl"]}]}


def one_encoder(root: Path) -> Path:
    """コシラズの作り: 1 つの linguistic を全部の段が指す。音素表は .txt、話者と言語は無い。"""
    write(root / "dsconfig.yaml", {"acoustic": "dsmain/acoustic.onnx", "phonemes": "dsmain/phonemes.txt", "sample_rate": 44100,
                                   "hop_size": 512, "max_depth": 0.4, "mel_base": "e", "vocoder": "nsf_hifigan"})
    write(root / "dsmain/phonemes.txt", "\n".join(["SP", "AP", "cl", "a", "i", "o", "N", "k", "s", "w"]))
    for stage in ("dur", "pitch", "variance"):
        write(root / f"ds{stage}/dsconfig.yaml", {stage: f"{stage}.onnx", "linguistic": "../dsmain/linguistic.onnx",
                                                  "phonemes": "../dsmain/phonemes.txt"})
        write(root / f"ds{stage}/{stage}.onnx", b"x")
    write(root / "dsdur/dsdict.yaml", dictionary(""))
    write(root / "dsmain/linguistic.onnx", b"x")
    write(root / "dsmain/acoustic.onnx", b"x")
    write(root / "vocoder/v.onnx", b"x")
    write(root / "vocoder/vocoder.yaml", {"model": "v.onnx"})             # mel_base なし = 10
    return root / "vocoder/v.onnx"


def many_languages(root: Path) -> None:
    """CHiAKi の作り: 段ごとの linguistic、番号つきの音素表 (.json)、言語と話者、ボコーダー入り。"""
    names = ["AP", "SP", "cl"] + [f"ja/{p}" for p in ("a", "i", "o", "N", "k", "s", "w")] + ["en/a"]
    write(root / "files/phonemes.json", {p: i + 1 for i, p in enumerate(names)})
    write(root / "files/phonemes-variance.json", {p: i + 101 for i, p in enumerate(names)})
    write(root / "files/languages.json", {"en": 3, "ja": 7})
    write(root / "dsconfig.yaml", {"acoustic": "files/acoustic.onnx", "phonemes": "files/phonemes.json", "languages": "files/languages.json",
                                   "sample_rate": 44100, "hop_size": 512, "max_depth": 0.3, "mel_base": "e", "vocoder": "dsvocoder",
                                   "speakers": ["embeds/singer"]})
    write(root / "files/acoustic.onnx", b"x")
    write(root / "embeds/singer.emb", np.full(HIDDEN, 9, "<f4").tobytes())
    for n, stage in enumerate(("dur", "pitch", "variance")):
        write(root / f"ds{stage}/dsconfig.yaml", {stage: f"../files/{stage}.onnx", "linguistic": f"../files/linguistic-{stage}.onnx",
                                                  "phonemes": "../files/phonemes-variance.json", "speakers": ["embeds/singer"]})
        write(root / f"files/{stage}.onnx", b"x")
        write(root / f"files/linguistic-{stage}.onnx", b"x")
        write(root / f"ds{stage}/embeds/singer.emb", np.full(HIDDEN, n, "<f4").tobytes())
    write(root / "dsdur/dsdict.yaml", {"symbols": [], "entries": []})
    write(root / "dsdur/dsdict-ja.yaml", dictionary("ja/"))
    write(root / "dsvocoder/vocoder.yaml", {"model": "own.onnx", "mel_base": "e"})
    write(root / "dsvocoder/own.onnx", b"x")


class Fake:
    """決まった形の出力を返す偽のモデル。受け取った入力を残す。"""

    def __init__(self, name: str, inputs: tuple, outputs: tuple, log: list):
        self.name, self.inputs, self.outputs, self.log = name, inputs, outputs, log

    def get_inputs(self):
        return [type("I", (), {"name": n}) for n in self.inputs]

    def get_outputs(self):
        return [type("O", (), {"name": n}) for n in self.outputs]

    def run(self, wanted, feeds):
        self.log.append((self.name, feeds))
        tokens = next((v.shape[1] for k, v in feeds.items() if k in ("tokens", "ph_midi")), 0)
        frames = next((v.shape[1] for k, v in feeds.items() if k in ("pitch", "f0", "mel")), 0)
        shapes = {"encoder_out": (1, tokens, HIDDEN), "x_masks": (1, tokens), "ph_dur_pred": (1, tokens), "tension_pred": (1, frames),
                  "mel": (1, frames, 128), "waveform": (1, frames * 512)}
        out = []
        for name in wanted:
            if name == "pitch_pred":                                     # 楽譜どおりの高さ
                out.append(np.repeat(feeds["note_midi"], feeds["note_dur"][0], axis=1).astype(np.float32))
            else:
                out.append(np.ones(shapes[name], np.float32))
        return out


def fake_sessions(voice: DiffSingerVoice, log: list, extra: tuple) -> None:
    made = {"dur": Fake("dur", ("encoder_out", "x_masks", "ph_midi", *extra), ("ph_dur_pred",), log),
            "pitch": Fake("pitch", ("encoder_out", "ph_dur", "note_midi", "note_dur", "pitch", "steps", *extra), ("pitch_pred",), log),
            "variance": Fake("variance", ("encoder_out", "ph_dur", "pitch", "tension", "retake", "steps", *extra), ("tension_pred",), log),
            "acoustic": Fake("acoustic", ("tokens", "durations", "f0", "tension", "steps", *(("languages",) if extra else ()), *extra), ("mel",), log),
            "vocoder": Fake("vocoder", ("mel", "f0"), ("waveform",), log)}
    for stage in ("dur", "pitch", "variance"):
        needs = ("word_div", "word_dur") if not extra or stage == "dur" else ("ph_dur",)
        made[f"linguistic_{stage}"] = Fake(f"linguistic_{stage}", ("tokens", *(("languages",) if extra else ()), *needs), ("encoder_out", "x_masks"), log)
    voice._session = lambda name: made[name]


def sing(voice: DiffSingerVoice) -> np.ndarray:
    notes, at = [], 1.0
    for mora in parse_lyrics("かっさを", voice.phonemes_for)[0]:
        notes.append(SungNote(at, at + 0.4, 67, mora.kana, mora.phonemes))
        at += 0.4
    wave, start = voice.render_phrase(notes, steps=20)
    assert abs(start - 0.7) < 1e-6
    return wave


class Layouts(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root, self.log = Path(self.dir.name), []

    def test_one_encoder(self):
        voice = DiffSingerVoice(self.root, one_encoder(self.root))
        self.assertEqual(voice.missing_files(), [])
        self.assertEqual(voice.phonemes_for("か"), ["k", "a"])
        self.assertAlmostEqual(voice.mel_to_vocoder, np.log10(np.e))              # 底 e の音源と底 10 のボコーダー
        fake_sessions(voice, self.log, ())
        sing(voice)
        names = [n for n, _ in self.log]
        self.assertEqual(names, ["linguistic_dur", "dur", "pitch", "variance", "acoustic", "vocoder"])       # 共通の encoder は 1 回だけ
        fed = dict(self.log)
        self.assertEqual(fed["linguistic_dur"]["tokens"].tolist(), [[0, 7, 3, 2, 8, 3, 5, 0]])               # SP k | a | cl s | a | o | SP
        self.assertEqual({int(fed[n]["steps"]) for n in ("pitch", "variance", "acoustic")}, {20})

    def test_many_languages(self):
        many_languages(self.root)
        voice = DiffSingerVoice(self.root, stage_steps={"pitch": 10, "variance": 40})
        self.assertEqual(voice.missing_files(), [])
        self.assertEqual(voice.phonemes_for("か"), ["ja/k", "ja/a"])
        self.assertEqual(voice.mel_to_vocoder, 1.0)
        fake_sessions(voice, self.log, ("spk_embed",))
        sing(voice)
        fed = dict(self.log)
        self.assertEqual([n for n, _ in self.log if n.startswith("linguistic")], ["linguistic_dur", "linguistic_pitch", "linguistic_variance"])
        self.assertEqual(fed["acoustic"]["tokens"].tolist(), [[2, 8, 4, 3, 9, 4, 6, 2]])
        self.assertEqual(fed["linguistic_pitch"]["tokens"].tolist(), [[102, 108, 104, 103, 109, 104, 106, 102]])      # 段ごとの音素表
        self.assertEqual(fed["acoustic"]["languages"].tolist(), [[0, 7, 7, 0, 7, 7, 7, 0]])                          # SP と cl は言語なし
        self.assertEqual([int(fed[n]["steps"]) for n in ("pitch", "variance", "acoustic")], [10, 40, 20])
        frames = fed["acoustic"]["f0"].shape[1]
        self.assertEqual(fed["acoustic"]["spk_embed"].shape, (1, frames, HIDDEN))
        self.assertEqual(fed["dur"]["spk_embed"].shape, (1, 8, HIDDEN))
        self.assertEqual([float(fed[n]["spk_embed"][0, 0, 0]) for n in ("dur", "pitch", "variance", "acoustic")], [0, 1, 2, 9])

    def test_missing_files_are_named(self):
        self.assertTrue(any("dsconfig.yaml" in f for f in DiffSingerVoice(self.root / "none", self.root / "v.onnx").missing_files()))
        many_languages(self.root)
        (self.root / "files/linguistic-pitch.onnx").unlink()
        voice = DiffSingerVoice(self.root)
        self.assertEqual([Path(f).name for f in voice.missing_files()], ["linguistic-pitch.onnx"])
        with self.assertRaises(DiffSingerNotInstalled):
            voice.phonemes_for("か")


if __name__ == "__main__":
    unittest.main()

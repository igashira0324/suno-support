"""mix_desk.py (ミキサーの計算と、画面に渡す音) と mix_takes.py (歌い直しの候補から選び直す) の確かめ。曲は使わず、作った音だけで (10 秒)。  server/venv test_mix_desk.py"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import comp
import mix_desk as md
import mix_engineer as me
import mix_takes

SR = 48000
LINES = [me.Line(100, 3.0, 5.0, "一行め", "Verse 1", "verse"), me.Line(101, 5.1, 7.0, "二行め", "Verse 1", "verse"), me.Line(200, 10.0, 12.0, "三行め", "Chorus", "chorus")]
LONG = 13.0


def noise(seed, level=0.1, seconds=LONG):
    return (np.random.default_rng(seed).standard_normal((2, int(seconds * SR))) * level).astype(np.float32)


class Blocks(unittest.TestCase):
    def setUp(self):
        self.blocks, self.edges = md.blocks_of(LINES, LONG)

    def test_tile_the_whole_song(self):
        """行ごと。歌が 2 秒より長く休む所は、別のブロック。すき間も重なりもない。"""
        self.assertEqual([(b.id, b.kind) for b in self.blocks], [("0", "rest"), ("100", "verse"), ("101", "verse"), ("101+", "rest"), ("200", "chorus")])
        self.assertEqual((self.blocks[0].start, self.blocks[-1].end), (0.0, LONG))
        for a, b in zip(self.blocks, self.blocks[1:]):
            self.assertEqual(a.end, b.start)
        self.assertEqual([b.label for b in self.blocks if b.kind == "rest"], ["前奏", "間奏"])

    def test_moves_from_block_to_block_inside_the_rest(self):
        """移り始めるのは歌い終わってから、移り終えるのは次の子音より前。続けて歌う行では、境目の短いあいだだけ。"""
        flat = [t for e in self.edges for t in e]
        self.assertEqual(flat, sorted(flat))
        (into, tight, away, back) = self.edges
        self.assertLessEqual(into[1], 3.0 - 0.1)
        self.assertLess(tight[1] - tight[0], 0.07)
        self.assertTrue(4.9 < tight[0] < tight[1] < 5.1)
        self.assertGreater(away[0], 7.0)
        self.assertLessEqual(back[1], 10.0 - 0.1)

    def test_a_song_without_a_long_intro(self):
        blocks, edges = md.blocks_of([me.Line(100, 0.5, 2.0, "あ", "Verse", "verse")], 3.0)
        self.assertEqual(([b.id for b in blocks], edges, blocks[0].start, blocks[0].end), (["100"], [], 0.0, 3.0))


class Moves(unittest.TestCase):
    def setUp(self):
        self.blocks, self.edges = md.blocks_of(LINES, LONG)

    def value(self, moves, key, at):
        return float(np.interp(at, *md.gain_line(md.clean(moves), key, self.blocks, self.edges)))

    def test_clean_keeps_only_what_moved(self):
        got = md.clean({"tracks": {"lead": {"gain": 0, "off": False}, "piano": {"gain": -3}, "drums": {"off": True, "gain": 0.04}}, "blocks": {"lead": {"100": 0, "101": 1.5}, "bass": {"200": 0}}, "takes": {"100": "x", "101": ""}})
        self.assertEqual(got, {"tracks": {"piano": {"gain": -3.0}, "drums": {"off": True}}, "blocks": {"lead": {"101": 1.5}}, "takes": {"100": "x"}})
        self.assertEqual(md.clean({}), md.nothing())
        self.assertEqual(md.clean(got), got)

    def test_refuses_what_makes_no_sense(self):
        for bad in ({"tracks": {"trumpet": {"gain": 1}}}, {"tracks": {"lead": {"gain": 7}}}, {"tracks": {"lead": {"gain": float("nan")}}}, {"tracks": {"lead": {"gain": "大きく"}}}, {"blocks": {"lead": {"100": -13}}},
                    {"blocks": {"lead": 3}}, {"tracks": []}, [], None):
            with self.assertRaises(md.Bad, msg=str(bad)):
                md.clean(bad)

    def test_gains(self):
        """トラックと行の分を足す。響きは、もとの歌に付いていく。消せば 0。"""
        moves = {"tracks": {"lead": {"gain": 2}, "space": {"gain": -1}, "bass": {"off": True}}, "blocks": {"lead": {"200": 3}}}
        db = lambda key, at: 20 * np.log10(self.value(moves, key, at))  # noqa: E731
        self.assertAlmostEqual(db("lead", 4.0), 2.0, places=6)
        self.assertAlmostEqual(db("lead", 11.0), 5.0, places=6)
        self.assertAlmostEqual(db("space", 11.0), 4.0, places=6)
        self.assertAlmostEqual(db("piano", 11.0), 0.0, places=6)
        self.assertEqual(self.value(moves, "bass", 11.0), 0.0)
        self.assertEqual(self.value({"tracks": {"lead": {"off": True}}}, "space", 4.0), 0.0)

    def test_apply(self):
        x = {"lead": noise(1), "piano": noise(2)}
        got = md.apply(x, md.clean({"blocks": {"lead": {"100": -6}}}), self.blocks, self.edges)
        self.assertIs(got["piano"], x["piano"])                                          # 動かしていないものは、1 サンプルも変わらない
        at = lambda t: int(t * SR)  # noqa: E731
        np.testing.assert_allclose(got["lead"][:, at(3.5):at(4.5)], x["lead"][:, at(3.5):at(4.5)] * 10 ** (-6 / 20), rtol=1e-5)
        np.testing.assert_array_equal(got["lead"][:, at(6):], x["lead"][:, at(6):])

    def test_told_in_words(self):
        got = md.told(md.clean({"tracks": {"lead": {"gain": 1}, "drums": {"off": True}}, "blocks": {"guitar": {"200": -2.5}}, "takes": {"101": "b"}}), self.blocks, {"101": [{"number": 1, "name": "a"}, {"number": 2, "name": "b"}]})
        self.assertEqual(got[:2], ["歌 +1 dB", "ドラムを消した"])
        self.assertIn("「三行め」 のギター −2.5 dB", got[2])
        self.assertIn("「二行め」 の歌を、2 番の候補に", got[3])

    def test_drops_what_is_no_longer_there(self):
        """歌詞や楽譜を直して、行や楽器や候補が変わったら、残っている分だけを使う。"""
        moves = md.clean({"tracks": {"lead": {"gain": 1}, "alto": {"gain": 1}}, "blocks": {"lead": {"100": 1, "900": 1}, "alto": {"100": 1}}, "takes": {"100": "old", "101": "b"}})
        got = md.fitting(moves, ["lead", "piano"], self.blocks, {"100": [{"name": "a"}], "101": [{"name": "b"}]})
        self.assertEqual(got, {"tracks": {"lead": {"gain": 1.0}}, "blocks": {"lead": {"100": 1.0}}, "takes": {"101": "b"}})


class Loudness(unittest.TestCase):
    def test_same_as_measuring_the_sum(self):
        """掛け合わせの表だけから、足した音を測ったのと同じ大きさが分かる。小さい所を除く決まりも同じ。"""
        import pyloudnorm
        x = {"lead": noise(1, 0.05), "piano": noise(2, 0.08), "bass": noise(3, 0.03)}
        x["piano"] = x["piano"] * 0.5 + x["lead"] * 0.7                                  # 互いに似た音 (掛け合わせの項が効く)
        x["lead"][:, :int(4 * SR)] *= 0.01
        blocks, edges = md.blocks_of(LINES, LONG)
        moves = md.clean({"tracks": {"lead": {"gain": 5}, "bass": {"off": True}}, "blocks": {"piano": {"200": -8, "101": 4}}})
        power = md.power_of(list(x.values()))
        at = (np.arange(len(power)) + 0.5) / 10
        gains = np.stack([np.interp(at, *md.gain_line(moves, k, blocks, edges)) for k in x], 1)
        whole = sum(md.apply(x, moves, blocks, edges).values())
        want = pyloudnorm.Meter(SR).integrated_loudness(whole.T.astype(np.float64))
        self.assertAlmostEqual(md.loudness(power, gains), want, delta=0.03)
        self.assertAlmostEqual(20 * np.log10(md.makeup(power, moves, list(x), blocks, edges)), md.LOUD - want, delta=0.03)

    def test_silence(self):
        x = [np.zeros((2, 3 * SR), np.float32)] * 2
        self.assertEqual(md.loudness(md.power_of(x), np.ones((30, 2))), -70.0)


class Kept(unittest.TestCase):
    """置いて、読む。"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "desk"
        self.tracks = {"lead": noise(1, 0.2), "space": noise(2, 0.02), "bass": noise(3, 0.3)}
        self.tracks["bass"][0, 1000] = 1.6                                               # 1 本だけだと、1 を超える所がある
        self.desk = md.write(self.folder, self.tracks, LINES, {"voice": 1}, {"100": [{"name": "a"}]}, {})

    def test_what_comes_back_is_what_was_put(self):
        desk = md.read(self.folder)
        self.assertEqual(json.loads(json.dumps(self.desk)), desk)
        self.assertEqual([t["key"] for t in desk["tracks"]], ["lead", "space", "bass"])
        self.assertEqual((desk["tracks"][1]["follow"], desk["tracks"][2]["group"], desk["frames"]), ("lead", "band", int(LONG * SR)))
        blocks, edges = md.blocks_in(desk)
        self.assertEqual((blocks, edges), md.blocks_of(LINES, LONG))
        n, got = len(self.tracks), []
        for k in range(7):
            data = np.frombuffer(md.sound(self.folder, desk, k), "<i2")
            got.append(data.reshape(n, 2, -1))
        whole = np.concatenate(got, 2) * desk["scale"] / 32768
        self.assertEqual(whole.shape[2], int(LONG * SR))                                  # 最後の半端なコマも
        np.testing.assert_allclose(whole, np.stack(list(self.tracks.values())), atol=1.5 * desk["scale"] / 32768)
        self.assertEqual(len(md.sound(self.folder, desk, 99)), 0)                         # 曲の終わりより先
        self.assertEqual(len(md.power(self.folder, desk)), 4 * int(LONG * 10) * 6)

    def test_replacing_leaves_nothing_behind(self):
        was = {p.name for p in self.folder.iterdir()}
        with mock.patch.object(md.time, "time_ns", return_value=10 ** 18):
            md.write(self.folder, self.tracks, LINES, {}, {}, {})
        now = {p.name for p in self.folder.iterdir()}
        self.assertEqual((was & now, len(now)), ({"desk.json"}, 5))

    def test_missing_or_broken(self):
        self.assertIsNone(md.read(self.folder / "nowhere"))
        (self.folder / self.desk["tracks"][0]["file"]).unlink()
        self.assertIsNone(md.read(self.folder))


SCREEN = Path(__file__).resolve().parents[2] / "src" / "features" / "song-vocal" / "mixer" / "moves.ts"
ASK = """
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
const [, file, folder] = process.argv, M = await import(pathToFileURL(file).href);
const desk = JSON.parse(readFileSync(`${folder}/desk.json`, 'utf8')), raw = readFileSync(`${folder}/power.${desk.stamp}.f32`), at = Array.from({ length: 130 }, (_, k) => k / 10 + 0.013);
const power = new Float32Array(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength));
let hand = M.setTrack(M.NOTHING, 'lead', { gain: 2 });                      // 画面で、つまみを動かしたときと同じ手順
hand = M.setTrack(M.setTrack(hand, 'space', { off: true }), 'bass', { gain: -4.5 });
hand = M.setBlock(M.setBlock(M.setBlock(hand, 'lead', '101', -3), 'bass', '200', 1), 'bass', '200', 0);
hand = M.setTake(desk, M.setTake(desk, hand, '100', 'b'), '101', 'a');       // 101 は、もともと a
hand = M.setTrack(M.setTrack(hand, 'space', { gain: 6 }), 'space', { off: false });
const asked = [M.NOTHING, hand, ...JSON.parse(readFileSync(0, 'utf8'))];
const only = M.playLines(desk, hand, new Set(['bass'])), both = M.playLines(desk, hand, new Set());
console.log(JSON.stringify({
    hand, swapped: M.swapped(desk, hand), count: M.countOf(hand),
    each: asked.map(moves => ({ makeup: M.makeup(desk, power, moves), gains: desk.tracks.map(t => at.map(x => M.valueAt(M.lineOf(desk, M.blockGains(desk, moves, t.key)), x))) })),
    lead: at.map(x => M.valueAt(both.lead, x)), take: at.map(x => M.valueAt(both.take, x)), only: Object.keys(only).filter(k => only[k].y.some(Boolean)),
}));
"""


@unittest.skipUnless(shutil.which("node"), "node が無い")
class BothSides(unittest.TestCase):
    """画面 (mixer/moves.ts) と仕上げ (mix_desk.py) が、同じ倍率と大きさを出す。片方だけを直すと、聴いたとおりに仕上がらなくなるので、画面の側もここで動かして比べる。"""

    def test_same_numbers(self):
        others = [md.clean(x) for x in ({"tracks": {"lead": {"off": True}}, "blocks": {"bass": {"0": 6, "101+": -12}}}, {"blocks": {"space": {"200": 3}, "lead": {"200": -7.3}}}, {"tracks": {"bass": {"off": True}, "space": {"off": True}}})]
        with tempfile.TemporaryDirectory() as temp:
            tracks = {"lead": noise(1, 0.05), "space": noise(2, 0.02), "bass": noise(3, 0.08)}
            desk = md.write(Path(temp), tracks, LINES, {}, {"100": [{"name": "a", "used": True}, {"name": "b", "used": False}], "101": [{"name": "a", "used": True}, {"name": "b", "used": False}]}, {})
            done = subprocess.run([shutil.which("node"), "--no-warnings", "--experimental-strip-types", "--input-type=module", "-e", ASK, str(SCREEN), temp], input=json.dumps(others), capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
            power = np.frombuffer(md.power(Path(temp), desk), "<f4").reshape(-1, 6)
        got = json.loads(done.stdout)
        self.assertEqual(got["hand"], {"tracks": {"lead": {"gain": 2}, "bass": {"gain": -4.5}, "space": {"gain": 6}}, "blocks": {"lead": {"101": -3}}, "takes": {"100": "b"}})
        self.assertEqual((md.clean(got["hand"]), got["swapped"], got["count"]), (got["hand"], {"100": "b"}, 5))
        blocks, edges = md.blocks_of(LINES, LONG)
        at = np.arange(130) / 10 + 0.013
        for moves, seen in zip([md.nothing(), md.clean(got["hand"]), *others], got["each"], strict=True):
            np.testing.assert_allclose(seen["gains"], [np.interp(at, *md.gain_line(moves, k, blocks, edges)) for k in tracks], atol=1e-9)
            self.assertAlmostEqual(seen["makeup"], md.makeup(power, moves, list(tracks), blocks, edges), places=6)
        lead, take = np.array(got["lead"]), np.array(got["take"])                         # 差しかえた行だけ、別の候補のほうで鳴らす。足すと、もとの折れ線
        np.testing.assert_allclose(lead + take, got["each"][1]["gains"][0], atol=1e-9)
        inside = (at > 3.0) & (at < 4.9)
        self.assertEqual((lead[inside].max(), take[~((at > 2.4) & (at < 5.1))].max()), (0.0, 0.0))
        self.assertEqual(got["only"], ["bass"])


class Takes(unittest.TestCase):
    """候補から選び直す。音は、候補ごとに違う雑音。"""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        for name, value in (("HERE", base), ("V3", base / "v3")):
            patch = mock.patch.object(mix_takes, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        import soundfile as sf
        self.sf, self.work = sf, base / "work" / "t"
        notes = {a.id: [{"line": a.id, "kana": "あ", "pitch": 69, "start": a.start, "end": a.end}] for a in LINES}
        put = lambda path, what: (path.parent.mkdir(parents=True, exist_ok=True), path.write_text(json.dumps(what), encoding="utf-8"))  # noqa: E731
        put(base / "v3" / "fs_t" / "vc" / "score.json", {"sections": [{"notes": [x for ns in notes.values() for x in ns]}]})
        self.sung = {name: noise(k, 0.1) for k, name in enumerate(("t1", "t2", "t3"), 1)}
        for name, x in self.sung.items():
            for a, b in ((0, 2.9), (7.1, 9.9), (12.1, LONG)):
                x[:, int(a * SR):int(b * SR)] = 0
        self.sung["best_vc"] = np.concatenate([self.sung["t1"][:, :int(8.5 * SR)], self.sung["t2"][:, int(8.5 * SR):]], 1)
        for k, (name, x) in enumerate(self.sung.items(), 1):
            (self.work / name).mkdir(parents=True)
            sf.write(str(self.work / name / "render.wav"), x.T, SR, subtype="PCM_24")
            np.save(self.work / name / "render.f0.npy", np.full(int(LONG * 100), 440.0 * (1.1 if k == 3 else 1.0)))
            if name != "best_vc":
                for model in ("small", "large-v3-turbo"):
                    put(self.work / name / f"comp_{model}.json", {"cer": 0, "lines": [{"line": a.id, "want": "あいう", "heard": "あいえ", "text": "あいえ", "err": int(k == 2)} for a in LINES]})
        put(self.work / "best_vc" / "job.json", {"mode": "voice", "voice": "vc", "takes": ["t1", "t2", "t3"], "chosen": {"100": 0, "101": 0, "200": 1}})
        put(self.work / "best_vc" / "judge.json", {"words_mix": {m: {"cer": 0.1, "lines": [{"line": a.id, "want": "あいう", "heard": "あいう", "text": "あいう", "err": 0} for a in LINES]} for m in ("small", "large-v3-turbo")}})

    def test_lists_what_can_be_chosen(self):
        got = mix_takes.choices("t", "best_vc")
        self.assertEqual(set(got), {"100", "101", "200"})
        self.assertEqual([(x["number"], x["used"]) for x in got["200"]], [(1, False), (2, True), (3, False)])
        self.assertEqual([x["wrong"] for x in got["100"]], [0, 1, 0])
        self.assertEqual([x["off"] for x in got["100"]], [0.0, 0.0, 1.0])                  # t3 は、1.6 半音高い
        (self.work / "t2" / "render.wav").unlink()                                        # いま使っている候補が残っていなければ、その行は選び直せない
        self.assertEqual(set(mix_takes.choices("t", "best_vc")), {"100", "101"})
        self.assertEqual(mix_takes.choices("t", "t1"), {})

    def test_replaces_only_that_line(self):
        name = mix_takes.build("t", "best_vc", {"101": "t3", "200": "t2"}, "hand_v6")     # 200 は、もう t2
        self.assertEqual(name, "hand_v6")
        got = self.sf.read(str(self.work / name / "render.wav"), always_2d=True, dtype="float32")[0].T
        was, new = self.sung["best_vc"], self.sung["t3"]
        at = lambda a, b: (slice(None), slice(int(a * SR), int(b * SR)))  # noqa: E731
        np.testing.assert_allclose(got[at(0, 4.9)], was[at(0, 4.9)], atol=1e-6)
        np.testing.assert_allclose(got[at(5.2, 7.0)], new[at(5.2, 7.0)], atol=1e-6)
        np.testing.assert_allclose(got[at(9.9, LONG)], was[at(9.9, LONG)], atol=1e-6)
        f0 = np.load(self.work / name / "render.f0.npy")
        self.assertEqual((f0[400], round(f0[600]), f0[1100]), (440.0, 484, 440.0))
        job = json.loads((self.work / name / "job.json").read_text(encoding="utf-8"))
        self.assertEqual((job["voice"], job["chosen"], job["picks"]), ("vc", {"100": 0, "101": 2, "200": 1}, {"101": "t3"}))
        words = json.loads((self.work / name / "judge.json").read_text(encoding="utf-8"))["words_mix"]
        self.assertEqual({m: (x["cer"], len(x["lines"])) for m, x in words.items()}, {"small": (0.0, 3), "large-v3-turbo": (0.0, 3)})

    def test_nothing_to_replace(self):
        for picks in ({}, {"100": "t1"}, {"999": "t2"}, {"100": "gone"}):
            self.assertEqual(mix_takes.build("t", "best_vc", picks, "hand_v6"), "best_vc")
            self.assertFalse((self.work / "hand_v6").exists())

    def test_join(self):
        """替わらない所は、1 サンプルも変わらない。替わる所は、休みの中。"""
        lines = {a.id: [{"start": a.start, "end": a.end}] for a in LINES}
        x = [self.sung["t1"], self.sung["t2"]]
        out, cuts = comp.join(x, [0, 0, 0], lines)
        np.testing.assert_array_equal(out, x[0])
        self.assertEqual(cuts, [])
        out, cuts = comp.join(x, [0, 0, 1], lines)
        (cut, k), = cuts
        self.assertEqual(k, 1)
        self.assertTrue(7.0 * SR < cut < 10.0 * SR)
        np.testing.assert_array_equal(out[:, :int(6.9 * SR)], x[0][:, :int(6.9 * SR)])
        np.testing.assert_array_equal(out[:, int(10.1 * SR):], x[1][:, int(10.1 * SR):])


if __name__ == "__main__":
    unittest.main()

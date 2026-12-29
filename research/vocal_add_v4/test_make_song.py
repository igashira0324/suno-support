"""make_song.py・balance.py の確かめ。工程の並び、続きからの再開、失敗と中止、コーラスの鳴らし方。数秒で終わる。  server/venv test_make_song.py"""
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import numpy as np
import soundfile as sf

import balance
import make_song as ms
import more_takes


class Folder(unittest.TestCase):
    """作業フォルダを一時の場所に移して動かす。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.before = ms.HERE, ms.OLD
        ms.HERE, ms.OLD = base / "v4", base / "v3"
        self.song = base / "a.wav"
        self.song.write_bytes(b"x" * 10)
        ms.set_source("t", self.song, "[Verse 1]\nあ")

    def tearDown(self):
        ms.HERE, ms.OLD = self.before
        self.temp.cleanup()


class Steps(Folder):
    def test_every_step_follows_what_it_needs(self):
        for version in ms.VERSIONS:
            for chorus in (True, False):
                seen = set()
                for s in ms.steps_of("t", version, chorus):
                    self.assertTrue(set(s.needs) <= seen, (version, chorus, s.key))
                    self.assertNotIn(s.key, seen)
                    self.assertTrue(s.makes and s.lane in ("gpu", "cpu"))
                    seen.add(s.key)
        self.assertIn(ms.DEFAULT_VERSION, ms.VERSIONS)

    def test_the_choir_is_picked_from_the_resung_lines_too(self):
        by = {s.key: s for s in ms.steps_of("t", 6)}
        self.assertEqual(by["pick_flow"].needs, ("fill_flow",))
        for part, chain in zip(("alto", "soprano"), by["pick_flow"].chains):
            for command in chain[:4]:
                self.assertEqual([x for x in command if x.startswith("flow_") and x[-1].isdigit()], [f"flow_{part}_{x}" for x in ("1", "2", "3", "fill1", "fill2")])
        self.assertIn("flash_words.py", " ".join(by["clean_flow"].chains[0][-1]))                       # できたコーラスの言葉も、聞き取っておく

    def test_songs_made_before_keep_their_choir(self):
        """コーラスを 1 文字ずつ拍に合わせるのは、この直しから後に作り始めた曲だけ。前からある曲は、続きを作っても、前の声のまま。"""
        known = ms.source_file("t")
        self.assertEqual(ms.method_of("t"), ms.METHOD)
        steps = {s.key: s for s in ms.steps_of("t", 6)}
        for part, score, chain in zip(("alto", "soprano"), ("low_flow", "high_flow"), steps["pick_flow"].chains):
            self.assertTrue(chain[-1][-8].endswith("line_up.py"))
            self.assertEqual(chain[-1][-7:], ("t", "--score", score, f"flow_{part}At", f"flow_{part}Bt", "--tail", "l"))
        self.assertEqual([c[c.index("--of") + 1] for c in steps["clean_flow"].chains[0][:4]], [f"flow_{p}{x}l" for p in ("alto", "soprano") for x in "AB"])
        self.assertEqual({p.parent.name for p in steps["pick_flow"].makes}, {f"flow_{p}{x}l" for p in ("alto", "soprano") for x in "AB"})

        given = ms.read(known)
        del given["method"]                                                                  # 版を書いていなかったころの曲
        ms.write(known, given)
        before = {s.key: s for s in ms.steps_of("t", 6)}
        self.assertFalse(any("line_up.py" in " ".join(c) for chain in before["pick_flow"].chains for c in chain))
        self.assertEqual([c[c.index("--of") + 1] for c in before["clean_flow"].chains[0][:4]], [f"flow_{p}{x}t" for p in ("alto", "soprano") for x in "AB"])
        ms.set_source("t", self.song, "[Verse 1]\nい")                                        # 歌詞を直しても、作り方の版は変わらない
        self.assertEqual((ms.method_of("t"), ms.steps_of("t", 6)[0].chains), (1, before["split"].chains))
        ms.set_source("new", self.song, None)                                                # 歌詞を書く前に旋律だけを見た曲は、作るときの版になる
        ms.set_source("new", self.song, "[Verse 1]\nあ")
        self.assertEqual(ms.method_of("new"), ms.METHOD)

    def test_blurred_choir_lines_are_mended_before_the_mix(self):
        """雑音を取ったあとの声を直してから混ぜる。コーラスの無い曲には、この工程も無い。"""
        by = {s.key: s for s in ms.steps_of("t", 6, who="pro")}
        self.assertEqual(by["mend_flow"].needs, ("clean_flow",))
        self.assertIn("mend_flow", by["mix_song_v6_pro"].needs)
        self.assertFalse(any(s.key.startswith("mend") for s in ms.steps_of("t", 6, False)))

    def test_versions_share_the_common_steps(self):
        keys = lambda v: {s.key for s in ms.steps_of("t", v)}  # noqa: E731
        self.assertTrue({"split", "read", "plan", "choose", "choir_loose", "clean_loose"} <= keys(3) & keys(4))
        self.assertTrue(keys(5).isdisjoint({"choir_loose", "sing_loose_e"}))
        self.assertEqual(keys(6) & keys(5), {"split", "read", "plan", "choose"})                        # つなげる置き方は、楽譜から先が別
        self.assertFalse(any("choir" in k or "clean" in k for k in {s.key for s in ms.steps_of("t", 5, False)}))

    def test_a_character_only_adds_to_the_end(self):
        """歌声を替えても、標準の歌声の版と同じ工程を使う (標準の版があれば、足した 5 つだけを動かす)。標準の版の工程は、1 つも変わらない。"""
        for chorus in (True, False):
            usual, own = ms.steps_of("t", 6, chorus), ms.steps_of("t", 6, chorus, "zundamon")
            keys = {s.key for s in usual}
            self.assertEqual([s.key.split("_")[0] for s in own if s.key not in keys], ["char", "words", "mix", "check", "ai"])
            self.assertEqual([(s.key, ms.commands_of(s), s.needs, s.makes) for s in own if s.key in keys], [(s.key, ms.commands_of(s), s.needs, s.makes) for s in usual[:-3]])
            self.assertEqual("--doubles" in " ".join(own[-5].chains[0][0]), chorus)
            seen = set()
            for s in own:
                self.assertTrue(set(s.needs) <= seen, s.key)
                seen.add(s.key)
        names = {ms.files_of("t", 6, c, who)["mix"].name for c in (True, False) for who in ("", *ms.SINGERS)}
        self.assertEqual(len(names), 2 * (1 + len(ms.SINGERS)))
        self.assertIn("a_t_v6_zundamon.mp3", names)

    def test_the_usual_finish_is_the_ai_mix(self):
        """元の伴奏の版は、どれも最後に AI ミックスで仕上げる。それだけができなくても、できた曲は渡す。伴奏を作り直した版は、作るときから同じ手順で混ぜてあるので、要らない。"""
        for version in ms.VERSIONS:
            for chorus, who in ((True, ""), (False, "pro"), (True, "zundamon")):
                last, name = ms.steps_of("t", version, chorus, who)[-1], ms.out_name(version, chorus, who)
                self.assertEqual((last.key, last.needs, last.lane, last.extra), (f"ai_{name}", (f"mix_{name}",), "cpu", True))
                self.assertEqual({(p.parent.name, p.name) for p in last.makes}, {(f"{name}_ai", x) for x in ("render.wav", "vocals.wav", "check.json")})
                self.assertEqual(last.chains[0][0][-4:], ("t", "--of", name, "--keep"))
        self.assertFalse([s.key for s in ms.steps_of("t", 6, True, "pro", "rock") if s.extra])

    def test_a_new_backing_only_adds_to_the_end(self):
        """伴奏を作り直しても、歌は元の伴奏の版と同じ工程を使う (元の版があれば、足した 4 つだけを動かす)。混ぜるのは、歌と新しい伴奏の両方ができてから。"""
        for chorus in (True, False):
            for who in ("", "husky", "zundamon"):
                usual, own = ms.steps_of("t", 6, chorus, who), ms.steps_of("t", 6, chorus, who, "rock2")
                plain = lambda steps: [(s.key, ms.commands_of(s), s.needs, s.makes) for s in steps]  # noqa: E731
                self.assertEqual(plain(own[:-4]), plain(usual[:-2]))
                self.assertEqual([s.key.split("_")[0] for s in own[-4:]], ["band", "bandpick", "join", "check"])
                self.assertEqual(own[-4].needs, ("score_flow",))
                self.assertEqual(own[-2].needs, (usual[-3].key, own[-3].key))
                self.assertIn(ms.out_name(6, chorus, who), own[-2].chains[0][0])
        again, other = ({s.key: s for s in ms.steps_of("t", v, True, "", b)} for v, b in ((6, "rock"), (5, "rock2")))
        self.assertTrue({"band_flow_rock", "bandpick_flow_rock"} <= set(again) and {"band_words_rock2"} <= set(other))      # 演奏は、歌詞の置き方と編成ごとに別
        self.assertRaises(ms.Failed, ms.steps_of, "t", 6, True, "", "jazz")

    def test_adding_the_original_performance_does_not_play_again(self):
        """元の演奏も重ねる版は、同じ演奏を使い、混ぜる所から分かれる。"""
        plain, own = ({s.key: s for s in ms.steps_of("t", 6, True, "pro", band)} for band in ("rock2", "rock2_own"))
        self.assertEqual((set(own) - set(plain), set(plain) - set(own)), ({"join_song_v6_pro_rock2_own", "check_song_v6_pro_rock2_own"}, {"join_song_v6_pro_rock2", "check_song_v6_pro_rock2"}))
        for key in set(own) & set(plain):
            self.assertEqual((ms.commands_of(own[key]), own[key].makes), (ms.commands_of(plain[key]), plain[key].makes), key)
        with_it, without = (steps[key].chains[0][0] for steps, key in ((own, "join_song_v6_pro_rock2_own"), (plain, "join_song_v6_pro_rock2")))
        self.assertIn("--keep", with_it)
        self.assertNotIn("--keep", without)
        self.assertTrue(all(isinstance(x, str) for x in with_it))

    def test_the_name_says_what_was_made(self):
        kinds = [(v, c, who, band) for v in ms.VERSIONS for c in (True, False) for who in ("", *ms.SINGERS) for band in ("", *ms.BANDS, "rock2", "rock_own", "rock2_own")]
        self.assertEqual([ms.named(ms.out_name(*k)) for k in kinds], kinds)
        self.assertEqual(len({ms.files_of("t", *k)["mix"].name for k in kinds}), len(kinds))
        self.assertEqual({ms.named(x) for x in ("song_v2", "song_vx", "song_v6_jazz", "song_v6_old", "song_v6_solo_pro", "song_v6_own", "song_v6_rock_own_own", "comp_flow_e", "song")}, {None})
        self.assertEqual([ms.singer_of(x).credit for x in ("", "husky", "zundamon")], ["歌:コシラズ", "歌:コシラズ", "VOICEVOX:ずんだもん"])      # 標準の歌声も、コシラズの歌から作る

    def test_a_designed_voice_only_changes_the_sample(self):
        """作った声は、声の見本を替えて、標準の歌声と同じ工程を通す。伴奏・楽譜・合成・コーラスは、標準の歌声と共通。キャラクターは、標準の歌ができてから VOICEVOX が歌う。"""
        self.assertFalse(set(ms.DESIGNS) & set(ms.CHARACTERS))
        plain, husky, metan = ({s.key: s for s in ms.steps_of("t", 6, True, who)} for who in ("", "husky", "metan"))
        self.assertEqual(set(husky) - set(plain), {f"{k}_husky_flow_e" for k in ("voice", "takes", "comp", "more")} | {f"{k}_song_v6_husky" for k in ("mix", "check", "ai")})
        self.assertEqual(set(plain) - set(husky), {f"{k}_flow_e" for k in ("voice", "takes", "comp", "more")} | {f"{k}_song_v6" for k in ("mix", "check", "ai")})
        like = lambda steps, key: Path(steps[key].chains[0][0][steps[key].chains[0][0].index("--like") + 1]).name  # noqa: E731
        self.assertEqual((like(plain, "voice_flow_e"), like(husky, "voice_husky_flow_e")), ("lead.wav", "husky.wav"))
        self.assertEqual(husky["voice_husky_flow_e"].needs, plain["voice_flow_e"].needs)
        self.assertLessEqual(set(plain) - {"mix_song_v6", "check_song_v6", "ai_song_v6"}, set(metan))

    def test_a_new_sample_redoes_the_voice(self):
        """声の見本を作り直したら、その声の工程だけをやり直す。標準の歌声の曲は、作り直しにならない。"""
        here = Path(self.song).parent
        seal = lambda who: {s.key: s.seal for s in ms.steps_of("t", 6, True, who)}[f"voice_{who + '_' if who else ''}flow_e"]  # noqa: E731
        with mock.patch.object(ms, "VOICES", here):
            seen = []
            for body in (b"x", b"y"):
                for name in ("husky", "lead"):
                    (here / f"{name}.wav").write_bytes(body)
                seen.append((seal("husky"), seal("")))
        self.assertNotEqual(seen[0][0], seen[1][0])
        self.assertEqual((seen[0][1], seen[1][1]), ("", ""))

    def test_says_why_a_voice_is_missing(self):
        """作った声に要るのは声の見本、キャラクターに要るのは VOICEVOX。"""
        here = Path(self.song).parent
        for name in ms.DESIGNS:
            (here / f"{name}.wav").write_bytes(b"x")
        with mock.patch.object(ms, "VOICES", here), mock.patch.object(ms, "ENGINE", Path("no.exe")):
            self.assertEqual([who for who in ms.SINGERS if ms.no_voice(who)], list(ms.CHARACTERS))
            (here / "husky.wav").unlink()
            self.assertIn("husky.wav", ms.no_voice("husky"))

    def test_new_words_redo_only_what_uses_them(self):
        steps = ms.steps_of("t", 5)
        for s in steps:
            for p in s.makes:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("{}")
        self.assertEqual(len(ms.adopt("t", steps)), len(steps))
        ms.set_source("t", self.song, "\n[Verse 1]\nあ\n")                                    # 前後の改行だけの違いは、同じ歌詞
        self.assertEqual(len(ms.finished("t", ms.steps_of("t", 5))), len(steps))
        ms.set_source("t", self.song, "[Verse 1]\nい")
        self.assertEqual(ms.finished("t", ms.steps_of("t", 5)), {"split", "read"})

    def test_one_name_keeps_one_instrumental(self):
        other = self.song.with_name("b.wav")
        other.write_bytes(b"y")
        for bad in (lambda: ms.set_source("t", other, "あ"), lambda: ms.set_source("だめ", self.song, "あ"), lambda: ms.set_source("u", self.song, " "),
                    lambda: ms.set_source("u", self.song.with_name("no.wav"), "あ")):
            self.assertRaises(ms.Failed, bad)

    def test_another_key_starts_with_a_moved_copy(self):
        """キーを変えた曲は、写しを作る工程から始まり、あとは写しを伴奏として使う。変えない曲の工程は、1 つも変わらない。"""
        plain = ms.steps_of("t")
        self.assertNotIn("key", {s.key for s in plain})
        ms.set_source("low", self.song, "[Verse 1]\nあ", key=-6)
        given, steps = ms.read(ms.source_file("low")), ms.steps_of("low")
        self.assertEqual((Path(given["original"]), Path(given["instrumental"]).name, given["key"]), (self.song.resolve(), "instrumental_key-6.wav", -6))
        self.assertEqual((steps[0].key, steps[0].title, steps[0].makes), ("key", "キーを 6 半音下げる", (Path(given["instrumental"]),)))
        self.assertEqual([s.key for s in steps if "key" in s.needs], ["split", "read"])
        self.assertEqual([s.key for s in steps[1:]], [s.key for s in plain])
        self.assertNotEqual(ms.seals("low")[0], ms.seals("t")[0])
        self.assertEqual(ms.files_of("low", 6, True)["mix"].name, "a_low_key-6_v6.mp3")
        for bad in (lambda: ms.set_source("low", self.song, "あ"), lambda: ms.set_source("low", self.song, "あ", key=3), lambda: ms.set_source("high", self.song, "あ", key=7)):
            self.assertRaises(ms.Failed, bad)
        ms.set_source("low", self.song, "[Verse 1]\nい", key=-6)                            # 歌詞は直せる
        ms.set_source("low", self.song, None)

    def test_a_backing_off_pitch_is_lined_up_with_the_voice(self):
        """基準の高さが大きくずれた伴奏だけ、はじめの工程でそろえる。前に作った曲は、作り方を変えない。"""
        with mock.patch.object(ms, "off_by", return_value=17) as asked:
            ms.set_source("piano", self.song, "[Verse 1]\nあ")
            ms.set_source("piano", self.song, "[Verse 1]\nい")                              # 歌詞を直しても、測り直さない
            ms.set_source("t", self.song, "[Verse 1]\nう")                                  # 前からある曲
            ms.set_source("low", self.song, "[Verse 1]\nあ", key=-6)                        # キーを変えるときは、その工程がいっしょに直す
            ms.set_source("new", self.song, None)
            self.assertEqual(asked.call_count, 1)
            ms.set_source("new", self.song, "[Verse 1]\nあ")                                # 歌詞の無いうちに見た曲は、作るときに測る
        self.assertEqual([ms.read(ms.source_file(t)).get("off", 0) for t in ("piano", "t", "low", "new")], [17, 0, 0, 17])
        given, steps = ms.read(ms.source_file("piano")), ms.steps_of("piano")
        self.assertEqual((Path(given["original"]), Path(given["instrumental"]).name), (self.song.resolve(), "instrumental_440.wav"))
        self.assertEqual((steps[0].key, steps[0].title, steps[0].makes), ("key", "伴奏の高さを 17 セント下げて、歌とそろえる", (Path(given["instrumental"]),)))
        self.assertEqual(steps[0].chains[0][0][-5:], (given["original"], "--steps", "0", "--out", given["instrumental"]))
        self.assertEqual([s.key for s in steps if "key" in s.needs], ["split", "read"])
        self.assertEqual([s.key for s in steps[1:]], [s.key for s in ms.steps_of("t")])
        self.assertEqual(ms.files_of("piano", 6, True)["mix"].name, "a_piano_v6.mp3")

    def test_how_far_off_the_backing_is(self):
        t = np.arange(48000 * 6) / 48000
        for cents, said in ((17, 17), (4, 0), (-25, -25)):                                  # 10 セントより小さいずれは、そのまま
            path = self.song.with_name(f"c{cents}.wav")
            sf.write(str(path), sum(0.1 * np.sin(2 * np.pi * 220 * 2 ** ((k + cents / 100) / 12) * t) for k in (0, 3, 7, 12)), 48000)
            self.assertAlmostEqual(ms.off_by(path), said, delta=1)
        self.assertEqual(ms.off_by(self.song), 0)                                           # 読めないファイル

    def test_a_song_can_be_looked_at_before_its_words_are_written(self):
        ms.set_source("new", self.song, None, title="題")
        with self.assertRaisesRegex(ms.Failed, "歌詞が、まだありません"):
            ms.steps_of("new")
        ms.set_source("new", self.song, "[Verse 1]\nあ")
        self.assertTrue(ms.steps_of("new"))
        ms.set_source("new", self.song, None)                                             # もう一度見ても、書いた歌詞は消えない
        self.assertEqual(ms.read(ms.source_file("new"))["lyrics"], "[Verse 1]\nあ")

    def test_names_people_can_read(self):
        name = lambda task, title: (ms.write(ms.source_file(task), {"title": title}), ms.files_of(task, 5, True)["mix"].name)[1]  # noqa: E731
        self.assertEqual(name("sv_0123456789ab", "夏の歌: 1/2"), "夏の歌_1_2_01234567_v5.mp3")
        self.assertEqual(name("natsu", "natsu"), "natsu_v5.mp3")
        self.assertEqual(name("natsu", "夏の歌"), "夏の歌_natsu_v5.mp3")

    def test_the_song_before_is_being_played(self):
        """前のできあがりを再生中で置き替えられないときは、どうすればよいかを伝える。"""
        made = ms.HERE / "work" / "t" / "song_v5"
        made.mkdir(parents=True)
        for name in ("render.wav", "vocals.wav"):
            (made / name).write_bytes(b"new")
        with mock.patch.object(ms, "OUTPUTS", Path(self.temp.name) / "out"), mock.patch.object(ms.time, "sleep"):
            old = ms.files_of("t", 5, True)["mix"]
            old.parent.mkdir()
            old.write_bytes(b"old")
            os.utime(old, (1000, 1000))
            with mock.patch.object(Path, "replace", side_effect=PermissionError), self.assertRaisesRegex(ms.Failed, "再生を止めて"):
                ms.export("t", 5)
            self.assertEqual(old.read_bytes(), b"old")

    def test_the_outlook_warns_before_the_long_steps(self):
        """楽譜の時点で旋律の項目に届きそうになければ、GPU の工程の前に、合わない区間を添えて知らせる。"""
        score = ms.OLD / "work" / "fs_t" / "lead_words" / "score.json"
        self.assertEqual(ms.outlook("t", 5), "")                                          # 楽譜がまだ
        ms.write(score, {"match": {"all": 0.96, "parts": [["Verse 1", 17.5, 0.99], ["Chorus", 52.4, 0.85]]}})
        self.assertEqual(ms.outlook("t", 5), "")                                          # 1 つの区間が少し低いだけなら、知らせない
        ms.write(score, {"match": {"all": 0.75, "parts": [["Verse 1", 17.5, 0.97], ["Chorus", 52.4, 0.70], ["Chorus", 69.98, 0.62], ["Outro", 165.0, 0.95]]}})
        self.assertRegex(ms.outlook("t", 5), "65% ほど.*低いのは 0:52 Chorus（61%）、1:09 Chorus（54%） で、文字の数")
        self.assertEqual(ms.outlook("t", 3), "")                                          # 3 番の楽譜は別
        ms.write(score, {"sections": []})                                                 # 前のプログラムで書いた楽譜
        self.assertEqual(ms.outlook("t", 5), "")

    def test_reading_and_writing_at_the_same_moment(self):
        """画面が様子を見に来た一瞬と重なっても、記録は書けて、読める (Windows では、そのままだと PermissionError になる)。"""
        path, until, seen = ms.steps_folder("t") / "x.json", time.time() + 1.0, []
        ms.write(path, {"n": 0})

        def look() -> None:
            while time.time() < until:
                seen.append(ms.read(path)["n"])
                time.sleep(0.001)
        with ThreadPoolExecutor(2) as pool:
            eyes = [pool.submit(look) for _ in range(2)]
            n = 0
            while time.time() < until:
                n += 1
                ms.write(path, {"n": n})
                time.sleep(0.001)
            for eye in eyes:
                eye.result()                                                           # 読む側でまちがいが起きていれば、ここで出る
        self.assertGreater(len(seen), 50)
        self.assertEqual((ms.read(path), [p.name for p in path.parent.iterdir()]), ({"n": n}, ["x.json"]))

    def test_short_notes_lower_the_forecast(self):
        """音から音へ移る時間は 1 音ごとにほぼ同じなので、短い音の多い区間ほど、時間での一致は下がる。歌詞が合っていれば、知らせない。"""
        notes = lambda start, length, n: [{"start": start + k * length, "end": start + (k + 1) * length, "kana": "あ"} for k in range(n)]  # noqa: E731
        score = {"match": {"all": 0.98, "parts": [["Verse 1", 10.0, 1.0], ["Chorus", 20.0, 0.96]]}, "sections": [{"notes": notes(9.95, 0.4, 10)}, {"notes": notes(20.0, 0.16, 40)}]}
        ms.write(ms.OLD / "work" / "fs_t" / "lead_words" / "score.json", score)
        found = ms.forecast("t", 5)
        self.assertEqual([(place, round(share, 2)) for place, share in found.parts], [("0:10 Verse 1", 0.90), ("0:20 Chorus", 0.72)])
        self.assertEqual((round(found.whole, 2), found.score, ms.outlook("t", 5)), (0.79, 0.98, ""))
        score["match"]["all"] = 0.85                                                      # 歌詞も合っていない
        ms.write(ms.OLD / "work" / "fs_t" / "lead_words" / "score.json", score)
        self.assertIn("文字の数", ms.outlook("t", 5))
        ms.write(ms.OLD / "work" / "fs_t" / "lead_words" / "score.json", {**score, "edited": {"changed": 3}})            # OpenUtau で直した楽譜。歌詞のせいにしない
        self.assertRegex(ms.outlook("t", 5), "^直した楽譜では、主旋律と.*わざと離したのなら")
        self.assertNotIn("文字の数", ms.outlook("t", 5))

    def test_the_number_asked_before_is_kept(self):
        """番号を書かずに続きを頼まれたら、前と同じ番号で作る。標準の番号を変えたあとでも、途中の曲が別の番号に変わらない。"""
        self.assertEqual(ms.wanted("t"), (ms.DEFAULT_VERSION, True, "", ""))
        ms.write(ms.steps_folder("t") / ms.WANTED, {"version": 3, "chorus": False})        # 歌声や伴奏を選べるようになる前の記録
        self.assertEqual(ms.wanted("t"), (3, False, "", ""))
        ms.write(ms.steps_folder("t") / ms.WANTED, {"version": 6, "chorus": True, "who": "zundamon", "band": "rock2"})
        self.assertEqual(ms.wanted("t"), (6, True, "zundamon", "rock2"))
        ms.write(ms.steps_folder("t") / ms.WANTED, {"version": 99, "chorus": True, "who": "nobody", "band": "jazz"})       # 無くなった番号・歌声・編成
        self.assertEqual(ms.wanted("t"), (ms.DEFAULT_VERSION, True, "", ""))

    def test_only_what_a_step_needs(self):
        steps = ms.steps_of("t", 5)
        self.assertEqual([s.key for s in ms.only(steps, "score")], ["split", "read", "plan", "choose", "score_words"])
        self.assertEqual([s.key for s in ms.only(steps, "plan")], ["read", "plan"])
        self.assertEqual([s.key for s in steps if s not in ms.only(steps, "check")], ["ai_song_v5"])
        self.assertEqual([s.key for s in steps if s not in ms.only(steps, "ai")], ["check_song_v5"])
        self.assertRaises(ms.Failed, ms.only, steps, "scores")

    def test_the_song_before_is_kept(self):
        """作り直しても、前のできあがりは残る。混ぜ直していなければ、書き出しをくり返さない。"""
        made = ms.HERE / "work" / "t" / "song_v5"
        made.mkdir(parents=True)

        def convert(command, **more):
            Path(command[-1]).write_bytes(Path(command[command.index("-i") + 1]).read_bytes())

        def mix(text, later):
            for name in ("render.wav", "vocals.wav"):
                (made / name).write_bytes(text)
                os.utime(made / name, (time.time() + later,) * 2)
        with mock.patch.object(ms, "OUTPUTS", ms.HERE / "out"), mock.patch.object(ms.subprocess, "run", convert):
            mix(b"first", -5)
            for _ in range(2):                                                            # 2 回目は、もう書き出してある
                ms.export("t", 5)
                self.assertEqual(len(list(ms.OUTPUTS.iterdir())), 3)
            mix(b"second", 5)                                                             # 書き出したあとに、混ぜ直した
            self.assertEqual({p.read_bytes() for p in ms.export("t", 5).values()}, {b"second"})
        old = [p for p in (ms.HERE / "out").iterdir() if p.read_bytes() == b"first"]
        self.assertEqual(len(old), 3)
        self.assertTrue(all(ms.re.search(r"_v5(_vocals)?_\d{4}-\d{4}\.(mp3|wav)$", p.name) for p in old), old)

    def test_slow_steps_are_named(self):
        step = ms.Step("a", "歌う", "gpu", 6.0, ())
        self.assertEqual(ms.pace(step, 200, 0.5), ("3.3 分 (めやす 3.0 分)", False))
        said, slow = ms.pace(step, 490, 0.5)
        self.assertTrue(slow)
        self.assertIn("めやす 3.0 分の 2.7 倍。遅い", said)
        self.assertEqual(ms.pace(step._replace(minutes=0.3), 60, 1.0), ("1.0 分", False))         # 短い工程は比べない

    def test_time_left(self):
        make = lambda key, lane, minutes, *needs: ms.Step(key, key, lane, minutes, (), needs)  # noqa: E731
        steps = [make("a", "gpu", 2), make("b", "cpu", 5, "a"), make("c", "gpu", 4, "a"), make("d", "cpu", 1, "b", "c")]
        self.assertEqual(ms.minutes_left(steps, set(), {}), 8)                        # a 2 + b 5 (その裏で c) + d 1
        self.assertEqual(ms.minutes_left(steps, {"a"}, {"b": 3.0}), 5)                # b はあと 2、c は 4、そのあと d
        self.assertEqual(ms.minutes_left(steps, {"a", "b", "c", "d"}, {}), 0)


class Running(Folder):
    """本物の代わりに、小さな Python を動かす。"""

    def runner(self, *steps, **more) -> ms.Runner:
        run = ms.Runner("t", **more)
        run.steps = list(steps)
        self.said = []
        run.say = self.said.append
        return run

    def step(self, key: str, code: str, *needs, lane: str = "cpu", chains: int = 1) -> ms.Step:
        made = ms.HERE / "work" / "t" / f"{key}.txt"
        made.parent.mkdir(parents=True, exist_ok=True)
        text = f"import sys, time, os; from pathlib import Path; made = Path({str(made)!r}); {code}"
        return ms.Step(key, key, lane, 1, tuple(((sys.executable, "-c", text),) for _ in range(chains)), needs, (made,))

    def test_runs_in_order_and_continues_from_there(self):
        write = "made.write_text(str(time.time()))"
        steps = self.step("a", write), self.step("b", write, "a", lane="gpu"), self.step("c", write, "a", chains=2), self.step("d", write, "b", "c")
        self.runner(*steps).run()
        done = [e["step"] for e in self.said if e["what"] == "done"]
        self.assertEqual((done[0], done[-1], set(done)), ("a", "d", set("abcd")))
        self.assertAlmostEqual(self.said[-1]["progress"], 100)
        self.runner(*steps).run()
        self.assertEqual([e["what"] for e in self.said], ["start"])                   # 済んでいれば何もしない
        steps[2].makes[0].unlink()
        self.runner(*steps).run()
        self.assertEqual([e["step"] for e in self.said if e["what"] == "done"], ["c", "d"])      # 無くなった c と、c を使う d だけ

    def test_a_failure_says_why_and_the_rest_can_go_on(self):
        steps = self.step("a", "sys.exit('字数が多すぎます')"), self.step("b", "time.sleep(1); made.write_text('')", lane="gpu"), self.step("c", "made.write_text('')", "a", "b")
        with self.assertRaises(ms.Failed) as seen:
            self.runner(*steps).run()
        self.assertIn("字数が多すぎます", str(seen.exception))
        self.assertEqual(ms.finished("t", steps), {"b"})                              # 動いていたほうは終わらせてある

    def test_a_finish_that_fails_does_not_stop_the_song(self):
        """仕上げ (AI ミックス) だけができなくても、できた曲は渡す。もう一度頼むと、その仕上げだけをやり直す。"""
        write = "made.write_text('')"
        steps = self.step("a", write), self.step("b", "sys.exit('混ぜられません')", "a")._replace(extra=True), self.step("c", write, "a")
        run = self.runner(*steps)
        self.assertEqual(run.missed, "")
        run.run()
        self.assertRegex(run.missed, "^「b」だけができませんでした。混ぜられません")
        self.assertEqual(([e["step"] for e in self.said if e["what"] == "missed"], ms.finished("t", steps)), (["b"], {"a", "c"}))
        again = steps[0], self.step("b", write, "a")._replace(extra=True), steps[2]
        run = self.runner(*again)
        run.run()
        self.assertEqual((run.missed, [e["step"] for e in self.said if e["what"] == "done"]), ("", ["b"]))

    def test_a_step_that_makes_nothing_fails(self):
        self.assertRaises(ms.Failed, self.runner(self.step("a", "pass")).run)

    def test_cancel_stops_the_child(self):
        note = ms.HERE / "pid.txt"
        run = self.runner(self.step("a", f"Path({str(note)!r}).write_text(str(os.getpid())); time.sleep(60)"))
        stopped = []

        def stop():                                                                  # 子が動き出すのを待ってから止める (PC が忙しいと、起動に何秒もかかる)
            until = time.time() + 60
            while not (note.exists() and note.read_text()) and time.time() < until:
                time.sleep(0.1)
            stopped.append(time.time())
            run.cancel()
        threading.Thread(target=stop).start()
        self.assertRaises(ms.Stopped, run.run)
        self.assertLess(time.time() - stopped[0], 15)
        import psutil
        child, until = int(note.read_text()), time.time() + 10
        while psutil.pid_exists(child) and time.time() < until:                       # Windows は、止めたプログラムを片付けるのに少しかかる
            time.sleep(0.05)
        self.assertFalse(psutil.pid_exists(child))

    def test_stop_from_another_window(self):
        note = ms.HERE / "pid.txt"
        run = self.runner(self.step("a", f"Path({str(note)!r}).write_text(str(os.getpid())); time.sleep(60)"))
        stop = ms.steps_folder("t") / ms.STOP
        ms.write(stop, "")                                                           # 前に止めたときの残り。始めるときに消える

        def ask():
            until = time.time() + 60
            while not note.exists() and time.time() < until:
                time.sleep(0.1)
            with open(stop, "w"):                                                    # 合図を書いている途中 (まだ消せない) に見つけても、止まる
                run.stopped.wait(60)
                time.sleep(0.2)
        threading.Thread(target=ask).start()
        self.assertRaises(ms.Stopped, run.run)
        self.assertTrue(note.exists())
        self.assertFalse(stop.exists())

    def test_the_app_holds_the_gpu(self):
        """アプリから動かすときは、GPU の工程のあいだだけ順番待ちに入り、子には「予約済み」と伝える。CPU の工程には GPU を見せない。"""
        from contextlib import contextmanager
        order = []

        @contextmanager
        def gpu(step):
            order.append("in " + step.key)
            yield
            order.append("out")
        look = "made.write_text(os.environ.get('VOCAL_ADD_GPU_HELD', '-') + ' ' + os.environ.get('CUDA_VISIBLE_DEVICES', '-'))"
        a, b = self.step("a", look, lane="gpu"), self.step("b", look, "a")
        os.environ.pop("CUDA_VISIBLE_DEVICES", None)
        self.runner(a, b, gpu=gpu).run()
        self.assertEqual((order, a.makes[0].read_text(), b.makes[0].read_text()), (["in a", "out"], "1 -", "- -1"))


    def test_waits_as_long_for_memory_as_for_its_turn(self):
        """順番を取らずに GPU を使うプログラムがいるときも、数分であきらめない。待っていることを知らせ、かかった時間には数えない。"""
        import gpu_turn
        a = self.step("a", "made.write_text('')", lane="gpu")._replace(room=6000)
        run, asked, told = self.runner(a), [], []
        real = run._chain

        def chain(step, commands, log):
            if "gpu_turn.py" in str(commands):
                asked.append(commands[0][-2:])
                told.append(run.waiting)
                time.sleep(1.5)
            else:
                real(step, commands, log)
        run._chain = chain
        with mock.patch.object(gpu_turn, "free_mib", lambda: 1200):
            run.run()
        self.assertEqual((asked, told, run.waiting), ([("6000", str(ms.PATIENCE))], [True], False))
        self.assertLess(next(e["seconds"] for e in self.said if e["what"] == "done"), 9)
        self.assertIn("waiting", self.said[0])

    def test_no_turn_when_the_instrumental_was_heard_before(self):
        """前に分けた音と採譜を借りるだけなら、GPU がふさがっていても進む。"""
        turns = []

        def gpu(step):
            turns.append(step.key)
            raise AssertionError("順番を取りに行った")
        run = self.runner(self.step("a", "made.write_text('')", lane="gpu")._replace(room=6000, spare=lambda: True), gpu=gpu)
        run.run()
        self.assertEqual((turns, self.said[-1]["what"]), ([], "done"))


class Blocked(Folder):
    def test_only_if_a_gpu_step_is_left(self):
        """GPU を使う工程が済んでいれば、GPU が空いていなくても続きを作れる。"""
        import gpu_turn
        steps = [ms.Step("a", "a", "gpu", 1, (), room=6000), ms.Step("b", "b", "gpu", 1, (), room=9500), ms.Step("c", "c", "cpu", 1, ())]
        with mock.patch.object(gpu_turn, "in_the_way", lambda need: f"{need} 空かない"):
            for done, said in ((set(), "9500 空かない"), ({"b"}, "6000 空かない"), ({"a", "b"}, "")):
                with mock.patch.object(ms, "finished", lambda task, steps: done):
                    self.assertEqual(ms.blocked("t", steps), said)


class Repairs(Folder):
    """つないだ歌に直せる誤りが残っていたら、歌い直しを足す。"""

    def row(self, key: str, ok: bool, value: float = 0.0, line: float = 0.02) -> dict:
        return {"key": key, "title": key, "ok": ok, "value": value, "line": line, "said": "", "where": [], "fix": ""}

    def used(self, *answers) -> dict:
        """answers = 検査の答え (はじめ、歌い直したあと)。返すのは more.json"""
        import check_song
        base = ms.HERE / "work" / "t"
        for name in ("comp", "best_again", "best_breath", "best_all", "best_deep", "best_quiet", "best_tune", "best_merge", "best_mild"):
            (base / name).mkdir(parents=True, exist_ok=True)
            for f in ("render.wav", "judge.json", "render.f0.npy"):
                (base / name / f).write_text(name)
            (base / name / "job.json").write_text(json.dumps({"takes": ["a", "b"]}))
        said, ran = iter(answers), []
        with mock.patch.object(more_takes, "HERE", ms.HERE), \
                mock.patch.object(more_takes, "sing_again", lambda task, takes, seeds, caption, starts=(): ran.append([*seeds, *starts]) or ["d" if starts else "c"]), \
                mock.patch.object(more_takes.subprocess, "run", lambda command, check: ran.append(command[-8:])), mock.patch.object(check_song, "check_voice", lambda *a: next(said)), \
                mock.patch.object(sys, "argv", ["more_takes.py", "t", "--of", "comp", "--out", "best"]):
            more_takes.main()
        self.ran, self.kept = ran, (base / "best" / "render.wav").read_text()
        return json.loads((base / "best" / "more.json").read_text(encoding="utf-8"))

    def test_a_clean_song_is_left_alone(self):
        self.used([self.row("words", True), self.row("breath", True)])
        self.assertEqual((self.ran, self.kept), ([], "comp"))

    def test_a_missing_breath_is_looked_for_in_the_takes_at_hand(self):
        """息継ぎが足りなければ、休めているテイクを選び直す。息継ぎだけのために、歌い直しは足さない。"""
        short = lambda value: self.row("breath", False, value, 12.0)  # noqa: E731
        self.used([short(13.2)], [self.row("breath", True)])
        self.assertEqual((len(self.ran), self.ran[0][-2:], self.kept), (1, ["--gasp", str(more_takes.GASP)], "best_again"))
        self.used([short(13.2)], [short(13.2)])                                        # 楽譜に休みが無い
        self.assertEqual((len(self.ran), self.kept), (1, "comp"))
        self.used([self.row("words", False, 0.05)], [short(13.2)], [self.row("breath", True)])      # 言葉を直したら、息継ぎが落ちた
        self.assertEqual((len(self.ran), self.ran[1][-2:], self.kept), (2, ["--gasp", str(more_takes.GASP)], "best_breath"))

    def test_more_takes_when_something_is_wrong(self):
        self.used([self.row("flips", False, 1, 0)], [self.row("flips", True)])
        self.assertEqual((self.ran, self.kept), ([[5, 6, 7, 8], ["a", "b", "c", "--out", "best_all", "--pick", "large-v3-turbo", "small"]], "best_all"))

    def test_wrong_words_are_first_chosen_again(self):
        self.used([self.row("words", False, 0.05)], [self.row("words", True)])       # いまあるテイクで足りれば、歌い直さない
        self.assertEqual((self.ran, self.kept), ([["t", "a", "b", "--out", "best_again", "--pick", "large-v3-turbo", "small"]], "best_again"))
        kept = self.used([self.row("words", False, 0.05)], [self.row("words", False, 0.03)], [self.row("words", False, 0.04)], [self.row("words", False, 0.04)])
        self.assertEqual((self.ran[1], kept["used"], len(kept["tried"])), ([5, 6, 7, 8], "best_again", 4))                        # 足したほうが悪ければ、その前のものを使う

    def test_notes_off_pitch_are_counted_only_while_they_fail(self):
        """外れた音の数を減点するのは、線を超えているあいだだけ。言葉を直して外れた音だけが残ったら、もう一度だけ選び直す。"""
        off, words = lambda value: self.row("pitch", False, value, 0.04), self.row("words", False, 0.05)
        self.used([off(0.05)], [self.row("pitch", True)])                             # いまあるテイクで足りれば、歌い直さない
        self.assertEqual((len(self.ran), self.ran[0][-2:], self.kept), (1, ["--miss", str(more_takes.MISS)], "best_again"))
        self.used([words], [self.row("words", False, 0.04)], [off(0.05)], [self.row("pitch", True)])
        self.assertEqual((len(self.ran), self.kept), (4, "best_tune"))
        self.assertNotIn("--miss", self.ran[0] + self.ran[2])
        self.assertIn("--miss", self.ran[3])
        self.used([off(0.07)], [off(0.06)], [off(0.05)])                              # もう減点して選んだあとなら、同じことはくり返さない
        self.assertEqual((len(self.ran), self.kept), (3, "best_all"))

    def test_a_machine_like_sound_is_counted_once_it_has_failed(self):
        """機械っぽい響きは、一度でも線を超えたら、最後まで数える。直ったからと数えるのをやめると、次の選び直しで元に戻る。"""
        buzz = self.row("buzz", False, 18.9, 18.0)
        self.used([buzz], [self.row("buzz", True)])
        self.assertEqual((len(self.ran), self.ran[0][-2:], self.kept), (1, ["--buzz", str(more_takes.BUZZ)], "best_again"))
        self.used([self.row("words", False, 0.05)], [self.row("words", True)])
        self.assertNotIn("--buzz", self.ran[0])
        self.used([buzz], [self.row("words", False, 0.034, 0.03)], [buzz], [self.row("words", True)])
        self.assertEqual((len(self.ran), self.kept), (4, "best_merge"))
        self.assertTrue(all("--buzz" in command for command in (self.ran[0], self.ran[2], self.ran[3])))

    def test_a_machine_like_sound_alone_is_weighed_twice(self):
        """つないだ版どうしを比べても、響きだけが残ったら、2 倍重く見て、全部のテイクから選び直す。言葉も残っていれば、しない。"""
        buzz = lambda value: self.row("buzz", False, value, 18.0)  # noqa: E731
        self.used([buzz(20.8)], [buzz(18.5)], [buzz(18.5)], [buzz(18.3)], [self.row("buzz", True)])
        self.assertEqual((self.ran[-1][-4:], len(self.ran), self.kept), (["--buzz", str(2 * more_takes.BUZZ), "--miss", str(more_takes.MISS)], 5, "best_mild"))
        words = self.row("words", False, 0.05)
        self.used([buzz(20.8), words], [buzz(18.5), words], [buzz(18.5), words], [buzz(18.3), words])
        self.assertEqual((len(self.ran), self.kept), (4, "best_merge"))

    def test_keeps_the_first_if_the_second_is_not_better(self):
        self.used([self.row("phrase", False, 0.05)], [self.row("phrase", False, 0.05), self.row("flips", False, 1, 0)])
        self.assertEqual(self.kept, "comp")
        self.assertEqual(self.used([self.row("phrase", False, 0.05)], [self.row("phrase", False, 0.03)])["used"], "best_all")       # 線は超えていても、良くなっていれば使う

    def test_noise_gets_deeper_takes_and_then_one_more_choice(self):
        """歌い直しを足しても雑音が残ったら、深めの歌い直しを足す。まだ残れば、雑音を重く見て選び直す。そのせいで別の所が落ちたら、使わない。"""
        noise = lambda value: [self.row("noise", False, value, 0.16)]  # noqa: E731
        fine = [self.row("noise", True, 0.15, 0.16)]
        self.used(noise(0.21), fine)                                                    # いつもの深さで足りれば、深くしない
        self.assertEqual((len(self.ran), self.kept), (2, "best_all"))
        kept = self.used(noise(0.21), noise(0.18), fine)
        self.assertEqual((self.ran[2:], self.kept), ([[1, 2, 3, 4, 5, 6, more_takes.DEEP], ["a", "b", "c", "d", "--out", "best_deep", "--pick", "large-v3-turbo", "small"][-8:]], "best_deep"))
        self.assertEqual(kept["added"], ["c", "d"])
        self.used(noise(0.21), noise(0.19), noise(0.17), fine)
        self.assertEqual((self.ran[-1][-4:], len(self.ran), self.kept), (["large-v3-turbo", "small", "--noise", "1.0"], 5, "best_quiet"))
        self.used(noise(0.21), noise(0.19), noise(0.17), [self.row("words", False, 0.04, 0.03)])
        self.assertEqual(self.kept, "best_deep")
        both = lambda value: [*noise(value), self.row("words", False, 0.04, 0.03)]  # noqa: E731
        self.used(both(0.21), both(0.20), both(0.18), both(0.17), both(0.17))                       # 言葉も線を超えていれば、雑音を重く見る選び直しはしない
        self.assertEqual((len(self.ran), self.kept), (6, "best_deep"))
        self.assertNotIn("--noise", self.ran[-1])

    def test_the_best_lines_of_every_version(self):
        """言葉が最後まで残ったら、つないだ版どうしから、行ごとに良いほうを取る。"""
        words = lambda value: self.row("words", False, value)  # noqa: E731
        self.used([words(0.05)], [words(0.04)], [words(0.045)], [self.row("words", True)])
        self.assertEqual((self.ran[-1][-7:], self.kept), (["--out", "best_merge", "--pick", "large-v3-turbo", "small", "--miss", str(more_takes.MISS)], "best_merge"))

    def test_a_merged_version_remembers_the_takes(self):
        """つないだ版をつないでも、どの行がどのテイクかをたどれる。たどれないと、サビで重ねる声に、主役と同じテイクを使ってしまう。"""
        import comp
        jobs = {"x": {"takes": ["a", "b"], "chosen": {"100": 0, "101": 1}}, "y": {"takes": ["a", "b", "c"], "chosen": {"100": 2, "101": 0}}, "a": {}, "b": {}}
        self.assertEqual(comp.origins(["x", "y"], jobs, {"100": 1, "101": 0}), (["a", "b", "c"], {"100": 2, "101": 1}))
        self.assertEqual(comp.origins(["a", "b"], jobs, {"100": 1, "101": 0}), (["a", "b"], {"100": 1, "101": 0}))


class Turn(unittest.TestCase):
    """コマンドから動かすときの、GPU の順番待ち。"""

    def wait(self, tries: int, **how) -> str:
        """tries 回目に順番が来る。返すのは、待つあいだに出た知らせ。"""
        import gpu_lease_holder
        import gpu_turn
        lease = mock.Mock()
        lease.acquire.side_effect = [False] * (tries - 1) + [True]
        lease.other_holder.return_value = {"project": "mv", "purpose": "h3", "pid": 1}
        said = io.StringIO()
        with mock.patch.object(gpu_lease_holder, "BackendGpuLease", lambda *a: lease), mock.patch.object(gpu_turn.time, "sleep"), mock.patch.dict(os.environ), redirect_stdout(said):
            os.environ.pop(gpu_turn.HELD, None)
            with gpu_turn.Lease(**how):
                pass
        lease.release.assert_called_once()
        return said.getvalue()

    def test_says_once_who_is_using_it(self):
        self.assertEqual(self.wait(1), "")
        said = self.wait(4)
        self.assertEqual((said.count("待っています"), "mv / h3" in said), (1, True))

    def test_gives_up_after_a_while_or_when_stopped(self):
        with self.assertRaisesRegex(SystemExit, "ほかの作業が使っています.*mv / h3"):
            self.wait(3, patience=-1)
        with self.assertRaisesRegex(SystemExit, "止めました"):
            self.wait(3, stopped=lambda: True)

    def test_ace_step_does_not_give_way_by_itself(self):
        """ACE-Step のサーバーは、仕事が無くても GPU のメモリーを持ったまま。待たせずに、理由と直し方を知らせる。"""
        import gpu_turn
        line = mock.MagicMock()
        line.__enter__.return_value.connect_ex.side_effect = lambda address: 0 if self.up else 10061
        with mock.patch.object(gpu_turn, "free_mib", lambda: self.free), mock.patch.object(gpu_turn.socket, "socket", return_value=line), \
                mock.patch.object(gpu_turn.time, "sleep"), mock.patch.dict(sys.modules, torch=mock.Mock()):
            self.up, self.free = True, 1900
            self.assertIn("run_yue2_studio.bat", gpu_turn.in_the_way())
            with mock.patch.object(gpu_turn, "GIVE_WAY", -1), self.assertRaisesRegex(SystemExit, "ACE-Step が起動している"):
                gpu_turn.make_room(9500)
            self.up = False                                                             # ほかのプログラムなら、退くのを待つ
            self.assertEqual(gpu_turn.in_the_way(), "")
            with self.assertRaisesRegex(SystemExit, "空き 1.9 GB、必要 9.3 GB"):
                gpu_turn.make_room(9500, patience=-1)
            self.up, self.free = True, 11000                                            # 足りていれば、何が動いていてもよい
            self.assertEqual((gpu_turn.in_the_way(), gpu_turn.make_room(9500)), ("", 11000))


class Balance(unittest.TestCase):
    def lines(self, *counts) -> dict:
        return {k: [100 * k + i for i in range(n)] for k, n in enumerate(counts, 1)}

    def test_the_chorus_that_was_liked(self):
        """利用者が「後半が盛り上がってとても良い」と言った曲 1 の鳴らし方と、同じになる。"""
        p = balance.places_for(["verse", "verse", "chorus", "verse", "bridge", "chorus", "outro"], self.lines(4, 4, 8, 4, 2, 8, 2))
        self.assertEqual(balance.written(p["alto"]), "3=-3,501=-5,6=0,7=-3")
        self.assertEqual(balance.written(p["soprano"]), "304=-6,305=-6,306=-5,307=-5,501=-6,6=0,604=1,605=1,606=1,607=1,7=-4")
        self.assertEqual(balance.sections_of(p), [3, 5, 6, 7])

    def test_it_grows_with_every_chorus(self):
        p = balance.places_for(["verse", "pre", "chorus", "verse", "chorus", "chorus"], self.lines(4, 2, 4, 4, 4, 4))
        self.assertTrue(p["alto"][3] < p["alto"][5] < p["alto"][6])
        self.assertNotIn(3, p["soprano"])                                             # はじめのサビは、後半の行だけ
        self.assertEqual(sorted(k for k in p["soprano"] if k // 100 == 3), [302, 303])

    def test_songs_with_one_or_no_chorus(self):
        self.assertEqual(balance.sections_of(balance.places_for(["verse", "chorus"], self.lines(4, 4))), [2])
        self.assertEqual(balance.places_for(["verse", "verse"], self.lines(4, 4)), {"alto": {}, "soprano": {}})

    def test_doubles_are_takes_the_lead_does_not_use(self):
        takes = [f"v_t{t}_g5_s{s}" for t in ("0.65", "0.72") for s in (1, 2)]
        job = {"takes": takes, "chosen": {"300": 0, "301": 0, "302": 3, "100": 1}}
        error = dict(zip(takes, (0.0, 0.02, 0.01, 0.0)))
        self.assertEqual(balance.doubles(job, [300, 301, 302], error), [takes[2], takes[1]])      # 誤りの少ない順。2 本目は、作り直しの強さが違うもの

    def test_lowering_one_part_in_one_section(self):
        p = {"alto": {3: -3.0, 501: -5.0, 6: 0.0}, "soprano": {6: 0.0, 604: 1.0}}
        balance.lower(p, "soprano", 6)
        balance.lower(p, "alto", 5)
        self.assertEqual(p, {"alto": {3: -3.0, 501: -7.0, 6: 0.0}, "soprano": {6: -2.0, 604: -1.0}})


if __name__ == "__main__":
    unittest.main()

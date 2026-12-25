"""publish_check.py の試験。小さな git のリポジトリを作って、混ざってはいけないものを入れてみる。歌詞は、この試験のために書いたもの。"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_check as pc  # noqa: E402

LYRIC = "ゆうやけの丘を こえてゆけば"
KEY = "AI" + "za" + "b" * 30                       # つなげて書くのは、この試験のファイル自身が引っかからないように
MAIL = "someone" + "@" + "mail.test"
HOME = "C:" + "\\Users\\" + "someone"


class Repo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """ひな形を 1 つだけ作り、試験ごとに写す (git の起動は、Windows では 1 回 0.1 秒かかる)。"""
        cls.folder = tempfile.TemporaryDirectory()
        cls.mould = Path(cls.folder.name) / "mould"
        cls.mould.mkdir()
        maker = object.__new__(cls)
        maker.root = cls.mould
        maker.git("init", "-q", "-b", "main", "--template=")
        with open(cls.mould / ".git" / "config", "a", encoding="utf-8") as f:
            f.write('[user]\n\tname = t\n\temail = t@example.com\n[core]\n\tautocrlf = false\n[commit]\n\tgpgsign = false\n'
                    '[remote "origin"]\n\turl = https://example.com/owner/songs.git\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n')
        maker.write(".gitignore", "input/\nresearch/*/work/\n")
        maker.write("README.md", "あしたの風をまっている\n")
        maker.commit("始め")
        maker.git("update-ref", "refs/remotes/origin/main", "HEAD")
        song = {"title": "夕焼けの丘", "lyrics": f"[Verse 1]\n{LYRIC}\n[Chorus]\nあしたの風をまっている"}
        maker.write("research/vocal_add_v3/work/cs_a/source.json", json.dumps(song, ensure_ascii=False))
        maker.write("input/まぼろしの駅.mp3", "")

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def setUp(self):
        self.root = Path(self.folder.name) / self.id().rsplit(".", 1)[-1]
        shutil.copytree(self.mould, self.root)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, text=True, encoding="utf-8").stdout

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def commit(self, text, *force):
        self.git("add", "-A")
        for name in force:
            self.git("add", "-f", name)
        self.git("commit", "-q", "-m", text)

    def found(self):
        return pc.leaks(self.root, "origin/main")[0]

    def kinds(self):
        return sorted({x.kind for x in self.found()})


class Songs(Repo):
    def test_clean(self):
        self.write("a.py", "print('歌詞は 1 行を 1 フレーズに')\n")
        self.commit("足した")
        self.assertEqual(self.found(), [])

    def test_lyric_with_other_spacing(self):
        self.write("doc.md", "例: 「ゆうやけの丘をこえて、ゆけば」\n")
        self.commit("足した")
        self.assertEqual([(x.kind, x.what) for x in self.found()], [(pc.WHOLE, "ゆうやけの丘をこえてゆけば")])

    def test_a_few_words_in_common(self):
        self.write("doc.md", "あの丘をこえてゆけば着く\n")
        self.commit("足した")
        self.assertEqual([(x.kind, x.what) for x in self.found()], [(pc.PART, "の丘をこえてゆけば")])

    def test_lyric_in_kana(self):
        self.write("research/vocal_add_v3/work/fs_a/lead/words.json", json.dumps({"a": {"lines": [{"want": "ほしのみえるえき"}]}}, ensure_ascii=False))
        self.write("doc.md", "ほしのみえるえき と、ほしのみえるまち\n")
        self.commit("足した")
        self.assertEqual([(x.kind, x.what) for x in self.found()], [(pc.WHOLE, "ほしのみえるえき"), (pc.PART, "ほしのみえる")])

    def test_lyric_removed_later_is_still_in_the_history(self):
        self.write("doc.md", f"{LYRIC}\n")
        self.commit("足した")
        first = self.git("rev-parse", "--short=7", "HEAD").strip()
        self.write("doc.md", "消した\n")
        self.commit("消した")
        self.assertEqual([(x.kind, x.line.where) for x in self.found()], [(pc.WHOLE, first)])

    def test_title_from_the_file_name(self):
        self.write("doc.md", "「まぼろしの駅」で試した\n")
        self.commit("足した")
        self.assertEqual(self.kinds(), ["曲名"])

    def test_title_in_the_commit_message(self):
        self.write("doc.md", "試した\n")
        self.commit("まぼろしの駅で試した")
        self.assertEqual([(x.kind, x.line.path) for x in self.found()], [("曲名", "(コミットの説明)")])

    def test_public_words_do_not_count(self):
        self.write("doc.md", "あしたの風をまっている\n")
        self.commit("足した")
        self.assertEqual(self.found(), [])

    def test_reviewed_words_do_not_count(self):
        self.write("doc.md", f"{LYRIC}\n")
        self.commit("足した")
        self.write(pc.REVIEWED, "\n".join({x.what for x in self.found()}))
        self.assertEqual(self.found(), [])

    def test_staged_change(self):
        self.write("doc.md", f"{LYRIC}\n")
        self.git("add", "doc.md")
        self.assertEqual([(x.kind, x.line.where) for x in self.found()], [(pc.WHOLE, "git add した変更")])


class Private(Repo):
    def test_keys_mail_and_folders(self):
        self.write("a.py", f"KEY = '{KEY}'\nMAIL = '{MAIL}'\nHOME = r'{HOME}'\n# noreply@anthropic.com、a@example.com\n@torch.jit\n+@torch.jit\nx = '\\n@torch.jit'\n")
        self.commit("足した")
        self.assertEqual([(x.kind, x.line.number) for x in self.found()], [("鍵", 1), ("メールアドレス", 2), ("自分のフォルダ", 3)])

    def test_own_mail_is_found_even_when_the_account_is_public(self):
        line = pc.Line("x", "a", 1, "me77" + "@" + "mail.test")
        self.assertEqual(pc.secret(line, {"me"}, "me77").kind, "メールアドレス")
        self.assertIsNone(pc.secret(pc.Line("x", "a", 1, "github.com/me77/songs"), {"me"}, "me77"))
        self.assertEqual(pc.secret(pc.Line("x", "a", 1, "the PC of me"), {"me"}, "me77").kind, "自分の名前")

    def test_ignored_folders_sounds_and_big_files(self):
        self.write("a.wav", b"RIFF\0\0\0\0")
        self.write("b.dat", b"\0\1\2")
        self.write("c.txt", "x" * 99 + "\n" + ("y" * 99 + "\n") * 11000)
        self.commit("足した", "input/まぼろしの駅.mp3", "research/vocal_add_v3/work/cs_a/source.json")
        kinds = self.kinds()
        for kind in ("git に入れない決まりの所", "音・モデル・圧縮ファイル", "文字でないファイル", "大きなファイル"):
            self.assertIn(kind, kinds)


class Licences(Repo):
    TABLE = "| ファイル | ライセンス | もと |\n|---|---|---|\n| `a.py`、`b.patch` | MIT | x |\n"

    def missing(self):
        self.git("add", "-A")
        return pc.licences(self.root)

    def test_complete(self):
        self.write("a.py", "# SPDX-License-Identifier: MIT\nx = 1\n")
        self.write("b.patch", "SPDX-License-Identifier: MIT\n\ndiff --git a/x b/x\n")
        self.write("THIRD_PARTY.md", self.TABLE)
        self.write("LICENSES/MIT.txt", "MIT\n")
        self.write("tool.py", "'''読む道具'''\n\n\nMARK = 'SPDX-License-Identifier: X'\n")
        self.assertEqual(self.missing(), [])

    def test_each_missing_part_is_named(self):
        self.write("a.py", "x = 1\n")
        self.write("b.patch", "diff --git a/x b/x\n")
        self.write("c.py", "# SPDX-License-Identifier: GPL-3.0-only\n")
        self.write("THIRD_PARTY.md", self.TABLE.replace("`b.patch`", "`gone.py`"))
        said = "\n".join(self.missing())
        for part in ("c.py: 先頭に", "a.py: 表では MIT", "gone.py: THIRD_PARTY.md の表にあるのに", "LICENSES/GPL-3.0-only.txt", "LICENSES/MIT.txt", "b.patch: ほかのソフトへの差分"):
            self.assertIn(part, said)


class Reading(unittest.TestCase):
    def test_a_patch_inside_a_diff(self):
        """差分のファイルを足した差分。中の「+++」「@@」を、見出しと取り違えない。"""
        diff = "diff --git a/x.patch b/x.patch\nnew file mode 100644\n--- /dev/null\n+++ b/x.patch\n@@ -0,0 +1,4 @@\n+--- a/in.py\n++++ b/in.py\n+@@ -1 +1,9 @@\n++last\ndiff --git a/y.py b/y.py\n--- a/y.py\n+++ b/y.py\n@@ -3 +3 @@\n-old\n+new\n\\ No newline at end of file\n"
        self.assertEqual([(x.path, x.number, x.text) for x in pc.added(diff, "x")],
                         [("x.patch", 1, "--- a/in.py"), ("x.patch", 2, "+++ b/in.py"), ("x.patch", 3, "@@ -1 +1,9 @@"), ("x.patch", 4, "+last"), ("y.py", 3, "new")])


if __name__ == "__main__":
    unittest.main()

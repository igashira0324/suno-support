"""公開リポジトリへ push する前の確かめ。CPU だけ、数秒。push そのものはしない。

    server/venv publish_check.py [--base origin/枝の名前] [--accept]

まだ push していないコミットと、git add してある変更を読み、新しく公開される行に、次のものが無いかを探す。あとのコミットで消した行も、push すれば履歴に残るので調べる。
  1. 曲名と歌詞: 手元の曲のデータ (git に入れないもの) から作った一覧と照らす
  2. 鍵・トークン・メールアドレス・自分のフォルダの場所
  3. git に入れない決まりの所のもの、音やモデル、大きなファイル
  4. ほかの人のソフトをもとにしたファイルのライセンス: ファイルの先頭の SPDX の行・THIRD_PARTY.md の表・LICENSES/ の全文が、3 つともそろっているか
もう公開されている言葉は数えない。「歌詞と同じ言葉」は、よくある言い回しのこともある。目で見て問題なければ、--accept で work/_publish_ok.txt に覚えさせる (このファイルも公開しない)。
曲名と「歌詞の 1 行まるごと」は --accept では覚えない。別の言葉に替える。
見つかれば × を付けて並べ、終わりの値を 1 にする。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from typing import Dict, Iterator, List, NamedTuple, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parents[2]
REVIEWED = "research/vocal_add_v4/work/_publish_ok.txt"
SONGS = ("research/vocal_add_v3/work/cs_*/source.json", "research/vocal_add_v3/work/cs_*/plan.json", "outputs/vocal_overlay/*/overlay.json")
TEXTS = ("research/vocal_add_v4/work/*/lyrics*.txt", "input/*.txt")
HEARD = "research/vocal_add_v3/work/fs_*/*/words.json"             # かなに直した歌詞
SPOKEN = ("lyrics", "text", "line", "lines", "first_line", "title", "source_name")
LETTERS, KANA = 7, 5                              # この文字数だけ続けて同じなら知らせる (かなだけの一覧は 5)
LINE = 8                                          # これより短い行は、よくある言い回しのことが多いので、まるごと同じでも「同じ言葉」とする
TOO_BIG = 1_000_000
NOT_CODE = {".wav", ".mp3", ".flac", ".m4a", ".ogg", ".opus", ".wma", ".mid", ".pt", ".pth", ".ckpt", ".safetensors", ".onnx", ".gguf", ".bin", ".npz", ".npy", ".pkl", ".zip"}
KEYS = re.compile(r"AIza[0-9A-Za-z_-]{20}|hf_[A-Za-z0-9]{20}|\bsk-[A-Za-z0-9_-]{20}|gh[pousr]_[A-Za-z0-9]{20}|github_pat_\w{20}|AKIA[0-9A-Z]{16}|xox[abpr]-\w{8}|-----BEGIN [A-Z ]*PRIVATE KEY|Bearer [A-Za-z0-9._-]{20}")
MAIL = re.compile(r"[A-Za-z0-9][\w.+-]*@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}\b")
FINE_MAIL = re.compile(r"^(noreply@|git@github\.com$)|@example\.(com|org|net)$")
HOME = re.compile(r"(?:[A-Za-z]:|/[a-z])[\\/]+Users[\\/]+(?!Public\b|<|%|\$|\{)\w+|/home/(?!<|\$|\{)\w+", re.I)
MARK = re.compile(r"^\W{0,4}\s*SPDX-License-Identifier:\s*([\w.+-]+)")


class Line(NamedTuple):
    where: str                                    # コミットの短い番号か「git add した変更」
    path: str
    number: int
    text: str


class Found(NamedTuple):
    kind: str
    what: str                                     # 見つかった言葉
    line: Line

    def __str__(self) -> str:
        return f"{self.kind}「{self.what}」 {self.line.path}:{self.line.number} ({self.line.where})  {self.line.text.strip()[:110]}"


def git(root: Path, *args: str, give: Optional[str] = None) -> str:
    done = subprocess.run(["git", "-c", "core.quotepath=false", *args], cwd=root, capture_output=True, input=None if give is None else give.encode("utf-8"))
    if done.returncode and not (args[0] in ("check-ignore", "grep") and done.returncode == 1):       # この 2 つの 1 は「無かった」
        raise SystemExit(f"git {' '.join(args[:3])} が動きませんでした: {done.stderr.decode('utf-8', 'replace')[:300]}")
    return done.stdout.decode("utf-8", "replace")


# ── 新しく公開されるもの ────────────────────────────────────────────────────

def added(diff: str, where: str) -> Iterator[Line]:
    """差分 (前後の行なし) の、足された行。行の数は @@ の数字で数える (差分のファイルそのものを足したときも、中の「+」や「@@」に惑わされない)。"""
    path, number, out, into = "", 0, 0, 0
    for row in diff.split("\n"):
        if out or into:
            if row.startswith("-") and out:
                out -= 1
            elif row.startswith("+") and into:
                yield Line(where, path, number, row[1:])
                number, into = number + 1, into - 1
            continue
        if row.startswith("+++ "):
            path = row[4:].split("\t")[0].strip('"').removeprefix("b/")
        elif row.startswith("Binary files ") and row.endswith(" differ"):
            name = row[len("Binary files "):-len(" differ")].split(" and ")[-1].strip('"')
            if name != "/dev/null":
                yield Line(where, name.removeprefix("b/"), 0, "")
        elif found := re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", row):
            out, number, into = int(found[1] or 1), int(found[2]), int(found[3] or 1)


def coming(root: Path, base: str) -> Tuple[List[Line], List[str]]:
    """(新しく公開される行, まだ push していないコミット)。コミットの説明文も公開されるので入れる。"""
    commits, lines = git(root, "rev-list", "--reverse", f"{base}..HEAD").split(), []
    how = ("--no-color", "--no-ext-diff", "--no-renames", "--unified=0", "--diff-merges=first-parent")
    for commit in commits:
        said, _, diff = git(root, "show", "--format=%B%x00", *how, commit).partition("\0")
        lines += [Line(commit[:7], "(コミットの説明)", n, x) for n, x in enumerate(said.split("\n"), 1) if x.strip()]
        lines += added(diff, commit[:7])
    return lines + list(added(git(root, "diff", "--cached", *how[:-1]), "git add した変更")), commits


# ── 曲名と歌詞 ───────────────────────────────────────────────────────────

def plain(text: str) -> str:
    """空白・記号・大文字小文字の違いを無くす。"""
    return re.sub(r"[^\w]|_", "", unicodedata.normalize("NFKC", text)).lower()


def wordy(text: str) -> bool:
    return bool(re.search(r"[぀-ヿ一-鿿]", text))


TITLE, WHOLE, PART = "曲名", "歌詞の 1 行まるごと", "歌詞と同じ言葉"


class Words(NamedTuple):
    titles: Set[str]
    lyrics: Dict[int, Dict[str, Set[str]]]        # 文字数 → {その長さの切れ端: それが出てくる歌詞の行}
    songs: int

    def within(self, text: str) -> List[Tuple[str, str]]:
        """[(種類, 見つかった言葉), …]。歌詞は、続けて同じ所をいちばん長く取る。"""
        got = plain(text)
        out = [(TITLE, title) for title in self.titles if title in got]
        for size, pieces in self.lyrics.items():
            k = 0
            while k <= len(got) - size:
                runs = [(same(got, k, line, at), line) for line in pieces.get(got[k:k + size], ()) for at in range(len(line)) if line.startswith(got[k:k + size], at)]
                if runs:
                    length, line = max(runs, key=lambda x: (x[0], x[0] == len(x[1])))
                    out.append((WHOLE if length == len(line) >= LINE else PART, got[k:k + length]))
                    k += length
                else:
                    k += 1
        return list(dict.fromkeys(out))


def same(a: str, i: int, b: str, j: int) -> int:
    """a の i 番目と b の j 番目から、何文字続けて同じか。"""
    n = 0
    while i + n < len(a) and j + n < len(b) and a[i + n] == b[j + n]:
        n += 1
    return n


def private_words(root: Path) -> Words:
    """手元の曲のデータから、公開してはいけない言葉の一覧を作る。"""
    titles, lines, kana, songs = set(), set(), set(), set()

    def title(text: str) -> None:
        for piece in [text, *re.split(r"[「」『』()（）\[\]【】_]+", text), *(x for x in re.split(r"[「」『』()（）\[\]【】_\s]+", text) if wordy(x))]:
            if len(plain(piece)) >= (3 if wordy(piece) else 7) and not re.fullmatch(r"[0-9a-f]+|v\d+", plain(piece)):
                titles.add(plain(piece))

    def lyric(text: str) -> None:
        lines.update(plain(x) for x in re.sub(r"\[[^\]\n]*\]", "", text).splitlines() if wordy(x))

    def dig(thing, key: str = "") -> None:
        if isinstance(thing, dict):
            for k, v in thing.items():
                dig(v, k)
        elif isinstance(thing, list):
            for v in thing:
                dig(v, key)
        elif isinstance(thing, str) and key in SPOKEN:
            (title if key in ("title", "source_name") else lyric)(thing)

    for pattern in SONGS:
        for path in root.glob(pattern):
            songs.add(path.parent.name)
            dig(json.loads(path.read_text(encoding="utf-8")))
    for pattern in TEXTS:
        for path in root.glob(pattern):
            lyric(path.read_text(encoding="utf-8-sig"))
    for path in (root / "input").glob("*.*"):
        title(path.stem)
        songs.add(path.stem)
    for path in root.glob(HEARD):
        for part in json.loads(path.read_text(encoding="utf-8")).values():
            if isinstance(part, dict):
                kana.update(plain(row["want"]) for row in part.get("lines", []))
    pieces: Dict[int, Dict[str, Set[str]]] = {LETTERS: {}, KANA: {}}
    for size, whole in ((LETTERS, lines), (KANA, kana)):
        for x in whole:
            for k in range(len(x) - size + 1):
                pieces[size].setdefault(x[k:k + size], set()).add(x)
    return Words(titles, pieces, len(songs))


# ── 調べる ──────────────────────────────────────────────────────────────

def secret(line: Line, own: Set[str], account: str) -> Optional[Found]:
    text = line.text
    if hit := KEYS.search(text):
        return Found("鍵", hit[0][:12] + "…", line)
    apart = re.sub(r"\\[nrt]", " ", text)                                 # プログラムの中の「\n@…」を、n で始まるアドレスと読まない
    if hit := next((m for m in MAIL.finditer(apart) if not FINE_MAIL.search(m[0])), None):
        return Found("メールアドレス", hit[0], line)
    if hit := HOME.search(text):
        return Found("自分のフォルダ", hit[0], line)
    text = text.replace(account, "") if account else text                   # 公開しているアカウントの名前は、もとから見えている
    if name := next((x for x in own if re.search(rf"(?<![A-Za-z0-9]){re.escape(x)}(?![A-Za-z0-9])", text, re.I)), None):
        return Found("自分の名前", name, line)
    return None


def misplaced(root: Path, lines: List[Line]) -> List[Found]:
    """git に入れない決まりの所のもの、音やモデル、大きなファイル。"""
    first = {x.path: x for x in reversed(lines) if not x.path.startswith("(")}
    ignored = set(git(root, "check-ignore", "--no-index", "--stdin", give="\n".join(first)).splitlines()) if first else set()
    out = [Found("git に入れない決まりの所", Path(p).name, first[p]) for p in first if p in ignored]
    out += [Found("音・モデル・圧縮ファイル", Path(p).suffix, first[p]) for p in first if Path(p).suffix.lower() in NOT_CODE]
    size: Dict[str, int] = {}
    for x in lines:
        size[x.path] = size.get(x.path, 0) + len(x.text.encode("utf-8")) + 1
    out += [Found("大きなファイル", f"{size[p] / 1e6:.1f} MB", first[p]) for p in first if size[p] > TOO_BIG]
    return out + [Found("文字でないファイル", Path(x.path).name, x) for x in lines if x.number == 0 and Path(x.path).suffix.lower() not in NOT_CODE]


def licences(root: Path) -> List[str]:
    """ほかの人のソフトをもとにしたファイルの、足りない表記。"""
    files = git(root, "ls-files", "--cached").splitlines()
    marked = {}
    for path in git(root, "grep", "--cached", "-l", "-I", "SPDX-License-Identifier").splitlines():
        head = git(root, "show", f":{path}").split("\n")[:3]
        if hit := next((m for m in map(MARK.match, head) if m), None):
            marked[path] = hit[1]
    listed = {}
    if "THIRD_PARTY.md" in files:
        for row in git(root, "show", ":THIRD_PARTY.md").splitlines():
            cells = [c.strip() for c in row.strip().strip("|").split("|")]
            if row.startswith("| `") and len(cells) >= 3:
                listed.update({path: cells[1] for path in re.findall(r"`([^`]+)`", cells[0])})
    out = [f"{p}: 先頭に SPDX の行 ({name}) があるのに、THIRD_PARTY.md の表に無い" for p, name in marked.items() if p not in listed]
    for path, name in listed.items():
        if path not in files:
            out.append(f"{path}: THIRD_PARTY.md の表にあるのに、ファイルが無い")
        elif marked.get(path) != name:
            out.append(f"{path}: 表では {name}、ファイルの先頭では {marked.get(path, '書いていない')}")
    out += [f"LICENSES/{name}.txt が無い" for name in sorted({*marked.values(), *listed.values()}) if f"LICENSES/{name}.txt" not in files]
    return out + [f"{p}: ほかのソフトへの差分なら、先頭に SPDX の行を書く" for p in files if p.endswith((".patch", ".diff")) and p not in marked]


def usual_base(root: Path) -> str:
    """いまの枝の、送り先。まだ一度も push していない枝なら、送り先の main。"""
    for name in ("@{push}", "@{upstream}", "origin/HEAD", "origin/main"):
        done = subprocess.run(["git", "rev-parse", "--abbrev-ref", name], cwd=root, capture_output=True, text=True)
        if done.returncode == 0:
            return done.stdout.strip()
    raise SystemExit("送り先の枝が分かりません。--base で書いてください")


def leaks(root: Path, base: str) -> Tuple[List[Found], dict]:
    """(見つかったもの, 調べた範囲)"""
    lines, commits = coming(root, base)
    words = private_words(root)
    own = {Path.home().name, *(x for x in [git(root, "config", "--get", "user.email").split("@")[0].strip()] if x)}
    account = (re.search(r"[:/]([\w.-]+)/[\w.-]+?(?:\.git)?$", git(root, "remote", "get-url", "origin").strip()) or ["", ""])[1]
    own -= {account, ""}
    public, seen = None, root / REVIEWED
    fine = set(seen.read_text(encoding="utf-8").split()) if seen.exists() else set()
    found = []
    for line in lines:
        if hit := secret(line, own, account):
            found.append(hit)
        for kind, word in words.within(line.text):
            if word not in fine and public is None:
                public = "\n".join(map(plain, git(root, "grep", "-I", "-h", "-e", "", base).splitlines()))
            if word not in fine and word not in public:
                found.append(Found(kind, word, line))
    return found + misplaced(root, lines), {"lines": len(lines), "files": len({x.path for x in lines if not x.path.startswith("(")}), "commits": len(commits), "songs": words.songs,
                                            "staged": any(x.where.startswith("git") for x in lines)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", help="もう公開されている枝。省くと、いまの枝の送り先")
    ap.add_argument("--accept", action="store_true", help="「歌詞と同じ言葉」を、目で見て問題なしとして覚える")
    a = ap.parse_args()
    began, base = time.time(), a.base or usual_base(ROOT)
    (found, seen), missing = leaks(ROOT, base), licences(ROOT)
    print(f"{base} に、まだ無いもの: コミット {seen['commits']} 件{'と、git add した変更' if seen['staged'] else ''}。足された行 {seen['lines']:,}、ファイル {seen['files']}")
    print(f"照らした曲名と歌詞: 手元の {seen['songs']} 曲ぶん" if seen["songs"] else "手元に曲のデータが無いので、曲名と歌詞は調べていません")
    for x in found:
        print("×", x)
    for x in missing:
        print("× ライセンス:", x)
    words = {x.what for x in found if x.kind == PART}
    if a.accept and words:
        path = ROOT / REVIEWED
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(sorted({*(path.read_text(encoding="utf-8").split() if path.exists() else []), *words})) + "\n", encoding="utf-8")
        print(f"問題なしとして覚えました: {len(words)} 語 ({REVIEWED})")
        found = [x for x in found if x.kind != PART]
    print(f"{'公開してよい状態です' if not (found or missing) else f'{len(found) + len(missing)} 件、確かめてください'} ({time.time() - began:.0f} 秒)")
    raise SystemExit(1 if found or missing else 0)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()

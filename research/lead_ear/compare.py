"""2 つの答え合わせ (probe.py --out の結果) を、同じ曲どうしで比べる (CPU、すぐ終わる)。

  compare.py base_test.json tuned_test.json"""
import json
import sys
from pathlib import Path

import numpy as np

STORE = Path("F:/AItool-cache/lead_ear")
GROUPS = (("全部", lambda r: True), ("dance", lambda r: r["style"] == "dance"), ("引っ込む (旋律も)", lambda r: r["flags"].get("duck_lead")), ("刻み", lambda r: "tick" in r["flags"]), ("分散和音", lambda r: "arp" in r["flags"]),
          ("和音ごと", lambda r: r["flags"].get("stack")), ("オクターブ重ね", lambda r: r["flags"].get("layer")), ("元が 80 % 未満", None))


def main() -> None:
    a, b = ({r["file"]: r for r in json.loads((STORE / name).read_text(encoding="utf-8"))} for name in sys.argv[1:3])
    both = [k for k in a if k in b]
    print(f"{'':16s} 曲   一致 % 前 → 後   良くなった曲 / 悪くなった曲 (2 ポイント以上)   休みに書いた音 % 前 → 後   弾き直し 前 → 後")
    for name, test in GROUPS:
        pick = [k for k in both if (a[k]["f1"] < 80 if test is None else test(a[k]))]
        if pick:
            was, now = np.array([a[k]["f1"] for k in pick]), np.array([b[k]["f1"] for k in pick])
            mean = lambda rows, what: np.mean([rows[k][what] for k in pick])  # noqa: E731
            print(f"{name:16s} {len(pick):3d}  {was.mean():5.1f} → {now.mean():5.1f}   {(now > was + 2).sum():3d} / {(now < was - 2).sum():3d}   {mean(a, 'extra'):5.1f} → {mean(b, 'extra'):5.1f}   {mean(a, 'cut'):5.2f} → {mean(b, 'cut'):5.2f}")


if __name__ == "__main__":
    main()

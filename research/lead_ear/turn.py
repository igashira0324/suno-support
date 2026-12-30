"""曲の速さと高さを一緒に動かす。波形も、答えの記号も。

  turn.py            本物の曲 (答え合わせに使わない曲だけ) を ±1・±2 半音動かし、「もとの速さで読んだときと同じ旋律を書く」教材 turned/ を作る (yue2/.venv-sheetsage2、GPU、1 分)

元の AI は、同じ曲でも速さを変えると読みが変わる (読みどうしの一致 59〜94 %)。どの速さでも同じに読めるようになれば、本物の音に強くなる。"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "vocal_add_v3")]
STORE = Path("F:/AItool-cache/lead_ear")
SPEED = {-3: (19, 16), -2: (9, 8), -1: (18, 17), 0: (1, 1), 1: (17, 18), 2: (8, 9), 3: (16, 19)}      # 半音の数 → (up, down)。長さが up/down 倍になり、高さは半音ずつ動く


def turned(y: np.ndarray, k: int) -> np.ndarray:
    from scipy.signal import resample_poly
    up, down = SPEED[k]
    return resample_poly(y, up, down).astype(np.float32) if k else y


def turned_tokens(tokenizer, tokens: list, k: int) -> list:
    """記号の並びを k 半音動かす: 時刻は縮め、高さ・調・和音は k だけ上げる"""
    rate, out = SPEED[k][0] / SPEED[k][1], []
    for t in map(int, tokens):
        kind = tokenizer.token_type(t)
        if kind == "time":
            t = tokenizer.time_id_to_token(min(round(tokenizer.token_to_time_id(t) * rate), tokenizer.n_time_tokens - 1))
        elif kind == "pitch":
            t += k
        elif kind == "key":
            t = tokenizer.key_to_token(tokenizer.describe(t)[len("<key_"):-1], k)
        elif kind == "chord_full":
            name = tokenizer.describe(t)[len("<chord_full_"):-1]
            t = t if name in ("N", "X") else tokenizer.chord_full_to_token(name, k)
        out.append(t)
    return out


def main() -> None:
    import ear
    from gpu_turn import Lease
    out = STORE / "turned"
    out.mkdir(exist_ok=True)
    with Lease(purpose="採譜の学習 (lead_ear)"):
        model, n = ear.load(), 0
        for f in sorted((STORE / "real").glob("*.tokens.npy")):
            h, tokens = f.name.split(".")[0], np.load(f).tolist()
            y = np.load(STORE / "real_wave" / f"{h}.npy") / 32768
            for k in (-2, -1, 1, 2):
                if len(y) / 24000 * SPEED[k][0] / SPEED[k][1] < 298:
                    np.save(out / f"{h}_{k:+d}.mem.npy", ear.listen(model, [turned(y, k)])[0].cpu().numpy())
                    np.save(out / f"{h}_{k:+d}.tokens.npy", np.asarray(turned_tokens(model.tokenizer, tokens, k)))
                    n += 1
        print(f"{n} 個")


if __name__ == "__main__":
    main()

"""作曲済みの楽譜 (compose_song.py) を ACE Music v1 Flash に歌わせる。CPU だけでも動く (遅い)。

    acemusic/.venv flash_sing.py tokens ov_xxxxxxxx --section 0 --style solo -n 2    楽譜 → 音楽トークン   (tokens.json)
    acemusic/.venv flash_sing.py render ov_xxxxxxxx --section 0 --style solo         トークン → 48 kHz 音声 (take_0.wav …)

--section は plan.json のセクションの番号。出力は work/fs_<ov_…>/<番号>_<style>/。
楽譜どおりに歌うことは flash_follow.py で確認した (30 秒の曲で、音符の 98% が書かれた音程)。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

STYLES = {
    # 伴奏つき。歌は後で分離する
    "band": "An emotional J-pop song with a clear, expressive young female lead vocal singing in Japanese, close and dry in the mix, "
            "over soft piano, clean electric guitar, bass and a steady pop drum beat. No backing vocals, no harmonies.",
    # 伴奏なしで歌えるなら、分離で音が傷まない
    "solo": "An a cappella recording of a single young female J-pop singer. Only one dry, close-miked, expressive lead vocal in Japanese, "
            "completely unaccompanied: no instruments, no drums, no backing vocals, no harmonies, no reverb. Studio vocal stem.",
}
HEAD = ('X:1\nT:\nM:4/4\nL:1/16\nQ:1/4=%d\nV: Vocal clef=treble name="Vocal Melody" snm="Vocal"\n'
        'V: Ins clef=treble name="Ins Melody" snm="Inst."\nK:%s\n')
LEAD_BARS, TAIL_BARS = 2, 1


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def folder(a) -> Path:
    path = HERE / "work" / f"fs_{a.task}" / f"{a.section}_{a.style}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def job(a) -> dict:
    """1 つのセクションの楽譜・歌詞・計画。前に 2 小節、後ろに 1 小節、歌の無い所を置く。"""
    source = HERE / "work" / f"cs_{a.task}"
    p, drafts = read(source / "plan.json"), read(source / "drafts.json")
    section = p["sections"][a.section]
    name = "\n".join(ln["text"] for ln in section["lines"]) + f"/{section['per']}"
    abc = drafts["written"][name]["drafts"][0]["abc"]
    names = section["chords"]
    lead = "|".join(f'"{c[0]}"z16' for c in (names[-2:] * LEAD_BARS)[:LEAD_BARS])
    tempo = a.tempo or round(p["tempo"])
    kind = {"pre": "pre-chorus"}.get(section["kind"], section["kind"])
    score = (HEAD % (tempo, p["key"])
             + f"% intro\nV: Vocal\n{lead}|\nV: Ins\nZ{LEAD_BARS}|\n"
             + f"% {kind}\nV: Vocal\n{abc.rstrip()}\n"
             + f'% outro\nV: Vocal\n"{names[-1][-1]}"z16|\nV: Ins\nZ|\n')
    lyrics = f"[{kind.title()}]\n" + "\n".join(ln["text"] for ln in section["lines"])
    bars = LEAD_BARS + section["bars"] + TAIL_BARS
    seconds = bars * 240.0 / tempo
    plan = {"bpm": tempo, "caption": STYLES[a.style], "duration": round(seconds), "keyscale": p["key_name"], "language": "ja",
            "timesignature": "4"}
    return {"score": score, "lyrics": lyrics, "plan": plan, "seconds": seconds}


def tokens(a) -> None:
    import flash_lm as F
    import torch
    from acemusic.backend.pytorch import lm_transformers as rt
    from acemusic.options import SAMPLING_DEFAULTS

    j, out = job(a), folder(a)
    (out / "score.abc").write_text(j["score"], encoding="utf-8")
    print(j["score"], j["lyrics"], j["plan"], sep="\n", flush=True)
    recipe = SAMPLING_DEFAULTS["music"]
    lm = F.FlashLM(threads=a.threads)
    first, last = lm.contract.validate_music_tokenizer(lm.tokenizer)
    stops = sorted(lm.contract.stop_token_ids(lm.tokenizer))
    lm.head = lm.model.model.embed_tokens.weight[torch.tensor([*range(first, last + 1), *stops])].float()
    ids = lm.encode(lm.prompt(STYLES[a.style], j["lyrics"], j["plan"], j["score"]) + "\n</abc>\n\n")
    cache, t0 = lm.new_cache(), time.time()
    scores = lm.step(torch.tensor([ids]), cache)
    print(f"prefix {len(ids)} tokens in {time.time() - t0:.0f}s, recipe {recipe}", flush=True)
    cache.reorder_cache(torch.zeros(a.n, dtype=torch.long))
    scores = scores.expand(a.n, -1)
    rng = torch.Generator().manual_seed(a.seed)
    rows, done = [[] for _ in range(a.n)], [False] * a.n
    limit, t0 = int(j["seconds"] * 25) + 50, time.time()
    for step in range(limit):
        chosen = []
        for b in range(a.n):
            if done[b]:
                chosen.append(first)
                continue
            logits = rt.penalize(scores[b].clone(), rows[b], recipe["penalty"], recipe["window"])
            probs = rt.truncate(torch.softmax(logits / recipe["temperature"], -1), top_p=recipe["top_p"], top_k=recipe["top_k"])
            k = int(torch.multinomial(probs, 1, generator=rng))
            if k > last - first:
                done[b] = True
                chosen.append(first)
                continue
            rows[b].append(k)
            chosen.append(first + k)
        if all(done):
            break
        if step % 50 == 49:
            print(f"{step + 1}/{limit} tokens, {(time.time() - t0) / (step + 1):.2f} s each", flush=True)
            (out / "tokens.json").write_text(json.dumps({**j, "rows": rows, "done": done}, ensure_ascii=False), encoding="utf-8")
        scores = lm.step(torch.tensor(chosen)[:, None], cache)
    (out / "tokens.json").write_text(json.dumps({**j, "rows": rows, "done": done, "seed": a.seed}, ensure_ascii=False), encoding="utf-8")
    print("lengths", [len(r) / 25 for r in rows], "ended by itself", done, f"{time.time() - t0:.0f}s", flush=True)


def render(a) -> None:
    os.environ["ACEMUSIC_ENCODER_BITS"] = "0"
    os.environ["ACEMUSIC_COMPILE"] = "0"
    import flash_lm  # noqa: F401 - 低い優先度にして GPU を隠す
    import soundfile as sf
    import torch
    from acemusic.backend.pytorch.audio_decoder import AceMusicFlashAudioDecoder
    from acemusic.backend.pytorch.dit import AceMusicFlashDiT

    torch.set_num_threads(a.threads)
    out = folder(a)
    j, t0 = read(out / "tokens.json"), time.time()
    models = Path(flash_lm.ACE) / "models"
    dit = AceMusicFlashDiT(models / "dit", device="cpu")
    condition = {"caption": j["plan"]["caption"], "lyrics": j["lyrics"], "duration_seconds": j["seconds"], "bpm": j["plan"]["bpm"],
                 "timesignature": "4", "keyscale": j["plan"]["keyscale"], "vocal_language": "ja"}

    class Wide(torch.nn.Module):                       # bf16 の表から引いた行だけ float32 にする
        def __init__(self, table):
            super().__init__()
            self.table = table
            self.weight = table.weight

        def forward(self, ids):
            return self.table(ids).float()

    dit.encoders = {name: (Wide(embed), tower.float()) for name, (embed, tower) in dit.encoders.items()}
    dit.prepare_condition(condition)
    dit.encoders = {name: (embed, None) for name, (embed, _) in dit.encoders.items()}      # 符号化は曲ごとに 1 回だけ
    dit.model.float()
    decoder = AceMusicFlashAudioDecoder(models / "decoder", device="cpu")
    print(f"loaded and encoded in {time.time() - t0:.0f}s", flush=True)
    for k, row in enumerate(j["rows"]):
        t0 = time.time()
        latent, info = dit.generate(row, condition, torch.zeros((0, 128)), seed=a.seed * 100 + k, steps=a.steps,
                                    sampler="ab3", full_context=True)
        t1 = time.time()
        audio = decoder.decode(latent)
        sf.write(str(out / f"take_{k}.wav"), audio.numpy(), 48000, subtype="PCM_24")
        print(f"take {k}: {len(row) / 25:.1f} s of music, DiT {t1 - t0:.0f}s ({info['nfe']} steps), decoder {time.time() - t1:.0f}s, "
              f"peak {float(audio.abs().max()):.2f}", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=("tokens", "render"))
    ap.add_argument("task")
    ap.add_argument("--section", type=int, default=0)
    ap.add_argument("--style", choices=tuple(STYLES), default="solo")
    ap.add_argument("--tempo", type=int, default=0)
    ap.add_argument("-n", type=int, default=2)
    ap.add_argument("--threads", type=int, default=3)
    ap.add_argument("--steps", type=int, default=15)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    (tokens if a.action == "tokens" else render)(a)

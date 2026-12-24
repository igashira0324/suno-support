"""採用テイクの音符を先に採って保存する (1 テイク 1 プロセス)。 python warm_notes.py TASK [TASK …] [--jobs 3]"""
import argparse, ctypes, json, os, sys, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]


def one(path: str):
    if os.name == "nt":
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
    import warnings; warnings.filterwarnings("ignore")
    sys.path.insert(0, str(ROOT / "server"))
    import resing
    t = time.time(); n = resing.notes_of_take(Path(path))
    return Path(path).name, len(n), round(time.time() - t, 1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("tasks", nargs="+"); ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    sys.path.insert(0, str(ROOT / "server"))
    import resing
    stems = []
    for task in a.tasks:
        meta = json.loads((ROOT / "outputs/vocal_overlay" / task / "overlay.json").read_text(encoding="utf-8"))
        stems += [str(s.stem) for s in resing.sources_of(meta)]
    t = time.time()
    with ProcessPoolExecutor(a.jobs) as ex:
        for r in ex.map(one, stems):
            print(*r, flush=True)
    print("total", round(time.time() - t, 1), "s")

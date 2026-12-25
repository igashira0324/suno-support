"""GPU の順番待ち。歌付与の各スクリプトが共通で使う。

  Lease      このワークスペース共通の GPU の利用予約。ほかの作業が使っていたら、終わるのを待つ
  make_room  GPU のメモリーが空くまで待つ (裏で回している言語モデルなど、GPU を使う Python を見て自分から退く作業がある)
  in_the_way 待っても空かない使い手がいるときの、利用者への言葉

親 (make_song.py やアプリ) が予約を持ったまま子を起動するときは、環境変数 VOCAL_ADD_GPU_HELD=1 を渡す。子は予約を取り直さない。
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

HELD = "VOCAL_ADD_GPU_HELD"
ACESTEP = ("127.0.0.1", 8101)                               # アプリの ACE-Step のサーバー
GIVE_WAY = 30.0                                             # 自分から退く作業が、退くまで待つ秒数
SERVER = str(Path(__file__).resolve().parents[2] / "server")


class Lease:
    """ほかの作業が使っているあいだ、patience 秒まで待つ。stopped() が真になったら、待つのをやめる。"""

    def __init__(self, patience: float = 300.0, purpose: str = "歌付与 (research/vocal_add)", stopped: Callable[[], bool] = lambda: False):
        self.patience, self.purpose, self.stopped, self.lease = patience, purpose, stopped, None

    def __enter__(self):
        if os.environ.get(HELD) == "1":
            return self
        if SERVER not in sys.path:
            sys.path.append(SERVER)
        from gpu_lease_holder import BackendGpuLease, describe, lease_paths
        lease, until, told = BackendGpuLease(*lease_paths()), time.time() + self.patience, False
        while not lease.acquire(self.purpose):
            holder = lease.other_holder()
            if self.stopped():
                raise SystemExit("止めました")
            if time.time() > until:
                raise SystemExit("GPU をほかの作業が使っています。終わってから、もう一度始めてください" + (f": {describe(holder, lease.clock())}" if holder else ""))
            if holder and not told:
                print(f"GPU が空くのを待っています (使用中: {describe(holder, lease.clock())})", flush=True)
                told = True
            time.sleep(5)
        self.lease, self.stop = lease, threading.Event()
        threading.Thread(target=self._beat, daemon=True).start()
        return self

    def _beat(self):
        while not self.stop.wait(20):
            self.lease.refresh()

    def __exit__(self, *_):
        if self.lease:
            self.stop.set()
            self.lease.release()
            self.lease = None


def free_mib() -> int:
    """空いている GPU メモリー (MiB)。nvidia-smi が無ければ、空いているとみなす。"""
    try:
        said = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=20)
        return int(said.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return 10 ** 6


def in_the_way(need: int = 9500) -> str:
    """need MiB の空きが無く、待っても空かない使い手がいるときに見せる文章。無ければ空。
    ACE-Step のサーバーは、仕事が無くてもモデルを GPU に置いたまま (12 GB のうち約 10 GB) で、自分からは退かない。"""
    if free_mib() >= need:
        return ""
    with socket.socket() as line:
        line.settimeout(0.5)
        if line.connect_ex(ACESTEP):
            return ""
    return ("ACE-Step が起動しているので、GPU のメモリーが足りません（曲を作っていないときも、約 10 GB 使います）。"
            "ACE-Step を止めるか、アプリを run_yue2_studio.bat で起動し直してから、もう一度始めてください。作りかけの曲は、続きから作れます")


def make_room(need: int, patience: float = 400.0) -> int:
    """need MiB 空くまで待つ。返すのは空いている量。空かなければ SystemExit。"""
    if free_mib() < need:
        import torch
        torch.zeros(1, device="cuda")                       # GPU を使う Python がいることを、ほかの作業に見せる
        began = time.time()
        while free_mib() < need:
            waited = time.time() - began
            if waited > GIVE_WAY and (reason := in_the_way(need)):
                raise SystemExit(reason)
            if waited > patience:
                raise SystemExit(f"GPU のメモリーが空きません（空き {free_mib() / 1024:.1f} GB、必要 {need / 1024:.1f} GB）。"
                                 "ComfyUI など、GPU を使うほかのプログラムを止めてから、続きを始めてください")
            time.sleep(3)
    return free_mib()


if __name__ == "__main__":
    print(f"GPU の空き {make_room(int(sys.argv[1]) if len(sys.argv) > 1 else 9500, *map(float, sys.argv[2:3]))} MiB", flush=True)      # gpu_turn.py [必要な MiB] [待つ秒数]

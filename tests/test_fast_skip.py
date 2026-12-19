"""VIP 可以直接跳過戰鬥：一開戰就有「跳過」，沒有倒數。

這時正常刷關一分鐘會點二、三十下。以前「一分鐘最多 20 下」不管有沒有效果都算，
會被誤判成失控、白停 30 秒。現在只算「點了畫面卻沒變」的點擊。

餵 40 場「跳過 → 再戰一次」（80 下，每一下畫面都有變），再過關：
應該完全沒有冷卻、照常過關。

    ./waterbot/.venv/bin/python tests/test_fast_skip.py
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "waterbot"))

import bot   # noqa: E402

W, H = 900, 1600
WIN = {"pid": 1, "wid": 1, "owner": "水世界", "title": "水世界",
       "x": 0, "y": 0, "w": W, "h": H}


def skippable(stage):
    return [("跳過", 650, int(H * 0.93), 1.0), (f"第{stage}關", 450, int(H * 0.04), 1.0)]


def defeat(stage):
    return [("再戰一次", 450, int(H * 0.79), 1.0), (f"第{stage}關", 450, int(H * 0.04), 1.0)]


def victory():
    return [("返回", 350, int(H * 0.79), 1.0), ("下一關", 650, int(H * 0.79), 1.0)]


SCRIPT = ([skippable(876), defeat(876)] * 40 + [skippable(876), victory()]
          + [skippable(877)] * 4)
step = {"i": 0}
clicks = []


def fake_ocr(img, langs=None, fast=False):
    i = min(step["i"], len(SCRIPT) - 1)
    step["i"] += 1
    return SCRIPT[i]


tmp = tempfile.mkdtemp()
buf = io.StringIO()
try:
    bot.OUT = tmp
    bot.CLEARS = os.path.join(tmp, "通關紀錄.txt")
    bot.BAND_TOP = 0.0
    bot.STUCK_COOLDOWN = 5.0
    bot.ocr = fake_ocr
    bot.grab = lambda win: np.zeros((H, W, 3), np.uint8)
    bot.click_bg = lambda win, px, py, scale=1.0, restore_cursor=True: (clicks.append(1), (px, py))[1]
    bot.covered_by = lambda *a, **k: []
    bot.find_windows = lambda **k: [WIN]
    bot.notify = lambda *a, **k: None
    bot.STOP_FILE = os.path.join(tmp, "STOP")
    sys.argv = ["bot.py", "--click-delay", "0", "--interval", "0.01", "--stop-after-stage", "877",
                "--warn-after-tries", "0"]
    t0 = time.time()
    with contextlib.redirect_stdout(buf):
        bot.main()
    took = time.time() - t0
    body = open(bot.CLEARS, encoding="utf-8").read()
finally:
    shutil.rmtree(tmp, ignore_errors=True)

out = buf.getvalue()
print(f"點了 {len(clicks)} 下，花 {took:.1f} 秒")
fails = []
if len(clicks) < 80:
    fails.append(f"應該點到 80 下以上，實際 {len(clicks)}")
if "先緩" in out:
    fails.append("每一下都有效，不該冷卻：" +
                 next(l for l in out.splitlines() if "先緩" in l))
if "876" not in body or "40 次" not in body:
    fails.append(f"876 關應該試了 40 次後過關：{body!r}")
if fails:
    print("失敗：")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("秒跳過刷關：一分鐘點超過 20 下也沒被當成失控。")

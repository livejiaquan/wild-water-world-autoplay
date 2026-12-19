"""點之前等一下：隨機範圍、固定秒數、不等，三種都照設定跑。

* 隨機 0.2-0.4：每一下點擊前等的時間落在範圍內、不是每次都一樣，
  點的位置在按鈕中心附近偏一點（不超過 JITTER_PX）。
* 固定 0.25：每次都等 0.25 秒左右，位置就是按鈕中心。
* 0：看到就點。
* 設定字串寫錯要被擋下來。

    ./waterbot/.venv/bin/python tests/test_click_delay.py
"""
import argparse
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
SKIP_AT = (650, int(H * 0.93))
RETRY_AT = (450, int(H * 0.79))


def skippable():
    return [("跳過", *SKIP_AT, 1.0), ("第876關", 450, int(H * 0.04), 1.0)]


def defeat():
    return [("再戰一次", *RETRY_AT, 1.0), ("第876關", 450, int(H * 0.04), 1.0)]


def victory():
    return [("返回", 350, int(H * 0.79), 1.0), ("下一關", 650, int(H * 0.79), 1.0)]


ROUNDS = 6


def run(delay):
    """跑 ROUNDS 場「跳過 → 再戰一次」再過關，回傳每一下的 (點擊前等了幾秒, 位置, 原按鈕位置)。"""
    script = [skippable(), defeat()] * ROUNDS + [skippable(), victory(),
                                                 [("第877關", 450, int(H * 0.04), 1.0)]]
    step = {"i": 0, "seen_at": None, "want": None}
    clicks = []

    def fake_ocr(img, langs=None, fast=False):
        i = min(step["i"], len(script) - 1)
        step["i"] += 1
        items = script[i]
        btn = next((it for it in items if it[0] in ("跳過", "再戰一次", "下一關")), None)
        if btn and step["want"] != (i, btn[0]):
            step["want"] = (i, btn[0])
            step["seen_at"] = time.time()
        return items

    def fake_click(win, px, py, scale=1.0, restore_cursor=True):
        btn = next(it for it in script[step["want"][0]]
                   if it[0] in ("跳過", "再戰一次", "下一關"))
        clicks.append((time.time() - step["seen_at"], (px, py), (btn[1], btn[2])))
        return px, py

    tmp = tempfile.mkdtemp()
    try:
        bot.OUT = tmp
        bot.CLEARS = os.path.join(tmp, "通關紀錄.txt")
        bot.BAND_TOP = 0.0
        bot.ocr = fake_ocr
        bot.grab = lambda win: np.zeros((H, W, 3), np.uint8)
        bot.click_bg = fake_click
        bot.covered_by = lambda *a, **k: []
        bot.find_windows = lambda **k: [WIN]
        bot.notify = lambda *a, **k: None
        bot.STOP_FILE = os.path.join(tmp, "STOP")
        sys.argv = ["bot.py", "--click-delay", delay, "--interval", "0.01",
                    "--stop-after-stage", "877", "--warn-after-tries", "0"]
        with contextlib.redirect_stdout(io.StringIO()):
            bot.main()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return clicks


fails = []

# ---- 設定字串 ----
for text, want in (("0.6-1.4", (0.6, 1.4)), ("0.6～1.4", (0.6, 1.4)),
                   ("0.3", (0.3, 0.3)), ("0", (0.0, 0.0))):
    if bot.parse_click_delay(text) != want:
        fails.append(f"「{text}」應該讀成 {want}，實際 {bot.parse_click_delay(text)}")
for bad in ("abc", "1.4-0.6", "-1"):
    try:
        bot.parse_click_delay(bad)
        fails.append(f"「{bad}」應該被擋下來")
    except argparse.ArgumentTypeError:
        pass
if bot.build_parser().parse_args([]).click_delay != (0.6, 1.4):
    fails.append("終端機版不帶參數時，預設應該是隨機 0.6～1.4 秒")

# ---- 隨機 ----
clicks = run("0.2-0.4")
waits = [c[0] for c in clicks]
print(f"隨機 0.2-0.4：點了 {len(clicks)} 下，等待 "
      f"{min(waits):.2f}～{max(waits):.2f} 秒")
if len(clicks) < ROUNDS * 2:
    fails.append(f"隨機模式應該點到 {ROUNDS * 2} 下以上，實際 {len(clicks)}")
if min(waits) < 0.2:
    fails.append(f"隨機模式有一下只等了 {min(waits):.2f} 秒，比 0.2 短")
if max(waits) > 0.4 + 0.3:      # 多給 OCR 和迴圈一點餘裕
    fails.append(f"隨機模式有一下等了 {max(waits):.2f} 秒，比 0.4 長太多")
if max(waits) - min(waits) < 0.05:
    fails.append("隨機模式每次等的時間幾乎一樣，沒有隨機")
offsets = [(p[0] - b[0], p[1] - b[1]) for _, p, b in clicks]
if any(abs(dx) > bot.JITTER_PX or abs(dy) > bot.JITTER_PX for dx, dy in offsets):
    fails.append(f"位置偏太多：{offsets}")
if len(set(offsets)) < 3:
    fails.append(f"位置沒有偏：{offsets}")

# ---- 固定 ----
clicks = run("0.25")
waits = [c[0] for c in clicks]
print(f"固定 0.25：點了 {len(clicks)} 下，等待 {min(waits):.2f}～{max(waits):.2f} 秒")
if min(waits) < 0.25 or max(waits) > 0.25 + 0.3:
    fails.append(f"固定模式應該每次等約 0.25 秒，實際 {min(waits):.2f}～{max(waits):.2f}")
if any(p != b for _, p, b in clicks):
    fails.append("固定模式應該點按鈕中心，不偏位置")

# ---- 不等 ----
clicks = run("0")
waits = [c[0] for c in clicks]
print(f"不等：點了 {len(clicks)} 下，最久 {max(waits):.2f} 秒")
if max(waits) > 0.2:
    fails.append(f"設 0 應該看到就點，實際最久等了 {max(waits):.2f} 秒")

if fails:
    print("失敗：")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("點擊前延遲：隨機、固定、不等三種都照設定。")

"""刷關：太久沒有進展（斷網、遊戲當住）發一次通知，但不停下來。

「有進展」= 點了一下，畫面真的換到別頁。跑的是 bot.main() 本人，餵假畫面：

1. VIP 秒跳過、一直輸（40 次）：每一下都有前進，不該發任何通知。
   「失敗幾次」的通知預設關掉，也不該響。
2. 刷到一半斷網：畫面在「載入中」和看不懂的斷線畫面之間跳來跳去
   （「卡在同一畫面」的計時會被這種跳動歸零，抓不到）。
   應該通知一次；恢復後照常過關；第二次卡住要再通知一次。

門檻設 1 秒、--max-stuck 設很大，讓測試幾秒內跑完。

    ./waterbot/.venv/bin/python tests/test_no_progress.py
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile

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


def lose(stage, n):
    return [skippable(stage), defeat(stage)] * n


def win(stage):
    return [skippable(stage), victory()]


# 斷網：轉圈的「載入中」和看不懂的畫面交替出現
OFFLINE = [[("載入中", 450, 800, 1.0)], [("網路連線中斷", 450, 800, 1.0)]] * 150


def run(script, extra):
    step = {"i": 0}
    sent = []

    def fake_ocr(img, langs=None, fast=False):
        i = min(step["i"], len(script) - 1)
        step["i"] += 1
        return script[i]

    tmp = tempfile.mkdtemp()
    buf = io.StringIO()
    try:
        bot.OUT = tmp
        bot.CLEARS = os.path.join(tmp, "通關紀錄.txt")
        bot.BAND_TOP = 0.0
        bot.ocr = fake_ocr
        bot.grab = lambda win: np.zeros((H, W, 3), np.uint8)
        bot.click_bg = lambda win, px, py, scale=1.0, restore_cursor=True: (px, py)
        bot.covered_by = lambda *a, **k: []
        bot.find_windows = lambda **k: [WIN]
        bot.STOP_FILE = os.path.join(tmp, "STOP")
        bot.notify = lambda title, msg, kind="stuck": kind != "done" and sent.append(msg)
        sys.argv = ["bot.py", "--click-delay", "0", "--interval", "0.01", "--max-stuck", "999"] + extra
        with contextlib.redirect_stdout(buf):
            bot.main()
        body = open(bot.CLEARS, encoding="utf-8").read() if os.path.exists(bot.CLEARS) else ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return sent, body


fails = []

defaults = bot.build_parser().parse_args([])
if True:
    if defaults.warn_after_tries != 0:
        fails.append(f"「失敗幾次」通知預設應該關閉，實際 {defaults.warn_after_tries}")
    if defaults.warn_no_progress != 300:
        fails.append(f"「沒進展」預設應該 300 秒，實際 {defaults.warn_no_progress}")

# 1. 秒跳過一直輸：完全不通知
sent, body = run(lose(876, 40) + win(876) + [skippable(877)] * 4,
                 ["--stop-after-stage", "877", "--warn-no-progress", "1"])
print("秒跳過刷關的通知：", sent)
if sent:
    fails.append(f"正常快速刷關不該有任何通知：{sent}")
if "876" not in body:
    fails.append("876 關應該照常過關")

# 2. 斷網兩次：各通知一次，不停下來
script = (lose(876, 5) + OFFLINE + lose(876, 5) + win(876)
          + OFFLINE + lose(877, 2) + win(877) + [skippable(878)] * 4)
sent, body = run(script, ["--stop-after-stage", "878", "--warn-no-progress", "1"])
stuck = [m for m in sent if "沒有進展" in m]
print("斷網的通知：", stuck)
if len(stuck) != 2:
    fails.append(f"斷網兩次應該各通知一次，共 2 次，實際 {len(stuck)} 次：{sent}")
if len(sent) != len(stuck):
    fails.append(f"不該有別的通知：{sent}")
if not ("876" in body and "877" in body):
    fails.append(f"通知後應該繼續刷，876、877 都要過關：{body!r}")

# 3. 門檻 0：關閉
sent, body = run(lose(876, 2) + OFFLINE + win(876) + [skippable(877)] * 4,
                 ["--stop-after-stage", "877", "--warn-no-progress", "0"])
if [m for m in sent if "沒有進展" in m]:
    fails.append(f"門檻 0 不該通知：{sent}")

if fails:
    print("失敗：")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("沒進展通知正確：快速刷不誤報、斷線各通知一次、不中斷，0 = 關閉。")

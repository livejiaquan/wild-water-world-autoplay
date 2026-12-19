"""刷關：同一關失敗超過設定次數，發一次「要不要調整位置」的通知，但不停下來。

跑的是 bot.main() 本人，餵假畫面：
  876 關輸 5 次才過、877 關輸 3 次才過，門檻設 2。
應該：876、877 各通知一次（不會每輸一次就通知），兩關都照常打過。
門檻設 0：完全不通知。

    ./waterbot/.venv/bin/python tests/test_try_warning.py
"""
import os
import shutil
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "waterbot"))

import bot   # noqa: E402

W, H = 900, 1600
FAKE_WIN = {"pid": 1, "wid": 1, "owner": "水世界", "title": "水世界",
            "x": 0, "y": 0, "w": W, "h": H}


def battle(stage):
    return [("1秒後可跳過戰鬥", 200, int(H * 0.90), 1.0),
            (f"第{stage}關", 450, int(H * 0.04), 1.0)]


def skippable(stage):
    return [("跳過", 650, int(H * 0.93), 1.0),
            (f"第{stage}關", 450, int(H * 0.04), 1.0)]


def defeat(stage):
    return [("再戰一次", 450, int(H * 0.79), 1.0),
            (f"第{stage}關", 450, int(H * 0.04), 1.0)]


def victory():
    return [("返回", 350, int(H * 0.79), 1.0),
            ("下一關", 650, int(H * 0.79), 1.0)]


def lose(stage):
    return [battle(stage)] * 2 + [skippable(stage)] + [defeat(stage)]


def win(stage):
    return [battle(stage)] * 2 + [skippable(stage)] + [victory()] * 2


SCRIPT = (lose(876) * 5 + win(876) + lose(877) * 3 + win(877) + [battle(878)] * 4)


def run(warn):
    step = {"i": 0}
    sent = []

    def fake_ocr(img, langs=None, fast=False):
        i = min(step["i"], len(SCRIPT) - 1)
        step["i"] += 1
        return SCRIPT[i]

    tmp = tempfile.mkdtemp()
    try:
        bot.OUT = tmp
        bot.CLEARS = os.path.join(tmp, "通關紀錄.txt")
        bot.BAND_TOP = 0.0
        bot.ocr = fake_ocr
        bot.grab = lambda win: np.zeros((H, W, 3), np.uint8)
        bot.click_bg = lambda win, px, py, scale=1.0, restore_cursor=True: (px, py)
        bot.covered_by = lambda *a, **k: []
        bot.find_windows = lambda **k: [FAKE_WIN]
        bot.STOP_FILE = os.path.join(tmp, "STOP")
        bot.notify = lambda title, msg, kind="stuck": sent.append((kind, msg))
        sys.argv = ["bot.py", "--click-delay", "0", "--interval", "0.01", "--stop-after-stage", "878",
                    "--warn-after-tries", str(warn)]
        rc = bot.main()
        body = open(bot.CLEARS, encoding="utf-8").read()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return rc, sent, body


fails = []

rc, sent, body = run(2)
tries = [m for k, m in sent if "調整" in m]
print("門檻 2 的通知：", tries)
if len(tries) != 2:
    fails.append(f"門檻 2：應該通知 2 次（876、877 各一次），實際 {len(tries)} 次")
else:
    if "876" not in tries[0] or "877" not in tries[1]:
        fails.append(f"通知的關卡不對：{tries}")
    if "2 次" not in tries[0]:
        fails.append(f"應該在第 2 次失敗時通知：{tries[0]}")
if not ("876" in body and "877" in body):
    fails.append("通知之後應該繼續刷，876、877 都要過關")

rc, sent, body = run(0)
tries = [m for k, m in sent if "調整" in m]
if tries:
    fails.append(f"門檻 0 不該通知：{tries}")

if fails:
    print("失敗：")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("失敗次數通知正確：每關一次、不中斷，0 = 關閉。")

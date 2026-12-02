"""敵方城市彈窗（「進攻」鈕）的判讀測試。用假的 OCR 結果，不需要截圖。

使用者回報：點正中央叫得出彈窗，但程式不會按「進攻」，手動按了之後
維修、出征都正常。這裡驗 read() 認得出這種彈窗、plan() 會按進攻。

    ./waterbot/.venv/bin/python tests/test_siege_attack.py
"""
import os
import sys
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "waterbot"))
try:
    import ocr  # noqa: F401,E402
except ImportError:                       # 不是 Mac（沒有 Vision）也能跑
    sys.modules["ocr"] = types.SimpleNamespace(ocr=lambda *a, **k: [])

import siege   # noqa: E402

W, H = 900, 1600
IMG = np.zeros((H, W, 3), np.uint8)
fails = []


def check(name, got, want):
    ok = got == want
    print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {got}")
    if not ok:
        print(f"        預期 {want}")
        fails.append(name)


def read(items, title_reads=()):
    """items：整張的 OCR；title_reads：放大重讀標題時回的結果。"""
    return siege.read(IMG, items, ocr_fn=lambda img: list(title_reads),
                      want_list=False)


MAP = [("城戰進行中", 450, 100, 0.9), ("進攻營地F0", 80, 500, 0.9)]
ATTACK = (450, 980)

print("── 敵方城市彈窗：標題讀得到 ──")
s = read(MAP + [("城市：營地F0", 450, 700, 0.9), ("進攻", *ATTACK, 0.9)],
         [("城市：營地F0", 1, 1, 0.9)])
check("認成城市彈窗", s.kind, "city")
check("有進攻鈕", s.buttons.get("進攻"), ATTACK)
a = siege.plan(s, None, centre_only=True)
check("按進攻", (a.kind, a.at), ("tap", ATTACK))

print("\n── 標題沒讀到「城市：」，只看到進攻鈕 ──")
s = read(MAP + [("進攻", *ATTACK, 0.9)])
check("還是認成城市彈窗（舊版當成地圖，一直點正中央）", s.kind, "city")
check("有進攻鈕", s.buttons.get("進攻"), ATTACK)

print("\n── 簡體與空白 ──")
for text in ("进攻", " 進 攻 "):
    s = read(MAP + [(text, *ATTACK, 0.9)])
    check(f"「{text}」算進攻鈕", s.buttons.get("進攻"), ATTACK)

print("\n── 不能誤認的 ──")
s = read(MAP)
check("左側清單的「進攻營地F0」不是按鈕", (s.kind, s.buttons), ("map", {}))
s = read(MAP + [("進攻營地F0", 450, 980, 0.9)])
check("正中央的城市名「進攻營地F0」也不是按鈕", s.kind, "map")
s = read(MAP + [("進攻", 450, 300, 0.9)])
check("畫面上半部的「進攻」字樣不算", s.kind, "map")
s = read(MAP + [("進攻", 450, 816, 0.9)])
check("正中央城市標籤被讀成「進攻」（y 0.51）不算", s.kind, "map")
s = read(MAP + [("進攻", 450, 1450, 0.9)])
check("最下面聊天室的「進攻」不算", s.kind, "map")
s = read(MAP + [("進攻", 100, 1000, 0.9)])
check("左側清單位置的「進攻」不算", s.kind, "map")
for text in ("攻城", "谁攻", "強攻", "進攻3次"):
    s = read(MAP + [(text, *ATTACK, 0.9)])
    check(f"「{text}」不算進攻鈕", s.kind, "map")
s = read([("城市爭奪戰", 450, 320, 0.9), ("今日城戰任務", 450, 500, 0.9),
          ("城戰進行中", 450, 400, 0.9), ("進攻", *ATTACK, 0.9)])
check("城市爭奪戰面板裡有「進攻」字樣：還是當面板（關掉，不按）", s.kind, "panel")
s = read(MAP + [("選擇艦隊", 450, 200, 0.9), ("進攻", *ATTACK, 0.9)])
check("選擇艦隊視窗不受影響", s.kind, "fleets")

print("\n── 我方城市彈窗（原本的流程）不受影響 ──")
s = read(MAP + [("城市：堡壘F2", 450, 700, 0.9), ("集結", 200, 950, 0.9),
                ("徵募", 350, 950, 0.9), ("守軍", 550, 950, 0.9),
                ("前往", 700, 950, 0.9)],
         [("城市：堡壘F2", 1, 1, 0.9)])
check("四顆鈕都在、沒有多出進攻", sorted(s.buttons), sorted(["集結", "徵募", "守軍", "前往"]))
check("按前往", siege.plan(s, "防守堡壘F2").at, (700, 950))

print("\n── 有設目標而且是別座城：不按 ──")
s = read(MAP + [("城市：營地E1", 450, 700, 0.9), ("進攻", *ATTACK, 0.9)],
         [("城市：營地E1", 1, 1, 0.9)])
check("回報開錯城市", siege.plan(s, "進攻營地F0").kind, "reset")
s = read(MAP + [("進攻", *ATTACK, 0.9)])
check("標題讀不到時先等，不直接按（交給主程式多看幾次）",
      siege.plan(s, "進攻營地F0").kind, "wait")

print("\n── 有前往就先按前往 ──")
s = siege.SiegeScreen("city", city="堡壘F2",
                      buttons={"前往": (500, 950), "進攻": ATTACK})
check("前往優先", siege.plan(s, None, centre_only=True).at, (500, 950))

print()
if fails:
    print(f"{len(fails)} 個失敗：", fails)
    sys.exit(1)
print("全部通過。")

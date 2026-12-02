"""回歸測試：每一張測試圖都是從真實遊戲畫面擷取的，不是合成的。

    ./waterbot/.venv/bin/python tests/test_detect.py

每個案例後面的註解說明它在防什麼。這些都是實測踩過的坑，
改 detect.py 之後請務必重跑。
"""
import os
import sys

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "waterbot"))

from detect import classify, _close  # noqa: E402
from ocr import ocr                  # noqa: E402

# 文字比對規則。大部分來自實際踩過的誤判。
# (OCR讀到的字, 關鍵字, 應不應該算命中, 這條在防什麼)
MATCH_CASES = [
    ("開戰", "開戰", True,  "正常命中"),
    ("下一關4", "下一關", True,  "按鈕帶倒數「下一關(4)」，尾端數字要忽略"),
    ("下一闕", "下一闕", True,  "關→闕 誤認，靠清單裡的變體比對，不靠模糊"),
    ("再戟一次", "再戟一次", True,  "戰→戟 誤認，同樣走變體清單"),
    ("下一闕", "下一關", False, "不做模糊比對：變體必須明確列出才算"),
    ("下一页", "下一關", False, "真實詞彙，只差最後一字，絕不能當成過關鍵"),
    ("下一级", "下一關", False, "同上，出現在別款遊戲畫面上"),
    ("城战", "开战", False, "兩字關鍵字不得放寬：實測誤判成開戰"),
    ("甙战", "开战", False, "同上，出現在 648 元儲值畫面上"),
    ("提战", "开战", False, "同上，也在儲值畫面上"),
    ("挑戰", "開戰", False, "兩字關鍵字不得放寬"),
    ("闖關", "闖關", True,  "導覽列那顆按鈕"),
    ("闖關通過第20關", "闖關", False, "任務文字，長度上限要擋掉"),
    ("闖關衝榜", "闖關", False, "活動標題，同樣不是按鈕"),
    ("那開戰進來", "開戰", False, "影片字幕整句話不得算成按鈕"),
]

FIX = os.path.join(HERE, "fixtures")

# (檔名, 預期狀態, 預期點擊位置, 這個案例在防什麼)
CASES = [
    ("stage_select.jpg", "STAGE_SELECT", None,
     "關卡畫面要認得出「開戰」"),
    ("battle_countdown.jpg", "BATTLE", None,
     "戰鬥中、跳過鍵還在倒數時要乖乖等，不能亂點"),
    ("skippable.jpg", "SKIPPABLE", (675, 1512),
     "倒數結束、跳過鍵出現就要點它，省掉整場戰鬥"),
    ("defeat.jpg", "DEFEAT", (479, 1284),
     "戰鬥失敗要點「再戰一次」"),
    ("victory_clean.jpg", "VICTORY", (711, 511),
     "勝利要點「下一關」(711)，不能點左邊的「返回」(568)"),
    ("victory_btn_countdown.jpg", "VICTORY", (712, 512),
     "按鈕文字是「下一關(4)」帶倒數，尾端數字不能害比對失敗"),
    ("victory_garbled_banner.jpg", "VICTORY", (723, 531),
     "橫幅被 OCR 讀成「挑郫膀朻」時，仍要靠按鈕認出這是勝利畫面"),

    ("main_menu.jpg", "MAIN_MENU", (87, 2003),
     "主畫面要認得左下角導覽列的「闖關」，才能自己進去推關"),

    # 以下三張都曾被誤判成「該點」的畫面，必須維持在不動作的狀態。
    ("notclick_purchase.jpg", "UNKNOWN", None,
     "648 元儲值畫面：「甙战」曾被當成「开战」按鈕"),
    ("notclick_promo_nextpage.jpg", "UNKNOWN", None,
     "活動彈窗：「下一页」曾被當成「下一關」按鈕"),
    ("notclick_quest_text.jpg", "UNKNOWN", None,
     "任務文字「闖關通過第20關」含有「闖關」，但不是那顆按鈕"),
    ("notclick_siege.jpg", "UNKNOWN", None,
     "攻城介面：「城战」曾被當成「开战」按鈕"),
]

TOL = 12   # 座標容許誤差（像素）


def main_btn_region():
    """「闖關」的位置保險：主畫面上還有「商城」和「首充」，點錯就是儲值頁。

    所以除了文字對，還要求它出現在左下角導覽列。這裡直接餵假的 OCR 結果，
    確認同樣的文字出現在危險位置時會被拒絕。
    """
    fails = []
    print("\n── 「闖關」必須出現在左下角才算 ──")
    w, h = 1000, 2000
    probes = [
        (0.09, 0.99, "MAIN_MENU", "左下角導覽列，正常位置"),
        (0.93, 0.19, "UNKNOWN", "商城的位置"),
        (0.93, 0.58, "UNKNOWN", "首充的位置"),
        (0.50, 0.50, "UNKNOWN", "畫面正中央"),
    ]
    for fx, fy, want, why in probes:
        got = classify([("闖關", int(fx * w), int(fy * h), 1.0)], w, h)
        ok = got.state == want
        print(f"[{'ok  ' if ok else 'FAIL'}] x={fx:.2f} y={fy:.2f} -> "
              f"{got.state:<13} ({why})")
        if not ok:
            fails.append(f"闖關在 ({fx},{fy}) 判成 {got.state}，預期 {want}")
    return fails


def popup():
    """活動彈窗（12/2 實機截圖「感恩盛宴」）：點旁邊空白處，不能點「前往活動」。"""
    fails = []
    print("\n── 活動彈窗：點旁邊空白處關掉 ──")
    img = cv2.imread(os.path.join(FIX, "popup_event_thanksgiving.jpg"))
    h, w = img.shape[:2]
    items = ocr(img)
    s = classify(items, w, h, img)
    go = next(i for i in items if "前往活動" in i[0])
    x, y = s.click if s.click else (0, 0)
    checks = [
        ("認成活動彈窗（不是主畫面，雖然讀得到「闖關」）", s.state, "POPUP"),
        # 「前往活動」按鈕寬約 0.22w，中心 0.50 → 左緣約 0.39
        ("點的位置離「前往活動」夠遠", abs(x - go[1]) > 0.2 * w, True),
        ("點在卡片下緣（0.80）以下", y / h > 0.82, True),
        ("沒點到左邊黑邊（遊戲從 0.097 開始）", x / w > 0.12, True),
        ("沒點到最下面的導覽列（0.91 以下）", y / h < 0.91, True),
    ]
    for name, got, want in checks:
        ok = got == want
        print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {got!r}")
        if not ok:
            fails.append(name)
    return fails


def band_agrees():
    """主迴圈在等結果時只掃畫面下方那一條來搶速度。

    這個最佳化成立的前提是：會觸發點擊的畫面，只掃下方條的判讀結果
    必須和掃全張完全一致（狀態與座標都是）。這裡就是驗這件事。
    """
    import bot  # noqa: PLC0415  —— 只為了拿 BAND_TOP，避免常數寫兩份
    fails = []
    print("\n── 只掃下方按鈕區時，判讀要和掃全張一致 ──")
    for name, want_state, want_click, _ in CASES:
        if want_state not in ("DEFEAT", "VICTORY", "SKIPPABLE",
                              "STAGE_SELECT", "MAIN_MENU"):
            continue
        img = cv2.imread(os.path.join(FIX, name))
        h, w = img.shape[:2]
        full = classify(ocr(img), w, h)
        y0 = int(h * bot.BAND_TOP)
        band_items = [(t, x, y + y0, c) for t, x, y, c in ocr(img[y0:])]
        band = classify(band_items, w, h)
        ok = (full.state == band.state and full.click is not None
              and band.click is not None
              and abs(full.click[0] - band.click[0]) <= TOL
              and abs(full.click[1] - band.click[1]) <= TOL)
        print(f"[{'ok  ' if ok else 'FAIL'}] {name:<30} "
              f"全張 {full.state}{full.click} / 下方條 {band.state}{band.click}")
        if not ok:
            fails.append(f"{name}: 下方條判讀與全張不一致")
    return fails


def run():
    fails = []

    print("── 文字比對規則 ──")
    for text, key, want, why in MATCH_CASES:
        got = _close(text, key, 1)
        mark = "ok  " if got == want else "FAIL"
        print(f"[{mark}] 「{text}」vs「{key}」-> {got}")
        print(f"        ({why})")
        if got != want:
            fails.append(f"比對「{text}」vs「{key}」: 得到 {got}，預期 {want}")

    print("\n── 真實畫面判讀 ──")
    for name, want_state, want_click, why in CASES:
        path = os.path.join(FIX, name)
        img = cv2.imread(path)
        if img is None:
            fails.append(f"{name}: 讀不到測試圖")
            continue
        h, w = img.shape[:2]
        s = classify(ocr(img), w, h)

        bad = []
        if s.state != want_state:
            bad.append(f"狀態 {s.state} != 預期 {want_state}")
        if want_click is not None:
            if s.click is None:
                bad.append("沒給點擊座標")
            else:
                dx = abs(s.click[0] - want_click[0])
                dy = abs(s.click[1] - want_click[1])
                if dx > TOL or dy > TOL:
                    bad.append(f"座標 {s.click} 偏離預期 {want_click}")

        mark = "FAIL" if bad else "ok  "
        print(f"[{mark}] {name:<30} {s.state:<13} {s.click}")
        print(f"        ({why})")
        if bad:
            for b in bad:
                print(f"        !! {b}")
            fails.append(f"{name}: " + "; ".join(bad))

    fails += main_btn_region()
    fails += band_agrees()
    fails += popup()

    print()
    if fails:
        print(f"{len(fails)} 個案例失敗：")
        for f in fails:
            print("  -", f)
        return 1
    print(f"全部 {len(CASES) + len(MATCH_CASES)} 個案例通過。")
    return 0


if __name__ == "__main__":
    sys.exit(run())

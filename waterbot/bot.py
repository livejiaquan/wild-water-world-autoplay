#!/usr/bin/env python3
"""瘋狂水世界 自動刷關。

每隔一段時間截一次遊戲視窗 → OCR 讀出畫面上的字 → 判斷是哪個畫面
→ 只在認得的畫面上點已知的按鈕。游標會瞬移過去點一下再立刻回來，
鍵盤焦點不會被搶走。

    python3 bot.py --check      先檢查環境與權限
    python3 bot.py --list       列出目前所有視窗
    python3 bot.py --dry-run    只看它想點哪裡，不真的點
    python3 bot.py              開跑
停止：Ctrl-C，或在這個資料夾 touch STOP

刻意的取捨：看不懂的畫面一律不點，只存圖與 log。這遊戲有儲值介面，
寧可停下來等人，也不要在不認得的彈窗上亂點。
"""
import argparse
import json
import os
import random
import subprocess

import cv2
from collections import Counter, deque
import signal
import sys
import time

import alerts
from detect import Screen, classify
from keys import Keys
from ocr import ocr
from runlog import RunLog, human_time
from winio import (find_windows, grab, click_bg, click_front,
                   img_scale, covered_by, user_idle)

HERE = os.path.dirname(os.path.abspath(__file__))
STOP_FILE = os.path.join(HERE, "STOP")
# 圖形介面按「暫停」時放這個檔，拿掉就繼續。主程式在安全的時間點才停，
# 不會停在點擊到一半。
PAUSE_FILE = os.path.join(HERE, "PAUSE")
OUT = os.path.join(HERE, "out")
# 通關紀錄放在主目錄（使用者雙擊 終端機版-刷關.command 的那個資料夾），
# 不放在 waterbot/out 裡 —— 不懂程式的人不會想往資料夾深處找。
CLEARS = os.path.join(os.path.dirname(HERE), "通關紀錄.txt")

# 哪些狀態要點、點完最多等多久（秒）。這只是上限：點完會以 FAST_POLL 的
# 節奏快速複查，畫面一離開原狀態就立刻往下，不會傻等滿。
ACTIONS = {
    "DEFEAT":       ("再戰一次", 2.5),
    "VICTORY":      ("下一關",   2.5),
    "SKIPPABLE":    ("跳過",     1.2),
    "STAGE_SELECT": ("開戰",     3.0),
    "MAIN_MENU":    ("闖關",     3.0),
    "POPUP":        ("旁邊空白處（關彈窗）", 2.0),   # 只有 --auto 才點
}

# 節奏是依畫面調整的，因為每種等待的性質不一樣：
#   * 剛點完「跳過」→ 結果不是勝利就是失敗，幾乎立刻出現，要盯緊。
#   * 戰鬥中還在倒數 → 還要幾秒是畫面上寫好的，沒必要一直看，
#     直接睡到快結束再醒來，省下大量 OCR。
# 畫面狀態的白話說法，印在終端機上給人看
HUMAN_STATE = {
    "BATTLE": "戰鬥中",
    "SKIPPABLE": "準備跳過",
    "DEFEAT": "這場輸了，重來",
    "VICTORY": "過關了",
    "STAGE_SELECT": "關卡畫面",
    "MAIN_MENU": "主畫面",
    "POPUP": "活動彈窗",
    "LOADING": "載入中",
    "NEEDS_HUMAN": "看不清按鈕，等一下",
    "UNKNOWN": "沒看過的畫面，沒動作",
}

# 遊戲視窗可能叫中文也可能叫英文，預設都試。
# 找不到時不自動猜 —— 猜錯會點到別的 App，寧可請人確認。
APP_HINTS = ("水世界", "Water World", "WaterWorld", "Wild Water")


def looks_like_game(w):
    """直式、夠大的視窗才像手機遊戲。只拿來提示，不拿來自動選。"""
    return w["h"] > w["w"] * 1.2 and w["w"] >= 300


class Control:
    """暫停與結束的旗標。鍵盤那邊改它，主迴圈這邊讀它。"""

    def __init__(self):
        self.paused = False
        self.stop_requested = False
        self.file_paused = False   # 上次看到 PAUSE 檔的狀態

    def toggle_pause(self):
        self.paused = not self.paused
        return self.paused


# 點了卻沒反應時的處理。實際掛機遇過：畫面停在同一頁，點二十次都沒動靜，
# 人回來手動點卻正常。最可能是螢幕睡著後 App 不再處理事件。
# 所以先防止螢幕睡，真的點不動時再把視窗帶到前景點（會短暫搶焦點），
# 而且無論如何都不要結束 —— 人不在場時結束掉，等於整晚白跑。
INEFFECTIVE_BEFORE_FRONT = 3    # 連續幾次沒反應就改用前景點擊
INEFFECTIVE_BEFORE_WARN = 8     # 連續幾次沒反應就跳通知提醒
STUCK_COOLDOWN = 30.0           # 判定失控後先緩一緩再繼續
# 不管有沒有效果，一分鐘點超過這麼多下就當成暴衝。只是保險：
# VIP 可以直接跳過戰鬥時，正常刷關一分鐘就會點二、三十下，所以要比那高很多。
HARD_CLICKS_PER_MIN = 90

# 按鈕被別的視窗蓋住時，預設禮貌地跳過不點 —— 使用者可能正在用那個視窗。
# 但人要是走開了，一直禮讓就等於整晚停擺。所以連續被擋夠久、而且確定
# 人沒在動電腦，就把遊戲拉到前景點一下（遮擋自然就不在上面了）再還回去。
BLOCKED_BEFORE_BREAK = 10.0     # 連續被擋幾秒才考慮突破
IDLE_BEFORE_BREAK = 30.0        # 使用者要幾秒沒動過才算「不在」

FAST_POLL = 0.12      # 剛點完、等畫面轉場時的複查間隔
MIN_SETTLE = 0.15     # 點完至少先等這麼久再看，避免看到點擊前的殘影
NAP_CHUNK = 0.5          # 長時間等待切成小段，Ctrl-C 和 STOP 才會即時生效
MAX_NAP = 3.0            # 倒數再長也不會一次睡超過這麼久 —— 戰鬥有可能
                         # 在倒數結束前就分出勝負，睡滿會慢一拍

# 所有按鈕都在畫面下方這一段。剛點完、等結果出現的那幾百毫秒只掃這一條，
# 實測 OCR 從 112ms 降到 61ms，而且會觸發動作的判讀結果完全一致。
# 其餘時候仍掃全張，才讀得到關卡編號與結算橫幅。
BAND_TOP = 0.68

# 關卡編號要連續讀到同一個值幾次才採信。OCR 偶爾會把某一位數字認錯
# （實際遇過 885 被讀成 835），單次讀數不可靠，但誤讀是零星的，
# 正確值一定佔多數。用已經在做的那些幀投票，不需要額外 OCR，所以不會變慢。
STAGE_VOTES = 7          # 參考最近幾次讀數
STAGE_MIN_VOTES = 2      # 至少要有幾票才算數


# 點之前先等一下，不要按鈕一出現就秒點。人看到按鈕再點要 0.5～1.5 秒，
# 而且每次不一樣；程式 0.2 秒內、每次一樣地點，是最容易被看出來的地方。
DEFAULT_CLICK_DELAY = "0.6-1.4"
JITTER_PX = 8            # 隨機模式下，點的位置在按鈕中心上下左右各偏最多幾個截圖像素


def parse_click_delay(text):
    """「0.6-1.4」→ (0.6, 1.4) 隨機；「0.3」→ (0.3, 0.3) 固定；「0」→ 不等。"""
    t = str(text).strip().replace("～", "-").replace("~", "-")
    try:
        if "-" in t:
            lo, hi = (float(x) for x in t.split("-", 1))
        else:
            lo = hi = float(t)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"看不懂「{text}」：隨機寫成 0.6-1.4，固定寫成 0.3，不等寫 0")
    if lo < 0 or hi < lo:
        raise argparse.ArgumentTypeError(f"「{text}」的秒數不合理")
    return lo, hi


def humanize(click, delay):
    """回傳 (點之前要等幾秒, 實際要點的位置)。

    範圍的兩端不同才算隨機：等待時間在範圍內隨機取，位置也偏一點。
    兩端相同就是固定等待，位置照按鈕中心點。
    """
    lo, hi = delay
    if hi > lo:
        x, y = click
        return (random.uniform(lo, hi),
                (x + random.randint(-JITTER_PX, JITTER_PX),
                 y + random.randint(-JITTER_PX, JITTER_PX)))
    return lo, click


def next_wait(screen, idle_interval):
    """決定下一次什麼時候看畫面，回傳 (要等幾秒, 下一圈是否只掃下方條)。

    戰鬥中畫面會寫「還要 N 秒才能跳過」，但那個 N 是整數：顯示「1 秒」時，
    真實剩餘落在 0 到 1 秒之間。所以**最後一秒不能用睡的** ——
    睡下去最壞會比跳過鍵晚 0.75 秒才發現，比固定輪詢還慢。
    改成還早時睡掉（省 OCR），剩最後一秒才密集盯著（搶反應）。
    """
    if screen.state == "BATTLE" and screen.countdown:
        if screen.countdown >= 2:
            wait = min(MAX_NAP, screen.countdown - 1.0)
            # 被 MAX_NAP 截斷代表醒來時還在倒數中，那一圈仍要掃全張
            return wait, (screen.countdown - 1.0) <= MAX_NAP
        return FAST_POLL, True          # 最後一秒，緊盯著跳過鍵
    return idle_interval, False


def confirmed_stage(votes):
    """從最近的讀數裡取多數，票數不足就回 None（寧可不知道也不要猜錯）。"""
    if not votes:
        return None
    val, n = Counter(votes).most_common(1)[0]
    return val if n >= STAGE_MIN_VOTES else None

running = True


def on_sigint(*_):
    global running
    running = False
    print("\n收到中斷，收工。")


def pick_window(name_hint, verbose=False):
    wins = find_windows(min_size=300)
    if verbose:
        print("目前畫面上夠大的視窗：")
        for w in wins:
            mark = "  <- 形狀像手機遊戲" if looks_like_game(w) else ""
            print(f"  [{w['owner']}] {w['title']}  {w['w']}x{w['h']} "
                  f"@({w['x']},{w['y']})  pid={w['pid']}{mark}")
    hints = [h.strip().lower() for h in name_hint.split(",") if h.strip()]
    cand = [w for w in wins
            if any(h in (w["owner"] + " " + w["title"]).lower() for h in hints)]
    if not cand:
        return None
    cand.sort(key=lambda w: (w["h"] <= w["w"], -w["w"] * w["h"]))  # 直式優先
    return cand[0]


TITLE = "自動刷關"


def notify(title, msg, kind="stuck"):
    """Mac 通知，有設定的話手機也收得到。哪幾種要通知，在介面的「通知」分頁選。"""
    return alerts.send(kind, title, msg)


def keep_awake():
    """擋住螢幕睡眠，直到本行程結束。

    螢幕睡著之後遊戲不再更新畫面、合成點擊也打不進去，
    這是掛機整晚回來發現沒在動的最可能原因。
    """
    try:
        return subprocess.Popen(
            ["caffeinate", "-di", "-w", str(os.getpid())],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:            # noqa: BLE001
        return None


def look(app_hint):
    """印出現在遊戲畫面上讀到的所有文字與判斷結果，並存一張圖。

    辨識不出來的時候，這是最快找出原因的方式：可以直接看到
    OCR 到底讀到什麼、程式判成什麼、以及按鈕被認在哪個位置。
    """
    win = pick_window(app_hint)
    if not win:
        print(f"找不到名稱包含 {app_hint} 的視窗。\n")
        pick_window("", verbose=True)
        maybe = [w for w in find_windows(min_size=300) if looks_like_game(w)]
        if maybe:
            print("\n這些視窗的形狀像手機遊戲：")
            for w in maybe:
                print(f"  [{w['owner']}] {w['title']}")
            print(f"\n如果遊戲是上面其中一個，用它的名字再試一次，例如：")
            print(f"  bot.py --look --app \"{maybe[0]['owner']}\"")
        else:
            print("\n沒看到形狀像手機遊戲的視窗。請確認遊戲開著、"
                  "而且沒有縮到最小。")
        return 1

    print(f"視窗：[{win['owner']}] {win['title']} "
          f"{win['w']}x{win['h']} @({win['x']},{win['y']})")
    img = grab(win)
    h, w = img.shape[:2]
    print(f"截圖：{w}x{h}（每個視窗點 = {img_scale(win, img):.0f} 像素）\n")

    items = ocr(img)
    print(f"讀到 {len(items)} 段文字（依由上而下排列）：")
    for text, cx, cy, conf in sorted(items, key=lambda r: r[2]):
        print(f"  ({cx:5d},{cy:5d})  x={cx/w:.3f} y={cy/h:.3f}  "
              f"conf={conf:.2f}  {text!r}")

    s = classify(items, w, h)
    print(f"\n判斷結果：{s.state}（{HUMAN_STATE.get(s.state, '')}）")
    if s.stage:
        print(f"關卡編號：{s.stage}")
    if s.click:
        print(f"會點這裡：{s.click}  "
              f"x={s.click[0]/w:.3f} y={s.click[1]/h:.3f}")
    if s.note:
        print(f"備註：{s.note}")

    if s.click:
        blockers = covered_by(win, s.click[0], s.click[1],
                              img_scale(win, img))
        if blockers:
            print(f"\n⚠️  這個位置被擋住了，所以不會點：")
            for b in blockers:
                print(f"      {b}")
            print("      （把那個視窗移開，或讓遊戲視窗不要被壓到）")
        else:
            print("\n這個位置沒有被別的視窗蓋住，可以點。")
    print(f"使用者已閒置 {user_idle():.0f} 秒")

    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, "look.png")
    shot = img.copy()
    if s.click:
        cv2.circle(shot, s.click, int(h * 0.02), (0, 0, 255), 3)
    cv2.imwrite(path, shot)
    print(f"\n畫面已存到 {path}（紅圈是它打算點的位置）")
    if s.state == "UNKNOWN":
        print("\n判不出來的話，把上面這整段和那張圖一起回報，就能找出原因。")
    return 0


def build_parser():
    ap = argparse.ArgumentParser(
        description="瘋狂水世界 自動刷關",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--app", default=",".join(APP_HINTS),
                    help="遊戲視窗名稱關鍵字，可用逗號分隔多個")
    ap.add_argument("--interval", type=float, default=0.5, help="每幾秒看一次")
    ap.add_argument("--dry-run", action="store_true", help="只印不點")
    ap.add_argument("--auto", action="store_true",
                    help="遊戲沒開就自己打開，看到活動彈窗就點旁邊空白處關掉")
    ap.add_argument("--list", action="store_true", help="列出所有視窗後結束")
    ap.add_argument("--check", action="store_true", help="檢查環境與權限後結束")
    ap.add_argument("--look", action="store_true",
                    help="看一眼現在的遊戲畫面：印出讀到的每一行字和判斷結果")
    ap.add_argument("--max-stuck", type=float, default=300,
                    help="同一個畫面卡住幾秒就停（預設 300）")
    ap.add_argument("--max-clicks-per-min", type=int, default=20,
                    help="一分鐘內「點了畫面卻沒變」超過幾下就先冷卻（預設 20）。"
                         "有讓畫面前進的點擊不算")
    ap.add_argument("--click-delay", type=parse_click_delay,
                    default=parse_click_delay(DEFAULT_CLICK_DELAY),
                    help="看到按鈕後等幾秒再點。寫範圍（例如 0.6-1.4）就每次隨機取，"
                         "點的位置也會偏一點；寫單一數字（例如 0.3）就固定等那麼久；"
                         f"0 = 看到就點。預設 {DEFAULT_CLICK_DELAY}")
    ap.add_argument("--stop-after-stage", type=int, default=None,
                    help="打到第幾關就收工")
    ap.add_argument("--warn-after-tries", type=int, default=0,
                    help="同一關失敗超過幾次就發一次通知問要不要調整位置，"
                         "不會停下來（預設 0 = 不通知）。VIP 秒跳過時幾十次一兩分鐘"
                         "就到了，所以預設關掉")
    ap.add_argument("--warn-no-progress", type=float, default=300,
                    help="幾秒都沒有「點了畫面就前進」就發一次通知，可能是斷線或卡住，"
                         "不會停下來（預設 300，0 = 不通知）")
    return ap


def main():
    args = build_parser().parse_args()

    if args.list:
        pick_window("", verbose=True)
        return 0
    if args.check:
        import preflight
        return preflight.main(args.app)
    if args.look:
        return look(args.app)

    signal.signal(signal.SIGINT, on_sigint)
    os.makedirs(OUT, exist_ok=True)
    if os.path.exists(STOP_FILE):
        os.remove(STOP_FILE)

    log = RunLog(OUT, clears_path=CLEARS)
    log.line(f"參數: {vars(args)}")

    kb = Keys()
    ctl = Control()
    awake = keep_awake()
    if awake:
        log.line("已擋住螢幕睡眠（caffeinate），程式結束就自動解除")


    win = pick_window(args.app)
    if not win and args.auto:            # 乾跑也開：只是打開 App，不點東西
        import launch
        win = launch.launch(pick_window, args.app, log)
    if not win:
        log.say("找不到遊戲視窗。請確認遊戲開著、而且沒有縮到最小。")
        log.say("想知道它看到哪些視窗，跑：bot.py --look")
        log.finish({}, "找不到遊戲視窗")
        return 1

    log.say(f"盯著：[{win['owner']}] {win['title']} "
            f"{win['w']}x{win['h']} @({win['x']},{win['y']})")
    log.say(f"每 {args.interval}s 看一次。")
    lo, hi = args.click_delay
    if hi > lo:
        log.say(f"點之前隨機等 {lo:g}～{hi:g} 秒，位置也會偏一點。")
    elif lo > 0:
        log.say(f"點之前固定等 {lo:g} 秒。")
    else:
        log.say("看到按鈕就點，不等。")
    if kb.ok:
        log.say("按 空白鍵 暫停／繼續，按 q 結束。")
    else:
        log.say("停止：Ctrl-C 或 touch STOP")
    if args.dry_run:
        log.say("** 乾跑模式：只會說它想點哪裡，不會真的點 **")
    log.say(f"紀錄寫在 {OUT}/run.log")
    log.say("通關紀錄：主目錄的「通關紀錄.txt」（最新的在最上面）")

    last_state, last_change = None, time.time()
    click_times, stage_seen, stats = [], None, {}
    wasted_times = []             # 「點了但畫面沒變」的時間點，用來判斷失控
    stage_started = time.time()   # 目前這一關是什麼時候開始的
    attempts = 0                  # 這一關失敗重試了幾次
    warned_tries = False          # 這一關已經發過「試太多次」的通知了
    cleared = []                  # 這次執行通過了哪幾關
    ineffective = 0               # 連續幾次「點了但畫面沒變」
    warned_stuck = False          # 已經跳過通知了，不要一直跳
    # 「有進展」= 點了一下，畫面真的換到別頁。正常刷關不管關卡難不難，
    # 幾秒就有一次；斷網或遊戲當住時就不會有。不看關卡編號、也不看狀態
    # 有沒有跳來跳去，所以 OCR 讀錯不會讓它誤報或歸零。
    last_progress = time.time()
    warned_no_progress = False
    blocked_since = None          # 從什麼時候開始被遮擋
    stage_votes = deque(maxlen=STAGE_VOTES)   # 最近幾次讀到的關卡編號
    victory_pending = False       # 點了「下一關」，還在等畫面離開勝利頁
    victory_stage = None          # 點下去的當下，確認過的關卡編號
    waking_for_skip = False       # 這一圈是倒數睡醒的，直接找「跳過」
    reason = "正常結束"
    last_shot = {}        # 狀態 -> 上次存圖時間，避免同一種狀況狂存
    pending = None        # (剛點過的狀態, 等待截止時間)

    def read(img, band_only):
        """OCR 一張截圖。band_only 時只掃下方按鈕區，座標換算回整張。"""
        if not band_only:
            return ocr(img)
        y0 = int(img.shape[0] * BAND_TOP)
        return [(t, x, y + y0, c) for t, x, y, c in ocr(img[y0:])]

    def handle_keys():
        """處理按鍵和介面的 PAUSE 檔。回傳 False 代表使用者要結束。"""
        want = os.path.exists(PAUSE_FILE)
        if want != ctl.file_paused:
            ctl.file_paused = want
            if want != ctl.paused:
                ctl.toggle_pause()
                log.say("⏸  已暫停（介面按了暫停）。" if want
                        else "▶️  繼續（介面按了繼續）。")
        k = kb.get()
        if k is None:
            return True
        if k == "q":
            log.say("按了 q，收工。")
            return False
        if k in (" ", "p"):
            ctl.toggle_pause()
            if ctl.paused:
                log.say("⏸  已暫停。你可以自己操作遊戲，"
                        "按空白鍵繼續（按 q 結束）。")
            else:
                kb.drain()
                log.say("▶️  繼續。")
        return True

    def wait_while_paused():
        """暫停期間什麼都不做，只等按鍵。回傳 False 代表要結束。"""
        while ctl.paused and running:
            if os.path.exists(STOP_FILE):
                return False
            if ctl.stop_requested:
                return False
            if not handle_keys():
                return False
            time.sleep(0.08)
        return True

    quit_key = [False]

    def nap(seconds):
        """睡一段時間，但切成小段，讓 Ctrl-C 和 STOP 檔能即時生效。"""
        end = time.time() + seconds
        while running and time.time() < end:
            if os.path.exists(STOP_FILE):
                return
            if not handle_keys():
                quit_key[0] = True   # 睡的時候按了 q：記下來，不然這個按鍵就丟了
                return
            if ctl.paused or ctl.stop_requested:
                return          # 交給主迴圈處理暫停或結束
            time.sleep(min(0.1, max(0.0, end - time.time())))

    def maybe_snapshot(tag, img, items, note, every=60.0):
        """同一種狀況最多每 every 秒留一張圖。

        不限制的話，一段長時間看不懂的畫面會每 1.2 秒寫一張 PNG，
        整晚跑下來足以塞爆硬碟。
        """
        now = time.time()
        if now - last_shot.get(tag, 0) < every:
            return False
        last_shot[tag] = now
        log.snapshot(img, tag, items, note)
        return True

    try:
        while running:
            if os.path.exists(STOP_FILE):
                reason = "看到 STOP 檔"
                log.say("收工。")
                break

            if quit_key[0] or not handle_keys():
                reason = "使用者按鍵結束"
                break
            if ctl.stop_requested:
                reason = "從控制頁按了結束"
                log.say("從控制頁收到結束，收工。")
                break
            if ctl.paused:
                paused_at = time.time()
                if not wait_while_paused():
                    reason = "使用者在暫停中結束"
                    break
                # 暫停的時間不算在「卡住」和「這一關花多久」裡面
                paused_for = time.time() - paused_at
                last_change += paused_for
                stage_started += paused_for
                last_progress += paused_for
                continue

            win = pick_window(args.app)   # 視窗可能被移動或縮放，每圈重抓
            if win is None:
                reason = "遊戲視窗消失"
                log.say("遊戲視窗不見了（關掉或最小化？），停止。")
                notify(TITLE, f"停下來了：{reason}")
                break

            try:
                img = grab(win)
            except RuntimeError as e:
                reason = f"截圖失敗: {e}"
                log.say(f"截圖失敗：{e}")
                notify(TITLE, f"停下來了：{reason}")
                break

            scale = img_scale(win, img)
            h, w = img.shape[:2]
            # 只掃下方按鈕區的時機有兩個，都是「知道要找哪顆按鈕」的時候：
            #   * 剛點完，在等畫面轉場（結果鍵在下方）
            #   * 剛從倒數結束醒來，在等「跳過」出現（也在下方）
            # 兩者都省掉約 50ms 的 OCR。
            items = read(img, band_only=bool(pending) or waking_for_skip)
            waking_for_skip = False
            s = classify(items, w, h, img)
            if s.state == "POPUP" and not args.auto:
                # 沒開自動模式就不碰彈窗（跟以前一樣交給人）
                s = Screen("UNKNOWN", None, s.stage, "活動彈窗（沒開自動模式，不點）")
            stats[s.state] = stats.get(s.state, 0) + 1

            # ---- 通關事件：以「點了下一關」為準 ----
            # 不拿關卡編號當通關訊號。OCR 偶爾會把 885 讀成 835 這種
            # 一位數誤認，若靠編號變化判斷，一次誤讀就會記下一筆假的通關，
            # 甚至讓 --stop-after-stage 提早收工。
            # 點擊是我們自己做的事，不會被 OCR 誤判，所以用它當真憑據；
            # 而且要等勝利畫面真的消失才算數，避免點沒生效又點一次被重複計。
            if victory_pending and s.state != "VICTORY":
                victory_pending = False
                took = time.time() - stage_started
                label = victory_stage if victory_stage else "?"
                log.say(f"🎉 第 {label} 關通過！"
                        f"花了 {human_time(took)}，試了 {attempts} 次")
                log.clear(label, took, attempts)
                cleared.append(victory_stage)
                stage_started = time.time()
                attempts = 0
                warned_tries = False
                stage_votes.clear()      # 換關了，舊的讀數不再參考

            # ---- 關卡編號：多數決才採信，單次誤讀不算 ----
            if s.stage:
                stage_votes.append(s.stage)
            cur = confirmed_stage(stage_votes)
            if cur and cur != stage_seen:
                if stage_seen is not None and cur != stage_seen + 1:
                    log.line(f"[注意] 關卡編號從 {stage_seen} 變成 {cur}，"
                             f"不是 +1。可能是辨識誤差或一次過了多關。")
                stage_seen = cur
                log.say(f"── 目前第 {cur} 關 ──")
                if args.stop_after_stage and cur >= args.stop_after_stage:
                    reason = f"已達第 {cur} 關"
                    log.say(f"達成目標，收工。")
                    break

            if s.state != last_state:
                last_state, last_change = s.state, time.time()
            elif time.time() - last_change > args.max_stuck:
                reason = f"卡在 {s.state} 超過 {args.max_stuck:.0f} 秒"
                log.say(f"卡在 {s.state} 太久，停下來讓人看看。")
                log.snapshot(img, "stuck", items, f"卡在 {s.state}")
                notify(TITLE, f"停下來了：{reason}，請看一下遊戲畫面")
                break

            # ---- 太久沒有進展：可能斷線或遊戲當住，通知但不停 ----
            # 上面的「卡在同一個畫面」會被 OCR 讀數跳動重新計時，抓不到
            # 「一直轉圈、讀成好幾種狀態」這種卡法；這裡只看有沒有真的前進。
            stalled_for = time.time() - last_progress
            if (args.warn_no_progress and not warned_no_progress
                    and stalled_for >= args.warn_no_progress):
                warned_no_progress = True
                log.say(f"已經 {human_time(stalled_for)} 沒有進展，"
                        f"可能斷線或卡住了，發通知（繼續試）")
                log.snapshot(img, "no_progress", items, "太久沒有進展")
                notify(TITLE, f"已經 {human_time(stalled_for)} 沒有進展，"
                              f"可能斷線或卡住了，請看一下遊戲畫面。程式會繼續試，不會停。")

            # ---- 剛點過：畫面還沒離開原狀態就繼續快速等，不重複點 ----
            if pending:
                p_state, p_deadline = pending
                now = time.time()
                if s.state == p_state and now < p_deadline:
                    time.sleep(FAST_POLL)
                    continue
                if s.state == p_state:
                    # 等滿了畫面還是同一頁，代表剛才那一下沒有生效
                    ineffective += 1
                    wasted_times.append(now)
                else:
                    ineffective = 0
                    warned_stuck = False
                    last_progress = time.time()
                    warned_no_progress = False
                pending = None

            # ---- 認得畫面，但關鍵按鈕讀不到 ----
            # 不立刻收工：實測看過劇情對話框暫時蓋住「再戰一次」，
            # 十秒後就恢復正常。這裡只等待與記錄，真的卡住的話
            # 交給上面的 max-stuck 逾時處理。
            if s.state == "NEEDS_HUMAN":
                if maybe_snapshot("needs_human", img, items, s.note):
                    log.say(f"暫時讀不到按鈕，先等一下：{s.note}")
                    log.action(s.state, s.stage, "（等待）", "", s.note)
                time.sleep(args.interval)
                continue

            # ---- 要點的畫面 ----
            if s.state in ACTIONS and s.click:
                label, wait = ACTIONS[s.state]

                blockers = covered_by(win, s.click[0], s.click[1], scale)
                force_front = False
                if blockers:
                    if blocked_since is None:
                        blocked_since = time.time()
                    blocked_for = time.time() - blocked_since
                    idle = user_idle()
                    # 人還在用電腦就禮讓；人走開了就沒有理由一直停擺
                    if (blocked_for >= BLOCKED_BEFORE_BREAK
                            and idle >= IDLE_BEFORE_BREAK):
                        force_front = True
                        log.say(f"「{label}」被 {blockers[0]} 蓋住 "
                                f"{blocked_for:.0f} 秒，而且沒人在用電腦，"
                                f"把遊戲拉到前面點")
                    else:
                        # 人正在用電腦、把遊戲蓋住了：不算卡住，不用發通知吵他
                        last_progress = time.time()
                        if maybe_snapshot("blocked", img, items,
                                          f"被 {','.join(blockers)} 蓋住",
                                          every=30):
                            log.say(f"{s.state}：「{label}」被 "
                                    f"{blockers[0]} 蓋住，先不點")
                            log.action(s.state, s.stage, "（被遮擋跳過）",
                                       s.click, ",".join(blockers))
                        time.sleep(args.interval)
                        continue
                else:
                    blocked_since = None

                # 只有「點了畫面卻沒變」才算失控的跡象。以前是每一下都算，
                # VIP 直接跳過戰鬥之後正常刷關一分鐘就超過 20 下，被誤判而白停 30 秒。
                click_times = [t for t in click_times if time.time() - t < 60]
                wasted_times = [t for t in wasted_times if time.time() - t < 60]
                runaway = len(click_times) >= HARD_CLICKS_PER_MIN
                if len(wasted_times) >= args.max_clicks_per_min or runaway:
                    # 不結束。人不在場時結束掉等於整晚白跑，
                    # 而且這種情況通常是暫時的（螢幕睡著、彈窗擋住）。
                    if runaway:
                        log.say(f"一分鐘內點了 {len(click_times)} 下，太快了，"
                                f"先緩 {STUCK_COOLDOWN:.0f} 秒再試。")
                    else:
                        log.say(f"一分鐘內有 {len(wasted_times)} 下點了畫面都沒變，"
                                f"先緩 {STUCK_COOLDOWN:.0f} 秒再試。")
                    maybe_snapshot("stalled", img, items,
                                   "點擊沒有讓畫面前進", every=300)
                    log.action(s.state, s.stage, "（冷卻）", s.click, "")
                    if not warned_stuck:
                        notify(TITLE,
                               "點了很多次畫面都沒變，可能需要看一下")
                        warned_stuck = True
                    nap(STUCK_COOLDOWN)
                    click_times, wasted_times = [], []
                    continue

                if args.dry_run:
                    log.say(f"{s.state:<13} 想點「{label}」@{s.click}")
                    log.action(s.state, s.stage, f"（乾跑）{label}", s.click)
                else:
                    pause_for, at = humanize(s.click, args.click_delay)
                    if pause_for > 0:
                        nap(pause_for)
                        if (not running or quit_key[0] or ctl.paused
                                or ctl.stop_requested or os.path.exists(STOP_FILE)):
                            continue      # 等的時候按了暫停或結束：這一下不點
                    if force_front or ineffective >= INEFFECTIVE_BEFORE_FRONT:
                        gx, gy = click_front(win, at[0], at[1], scale)
                        if not force_front:
                            log.line(f"背景點擊連續 {ineffective} 次沒反應，"
                                     f"改用前景點擊")
                    else:
                        gx, gy = click_bg(win, at[0], at[1], scale)
                    click_times.append(time.time())
                    if s.state == "DEFEAT":
                        attempts += 1
                        if (args.warn_after_tries and not warned_tries
                                and attempts >= args.warn_after_tries):
                            warned_tries = True
                            where = f"第 {stage_seen} 關" if stage_seen else "這一關"
                            log.say(f"{where}已經失敗 {attempts} 次，發通知問要不要調整位置（繼續刷）")
                            notify(TITLE, f"{where}已經試了 {attempts} 次還沒過，"
                                          f"要不要調整一下位置？程式會繼續刷，不會停。")
                    elif s.state == "VICTORY":
                        victory_pending = True
                        victory_stage = stage_seen
                    tag = f"（第 {ineffective} 次沒反應）" if ineffective else ""
                    log.say(f"{s.state:<13} 點了「{label}」@螢幕({gx},{gy}){tag}")
                    if ineffective >= INEFFECTIVE_BEFORE_WARN and not warned_stuck:
                        notify(TITLE,
                               f"點了 {ineffective} 次畫面都沒變，可能需要看一下")
                        warned_stuck = True
                    log.action(s.state, s.stage, label, (gx, gy), s.note)
                pending = (s.state, time.time() + wait)
                time.sleep(MIN_SETTLE)
                continue

            # ---- 看不懂的畫面：不動作，但留證據 ----
            if s.state == "UNKNOWN":
                if maybe_snapshot("unknown", img, items, "無法判斷的畫面"):
                    log.say("看不懂這個畫面，沒動作（細節寫進 log 了）")
                    log.action(s.state, s.stage, "（不動作）", "", "")

            # ---- 依畫面決定下一次什麼時候看 ----
            # 戰鬥中且畫面寫著還要幾秒才能跳過：那幾秒是固定的，
            # 直接睡到快結束，省掉中間每一次 OCR。
            wait_for, waking_for_skip = next_wait(s, args.interval)
            if wait_for > NAP_CHUNK:
                nap(wait_for)
            else:
                time.sleep(wait_for)

    except Exception as e:                      # noqa: BLE001
        reason = f"程式出錯: {type(e).__name__}: {e}"
        log.say(f"程式出錯了：{e}")
        log.say(f"詳細堆疊寫在 {OUT}/run.log")
        log.exception("主迴圈", e)
        notify(TITLE, f"程式出錯停下來了：{type(e).__name__}", kind="error")
        kb.restore()
        log.finish(stats, reason)
        return 2

    if cleared:
        known = [c for c in cleared if c]
        if known:
            log.say(f"這次通過 {len(cleared)} 關："
                    f"第 {known[0]} 關 → 第 {known[-1]} 關")
        else:
            log.say(f"這次通過 {len(cleared)} 關（關卡編號沒讀到）")
        log.say("明細看主目錄的「通關紀錄.txt」")
    else:
        log.say("這次沒有通過新的關卡。")
    log.say("統計： " + "  ".join(f"{k}×{v}" for k, v in
                                sorted(stats.items(), key=lambda x: -x[1])))
    log.say(f"完整紀錄：{OUT}/run.log")
    if reason.startswith("已達第"):          # 自己收工才報；卡住已經通知過，手動結束的人就在旁邊
        known = [c for c in cleared if c]
        got = (f"，這次通過 {len(cleared)} 關" if cleared else "，這次沒有通過新的關卡") + (
            f"（第 {known[0]} → {known[-1]} 關）" if known else "")
        notify(TITLE, f"收工：{reason}{got}", kind="done")
    kb.restore()
    log.finish(stats, reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())

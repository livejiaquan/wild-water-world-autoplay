#!/usr/bin/env python3
"""城戰自動派兵：一直把完好的艦隊派到畫面中央那座城，受損的先維修。

開始前，使用者自己把鏡頭移到要打的城市上（城市停在畫面正中央）。

    python3 siege_bot.py
    python3 siege_bot.py --target 防守堡壘F2   # 多一道檢查：彈窗標題要對得上
    python3 siege_bot.py --dry-run             # 只說它想做什麼

流程（每次只做一個動作，做完重新看畫面確認，再決定下一步）：
    地圖  → 點畫面正中央的城市 → 城市彈窗
    彈窗  → 按「前往」→ 選擇艦隊（鏡頭沒對準時前往只會移鏡頭，再點一次中央）
    艦隊  → 受損的按「維修」、完好空閒的勾選 → 出征
           → 都在忙就留在視窗裡等倒數

只派完好的艦隊、維修只等不加速、不碰任何要花鑽石的東西。
跟刷關程式（bot.py）完全分開，互不影響。
"""
import argparse
import os
import signal
import sys
import time
from datetime import datetime

import siege
from bot import (APP_HINTS, keep_awake, notify, pick_window)
from keys import Keys
from ocr import ocr
from runlog import RunLog
from winio import click_bg, click_front, covered_by, grab, img_scale

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
STOP_FILE = os.path.join(HERE, "STOP")
PAUSE_FILE = os.path.join(HERE, "PAUSE")   # 圖形介面的暫停，拿掉就繼續

SETTLE = 0.6            # 點完等畫面動畫跑完再看（彈窗、視窗切換比刷關慢）
SAME_BEFORE_FRONT = 3   # 同一個動作重複幾次畫面都沒變，改用前景點擊
SAME_BEFORE_WARN = 8    # 重複幾次就跳通知
MAX_TAPS_PER_MIN = 40
GO_WITHOUT_DIALOG = 4   # 連按幾次「前往／進攻」都沒出現艦隊視窗，就判定流程卡住
GO_LOOP_PAUSE = 20      # 卡住時先停手幾秒、通知人，再繼續試（不整個結束）
WINDOW_GRACE = 30       # 遊戲視窗抓不到／截圖失敗持續幾秒才收工（切桌面、一瞬間被擋不算）
WRONG_CITY_CONFIRM = 2  # 連續幾次讀到同一個「錯的城市」才算數（實測 F 會被讀成 P）
UNCLEAR_TITLE_MAX = 6   # 標題連續幾次讀不清楚，就當成正中央那座城、直接按前往
CENTRE_MISS_WARN = 4    # 點正中央幾次都沒叫出彈窗，就通知使用者把鏡頭移回城市
CENTRE_MISS_PAUSE = 5   # 之後每次點正中央之間等幾秒（不要一直亂點地圖）
UNKNOWN_WARN = 30       # 連續幾秒看不懂畫面就通知（不亂點，等人處理）

running = True


def nap(seconds):
    """睡一段時間，但看到 STOP 檔或 Ctrl-C 就提早醒來。"""
    end = time.time() + seconds
    while running and time.time() < end and not os.path.exists(STOP_FILE):
        time.sleep(0.2)


def on_sigint(*_):
    global running
    running = False


def parse_until(s):
    h, m = (int(x) for x in s.split(":"))
    now = datetime.now()
    return now.replace(hour=h, minute=m, second=0, microsecond=0)


def main():
    ap = argparse.ArgumentParser(description="城戰自動派兵")
    ap.add_argument("--target", default=None,
                    help="（可不填）目標名稱，例如 防守堡壘F2；填了就會核對彈窗標題")
    ap.add_argument("--until", default="20:00",
                    help="幾點自動收工（預設 20:00，台灣時間城戰結束）")
    ap.add_argument("--app", default=",".join(APP_HINTS))
    ap.add_argument("--dry-run", action="store_true", help="只說它想做什麼，不點")
    args = ap.parse_args()

    if args.target and not siege.split_target(args.target):
        print(f"看不懂目標「{args.target}」。請照左側清單上的寫法，例如：防守堡壘F2")
        return 1
    until = parse_until(args.until)
    if datetime.now() >= until:
        print(f"現在已經過了 {args.until}，城戰應該結束了。"
              f"如果要繼續，用 --until 指定別的時間。")
        return 1

    signal.signal(signal.SIGINT, on_sigint)
    os.makedirs(OUT, exist_ok=True)
    if os.path.exists(STOP_FILE):
        os.remove(STOP_FILE)
    log = RunLog(OUT)
    log.line(f"城戰模式 參數: {vars(args)}")

    win = pick_window(args.app)
    if not win:
        log.say("找不到遊戲視窗。請確認遊戲開著、而且停在城戰地圖。")
        log.finish({}, "找不到遊戲視窗")
        return 1

    kb = Keys()
    keep_awake()
    log.say(f"城戰派兵：派到畫面正中央的城市"
            f"{'（要是「' + args.target + '」）' if args.target else ''}，"
            f"{args.until} 自動收工")
    log.say("只派耐久滿的艦隊；受損的按維修等它修好（不加速、不花鑽石）")
    if kb.ok:
        log.say("按 空白鍵 暫停／繼續，按 q 結束")
    if args.dry_run:
        log.say("** 乾跑模式：只說它想做什麼，不會真的點 **")

    paused = False
    file_paused = False
    last_why, same = None, 0
    warned = False
    taps, sends, repairs = [], 0, 0
    camera_on_city = True    # 使用者已經把鏡頭移到城市上
    center_tries = 0         # 點正中央叫彈窗試了幾次
    go_presses = 0           # 按了幾次前往還沒看到艦隊視窗
    wrong_city = (None, 0)   # (讀到的錯誤城市, 連續次數)
    unclear_title = 0        # 標題連續讀不清楚幾次
    centre_misses = 0        # 點正中央後連續幾次沒叫出彈窗
    centre_warned = False
    city_seen = None         # 最近一次彈窗讀到的城市名
    unknown_since = None     # 從什麼時候開始看不懂畫面
    unknown_warned = False
    fleet_sig = None         # 上次寫進 log 的艦隊狀態
    waiting_since = None     # 從什麼時候開始一直沒有可派的艦隊
    last_wait_shot = 0.0
    window_lost = None       # 從什麼時候開始抓不到遊戲視窗
    reason = "正常結束"

    while running:
        if os.path.exists(STOP_FILE):
            reason = "看到 STOP 檔"
            break
        if datetime.now() >= until:
            reason = f"到 {args.until} 了，城戰結束"
            break
        want = os.path.exists(PAUSE_FILE)
        if want != file_paused:
            file_paused = want
            if want != paused:
                paused = want
                log.say("⏸  已暫停（介面按了暫停）" if paused else "▶️  繼續（介面按了繼續）")
        k = kb.get()
        if k == "q":
            reason = "按了 q"
            break
        if k in (" ", "p"):
            paused = not paused
            log.say("⏸  已暫停，按空白鍵繼續" if paused else "▶️  繼續")
        if paused:
            time.sleep(0.1)
            continue

        # 視窗一瞬間抓不到（切到別的桌面、全螢幕切換、截圖權限閃一下）
        # 不要馬上收工，等一段時間還是抓不到才結束
        win = pick_window(args.app)
        img = None
        if win is not None:
            try:
                img = grab(win)
            except RuntimeError as e:
                log.line(f"截圖失敗：{e}")
        if img is None:
            if window_lost is None:
                window_lost = time.time()
                log.say("暫時抓不到遊戲視窗（被切走或最小化？），等它回來")
            if time.time() - window_lost > WINDOW_GRACE:
                reason = f"遊戲視窗 {WINDOW_GRACE} 秒都抓不到"
                notify("城戰派兵", "抓不到遊戲視窗，已經停止")
                break
            nap(1)
            continue
        if window_lost is not None:
            log.say("✅ 遊戲視窗回來了，繼續")
            window_lost = None
        scale = img_scale(win, img)
        h, w = img.shape[:2]
        items = ocr(img)
        screen = siege.read(img, items, want_list=False)
        # 只拿畫面中間的字去檢查「要花錢嗎」：最上面的跑馬燈和
        # 最下面的聊天室常有別人在講鑽石，不能因此停下來
        middle = [i for i in items
                  if 0.12 * h < i[2] < 0.84 * h and "系統" not in i[0]]
        if screen.kind == "fleets":
            center_tries, go_presses = 0, 0
            # 每支艦隊的完整讀值寫進 log（狀態有變才寫，不洗版）
            sig = tuple((f.status, f.needs_repair, f.selected,
                         None if f.bar is None else round(f.bar, 2))
                        for f in screen.fleets)
            if sig != fleet_sig:
                fleet_sig = sig
                log.line("艦隊讀值：")
                for f in screen.fleets:
                    log.line("   " + f.detail())
        if screen.kind in ("city", "fleets"):
            if centre_misses >= CENTRE_MISS_WARN:
                log.say("✅ 又叫得出彈窗了，繼續")
            centre_misses, centre_warned = 0, False
        if screen.kind == "city" and screen.city and screen.city != city_seen:
            city_seen = screen.city
            log.line(f"彈窗城市：{screen.city}")
        if screen.kind == "unknown":
            unknown_since = unknown_since or time.time()
            if time.time() - unknown_since > UNKNOWN_WARN and not unknown_warned:
                log.say(f"已經 {UNKNOWN_WARN} 秒看不懂畫面，先不點，等你處理")
                log.snapshot(img, "siege_unknown", items, "一直看不懂畫面")
                notify("城戰派兵", "畫面停在程式看不懂的地方，請回到城戰地圖")
                unknown_warned = True
        else:
            if unknown_warned:
                log.say("✅ 回到看得懂的畫面，繼續")
            unknown_since, unknown_warned = None, False
        act = siege.plan(screen, args.target, middle,
                         camera_on_city=camera_on_city,
                         center_tries=center_tries, centre_only=True)

        # 標題讀成別的城市：先確認不是讀錯字。實測「堡壘F2」被讀成「堡壘P2」
        if act.kind == "reset":
            name = screen.city
            n = wrong_city[1] + 1 if wrong_city[0] == name else 1
            wrong_city = (name, n)
            if n < WRONG_CITY_CONFIRM:
                act = siege.Action("wait", seconds=0.3,
                                   why=f"標題讀到「{name}」，再確認一次")
        else:
            wrong_city = (None, 0)
        if act.why == "城市標題沒讀清楚，再看一次":
            unclear_title += 1
            go = siege.go_button(screen)
            # 沒設目標時不用比對標題：彈窗是點正中央叫出來的，就是使用者對準的那座城。
            # 有設目標才多等幾次，確認標題對得上。
            if go and (not args.target or unclear_title >= UNCLEAR_TITLE_MAX):
                unclear_title = 0
                act = siege.Action("tap", go[1],
                                   why=f"標題讀不清楚，但這是正中央的城市，按{go[0]}")
        else:
            unclear_title = 0

        if act.kind == "reset":
            # 不自己去清單找（清單太長顯示不完），請使用者把鏡頭移回去
            if not centre_warned:
                log.snapshot(img, "siege_wrong_city", items, act.why)
                notify("城戰派兵", f"{act.why}，請把鏡頭移回目標城市")
                centre_warned = True
            act = siege.Action("wait", seconds=3,
                               why=f"{act.why}，不派。請把鏡頭移回目標城市")

        if act.kind == "stop":
            log.say(act.why)
            log.snapshot(img, "siege_stop", items, act.why)
            notify("城戰派兵", act.why)
            reason = act.why
            break

        # 同一個動作一直重複 = 點了沒生效
        if act.why == last_why and act.kind == "tap":
            same += 1
        else:
            same = 0
            warned = False
        if act.why != last_why:
            log.say(act.why)
        last_why = act.why

        # 一直沒有可派的艦隊：過兩分鐘開始，每五分鐘存一張艦隊視窗的圖
        if act.why.startswith("沒有可出征的艦隊"):
            waiting_since = waiting_since or time.time()
            if (time.time() - waiting_since > 120
                    and time.time() - last_wait_shot > 300):
                last_wait_shot = time.time()
                log.snapshot(img, "siege_waiting", items,
                             f"一直沒有可派的艦隊：{act.why}")
        elif screen.kind == "fleets":
            waiting_since = None

        if act.kind == "wait":
            nap(act.seconds)
            continue

        # ---- 點下去 ----
        if covered_by(win, act.at[0], act.at[1], scale):
            log.line(f"「{act.why}」的位置被別的視窗蓋住，先不點")
            time.sleep(1)
            continue
        taps = [t for t in taps if time.time() - t < 60]
        if len(taps) >= MAX_TAPS_PER_MIN:
            log.say("一分鐘內點太多下都沒進展，先緩 30 秒")
            notify("城戰派兵", "點很多次都沒進展，可能要看一下")
            nap(30)
            taps = []
            continue
        if same >= SAME_BEFORE_WARN and not warned:
            log.snapshot(img, "siege_stuck", items, f"重複 {same} 次：{act.why}")
            notify("城戰派兵", f"一直在做「{act.why}」但畫面沒變")
            warned = True

        if args.dry_run:
            log.line(f"（乾跑）想點 {act.at}：{act.why}")
            time.sleep(1.5)
            continue
        if same >= SAME_BEFORE_FRONT:
            click_front(win, act.at[0], act.at[1], scale)
        else:
            click_bg(win, act.at[0], act.at[1], scale)
        taps.append(time.time())
        log.action("城戰", None, act.why, act.at, "")
        if act.why.startswith("出征"):
            sends += sum(f.ready and f.selected for f in screen.fleets)
            camera_on_city = True          # 出征完鏡頭還停在城市上
        elif "維修" in act.why:
            repairs += 1
        elif "按前往" in act.why or "按進攻" in act.why:
            # 鏡頭沒對準時，前往只會把鏡頭移過去；下一步改點正中央的城市
            camera_on_city = True
            go_presses += 1
            if go_presses > GO_WITHOUT_DIALOG:
                # 不整個結束：城戰只有一小時，人不在場時收工等於後面全部白費。
                # 停手一陣子、存圖、通知，之後從頭再試。
                log.say(f"連按 {go_presses} 次前往／進攻都沒出現艦隊視窗，"
                        f"先停手 {GO_LOOP_PAUSE} 秒再試")
                log.snapshot(img, "siege_go_loop", items, "前往／進攻一直沒開出艦隊視窗")
                notify("城戰派兵", "按前往／進攻一直沒出現出征畫面，可能要看一下")
                go_presses = 0
                nap(GO_LOOP_PAUSE)
                continue
        elif act.why.startswith("鏡頭已經在城市上"):
            centre_misses += 1
            if centre_misses >= CENTRE_MISS_WARN:
                if not centre_warned:
                    log.say(f"點畫面正中央 {centre_misses} 次都沒叫出城市彈窗。"
                            f"請把鏡頭移回目標城市上，程式會繼續試")
                    log.snapshot(img, "siege_centre_miss", items, "正中央叫不出彈窗")
                    notify("城戰派兵", "點畫面中央叫不出城市，請把鏡頭移回目標城市")
                    centre_warned = True
                nap(CENTRE_MISS_PAUSE)
        time.sleep(SETTLE)

    kb.restore()
    log.say(f"收工：{reason}")
    log.say(f"這次共派出 {sends} 支艦隊、維修 {repairs} 次")
    log.finish({"出征": sends, "維修": repairs}, reason)
    return 0


if __name__ == "__main__":
    sys.exit(main())

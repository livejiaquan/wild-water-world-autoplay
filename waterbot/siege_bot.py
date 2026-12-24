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
           → 都在忙就按 ✕ 回地圖（--wait-in-dialog：留在視窗裡等倒數）
    平常留在地圖上，讓使用者看得到還有多少敵人來打（要不要換一座城守是人判斷的）。
    地圖左下角「我的艦隊」有一支寫「空閒中」，才去點城市 → 前往。
    在線獎勵（每天 7 檔，領完一檔才開始算下一檔的時間）：
           開始時、以及面板上倒數到了，在地圖上點「城戰」圖示打開面板
           → 有可以領的寶箱就點 → 點掉「恭喜獲得」→ 記下一檔的倒數 → ✕ 關面板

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
import siege_vs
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
GO_WITHOUT_DIALOG = 4   # 連按幾次前往／進攻都沒出現艦隊視窗，就先緩一緩再試
GO_LOOP_PAUSE = 10      # 緩多久（不結束：使用者回報試 5 次就收工，整場城戰白費）
GO_FRONT_AFTER = 1      # 前往／進攻按過幾次沒效，下一次改用前景點擊
WRONG_CITY_CONFIRM = 2  # 連續幾次讀到同一個「錯的城市」才算數（實測 F 會被讀成 P）
UNCLEAR_TITLE_MAX = 6   # 標題連續幾次讀不清楚，就當成正中央那座城、直接按前往
CENTRE_MISS_WARN = 4    # 點正中央幾次都沒叫出彈窗，就通知使用者把鏡頭移回城市
CENTRE_RETAP = 2.0      # 點了城市之後至少等幾秒，小視窗還沒出來才再點（太快的第二下可能把剛開的關掉）
CENTRE_MISS_PAUSE = 5   # 之後每次點正中央之間等幾秒（不要一直亂點地圖）
UNKNOWN_WARN = 30       # 連續幾秒看不懂畫面就通知（不亂點，等人處理）
REWARD_OPEN_RETRY = 60  # 點了城戰圖示卻沒看到面板，多久後再試
REWARD_RECHECK = 180    # 面板上沒有可領、也讀不到倒數時，多久後再看一次
REWARD_EMPTY_MAX = 3    # 連續幾次都這樣，就當今天領完了，不再打開面板
REWARD_TAP_MAX = 3      # 同一次面板點寶箱幾次都沒跳「恭喜獲得」，先關面板回去派兵
REWARD_OPEN_WAIT = 4    # 點城戰圖示後幾秒內要看到面板，不然算沒打開
REWARD_OPEN_FAILS = 2   # 連續幾次沒打開，這次執行就不領了（不能讓領獎拖累派兵）
PANEL_STALE = 20        # 只領獎勵停在面板上：倒數該到了過幾秒寶箱還沒出現，就關掉面板重開一次
OPENING_FOR = 8         # 點了正中央之後幾秒內，城市彈窗出來就按前往（之後出現的彈窗當成使用者自己開的）
PEEK_EVERY = 20         # 地圖上讀不到「我的艦隊」那一排時，每隔幾秒進艦隊視窗看一次
POPUP_GONE = 3          # 自己叫出來的彈窗，連續幾張讀成「看不到我的艦隊的地圖」才當它關掉了
HOLD_AFTER_LEAVE = 4    # 剛從艦隊視窗回地圖，等幾秒讓左下角的狀態更新再看
HOLD_NOTHING_DONE = 20  # 地圖寫空閒、進去卻沒有能派能修的：隔幾秒再進去，不要一直開開關關
HOLD_PEEK = 2           # 畫面有可能要花錢的字時，隔幾秒再看一次（期間什麼都不點）
HOLD_NOTE_EVERY = 600   # 這種情況最多每幾秒存一張圖、發一次通知
HOLD_CLEAR = 3          # 連續幾張都沒看到那些字才繼續點（OCR 偶爾漏讀一張，不能因此點下去）

running = True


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
    ap.add_argument("--no-online-reward", action="store_true",
                    help="不要自動領城戰在線獎勵")
    ap.add_argument("--reward-only", action="store_true",
                    help="只領城戰在線獎勵，不派兵（不點城市、不按進攻、不維修）")
    ap.add_argument("--wait-in-dialog", action="store_true",
                    help="舊的做法：沒有可派的艦隊時留在選擇艦隊視窗裡等，不回地圖")
    args = ap.parse_args()

    if args.target and not siege.split_target(args.target):
        print(f"看不懂目標「{args.target}」。請照左側清單上的寫法，例如：防守堡壘F2")
        return 1
    if args.reward_only and args.no_online_reward:
        print("--reward-only 和 --no-online-reward 不能一起用：只領獎勵又不領獎勵，就沒事做了")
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
    if args.reward_only:
        log.say(f"只領城戰在線獎勵，不派兵：倒數到了就打開面板點寶箱，"
                f"今天的領完或到 {args.until} 就收工")
        log.say("不點城市、不按前往／進攻、不維修；艦隊視窗開著會幫你按 ✕ 關掉")
    else:
        log.say(f"城戰派兵：派到畫面正中央的城市"
                f"{'（要是「' + args.target + '」）' if args.target else ''}，"
                f"{args.until} 自動收工")
        log.say("只派耐久滿的艦隊；受損的按維修等它修好（不加速、不花鑽石）")
    if kb.ok:
        log.say("按 空白鍵 暫停／繼續，按 q 結束")
    if not args.wait_in_dialog and not args.reward_only:
        log.say("平常留在地圖上；左下角「我的艦隊」有一支空閒中才點城市 → 前往")
    if not args.no_online_reward and not args.reward_only:
        log.say("會順便領城戰在線獎勵（倒數到了才打開面板，不影響派兵）")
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
    centre_at = None         # 上次點城市叫小視窗：(時間, 位置, 說明)，小視窗出來就清掉
    city_seen = None         # 最近一次彈窗讀到的城市名
    unknown_since = None     # 從什麼時候開始看不懂畫面
    unknown_warned = False
    fleet_sig = None         # 上次寫進 log 的艦隊狀態
    waiting_since = None     # 從什麼時候開始一直沒有可派的艦隊
    last_wait_shot = 0.0
    reason = "正常結束"
    # 在線獎勵：什麼時候該打開面板看（一開始就看一次，第 1 檔城戰一開始就能領）
    next_reward = float("inf") if args.no_online_reward else time.time()
    reward_empty = 0         # 連續幾次打開面板都沒有可領、也沒有倒數
    panel_open = False       # 這次打開的面板已經讀過了（面板開著的每一幀只算一次）
    rewards = 0              # 這次領到幾檔（點寶箱後有跳「恭喜獲得」）
    chest_taps = 0           # 這次面板上點了幾次寶箱還沒看到「恭喜獲得」
    opening_at = None        # 什麼時候點了城戰圖示、還在等面板出現
    open_fails = 0           # 連續幾次點了城戰圖示卻沒打開面板
    attack_shot = False      # 這次執行有沒有存過「按進攻」的圖
    blocked_note = None      # 上次說過的「被蓋住」（不重複洗版）
    stay = not args.wait_in_dialog or args.reward_only
    opening_until = 0.0      # 程式自己點了正中央，這個時間之前出現的城市彈窗可以按前往
    own_popup = False        # 眼前這個城市彈窗是程式自己叫出來的（彈窗關掉前都算）
    popup_gone = 0           # 自己叫出來的彈窗開著時，連續幾張讀成地圖
    hold_until = 0.0         # 剛從艦隊視窗回地圖，這個時間之前先不要再進去
    next_peek = 0.0          # 讀不到「我的艦隊」那一排時，下次進去看的時間
    did_in_dialog = False    # 這次進艦隊視窗有沒有派出去或按維修
    map_sig = None           # 上次寫進 log 的「我的艦隊」讀值
    hold_since = None        # 從什麼時候開始因為「可能要花錢」的字不點
    hold_noted = 0.0         # 上次為這件事存圖、發通知的時間（字閃來閃去時不要一直通知）
    hold_clear = 0           # 停手後連續幾張沒再看到那些字

    def nap_until_stop(seconds):
        """睡一段時間，切小段檢查 STOP 檔。回傳 False 代表要收工。"""
        end = time.time() + seconds
        while time.time() < end:
            if os.path.exists(STOP_FILE):
                return False
            time.sleep(0.2)
        return True

    while running:
        if os.path.exists(STOP_FILE):
            reason = "看到 STOP 檔"
            break
        if datetime.now() >= until:
            reason = f"到 {args.until} 了，城戰結束"
            break
        if args.reward_only and next_reward == float("inf"):
            # 只領獎勵模式沒有別的事好做：領完了或面板打不開，就收工
            done = open_fails < REWARD_OPEN_FAILS
            reason = (f"今天的在線獎勵領完了（這次領到 {rewards} 檔，"
                      f"面板截圖存在 waterbot/out/shots 裡 siege_reward_done 開頭的圖）" if done
                      else "城戰面板打不開，領不了在線獎勵")
            notify("城戰在線獎勵", reason, kind="done" if done else "stuck")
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

        win = pick_window(args.app)
        if win is None:
            reason = "遊戲視窗不見了"
            notify("城戰派兵", "停下來了：遊戲視窗不見了")
            break
        img = grab(win)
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
        # 小視窗是不是剛才那一下叫出來的。要從最後一次點擊算：每次隔 CENTRE_RETAP 才再點，
        # 第三、四下才點開的話，從第一下算早就過了 OPENING_FOR，會誤當成使用者自己開的
        just_called = centre_at is not None and time.time() - centre_at[0] < OPENING_FOR
        if screen.kind in ("city", "fleets"):
            if centre_misses >= CENTRE_MISS_WARN:
                log.say("✅ 又叫得出彈窗了，繼續")
            if centre_at:
                log.line(f"小視窗出來了：第 {centre_misses} 次點擊後 {time.time() - centre_at[0]:.1f} 秒，"
                         f"落點 {centre_at[1]}（{centre_at[2]}）")
            centre_misses, centre_warned, centre_at = 0, False, None
        if screen.kind == "city" and screen.city and screen.city != city_seen:
            city_seen = screen.city
            log.line(f"彈窗城市：{screen.city}")
        # 點了城戰圖示之後，確認面板真的有出來。沒出來（點到別的東西、
        # 開了別的頁面）就記下來；連兩次這樣，這次執行就不再碰在線獎勵。
        if opening_at is not None:
            if screen.kind == "panel":
                opening_at, open_fails = None, 0
            elif time.time() - opening_at > REWARD_OPEN_WAIT:
                opening_at = None
                open_fails += 1
                log.snapshot(img, "siege_reward_open", items, "點了城戰圖示，沒看到城市爭奪戰面板")
                if open_fails >= REWARD_OPEN_FAILS:
                    next_reward = float("inf")
                    log.say(f"點城戰圖示 {open_fails} 次都沒打開面板，這次先不領在線獎勵"
                            f"{'' if args.reward_only else '（派兵照常）'}。"
                            f"畫面如果停在別的頁面，請手動關掉")
                    if not args.reward_only:   # 只領獎勵模式下一圈就收工，收工時再通知
                        notify("城戰派兵", "在線獎勵的面板打不開，已經先停用，派兵照常")
                else:
                    log.say("點了城戰圖示沒看到面板，晚點再試")
        if screen.kind == "panel" and screen.online and screen.online.found:
            o = screen.online
            if o.ready_at:
                if chest_taps < REWARD_TAP_MAX:
                    next_reward = time.time()   # 馬上領，領完回到面板再看倒數
            elif not panel_open:
                # 只領獎勵停在面板上時，讀不到倒數不在原地重讀：等 PANEL_STALE 關掉
                # 重開再讀。「今天領完了」要每次都是新打開的面板，才不會被同一個
                # 沒更新的畫面騙三次就收工
                if o.wait is not None:
                    next_reward = time.time() + o.wait + 2
                    reward_empty = 0
                    log.say(f"下一個在線獎勵還要 {o.wait // 60} 分 {o.wait % 60} 秒")
                else:
                    reward_empty += 1
                    if reward_empty >= REWARD_EMPTY_MAX:
                        next_reward = float("inf")
                        log.say("面板上沒有可以領的、也沒有倒數，今天的在線獎勵應該領完了")
                        # 留一張圖：她回來看得出是真的領完，還是倒數讀錯提早收工
                        log.snapshot(img, "siege_reward_done", items,
                                     f"判定今天的在線獎勵領完了（這次領到 {rewards} 檔、"
                                     f"面板上看得到已領 {o.claimed} 個）")
                    else:
                        next_reward = time.time() + REWARD_RECHECK
                panel_open = True
        elif screen.kind != "reward" or args.reward_only:
            # 只領獎勵會停在面板上：「恭喜獲得」關掉回到面板時要重讀下一檔的倒數
            panel_open = False
        if screen.kind == "reward" and chest_taps:
            rewards += 1                        # 點完寶箱跳出「恭喜獲得」= 領到了
            log.say(f"✅ 領到在線獎勵（這次第 {rewards} 檔）")
            chest_taps = 0
        elif screen.kind == "map":
            chest_taps = 0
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
        # 要不要去開城市：左下角有一支空閒中才去。讀不到那一排就每隔一陣子進去看一次
        # （不能因為讀不到就整場都不派）。程式自己剛點了正中央的那幾秒一律算要。
        now = time.time()
        mf = screen.map_fleets
        if screen.kind == "map" and mf != map_sig:
            map_sig = mf
            log.line("地圖上的我的艦隊：" + ("讀不到" if not mf else "／".join(mf)))
        if screen.kind == "city":
            own_popup, popup_gone = own_popup or just_called or now < opening_until, 0
        elif own_popup and screen.kind == "map" and not mf and popup_gone + 1 < POPUP_GONE:
            # 彈窗會蓋住左下角「我的艦隊」，看不到那一排的「地圖」多半是彈窗沒認出來
            # （她 12/22：跑馬燈蓋住標題）。讀錯一張就忘記彈窗是自己開的，之後就不敢按前往
            popup_gone += 1
        elif screen.kind != "unknown":
            own_popup = False       # 彈窗關掉了（讀不懂的一幀不算，可能是動畫）
        if args.reward_only:
            may_open = False
        elif own_popup and screen.kind == "city":
            # 標題讀不清楚時要重讀好幾次（她 12/11：讀了 8 秒），不能因為過了
            # OPENING_FOR 就把自己叫出來的彈窗當成使用者開的，卡在那邊不按
            may_open = True
        elif now < opening_until:
            may_open = True
        elif now < hold_until:
            may_open = False
        elif mf:
            may_open = "idle" in mf
        else:
            may_open = screen.kind == "map" and now >= next_peek
        act = siege.plan(screen, args.target, middle,
                         camera_on_city=camera_on_city,
                         center_tries=center_tries, centre_only=True,
                         open_panel=time.time() >= next_reward,
                         stay_on_map=stay, may_open=may_open,
                         reward_only=args.reward_only)

        # 畫面上有可能要花錢的字：什麼都不點，字消失了就繼續。放在所有
        # 「把等待改成點擊」的規則前面，這段時間一下都不能點。
        if act.kind == "hold":
            if hold_since is None:
                hold_since = time.time()
                log.say(f"⚠️ {act.why}，先不點任何東西，等它消失再繼續")
                if time.time() - hold_noted > HOLD_NOTE_EVERY:
                    hold_noted = time.time()
                    log.snapshot(img, "siege_hold", items, act.why)
                    notify("城戰派兵", f"{act.why}，先不點，等它消失再繼續")
            hold_clear = 0
            last_why = act.why
            if not nap_until_stop(HOLD_PEEK):
                reason = "看到 STOP 檔"
                break
            continue
        if hold_since is not None:
            hold_clear += 1
            if hold_clear < HOLD_CLEAR:
                if not nap_until_stop(HOLD_PEEK):
                    reason = "看到 STOP 檔"
                    break
                continue
            log.say(f"✅ 可能要花錢的字不見了（停手 {time.time() - hold_since:.0f} 秒），繼續")
            hold_since, hold_clear = None, 0

        # 寶箱點了好幾次都沒反應（可能認錯了寶箱）：不要卡在這裡，先回去派兵
        if act.why.startswith("城戰在線獎勵可以領了") and chest_taps >= REWARD_TAP_MAX:
            log.snapshot(img, "siege_reward_stuck", items, "寶箱點了沒反應")
            next_reward = time.time() + REWARD_RECHECK
            act = siege.Action("tap", screen.close_at,
                               why=f"寶箱點了 {chest_taps} 次都沒反應，先關面板回去派兵")

        # 只領獎勵停在面板上等：倒數該到了寶箱卻沒出現（面板開著可能不會自己更新，
        # 或根本沒讀到倒數），關掉重開一次，重開時會重讀面板
        if (args.reward_only and screen.kind == "panel" and act.kind == "wait"
                and time.time() >= next_reward + PANEL_STALE):
            act = siege.Action("tap", screen.close_at,
                               why="倒數該到了寶箱還沒出現，關掉面板重開一次")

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
            if unclear_title >= UNCLEAR_TITLE_MAX and go:
                unclear_title = 0
                # 彈窗是點正中央叫出來的，就是使用者對準的那座城。
                # 敵方城市是「進攻」不是「前往」，舊版這裡只認前往，會一直等。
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

        # 點城市叫小視窗：先等它開，沒開才再點，而且換位置（12/2–12/8 有 5 次鏡頭沒跑掉、
        # 小視窗卻沒開）。前兩次點正中央，之後用 VS 找城市，輪流點城市本體、名牌、正中央
        if act.kind == "tap" and act.why.startswith("鏡頭已經在城市上"):
            pause = CENTRE_MISS_PAUSE if centre_misses >= CENTRE_MISS_WARN else CENTRE_RETAP
            if centre_at and time.time() - centre_at[0] < pause:
                time.sleep(0.2)
                continue
            spot, vs = "正中央", None
            if centre_misses >= 2:
                vs = siege_vs.city_points(img, siege.CITY_CENTER)
                turn = (centre_misses - 2) % 3
                if vs and turn < 2:
                    act.at, spot = ((vs[1], "VS 下方的城市本體"), (vs[0], "VS 下方的名牌"))[turn]
            if centre_at:
                log.line(f"第 {centre_misses} 次點 {centre_at[1]}（{centre_at[2]}）"
                         f"{time.time() - centre_at[0]:.1f} 秒後小視窗還沒出來"
                         + ("，換個位置點" if spot != centre_at[2] else ""))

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
            time.sleep(act.seconds)
            continue

        # ---- 點下去 ----
        blockers = covered_by(win, act.at[0], act.at[1], scale)
        if blockers:
            # 截圖看得到被蓋住的按鈕，點擊卻會點到上面那個視窗，所以不點。
            # 要說出來：之前只寫進 log，畫面上只看到「按進攻」卻沒反應。
            if blocked_note != (act.why, blockers[0]):
                blocked_note = (act.why, blockers[0])
                log.say(f"要點的位置被「{blockers[0]}」蓋住了，先不點。"
                        f"請把那個視窗移開，別擋到遊戲")
            time.sleep(1)
            continue
        blocked_note = None
        taps = [t for t in taps if time.time() - t < 60]
        if len(taps) >= MAX_TAPS_PER_MIN:
            log.say("一分鐘內點太多下都沒進展，先緩 30 秒")
            notify("城戰派兵", "點很多次都沒進展，可能要看一下")
            time.sleep(30)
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
        is_go = act.why.endswith(("按前往", "按進攻"))
        if is_go and act.why.endswith("按進攻") and not attack_shot:
            # 第一次按進攻時留一張圖和當時讀到的字，萬一沒點到才查得出位置
            attack_shot = True
            log.snapshot(img, "siege_attack", items, f"按進攻，點在 {act.at}")
        # 背景點擊對某些按鈕沒效（使用者回報：彈窗出來了、進攻卻沒被按下去），
        # 前往／進攻按過一次沒開出艦隊視窗，就改成把遊戲帶到前景再點
        if same >= SAME_BEFORE_FRONT or (is_go and go_presses >= GO_FRONT_AFTER):
            click_front(win, act.at[0], act.at[1], scale)
        else:
            click_bg(win, act.at[0], act.at[1], scale)
        taps.append(time.time())
        log.action("城戰", None, act.why, act.at, "")
        if act.why.startswith("出征"):
            sends += sum(f.ready and f.selected for f in screen.fleets)
            camera_on_city = True          # 出征完鏡頭還停在城市上
            # 出征完視窗自己關掉回地圖：先等左下角的狀態更新，不要馬上又點進去
            hold_until, opening_until, did_in_dialog = time.time() + HOLD_AFTER_LEAVE, 0.0, False
        elif "維修" in act.why:
            repairs += 1
            did_in_dialog = True
        elif act.why.endswith("按 ✕ 回地圖"):
            hold_until = time.time() + (HOLD_AFTER_LEAVE if did_in_dialog else HOLD_NOTHING_DONE)
            opening_until, did_in_dialog = 0.0, False
        elif act.why.startswith("打開城戰面板"):
            next_reward = time.time() + REWARD_OPEN_RETRY   # 沒打開的話晚點再試
            opening_at = time.time()
        elif act.why.startswith("城戰在線獎勵可以領了"):
            chest_taps += 1
        elif act.why.endswith(("按前往", "按進攻")):
            # 鏡頭沒對準時，前往只會把鏡頭移過去；下一步改點正中央的城市
            camera_on_city = True
            go_presses += 1
            if go_presses > GO_WITHOUT_DIALOG:
                log.say(f"連按 {go_presses} 次前往／進攻都沒出現艦隊視窗，"
                        f"先等 {GO_LOOP_PAUSE} 秒再試（不會結束）")
                log.snapshot(img, "siege_go_loop", items, "前往／進攻一直沒開出艦隊視窗")
                notify("城戰派兵", "按前往／進攻一直沒出現出征畫面，可能要看一下")
                go_presses = 0
                if not nap_until_stop(GO_LOOP_PAUSE):
                    reason = "看到 STOP 檔"
                    break
        elif act.why.startswith("鏡頭已經在城市上"):
            if time.time() >= opening_until:      # 連點的時候不往後延，免得讀不到那一排時點個不停
                opening_until = time.time() + OPENING_FOR
            next_peek = time.time() + PEEK_EVERY
            centre_misses += 1
            centre_at = (time.time(), act.at, spot)
            if centre_misses >= CENTRE_MISS_WARN:
                if not centre_warned:
                    if vs:      # VS 就在中央附近：鏡頭沒跑掉，不要叫她移鏡頭
                        log.say(f"點城市 {centre_misses} 次小視窗都沒打開（城市還在畫面中央，"
                                f"不用移鏡頭），程式會換位置繼續點")
                        notify("城戰派兵", "點了城市但小視窗沒打開，程式會換位置繼續點，不用移鏡頭")
                    else:
                        log.say(f"點畫面正中央 {centre_misses} 次都沒叫出城市彈窗。"
                                f"請把鏡頭移回目標城市上，程式會繼續試")
                        notify("城戰派兵", "點畫面中央叫不出城市，請把鏡頭移回目標城市")
                    log.snapshot(img, "siege_centre_miss", items,
                                 f"叫不出彈窗，這次點 {act.at}（{spot}），VS 推算 {vs or '沒看到'}")
                    centre_warned = True
        time.sleep(SETTLE)

    kb.restore()
    log.say(f"收工：{reason}")
    log.say(f"這次共派出 {sends} 支艦隊、維修 {repairs} 次、領了 {rewards} 檔在線獎勵")
    log.finish({"出征": sends, "維修": repairs, "在線獎勵": rewards}, reason)
    if reason.startswith("到 "):           # 時間到自己收工才報；手動結束的人就在旁邊
        notify("城戰派兵", f"收工：{reason}。派出 {sends} 支艦隊、維修 {repairs} 次、"
                         f"領了 {rewards} 檔在線獎勵", kind="done")
    return 0


def guarded_main():
    """出錯也要通知，不要默默死掉（錯誤訊息照樣印出來）。"""
    try:
        return main()
    except Exception as e:                  # noqa: BLE001
        notify("城戰派兵", f"程式出錯停下來了：{type(e).__name__}", kind="error")
        raise


if __name__ == "__main__":
    sys.exit(guarded_main())

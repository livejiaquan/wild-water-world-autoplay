#!/usr/bin/env python3
"""裝備廠自動鍛造：把材料一份一份做完。

開始前，遊戲停在裝備廠的鍛造畫面（看得到「開始鍛造」）。

    python3 forge_bot.py                 # 三個分頁都做，藍紫橙紅都做
    python3 forge_bot.py --tabs 槍械,防具 --tiers 藍,紫
    python3 forge_bot.py --keep-gold 500000   # 金幣至少留 50 萬
    python3 forge_bot.py --dry-run       # 只說它想做什麼，不點
    python3 forge_bot.py --look          # 讀一次畫面，印出看到什麼就結束

流程（每次只做一個動作，做完重新看畫面）：
    鍛造畫面 → 選中的材料夠一份就按「開始鍛造」，不夠就點同分頁下一張夠的卡
             → 這個分頁都不夠了，切下一個分頁
    鍛造中   → 等（滿級約 2 秒），不按加速
    恭喜獲得 → 點「點擊空白區域關閉」

絕對不點：加速、快速兌換、兌換、自動鍛造。「快速兌換」被勾起來就不做（會用到通用材料）。
只在自己的材料夠一份時才按，所以通用材料一個都不會用到。
"""
import argparse
import os
import random
import signal
import sys
import time

import forge
from bot import APP_HINTS, keep_awake, notify, parse_click_delay
from keys import Keys
from ocr import ocr
from runlog import RunLog
from winio import click_bg, click_front, covered_by, find_windows, grab, img_scale

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
STOP_FILE = os.path.join(HERE, "STOP")
PAUSE_FILE = os.path.join(HERE, "PAUSE")

# 點之前等幾秒。第一版跟刷關一樣隨機 0.5–1.2，第二版 0.15–0.4，都還嫌慢，
# 12/20 改成不要隨機、越快越好：預設不等，位置也不偏（只有設成隨機範圍時才偏）
CLICK_DELAY = "0"
JITTER = 6                 # --click-delay 設成隨機範圍時，點的位置隨機偏幾個截圖像素
START_WAIT = 6.0           # 按了開始鍛造，幾秒內要看到鍛造中或恭喜獲得
START_TRIES = 3            # 連幾次按了都沒開工就收工
DONE_CONFIRM = 2           # 連幾張都說這個分頁沒有夠的卡，才算做完（OCR 偶爾漏讀一張卡）
HALT_CONFIRM = 2           # 連幾張都看到要停的字才停（OCR 偶爾讀錯一張）
UNKNOWN_WARN = 20          # 看不懂畫面幾秒就通知
UNKNOWN_QUIT = 90          # 看不懂畫面幾秒就收工
TAB_TRIES = 3              # 點分頁幾次都沒切過去就收工
# 這些字的附近絕對不點（點之前再檢查一次位置）
NO_TOUCH = ("加速", "快速兌換", "快速兑换", "兌換", "兑换", "自動鍛造", "自动锻造")
NO_TOUCH_RADIUS = 70       # 單位：遊戲畫面寬 / 1000
# 點之前只重讀要點的那一小塊（整張要 0.15 秒，這一塊只要零點零幾秒）：
# 要點的字還在、旁邊沒冒出「加速」才點。「開始鍛造」按下去會原地變成「加速」，
# 「恭喜獲得」的「點擊空白區域關閉」也剛好在開始鍛造的位置上，所以這一步不能省
CHECK_HALF_W = 220         # 單位同上
CHECK_HALF_H = 110

running = True


def on_sigint(*_):
    global running
    running = False


def pick_window(app):
    """只看 App 名稱，不看視窗標題：瀏覽器、Claude 的標題常有「水世界」，不能被當成遊戲。"""
    hints = [h.strip().lower() for h in app.split(",") if h.strip()]
    wins = [w for w in find_windows(min_size=300)
            if any(h in w["owner"].lower() for h in hints)]
    wins.sort(key=lambda w: (w["h"] <= w["w"], -w["w"] * w["h"]))   # 直式優先
    return wins[0] if wins else None


def too_close(point, items, unit):
    """要點的位置離不能碰的字太近就回傳那個字。"""
    x, y = point
    for t, tx, ty, _ in items:
        n = forge.norm(t)
        if any(n == k or (k == "加速" and n.startswith(k) and "器" not in n) for k in NO_TOUCH):
            if abs(tx - x) < NO_TOUCH_RADIUS * unit * 2 and abs(ty - y) < NO_TOUCH_RADIUS * unit:
                return n
    return None


def still_there(img, step, unit):
    """點之前確認：要點的位置附近還看得到 step.label，而且沒有不能碰的字。

    回傳 (可以點嗎, 這一塊讀到的字（換回整張圖的座標）)。
    """
    x, y = step.at
    h, w = img.shape[:2]
    x0, y0 = max(0, int(x - CHECK_HALF_W * unit)), max(0, int(y - CHECK_HALF_H * unit))
    x1, y1 = min(w, int(x + CHECK_HALF_W * unit)), min(h, int(y + CHECK_HALF_H * unit))
    items = [(t, cx + x0, cy + y0, c) for t, cx, cy, c in ocr(img[y0:y1, x0:x1])]
    texts = [forge.norm(t) for t, *_ in items]
    seen = any(step.label in t for t in texts)
    danger = any(t.startswith("加速") and "器" not in t for t in texts)
    return seen and not danger, items


def parse_list(text, allowed, what):
    out = [s.strip() for s in text.replace("，", ",").split(",") if s.strip()]
    bad = [s for s in out if s not in allowed]
    if bad or not out:
        raise argparse.ArgumentTypeError(f"{what}只能是 {'、'.join(allowed)}，看不懂：{'、'.join(bad) or text}")
    return out


def look(app):
    win = pick_window(app)
    if not win:
        print("找不到遊戲視窗")
        return 1
    img = grab(win)
    items = ocr(img)
    v = forge.read(img, items)
    print("讀到的字：")
    for t, x, y, c in items:
        print(f"   {t}  ({x},{y}) {c:.1f}")
    print()
    print("判斷：", v.summary())
    print("金幣：", v.gold, " 分頁位置：", v.tabs)
    step = forge.plan(v, list(forge.TABS))
    print("下一步：", step.kind, step.why)
    import cv2
    os.makedirs(os.path.join(OUT, "forge"), exist_ok=True)
    path = os.path.join(OUT, "forge", "look.png")
    cv2.imwrite(path, img)
    print("截圖存在", path)
    return 0


def main():
    ap = argparse.ArgumentParser(description="裝備廠自動鍛造")
    ap.add_argument("--tabs", default="槍械,防具,兵刃",
                    type=lambda s: parse_list(s, forge.TABS, "分頁"),
                    help="要做哪些分頁，依序（預設 槍械,防具,兵刃）")
    ap.add_argument("--tiers", default="藍,紫,橙,紅",
                    type=lambda s: parse_list(s, forge.TIERS, "品質"),
                    help="要做哪些品質（預設 藍,紫,橙,紅）")
    ap.add_argument("--keep-gold", type=int, default=0,
                    help="金幣至少留多少（預設 0）")
    ap.add_argument("--click-delay", default=CLICK_DELAY, type=parse_click_delay,
                    help="點之前等幾秒：預設 0（不等）；固定寫 0.3，隨機寫 0.15-0.4（位置也會偏一點）")
    ap.add_argument("--app", default=",".join(APP_HINTS))
    ap.add_argument("--dry-run", action="store_true", help="只說它想做什麼，不點")
    ap.add_argument("--look", action="store_true", help="讀一次畫面就結束")
    args = ap.parse_args()
    if args.look:
        return look(args.app)

    signal.signal(signal.SIGINT, on_sigint)
    os.makedirs(OUT, exist_ok=True)
    if os.path.exists(STOP_FILE):
        os.remove(STOP_FILE)
    log = RunLog(OUT)
    log.line(f"鍛造模式 參數: {vars(args)}")
    win = pick_window(args.app)
    if not win:
        log.say("找不到遊戲視窗。請確認遊戲開著、而且停在裝備廠的鍛造畫面。")
        log.finish({}, "找不到遊戲視窗")
        return 1

    kb = Keys()
    keep_awake()
    log.say(f"裝備廠鍛造：分頁 {'→'.join(args.tabs)}，品質 {'、'.join(args.tiers)}，"
            f"做到自己的材料不夠一份為止" + (f"，金幣至少留 {args.keep_gold:,}" if args.keep_gold else ""))
    log.say("不按加速、不勾快速兌換、不按兌換，通用材料一個都不用")
    if kb.ok:
        log.say("按 空白鍵 暫停／繼續，按 q 結束")
    if args.dry_run:
        log.say("** 乾跑模式：只說它想做什麼，不會真的點 **")

    todo = list(args.tabs)
    made = {}                  # (分頁, 品質) → 做了幾件
    gold = None
    paused = file_paused = False
    done_votes = halt_votes = 0
    pending = None             # 按了開始鍛造還沒確認：(時間, 分頁, 品質, 持有數)
    start_fails = 0
    tab_taps = {}
    unknown_since, unknown_warned = None, False
    last_why = None
    reason = "正常結束"

    def nap(seconds):
        end = time.time() + seconds
        while time.time() < end and running:
            if os.path.exists(STOP_FILE):
                return False
            time.sleep(min(0.05, max(0.0, end - time.time())))   # 不要多睡（以前每段 0.1 秒，常多睡半段）
        return running

    while running:
        if os.path.exists(STOP_FILE):
            reason = "看到 STOP 檔"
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
            break
        img = grab(win)
        scale = img_scale(win, img)
        items = ocr(img)
        v = forge.read(img, items)
        gold = v.gold if v.gold is not None else gold

        # 按了開始鍛造之後：看到鍛造中或恭喜獲得就算開工；太久還在原畫面就算沒按到
        if pending:
            t0, tab, tier, have = pending
            if v.kind in ("forging", "reward"):
                made[(tab, tier)] = made.get((tab, tier), 0) + 1
                n = sum(made.values())
                log.say(f"🔨 第 {n} 件：{tier}色{tab}（材料 {have} → {have - forge.NEED_OF[tier]}）")
                pending, start_fails = None, 0
            elif time.time() - t0 > START_WAIT:
                start_fails += 1
                pending = None
                log.snapshot(img, "forge_no_start", items, "按了開始鍛造沒開工")
                if start_fails >= START_TRIES:
                    reason = f"按了 {start_fails} 次開始鍛造都沒開工"
                    break
                log.say("按了開始鍛造沒反應，再試一次")

        if v.kind == "unknown":
            unknown_since = unknown_since or time.time()
            gone = time.time() - unknown_since
            if gone > UNKNOWN_WARN and not unknown_warned:
                unknown_warned = True
                log.snapshot(img, "forge_unknown", items, "看不懂畫面")
                log.say(f"已經 {UNKNOWN_WARN} 秒看不懂畫面，先不點。請回到裝備廠的鍛造畫面")
                notify("裝備廠鍛造", "畫面停在程式看不懂的地方，請回到鍛造畫面")
            if gone > UNKNOWN_QUIT:
                reason = f"{UNKNOWN_QUIT} 秒都看不懂畫面"
                break
        else:
            if unknown_warned:
                log.say("✅ 回到鍛造畫面，繼續")
            unknown_since, unknown_warned = None, False

        step = forge.plan(v, todo, args.tiers, args.keep_gold, gold)
        if step.kind == "stop" and v.halt:
            halt_votes += 1
            if halt_votes < HALT_CONFIRM:
                step = forge.Step("wait", why=f"看到「{v.halt}」，再確認一次", seconds=0.2)
        else:
            halt_votes = 0
        if step.kind == "done":
            done_votes += 1
            if done_votes < DONE_CONFIRM:
                step = forge.Step("wait", why="再確認一次是不是都不夠了", seconds=0.2)
            else:
                done_votes = 0
                left = " ".join(f"{c.tier}{c.have}/{c.need}" for c in v.cards)
                log.say(f"✅ {step.why}材料做完了（剩 {left or '讀不到'}）")
                todo.pop(0)
                continue
        else:
            done_votes = 0
        if step.why != last_why:
            log.line(f"[{v.summary()}] → {step.kind} {step.why}")
            last_why = step.why

        if step.kind == "stop":
            reason = step.why
            if v.halt or step.why.startswith("「快速兌換」"):
                log.snapshot(img, "forge_stop", items, step.why)
            break
        if step.kind == "wait":
            if not nap(step.seconds):
                break
            continue
        if pending:                     # 剛按了開始鍛造，還在等它開工：什麼都不點
            nap(0.15)
            continue
        if step.why.startswith("切到"):
            n = tab_taps.get(todo[0], 0) + 1
            tab_taps[todo[0]] = n
            if n > TAB_TRIES:
                reason = f"點了 {TAB_TRIES} 次「{todo[0]}材料」都沒切過去"
                break

        # ---- 點 ----
        log.say(step.why)
        if args.dry_run:
            if step.why.startswith("開始鍛造"):
                reason = "乾跑模式：走到要按開始鍛造為止"
                break
            nap(2)
            continue
        lo, hi = args.click_delay
        if not nap(random.uniform(lo, hi)):
            break
        # 等待期間畫面可能變了：重讀要點的那一塊，還是同一個東西才點
        img2 = grab(win)
        ok, items2 = still_there(img2, step, v.unit)
        if img2.shape != img.shape or not ok:
            log.line(f"點之前「{step.label}」不見了或旁邊有加速，重新看")
            continue
        x, y = step.at
        if hi > lo:
            x += random.randint(-JITTER, JITTER)
            y += random.randint(-JITTER, JITTER)
        bad = too_close((x, y), items2 + items, v.unit)
        if bad:
            reason = f"要點的位置太靠近「{bad}」，不敢點"
            log.snapshot(img2, "forge_too_close", items2, reason)
            break
        if covered_by(win, x, y, scale):
            log.say("遊戲視窗被別的視窗蓋住了，先不點")
            nap(2)
            continue
        if start_fails:
            click_front(win, x, y, scale)
        else:
            click_bg(win, x, y, scale)
        log.action("forge", None, step.why, (x, y))
        if step.why.startswith("開始鍛造"):
            sel = v.selected
            pending = (time.time(), todo[0], sel.tier, sel.have)
        nap(0.15)

    total = sum(made.values())
    detail = "、".join(f"{tier}色{tab} {n} 件" for (tab, tier), n in made.items()) or "沒做"
    log.say(f"收工：{reason}。這次做了 {total} 件（{detail}）")
    normal = reason.startswith("全部做完") or reason in ("按了 q", "看到 STOP 檔")
    notify("裝備廠鍛造", f"{'做完了' if normal else '停下來了'}：{reason}，共 {total} 件",
           kind="done" if normal else "stuck")
    log.finish({"做了幾件": total}, reason)
    kb.restore()
    return 0 if normal else 1


if __name__ == "__main__":
    sys.exit(main())

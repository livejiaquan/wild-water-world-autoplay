#!/usr/bin/env python3
"""家園工坊自動合成：照她的玩法流程生產、合成、交訂單，體力用完就停下來通知。

開始前，遊戲停在家園工坊的棋盤畫面（看得到訂單列和 7×9 棋盤）。

    python3 workshop_bot.py --look       # 什麼都不點，只看畫面，存一張標註圖（第一次先跑這個）
    python3 workshop_bot.py --dry-run    # 會點棋子認名字、點訂單看要什麼，但不合成、不生產
    python3 workshop_bot.py --no-generate  # 只合成、交單，不點生產器（不花體力）
    python3 workshop_bot.py              # 正常跑

每次只做一個動作，做完重新看畫面再決定下一個：
    認棋子：沒看過的棋子點一下，讀下方「名稱（等級N）」。點一下只會選取，不花體力；
            已經選取的不再點（生產器、體力瓶選取中再點一下就會用掉）。
    讀訂單：點訂單托盤上的東西會跳圖鑑，讀標題和等級，再按 ✕ 關掉。
    決定：交單 → 解鎖蜘蛛網 → 合訂單要的 → 生產（留 2 格空）→ 騰空間。規則在 workshop_plan.py。

絕對不做：刪除、賣出、花鑽石、加速、按「增加格子」、拿生產器去合成。
要丟東西、拖曳一直失敗、帳號在別處登入、看不懂畫面太久：停下來通知。
"""
import argparse
import json
import os
import signal
import time
import urllib.request
from datetime import datetime, timedelta

import cv2

import workshop as W
import workshop_data as wd
import workshop_plan as P
from bot import APP_HINTS, keep_awake, notify as mac_notify, pick_window
from keys import Keys
from ocr import ocr
from runlog import RunLog
from winio import click_bg, covered_by, drag, grab, img_scale, user_idle

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out", "workshop")
STOP_FILE = os.path.join(HERE, "STOP")
PAUSE_FILE = os.path.join(HERE, "PAUSE")
NTFY_FILE = os.path.join(HERE, "ntfy_topic.txt")   # 手機通知的頻道名稱（自己建，不進 git）

SETTLE_TAP = 0.45       # 點完等畫面反應
SETTLE_DRAG = 0.8       # 拖完等合成動畫
SETTLE_POPUP = 0.7      # 圖鑑彈窗跳出來的時間
# 外觀距離小於這個就當成同一種棋子。錄影量到：同一種棋子（含跳動、閃光動畫）
# 最大 2.51，不同種最小 3.68。認錯的代價很小：用掉／生產前會先讀名字確認，
# 合成會檢查結果，錯了就重新認。
SIG_SAME = 3.0
TAPS_PER_LOOK = 10      # 每輪最多點幾個沒看過的棋子（不要一次認完才動）
DRAG_FAILS_STOP = 2     # 連續幾次拖了沒合成就停下來通知
UNKNOWN_STOP = 40       # 幾秒看不懂畫面就停
IDLE_STOP = 60          # 同一個「沒事可做」持續幾秒就收工
IDLE_BEFORE_DRAG = 1.0  # 拖曳會借走滑鼠：人剛動過滑鼠就先等一下
NOEFFECT_STOP = 3       # 連續幾個動作畫面都沒變就停下來通知
ENERGY_CAP = 200        # 體力上限（她的答案：200）
ENERGY_MINUTES = 4      # 每 4 分鐘回 1 點
HALT_WORDS = ("其他設備", "其他设备", "其他裝置", "重啟遊戲", "重启游戏", "重新登入")
ENERGY_WORDS = ("體力不足", "体力不足", "補充體力", "购买体力", "購買體力", "恢復體力")
FREE_WORDS = ("免費", "免费")

running = True


def on_sigint(*_):
    global running
    running = False


def phone_topic():
    t = os.environ.get("WATERBOT_NTFY", "").strip()
    if not t and os.path.exists(NTFY_FILE):
        with open(NTFY_FILE, encoding="utf-8") as f:
            t = f.read().strip()
    return t or None


def notify(title, msg):
    """Mac 通知；有設定 ntfy 頻道的話，手機也會收到（ntfy app 訂同一個頻道）。"""
    mac_notify(title, msg)
    topic = phone_topic()
    if not topic:
        return
    body = json.dumps({"topic": topic, "title": title, "message": msg}).encode("utf-8")
    try:
        req = urllib.request.Request("https://ntfy.sh/", data=body,
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=8).read()
    except Exception:            # noqa: BLE001 — 通知失敗不影響主流程
        pass


class Bot:
    def __init__(self, win, log, can_generate=True):
        self.win, self.log = win, log
        self.can_generate = can_generate
        self.scale = 1.0
        self.grid = None
        self.fresh = False        # 這一張畫面有沒有找到棋盤（找不到就沿用上一次的位置）
        self.cells = {}
        self.pieces = {}          # (r, c) -> Piece（認得名字的）
        self.sigs = {}            # (r, c) -> 外觀特徵（認名字那時候的）
        self.cache = []           # [(特徵, 名字, 等級)]：認過的外觀
        self.unreadable = {}      # (r, c) -> 什麼時候點了卻讀不到名字
        self.selected = None      # 目前選取的格子（再點一次生產器就會生產！）
        self.sel_known = False    # selected 是確認過的，還是猜的
        self.orders_seen = {}     # 訂單的 key -> needs
        self.energy = None
        self.free_tried = False   # 體力 0 時點過生產器看免費體力了沒
        self.warehouse_full = False
        self.drag_fails = 0
        self.noeffect = 0         # 連續幾個動作點了沒反應
        self.stall = {}           # 訂單 key -> 東西都有了卻沒出現「完成」的次數
        self.size = (0, 0)        # 截圖寬高（像素），點擊前檢查有沒有超出視窗
        self.stats = {"合成": 0, "生產": 0, "交單": 0, "認棋子": 0, "放倉庫": 0}

    # ------------------------------------------------------------ 看
    def look(self):
        img = grab(self.win)
        self.scale = img_scale(self.win, img)
        self.size = (img.shape[1], img.shape[0])
        items = ocr(img)
        g = W.find_grid(img, items)
        self.fresh = g is not None
        if g is not None:
            self.grid = g
        return img, items

    def info_now(self, rc=None):
        """只讀下方資訊列（點完棋子用，比整張 OCR 快）。

        給 rc 的話，那一格沒有選取框就回傳空的 Info：點擊沒生效時，
        資訊列顯示的還是上一個選的東西，不能拿來當這一格的名字。
        """
        img = grab(self.win)
        if rc is not None and not W.is_selected(img, self.grid, rc):
            return W.Info()
        xa, ya, xb, yb = self.grid.box(*W.INFO_BAR)
        xa, ya = max(xa, 0), max(ya, 0)
        crop = img[ya:yb, xa:xb]
        items = [(t, x + xa, y + ya, c) for t, x, y, c in ocr(crop)]
        return W.read_info(items, self.grid)

    def empties(self, img=None):
        cells = W.read_cells(img, self.grid) if img is not None else self.cells.values()
        return sum(1 for c in cells if c.kind == "empty")

    # ------------------------------------------------------------ 動
    def inside(self, x, y):
        w, h = self.size
        return 0 <= x < w and 0 <= y < h

    def tap(self, x, y, why):
        self.log.line(f"點 ({x},{y})：{why}")
        if not self.inside(x, y):
            self.log.line(f"  ({x},{y}) 在遊戲視窗外面，不點")
            return False
        blk = covered_by(self.win, x, y, self.scale)
        if blk:
            self.log.say(f"遊戲被 {blk[0]} 蓋住了，等它移開")
            time.sleep(2)
            return False
        click_bg(self.win, x, y, self.scale)
        return True

    def tap_cell(self, rc, why):
        x, y = self.grid.center(*rc)
        if self.tap(x, y, why):
            self.selected, self.sel_known = rc, False     # 點了不一定有生效，要讀畫面確認

    def drag_to(self, p0, p1, why, slow=False):
        self.log.line(f"拖 {p0} → {p1}：{why}")
        if not (self.inside(*p0) and self.inside(*p1)):
            self.log.line("  有一端在遊戲視窗外面，不拖")
            return False
        if user_idle() < IDLE_BEFORE_DRAG:
            # 她正在用滑鼠：等她停手，但等的期間棋盤可能被她動過，
            # 所以這次不拖，回主迴圈重新看畫面再決定
            while running and user_idle() < IDLE_BEFORE_DRAG:
                time.sleep(0.3)
            self.log.line("  剛剛有人在用滑鼠，重新看畫面再決定")
            return False
        if not running:
            return False
        for p in (p0, p1):
            blk = covered_by(self.win, p[0], p[1], self.scale)
            if blk:
                self.log.say(f"遊戲被 {blk[0]} 蓋住了，等它移開")
                time.sleep(2)
                return False
        drag(self.win, p0, p1, self.scale,
             steps=60 if slow else 14, duration=2.0 if slow else 0.35)
        return True

    # ------------------------------------------------------------ 認棋子
    def sync(self, img):
        """用畫面更新棋盤模型：空掉的格子拿掉，外觀變了的格子重新認。回傳還不認得的格子。"""
        cells = W.read_cells(img, self.grid)
        self.cells = {c.rc: c for c in cells}
        sel = [c.rc for c in cells if c.sel]
        if sel:
            self.selected, self.sel_known = sel[0], True
        todo = []
        for c in cells:
            if c.kind in ("empty", "wood"):
                self.pieces.pop(c.rc, None)
                self.sigs.pop(c.rc, None)
                continue
            p = self.pieces.get(c.rc)
            if p is not None and W.sig_dist(self.sigs.get(c.rc), c.sig) < SIG_SAME:
                p.web = c.kind == "web"
                continue
            hit = self._from_cache(c.sig)
            if hit:
                self.pieces[c.rc] = P.Piece(c.rc, hit[0], hit[1], web=c.kind == "web",
                                            gen=c.gen or self._is_gen(hit[0], hit[1]))
                self.sigs[c.rc] = c.sig
                continue
            self.pieces.pop(c.rc, None)
            if time.time() - self.unreadable.get(c.rc, 0) > 120:
                todo.append(c)
        return todo

    def _from_cache(self, sig):
        best = None
        for s, name, lv in self.cache:
            d = W.sig_dist(s, sig)
            if d < SIG_SAME and (best is None or d < best[0]):
                best = (d, name, lv)
        return best[1:] if best else None

    @staticmethod
    def _is_gen(name, lv):
        k = wd.lookup(name, lv)
        return bool(k and k.kind == "gen")

    def tap_safe(self, rc):
        """現在點 rc 會不會只是選取。

        生產器、體力瓶、家園幣、箱子「已經選著再點一下」就會生產或用掉。
        選取狀態確定、而且選著的是別格，就安全；不確定時讀下方資訊列：
        沒選東西、或選著的是普通物品（普通物品點兩下也不會怎樣）都安全；
        選著的是會被點掉的東西、又分不出是不是 rc，就先把選取移走。
        """
        if self.sel_known and self.selected != rc:
            return True
        info = self.info_now()
        if info.none:
            self.selected, self.sel_known = None, True
            return True
        k = wd.lookup(info.name, info.level) if info.name else None
        if k and k.kind == "item" and not info.producer:
            return True                     # 選著的是普通物品
        mine = self.pieces.get(rc)
        if info.name and mine and \
                (wd.norm(info.name), info.level) != (wd.norm(mine.name), mine.level):
            return True                     # 選著的是別的東西
        return self._move_selection(rc)

    def _move_selection(self, rc):
        """把選取移到一個點了不會怎樣的地方：認得的普通物品，或空格。"""
        for prc, p in self.pieces.items():
            k = p.kind
            if prc != rc and k and k.kind == "item" and not p.web:
                self.tap_cell(prc, "先點一個普通物品，確定選取在哪")
                time.sleep(SETTLE_TAP)
                if W.is_selected(grab(self.win), self.grid, prc):
                    self.selected, self.sel_known = prc, True
                    return True
                break
        empty = next((c.rc for c in self.cells.values() if c.kind == "empty"), None)
        if empty:
            self.tap(*self.grid.center(*empty), "點空格，取消選取")
            time.sleep(SETTLE_TAP)
            if self.info_now().none:
                self.selected, self.sel_known = None, True
                return True
        self.log.line(f"  {rc} 點下去可能會生產或用掉東西，不確定它是不是已經選著，先不點")
        return False

    def identify(self, todo):
        """點沒看過的棋子，讀名字。點一下只會選取；已經選取的不再點，直接讀。
        沒閃電的先點，選取位置確定了再點生產器。"""
        n = done = 0
        for c in sorted(todo, key=lambda c: c.gen):
            if n >= TAPS_PER_LOOK or not running:
                break
            if c.rc != self.selected:
                if not self.tap_safe(c.rc):
                    continue
                self.tap_cell(c.rc, "認棋子")
                time.sleep(SETTLE_TAP)
                n += 1
            info = self.info_now(c.rc)
            if not info.name:
                self.unreadable[c.rc] = time.time()
                self.selected, self.sel_known = None, False
                self.log.line(f"  {c.rc} 讀不到名字（可能沒點到）")
                continue
            self.selected, self.sel_known = c.rc, True
            p = P.Piece(c.rc, info.name, info.level, web=c.kind == "web",
                        gen=c.gen or self._is_gen(info.name, info.level))
            self.pieces[c.rc] = p
            self.sigs[c.rc] = c.sig
            if c.sig is not None:
                self.cache.append((c.sig, info.name, info.level))
            self.stats["認棋子"] += 1
            done += 1
            self.log.line(f"  {c.rc} = {info.name}（等級{info.level}）"
                          f"{'' if p.kind else '  ← 表上查不到，照名字處理'}")
        return n + done                     # 0 = 這輪什麼都沒做（剩下的都不敢點）

    # ------------------------------------------------------------ 訂單
    def order_key(self, o):
        return (o.reward, round(o.x / self.grid.cw))

    def probe_orders(self, img, items):
        """讀訂單要什麼：點托盤上的東西看圖鑑。讀過的記起來，訂單沒變就不再點。

        圖鑑關不掉的話回傳 None（這一輪不要再做別的，交給主迴圈處理彈窗）。
        """
        orders = W.read_orders(img, items, self.grid)
        for o in orders:
            key = self.order_key(o)
            if key in self.orders_seen:
                o.needs = list(self.orders_seen[key])
                continue
            if o.done_at:
                continue                    # 可以交的單直接交，不用知道內容
            found = []
            for slot in o.slots:
                if len(found) >= 2 or not running:
                    break
                if not self.tap(*slot, f"看訂單 +{o.reward} 要什麼"):
                    continue
                time.sleep(SETTLE_POPUP)
                _, pitems = self.look()
                pop = W.read_popup(pitems, self.grid)
                if pop is None:
                    continue
                if pop.title and pop.level:
                    k = wd.lookup(pop.title, pop.level)
                    if not any(f.name == pop.title and f.level == pop.level for f in found):
                        found.append(wd.Need(pop.title, pop.level, k))
                if not self.close_popup(pop):
                    return None             # 沒讀完整，不記；下次重讀
            if found:
                self.orders_seen[key] = found
                o.needs = found
                self.log.say(f"訂單 +{o.reward}：" + "、".join(
                    f"{n.name}（{n.level}級）{'' if n.kind else '?'}" for n in found))
            else:
                self.log.line(f"訂單 +{o.reward}：點了托盤沒跳圖鑑")
        return orders

    def check_quantities(self, orders):
        """點圖鑑只知道要什麼，不知道要幾個：同一張單上兩個一樣的東西會被當成一個。
        東西看起來都有了，卻連續幾輪沒出現「完成」，就當成要兩個。"""
        alloc, _ = P.allocate(orders, P.items_of(self.pieces))
        for o in orders:
            key = self.order_key(o)
            if o.needs and not o.done_at and all(alloc[id(o)]):
                self.stall[key] = self.stall.get(key, 0) + 1
                if self.stall[key] == 3 and len(o.needs) == 1:
                    n = o.needs[0]
                    o.needs.append(wd.Need(n.name, n.level, n.kind))
                    self.orders_seen[key] = list(o.needs)
                    self.log.say(f"訂單 +{o.reward} 的 {n.name} 有了卻不能交，應該是要兩個")
            else:
                self.stall.pop(key, None)

    def close_popup(self, pop):
        """按 ✕ 關掉彈窗，回傳有沒有關掉。"""
        if pop and pop.close_at:
            self.tap(*pop.close_at, f"關掉{pop.title or '彈窗'}")
            time.sleep(SETTLE_TAP)
        _, items = self.look()
        return W.read_popup(items, self.grid) is None

    # ------------------------------------------------------------ 執行
    def progress(self, ok, what):
        """記錄這個動作有沒有讓畫面變化。連續幾次都沒有就停下來（不要一直點）。"""
        if ok:
            self.noeffect = 0
            return None
        self.noeffect += 1
        self.log.line(f"  {what}：畫面沒變（連續第 {self.noeffect} 次）")
        if self.noeffect >= NOEFFECT_STOP:
            return f"連續 {self.noeffect} 次{what}都沒反應，請看一下遊戲畫面"
        return None

    def do(self, act):
        """執行一個動作並確認結果。回傳 None 繼續；字串 = 要停下來的原因。"""
        self.log.say(act.why)
        if act.kind == "tap" and act.detail.get("generate"):
            return self.generate(act.at)
        if act.kind == "tap":                       # 交單
            if not self.tap(*act.at, act.why):
                return None
            time.sleep(1.2)
            img, items = self.look()
            still = any(o.done_at and abs(o.done_at[0] - act.at[0]) < 0.6 * self.grid.cw
                        for o in W.read_orders(img, items, self.grid))
            if not still:
                self.stats["交單"] += 1
                self.orders_seen.clear()            # 訂單列會往前補，重讀
                self.stall.clear()
            return self.progress(not still, "按完成")
        if act.kind == "use":
            if not self.confirm(act.at):
                return None
            before = self.empties()
            old = self.cells.get(act.at)
            self.tap_cell(act.at, act.why)
            time.sleep(SETTLE_DRAG)
            img, cell = self._cell_after(act.at)
            changed = cell.kind == "empty" or self.empties(img) < before or \
                W.sig_dist(old.sig if old else None, cell.sig) >= SIG_SAME
            self.pieces.pop(act.at, None)
            return self.progress(changed, f"點{act.at}")
        if act.kind == "drag":
            return self.merge(act.at, act.to, act.why)
        if act.kind == "store":
            return self.store(act.at)
        if act.kind == "reward":
            before = self.empties()
            if not self.tap(*self.grid.at(*W.REWARD_BOX_AT), act.why):
                return None
            time.sleep(SETTLE_DRAG)
            img, _ = self.look()
            return self.progress(self.fresh and self.empties(img) < before, "拿獎勵區")
        return None

    def confirm(self, rc):
        """會花東西的點擊（生產、用掉）之前：選取它，讀下方名字，跟以為的一樣才繼續。

        外觀快取可能認錯，點錯生產器或把要留的瓶子用掉都很可惜。
        名字不一樣就改成讀到的名字，這次不點，下一輪重新決定。
        """
        p = self.pieces.get(rc)
        if self.selected != rc:
            if not self.tap_safe(rc):
                return False                # 不確定它是不是已經選著，點下去可能就用掉了
            self.tap_cell(rc, "先選取")
            time.sleep(SETTLE_TAP)
        info = self.info_now(rc)
        if not info.name:
            self.selected, self.sel_known = None, False
        if p and info.name and wd.norm(info.name) == wd.norm(p.name) and info.level == p.level:
            self.selected, self.sel_known = rc, True
            return True
        self.log.say(f"{rc} 原本以為是 {p.name if p else '?'}，"
                     f"下面寫的是 {info.name}（等級{info.level}），這次先不點")
        self.cache = [e for e in self.cache if e[0] is not self.sigs.get(rc)]
        if info.name:
            self.pieces[rc] = P.Piece(rc, info.name, info.level, web=bool(p and p.web),
                                      gen=bool(p and p.gen) or self._is_gen(info.name, info.level))
        else:
            self.pieces.pop(rc, None)
            self.sigs.pop(rc, None)
        return False

    def _cell_after(self, rc):
        img, _ = self.look()
        return img, {c.rc: c for c in W.read_cells(img, self.grid)}[rc]

    def merge(self, a, b, why):
        if not self.drag_to(self.grid.center(*a), self.grid.center(*b), why,
                            slow=self.drag_fails > 0):
            return None
        self.selected = b
        time.sleep(SETTLE_DRAG)
        img, cell = self._cell_after(a)
        if cell.kind != "empty":                    # 動畫慢的話再等一下
            time.sleep(0.6)
            img, cell = self._cell_after(a)
        bad = [s for s in (self.sigs.get(a), self.sigs.get(b)) if s is not None]
        for rc in (a, b):                           # 兩格都變了，下輪重新認
            self.pieces.pop(rc, None)
            self.sigs.pop(rc, None)
        if cell.kind == "empty":
            self.drag_fails = 0
            self.noeffect = 0
            self.stats["合成"] += 1
            return None
        # 沒合成：可能根本沒拖動，或兩個其實不是同一種、交換了位置。
        # 不管哪種，先把這兩格的外觀從快取拿掉，避免一直認錯一直拖。
        self.drag_fails += 1
        self.cache = [e for e in self.cache if not any(e[0] is s for s in bad)]
        self.log.snapshot(img, "drag_fail", note=why)
        if self.drag_fails >= DRAG_FAILS_STOP:
            return "拖曳合成連續失敗，請看一下遊戲畫面"
        self.log.say("這次沒合成，下次改慢慢拖")
        return None

    def store(self, rc):
        u, v = W.WAREHOUSE_AT
        target = self.grid.at(u, v - 0.45)          # 倉庫圖示在字的上面
        if not self.drag_to(self.grid.center(*rc), target, "放進倉庫"):
            return None
        time.sleep(SETTLE_DRAG)
        _, cell = self._cell_after(rc)
        self.pieces.pop(rc, None)
        if cell.kind == "empty":
            self.stats["放倉庫"] += 1
        else:
            self.warehouse_full = True
            self.log.say("倉庫放不進去，當作滿了")
        return None

    def generate(self, rc):
        """點生產器出一個東西。沒選取的要先點一下選取（不花體力），再點才會生產。"""
        if not self.confirm(rc):
            return None
        img, _ = self.look()                        # 確認選取花了點時間，用新畫面再數一次空格
        if not self.fresh:
            return None
        before = self.empties(img)
        if before < P.MIN_FREE:
            self.log.line(f"  只剩 {before} 格空，先不生產")
            return None
        self.tap_cell(rc, "生產")
        time.sleep(SETTLE_DRAG)
        img, items = self.look()
        if W.find_text(items, "棋盤已滿"):
            self.log.say("遊戲說棋盤已滿")
            return self.progress(False, "生產")
        if self.fresh and self.empties(img) < before:
            self.stats["生產"] += 1
            self.noeffect = 0
            return None
        # 體力視窗長什麼樣子還沒看過，只認得有「體力」字樣的。
        # 畫面最上面的體力是圖示不是字，所以棋盤被蓋住又讀到「體力」幾乎就是它。
        # 其他彈窗（沒關掉的圖鑑之類）交給主迴圈處理，不能當成體力用完。
        texts = [t for t, *_ in items]
        if any(w in t for t in texts for w in ENERGY_WORDS) or \
                (not self.fresh and W.read_popup(items, self.grid) is None
                 and any("體力" in t or "体力" in t for t in texts)):
            return self.energy_popup(img, items)
        if not self.fresh:
            self.log.snapshot(img, "after_generate", items, note="點生產器後畫面被蓋住")
            return None
        return self.progress(False, "生產")

    def energy_popup(self, img, items):
        """點生產器沒出東西、跳了視窗：有免費的就領，沒有就算體力用完。

        還沒看過這個視窗長什麼樣子（她沒錄到），所以只點寫著「免費」的地方，
        其他什麼都不點（尤其是鑽石），截圖留著之後對照。
        """
        self.log.snapshot(img, "energy_popup", items)
        free = W.find_text(items, *FREE_WORDS)
        if free:
            self.tap(*free, "免費領體力")
            time.sleep(1.2)
            self.log.say("領了免費體力")
            self.energy = None
            self.free_tried = False
            return None
        self.energy = 0
        return "體力用完"


def wait_full(log, energy):
    """體力用完：通知，等到回滿再通知一次，然後收工（她說回滿要等她叫才繼續）。"""
    need = max(ENERGY_CAP - (energy or 0), 0) * ENERGY_MINUTES * 60
    full_at = datetime.now() + timedelta(seconds=need)
    msg = f"體力用完了，大約 {full_at:%m/%d %H:%M} 回滿 {ENERGY_CAP}"
    notify("工坊體力用完", msg)
    log.say(msg + "，到時候會再通知一次（按 Ctrl+C 可以直接結束）")
    end = time.time() + need
    while running and time.time() < end:
        if os.path.exists(STOP_FILE):
            return
        time.sleep(5)
    if running:
        notify("工坊體力回滿了", f"體力應該回到 {ENERGY_CAP} 了，要繼續的話再開一次")
        log.say("體力回滿了，已通知")


# ---------------------------------------------------------------- 只看不點
KIND_MARK = {"empty": "·", "wood": "#", "web": "w", "piece": "o"}


def look_only(win, log):
    """不點任何東西：找棋盤、分格子、讀訂單和體力，存一張標註圖。"""
    img = grab(win)
    items = ocr(img)
    g = W.find_grid(img, items)
    if g is None:
        path = log.snapshot(img, "look_nogrid", items)
        log.say(f"找不到棋盤。截圖在 {path}")
        return 1
    log.say(describe(img, items, g))
    path = os.path.join(OUT, "look.png")
    cv2.imwrite(path, annotate(img, items, g))
    log.say(f"標註圖：{path}")
    return 0


def describe(img, items, g):
    cells = W.read_cells(img, g)
    info = W.read_info(items, g)
    out = [f"棋盤：左上 ({g.x0:.0f},{g.y0:.0f})，格子 {g.cw:.1f}×{g.ch:.1f} 像素",
           f"體力：{W.read_energy(items, g)}　獎勵區有東西：{W.reward_badge(img, g)}",
           f"選取中：{info.name or '（沒有）'}" + (f"（等級{info.level}）" if info.level else "")]
    for o in W.read_orders(img, items, g):
        out.append(f"訂單 +{o.reward}{'（可以交）' if o.done_at else ''}")
    by = {c.rc: c for c in cells}
    for r in range(W.ROWS):
        row = ""
        for c in range(W.COLS):
            cell = by[(r, c)]
            row += ("⚡" if cell.gen else KIND_MARK[cell.kind]) + ("*" if cell.sel else " ")
        out.append("  " + row)
    out.append("（· 空格  # 木板  w 蜘蛛網  o 棋子  ⚡ 生產器  * 選取中）")
    return "\n".join(out)


def annotate(img, items, g):
    out = img.copy()
    colors = {"empty": (200, 200, 200), "wood": (40, 80, 140), "web": (255, 255, 255),
              "piece": (0, 200, 0)}
    for cell in W.read_cells(img, g):
        xa, ya, xb, yb = g.rect(cell.r, cell.c, inset=0.06)
        cv2.rectangle(out, (xa, ya), (xb, yb), colors[cell.kind], 2)
        if cell.gen:
            cv2.circle(out, ((xa + xb) // 2, (ya + yb) // 2), 6, (0, 220, 255), -1)
    for o in W.read_orders(img, items, g):
        a, b = o.tray
        y = o.slots[0][1]
        cv2.rectangle(out, (a, y - int(0.4 * g.cw)), (b, y + int(0.4 * g.cw)), (255, 0, 255), 2)
        for sx, sy in o.slots:
            cv2.circle(out, (sx, sy), 4, (255, 0, 255), -1)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="家園工坊自動合成")
    ap.add_argument("--app", default=",".join(APP_HINTS))
    ap.add_argument("--look", action="store_true", help="什麼都不點，只看畫面、存標註圖")
    ap.add_argument("--dry-run", action="store_true",
                    help="點棋子認名字、點訂單看內容，說它想做什麼，但不合成、不生產、不交單")
    ap.add_argument("--no-generate", action="store_true", help="不點生產器（不花體力）")
    ap.add_argument("--max-actions", type=int, default=0, help="做幾個動作就停（0 = 不限）")
    args = ap.parse_args(argv)

    signal.signal(signal.SIGINT, on_sigint)
    os.makedirs(OUT, exist_ok=True)
    if os.path.exists(STOP_FILE):
        os.remove(STOP_FILE)
    log = RunLog(OUT)
    log.line(f"工坊模式 參數: {vars(args)}")
    win = pick_window(args.app)
    if not win:
        log.say("找不到遊戲視窗。請確認遊戲開著、停在家園工坊的棋盤。")
        log.finish({}, "找不到遊戲視窗")
        return 1
    if args.look:
        rc = look_only(win, log)
        log.finish({}, "只看不點")
        return rc

    kb = Keys()
    keep_awake()
    bot = Bot(win, log, can_generate=not args.no_generate)
    log.say("家園工坊：交單 → 解鎖 → 合訂單要的 → 生產，體力用完會通知")
    log.say("不刪除、不賣、不花鑽石；要丟東西或卡住會停下來叫你")
    if kb.ok:
        log.say("按 空白鍵 暫停／繼續，按 q 結束")
    if args.dry_run:
        log.say("** 乾跑：會點棋子和訂單來認東西，但不合成、不生產、不交單 **")
    if not phone_topic():
        log.say("（沒設定手機通知，只會跳 Mac 通知；設定方式見 docs/workshop.md）")

    paused = file_paused = False
    reason = "正常結束"
    unknown_since = None
    idle_since, last_why = None, None
    actions = popup_tries = 0
    try:
        while running:
            if os.path.exists(STOP_FILE):
                reason = "看到 STOP 檔"
                break
            want = os.path.exists(PAUSE_FILE)
            if want != file_paused:
                file_paused = paused = want
                log.say("⏸  已暫停" if paused else "▶️  繼續")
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

            w = pick_window(args.app)
            if w is None:
                reason = "遊戲視窗不見了"
                break
            bot.win = w
            img, items = bot.look()
            if any(h in t for t, *_ in items for h in HALT_WORDS):
                notify("工坊停下來了", "帳號好像在別的地方登入了")
                reason = "帳號在別處登入，不搶"
                log.snapshot(img, "halt", items)
                break
            pop = W.read_popup(items, bot.grid) if bot.grid else None
            if pop is not None:
                popup_tries += 1
                if popup_tries > 4:             # ✕ 的位置在這台 Mac 上可能不一樣
                    notify("工坊停下來了", f"{pop.title or '彈窗'}關不掉，請手動關一下")
                    reason = "彈窗關不掉"
                    log.snapshot(img, "popup_stuck", items)
                    break
                bot.close_popup(pop)
                continue
            popup_tries = 0
            if not bot.fresh:
                unknown_since = unknown_since or time.time()
                if time.time() - unknown_since > UNKNOWN_STOP:
                    notify("工坊停下來了", "看不到工坊棋盤，請切回家園工坊")
                    reason = "看不到工坊棋盤"
                    log.snapshot(img, "unknown", items)
                    break
                time.sleep(1)
                continue
            unknown_since = None
            e = W.read_energy(items, bot.grid)
            if e is not None:
                bot.energy = e

            todo = bot.sync(img)
            if todo and bot.identify(todo):
                continue
            orders = bot.probe_orders(img, items)
            if orders is None:
                continue                        # 圖鑑沒關掉，回到上面處理彈窗
            bot.check_quantities(orders)
            empties = [rc for rc, c in bot.cells.items() if c.kind == "empty"]
            wood = {rc for rc, c in bot.cells.items() if c.kind == "wood"}
            act = P.plan(bot.pieces, empties, wood, orders, bot.energy,
                         warehouse_full=bot.warehouse_full,
                         reward_waiting=W.reward_badge(img, bot.grid),
                         can_generate=bot.can_generate, selected=bot.selected)
            if args.dry_run:
                log.say(f"［乾跑］認得 {len(bot.pieces)} 個棋子，體力 {bot.energy}，"
                        f"訂單 {len(orders)} 張")
                for o in orders:
                    log.say(f"  訂單 +{o.reward}: " + ("、".join(
                        f"{x.name}({x.level})" for x in o.needs) or "（沒讀到）"))
                log.say(f"［乾跑］下一步會：{act.why}")
                reason = "乾跑看完一輪"
                break
            if act.kind == "stop":
                if act.detail.get("energy") and act.at and not bot.free_tried:
                    # 體力 0 的時候點生產器會跳體力視窗，裡面可能有一次免費的
                    bot.free_tried = True
                    log.say("體力 0，點生產器看看有沒有免費體力")
                    if bot.generate(act.at) is None:
                        continue
                    act.detail["energy"] = True
                if act.detail.get("energy"):
                    reason = "體力用完"
                    wait_full(log, bot.energy)
                else:
                    notify("工坊停下來了", act.why)
                    reason = act.why
                break
            if act.kind == "wait":
                if act.why != last_why:
                    log.say(act.why)
                    idle_since, last_why = time.time(), act.why
                if time.time() - idle_since > IDLE_STOP:
                    notify("工坊停下來了", act.why)
                    reason = act.why
                    break
                time.sleep(3)
                continue
            idle_since, last_why = None, None
            stop = bot.do(act)
            if stop == "體力用完":
                reason = stop
                wait_full(log, bot.energy)
                break
            if stop:
                notify("工坊停下來了", stop)
                reason = stop
                break
            actions += 1
            if args.max_actions and actions >= args.max_actions:
                reason = f"做滿 {actions} 個動作"
                break
    except Exception as ex:                 # noqa: BLE001 — 出錯要通知，不要默默死掉
        log.exception("主迴圈", ex)
        notify("工坊停下來了", f"程式出錯：{type(ex).__name__}")
        reason = f"程式出錯：{ex}"
    finally:
        kb.restore()
    log.say(f"收工：{reason}")
    log.finish(bot.stats, reason)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

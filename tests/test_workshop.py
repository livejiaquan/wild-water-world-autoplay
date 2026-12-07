"""家園工坊自動合成的測試。

一、真實畫面判讀：女友 2026-12-07 用手機錄的 4 段影片擷取 18 張（tests/fixtures/workshop）。
二、規劃規則：照她的玩法流程和問卷答案，一條一條測。
三、假遊戲：用一個照遊戲規則動的假棋盤跑真正的 workshop_bot.main()，
    看認棋子、讀訂單、合成、交單、體力用完、要丟東西、拖曳失敗、帳號被擠掉時怎麼做。

    ./waterbot/.venv/bin/python tests/test_workshop.py
"""
import itertools
import os
import shutil
import sys
import tempfile

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "waterbot"))

import workshop as W            # noqa: E402
import workshop_bot as B        # noqa: E402
import workshop_data as wd      # noqa: E402
import workshop_plan as P       # noqa: E402
from ocr import ocr             # noqa: E402

FIX = os.path.join(HERE, "fixtures", "workshop")
fails = []


def check(name, got, want):
    ok = got == want
    print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {got}")
    if not ok:
        print(f"        預期 {want}")
        fails.append(name)


_cache = {}


def load(name):
    if name not in _cache:
        img = cv2.imread(os.path.join(FIX, name + ".jpg"))
        _cache[name] = (img, ocr(img))
    return _cache[name]


def grid_of(name):
    img, items = load(name)
    return W.find_grid(img, items)


# ====================================================================== 一、真實畫面
print("── 真實畫面判讀 ──")
BOARDS = ["after_deliver", "after_produce", "board_busy", "board_full_toast", "chest_selected",
          "cloth_l3", "fish_selected", "gen_selected", "idle", "merged_l2", "order_done",
          "piggy_selected", "reward_box"]
sizes = []
for n in BOARDS:
    g = grid_of(n)
    sizes.append(None if g is None else round(g.cw))
check("13 張有棋盤的畫面都找得到棋盤，格子寬 69 像素左右",
      all(s in (69, 70) for s in sizes), True)
check("彈窗蓋住棋盤時找不到棋盤（改用上一次的位置）",
      [grid_of(n) for n in ("chain_popup", "gen_popup", "order_popup", "warehouse")],
      [None] * 4)

# reward_box 這張逐格對過原圖
img, items = load("reward_box")
g = grid_of("reward_box")
cells = {c.rc: c for c in W.read_cells(img, g)}
rows = ["".join(("⚡" if cells[(r, c)].gen else B.KIND_MARK[cells[(r, c)].kind])
                for c in range(W.COLS)) for r in range(W.ROWS)]
check("reward_box：每一格的種類", rows,
      ["wooooow", "wooowoo", "ooooooo", "oooo·oo", "o·oooo·", "oo··o⚡o",
       "⚡w⚡o⚡ww", "w#www##", "#######"])
check("reward_box：獎勵區有紅點", W.reward_badge(img, g), True)
check("board_busy：訂單列捲走了，看不到獎勵區", W.reward_badge(*load("board_busy")[:1], grid_of("board_busy")), False)
check("reward_box：訂單 +32、+38", [o.reward for o in W.read_orders(img, items, g)], [32, 38])
check("reward_box：沒選東西", W.read_info(items, g).none, True)

img, items = load("order_done")
od = W.read_orders(img, items, grid_of("order_done"))
check("order_done：+18 那張可以交，+32 還不行", [(o.reward, o.done_at is not None) for o in od],
      [(18, True), (32, False)])

for n, want in [("fish_selected", ("魚", 1)), ("merged_l2", ("生魚片", 2)),
                ("cloth_l3", ("布匹", 3)), ("gen_selected", ("鹹魚風乾機", 5)),
                ("piggy_selected", ("存錢筒", 1)), ("chest_selected", ("寶箱", 1))]:
    img, items = load(n)
    info = W.read_info(items, grid_of(n))
    k = wd.lookup(info.name, info.level)
    check(f"{n}：下方資訊列讀到 {want[0]}（等級{want[1]}）",
          (k.name if k else info.name, info.level), want)
check("gen_selected：鹹魚風乾機是生產器", wd.lookup("鹹魚風乾機", 5).kind, "gen")
img, _ = load("merged_l2")
check("merged_l2：選取框在 (6,3)，旁邊的格子不算",
      [rc for rc in [(6, 3), (6, 2), (5, 3), (6, 4)] if W.is_selected(img, grid_of("merged_l2"), rc)],
      [(6, 3)])
img, _ = load("idle")
check("idle：沒有選取框", any(W.is_selected(img, grid_of("idle"), (r, c))
                          for r in range(9) for c in range(7)), False)

for pop, base, want in [("chain_popup", "fish_selected", ("chain", "生魚片", 2)),
                        ("gen_popup", "merged_l2", ("gen", "鹹魚風乾機", 5)),
                        ("order_popup", "after_deliver", ("chain", "隔熱棉", 4)),
                        ("warehouse", "idle", ("warehouse", "倉庫", None)),
                        ("warehouse_full_toast", "idle", ("warehouse", "倉庫", None))]:
    p = W.read_popup(load(pop)[1], grid_of(base))
    check(f"{pop}：彈窗", (p.kind, p.title, p.level) if p else None, want)
check("棋盤已滿的提示讀得到", W.find_text(load("board_full_toast")[1], "棋盤已滿") is not None, True)

# 外觀特徵：同一種棋子要比不同種的近，門檻 SIG_SAME 要夾在中間
img, items = load("reward_box")
cells = {c.rc: c for c in W.read_cells(img, grid_of("reward_box"))}
fish = [(0, 2), (0, 4), (0, 5), (1, 1), (1, 2), (1, 6), (2, 0), (2, 1), (2, 5), (2, 6),
        (3, 0), (3, 1), (3, 5), (3, 6), (4, 0), (4, 2), (5, 4)]
salmon = [(2, 3), (3, 2), (3, 3), (4, 3), (4, 4), (4, 5), (5, 0), (6, 3)]
other = [(0, 1), (0, 3), (1, 3), (1, 5), (2, 2), (2, 4), (5, 1), (5, 6), (5, 5), (6, 0), (6, 2), (6, 4)]


def d(a, b):
    return W.sig_dist(cells[a].sig, cells[b].sig)


same = [d(a, b) for grp in (fish, salmon) for a, b in itertools.combinations(grp, 2)]
diff = [d(a, b) for a in fish for b in salmon] + \
       [d(a, b) for a in fish + salmon for b in other] + \
       [d(a, b) for a, b in itertools.combinations(other, 2)]
check(f"同一種棋子的外觀距離都小於門檻 {B.SIG_SAME}（最大 {max(same):.2f}）",
      max(same) < B.SIG_SAME, True)
check(f"不同種棋子的外觀距離都大於門檻（最小 {min(diff):.2f}）", min(diff) > B.SIG_SAME, True)
img2, _ = load("after_deliver")
cells2 = {c.rc: c for c in W.read_cells(img2, grid_of("after_deliver"))}
drift = max(W.sig_dist(cells[a].sig, cells2[a].sig) for a in fish)
check(f"同一條魚隔幾秒（在跳動）還是認得出來（最大 {drift:.2f}）", drift < B.SIG_SAME, True)


# ====================================================================== 二、規劃規則
print("\n── 規劃規則 ──")


def pc(rc, name, lv, web=False):
    k = wd.lookup(name, lv)
    return P.Piece(rc, name, lv, web=web, gen=bool(k and k.kind == "gen"))


def order(reward, *needs, done=False, x=0):
    o = wd.Order(reward=reward, x=x)
    o.needs = [wd.Need(n, lv, wd.lookup(n, lv)) for n, lv in needs]
    if done:
        o.done_at = (100, 100)
    return o


def board(*ps):
    return {p.rc: p for p in ps}


ALL = [(r, c) for r in range(9) for c in range(7)]


def free_of(pieces, wood=()):
    return [rc for rc in ALL if rc not in pieces and rc not in wood]


GEN = pc((4, 3), "魚桶", 4)            # 4 級魚桶開始出魚

ps = board(GEN, pc((0, 0), "魚", 1), pc((0, 1), "魚", 1))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2), done=True)], 50)
check("有「完成」就先交單", (a.kind, a.at), ("tap", (100, 100)))

ps = board(GEN, pc((0, 0), "魚", 1), pc((1, 0), "魚", 1, web=True), pc((0, 1), "魚", 1))
a = P.plan(ps, free_of(ps), set(), [order(30, ("魚餅", 3))], 50)
check("先解鎖：把魚拖到蜘蛛網上的魚", (a.kind, a.to), ("drag", (1, 0)))
check("解鎖時拖的是沒被網住的那個", a.at in ((0, 0), (0, 1)), True)

ps = board(GEN, pc((0, 0), "魚", 1), pc((0, 1), "魚", 1), pc((0, 2), "生魚片", 2))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 50)
check("訂單要的已經有了，不多合", a.kind != "drag", True)

ps = board(GEN, pc((0, 0), "魚", 1), pc((0, 1), "魚", 1))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 50)
check("缺生魚片：兩條魚合成", (a.kind, {a.at, a.to}), ("drag", {(0, 0), (0, 1)}))

ps = board(GEN, pc((0, 0), "魚", 1))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 50)
check("只有一條魚：點魚桶生產", (a.kind, a.at, a.detail.get("generate")), ("tap", (4, 3), True))

ps = board(GEN, pc((0, 0), "魚", 1))
a = P.plan(ps, free_of(ps)[:1], set(), [order(30, ("生魚片", 2))], 50)
check("只剩 1 格空：不生產，先騰空間", a.kind in ("store", "stop") or a.detail.get("generate") is None, True)

ps = board(GEN, pc((4, 4), "魚桶", 4), pc((0, 0), "魚", 1))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 50)
check("兩個一樣的生產器不會被拿去合成", a.kind == "drag" and {a.at, a.to} == {(4, 3), (4, 4)}, False)

ps = board(GEN, pc((0, 0), "一枚家園幣", 1), pc((0, 1), "一枚家園幣", 1))
a = P.plan(ps, free_of(ps), set(), [], 50)
check("家園幣兩個 1 級合成", (a.kind, {a.at, a.to}), ("drag", {(0, 0), (0, 1)}))
ps = board(GEN, pc((0, 0), "一堆家園幣", 5))
a = P.plan(ps, free_of(ps), set(), [], 50)
check("家園幣到 5 級：點兩下收", (a.kind, a.at), ("use", (0, 0)))

ps = board(GEN, pc((0, 0), "終極體力瓶", 5), pc((0, 1), "魚", 1))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 120)
check("體力還有 120：終極體力瓶先留著", a.kind == "use", False)
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 10)
check("體力剩 10：用終極體力瓶", (a.kind, a.at), ("use", (0, 0)))

ps = board(GEN, pc((0, 0), "魚", 1))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 0)
check("體力 0：停下來（之後通知）", (a.kind, a.detail.get("energy")), ("stop", True))

cheap = order(30, ("生魚片", 2), x=100)       # 有一條魚，還要 1 點體力 → CP 30
dear = order(40, ("魚餅", 3), x=300)          # 還要 3 點 → CP 13
ps = board(GEN, pc((0, 0), "魚", 1))
a = P.plan(ps, free_of(ps), set(), [dear, cheap], 50)
check("照 CP 值先做划算的單", a.order is cheap, True)

ps = board(GEN, pc((0, 0), "魚", 1), pc((0, 1), "魚", 1))
a = P.plan(ps, free_of(ps), set(), [order(40, ("魚", 1)), order(30, ("生魚片", 2))], 50)
check("一條魚分給要魚的單，另一張單不能再拿它合：改去生產",
      (a.kind, a.detail.get("generate")), ("tap", True))

ps = board(GEN, pc((0, 0), "生魚片", 2, web=True), pc((0, 1), "魚", 1))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 50)
check("蜘蛛網底下的生魚片不算現貨（不能交）：繼續做", (a.kind, a.detail.get("generate")), ("tap", True))

ps = board(GEN, pc((0, 0), "生魚片", 2), pc((0, 1), "魚", 1), pc((0, 2), "魚", 1))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2), ("生魚片", 2))], 50)
check("要兩個生魚片、有一個：再合一個", (a.kind, {a.at, a.to}), ("drag", {(0, 1), (0, 2)}))

ps = board(GEN, pc((0, 0), "寶箱", 1))
a = P.plan(ps, free_of(ps), set(), [], 50)
check("寶箱：有空間就點（不花體力）", (a.kind, a.at), ("use", (0, 0)))

# 棋盤滿：先放倉庫、倉庫滿了合別單要的、都不行就停下來問
names = [n for ch, (kind, ns) in wd.CHAINS.items() if kind == "item" and ch != "魚"
         for n in ns.split()]
full = {GEN.rc: GEN}
for rc, n in zip([rc for rc in ALL if rc != GEN.rc and rc[0] < 8], names):
    full[rc] = pc(rc, n, wd.lookup(n).level)
wood = {(8, c) for c in range(7)}
a = P.plan(full, [], wood, [order(30, ("生魚片", 2))], 50)
check("棋盤滿了：先把用不到的放倉庫", a.kind, "store")
a = P.plan(full, [], wood, [order(30, ("生魚片", 2))], 50, warehouse_full=True)
check("倉庫也滿、沒東西可合：停下來問要丟什麼",
      (a.kind, a.detail.get("need_discard")), ("stop", True))


# ====================================================================== 三、假遊戲
print("\n── 假遊戲跑 main() ──")

SIGS = {}


def sigvec(name, lv):
    i = SIGS.setdefault((wd.norm(name), lv), len(SIGS))
    v = np.zeros(200, np.float32)
    v[i] = 5.0
    return v


class FakeTime:
    def __init__(self):
        self.t = 1_000_000.0

    def time(self):
        return self.t

    def sleep(self, s):
        self.t += max(s, 0.01)


class FakeGame:
    """照遊戲規則動的假棋盤。座標都用真的 Grid 換算，判讀用真的 read_orders／read_popup／read_info。"""

    def __init__(self, pieces, orders, energy=10, webs=(), selected=None, free_energy=False,
                 drag_ok=True, warehouse_cap=0, later_orders=(), halt=False):
        self.g = W.Grid(112.0, 234.0, 69.0, 69.0)
        self.img = np.zeros((1000, 720, 3), np.uint8)
        self.board = dict(pieces)
        self.webs = set(webs)
        self.wood = {(8, c) for c in range(7)}
        self.selected = selected
        self.energy = energy
        self.orders = [list(o) for o in orders]
        self.later = [list(o) for o in later_orders]
        self.popup = None
        self.toast = False
        self.free_energy = free_energy
        self.drag_ok = drag_ok
        self.warehouse, self.warehouse_cap = [], warehouse_cap
        self.halt = halt
        self.close_at = W.POPUP_CLOSE   # 遊戲裡 ✕ 真正的位置（測試會故意改掉程式以為的位置）
        self.dead_cells = set()     # 點了沒反應的格子
        self.empty_keeps_sel = False
        self.dead_done = False      # True：按「完成」沒反應  # True：點空格不會取消選取（實機還沒確認是哪一種）
        self.hide_sel = False       # True：整張畫面上看不到選取框（換台 Mac 偵測失敗）
        self.dead_taps = False      # True：點棋子沒反應（像點到蜘蛛網），選取不會變
        self.events, self.bad = [], []
        self.drags = self.taps = 0
        self.notes = []

    # ---- 畫面
    def order_pos(self, i):
        return self.g.at(2.0 + 2.6 * i, -1.5)

    def done(self, o):
        have = [v for rc, v in self.board.items() if rc not in self.webs]
        return all(have.count(need) >= o[1].count(need) for need in o[1])

    def items(self):
        g, out = self.g, []
        if self.halt:
            out.append(("您的帳號已在其他設備登入", 360, 500, 1.0))
        out.append((str(self.energy), *g.at(0.6, -3.0), 1.0))
        for i, o in enumerate(self.orders):
            x, y = self.order_pos(i)
            out.append((f"+{o[0]}", x, y, 1.0))
            if self.done(o):
                out.append(("完成", int(x - 0.9 * g.cw), g.at(0, -1.0)[1], 1.0))
        if self.popup == "energy":
            out.append(("體力不足", *g.at(3.5, 2.0), 1.0))
            out.append(("500", *g.at(3.5, 6.0), 1.0))
            if self.free_energy:
                out.append(("免費領取", *g.at(3.5, 5.0), 1.0))
        elif self.popup:
            title, lv = self.popup
            out += [(title, *g.at(3.5, -1.38), 1.0), (f"等級{lv}", *g.at(3.5, -0.5), 1.0),
                    ("產自", *g.at(3.5, 3.0), 1.0)]
        if self.toast:
            out.append(("棋盤已滿", *g.at(3.5, 1.7), 1.0))
            self.toast = False
        out += self.info_items()
        out.append(("倉庫", *g.at(*W.WAREHOUSE_AT), 1.0))
        return out

    def info_items(self):
        p = self.board.get(self.selected)
        if p:
            return [(f"{p[0]}（等級{p[1]}）", *self.g.at(2.0, 9.6), 1.0)]
        return [("點擊棋子以在此處閱讀其詳細資訊", *self.g.at(3.0, 9.9), 1.0)]

    def ocr(self, img):
        if img.shape[0] < 900:                  # 資訊列的裁切
            xa, ya, _, _ = self.g.box(*W.INFO_BAR)
            return [(t, x - xa, y - ya, c) for t, x, y, c in self.info_items()]
        return self.items()

    def find_grid(self, img, items=None):
        return None if self.popup else self.g

    def read_cells(self, img, grid):
        out = []
        for r in range(W.ROWS):
            for c in range(W.COLS):
                rc = (r, c)
                if rc in self.wood:
                    out.append(W.Cell(r, c, "wood"))
                elif rc in self.board:
                    n, lv = self.board[rc]
                    k = wd.lookup(n, lv)
                    out.append(W.Cell(r, c, "web" if rc in self.webs else "piece",
                                      gen=bool(k and k.kind == "gen"),
                                      sel=rc == self.selected and not self.hide_sel,
                                      sig=sigvec(n, lv)))
                else:
                    out.append(W.Cell(r, c, "empty"))
        return out

    # ---- 操作
    def near(self, x, y, u, v, r=0.45):
        px, py = self.g.at(u, v)
        return abs(x - px) < r * self.g.cw and abs(y - py) < r * self.g.cw

    def click(self, win, x, y, scale=1.0):
        self.taps += 1
        g = self.g
        if self.near(x, y, *W.HOME_AT) or (self.near(x, y, 3.5, 6.0) and self.popup == "energy"):
            self.bad.append(("點到不該點的", x, y))
            return
        xa, ya, xb, yb = g.box(*W.DELETE_BTN)
        if xa <= x <= xb and ya <= y <= yb:
            self.bad.append(("點到刪除鈕", x, y))
            return
        if self.popup == "energy":
            if self.free_energy and self.near(x, y, 3.5, 5.0):
                self.energy += 100
                self.free_energy = False
                self.popup = None
                self.events.append("free")
            return
        if self.popup:
            if self.near(x, y, *self.close_at):
                self.popup = None
            return
        for i, o in enumerate(self.orders):
            ox, oy = self.order_pos(i)
            if self.done(o) and abs(x - (ox - 0.9 * g.cw)) < 0.5 * g.cw \
                    and abs(y - g.at(0, -1.0)[1]) < 0.3 * g.cw:
                if self.dead_done:
                    return
                for need in o[1]:
                    rc = next(rc for rc, v in self.board.items() if v == need and rc not in self.webs)
                    del self.board[rc]
                self.orders.pop(i)
                if self.later:
                    self.orders.append(self.later.pop(0))
                self.events.append(f"deliver+{o[0]}")
                return
            b = ox + 0.3 * g.cw
            a = b - 2.25 * g.cw
            if a <= x <= b and oy + 0.1 * g.cw <= y <= oy + 0.8 * g.cw:
                f = (x - a) / (b - a)
                n = len(o[1])
                hit = (0 if 0.2 < f < 0.8 else None) if n == 1 else \
                    (0 if f < 0.47 else 1 if f > 0.52 else None)
                if hit is not None:
                    self.popup = o[1][hit]
                return
        rc = g.to_cell(x, y)
        if self.dead_taps or rc in self.dead_cells:
            return
        if rc is None or rc not in self.board:
            if not self.empty_keeps_sel:
                self.selected = rc
            return
        n, lv = self.board[rc]
        k = wd.lookup(n, lv)
        if rc != self.selected:
            self.selected = rc
            return
        if k.kind == "gen":
            if self.energy <= 0:
                self.popup = "energy"
                return
            spot = self.nearest_empty(rc)
            if spot is None:
                self.toast = True
                return
            chain = wd.PRODUCES[k.chain][0][0]
            self.board[spot] = (wd.chain_names(chain)[0], 1)
            self.energy -= 1
            self.events.append("produce")
        elif k.kind == "use":
            del self.board[rc]
            self.selected = None
            self.events.append(f"use {n}")
        elif k.kind == "box":
            spot = self.nearest_empty(rc)
            if spot:
                self.board[spot] = ("一枚家園幣", 1)
                self.events.append("box")

    def nearest_empty(self, rc):
        free = [(abs(r - rc[0]) + abs(c - rc[1]), (r, c)) for r in range(W.ROWS)
                for c in range(W.COLS) if (r, c) not in self.board and (r, c) not in self.wood]
        return min(free)[1] if free else None

    def drag(self, win, p0, p1, scale=1.0, **kw):
        self.drags += 1
        a, b = self.g.to_cell(*p0), self.g.to_cell(*p1)
        if a is None or a not in self.board or a in self.webs or not self.drag_ok:
            return
        if b is None:
            if self.near(*p1, W.WAREHOUSE_AT[0], W.WAREHOUSE_AT[1] - 0.45, r=0.6) \
                    and len(self.warehouse) < self.warehouse_cap:
                self.warehouse.append(self.board.pop(a))
                self.events.append("store")
            return
        if b in self.wood:
            return
        self.selected = b
        if b not in self.board:
            self.board[b] = self.board.pop(a)
            return
        (na, la), (nb, lb) = self.board[a], self.board[b]
        k = wd.lookup(na, la)
        if (na, la) == (nb, lb) and k.kind != "gen" and not k.is_max:
            self.board[b] = (wd.chain_names(k.chain)[la], la + 1)
            del self.board[a]
            self.webs.discard(b)
            self.events.append(f"merge {wd.chain_names(k.chain)[la]}")
        elif b not in self.webs:
            self.board[a], self.board[b] = self.board[b], self.board[a]


class FakeKeys:
    ok = False

    def get(self):
        return None

    def restore(self):
        pass


def run(game, *argv):
    """用假遊戲跑真正的 main()。回傳 run.log 內容。"""
    tmp = tempfile.mkdtemp()
    saved = {}

    def patch(mod, name, val):
        saved[(mod, name)] = getattr(mod, name)
        setattr(mod, name, val)

    try:
        patch(B, "OUT", tmp)
        patch(B, "STOP_FILE", os.path.join(tmp, "STOP"))
        patch(B, "PAUSE_FILE", os.path.join(tmp, "PAUSE"))
        patch(B, "NTFY_FILE", os.path.join(tmp, "none.txt"))
        patch(B, "time", FakeTime())
        patch(B, "grab", lambda win: game.img)
        patch(B, "img_scale", lambda win, img: 1.0)
        patch(B, "ocr", game.ocr)
        patch(B, "click_bg", game.click)
        patch(B, "drag", game.drag)
        patch(B, "covered_by", lambda *a, **k: None)
        patch(B, "user_idle", lambda: 99.0)
        patch(B, "pick_window", lambda hint: {"x": 0, "y": 0, "w": 720, "h": 1000, "pid": 1})
        patch(B, "mac_notify", lambda t, m: game.notes.append((t, m)))
        patch(B, "keep_awake", lambda: None)
        patch(B, "Keys", FakeKeys)
        patch(W, "find_grid", game.find_grid)
        patch(W, "read_cells", game.read_cells)
        patch(W, "is_selected", lambda img, grid, rc: game.selected == rc and not game.dead_taps)
        os.environ.pop("WATERBOT_NTFY", None)
        B.running = True
        B.main(list(argv))
        with open(os.path.join(tmp, "run.log"), encoding="utf-8") as f:
            return f.read()
    finally:
        for (mod, name), val in saved.items():
            setattr(mod, name, val)
        shutil.rmtree(tmp, ignore_errors=True)


def reason(log):
    return [ln.split("結束：", 1)[1] for ln in log.splitlines() if "結束：" in ln][-1]


# A. 正常流程：解鎖 → 交單 → 生產合成 → 交單 → 體力用完通知、回滿再通知
start = {(0, 0): ("魚", 1), (0, 1): ("魚", 1), (1, 0): ("魚", 1), (4, 3): ("魚桶", 4),
         (2, 2): ("粗紙", 1)}
game = FakeGame(start, [(30, [("生魚片", 2)]), (20, [("魚餅", 3)])], energy=6,
                webs={(1, 0)}, selected=(4, 3), later_orders=[(50, [("魚丸", 4)])])
log = run(game)
check("A：交了兩張單", [e for e in game.events if e.startswith("deliver")], ["deliver+30", "deliver+20"])
check("A：一開始選著魚桶，認棋子時沒有誤點生產（第一次生產在第一次交單之後）",
      game.events.index("produce") > game.events.index("deliver+30"), True)
check("A：第一個動作是解鎖蜘蛛網", game.events[0], "merge 生魚片")
check("A：體力 6 點全部用在生產", (game.energy, game.events.count("produce")), (0, 6))
check("A：體力用完停下來", reason(log), "體力用完")
check("A：通知「用完」和「回滿」", [t for t, _ in game.notes], ["工坊體力用完", "工坊體力回滿了"])
check("A：沒點到刪除、家園、鑽石", game.bad, [])
check("A：沒拖到別的地方去（每次拖曳都有合成）",
      game.drags, sum(e.startswith("merge") for e in game.events))

# B. 乾跑：會點來認東西，但棋盤不變
game = FakeGame(start, [(30, [("生魚片", 2)])], energy=6, webs={(1, 0)}, selected=(4, 3))
before = dict(game.board)
log = run(game, "--dry-run")
check("B 乾跑：棋盤沒動、沒生產、沒拖", (game.board == before, game.energy, game.drags), (True, 6, 0))
check("B 乾跑：說出下一步要解鎖", "下一步會：解鎖" in log, True)
check("B 乾跑：讀到訂單要生魚片", "訂單 +30: 生魚片(2)" in log, True)

# C. 棋盤滿、倉庫也滿、沒東西能合：停下來問，什麼都不丟
full = {(4, 3): ("魚桶", 4)}
for rc, n in zip([rc for rc in ALL if rc != (4, 3) and rc[0] < 8], names):
    full[rc] = (n, wd.lookup(n).level)
game = FakeGame(full, [(30, [("生魚片", 2)])], energy=50, warehouse_cap=0)
log = run(game)
check("C：停下來等她決定要丟什麼", "丟" in reason(log), True)
check("C：通知了", any("丟" in m for _, m in game.notes), True)
check("C：棋子一個都沒少、沒生產", (len(game.board), game.energy), (len(full), 50))
check("C：沒點到刪除", game.bad, [])

# D. 拖曳一直沒反應：試兩次（第二次慢慢拖）就停下來通知
game = FakeGame({(0, 0): ("魚", 1), (0, 1): ("魚", 1), (4, 3): ("魚桶", 4)},
                [(30, [("生魚片", 2)])], energy=10, drag_ok=False)
log = run(game)
check("D：拖兩次就停", game.drags, 2)
check("D：停下來的原因是拖曳失敗", "拖曳" in reason(log), True)
check("D：有通知", any("拖曳" in m for _, m in game.notes), True)

# E. 帳號在別的地方登入：馬上停，不點任何東西
game = FakeGame(start, [(30, [("生魚片", 2)])], halt=True)
log = run(game)
check("E：帳號被擠掉就停、一下都沒點", (reason(log), game.taps), ("帳號在別處登入，不搶", 0))

# F. 體力 0 但有免費體力可以領：領了繼續生產，不點鑽石
game = FakeGame({(0, 0): ("魚", 1), (4, 3): ("魚桶", 4)}, [(30, [("魚丸", 4)])],
                energy=0, free_energy=True)
log = run(game, "--max-actions", "6")
check("F：領了免費體力", "free" in game.events, True)
check("F：領完有繼續生產", game.events.count("produce") > 0, True)
check("F：沒點到鑽石", game.bad, [])

# G. 不生產模式：只合成、交單，沒事做就收工
game = FakeGame({(0, 0): ("魚", 1), (0, 1): ("魚", 1), (4, 3): ("魚桶", 4)},
                [(30, [("生魚片", 2)]), (20, [("魚餅", 3)])], energy=10, selected=(4, 3))
log = run(game, "--no-generate")
check("G：交了生魚片那張", "deliver+30" in game.events, True)
check("G：一點體力都沒花", game.energy, 10)

# H. 點棋子沒反應（下方還顯示上一個選的東西）：不能把上一個的名字當成這一格的
game = FakeGame({(0, 0): ("魚", 1), (0, 1): ("生魚片", 2), (4, 3): ("魚桶", 4)},
                [(30, [("魚餅", 3)])], energy=10, selected=(4, 3))
game.dead_taps = True
log = run(game, "--max-actions", "3")
check("H：點了沒反應的格子不會被認成魚桶", "= 魚桶" in log.replace("(4, 3) = 魚桶", ""), False)
check("H：沒有生產、沒有拖", (game.energy, game.drags), (10, 0))

# I. 讀訂單時跳出圖鑑，但 ✕ 的位置在這台 Mac 上不一樣、一直關不掉：試幾次就停下來通知
game = FakeGame({(0, 0): ("魚", 1), (4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])])
W_CLOSE = W.POPUP_CLOSE
W.POPUP_CLOSE = (3.0, 3.0)                    # 程式以為的 ✕ 位置點不到
log = run(game)
W.POPUP_CLOSE = W_CLOSE
check("I：彈窗關不掉就停", reason(log), "彈窗關不掉")
check("I：有通知", any("關不掉" in m for _, m in game.notes), True)

# J. 一開始就有彈窗蓋著（還不知道棋盤在哪）：不亂點，等一下就停下來通知
game = FakeGame({(0, 0): ("魚", 1), (4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])])
game.popup = ("生魚片", 2)
log = run(game)
check("J：一開始看不到棋盤就停、一下都沒點", (reason(log), game.taps), ("看不到工坊棋盤", 0))

# K. 開始時魚桶已經選著，而且整張畫面偵測不到選取框：認棋子時也不能誤生產
game = FakeGame({(0, 0): ("魚", 1), (0, 1): ("粗紙", 1), (4, 3): ("魚桶", 4)},
                [(30, [("生魚片", 2)])], energy=10, selected=(4, 3))
game.hide_sel = True
log = run(game, "--no-generate")
check("K：選取框看不到也沒有誤生產", (game.energy, "produce" in game.events), (10, False))
check("K：魚桶還是有認出來", "(4, 3) = 魚桶" in log, True)

# L. 同上，而且唯一的普通棋子在蜘蛛網下、點了沒反應，點空格也不會取消選取：
#    資訊列一直顯示魚桶，分不出是不是它被選著 → 不點魚桶（點下去可能就生產了），沒事做就收工
game = FakeGame({(0, 0): ("魚", 1), (4, 3): ("魚桶", 4)},
                [(30, [("生魚片", 2)])], energy=10, selected=(4, 3), webs={(0, 0)})
game.hide_sel = True
game.dead_cells = {(0, 0)}
game.empty_keeps_sel = True
log = run(game)
check("L：分不出選取狀態就不點生產器", (game.energy, "produce" in game.events), (10, False))
check("L：有寫原因", "先不點" in log, True)
check("L：沒有卡在無限迴圈（有收工）", "結束：" in log, True)

# M. 同 L，但點空格會取消選取：先點空格確定沒選東西，再認魚桶，之後才正常生產
game = FakeGame({(0, 0): ("魚", 1), (4, 3): ("魚桶", 4)},
                [(30, [("生魚片", 2)])], energy=10, selected=(4, 3), webs={(0, 0)})
game.hide_sel = True
game.dead_cells = {(0, 0)}
log = run(game, "--max-actions", "2")
check("M：先點空格取消選取", "點空格，取消選取" in log, True)
check("M：認出魚桶之後才生產", 0 <= log.find("(4, 3) = 魚桶") < log.find("點 魚桶 生產"), True)
check("M：每點一次生產只出一個", 10 - game.energy, game.events.count("produce"))

# N. 交單按了沒反應：不會一直按、也不會亂算交單數
game = FakeGame({(0, 0): ("生魚片", 2), (4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])])
game.dead_done = True
log = run(game)
check("N：按完成連續沒反應就停", "沒反應" in reason(log), True)
check("N：沒有算成交單", "交單×0" in log, True)

# O. 同一張單要兩個生魚片（圖鑑只會說要生魚片）：有一個卻不能交，就改成做兩個
game = FakeGame({(0, 0): ("魚", 1), (0, 1): ("魚", 1), (1, 0): ("魚", 1), (1, 1): ("魚", 1),
                 (4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2), ("生魚片", 2)])], energy=0)
log = run(game, "--no-generate")
check("O：發現要兩個", "應該是要兩個" in log, True)
check("O：做了兩個生魚片交出去", "deliver+30" in game.events, True)

print()
if fails:
    print(f"{len(fails)} 項失敗：")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("全部通過")

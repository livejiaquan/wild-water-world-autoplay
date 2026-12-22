"""家園工坊自動合成的測試。

一、真實畫面判讀：女友 2026-12-07 用手機錄的 4 段影片擷取 18 張（tests/fixtures/workshop）。
二、規劃規則：照她的玩法流程和問卷答案，一條一條測。
三、假遊戲：用一個照遊戲規則動的假棋盤跑真正的 workshop_bot.main()，
    看認棋子、讀訂單、合成、交單、體力用完、要丟東西、拖曳失敗、帳號被擠掉時怎麼做。

    ./waterbot/.venv/bin/python tests/test_workshop.py
"""
import csv
import io
import itertools
import os
import re
import shutil
import sys
import tempfile

import cv2
from collections import Counter
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "waterbot"))

import workshop as W            # noqa: E402
import workshop_bot as B        # noqa: E402
import workshop_data as wd      # noqa: E402
import workshop_plan as P       # noqa: E402
import workshop_report as R     # noqa: E402
import zipfile
import zlib                  # noqa: E402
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

# 她 12/16：空格上印著淡淡的底圖（人影、圓圈），以前被當成有東西。舊布合成成功了，
# 程式卻說原格「還不是空的」，連兩次就停機
for n, want in (("mac_watermark_produced", "o"), ("mac_watermark_merged", "·")):
    _wm = {c.rc: c.kind for c in W.read_cells(load(n)[0], grid_of(n))}
    check(f"{n}：有底圖的空格 (0,3)(0,5)(3,6) 是空格",
          [_wm[rc] for rc in ((0, 3), (0, 5), (3, 6))], ["empty"] * 3)
    check(f"{n}：(5,0) {'剛生出舊布，有東西' if want == 'o' else '合成拖走了，是空的'}",
          B.KIND_MARK[_wm[(5, 0)]], want)
# 她 12/16：米色的舊布被選起來時，選取框的白角被算成蛛絲，當成蜘蛛網（「解鎖」把舊布
# 拖到舊布上）。沒有現成的截圖，用她的畫面合成：把選取中 (3,0) 的選取角貼到 (5,0) 的舊布上
_img = load("mac_watermark_produced")[0].copy()
_g = grid_of("mac_watermark_produced")


def _box(rc):
    xa, ya, xb, yb = _g.rect(*rc, inset=0.0)
    return _img[ya:yb, xa:xb]


_src, _dst = _box((3, 0)).copy(), _box((5, 0))
_h, _w = min(_src.shape[0], _dst.shape[0]), min(_src.shape[1], _dst.shape[1])
_yy, _xx = np.mgrid[0:_h, 0:_w]
_hsv = cv2.cvtColor(_src[:_h, :_w], cv2.COLOR_BGR2HSV)
_corner = ((_yy < _h * .2) | (_yy > _h * .8) | (_xx < _w * .2) | (_xx > _w * .8)) & (
    ((_hsv[..., 0] >= 80) & (_hsv[..., 0] <= 100) & (_hsv[..., 1] > 60))
    | ((_hsv[..., 1] < 45) & (_hsv[..., 2] > 200)))
_dst[:_h, :_w][_corner] = _src[:_h, :_w][_corner]
_c = {c.rc: c for c in W.read_cells(_img, _g)}[(5, 0)]
check("選取中的舊布不是蜘蛛網", (_c.kind, _c.sel), ("piece", True))
check("舊布沒選取時也不是", {c.rc: c.kind for c in W.read_cells(
    load("mac_watermark_produced")[0], _g)}[(5, 0)], "piece")

check("mac_filter_sel_a：藍色家園幣不會被當成空格",
      {c.rc: c.kind for c in W.read_cells(load("mac_filter_sel_a")[0],
                                          grid_of("mac_filter_sel_a"))}[(5, 0)], "piece")
check("board_busy：訂單列捲走了，看不到獎勵區", W.reward_badge(*load("board_busy")[:1], grid_of("board_busy")), False)
# 她 12/8 20:28 那次：沒有獎勵箱，最左邊是海鮮披薩的訂單和紅頭髮的客人。
# 舊判斷只算紅色有多少，把披薩當成獎勵箱的紅點，點了三次沒反應就收工
check("mac_pizza_order：披薩和紅頭髮不是獎勵箱的紅點",
      W.reward_badge(load("mac_pizza_order")[0], grid_of("mac_pizza_order")), False)
check("有獎勵箱的 8 張都還認得", [W.reward_badge(load(n)[0], grid_of(n)) for n in
      ("after_deliver", "after_produce", "fish_selected", "gen_selected", "idle", "merged_l2",
       "order_done", "reward_box")], [True] * 8)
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
# 她的 Mac：海水過濾器左下皇冠、右下閃電蓋住選取框兩個角，只看得到 2 個角也要算選取；
# 別格被選取時，旁邊沾到 2 個角的不能算
for n in ("mac_filter_sel_a", "mac_filter_sel_b"):
    img, items = load(n)
    g = W.find_grid(img, items)
    check(f"{n}：海水過濾器 2 個角也算選取", (W.is_selected(img, g, (5, 5)),
          [c.rc for c in W.read_cells(img, g) if c.sel]), (True, [(5, 5)]))
for n, rc, nb in (("fish_selected", (5, 3), (5, 4)), ("gen_selected", (6, 2), (6, 3)),
                  ("piggy_selected", (4, 1), (4, 2))):
    img, items = load(n)
    g = W.find_grid(img, items)
    check(f"{n}：隔壁沾到 2 個角的不算選取", (W.is_selected(img, g, rc), W.is_selected(img, g, nb)),
          (True, False))
check("舊布 = 布鏈 1 級", (wd.lookup("舊布", 1).chain, wd.lookup("舊布", 1).level), ("布", 1))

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

# 訂單列裁下來放大再讀：整張讀時 +32 會漏掉或讀成 +322
ORDERS_TRUE = {"after_deliver": [32, 38], "after_produce": [32, 38], "fish_selected": [32, 38],
               "gen_selected": [32, 38], "idle": [32, 38], "merged_l2": [32, 38],
               "reward_box": [32, 38], "board_busy": [38, 18, 34],
               "board_full_toast": [38, 18, 34], "cloth_l3": [38, 18, 34],
               "chest_selected": [32, 38, 12], "piggy_selected": [32, 38, 12],
               "order_done": [18, 32]}
crop_items = {}
for n in BOARDS:
    img, items = load(n)
    crop_items[n] = W.with_crop_ocr(img, items, grid_of(n), ocr)
got = [n for n in BOARDS
       if [o.reward for o in W.read_orders(load(n)[0], crop_items[n], grid_of(n))] == ORDERS_TRUE[n]]
check("訂單獎勵 13 張全部讀對（裁切放大後）", len(got), 13)

# 位置自檢：13 張正確的位置都通過；故意錯一格、兩格的都擋下來
passed = [n for n in BOARDS
          if all(c.ok for c in W.check_geometry(load(n)[0], crop_items[n], grid_of(n)))]
check("位置自檢：正確位置 13 張都通過", len(passed), 13)
caught = 0
shifts = [(1, 0), (-1, 0), (0, 1), (0, -1), (0, 2), (0, -2)]
for n in BOARDS:
    img, items = load(n)
    g = grid_of(n)
    for du, dv in shifts:
        bad = W.Grid(g.x0 + du * g.cw, g.y0 + dv * g.ch, g.cw, g.ch)
        chk = W.check_geometry(img, W.with_crop_ocr(img, items, bad, ocr), bad)
        caught += not all(c.ok for c in chk)
check(f"位置自檢：錯一格、兩格的 {len(BOARDS) * len(shifts)} 種都擋下來", caught,
      len(BOARDS) * len(shifts))
img, items = load("idle")
g = grid_of("idle")
edge = items + [("+40", 5, g.at(0, -1.5)[1], 1.0)]     # 被視窗左邊切掉一半的訂單
check("標註圖：托盤被切掉的訂單不會讓程式當掉", B.annotate(img, edge, g).shape, img.shape)

# 絕對不點的地方
g = grid_of("idle")
zone = {
    "刪除鈕": B.forbidden(g, *g.at(5.9, 9.75)),
    "家園鈕": B.forbidden(g, *g.at(*W.HOME_AT)),
    "鑽石列": B.forbidden(g, *g.at(5.0, -3.0)),
    "資訊列中間": B.forbidden(g, *g.at(3.0, 9.8)),
    "棋盤左邊外面": B.forbidden(g, *g.at(-1.0, 4.0)),
    "倉庫（不是放倉庫）": B.forbidden(g, *g.at(0.08, 9.98)),
}
check("刪除、家園、鑽石列、資訊列、棋盤外、倉庫（非放倉庫）都不能點",
      all(zone.values()), True)
ok_pts = [g.center(0, 0), g.center(8, 6), g.at(*W.POPUP_CLOSE), g.at(*W.REWARD_BOX_AT),
          g.at(2.0, -0.7), g.at(6.8, -1.0)]
check("棋盤、訂單、彈窗 ✕、獎勵區都可以點",
      [B.forbidden(g, *p) for p in ok_pts], [None] * len(ok_pts))
check("放倉庫的時候倉庫可以拖", B.forbidden(g, *g.at(0.08, 9.98), allow_store=True), None)
v0 = W.Grid(112.0, 234.0, 69.0, 70.0)
check("棋盤位置比對：差幾像素算同一個", B.same_grid(W.Grid(114.0, 236.0, 69.2, 70.1), v0), True)
check("棋盤位置比對：格子變高（左上角、格寬都一樣）也抓得到",
      B.same_grid(W.Grid(112.0, 234.0, 69.0, 78.0), v0), False)


class _Log:
    def line(self, *a, **k):
        pass

    say = line


_bot = B.Bot({"wid": 1, "x": 0, "y": 0, "w": 720, "h": 1000}, _Log())
_bot.grid, _bot.prev_sel = W.Grid(112.0, 234.0, 69.0, 69.0), (0, 0)
_rc = W.read_cells
W.read_cells = lambda img, grid: [W.Cell(2, 2, "piece", sel=True)]
for _ in range(3):
    _bot.where_selected(None, (5, 5), tapped=False)
W.read_cells = _rc
check("沒有點、只是讀，選取框在別格不算點錯格", (_bot.mismatch, _bot.selected), (0, (2, 2)))

# 回報：照種類分資料夾、限制張數、打包成 zip
rtmp = tempfile.mkdtemp()
logp = os.path.join(rtmp, "run.log")
with open(logp, "w", encoding="utf-8") as f:
    f.write("上一次執行的紀錄\n")
t = [0.0]
rep_ = R.Report(rtmp, logp, clock=lambda: t[0])
with open(logp, "a", encoding="utf-8") as f:
    f.write("這次：點 (1,2) 沒反應\n")
blank = np.zeros((40, 30, 3), np.uint8)
saved = []
for i in range(14):
    t[0] = i * 10.0
    saved.append(rep_.add("drag_fail", blank, [("倉庫", 3, 30, 1.0)], note=f"第 {i} 次"))
t[0] = 140.5
check("同一種太密（隔不到 5 秒）就不存", rep_.add("drag_fail", blank), None)
check("同一種最多存 10 張", sum(1 for p in saved if p), R.PER_KIND)
check("前 3 張存 PNG、之後存 JPEG", [os.path.splitext(p)[1] for p in saved[2:4]], [".png", ".jpg"])
rep_.add("mismatch", blank, note="點 (0,2) 選到 (0,3)")
zpath = rep_.finish("測試", {"合成": 3})
check("有問題：回傳紀錄資料夾裡那份（不放桌面）", os.path.dirname(zpath), os.path.join(rtmp, "紀錄"))
with zipfile.ZipFile(zpath) as z:
    names = z.namelist()
    summary = z.read([n for n in names if n.endswith("摘要.txt")][0]).decode("utf-8")
    runlog = z.read([n for n in names if n.endswith("/run.log")][0]).decode("utf-8")
check("zip 照種類分資料夾", sorted({n.split("/")[1] for n in names if n.count("/") == 2}),
      ["4_點的位置對不上", "5_拖了沒合成"])
check("每張截圖都附說明檔", sum(n.endswith(".txt") for n in names if "_拖了沒合成/" in n), 10)
check("摘要寫了停下來的原因和每種幾張", ("測試" in summary, "5_拖了沒合成：10 張" in summary),
      (True, True))
check("附上的 run.log 只有這次的", ("這次" in runlog, "上一次" in runlog), (True, False))
_r = R.Report(rtmp, logp)
_r.frame(np.zeros((1600, 1100, 3), np.uint8), "點 魚桶 生產")
check("沒出問題又不是自檢：不回傳（收工訊息不提回報）", _r.finish("正常結束", {}), None)
with zipfile.ZipFile(_r.kept) as z:
    _names = z.namelist()
    _idx = z.read([n for n in _names if n.endswith("畫面紀錄.txt")][0]).decode("utf-8")
check("沒出問題也留一份在紀錄資料夾，有每一步的畫面和說明",
      (any("/畫面/0001_" in n for n in _names), "點 魚桶 生產" in _idx), (True, True))
_im = cv2.imdecode(np.frombuffer(zipfile.ZipFile(_r.kept).read(
    [n for n in _names if "/畫面/" in n][0]), np.uint8), cv2.IMREAD_COLOR)
check("畫面縮小存（寬 640）", _im.shape[1], R.FRAME_W)
_made = [_r.kept]
for _ in range(R.KEEP + 2):
    _x = R.Report(rtmp, logp)
    _x.finish("正常結束", {})
    _made.append(_x.kept)
_kept = sorted(os.listdir(os.path.join(rtmp, "紀錄")))
check("紀錄資料夾只留最近 30 次", len(_kept), R.KEEP)
check("留下來的是最新的那 30 次", _kept, sorted(os.path.basename(m) for m in _made[-R.KEEP:]))
check("回報底下的工作資料夾只留 3 個（內容 zip 裡都有）",
      len(os.listdir(os.path.join(rtmp, "回報"))), R.WORK_KEEP)
shutil.rmtree(rtmp, ignore_errors=True)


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

# 體力快滿：先生產，不要一直開箱子、合家園幣（她第一次試跑體力整場停在 200）
ps = board(GEN, pc((0, 0), "一枚家園幣", 1), pc((0, 1), "一枚家園幣", 1), pc((0, 2), "存錢筒", 1))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 200)
check("體力 200：先生產", (a.kind, a.detail.get("generate")), ("tap", True))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 120)
check("體力 120：免費的家園幣先合", (a.kind, a.at in ((0, 0), (0, 1))), ("drag", True))
check("合成結果：同鏈升一級", B.merged(pc((0, 0), "大量家園幣", 3), pc((0, 1), "大量家園幣", 3)),
      ("一疊家園幣", 4))
check("合成結果：不一樣或最高級就不知道",
      (B.merged(pc((0, 0), "大量家園幣", 3), pc((0, 1), "一疊家園幣", 4)),
       B.merged(pc((0, 0), "一堆家園幣", 5), pc((0, 1), "一堆家園幣", 5))), (None, None))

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

# 排訂單順序（schedule）：同樣的體力換最多家園幣
wd.OBSERVED.clear()
DRY = pc((4, 3), "鹹魚風乾機", 5)        # 5 級：魚（主）和魚皮（副）一起掉
ps = board(DRY)
skin, fish = order(38, ("魚蛋白", 6)), order(34, ("香煎魚排", 7))
ranked, _, _ = P.schedule([fish, skin], P.items_of(ps), [DRY])
cost = {o.reward: c for _, c, o in ranked}
# 分開算：魚 64÷0.7 = 91、魚皮 32÷0.3 = 107，加起來 198。一起算：點 91 下做完香煎魚排時
# 已經順便掉了 27 個魚皮，魚蛋白只要再點 15 下，總共 106
check("同一台生產器的主、副產物一起算：先做香煎魚排，魚蛋白只要再補一點",
      ([o.reward for _, _, o in ranked], round(cost[34]), round(cost[38])), ([34, 38], 91, 15))

ps = board(DRY, pc((0, 0), "烤魚丸", 5))
a5, a6 = order(10, ("烤魚丸", 5)), order(40, ("烤魚", 6))
ranked, alloc, _ = P.schedule([a6, a5], P.items_of(ps), [DRY])
check("棋盤上的東西只算給一張單（兩張合計還要 32 個魚，不是 16 個）",
      round(sum(c for _, c, _ in ranked)), round(32 / 0.7))

for _ in range(40):                       # 實際看到 40 次裡 36 次掉魚、4 次掉魚皮
    wd.observe("魚鉤", "魚皮" if _ % 10 == 0 else "魚", 1)
check("掉落機率照實際看到的修正（魚皮從猜的 0.3 降到接近 0.1）",
      0.1 < wd.rate("魚鉤", 5, "魚皮") < 0.15, True)
ranked, _, _ = P.schedule([fish, skin], P.items_of(board(DRY)), [DRY])
check("魚皮很少掉的話，改成先做香煎魚排", [o.reward for _, _, o in ranked], [34, 38])
wd.OBSERVED.clear()

ps = board(GEN, pc((0, 0), "怪東西", 1), pc((0, 1), "怪東西", 1), pc((0, 2), "怪東西", 2))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 50)
check("表上沒有、但名字等級一樣的兩個：合起來", (a.kind, {a.at, a.to}), ("drag", {(0, 0), (0, 1)}))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 50, nomerge={("怪東西", 1)})
check("試過合不起來的就不再拖", a.kind == "drag", False)

ps = board(GEN, pc((0, 0), "粗紙", 1), pc((0, 1), "粗紙", 1), pc((1, 0), "禮品盒", 4),
           pc((1, 1), "禮品盒", 4))
a = P.plan(ps, free_of(ps), set(), [order(30, ("生魚片", 2))], 50)
check("沒有訂單要的鏈：低等級一樣的隨手合，4 級以上先不動",
      (a.kind, {a.at, a.to}), ("drag", {(0, 0), (0, 1)}))
ps = board(GEN, pc((0, 0), "魚", 1), pc((0, 1), "魚", 1))
a = P.plan(ps, free_of(ps), set(), [order(30, ("魚", 1), ("魚", 1))], 50)
check("訂單剛好要這一級的不會被隨手合掉", a.kind == "drag", False)

# 水類訂單：水要靠海水過濾器生，它會用完，要用簡易打撈網生玻璃再合一台
NET = pc((6, 4), "簡易打撈網", 5)
water = order(26, ("海藻水", 5))            # 16 個水
ps = board(NET)
ranked, _, _ = P.schedule([water], P.items_of(ps), [NET])
a = P.plan(ps, free_of(ps), set(), [water], 100)
check("沒有海水過濾器：體力算進「先合兩台」（16 水 + 2×16 玻璃），先點打撈網生玻璃",
      (round(ranked[0][1]), a.kind, a.at, a.detail.get("generate")), (48, "tap", (6, 4), True))
ps = board(NET, pc((0, 0), "海水提取器", 4), pc((0, 1), "海水提取器", 4))
a = P.plan(ps, free_of(ps), set(), [water], 100)
check("兩個海水提取器：合成海水過濾器", (a.kind, {a.at, a.to}), ("drag", {(0, 0), (0, 1)}))
FIL = pc((0, 0), "海水過濾器", 5)
ps = board(NET, FIL)
ranked, _, _ = P.schedule([water], P.items_of(ps), [NET, FIL])
a = P.plan(ps, free_of(ps), set(), [water], 100)
check("有一台海水過濾器：直接點它，體力只算不夠的那一台（16 水 + 1×16 玻璃）",
      (round(ranked[0][1]), a.kind, a.at), (32, "tap", (0, 0)))
ps = board(NET, FIL, pc((1, 0), "海水過濾器", 5))
a = P.plan(ps, free_of(ps), set(), [order(26, ("淡水", 2))], 100)
check("兩台海水過濾器不會被拿去合成（它是生產器）", (a.kind, a.at in {(0, 0), (1, 0)}), ("tap", True))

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
        self.morph = []             # [(第幾下點擊之後, 格子, 變成什麼)]：遊戲原地把它換掉
        self.dead_after = []        # [(第幾下點擊之後, 格子)]：從那時候起這格點了沒反應
        self.events, self.bad = [], []
        self.drags = self.taps = 0
        self.notes = []
        # 換台 Mac 會遇到的狀況
        self.window = {"x": 0, "y": 0, "w": 720, "h": 1000, "pid": 1, "wid": 7,
                       "owner": "瘋狂水世界", "title": ""}
        self.gone = False           # True：視窗不見了（縮小、切到別的桌面）
        self.move_after = None      # 第幾次查視窗位置時，視窗被拖走
        self.win_calls = 0
        self.geom_fail = False      # True：棋盤位置自檢一直不過
        self.tap_shift = 0          # 點下去實際落在右邊幾格（座標換算錯了）
        self.covered = None         # 蓋在遊戲上面的視窗
        self.offscreen = False      # 要點的地方在螢幕外
        self.mouse_busy = 0         # 前幾次檢查時有人按著滑鼠
        self.packed = {}            # 收工時打包的 zip：檔名 -> 裡面的檔案
        self.packed_log = ""        # zip 裡附的 run.log
        self.no_window = False      # True：一開始就找不到遊戲視窗
        self.grab_fail = False      # True：截圖失敗（例如沒給螢幕錄影權限）
        self.shift_after = None     # 點了幾下之後，棋盤整個往右錯一格（版面變了）
        self.shift_seen = None      # 程式第一次看到錯位棋盤時，已經點了幾下
        self.cover_on_popup = False  # True：圖鑑一打開，遊戲就被別的視窗蓋住
        self.look_alike = {}        # (名字, 等級) -> 外觀看起來像哪一個（家園幣、體力瓶各級很像）
        self.appear = []            # [(點了幾下之後, 格子, (名字, 等級))]：之後才冒出來的棋子
        self.scroll = 0.0           # 訂單列往左捲了幾像素
        self.lose_after_swipe = 0   # 滑完訂單列後，接下來幾張畫面找不到棋盤（掃到一半被打斷）
        self.stale_reads = 0        # 選了新的格子後，資訊列前幾次讀到的還是上一個東西
        self.appear_selected = False  # 冒出來的棋子直接是選取狀態
        self.gen_output = None      # 生產器生出來的東西（預設照表；可以改成表上沒有的名字）
        self.sel_changes_look = False   # 選取中的棋子外觀會變（選取框蓋住一部分）
        self.filter_uses, self.filter_left = 0, {}   # 海水過濾器點幾下就消失（0 = 不會）
        self.real_max = None        # 遊戲裡家園幣、體力瓶真正的最高級（None = 跟表一樣）
        self.gift_after_free = False    # 領完免費體力會停在「恭喜獲得」，要點空白處才關
        self.buy_after_gift = False     # 關掉「恭喜獲得」後，「購買體力」視窗還開著（要按 ✕）
        self.stains = {}            # (r, c) -> 看起來像哪個棋子：空格底圖的污漬（點了沒反應）
        self.stain_taps = Counter()
        self.unknown_up = None      # 兩個表上沒有的東西拖在一起合成什麼；None = 合不起來（交換位置）
        self.stale, self.stale_piece = 0, None
        self.swipes = 0
        self.buy_free_label = False  # 「購買體力」視窗上有「免費」兩個字，但點了沒用
        self.edge_slop = 0.0        # 滑到最左邊停的位置會差幾格（0 = 每次都一樣）
        self.edge_n = 0
        self.lost_tray_taps = 0     # 接下來幾次點托盤上的東西，遊戲沒收到（不跳圖鑑）
        self.auto_merge = False     # 遊戲開了「自動合成棋子」：一樣的兩個一碰面就合掉
        self.auto_submit = False    # 遊戲開了「自動提交需求」：湊齊的單自己交掉
        self.lose_gen_taps = set()  # 第幾次點生產器（從 1 數）遊戲沒收到（點太快）
        self.gen_taps = 0

    # ---- 畫面
    def order_pos(self, i):
        x, y = self.g.at(2.1 + W.ORDER_PITCH * i, -1.5)
        return x - self.scroll, y

    def tray_sig(self, img, tray, py, u):
        """托盤的樣子：跟真的一樣，內容不同的單長得不一樣、內容一樣的長得一樣。
        （假遊戲的截圖是一張固定的圖，直接裁會每張托盤都一樣）"""
        px = tray[1] - 0.3 * u
        for i, o in enumerate(self.orders):
            if abs(self.order_pos(i)[0] - px) < 0.3 * u:
                rng = np.random.default_rng(zlib.crc32(repr(sorted(o[1])).encode()))
                return rng.random((8, 24)).astype(np.float32)
        return None

    def order_shown(self, i):
        """「+N」在畫面裡才讀得到（訂單列捲走的看不到）。"""
        x = self.order_pos(i)[0]
        return self.g.at(W.BAR_EDGE[0], 0)[0] <= x <= self.g.at(W.BAR_EDGE[1], 0)[0]

    def max_scroll(self):
        last = 2.1 + W.ORDER_PITCH * (len(self.orders) - 1)
        return max(0.0, (last - 6.8) * self.g.cw)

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
            if not self.order_shown(i):
                continue
            out.append((f"+{o[0]}", x, y, 1.0))
            if self.done(o):
                out.append(("完成", int(x - 0.9 * g.cw), g.at(0, -1.0)[1], 1.0))
        if self.popup == "energy":
            out.append(("體力不足", *g.at(3.5, 2.0), 1.0))
            out.append(("500", *g.at(3.5, 6.0), 1.0))
            if self.free_energy:
                out.append(("免費領取", *g.at(3.5, 5.0), 1.0))
        elif self.popup == "buy":
            return [("購買體力", *g.at(3.4, -0.12), 1.0), ("+100", *g.at(5.9, 2.4), 1.0),
                    ("09:19:24後重設", *g.at(5.4, 3.3), 1.0), ("100", *g.at(5.8, 5.2), 1.0),
                    ("$33.00", *g.at(5.9, 7.7), 1.0)] + \
                ([("免費", *g.at(1.5, 5.2), 1.0)] if self.buy_free_label else [])
        elif self.popup == "gift":
            return [("恭喜獲得", *g.at(3.5, -1.0), 1.0), ("體力", *g.at(3.5, 2.0), 1.0),
                    ("點擊空白區域關閉", *g.at(3.5, 9.9), 1.0)]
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
        if self.stale:                      # 資訊列還沒換：顯示上一個選的東西
            self.stale -= 1
            p = self.stale_piece
        else:
            p = self.board.get(self.selected)
        if p:
            out = [(f"{p[0]}（等級{p[1]}）", *self.g.at(2.0, 9.6), 1.0)]
            k = wd.lookup(*p)
            if k and k.kind == "use" and p[1] >= (self.real_max or k.max_level):
                out.append(("點擊收集。該棋子處於最高等", *self.g.at(2.5, 9.95), 1.0))
            return out
        return [("點擊棋子以在此處閱讀其詳細資訊", *self.g.at(3.0, 9.9), 1.0)]

    def ocr(self, img):
        if img.shape[0] < 900:                  # 資訊列的裁切
            xa, ya, _, _ = self.g.box(*W.INFO_BAR)
            return [(t, x - xa, y - ya, c) for t, x, y, c in self.info_items()]
        return self.items()

    def find_grid(self, img, items=None):
        if self.popup:
            return None
        if getattr(self, "lost", 0):
            self.lost -= 1
            return None
        if self.shift_after is not None and self.taps >= self.shift_after:
            if self.shift_seen is None:
                self.shift_seen = self.taps
            return W.Grid(self.g.x0 + self.g.cw, self.g.y0, self.g.cw, self.g.ch)
        return self.g

    def grab(self, win):
        if self.grab_fail:
            raise RuntimeError("截圖失敗：視窗可能被最小化，或沒給螢幕錄影權限")
        return self.img

    def crop_ocr(self, img, grid, box, fn, target_cw=90.0):
        return self.info_items() if box == W.INFO_BAR else []

    def check_geometry(self, img, items, grid):
        bad = self.geom_fail or grid != self.g
        return [W.Check("假的自檢", False, "錯", "對")] if bad else []

    def windows(self, owner_substr=None, min_size=200):
        self.win_calls += 1
        if self.move_after is not None and self.win_calls >= self.move_after:
            self.window["x"] = 50           # 視窗被拖走了（之後一直停在新位置）
        return [] if self.gone else [dict(self.window)]

    def mouse(self):
        if self.mouse_busy > 0:
            self.mouse_busy -= 1
            return True
        return False

    def read_cells(self, img, grid):
        for t, rc, piece in list(self.morph):
            if self.taps >= t and rc in self.board:
                self.board[rc] = piece
                self.morph.remove((t, rc, piece))
        for t, rc in list(self.dead_after):
            if self.taps >= t:
                self.dead_cells.add(rc)
                self.dead_after.remove((t, rc))
        for t, rc, piece in list(self.appear):
            if self.taps >= t and rc not in self.board:
                self.board[rc] = piece
                self.appear.remove((t, rc, piece))
                if self.appear_selected:
                    self.selected = rc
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
                                      sig=sigvec(*(("選取框蓋住的樣子", r * 7 + c)
                                                   if self.sel_changes_look and (r, c) == self.selected
                                                   else self.look_alike.get((n, lv), (n, lv))))))
                elif rc in self.stains:
                    out.append(W.Cell(r, c, "piece", sig=sigvec(*self.stains[rc])))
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
        x += int(self.tap_shift * g.cw)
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
                self.popup = "gift" if self.gift_after_free else None
                self.events.append("free")
            return
        if self.popup == "gift":            # 「恭喜獲得」：點哪裡都會關
            self.popup = "buy" if self.buy_after_gift else None
            self.events.append("gift closed")
            return
        if self.popup == "buy":             # 只有右上角 ✕ 關得掉；點到 100 鑽石或付費禮包就算錯
            if self.near(x, y, *B.ENERGY_CLOSE):
                self.popup = None
                self.events.append("buy closed")
            elif self.near(x, y, 5.8, 5.2, r=1.0) or self.near(x, y, 5.9, 7.7, r=1.0):
                self.bad.append(("點到付費", x, y))
            return
        if self.popup:
            if self.near(x, y, *self.close_at):
                self.popup = None
            return
        for i, o in enumerate(self.orders):
            if not self.order_shown(i):
                continue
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
                if n == 1:
                    hit = 0 if 0.2 < f < 0.8 else None
                elif n == 2:
                    hit = 0 if f < 0.47 else 1 if f > 0.52 else None
                else:                       # 三樣：三等分（實機還沒量過）
                    hit = 0 if f < 0.33 else 1 if 0.36 < f < 0.64 else 2 if f > 0.67 else None
                if hit is not None and self.lost_tray_taps:
                    self.lost_tray_taps -= 1    # 點的那下遊戲沒收到
                    return
                if hit is not None:
                    self.popup = o[1][hit]
                    if self.cover_on_popup:
                        self.covered = ["Safari/文件"]
                return
        rc = g.to_cell(x, y)
        if rc in self.stains and rc not in self.board:
            self.stain_taps[rc] += 1
        if self.dead_taps or rc in self.dead_cells:
            return
        if rc is None or rc not in self.board:
            if not self.empty_keeps_sel:
                self.selected = rc
            return
        n, lv = self.board[rc]
        k = wd.lookup(n, lv)
        if rc != self.selected:
            if self.stale_reads:
                self.stale, self.stale_piece = self.stale_reads, self.board.get(self.selected)
            self.selected = rc
            return
        if k.kind == "gen":
            self.gen_taps += 1
            if self.gen_taps in self.lose_gen_taps:
                return
            if self.energy <= 0:
                self.popup = "energy"
                return
            spot = self.nearest_empty(rc)
            if spot is None:
                self.toast = True
                return
            chain = wd.PRODUCES[k.chain][0][0]
            self.board[spot] = self.gen_output or (wd.chain_names(chain)[0], 1)
            self.energy -= 1
            self.events.append("produce")
            if self.auto_merge:
                self.cascade(spot)
            if self.auto_submit:
                self.submit_ready()
            if k.chain in wd.USES and self.filter_uses:     # 會用完的生產器
                self.filter_left[rc] = self.filter_left.get(rc, self.filter_uses) - 1
                if self.filter_left[rc] <= 0:
                    del self.board[rc], self.filter_left[rc]
                    self.selected = None
                    self.events.append("used up")
        elif k.kind == "use":
            del self.board[rc]
            self.selected = None
            self.events.append(f"use {n}")
        elif k.kind == "box":
            spot = self.nearest_empty(rc)
            if spot:
                self.board[spot] = ("一枚家園幣", 1)
                self.events.append("box")

    def cascade(self, rc):
        """自動合成：新東西跟棋盤上一樣的合起來，結果留在原本那一格，一路往上合。"""
        while rc in self.board:
            v = self.board[rc]
            k = wd.lookup(*v)
            if k is None or k.kind == "gen" or k.is_max:
                return
            twin = next((o for o, w in self.board.items()
                         if o != rc and w == v and o not in self.webs), None)
            if twin is None:
                return
            del self.board[rc]
            self.board[twin] = (wd.chain_names(k.chain)[v[1]], v[1] + 1)
            self.events.append(f"auto {self.board[twin][0]}")
            rc = twin

    def submit_ready(self):
        """自動提交：湊齊的單直接交掉（東西從棋盤上拿走、後面的單補上來）。"""
        for i, o in enumerate(list(self.orders)):
            if self.done(o):
                for need in o[1]:
                    rc = next(rc for rc, v in self.board.items() if v == need and rc not in self.webs)
                    del self.board[rc]
                self.orders.pop(i)
                if self.later:
                    self.orders.append(self.later.pop(0))
                self.events.append(f"auto-deliver+{o[0]}")
                return

    def nearest_empty(self, rc):
        free = [(abs(r - rc[0]) + abs(c - rc[1]), (r, c)) for r in range(W.ROWS)
                for c in range(W.COLS) if (r, c) not in self.board and (r, c) not in self.wood]
        return min(free)[1] if free else None

    def drag(self, win, p0, p1, scale=1.0, **kw):
        self.drags += 1
        a, b = self.g.to_cell(*p0), self.g.to_cell(*p1)
        ya, yb = self.g.at(0, -2.2)[1], self.g.at(0, -0.5)[1]
        if a is None and ya <= p0[1] <= yb and ya <= p1[1] <= yb:     # 滑訂單列
            self.swipes += 1
            self.drags -= 1                 # drags 只算棋盤上的拖曳，滑訂單列另外算
            new = self.scroll + (p0[0] - p1[0])
            if new <= 0 and self.edge_slop:
                # 實機：滑到最左邊會彈一下，每次停的位置差半格左右（她 12/20：+70 在 2.3 或 2.9 格）
                if self.scroll > 0:
                    self.edge_n += 1
                new = -self.edge_slop * self.g.cw * (self.edge_n % 2)
            self.scroll = min(max(new, -self.edge_slop * self.g.cw), self.max_scroll())
            if self.lose_after_swipe and self.swipes == 1:
                self.lost = self.lose_after_swipe
            return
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
        if k is None:                       # 表上沒有的東西：能不能合看 unknown_up
            if (na, la) == (nb, lb) and self.unknown_up:
                self.board[b] = self.unknown_up
                del self.board[a]
                self.events.append(f"merge {self.unknown_up[0]}")
            elif b not in self.webs:
                self.board[a], self.board[b] = self.board[b], self.board[a]
        elif (na, la) == (nb, lb) and k.kind != "gen" and not k.is_max:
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
        patch(B, "RECORD_FILE", os.path.join(tmp, "工坊紀錄.txt"))
        patch(B, "PAUSE_FILE", os.path.join(tmp, "PAUSE"))
        patch(B, "time", FakeTime())
        patch(B, "grab", game.grab)
        patch(B, "img_scale", lambda win, img: 1.0)
        patch(B, "ocr", game.ocr)
        patch(B, "click_bg", game.click)
        patch(B, "drag", game.drag)
        patch(B, "covered_by", lambda *a, **k: game.covered)
        patch(B, "user_idle", lambda: 99.0)
        patch(B, "mouse_down", game.mouse)
        patch(B, "on_screen", lambda *a, **k: not game.offscreen)
        patch(B, "screens", lambda: [])
        patch(B, "find_windows", game.windows)
        patch(B, "pick_window", lambda hint: None if game.no_window else dict(game.window))
        patch(B, "notify", lambda t, m, kind="stuck": game.notes.append((t, m)))
        patch(B, "keep_awake", lambda: None)
        patch(B, "Keys", FakeKeys)
        patch(W, "find_grid", game.find_grid)
        patch(W, "read_cells", game.read_cells)
        patch(W, "is_selected", lambda img, grid, rc: game.selected == rc and not game.dead_taps)
        patch(W, "crop_ocr", game.crop_ocr)
        patch(W, "with_crop_ocr", lambda img, items, grid, fn: items)
        patch(W, "check_geometry", game.check_geometry)
        patch(W, "tray_sig", game.tray_sig)
        desk = os.path.join(tmp, "紀錄")     # 每次執行都會留一個 zip
        B.running = True
        # 舊的情境測的是拖曳合成（--drag）；自動合成的情境自己帶 --auto-merge
        B.main(list(argv) if "--auto-merge" in argv else ["--drag"] + list(argv))
        for fn in sorted(os.listdir(desk)) if os.path.isdir(desk) else ():
            with zipfile.ZipFile(os.path.join(desk, fn)) as z:
                game.packed[fn] = z.namelist()
                game.packed_log = z.read([n for n in z.namelist()
                                          if n.endswith("/run.log")][0]).decode("utf-8")
        rec = os.path.join(tmp, "工坊紀錄.txt")
        game.record = open(rec, encoding="utf-8").read() if os.path.exists(rec) else None
        oc = os.path.join(tmp, B.ORDERS_CSV)
        game.orders_csv = open(oc, encoding="utf-8-sig").read() if os.path.exists(oc) else None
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
zipped = [n for names in game.packed.values() for n in names]
check("A：體力用完時存了體力視窗（還沒看過長什麼樣子），但不算出問題、沒存停下來的畫面",
      (any("/8_體力視窗/" in n for n in zipped), any("/0_停下來時的畫面/" in n for n in zipped)),
      (True, False))
check("A：沒拖到別的地方去（每次拖曳都有合成）",
      game.drags, sum(e.startswith("merge") for e in game.events))

check("A：收工在工坊紀錄記一列（體力、交單、家園幣、每點體力）",
      (game.record or "").splitlines()[2].split()[2:], ["6", "點", "2", "張", "50", "個", "8.33", "手動"])

# B. 乾跑：會點來認東西，但棋盤不變
game = FakeGame(start, [(30, [("生魚片", 2)])], energy=6, webs={(1, 0)}, selected=(4, 3))
before = dict(game.board)
log = run(game, "--dry-run")
check("B 乾跑：棋盤沒動、沒生產、沒拖", (game.board == before, game.energy, game.drags), (True, 6, 0))
check("B 乾跑：說出下一步要解鎖", "下一步會：解鎖" in log, True)
check("B 乾跑：不記工坊紀錄", game.record, None)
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

# P. 遊戲視窗不見了（縮小、切到別的桌面）：等一下，回不來就停下來通知，不去點別的視窗
game = FakeGame(start, [(30, [("生魚片", 2)])], energy=6, webs={(1, 0)})
game.gone = True
log = run(game)
check("P：視窗不見就停、一下都沒點", ("視窗不見" in reason(log), game.taps), (True, 0))
check("P：有通知", any("視窗不見" in m for _, m in game.notes), True)

# Q. 棋盤位置自檢一直不過（換台 Mac 版面不一樣）：一下都不點，停下來，截圖打包
game = FakeGame(start, [(30, [("生魚片", 2)])], energy=6, webs={(1, 0)})
game.geom_fail = True
log = run(game)
check("Q：自檢不過就停、一下都沒點", (reason(log), game.taps, game.drags),
      ("棋盤位置自檢一直沒過", 0, 0))
zipped = [n for names in game.packed.values() for n in names]
check("Q：打包的 zip 裡有「位置檢查沒過」和停下來時的畫面",
      (any("/2_位置檢查沒過/" in n for n in zipped), any("/0_停下來時的畫面/" in n for n in zipped)),
      (True, True))
check("Q：位置檢查的截圖有附標註圖", any(n.endswith("_標註.png") for n in zipped), True)

# R. 點的位置跟畫面對不上（點 A 格、選到隔壁格）：兩次就停
row = {(0, c): (n, lv) for c, (n, lv) in enumerate(
    [("魚", 1), ("生魚片", 2), ("碎布", 1), ("魚餅", 3), ("長繩", 2), ("魚丸", 4)])}
row[(4, 3)] = ("魚桶", 4)
game = FakeGame(row, [(30, [("烤魚丸", 5)])], energy=6)
game.tap_shift = 1
log = run(game, "--no-generate")
check("R：點錯格兩次就停", "對不上" in reason(log), True)
check("R：沒有拖、沒有生產", (game.drags, game.energy), (0, 6))
check("R：zip 裡有「點的位置對不上」",
      any("/4_點的位置對不上/" in n for names in game.packed.values() for n in names), True)

# S. 跑到一半視窗被拖走：那一次不點，重新看畫面後照常做完
game = FakeGame(start, [(30, [("生魚片", 2)]), (20, [("魚餅", 3)])], energy=6,
                webs={(1, 0)}, selected=(4, 3), later_orders=[(50, [("魚丸", 4)])])
game.move_after = 6
log = run(game)
check("S：發現視窗被移動", "被移動" in log, True)
check("S：之後照常交單、用完體力", (game.events.count("deliver+30"), reason(log)), (1, "體力用完"))

# T. 遊戲一直被別的視窗蓋住：不點，等一分鐘就停下來通知
game = FakeGame(start, [(30, [("生魚片", 2)])], energy=6, webs={(1, 0)})
game.covered = ["Safari/文件"]
log = run(game)
check("T：被蓋住就不點、等太久停下來", ("蓋住" in reason(log), game.taps, game.drags), (True, 0, 0))

# U. 要點的地方在螢幕外（視窗下半部被 Dock 擋住）：同上
game = FakeGame(start, [(30, [("生魚片", 2)])], energy=6, webs={(1, 0)})
game.offscreen = True
log = run(game)
check("U：在螢幕外就不點、停下來", ("螢幕外" in reason(log), game.taps), (True, 0))

# V. 一開始有人按著滑鼠：等她放開再點，之後照常
game = FakeGame(start, [(30, [("生魚片", 2)])], energy=6, webs={(1, 0)})
game.mouse_busy = 3
log = run(game, "--max-actions", "2")
check("V：有人在用滑鼠就先等", "有人在用滑鼠" in log, True)
check("V：之後照常解鎖蜘蛛網", "merge 生魚片" in game.events, True)

# X. 跑到一半棋盤整個錯一格（版面變了）：看到之後一下都不再點，停下來。
#    錯位的時間點掃過 1–24 下，包含「正在點訂單看圖鑑」的途中
extra, why = [], set()
for k in range(1, 25):
    game = FakeGame(start, [(30, [("生魚片", 2)]), (20, [("魚餅", 3)])], energy=6,
                    webs={(1, 0)}, selected=(4, 3))
    game.shift_after = k
    log = run(game)
    if game.shift_seen is not None:
        why.add(reason(log))
        if game.taps != game.shift_seen:
            extra.append((k, game.taps - game.shift_seen))
check("X：不管什麼時候錯位，看到之後一下都沒再點", extra, [])
check("X：停下來說自檢沒過", why, {"棋盤位置自檢一直沒過"})

# Y. 圖鑑打開時遊戲被蓋住：不會把「蓋住」誤報成「彈窗關不掉」
game = FakeGame({(0, 0): ("魚", 1), (4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])])
game.cover_on_popup = True
log = run(game)
check("Y：停下來的原因是被蓋住", ("蓋住" in reason(log), reason(log) != "彈窗關不掉"), (True, True))

# Z. 啟動就出問題也要有 zip：找不到視窗、截圖失敗；附上的 run.log 從這次開頭算起
game = FakeGame(start, [(30, [("生魚片", 2)])])
game.no_window = True
log = run(game)
check("Z：找不到視窗也打包", len(game.packed), 1)
check("Z：zip 裡的 run.log 有這次的開頭和原因",
      ("開始執行" in game.packed_log, "找不到遊戲視窗" in game.packed_log), (True, True))
game = FakeGame(start, [(30, [("生魚片", 2)])])
game.grab_fail = True
log = run(game)
check("Z：第一張截圖就失敗也打包、有通知",
      (len(game.packed), "程式出錯" in reason(log), bool(game.notes)), (1, True, True))

# W. 正常體力用完收工：沒有問題就不打包；乾跑一定打包（讓她傳回來對照）
game = FakeGame(start, [(30, [("生魚片", 2)])], energy=0)
log = run(game, "--no-generate", "--max-actions", "1")
# 滑訂單列的截圖每次都留（實機上滑得對不對還在確認），除此之外沒有問題畫面
check("W：做滿動作數正常結束，問題截圖只有滑訂單列的（另外是每一步的畫面紀錄）",
      {n.split("/")[1] for names in game.packed.values() for n in names},
      {"run.log", "摘要.txt", "10_訂單列滑動", "畫面", "畫面紀錄.txt"})
game = FakeGame(start, [(30, [("生魚片", 2)])], energy=6, webs={(1, 0)})
log = run(game, "--dry-run")
check("W：乾跑一定打包", len(game.packed), 1)

# AA. 合成完直接記成升一級：一疊家園幣長得像大量家園幣，也不會被當成大量再拖去合
coins = {(0, 0): ("大量家園幣", 3), (0, 1): ("大量家園幣", 3), (0, 2): ("大量家園幣", 3)}
game = FakeGame(coins, [(30, [("生魚片", 2)])], energy=6)
game.look_alike = {("一疊家園幣", 4): ("大量家園幣", 3)}
log = run(game, "--no-generate", "--max-actions", "3")
check("AA：合成後的一疊家園幣沒被當成大量再合（沒有拖了沒合成）",
      ("拖了沒合成" in log or "還不是空的" in log, game.events.count("merge 一疊家園幣")), (False, 1))

# AB. 之後才冒出來、只靠外觀猜的棋子：拖之前先點一下確認，認錯就不拖
game = FakeGame({(0, 0): ("大量家園幣", 3)}, [(30, [("生魚片", 2)])], energy=6)
game.look_alike = {("一疊家園幣", 4): ("大量家園幣", 3)}
game.appear = [(1, (0, 1), ("一疊家園幣", 4))]
log = run(game, "--no-generate", "--max-actions", "3")
check("AB：外觀猜成大量家園幣的，確認後發現是一疊，沒有拖",
      (game.drags, "原本以為是" in log), (0, True))

# AC. 訂單列有 5 張、畫面只看得到 3 張：滑過去讀完，最划算的在後面也會做，湊齊了滑過去交
far = [(10, [("烤魚丸", 5)]), (11, [("長褲", 10)]), (12, [("烤魚丸", 5)]),
       (13, [("長褲", 10)]), (90, [("魚餅", 3)])]
game = FakeGame({(2, 2): ("生魚片", 2), (2, 3): ("生魚片", 2)}, far, energy=6)
check("AC：一開始只看得到 3 張", sum(game.order_shown(i) for i in range(5)), 3)
log = run(game, "--no-generate", "--max-actions", "3")
check("AC：滑過去讀到全部 5 張", "訂單列一共 5 張" in log, True)
check("AC：後面那張 +90 有做、有交", ("merge 魚餅" in game.events, "deliver+90" in game.events),
      (True, True))
check("AC：沒有亂點", game.bad, [])

# AD. 一開始訂單列就捲到後面：先滑回最左邊，前面那張可以交的會交
game = FakeGame({(2, 2): ("魚餅", 3)}, [(70, [("魚餅", 3)])] + far[:4], energy=6)
game.scroll = game.max_scroll()
log = run(game, "--no-generate", "--max-actions", "2")
check("AD：捲在後面也找得到最前面那張、交掉", "deliver+70" in game.events, True)

# AE. 選著的家園幣被外觀猜錯等級、又看不到選取框：不能推論「選著的是別格」就點下去（會用掉）
game = FakeGame({(0, 0): ("大量家園幣", 3)}, [(30, [("生魚片", 2)])], energy=6)
game.look_alike = {("一疊家園幣", 4): ("大量家園幣", 3)}
game.appear = [(1, (0, 1), ("一疊家園幣", 4))]
game.hide_sel = True
game.appear_selected = True
log = run(game, "--no-generate", "--max-actions", "3")
check("AE：猜錯的一疊家園幣沒被點掉", any(e.startswith("use") for e in game.events), False)

# AF. 掃訂單列滑到一半找不到棋盤：丟掉看到一半的，重掃，最後還是讀到全部、交到後面那張
game = FakeGame({(2, 2): ("生魚片", 2), (2, 3): ("生魚片", 2)}, far, energy=6)
game.lose_after_swipe = 1
log = run(game, "--no-generate", "--max-actions", "3")
check("AF：被打斷後重掃，後面那張 +90 有交", ("訂單列一共 5 張" in log, "deliver+90" in game.events),
      (True, True))

# AG. 五張獎勵都一樣（+30）：對齊不會錯位，讀到 5 張、交到後面那張
same = [(30, [("烤魚丸", 5)]), (30, [("長褲", 10)]), (30, [("漁夫帽", 7)]),
        (30, [("衣服", 5)]), (30, [("魚餅", 3)])]
game = FakeGame({(2, 2): ("生魚片", 2), (2, 3): ("生魚片", 2)}, same, energy=6)
log = run(game, "--no-generate", "--max-actions", "3")
check("AG：獎勵一樣也讀到 5 張、交到魚餅那張",
      ("訂單列一共 5 張" in log, "merge 魚餅" in game.events, game.events.count("deliver+30")),
      (True, True, 1))

# AH. 看不到的單要兩個一樣的：滑過去沒「完成」就改成要兩個，再做一個、再滑過去交
two = far[:4] + [(90, [("魚餅", 3), ("魚餅", 3)])]
game = FakeGame({(2, 2): ("魚餅", 3), (4, 3): ("魚桶", 4)}, two, energy=20)
log = run(game, "--max-actions", "30")
check("AH：看不到的單要兩個也交得掉", ("應該是要兩個" in log, "deliver+90" in game.events), (True, True))

# AI. 交掉一張後，另一張可以交的滑到同一個位置：還是算交成功（不要當成沒反應）
game = FakeGame({(2, 2): ("魚餅", 3), (2, 3): ("生魚片", 2)},
                [(50, [("魚餅", 3)]), (40, [("生魚片", 2)])], energy=6)
log = run(game, "--no-generate", "--max-actions", "2")
check("AI：兩張都交了、都有算到", (game.events.count("deliver+50"), game.events.count("deliver+40"),
                             "按完成：畫面沒變" in log), (1, 1, False))

# AJ. 選了新格子，資訊列第一次讀到的還是上一個東西：不能拿來當新格子的名字
game = FakeGame({(0, 0): ("大量家園幣", 3)}, [(30, [("生魚片", 2)])], energy=6)
game.look_alike = {("一疊家園幣", 4): ("大量家園幣", 3)}
game.appear = [(1, (0, 1), ("一疊家園幣", 4))]
game.stale_reads = 1
log = run(game, "--no-generate", "--max-actions", "3")
check("AJ：資訊列慢一步也不會把一疊當成大量拖去合", game.drags, 0)

# AK. 生產器一直生出表上查不到的東西（她第一次正式跑的「舊布」）：累積 4 個就停，不要生到棋盤塞滿
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])], energy=50)
game.gen_output = ("怪東西", 1)
log = run(game, "--max-actions", "30")
check("AK：生出 4 個不認得的就停", ("表上查不到的「怪東西」" in reason(log),
      game.events.count("produce") <= 5), (True, True))

# AL. 生產器生出表上沒有的名字，但兩個合起來是表上有的：照樣合，並學到它是哪條鏈
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("魚餅", 3)])], energy=50)
game.gen_output, game.unknown_up = ("怪東西", 1), ("生魚片", 2)
log = run(game, "--max-actions", "40")
check("AL：不認得的東西照樣合成、學到名字、把單交掉",
      ("學到新名字：怪東西 = 魚" in log, "deliver+30" in game.events,
       "表上查不到的「怪東西」" in reason(log)), (True, True, False))
wd.ALIASES.pop("怪東西", None)

# AM. 一直生出合不了的東西：連續 10 次就停，不要把體力花光
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])], energy=50)
game.gen_output = ("海鮮盛宴拼盤", 15)      # 滿級，不能合
log = run(game, "--max-actions", "40")
check("AM：連續生產 10 次都沒合成就停", ("體力可能在白花" in reason(log),
      game.events.count("produce")), (True, 10))

# AN. 收工時說這次每點體力換到多少家園幣
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])], energy=2)
log = run(game)
check("AN：收工印出體力和家園幣", "這次花了 2 點體力生產，交了 1 張單，拿到 30 家園幣" in log, True)

# AO. 畫面上看起來已經是全部的單（只有 1 張），也要左右都真的滑到不動才算看完
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])], energy=2)
log = run(game)
check("AO：左邊、右邊各滑到不動", (game.swipes >= 2, "右邊到底" in log, "deliver+30" in game.events),
      (True, True, True))

# AP. 長得像的兩種東西（她 12/8：魚丸被猜成衣服、衣服被猜成粗紙，777 次卡在同一步）：
#     確認過名字的棋子，選取框讓外觀變了也不能再猜回去
game = FakeGame({(0, 0): ("長繩", 2), (4, 3): ("魚桶", 4)}, [(30, [("魚餅", 3)])], energy=6)
game.look_alike = {("生魚片", 2): ("長繩", 2)}
game.sel_changes_look = True
game.appear = [(1, (0, 1), ("生魚片", 2)), (1, (0, 2), ("生魚片", 2))]
log = run(game, "--no-generate", "--max-actions", "12")
check("AP：認錯最多各一次，之後照常合成交單",
      (log.count("原本以為是") <= 2, "merge 魚餅" in game.events, "deliver+30" in game.events),
      (True, True, True))

# AQ. 領完免費體力停在「恭喜獲得」（她 12/8：畫面不動，要點邊緣才回來）：自己點掉再繼續
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])], energy=0, free_energy=True)
game.gift_after_free = True
log = run(game, "--max-actions", "6")
check("AQ：關掉恭喜獲得、繼續生產交單、沒點到不該點的",
      ("gift closed" in game.events, "deliver+30" in game.events, game.bad), (True, True, []))

# AR. 目標訊息：做得出來的說整張單還要多少體力，做不出來的說缺什麼
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)]), (50, [("海藻汁", 6)])], energy=1)
log = run(game)
check("AR：說出目標和做不出來的單",
      ("目前的目標：訂單 +30（生魚片（2級）），整張單大約還要" in log,
       "現在做不出來的單（棋盤上沒有能生它的生產器）：+50（海藻汁）" in log), (True, True))

# AS. 水類訂單從頭做：生玻璃 → 合出海水過濾器 → 點它生水；用完再合一台，並記下一台能點幾次
game = FakeGame({(4, 3): ("簡易打撈網", 5)}, [(26, [("淨化水", 3)])], energy=40)
game.filter_uses = 3                        # 4 個水要點 4 下：第一台 3 下用完，要再合一台
log = run(game)
check("AS：自己合海水過濾器、用完再合、把水類的單交掉",
      (game.events.count("merge 海水過濾器"), game.events.count("used up"),
       "deliver+26" in game.events, "用完了，這台點了 3 下（全新的，記下來）" in log,
       wd.OBSERVED.get("#uses"), "沒反應" in reason(log)),
      (2, 1, True, True, {"玻璃": 3}, False))
wd.OBSERVED.clear()

# AT. 她的規則：家園幣、體力瓶合到最高等級才能用。以遊戲寫的「處於最高等級」為準
game = FakeGame({(0, 0): ("一堆家園幣", 5), (4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])], energy=2)
log = run(game)
check("AT：遊戲說是最高等級的家園幣會收", "use 一堆家園幣" in game.events, True)
game = FakeGame({(0, 0): ("一堆家園幣", 5), (4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])], energy=2)
game.real_max = 6                           # 表寫 5 級最高，遊戲其實還能再合
log = run(game)
check("AT：遊戲沒說最高等級就不點來用，其他事照做",
      ("use 一堆家園幣" in game.events, "先不用（留著繼續合）" in log, "deliver+30" in game.events),
      (False, True, True))

# AU. 她 12/11：有污漬的空格長得像 1 級玻璃（透明的）。用外觀猜成玻璃 → 點了讀不到名字 →
#     下一輪又猜成玻璃，同一格點了 805 次。現在讀不到幾次就當成污漬，不再點
game = FakeGame({(1, 1): ("玻璃", 1), (4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])], energy=3)
game.stains = {(3, 6): ("玻璃", 1)}
log = run(game, "--max-actions", "40")
check("AU：污漬格最多點幾下就不再點，其他事照做",
      (game.stain_taps[(3, 6)] <= 3, "deliver+30" in game.events,
       log.count("(3, 6) 原本以為是") <= 2),
      (True, True, True))

# AV. 她 12/11：領完免費體力、關掉「恭喜獲得」後，「購買體力」視窗還開著，程式找不到棋盤就收工。
#     現在按右上角 ✕ 關掉再繼續，不點鑽石、不點付費禮包
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])], energy=0, free_energy=True)
game.gift_after_free = game.buy_after_gift = True
log = run(game, "--max-actions", "6")
check("AV：關掉購買體力視窗、繼續交單、沒點到付費的",
      ("buy closed" in game.events, "deliver+30" in game.events, game.bad,
       "看不到工坊棋盤" in reason(log)),
      (True, True, [], False))

# AV2. 「購買體力」視窗上有「免費」字樣、點了沒用：以前這條路不計次，每兩秒點一次存一張圖，永遠轉下去
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)])], energy=0, free_energy=True)
game.gift_after_free = game.buy_after_gift = game.buy_free_label = True
log = run(game, "--max-actions", "6")
check("AV2：免費點了沒用，點幾次就改按 ✕，繼續交單",
      ("buy closed" in game.events, "deliver+30" in game.events, game.bad,
       log.count("領了免費體力") <= 1 + B.FREE_TRIES), (True, True, [], True))

# AW. 她 12/16：有要三樣東西的訂單。以前讀到兩樣就停，第三樣永遠不知道
game = FakeGame({(4, 3): ("魚桶", 4)},
                [(40, [("生魚片", 2), ("魚餅", 3), ("烤魚丸", 5)])], energy=0)
log = run(game, "--no-generate", "--max-actions", "1")
check("AW：三樣的訂單三樣都讀到", "訂單 +40：生魚片（2級）、魚餅（3級）、烤魚丸（5級）" in log, True)

# AX. 點托盤的那一下遊戲沒收到：以前這張單就記成「只要一樣」，之後還會被猜成要兩個
game = FakeGame({(4, 3): ("魚桶", 4)}, [(40, [("生魚片", 2), ("魚餅", 3)])], energy=0)
game.lost_tray_taps = 1
log = run(game, "--no-generate", "--max-actions", "1")
check("AX：漏收一下也兩樣都讀到", "訂單 +40：生魚片（2級）、魚餅（3級）" in log, True)

# AY. 一樣、兩樣的單不多點：前三個位置就看得出來，不點兩邊
game = FakeGame({(4, 3): ("魚桶", 4)}, [(40, [("生魚片", 2), ("魚餅", 3)]), (30, [("魚餅", 3)])],
                energy=0)
log = run(game, "--no-generate", "--max-actions", "1")
check("AY：兩樣的單、一樣的單都讀對",
      ("訂單 +40：生魚片（2級）、魚餅（3級）" in log, "訂單 +30：魚餅（3級）" in log), (True, True))

print("\n── 滑訂單列的對齊：托盤上的東西會晃，同一張單縮圖差一點 ──")
_g = W.Grid(207.9, 416.5, 106.65, 106.84)


def _ord(reward, cells, sig):
    o = wd.Order(reward=reward, x=int(_g.x0 + cells * _g.cw))
    o.sig = np.full((8, 24), sig, np.float32)
    return o


_exp = -(B.SWIPE_U[0] - B.SWIPE_U[1]) * _g.cw
# 她 12/16：+44 前後兩張差 0.051（門檻 0.045），以前回傳 None，後面的單都沒看
_before = [_ord(70, 1.46, .2), _ord(18, 4.08, .4), _ord(44, 6.72, .6)]
_after = [_ord(44, 2.20, .651), _ord(16, 4.84, .8)]
_dx = W.bar_shift(_before, _after, _g, expect=_exp)
check("同一張單縮圖差 0.051 也對得上，位移接近這次滑的量",
      _dx is not None and abs(_dx - _exp) < 0.5 * _g.cw, True)
# 她 12/16：系統廣播「恭喜 XXX 招募…」的橫幅蓋過整條托盤，縮圖差 0.2 以上
_dx = W.bar_shift(_before, [_ord(70, 1.44, .9), _ord(18, 4.08, .0), _ord(44, 6.71, .95)],
                  _g, expect=-_exp)
check("橫幅蓋住托盤、其實沒動：認得出沒動", _dx is not None and abs(_dx) < 0.3 * _g.cw, True)
check("沒動（滑到底）也認得出來",
      W.bar_shift(_before, [_ord(70, 1.46, .251), _ord(18, 4.08, .4), _ord(44, 6.72, .6)],
                  _g, expect=_exp), 0)
# 獎勵全一樣、只滑了 2.62 格（快到底），縮圖都差很多：錯兩張單的位移（5.24 格）
# 跟預期的 4.5 格很近，不能因為獎勵一樣就對上去
_same = [_ord(30, 1.0, .1), _ord(30, 3.62, .3), _ord(30, 6.24, .5)]
_moved = [_ord(30, 1.0 - 2.62, .9), _ord(30, 3.62 - 2.62, .95), _ord(30, 6.24 - 2.62, .99)]
check("對不上又只有獎勵一樣：回傳 None，不亂猜", W.bar_shift(_same, _moved, _g, expect=_exp), None)
_moved2 = [_ord(30, 1.0 - 2.62, .1), _ord(30, 3.62 - 2.62, .3), _ord(30, 6.24 - 2.62, .5)]
check("縮圖對得上就照實際滑的量（2.62 格）", round(W.bar_shift(_same, _moved2, _g, expect=_exp)
                                       / _g.cw, 1), -2.6)

print("\n── 托盤前三個位置看不看得出幾樣 ──")
a, b = ("生魚片", 2), ("魚餅", 3)
check("一樣：三個位置都同一個", B._layout_done([a, a, a], [a]), True)
check("兩樣：正中間是空的", B._layout_done([a, b, None], [a, b]), True)
check("兩樣但正中間也有東西：可能是三樣，再點兩邊", B._layout_done([a, b, b], [a, b]), False)
check("一樣但有位置沒點到：再點兩邊", B._layout_done([None, None, a], [a]), False)

print("\n── 當成污漬的格子，過一陣子要再確認（真的棋子可能被誤判）──")
_ft = FakeTime()
_old_time, B.time = B.time, _ft
_old_rc = W.read_cells
try:
    _b = B.Bot({"wid": 1, "x": 0, "y": 0, "w": 720, "h": 1000}, _Log())
    _b.grid = W.Grid(112.0, 234.0, 69.0, 69.0)
    _sig = sigvec("玻璃", 1)
    _b.cache = [(_sig, "玻璃", 1)]          # 外觀跟 1 級玻璃一樣
    _b.blank, _b.blank_at = {(3, 6): _sig}, {(3, 6): _ft.time()}
    W.read_cells = lambda img, grid: [W.Cell(3, 6, "piece", sig=_sig)]
    _ft.sleep(60)
    check("剛當成污漬：不點", [c.rc for c in _b.sync(None)], [])
    _ft.sleep(B.BLANK_RECHECK)
    check("過了 5 分鐘：要點來確認", [c.rc for c in _b.sync(None)], [(3, 6)])
    check("確認前不用外觀猜成玻璃", (3, 6) in _b.pieces, False)
finally:
    B.time, W.read_cells = _old_time, _old_rc

print("\n── 規劃器：蜘蛛網底下的、表上沒有的、做水要用的玻璃 ──")


def _pc(rc, name, lv, web=False):
    k = wd.lookup(name, lv)
    return P.Piece(rc, name, lv, web=web, gen=bool(k and k.kind == "gen"))


def _od(reward, *needs):
    o = wd.Order(reward=reward, x=0)
    o.needs = [wd.Need(n, lv, wd.lookup(n, lv)) for n, lv in needs]
    return o


_all = [(r, c) for r in range(W.ROWS) for c in range(W.COLS)]


def _plan(ps, orders, empties=None, energy=100):
    pcs = {p.rc: p for p in ps}
    em = empties if empties is not None else [rc for rc in _all if rc not in pcs]
    return P.plan(pcs, em, set(), orders, energy)


# 兩個同款都在蜘蛛網底下：以前算成現貨、成本 0，不生產也合不了，卡到收工
_a = _plan([_pc((4, 3), "魚桶", 4), _pc((0, 0), "魚", 1, web=True), _pc((0, 1), "魚", 1, web=True)],
           [_od(30, ("生魚片", 2))])
check("兩個同款都在網底下：去生產一個拖上去", (_a.kind, _a.at), ("tap", (4, 3)))
# 訂單要的東西表上沒有、棋盤上剛好兩個：以前當成「一樣的合起來省格子」合掉
_a = _plan([_pc((4, 3), "魚桶", 4), _pc((0, 0), "海藻糖", 2), _pc((0, 1), "海藻糖", 2)],
           [_od(30, ("海藻糖", 2))])
check("訂單要的（表上沒有）不拿去合", _a.kind != "drag", True)
_a = _plan([_pc((4, 3), "魚桶", 4), _pc((0, 0), "海藻糖", 2), _pc((0, 1), "海藻糖", 2)],
           [_od(30, ("生魚片", 2))])
check("訂單沒要的（表上沒有）照樣合", (_a.kind, _a.at, _a.to), ("drag", (0, 0), (0, 1)))
# 有水的單、棋盤快滿：以前把玻璃收進倉庫，再生玻璃、再收，一直白花體力
_ps = [_pc((6, 4), "簡易打撈網", 5), _pc((0, 0), "玻璃", 1), _pc((0, 1), "過濾漏斗", 2),
       _pc((0, 2), "魚皮", 1)]
_fill = [rc for rc in _all if rc not in {p.rc for p in _ps}]
_ps += [_pc(rc, "魚桶", 4) for rc in _fill[:-1]]
_a = _plan(_ps, [_od(30, ("淡水", 2))], empties=[_fill[-1]])
check("有水的單：快滿時收的是別的，不是玻璃", (_a.kind, _a.at), ("store", (0, 2)))

print("\n── 污漬格也是空格：規劃器和生產要算一樣的 ──")
try:
    _b = B.Bot({"wid": 1, "x": 0, "y": 0, "w": 720, "h": 1000}, _Log())
    _b.grid = W.Grid(112.0, 234.0, 69.0, 69.0)
    _sig = sigvec("玻璃", 1)
    _b.blank = {(3, 6): _sig}
    W.read_cells = lambda img, grid: [W.Cell(3, 6, "piece", sig=_sig), W.Cell(0, 0, "empty")]
    check("污漬格（外觀沒變）算空格", _b.empties(0), 2)
    W.read_cells = lambda img, grid: [W.Cell(3, 6, "piece", sig=sigvec("魚", 1)),
                                      W.Cell(0, 0, "empty")]
    check("東西生在污漬格上：不再算空格（生產有反應）", _b.empties(0), 1)
finally:
    W.read_cells = _old_rc

print("\n── 估算清單：畫面上的單跟掃到的同一張，托盤多了綠勾也不重複列 ──")
_b = B.Bot({"wid": 1, "x": 0, "y": 0, "w": 720, "h": 1000}, _Log())
_b.grid = W.Grid(112.0, 234.0, 69.0, 69.0)
_seen64 = _od(64, ("衣服", 5), ("海藻酒", 7))
_seen64.sig, _seen64.key = np.zeros(8), (64, 9)
_seen12 = _od(12, ("衣服", 5), ("魚丸", 4))
_seen12.sig, _seen12.key = np.zeros(8), (12, 30)
_b.hidden = {(64, 9): _seen64, (12, 30): _seen12}
_now64 = _od(64, ("衣服", 5), ("海藻酒", 7))
_now64.x, _now64.sig = 200, np.ones(8)          # 托盤長得不一樣了（綠勾）、位置也差一格
_out = _b.with_hidden([_now64])
check("同一張 +64 只列一次，捲走的 +12 照樣列", sorted(o.reward for o in _out), [12, 64])

print("\n── 滑訂單列對不起來：有滑過就一定滑回最左邊 ──")
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("生魚片", 2)]), (18, [("魚", 1)]),
                                       (44, [("魚餅", 3)]), (16, [("魚丸", 4)])], energy=0)
_old_bs = W.bar_shift
W.bar_shift = lambda a, b, g, expect=None: None if expect is not None and expect < 0 \
    else _old_bs(a, b, g, expect=expect)
try:
    log = run(game, "--max-actions", "2")
finally:
    W.bar_shift = _old_bs
check("對不起來之後訂單列回到最左邊", ("滑完對不起來" in log, game.scroll), (True, 0.0))

print("\n── 官方自動合成模式（--auto-merge）：只點生產器，不拖曳 ──")


def _auto(ps, orders, keep=None, energy=100):
    pcs = {p.rc: p for p in ps}
    return P.plan_auto(pcs, [rc for rc in _all if rc not in pcs], orders, energy, keep=keep)


check("模擬：空的要 4、5 級 → 點 24 下", P._units_needed({}, [4, 5], 9), 24)
check("模擬：有 1、2、3 級要 4 級 → 點 1 下", P._units_needed({1: 1, 2: 1, 3: 1}, [4], 9), 1)
check("模擬：有 5、2、1 級要 4 級 → 點 5 下", P._units_needed({5: 1, 2: 1, 1: 1}, [4], 9), 5)
check("模擬：開工前留著兩個 2 級，要 3 級 → 點 2 下（不是 0）",
      P._units_needed({2: 2}, [3], 9), 2)
check("模擬：要的超過最高級 → 做不到", P._units_needed({}, [10], 9), None)
_g = _pc((4, 3), "魚桶", 4)
_a = _auto([_g, _pc((0, 0), "魚餅", 3)], [_od(30, ("魚丸", 4))])
check("缺魚丸、棋盤有魚餅：點魚桶生產", (_a.kind, _a.at, _a.detail.get("generate")),
      ("tap", (4, 3), True))
_a = _auto([_g, _pc((0, 0), "魚丸", 4)], [_od(30, ("魚丸", 4))])
check("要的都有了：等遊戲交單，不再點", (_a.kind, _a.detail.get("ready")), ("wait", True))
_a = _auto([_g, _pc((0, 0), "魚丸", 4)], [_od(30, ("魚丸", 4), ("魚丸", 4))])
check("同一張單要兩個一樣的：做不到，停下來說", (_a.kind, _a.detail.get("blocked")), ("stop", True))
_o1, _o2 = _od(40, ("魚丸", 4)), _od(20, ("生魚片", 2))
_a = _auto([_g], [_o1, _o2])
check("沒在做的單：挑 CP 高的（+20 只要 2 下）", _a.order is _o2, True)
_a = _auto([_g], [_o1, _o2], keep=P.order_sig(_o1))
check("正在做的那張做得出來就繼續做，不換", _a.order is _o1, True)
_u = wd.Order(reward=50, x=0)
_a = _auto([_g], [_u, _od(30, ("魚丸", 4))])
check("還沒讀到要什麼的單不當成湊齊：去做讀得到的那張", (_a.kind, _a.order.reward), ("tap", 30))
_a = _auto([_g], [_u])
check("只有還沒讀到的單：等，不是停", _a.kind, "wait")
_a = _auto([_g, _pc((0, 0), "生魚片", 2), _pc((0, 1), "生魚片", 2)], [_od(30, ("魚餅", 3))])
check("留著兩個生魚片、要魚餅：還要點（不是等交單）", (_a.kind, _a.at), ("tap", (4, 3)))
_net = _pc((4, 4), "簡易打撈網", 5)
_c = P.auto_cost(_od(30, ("淨化水", 3)), {}, [_net])
check("沒有海水過濾器的水單：成本算「合出過濾器 + 點過濾器」，不是多好幾倍", _c < 40, True)
# 她 12/20：海藻酒7 要 64 個水，一台過濾器點 12 下就沒了，再合一台要點打撈網 16 下。
# 以前只算第一台：整張估 81 體力、實際 158
_fil = _pc((0, 0), "海水過濾器", 5)
_wine = _od(64, ("海藻酒", 7))
_c = P.auto_cost(_wine, {}, [_net, _fil])
check("64 個水、一台全新過濾器：64 下 + 再合 5 台 × 16 = 144", round(_c), 144)
_c = P.auto_cost(_wine, {}, [_net, _fil], left={(0, 0): 4})
check("這台只剩 4 下：要再合 5 台（4 + 5×12 = 64）", round(_c), 144)
_c = P.auto_cost(_wine, {}, [_net, _fil], left={(0, 0): 3})
check("只剩 3 下：要再合 6 台", round(_c), 64 + 6 * 16)
_c = P.auto_cost(_od(10, ("淡水", 2)), {}, [_net, _fil], left={(0, 0): 5})
check("水夠用（2 個，這台還有 5 下）：不用重做", round(_c), 2)
_a = P.plan_auto({_net.rc: _net, _fil.rc: _fil}, [rc for rc in _all if rc not in (_net.rc, _fil.rc)],
                 [_wine], 100, left={(0, 0): 4})
check("點過濾器連點，但不超過它還能點的次數", (_a.at, _a.detail["batch"]), ((0, 0), 4))
_a = P.plan_auto({_net.rc: _net}, [rc for rc in _all if rc != _net.rc], [_wine], 100)
check("沒有過濾器：點打撈網連點到剛好合出一台（16 下，最多 10）",
      (_a.at, _a.detail["batch"], _a.detail["finish"]), ((4, 4), 10, False))
_a = P.plan_auto({_net.rc: _net, (0, 0): _pc((0, 0), "海水提取器", 4)},
                 [rc for rc in _all if rc not in (_net.rc, (0, 0))], [_wine], 100)
check("已經有海水提取器：只差 8 下", _a.detail["batch"], 8)
_a = P.plan_auto({_net.rc: _net, _fil.rc: _fil}, [rc for rc in _all if rc not in (_net.rc, _fil.rc)],
                 [_wine], 100, keep=P.order_sig(_wine), spent=40)
check("動作那行顯示整張的總體力（已花 + 還要），CP 用總數算",
      ("總共約 184 體力（已花 40）" in _a.why, "CP 0.35" in _a.why), (True, True))

_o = _od(30, ("魚丸", 4))
_a = _auto([_g], [_o, _od(5, ("生魚片", 2))], keep=None)
check("跳過的單不再做", P.plan_auto({_g.rc: _g}, [rc for rc in _all if rc != _g.rc],
                                  [_o], 100, skip={P.order_sig(_o)}).kind, "stop")
check("只合成交單的走法沒動：同樣的棋盤舊模式還是會拖", _plan(
    [_g, _pc((0, 0), "魚", 1), _pc((0, 1), "魚", 1)], [_od(30, ("生魚片", 2))]).kind, "drag")

# 假遊戲：遊戲開了自動合成和自動提交
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("魚丸", 4)]), (20, [("魚餅", 3)])], energy=20,
                selected=(4, 3))
game.auto_merge = game.auto_submit = True
log = run(game, "--auto-merge")
check("自動合成＋自動提交：兩張單都交了", sorted(e for e in game.events if "deliver" in e),
      ["auto-deliver+20", "auto-deliver+30"])
check("自動合成＋自動提交：一次都沒拖曳", game.drags, 0)
check("自動合成＋自動提交：體力剛好花 12（4 + 8，沒有合過頭）", 20 - game.energy, 12)
check("自動合成＋自動提交：程式知道交了兩張、拿到 50", ("交了 2 張單，拿到 50 家園幣" in log), True)
check("自動合成＋自動提交：沒有亂點", game.bad, [])
_rows = list(csv.reader(io.StringIO(game.orders_csv or "")))
check("訂單紀錄.csv：表頭 + 兩張單，每張記預估和實際體力",
      (len(_rows), _rows[0][:5] if _rows else None, sorted((r[1], r[3], r[4]) for r in _rows[1:])),
      (3, B.ORDERS_HEAD[:5], [("20", "4", "4"), ("30", "8", "8")]))
check("訂單紀錄.csv 也放進這次的紀錄 zip", any(n.endswith("/訂單紀錄.csv")
                                          for names in game.packed.values() for n in names), True)
check("交單時說預估和實際差多少", "交了 +30 這張：開始時估 8 體力，實際花 8" in log, True)

# 圖形介面頂端：自動合成模式也送「目前的目標：」那行（介面才釘得上去），不寫進 run.log
_pins = []
_old_print = B.print if hasattr(B, "print") else None
B.print = lambda *a, **k: _pins.append(" ".join(map(str, a)))
try:
    game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("魚丸", 4)]), (20, [("魚餅", 3)])], energy=20,
                    selected=(4, 3))
    game.auto_merge = game.auto_submit = True
    _tty = B.sys.stdout.isatty
    B.sys.stdout.isatty = lambda: False
    log = run(game, "--auto-merge")
finally:
    B.sys.stdout.isatty = _tty
    del B.print
_goal = [p for p in _pins if p.startswith("目前的目標：")]
check("介面頂端：送了正在做哪張、已花／預估、CP、下一張",
      any("訂單 +20（魚餅3）　已花 0／預估共 4 體力，還要約 4 下　CP 5.00" in p and "下一張 +30" in p
          for p in _goal), True)
check("介面頂端：換單才再送（不是每一下都送）", len(_goal) <= 4, True)
check("介面頂端那行不寫進 run.log", "目前的目標：" in log, False)

# 自動合成開著、自動提交沒開：湊齊了程式自己按完成
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("魚丸", 4)])], energy=12, selected=(4, 3))
game.auto_merge = True
log = run(game, "--auto-merge")
check("只開自動合成：湊齊了自己按完成", [e for e in game.events if "deliver" in e], ["deliver+30"])
check("只開自動合成：一次都沒拖曳", game.drags, 0)

# 選了自動合成模式，遊戲卻沒開：一樣的東西一直沒合起來就停下來說
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("魚丸", 4)])], energy=20, selected=(4, 3))
log = run(game, "--auto-merge")
check("遊戲沒開自動合成：停下來叫她去開", "自動合成棋子" in reason(log), True)
check("遊戲沒開自動合成：最多白花 3 點體力", 20 - game.energy <= 3, True)
check("遊戲沒開自動合成：沒有拖曳", game.drags, 0)

# 她 12/21：程式記得的魚餅 3 級被遊戲原地合上去了，外觀差不多看不出來（2.89 < 3.0），
# 新生的魚餅一直被當成「旁邊有一樣的沒合掉」，正常在合卻停下來。要先重讀那一顆再算
def _stale_twin(auto, dead_at=None):
    g = FakeGame({(4, 3): ("魚桶", 4), (0, 0): ("魚餅", 3)}, [(60, [("香煎魚排", 7)])],
                 energy=150, selected=(4, 3))
    g.auto_merge = g.auto_submit = auto
    g.look_alike = {("魚餅漢堡", 8): ("魚餅", 3)}
    g.morph = [(3, (0, 0), ("魚餅漢堡", 8))]
    if dead_at is not None:
        g.dead_after = [(dead_at, (0, 0))]
    return g, run(g, "--auto-merge")


game, log = _stale_twin(True)
check("記得的那一顆其實被合上去了：不會誤停叫她去開自動合成", "自動合成棋子" in reason(log), False)
check("記得的那一顆其實被合上去了：點來重讀，認出是魚餅漢堡",
      ("先點來重讀確認" in log, "(0, 0) = 魚餅漢堡（等級8）" in log), (True, True))
check("記得的那一顆其實被合上去了：單照樣交", [e for e in game.events if "deliver" in e],
      ["auto-deliver+60"])
game, log = _stale_twin(False)
check("同一個棋盤、遊戲真的沒開自動合成：還是會停下來叫她去開", "自動合成棋子" in reason(log), True)
check("同一個棋盤、遊戲真的沒開自動合成：最多白花 3 點體力", 150 - game.energy <= 3, True)
game, log = _stale_twin(True, dead_at=2)
check("要重讀的那一顆點了沒反應：不會誤停，單照樣交，交完不再白點",
      ("自動合成棋子" in reason(log), [e for e in game.events if "deliver" in e],
       150 - game.energy <= 70), (False, ["auto-deliver+60"], True))

# 記憶過期的另一個後果：總數看起來變少 → 誤判遊戲交了單，滑訂單列白找一遍（她 12/21 約 40 秒）。
# 連點完總數應該剛好多「體力扣了幾」：對不上先重讀舊棋子，再判斷
def _ledger(board, la, dead_at=None, orders=((60, [("香煎魚排", 7)]),)):
    g = FakeGame({(4, 3): ("魚桶", 4), **board}, list(orders), energy=150, selected=(4, 3))
    g.auto_merge = g.auto_submit = True
    g.look_alike = la
    if dead_at is not None:
        g.dead_after = [(dead_at, (0, 0))]
    return g, run(g, "--auto-merge")


game, log = _ledger({(0, 0): ("烤魚丸", 5)}, {})
_swipes = game.swipes
game, log = _ledger({(0, 0): ("烤魚丸", 5)}, {("烤魚", 6): ("烤魚丸", 5)})
check("原地合上去沒看出來：不會誤判成遊戲交單、白滑訂單列",
      ("訂單列卻沒少單" in log, game.swipes, "(0, 0) = 烤魚（等級6）" in log), (False, _swipes, True))
check("原地合上去沒看出來：真的交單照樣認得出來",
      ("訂單 +60 被遊戲自動交掉了" in log, [e for e in game.events if "deliver" in e]),
      (True, ["auto-deliver+60"]))
game, log = _ledger({(0, 0): ("生魚片", 2), (6, 6): ("魚餅", 3)},
                    {("魚餅", 3): ("生魚片", 2), ("魚丸", 4): ("魚餅", 3)})
check("被合走的格子又落了長得像的新東西（記憶多算）：也不會誤判交單", "訂單列卻沒少單" in log, False)
# 要重讀的那一顆點了沒反應：不能卡在 must_read（board_check 一直不看），也不能就這樣忘掉它
# （少算它，總數又像「少了」）。放回原本記的、標成猜的，最差跟沒重讀一樣：舊版這裡花 24 體力；
# 卡著不放 26、放掉不放回 28
game, log = _ledger({(0, 0): ("烤魚丸", 5)}, {("烤魚", 6): ("烤魚丸", 5)}, dead_at=4,
                    orders=[(40, [("烤魚", 6)]), (60, [("魚丸", 4)])])
check("要重讀的那一顆點了沒反應：兩張單照樣交、照樣認得，體力不比沒重讀多",
      ([e for e in game.events if "deliver" in e], log.count("被遊戲自動交掉了"),
       "(0, 0) 點了沒有出現選取框" in log, 150 - game.energy <= 24),
      (["auto-deliver+60", "auto-deliver+40"], 2, True, True))

_b = B.Bot({"wid": 1, "x": 0, "y": 0, "w": 720, "h": 1000}, _Log())
_b.auto = True
for _p in (_pc((0, 0), "魚餅", 3), _pc((1, 1), "魚餅", 3), _pc((2, 2), "魚餅", 3)):
    _b.pieces[_p.rc] = _p
_b.fresh_cells = {(1, 1), (2, 2)}
_r1 = _b.check_auto_merging()
check("剛讀過的（也在這批新生的裡）不用重讀，只重讀以前記的那一顆",
      (_r1 is B.VERIFY, _b.must_read, _b.dup_rounds), (True, {(0, 0)}, 0))
_b.must_read.clear()                    # 假裝重讀完，還是魚餅 3 級
_r2 = _b.check_auto_merging()
check("重讀後還是一樣的：才算一次", (_r2, _b.dup_rounds, _b.dup_verify), (None, 1, set()))
_b.fresh_cells = {(1, 1)}
_b.pieces[(0, 0)] = P.Piece((0, 0), "魚餅", 3, gen=True)   # 有閃電（生產器）就不算「一樣的東西」
del _b.pieces[(2, 2)]
check("生產器不算一樣的那一顆", (_b.check_auto_merging(), _b.dup_rounds), (None, 0))

# 要兩個一樣的單（圖鑑只看得出要什麼，看不出要幾個）：湊了一個沒交，就知道要兩個，停下來說
game = FakeGame({(4, 3): ("魚桶", 4)}, [(50, [("魚丸", 4), ("魚丸", 4)])], energy=20,
                selected=(4, 3))
game.auto_merge = game.auto_submit = True
log = run(game, "--auto-merge")
check("要兩個一樣的：湊一個沒交就停下來說做不到", ("應該是要兩個" in log, "兩個一樣的" in reason(log)),
      (True, True))
check("要兩個一樣的：只花了做一個的體力", 20 - game.energy, 8)

# 遊戲自動交掉一張，補上來的單獎勵一樣、位置一樣：不能把它當成剛交掉的那張
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("魚餅", 3)]), (30, [("烤魚丸", 5)])], energy=20,
                selected=(4, 3), later_orders=[(25, [("生魚片", 2)])])
game.auto_merge = game.auto_submit = True
log = run(game, "--auto-merge")
check("自動交單後獎勵一樣的單補上來：照它真正要的做",
      sorted(e for e in game.events if "deliver" in e), ["auto-deliver+25", "auto-deliver+30"])
check("自動交單後獎勵一樣的單補上來：兩張都記到、沒誤判要兩個",
      ("交了 2 張單" in log, "應該是要兩個" in log), (True, False))

# 正在做的單在訂單列看不到的地方，被遊戲自動交掉：要知道，不能再幫它做一次
game = FakeGame({(4, 3): ("魚桶", 4)}, [(10, [("烤魚丸", 5)]), (11, [("烤魚", 6)]),
                                       (12, [("香煎魚排", 7)]), (13, [("烤魚丸", 5)]),
                                       (40, [("魚餅", 3)])], energy=12, selected=(4, 3))
game.auto_merge = game.auto_submit = True
log = run(game, "--auto-merge")
check("看不到的單被自動交掉：程式知道", ("訂單 +40 被遊戲自動交掉了" in log,
                                        [e for e in game.events if "deliver" in e]),
      (True, ["auto-deliver+40"]))
_n40 = sum(int(m.group(1) or 1) for m in re.finditer(r"點 魚桶 生產(?: ×(\d+))?（訂單 \+40，", log))
check("看不到的單被自動交掉：沒有再幫它做一次魚餅（只點了 4 下）", _n40, 4)

# 開工前留著兩個生魚片（還沒開自動合成時的），要魚餅：點兩下就有，不能乾等
game = FakeGame({(4, 3): ("魚桶", 4), (0, 0): ("生魚片", 2), (0, 1): ("生魚片", 2)},
                [(30, [("魚餅", 3)])], energy=20, selected=(4, 3))
game.auto_merge = game.auto_submit = True
log = run(game, "--auto-merge")
check("留著兩個一樣的：點 2 下就交掉", ([e for e in game.events if "deliver" in e],
                                       20 - game.energy), (["auto-deliver+30"], 2))

# 生產器生的跟表上不一樣（掉落表寫錯）：點了遠比估的多還沒出來，就跳過，不要把體力點光
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("魚餅", 3)])], energy=40, selected=(4, 3))
game.auto_merge = game.auto_submit = True
game.gen_output = ("粗紙", 1)
log = run(game, "--auto-merge")
check("生不出來：點到上限就跳過、停下來說", ("先跳過這張" in log, "做不出來" in reason(log)),
      (True, True))
check("生不出來：沒有把 40 點體力點光", 40 - game.energy <= 16, True)

# 她 12/20：訂單列每次滑回最左邊停的位置都差半格，同一張單被當成新的一直重讀（一張十幾秒）。
# 用托盤的樣子認：交了一張、重滑訂單列之後，其他單不用再點一次
game = FakeGame({(4, 3): ("魚桶", 4)}, [(10, [("烤魚丸", 5)]), (11, [("烤魚", 6)]),
                                       (12, [("香煎魚排", 7)]), (13, [("烤魚丸", 5)]),
                                       (40, [("魚餅", 3)])], energy=12, selected=(4, 3))
game.auto_merge = game.auto_submit = True
game.edge_slop = 0.5
log = run(game, "--auto-merge")
check("訂單列停的位置每次不一樣：每張單只讀一次",
      {r: len(re.findall(rf"訂單 \+{r}：", log)) for r in (10, 11, 12, 13, 40)},
      {10: 1, 11: 1, 12: 1, 13: 1, 40: 1})
check("訂單列停的位置每次不一樣：+40 還是有交到、有記到",
      ([e for e in game.events if "deliver" in e], "訂單 +40 被遊戲自動交掉了" in log),
      (["auto-deliver+40"], True))
check("每張單的體力和 CP 都列出來", ("約 4 體力，CP 10.00" in log, "CP 0.81" in log), (True, True))
check("算好之後連點：生產比點生產器的動作少", log.count("點 魚桶 生產") < 12 - game.energy, True)

# 兩樣東西的單：中間點到其中一樣，就不用再點左邊 17%（她 12/20 一張單點 5–7 下）
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("魚餅", 3), ("鹹魚", 4)])], energy=0,
                selected=(4, 3))
game.auto_merge = True
log = run(game, "--auto-merge", "--dry-run")
check("兩樣東西的單：讀到兩樣", "訂單 +30：魚餅（3級）、鹹魚（4級）" in log, True)
check("兩樣東西的單：最多點 5 下托盤（不點左邊 17%）", log.count("看訂單 +30 要什麼") <= 5, True)

# 學產率：開著自動合成，連點前後各條鏈的總數差就是生出來的（5 級才會出所有產物）
game = FakeGame({(4, 3): ("鹹魚風乾機", 5)}, [(30, [("魚丸", 4)])], energy=20, selected=(4, 3))
game.auto_merge = game.auto_submit = True
wd.OBSERVED.clear()
log = run(game, "--auto-merge")
_o = wd.OBSERVED.get("魚鉤", {})
# 最後一批湊齊就被交掉（總數變少），那批不算；前面的每一下都生一個魚
check("自動合成下也學得到產率（每下一個魚、魚皮 0；交單那批不算）",
      (_o.get("taps", 0) > 0, _o.get("魚") == _o.get("taps"), _o.get("魚皮")), (True, True, 0))
check("最後一下湊齊、馬上被交掉：不算「點了沒反應」", "畫面沒變" in log, False)
wd.OBSERVED.clear()

# 連點太快、有幾下遊戲沒收到：體力扣得比點的少，下一批放慢
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("魚丸", 4)]), (60, [("魚丸", 4), ("魚餅", 3)])],
                energy=30, selected=(4, 3))
game.auto_merge = game.auto_submit = True
game.lose_gen_taps = {6}        # 第一批連點（第 3 下起）的中間掉一下
log = run(game, "--auto-merge")
check("有一下遊戲沒收到：記下來並放慢連點", bool(re.search(r"1 下遊戲沒收到，間隔 0\.70 → 0\.85", log)), True)
check("掉了一下也照樣交單", [e for e in game.events if "deliver" in e][:1], ["auto-deliver+30"])

# 手動合成（--drag）----------------------------------------------------
print("\n── 手動合成：同一台生產器做兩樣也不會互相合掉、記得到訂單紀錄 ──")
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("魚丸", 4), ("魚丸", 4)]), (20, [("魚餅", 3)])],
                energy=30, selected=(4, 3))
_pins, _tty = [], B.sys.stdout.isatty
B.print = lambda *a, **k: _pins.append(" ".join(map(str, a)))
B.sys.stdout.isatty = lambda: False
try:
    log = run(game)
finally:
    B.sys.stdout.isatty = _tty
    del B.print
check("手動：同一張單要兩個魚丸也做得到（自動合成留不住）",
      sorted(e for e in game.events if e.startswith("deliver")), ["deliver+20", "deliver+30"])
check("手動：體力剛好花 20（8 + 8 + 4）", 30 - game.energy, 20)
_rows = list(csv.reader(io.StringIO(game.orders_csv or "")))
check("手動：每張單記一列，最後一欄寫「手動」",
      (_rows[:1] == [B.ORDERS_HEAD], sorted((r[1], r[-2], r[-1]) for r in _rows[1:])),
      (True, [("20", "按完成", "手動"), ("30", "按完成", "手動")]))
check("手動：兩張單的體力加起來就是這次花的", sum(int(r[4]) for r in _rows[1:]), 20)
check("手動：介面頂端也有已花／預估", any("目前的目標：" in p and "已花 0／預估共" in p for p in _pins), True)
check("手動：工坊紀錄記「手動」", (game.record or "").splitlines()[2].split()[-1], "手動")

print("\n── 手動合成，遊戲的自動合成卻開著：停下來說 ──")
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("烤魚", 6)])], energy=60, selected=(4, 3))
game.auto_merge = True
log = run(game)
check("選手動、遊戲在自動合：停下來，請她關掉或改選自動",
      ("遊戲卻自己在合" in reason(log), "改選「自動」" in reason(log)), (True, True))
check("選手動、遊戲在自動合：沒白花太多體力（≤ 6）", 60 - game.energy <= 6, True)
game = FakeGame({(4, 3): ("魚桶", 4)}, [(30, [("烤魚丸", 5)])], energy=40, selected=(4, 3))
log = run(game)
check("選手動、遊戲沒開自動合成：不會誤停", ("自己變成" in log, "deliver+30" in game.events), (False, True))

print("\n── 手動合成：原格有底圖、看起來還有東西，也知道合成功了 ──")
game = FakeGame({(4, 3): ("魚桶", 4), (0, 0): ("魚", 1), (0, 1): ("魚", 1)},
                [(30, [("生魚片", 2)])], energy=0, selected=(4, 3))
game.stains = {(0, 0): ("玻璃", 1), (0, 1): ("玻璃", 1)}
log = run(game)
check("底圖格：合成一次就算成功、交得出去",
      ("這次沒合成" in log, "合成功了" in log, "deliver+30" in game.events), (False, True, True))

print("\n── 訂單紀錄.csv：舊檔案補上「合成方式」──")
with tempfile.TemporaryDirectory() as _d:
    _p = os.path.join(_d, B.ORDERS_CSV)
    with open(_p, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([B.ORDERS_HEAD[:-1], ["t", "30", "魚丸4", "8", "8", "", "", "1", "遊戲自動交"]])
    B.upgrade_orders_csv(_p)
    B.upgrade_orders_csv(_p)
    with open(_p, encoding="utf-8-sig", newline="") as f:
        _rows = list(csv.reader(f))
    check("舊檔案：表頭補一欄、舊列補「自動」、重跑不會再補",
          (_rows[0], _rows[1][-1], len(_rows[1])), (B.ORDERS_HEAD, "自動", len(B.ORDERS_HEAD)))

print()
if fails:
    print(f"{len(fails)} 項失敗：")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("全部通過")

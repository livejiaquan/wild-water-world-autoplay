"""城戰派兵的完整流程測試：用一個假的遊戲跑真正的 siege_bot.main()。

使用者開始前自己把鏡頭移到目標城市上，程式只點畫面正中央，不碰左側清單。

假遊戲照影片裡觀察到的行為反應點擊：
  * 地圖點左側目標 → 城市彈窗（程式不該點，點了就算錯）
  * 鏡頭還沒對準城市時按「前往」→ 只把鏡頭對準、彈窗關掉，**不會**出征畫面
    （影片 IMG_8927：5.8 秒按前往只移鏡頭，10.8 秒才出現選擇艦隊）
  * 鏡頭對準後，點畫面正中央的城市 → 彈窗；再按「前往」→ 選擇艦隊
  * 按「維修」→ 變成倒數，幾輪後修好、勾選被清掉
  * 點艦隊那一列 → 切換勾選
  * 按「出征」→ 勾選的艦隊出發、視窗關掉回到地圖（鏡頭仍在城市上）

要驗的是整條路徑接得起來，以及兩條紅線：
  **受損的艦隊絕不能被派出去；駐防中的艦隊不能被動到。**

    ./waterbot/.venv/bin/python tests/test_siege_flow.py
"""
import os
import shutil
import sys
import tempfile
import threading
import time
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "waterbot"))

import siege        # noqa: E402
import siege_bot    # noqa: E402
from siege import Fleet, SiegeScreen   # noqa: E402

W, H = 900, 1600
TARGET_AT, GO_AT, SEND_AT = (40, 400), (480, 900), (470, 1050)
CLOSE_AT = (850, 200)
CENTER_AT = (int(siege.CITY_CENTER[0] * W), int(siege.CITY_CENTER[1] * H))
ROW_Y = (300, 500, 700)


class FakeGame:
    def __init__(self, go_ever_opens=True, centred=True, near=True, panel=False):
        self.kind = "map"
        self.panel = panel            # 地圖左下角讀得到「我的艦隊」、艦隊視窗有 ✕（新流程）
        self.map_lies = False         # 地圖寫空閒，進去卻讀不到狀態
        self.blurry_title = False     # 城市彈窗的標題一直讀不清楚（她 12/11：「城市：哨塔J8」）
        self.centred = centred        # 鏡頭是否精準對準城市
        self.near = near              # 沒精準對準，但正中央還點得到城市
        self.go_ever_opens = go_ever_opens
        # 第一支：空閒但受損、還被勾著；第二支：空閒完好；第三支：駐防中
        self.f = [dict(status="idle", bar=0.60, sel=True, repair=0, sent=0),
                  dict(status="idle", bar=0.99, sel=False, repair=0, sent=0),
                  dict(status="garrison", bar=0.99, sel=False, repair=0, sent=0)]
        self.log = []
        self.lock = threading.Lock()

    def screen(self):
        with self.lock:
            for x in self.f:                       # 維修倒數，歸零就修好
                if x["repair"] > 0:
                    x["repair"] -= 1
                    if x["repair"] == 0:
                        x.update(status="idle", bar=0.99)
            if self.kind == "map":
                mf = None
                if self.panel:
                    mf = ["timer" if x["repair"] or x["status"] == "marching" else x["status"]
                          for x in self.f]
                return SiegeScreen("map", targets={"防守堡壘F2": TARGET_AT},
                                   size=(W, H), map_fleets=mf)
            if self.kind == "city":
                if self.blurry_title:
                    return SiegeScreen("city", city=None, titled=True,
                                       buttons={"進攻": GO_AT, "守軍": (300, 900)}, size=(W, H))
                return SiegeScreen("city", city="堡壘F2",
                                   buttons={"前往": GO_AT, "守軍": (300, 900)},
                                   size=(W, H))
            fleets = []
            for i, x in enumerate(self.f):
                damaged = x["status"] == "idle" and x["bar"] < 0.97
                fleets.append(Fleet(
                    index=i + 1, anchor_y=ROW_Y[i],
                    status=("timer" if x["repair"] or x["status"] == "marching"
                            else "unknown" if self.map_lies else x["status"]),
                    timer=x["repair"] or None,
                    repair_at=(620, ROW_Y[i]) if damaged else None,
                    bar=x["bar"], selected=x["sel"], tap_at=(100, ROW_Y[i])))
            return SiegeScreen("fleets", fleets=fleets, send_at=SEND_AT,
                               close_at=CLOSE_AT if self.panel else None, size=(W, H))

    def tap(self, at):
        with self.lock:
            self.log.append((self.kind, at))
            if self.kind == "map" and at == TARGET_AT:
                self.kind, self.centred = "city", False
            elif self.kind == "map" and at == CENTER_AT and (self.centred or self.near):
                self.kind = "city"
            elif self.kind == "city" and at == GO_AT:
                if self.centred and self.go_ever_opens:
                    self.kind = "fleets"
                else:                                # 只把鏡頭對準
                    self.kind, self.centred = "map", True
            elif self.kind == "fleets":
                for i, y in enumerate(ROW_Y):
                    x = self.f[i]
                    if at == (620, y):
                        x.update(repair=3, sel=False)
                    elif at == (100, y):
                        x["sel"] = not x["sel"]
                if at == CLOSE_AT and self.panel:
                    self.kind = "map"
                if at == SEND_AT:
                    for x in self.f:
                        if x["sel"]:
                            x.update(sent=x["sent"] + 1, sel=False,
                                     status="marching",
                                     damaged_when_sent=x["bar"] < 0.97)
                    self.kind = "map"                # 鏡頭仍在城市上


REAL_PLAN = siege.plan


def run(game, seconds=3.0, target=None, extra=(), ocr=None, retap=0.02, vs=None):
    """用假遊戲跑真正的 main()。回傳 (是否收工, 印出來的訊息)。"""
    tmp = tempfile.mkdtemp()
    said = []
    try:
        siege_bot.OUT = tmp
        siege_bot.STOP_FILE = os.path.join(tmp, "STOP")
        siege_bot.SETTLE = 0.02
        siege_bot.CENTRE_MISS_PAUSE = 0.1
        siege_bot.CENTRE_RETAP = retap
        siege_bot.HOLD_AFTER_LEAVE = 0.05
        # 假遊戲預設讀不到左下角「我的艦隊」（panel=False）：隔多久進去看一次縮短，
        # 這些情境要驗的是派兵本身
        siege_bot.PEEK_EVERY = 0.05
        siege_bot.signal = types.SimpleNamespace(signal=lambda *a, **k: None,
                                                 SIGINT=2)
        siege_bot.pick_window = lambda app: {"pid": 1, "wid": 1, "owner": "水世界",
                                             "title": "", "x": 0, "y": 0,
                                             "w": W, "h": H}
        siege_bot.grab = lambda win: np.zeros((H, W, 3), np.uint8)
        siege_bot.img_scale = lambda win, img: 1.0
        siege_bot.ocr = ocr or (lambda img, *a, **k: [])
        siege_bot.HOLD_PEEK = 0.02
        siege_bot.siege_vs = types.SimpleNamespace(city_points=lambda img, c: vs)
        siege_bot.covered_by = lambda *a, **k: []
        siege_bot.keep_awake = lambda: None
        siege_bot.notify = lambda *a: said.append(("通知",) + a)
        siege_bot.click_bg = lambda win, x, y, s=1.0, **k: game.tap((x, y)) or (x, y)
        siege_bot.click_front = siege_bot.click_bg
        siege.read = lambda img, items=None, ocr_fn=None, **k: game.screen()

        def fast_plan(*a, **k):                    # 等待縮短，不必真的等倒數
            act = REAL_PLAN(*a, **k)
            if act.kind == "wait":
                act.seconds = 0.02
            return act
        siege.plan = fast_plan

        sys.argv = ["siege_bot.py", "--until", "23:59", *extra]
        if target:
            sys.argv += ["--target", target]
        done = threading.Event()
        t = threading.Thread(target=lambda: (siege_bot.main(), done.set()),
                             daemon=True)
        t.start()
        done.wait(timeout=seconds)
        if not done.is_set():
            open(siege_bot.STOP_FILE, "w").close()
            done.wait(timeout=10)
        return done.is_set(), said
    finally:
        siege.plan = REAL_PLAN
        shutil.rmtree(tmp, ignore_errors=True)


fails = []


def check(name, got, want):
    ok = got == want
    print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {got}")
    if not ok:
        print(f"        預期 {want}")
        fails.append(name)


def common(game):
    f1, f2, f3 = game.f
    check("第二支（一開始就完好）被派出去", f2["sent"] >= 1, True)
    check("第一支（受損）修好後也被派出去", f1["sent"] >= 1, True)
    check("沒有任何一支在受損狀態被派出",
          any(x.get("damaged_when_sent") for x in game.f), False)
    check("駐防中的第三支從沒被點過",
          any(at in ((100, ROW_Y[2]), (620, ROW_Y[2])) for _, at in game.log), False)
    check("從沒點過左側清單", any(at == TARGET_AT for _, at in game.log), False)
    first_send = next(i for i, (k, at) in enumerate(game.log) if at == SEND_AT)
    check("第一次出征前，受損又被勾著的第一支已經送修或取消",
          any(at in ((620, ROW_Y[0]), (100, ROW_Y[0]))
              for _, at in game.log[:first_send]), True)


def taps(game, at):
    return sum(1 for _, a in game.log if a == at)


def gos_before_dialog(game):
    first = next(i for i, (k, _) in enumerate(game.log) if k == "fleets")
    return sum(1 for k, at in game.log[:first] if at == GO_AT)


print("── 鏡頭已經精準對準城市：點中央 → 前往 → 出征 ──")
game = FakeGame(centred=True)
finished, _ = run(game)
print(f"點了 {len(game.log)} 下")
check("程式有收工", finished, True)
check("第一下就是點正中央", game.log[0][1], CENTER_AT)
check("前往按一次就進出征畫面", gos_before_dialog(game), 1)
common(game)

print("\n── 鏡頭大致對準（跟影片一樣）：第一次前往只移鏡頭 ──")
game = FakeGame(centred=False, near=True)
finished, _ = run(game)
check("程式有收工", finished, True)
check("進出征畫面前按了兩次前往（跟影片一樣）", gos_before_dialog(game), 2)
common(game)

print("\n── 使用者沒把鏡頭移到城市上：正中央點不到城市 ──")
game = FakeGame(centred=False, near=False)
finished, said = run(game, seconds=1.5)
check("只點過正中央，沒亂點別的", {at for _, at in game.log}, {CENTER_AT})
check("有跳通知請人把鏡頭移回去", any("鏡頭" in s[2] for s in said if s[0] == "通知"),
      True)
check("沒有自己放棄（等使用者移好）", finished, True)   # 由測試的 STOP 檔結束

print("\n── 小視窗開得慢，太快點第二下會把它關掉：要等它開 ──")


class SlowPopup(FakeGame):
    """點城市 0.3 秒後小視窗才出來；出來之前又點一下就取消（推測的行為，12/3 那幾次）。"""
    due = None

    def screen(self):
        if self.due and time.time() >= self.due:
            self.due, self.kind = None, "city"
        return super().screen()

    def tap(self, at):
        if self.kind == "map" and at == CENTER_AT:
            self.log.append(("map", at))
            self.due = None if self.due else time.time() + 0.3
        else:
            super().tap(at)


game = SlowPopup(centred=True)
finished, said = run(game, retap=0.8)
check("第一次點完就等到小視窗，沒有多點", [at for _, at in game.log[:2]], [CENTER_AT, GO_AT])
check("有派出去", game.f[1]["sent"] >= 1, True)

print("\n── 正中央被船擋住點不開：改點 VS 下方的城市本體，通知不叫她移鏡頭 ──")
VS_LABEL, VS_BODY = (455, 820), (455, 870)


class ShipInTheWay(FakeGame):
    opens_at = VS_BODY

    def tap(self, at):
        if self.kind == "map" and at in (CENTER_AT, VS_LABEL, VS_BODY):
            self.log.append(("map", at))
            if at == self.opens_at:
                self.kind = "city"
        else:
            super().tap(at)


game = ShipInTheWay(centred=True)
finished, said = run(game, vs=(VS_LABEL, VS_BODY))
check("先點兩次正中央，再點城市本體、按前往",
      [at for _, at in game.log[:4]], [CENTER_AT, CENTER_AT, VS_BODY, GO_AT])
check("有派出去", game.f[1]["sent"] >= 1, True)
game = ShipInTheWay(centred=True)
game.opens_at = None
finished, said = run(game, seconds=1.0, vs=(VS_LABEL, VS_BODY))
check("都點不開：三個位置輪流點，不點別的", {at for _, at in game.log}, {CENTER_AT, VS_LABEL, VS_BODY})
check("通知說不用移鏡頭", ["不用移鏡頭" in s[2] for s in said if s[0] == "通知"][:1], [True])


class LateBody(ShipInTheWay):
    """第三下（城市本體）才點開，而且小視窗過了「從第一下算的 OPENING_FOR」才出現。"""
    due = first = None

    def screen(self):
        if self.due and time.time() >= self.due:
            self.due, self.kind = None, "city"
        return FakeGame.screen(self)

    def tap(self, at):
        self.first = self.first or time.time()
        super().tap(at)
        if self.kind == "city" and at == VS_BODY:
            self.kind = "map"
            self.due = max(time.time(), self.first + siege_bot.OPENING_FOR) + 0.1


saved_open = siege_bot.OPENING_FOR
siege_bot.OPENING_FOR = 1.35
game = LateBody(centred=True, panel=True)
siege_bot_peek = game.screen


def slow_peek():
    siege_bot.PEEK_EVERY = 20                      # 跟實際一樣，不會馬上又去點
    return siege_bot_peek()


game.screen = slow_peek
finished, said = run(game, seconds=3.5, retap=0.5, vs=(VS_LABEL, VS_BODY))
siege_bot.OPENING_FOR = saved_open
check("第三下才點開的小視窗也算自己開的，會按前往", taps(game, GO_AT) >= 1, True)
check("有派出去", game.f[1]["sent"] >= 1, True)
game = FakeGame(centred=True)
finished, said = run(game, vs=(VS_LABEL, VS_BODY))
check("正中央點得開就不用 VS", any(at in (VS_LABEL, VS_BODY) for _, at in game.log), False)

print("\n── 有指定目標，但正中央是別的城市 ──")
game = FakeGame(centred=True)
finished, said = run(game, seconds=1.5, target="防守堡壘E1")
check("沒按前往", any(at == GO_AT for _, at in game.log), False)
check("有跳通知", any(s[0] == "通知" for s in said), True)

print("\n── 有指定目標而且對得上 ──")
game = FakeGame(centred=True)
finished, _ = run(game, target="防守堡壘F2")
common(game)

print("\n── 壞掉的情況：前往永遠只移鏡頭、不開出征畫面 ──")
game = FakeGame(go_ever_opens=False)
finished, said = run(game, seconds=5.0)
gos = sum(1 for _, at in game.log if at == GO_AT)
print(f"點了 {len(game.log)} 下，其中前往 {gos} 次")
check("不會無限繞圈，自己停下來", finished, True)
check("前往最多按幾次就放棄", gos <= siege_bot.GO_WITHOUT_DIALOG + 1, True)
check("有跳通知請人看", any(s[0] == "通知" for s in said), True)

# ---- 留在地圖上：左下角「我的艦隊」有一支空閒中才去點城市 ----
print("\n── 留在地圖：三支都在忙，什麼都不點 ──")
game = FakeGame(panel=True)
for x in game.f:
    x.update(status="garrison", bar=0.99, sel=False)
finished, _ = run(game, seconds=1.0)
check("一下都沒點", game.log, [])

print("\n── 留在地圖：有空閒的才進去，派完回地圖就不再點 ──")
game = FakeGame(panel=True)
finished, _ = run(game)
common(game)
check("沒事做的時候沒有留在艦隊視窗裡", game.kind, "map")
check("兩支都派出去之後就不再點（最後一下是出征）", game.log[-1][1], SEND_AT)
check("出征完不會又白進去一次艦隊視窗（從沒按過 ✕）", taps(game, CLOSE_AT), 0)
check("進艦隊視窗兩次：第一次修一支派一支，第二次派修好的那支", taps(game, GO_AT), 2)

print("\n── 留在地圖：只有一支受損的空閒 → 進去按維修 → ✕ 回地圖 → 修好再進去派 ──")
game = FakeGame(panel=True)
game.f[1].update(status="garrison")
finished, _ = run(game)
order = [at for _, at in game.log]
check("按了維修", (620, ROW_Y[0]) in order, True)
check("維修後按 ✕ 回地圖（不留在視窗裡等）",
      CLOSE_AT in order and order.index(CLOSE_AT) > order.index((620, ROW_Y[0])), True)
check("修好後再進去派出去", game.f[0]["sent"], 1)
check("沒有在受損狀態被派出", any(x.get("damaged_when_sent") for x in game.f), False)
check("駐防中的兩支沒被動到", (game.f[1]["sent"], game.f[2]["sent"]), (0, 0))

print("\n── 留在地圖：使用者自己點開城市彈窗，程式不搶著按前往 ──")
game = FakeGame(panel=True)
for x in game.f:
    x.update(status="garrison", bar=0.99, sel=False)
game.kind = "city"
finished, _ = run(game, seconds=1.0)
check("沒按前往", taps(game, GO_AT), 0)

print("\n── 留在地圖：地圖寫空閒、進去卻沒有能派的 → 回地圖，不會一直開開關關 ──")
siege_bot.HOLD_NOTHING_DONE = 0.6
game = FakeGame(panel=True)
game.f[0].update(bar=0.99, sel=False)
game.map_lies = True
finished, _ = run(game, seconds=1.3)
check("有進去看、也有回地圖", (taps(game, CENTER_AT) >= 1, taps(game, CLOSE_AT) >= 1), (True, True))
check("1.3 秒內最多進去 3 次（每次隔 0.6 秒）", taps(game, CENTER_AT) <= 3, True)
check("讀不到狀態的艦隊沒被派出去", taps(game, SEND_AT), 0)

print("\n── 自己叫出來的彈窗標題讀不清楚、重讀超過 OPENING_FOR：還是要按進攻，不能卡住 ──")
saved_open, saved_max = siege_bot.OPENING_FOR, siege_bot.UNCLEAR_TITLE_MAX
# 她 12/11：重讀標題花了 8 秒，超過 OPENING_FOR。這裡讓重讀次數多到一定超過視窗
siege_bot.OPENING_FOR, siege_bot.UNCLEAR_TITLE_MAX = 0.15, 40
game = FakeGame(panel=True)
game.f[0].update(bar=0.99, sel=False)
game.f[1].update(status="garrison")
game.blurry_title = True
finished, _ = run(game, seconds=2.0)
siege_bot.OPENING_FOR, siege_bot.UNCLEAR_TITLE_MAX = saved_open, saved_max
check("按了進攻、派出去", (taps(game, GO_AT) >= 1, game.f[0]["sent"] >= 1), (True, True))

print("\n── 自己叫出來的彈窗中途被誤讀成地圖一次、又過了 OPENING_FOR：還是要按前往 ──")
# 她 12/22：彈窗開著，跑馬燈蓋過標題的那一張讀成地圖，程式就忘了彈窗是自己開的，
# 之後「前往」讀到了也不按（19:04–19:13 一支都沒派）
saved_open = siege_bot.OPENING_FOR
siege_bot.OPENING_FOR = 0.15
game = FakeGame(panel=True)
game.f[0].update(bar=0.99, sel=False)
game.f[1].update(status="garrison")
plain_screen = game.screen
popup_seen = [None, False]      # 彈窗什麼時候開的、誤讀過了沒


def misread_popup():
    siege_bot.PEEK_EVERY = 20                      # 跟實際一樣，不會馬上又去點正中央
    s = plain_screen()
    if s.kind != "city" or game.f[0]["sent"]:
        return s
    popup_seen[0] = popup_seen[0] or time.time()
    age = time.time() - popup_seen[0]
    if age > 0.3 and not popup_seen[1]:            # 跑馬燈那一張：讀成地圖、左下角讀不到
        popup_seen[1] = True
        return SiegeScreen("map", size=(W, H))
    if age < 0.5:                                  # 「前往」還讀不到，拖過 OPENING_FOR
        s.buttons = {"守軍": (300, 900)}
    return s


game.screen = misread_popup
finished, _ = run(game, seconds=2.0)
siege_bot.OPENING_FOR = saved_open
check("中途真的有誤讀過一張", popup_seen[1], True)
check("按了前往、派出去", (taps(game, GO_AT) >= 1, game.f[0]["sent"] >= 1), (True, True))

print("\n── 自己叫出來的彈窗關掉之後，使用者再開的彈窗不搶著按 ──")
saved_open = siege_bot.OPENING_FOR
siege_bot.OPENING_FOR = 0.15
game = FakeGame(panel=True)
game.f[0].update(bar=0.99, sel=False)
game.f[1].update(status="garrison")
plain_screen2 = game.screen
t0 = [None]


def closed_then_user():
    s = plain_screen2()
    if s.kind == "city" and t0[0] is None:
        t0[0] = time.time()
        s.buttons = {"守軍": (300, 900)}
        return s
    if t0[0] is None:
        return s
    if time.time() - t0[0] < 0.3:                  # 彈窗關掉、回到讀得到左下角的地圖
        return SiegeScreen("map", size=(W, H), map_fleets=["timer", "garrison", "garrison"])
    return SiegeScreen("city", city="堡壘F2", buttons={"前往": GO_AT}, size=(W, H))


game.screen = closed_then_user
finished, _ = run(game, seconds=1.2)
siege_bot.OPENING_FOR = saved_open
check("沒按前往", taps(game, GO_AT), 0)

print("\n── 讀不到「我的艦隊」那一排：隔一陣子進去看一次，不會整場不派 ──")
game = FakeGame(panel=True)
real_screen = game.screen
def no_panel():
    s = real_screen()
    s.map_fleets = None
    return s
game.screen = no_panel
finished, _ = run(game)
check("完好的第二支還是有派出去", game.f[1]["sent"] >= 1, True)
check("沒有在受損狀態被派出", any(x.get("damaged_when_sent") for x in game.f), False)

print("\n── --wait-in-dialog：舊的做法，三支都在忙也進艦隊視窗裡等 ──")
game = FakeGame(panel=True)
for x in game.f:
    x.update(status="garrison", bar=0.99, sel=False)
finished, _ = run(game, seconds=1.0, extra=("--wait-in-dialog",))
check("進了艦隊視窗、沒有按 ✕", (game.kind, taps(game, CLOSE_AT)), ("fleets", 0))

print()

print("\n── 跳出要花鑽石的視窗：不點、不收工，消失後才繼續 ──")
game = FakeGame(centred=True)
# 每張截圖讀到什麼：先 3 張有「花費」，第 4 張 OCR 漏讀，再 2 張有，之後就消失
seq = [True, True, True, False, True, True]
frame = [0]


def cost_ocr(img, *a, **k):
    hit = frame[0] < len(seq) and seq[frame[0]]
    frame[0] += 1
    with game.lock:
        game.log.append(("ocr", hit))
    return [("花費30鑽石加速行軍", W // 2, H // 2, 1.0)] if hit else []


finished, said = run(game, ocr=cost_ocr)
taps = [i for i, (k, _) in enumerate(game.log) if k != "ocr"]
last_cost = max(i for i, e in enumerate(game.log) if e == ("ocr", True))
clean_before_tap = sum(1 for e in game.log[last_cost:taps[0]] if e == ("ocr", False)) if taps else 0
check("看到「花費」那段時間一下都沒點（包括 OCR 漏讀的那一張）", taps[0] > last_cost, True)
check(f"字消失後連續 {siege_bot.HOLD_CLEAR} 張都沒看到才開始點",
      clean_before_tap >= siege_bot.HOLD_CLEAR, True)
check("只發一次通知（漏讀一張不重發）",
      sum(1 for s in said if s[0] == "通知" and "花費" in s[2]), 1)
check("之後照常派兵", game.f[1]["sent"] >= 1, True)

if fails:
    print(f"{len(fails)} 個失敗：", fails)
    print("點擊順序：", game.log)
    sys.exit(1)
print("全部通過。")

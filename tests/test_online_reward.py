"""城戰在線獎勵的測試。

前半：真實畫面（低解析度實機錄影 IMG_8939 擷取）的判讀。
  * lowres_war_panel   第 1 檔已領（勾勾），第 2 檔金圈、沒勾、沒倒數 = 可以領
  * lowres_war_panel2  第 2 檔領完，第 3 檔倒數 00:03:31
  * lowres_map_on_city / map_target_list  地圖上方「城戰」圖示（兩種解析度）
後半：用假遊戲跑真正的 siege_bot.main()，看領獎和派兵能不能一起跑、
     點寶箱沒反應時會不會卡住。

    ./waterbot/.venv/bin/python tests/test_online_reward.py
"""
import os
import shutil
import sys
import tempfile
import threading
import time
import types

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "waterbot"))

import siege        # noqa: E402
import siege_bot    # noqa: E402
from siege import Fleet, OnlineReward, SiegeScreen   # noqa: E402

FIX = os.path.join(HERE, "fixtures", "siege")
fails = []


def check(name, got, want):
    ok = got == want
    print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {got}")
    if not ok:
        print(f"        預期 {want}")
        fails.append(name)


def near(p, frac, w, h, tol=0.03):
    return (p is not None and abs(p[0] / w - frac[0]) < tol
            and abs(p[1] / h - frac[1]) < tol)


def load(name):
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    return img, siege.read(img, want_list=False)


print("── 真實畫面判讀 ──")
img, s = load("lowres_war_panel")
h, w = img.shape[:2]
check("面板1：認得出是城市爭奪戰面板", s.kind, "panel")
check("面板1：讀到在線獎勵那一排", s.online.found, True)
check("面板1：看得到 1 個已領", s.online.claimed, 1)
# 第 2 個寶箱目視中心約在 (0.37, 0.58)
check("面板1：可以領的是第 2 個寶箱", near(s.online.ready_at, (0.37, 0.58), w, h), True)
check("面板1：沒有倒數", s.online.wait, None)
a = siege.plan(s, None, centre_only=True)
check("面板1：點寶箱，不是關面板", a.why, "城戰在線獎勵可以領了，點寶箱")

img, s = load("lowres_war_panel2")
h, w = img.shape[:2]
check("面板2：沒有可以領的", s.online.ready_at, None)
check("面板2：倒數 00:03:31 = 211 秒", s.online.wait, 211)
check("面板2：被捲到左邊只剩半個的不算", s.online.claimed, 1)
a = siege.plan(s, None, centre_only=True)
check("面板2：關面板", a.why, "城市爭奪戰面板，按右上角 ✕ 關掉")
check("面板2：點的是右上角 ✕", near(a.at, (0.88, 0.20), w, h), True)

for name in ("lowres_map_on_city", "map_target_list"):
    img, s = load(name)
    h, w = img.shape[:2]
    check(f"{name}：是地圖", s.kind, "map")
    # 「城戰」圖示目視在 (0.32, 0.14)，字在 (0.32, 0.16)
    check(f"{name}：找到城戰圖示", near(s.war_icon, (0.32, 0.14), w, h), True)
    a = siege.plan(s, None, centre_only=True, open_panel=True)
    check(f"{name}：該看獎勵時點城戰圖示", a.at, s.war_icon)
    a = siege.plan(s, None, centre_only=True, open_panel=False)
    check(f"{name}：還沒到時間就照常點正中央", a.why.startswith("鏡頭已經在城市上"), True)

img, s = load("lowres_reward")
check("恭喜獲得畫面還是點空白處關掉", siege.plan(s, None).why, "獎勵畫面，點空白處關掉")

# 其他畫面不能被當成在線獎勵
for name in ("city_popup", "fleets_idle_full"):
    img, s = load(name)
    check(f"{name}：沒有在線獎勵、沒有城戰圖示", (s.online, s.war_icon), (None, None))


# ------------------------------------------------------------ 流程
W, H = 900, 1600
CENTER_AT = (int(siege.CITY_CENTER[0] * W), int(siege.CITY_CENTER[1] * H))
ICON_AT, CHEST_AT, CLOSE_AT, REWARD_CLOSE = (290, 220), (330, 930), (790, 320), (450, 1300)
PANEL_GO = (450, 1250)        # 面板最下面那顆大「前往」，程式絕不能點
GO_AT, SEND_AT = (480, 900), (470, 1050)


class FakeGame:
    """地圖 ↔ 城市彈窗 ↔ 出征，加上城市爭奪戰面板和恭喜獲得。

    在線獎勵照數值表的規則：領完一檔，下一檔從那時開始倒數（這裡縮短成 gap 秒）。"""

    def __init__(self, stages=7, gap=0.6, chest_works=True, ready_first=True,
                 icon_works=True, live_panel=True):
        self.kind = "map"
        self.live_panel = live_panel   # False：面板開著時倒數和寶箱都不會更新，要關掉重開
        self.opened_at = time.time()
        self.icon_works = icon_works
        self.stages, self.gap, self.chest_works = stages, gap, chest_works
        self.claimed = 0
        self.ready_from = time.time() if ready_first else float("inf")
        self.sent = 0
        self.fleet_ready = True
        self.log = []
        self.lock = threading.Lock()

    def online(self):
        if self.claimed >= self.stages or self.ready_from == float("inf"):
            return OnlineReward(found=True, claimed=self.claimed)
        now = time.time() if self.live_panel else self.opened_at
        left = self.ready_from - now
        if left <= 0:
            return OnlineReward(found=True, ready_at=CHEST_AT, claimed=self.claimed)
        return OnlineReward(found=True, claimed=self.claimed, wait=max(0, int(left)))

    def screen(self):
        with self.lock:
            if self.kind == "map":
                return SiegeScreen("map", war_icon=ICON_AT, size=(W, H))
            if self.kind == "panel":
                return SiegeScreen("panel", close_at=CLOSE_AT, online=self.online(),
                                   size=(W, H))
            if self.kind == "reward":
                return SiegeScreen("reward", close_at=REWARD_CLOSE, size=(W, H))
            if self.kind == "city":
                return SiegeScreen("city", city="堡壘F2", buttons={"前往": GO_AT},
                                   size=(W, H))
            f = Fleet(index=1, anchor_y=300, status="idle" if self.fleet_ready else "timer",
                      timer=None if self.fleet_ready else 30, bar=0.99,
                      selected=self.fleet_ready, tap_at=(100, 300))
            return SiegeScreen("fleets", fleets=[f], send_at=SEND_AT, size=(W, H))

    def tap(self, at):
        with self.lock:
            self.log.append((self.kind, at))
            if self.kind == "map" and at == ICON_AT:
                if self.icon_works:
                    self.kind = "panel"
                    self.opened_at = time.time()
            elif self.kind == "map" and at == CENTER_AT:
                self.kind = "city"
            elif self.kind == "city" and at == GO_AT:
                self.kind = "fleets"
            elif self.kind == "fleets" and at == SEND_AT:
                self.sent += 1
                self.kind = "map"
            elif self.kind == "panel" and at == CLOSE_AT:
                self.kind = "map"
            elif self.kind == "panel" and at == CHEST_AT and self.chest_works:
                if self.online().ready_at:
                    self.claimed += 1
                    self.ready_from = time.time() + self.gap
                    self.kind = "reward"
            elif self.kind == "reward" and at == REWARD_CLOSE:
                self.kind = "panel"            # 恭喜獲得關掉後回到面板
                self.opened_at = time.time()


REAL_PLAN = siege.plan
SHOTS = {}   # 上一次 run() 存下的截圖：{標籤: [檔名]}


def run(game, seconds, extra=()):
    tmp = tempfile.mkdtemp()
    said = []
    try:
        siege_bot.OUT = tmp
        siege_bot.STOP_FILE = os.path.join(tmp, "STOP")
        siege_bot.PAUSE_FILE = os.path.join(tmp, "PAUSE")
        siege_bot.SETTLE = 0.02
        siege_bot.PEEK_EVERY = siege_bot.HOLD_AFTER_LEAVE = 0.05   # 這裡驗的是領獎，派兵不要被拖慢
        siege_bot.MAX_TAPS_PER_MIN = 10_000   # 假遊戲點很快，不要被每分鐘上限擋住
        siege_bot.REWARD_RECHECK = 0.3
        siege_bot.REWARD_OPEN_RETRY = 0.3
        siege_bot.REWARD_OPEN_WAIT = 0.1
        siege_bot.PANEL_STALE = 0.3
        siege_bot.signal = types.SimpleNamespace(signal=lambda *a, **k: None, SIGINT=2)
        siege_bot.pick_window = lambda app: {"pid": 1, "wid": 1, "owner": "水世界",
                                             "title": "", "x": 0, "y": 0, "w": W, "h": H}
        siege_bot.grab = lambda win: np.zeros((H, W, 3), np.uint8)
        siege_bot.img_scale = lambda win, img: 1.0
        siege_bot.ocr = lambda img, *a, **k: []
        siege_bot.covered_by = lambda *a, **k: []
        siege_bot.keep_awake = lambda: None
        siege_bot.notify = lambda *a, **k: said.append(("通知",) + a)
        siege_bot.click_bg = lambda win, x, y, s=1.0, **k: game.tap((x, y)) or (x, y)
        siege_bot.click_front = siege_bot.click_bg
        siege.read = lambda img, items=None, ocr_fn=None, **k: game.screen()

        def fast_plan(*a, **k):
            act = REAL_PLAN(*a, **k)
            if act.kind == "wait":
                act.seconds = 0.02
            return act
        siege.plan = fast_plan
        sys.argv = ["siege_bot.py", "--until", "23:59", *extra]
        done = threading.Event()
        t = threading.Thread(target=lambda: (siege_bot.main(), done.set()), daemon=True)
        t.start()
        done.wait(timeout=seconds)
        if not done.is_set():
            open(siege_bot.STOP_FILE, "w").close()
            done.wait(timeout=10)
        SHOTS.clear()
        for f in os.listdir(os.path.join(tmp, "shots")):
            SHOTS.setdefault(f.rsplit("_", 2)[0], []).append(f)
        return done.is_set(), said
    finally:
        siege.plan = REAL_PLAN
        shutil.rmtree(tmp, ignore_errors=True)


def taps(game, at):
    return sum(1 for _, a in game.log if a == at)


print("\n── 流程：開始就領第 1 檔，之後倒數到了再領，中間照常派兵 ──")
game = FakeGame(stages=7, gap=0.6)
finished, _ = run(game, seconds=4.0)
print(f"點了 {len(game.log)} 下，領了 {game.claimed} 檔，派了 {game.sent} 次")
check("程式有收工", finished, True)
check("第一下就是打開城戰面板", game.log[0][1], ICON_AT)
check("領了不只一檔（倒數到了會回來領）", game.claimed >= 2, True)
check("中間有照常派兵", game.sent >= 3, True)
check("從沒點過面板最下面的大「前往」", taps(game, PANEL_GO), 0)
check("倒數還沒到時不會一直開面板（開面板次數 ≤ 領的檔數 + 2）",
      taps(game, ICON_AT) <= game.claimed + 2, True)

print("\n── 7 檔都領完：不再打開面板 ──")
game = FakeGame(stages=2, gap=0.1)
finished, _ = run(game, seconds=4.0)
opens = taps(game, ICON_AT)
print(f"開了 {opens} 次面板，領了 {game.claimed} 檔，派了 {game.sent} 次")
check("兩檔都領到", game.claimed, 2)
check("領完之後最多再開 REWARD_EMPTY_MAX 次就停", opens <= 2 + siege_bot.REWARD_EMPTY_MAX, True)
check("之後一直在派兵", game.sent >= 5, True)

print("\n── 壞掉的情況：寶箱點了沒反應（認錯寶箱） ──")
game = FakeGame(chest_works=False)
finished, said = run(game, seconds=3.0)
chest = taps(game, CHEST_AT)
opens = taps(game, ICON_AT)
print(f"點寶箱 {chest} 次、開面板 {opens} 次、派了 {game.sent} 次")
check("程式有收工", finished, True)
check("每次開面板最多點 REWARD_TAP_MAX 次寶箱",
      chest <= opens * siege_bot.REWARD_TAP_MAX, True)
check("沒有卡在面板上，有回去派兵", game.sent >= 3, True)

print("\n── 壞掉的情況：點城戰圖示打不開面板 ──")
game = FakeGame(icon_works=False)
finished, said = run(game, seconds=3.0)
print(f"點城戰圖示 {taps(game, ICON_AT)} 次、派了 {game.sent} 次")
check("程式有收工", finished, True)
check(f"打不開 {siege_bot.REWARD_OPEN_FAILS} 次就不再點城戰圖示",
      taps(game, ICON_AT), siege_bot.REWARD_OPEN_FAILS)
check("派兵照常", game.sent >= 3, True)
check("有通知使用者", any("打不開" in str(x) for x in said), True)

print("\n── --no-online-reward：完全不碰面板 ──")
game = FakeGame()
finished, _ = run(game, seconds=1.5, extra=("--no-online-reward",))
check("沒點過城戰圖示", taps(game, ICON_AT), 0)
check("照常派兵", game.sent >= 1, True)

print("\n── 只領獎勵（--reward-only）：領完就收工，完全不派兵 ──")
game = FakeGame(stages=3, gap=0.2)
t0 = time.time()
finished, said = run(game, seconds=8.0, extra=("--reward-only",))
print(f"點了 {len(game.log)} 下，領了 {game.claimed} 檔，派了 {game.sent} 次，"
      f"{time.time() - t0:.1f} 秒")
check("三檔都領到", game.claimed, 3)
check("沒派兵", game.sent, 0)
check("沒點過正中央的城市", taps(game, CENTER_AT), 0)
check("沒按過前往", taps(game, GO_AT), 0)
check("領完自己收工（沒等到 STOP 檔）", time.time() - t0 < 7.5, True)
check("收工有通知", any("領完" in str(x) for x in said), True)
check("判定領完時有存面板截圖", len(SHOTS["siege_reward_done"]), 1)
last_chest = max(i for i, (k, a) in enumerate(game.log) if a == CHEST_AT)
check("三檔之間停在面板上等，沒按 ✕ 關面板",
      sum(1 for k, a in game.log[:last_chest] if k == "panel" and a == CLOSE_AT), 0)
check("三檔之間只打開過一次面板", taps(game, ICON_AT) - sum(
    1 for k, a in game.log[last_chest:] if a == ICON_AT), 1)
check("確認領完是重開面板讀的（領完後重開 REWARD_EMPTY_MAX - 1 次）",
      sum(1 for k, a in game.log[last_chest:] if a == ICON_AT), siege_bot.REWARD_EMPTY_MAX - 1)

print("\n── 只領獎勵：面板開著不會自己更新 → 倒數到了關掉重開 ──")
game = FakeGame(stages=3, gap=0.2, live_panel=False)
t0 = time.time()
finished, said = run(game, seconds=8.0, extra=("--reward-only",))
print(f"點了 {len(game.log)} 下，領了 {game.claimed} 檔，開了 {taps(game, ICON_AT)} 次面板，"
      f"{time.time() - t0:.1f} 秒")
check("三檔都領到", game.claimed, 3)
check("有關掉重開（開面板不只一次）", taps(game, ICON_AT) >= 3, True)
check("領完自己收工", time.time() - t0 < 7.5, True)

print("\n── 只領獎勵：面板打不開就收工 ──")
game = FakeGame(icon_works=False)
t0 = time.time()
finished, said = run(game, seconds=6.0, extra=("--reward-only",))
check("點城戰圖示的次數有上限", taps(game, ICON_AT), siege_bot.REWARD_OPEN_FAILS)
check("自己收工", time.time() - t0 < 5.5, True)
check("沒派兵", (game.sent, taps(game, CENTER_AT)), (0, 0))

print("\n── 只領獎勵：艦隊視窗按 ✕、城市彈窗不按 ──")
f = Fleet(index=1, anchor_y=300, status="idle", bar=0.99, selected=False, tap_at=(100, 300))
s = SiegeScreen("fleets", fleets=[f], send_at=SEND_AT, close_at=CLOSE_AT, size=(W, H))
check("艦隊視窗：按 ✕", siege.plan(s, None, reward_only=True).at, CLOSE_AT)
f.repair_at = (600, 300)
check("受損也不按維修", siege.plan(s, None, reward_only=True).at, CLOSE_AT)
s = SiegeScreen("city", city="堡壘F2", buttons={"前往": GO_AT}, size=(W, H))
check("城市彈窗：不按前往", siege.plan(s, None, reward_only=True, may_open=True).kind, "wait")
s = SiegeScreen("map", war_icon=ICON_AT, size=(W, H))
check("地圖：倒數沒到就等", siege.plan(s, None, centre_only=True, reward_only=True).kind, "wait")
check("地圖：時間到點城戰圖示",
      siege.plan(s, None, centre_only=True, open_panel=True, reward_only=True).at, ICON_AT)

print()
if fails:
    print(f"{len(fails)} 個失敗：", fails)
    sys.exit(1)
print("全部通過。")

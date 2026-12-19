"""裝備廠鍛造主程式的流程測試：用假的遊戲（記住材料數、點了什麼就換畫面）跑整個迴圈。

畫面判讀另外在 test_forge.py 用真實截圖測；這裡測的是主程式怎麼接起來：
按開始 → 等鍛造 → 關恭喜獲得 → 不夠了換卡 → 分頁做完換分頁 → 全部做完收工，
還有點錯、沒反應、快速兌換勾起來時會不會停。

    ./waterbot/.venv/bin/python tests/test_forge_flow.py
"""
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "waterbot"))

import forge          # noqa: E402
import forge_bot      # noqa: E402
from forge import Card, View   # noqa: E402

fails = []
TABS = {"槍械": (100, 100), "防具": (300, 100), "兵刃": (500, 100)}
CARD_X = {"藍": 100, "紫": 250, "橙": 400, "紅": 550}
START, CLOSE, SPEED = (300, 900), (300, 1500), (300, 900)


def check(name, got, want):
    ok = got == want
    print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {got}")
    if not ok:
        print(f"        預期 {want}")
        fails.append(name)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s


class Game:
    """假的裝備廠。click() 依位置改變狀態。"""

    def __init__(self, mats, gold=2_000_000, quick="off", dead_start=False):
        self.mats = dict(mats)          # (分頁, 品質) → 持有數
        self.tab, self.tier = "槍械", "藍"
        self.screen = "idle"
        self.gold, self.quick, self.dead_start = gold, quick, dead_start
        self.forge_reads = 0
        self.clicks, self.made = [], []
        self.bad = []                   # 點到不該點的地方

    def view(self):
        if self.screen == "reward":
            return View(kind="reward", close=CLOSE)
        cards = [Card(t, self.mats.get((self.tab, t), 0), forge.NEED_OF[t], (CARD_X[t], 500))
                 for t in forge.TIERS]
        v = View(kind="idle" if self.screen == "idle" else "forging", tab=self.tab,
                 tabs=dict(TABS), cards=cards, tier=self.tier,
                 have=self.mats.get((self.tab, self.tier), 0), gold=self.gold, quick=self.quick)
        if self.screen == "idle":
            v.start = START
        else:
            v.timer = 1
            self.forge_reads += 1
            if self.forge_reads >= 2:   # 看過兩張鍛造中就好了
                self.screen = "reward"
        return v

    def near(self, p, q):
        return abs(p[0] - q[0]) <= 10 and abs(p[1] - q[1]) <= 10

    def click(self, win, x, y, scale=1.0):
        self.clicks.append((x, y))
        if self.screen == "reward":
            if self.near((x, y), CLOSE):
                self.screen = "idle"
            else:
                self.bad.append(("恭喜獲得時點錯", x, y))
            return
        if self.screen == "forging":
            self.bad.append(("鍛造中還點（可能點到加速）", x, y))
            return
        for name, p in TABS.items():
            if self.near((x, y), p):
                self.tab, self.tier = name, "藍"
                return
        for t, cx in CARD_X.items():
            if self.near((x, y), (cx, 500)):
                self.tier = t
                return
        if self.near((x, y), START):
            if self.dead_start:
                return
            have = self.mats.get((self.tab, self.tier), 0)
            need = forge.NEED_OF[self.tier]
            if have < need:
                self.bad.append(("材料不夠還按開始（會用通用材料）", self.tab, self.tier))
                return
            self.mats[(self.tab, self.tier)] = have - need
            self.gold -= forge.COSTS[self.tier]
            self.made.append((self.tab, self.tier))
            self.screen, self.forge_reads = "forging", 0
            return
        self.bad.append(("點到空的地方", x, y))


def run(game, argv):
    clock = Clock()
    out = tempfile.mkdtemp()
    patches = {
        "pick_window": lambda app: {"x": 0, "y": 0, "w": 800, "h": 1600, "wid": 1, "pid": 1},
        "grab": lambda win: np.zeros((10, 10, 3), np.uint8),
        "img_scale": lambda win, img: 1.0,
        "ocr": lambda img: [],
        "covered_by": lambda *a: [],
        "click_bg": game.click,
        "click_front": game.click,
        "notify": lambda *a, **k: None,
        "keep_awake": lambda: None,
        "OUT": out,
        "STOP_FILE": os.path.join(out, "STOP"),
        "PAUSE_FILE": os.path.join(out, "PAUSE"),
        "time": clock,
    }
    saved = {k: getattr(forge_bot, k) for k in patches}
    saved_read = forge_bot.forge.read
    for k, val in patches.items():
        setattr(forge_bot, k, val)
    forge_bot.forge.read = lambda img, items: game.view()
    old_argv = sys.argv
    sys.argv = ["forge_bot.py", *argv]
    forge_bot.running = True
    try:
        code = forge_bot.main()
    finally:
        sys.argv = old_argv
        forge_bot.forge.read = saved_read
        for k, val in saved.items():
            setattr(forge_bot, k, val)
    log = open(next(os.path.join(dp, f) for dp, _, fs in os.walk(out) for f in fs
                    if f.endswith(".log") or f.endswith(".txt")), encoding="utf-8").read()
    return code, log


# 1. 正常：槍械藍 100（2 件）、紫 200（1 件）；防具橙 450（1 件）；兵刃都不夠
g = Game({("槍械", "藍"): 100, ("槍械", "紫"): 200, ("防具", "橙"): 450, ("兵刃", "藍"): 39})
code, log = run(g, [])
check("正常：做出來的", g.made, [("槍械", "藍"), ("槍械", "藍"), ("槍械", "紫"), ("防具", "橙")])
check("正常：剩下的材料都不夠一份",
      all(have < forge.NEED_OF[t] for (tab, t), have in g.mats.items()), True)
check("正常：沒點錯地方", g.bad, [])
check("正常：收工原因", (code, "全部做完" in log), (0, True))

# 2. 快速兌換勾起來：一件都不做
g = Game({("槍械", "藍"): 100}, quick="on")
code, log = run(g, [])
check("快速兌換勾起來：不做", (g.made, g.clicks), ([], []))
check("快速兌換勾起來：說明原因", "快速兌換" in log, True)

# 3. 按開始都沒反應：試 3 次就停，不會一直按
g = Game({("槍械", "藍"): 100}, dead_start=True)
code, log = run(g, [])
check("按開始沒反應：最多按 3 次", (len(g.clicks), code), (3, 1))

# 4. 金幣要留 1,995,000：做一件藍（2000）就會低於 → 一件都不做
g = Game({("槍械", "藍"): 100}, gold=2_000_000)
code, log = run(g, ["--keep-gold", "1995000"])
check("金幣保留：不做", g.made, [])

# 5. 只做紫、只做兵刃
g = Game({("槍械", "紫"): 400, ("兵刃", "藍"): 80, ("兵刃", "紫"): 320})
code, log = run(g, ["--tabs", "兵刃", "--tiers", "紫"])
check("只做兵刃紫", g.made, [("兵刃", "紫"), ("兵刃", "紫")])
check("只做兵刃紫：沒點錯地方", g.bad, [])

# 6. 試跑：一下都不點
g = Game({("槍械", "藍"): 100})
code, log = run(g, ["--dry-run"])
check("試跑：沒點任何東西", (g.clicks, "乾跑模式" in log), ([], True))

print()
if fails:
    print(f"{len(fails)} 個失敗：")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("全部通過。")

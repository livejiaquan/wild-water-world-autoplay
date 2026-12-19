"""裝備廠鍛造：看畫面（read）、決定下一步（plan）。不碰視窗、不點東西，方便拿錄影測。

畫面（她 12/20 的錄影，國際服繁中，鍛造等級 50 滿級）：
  上方「鍛造等級50 ── 自動鍛造□」
  三個分頁「槍械材料／防具材料／兵刃材料」
  四張材料卡（藍／紫／橙／紅），卡片下緣寫「持有/需要」，例如 1262/40、736/160、1083/400、0/800
  「隨機產出」
  選中那張卡的材料列：「稀有槍械材料 □快速兌換 [2861 兌換]」，下面一條「1262/40」
  「00:30:00」（表定時間）「開始鍛造 2000」（花的金幣）
鍛造中：材料列變成倒數「00:00:01」，按鈕變成「加速」。滿級實際約 2 秒就好。
做好：跳「恭喜獲得 魚叉槍 … 點擊空白區域關閉」，點掉就回到鍛造畫面，材料少了一份。

絕對不點：加速、快速兌換、兌換、自動鍛造（她沒有月卡）。
只在「自己的材料 ≥ 需要」時才按開始鍛造，所以不會用到通用材料（兌換箱裡的那些）。
"""
from dataclasses import dataclass, field
import re

import numpy as np

TABS = ("槍械", "防具", "兵刃")
TIERS = ("藍", "紫", "橙", "紅")
# 需要量 → 品質。配方表（BuildingEquipMakeCfg）四種品質的材料需要量剛好都不一樣
NEEDS = {40: "藍", 160: "紫", 400: "橙", 800: "紅"}
NEED_OF = {t: n for n, t in NEEDS.items()}
# 沒在做的時候，材料列下面寫的是表定時間；四種品質也各不相同。
# 材料列的「576/160」偶爾被讀成「576/1C」，這時靠它認出選中的是哪一種。
IDLE_TIMES = {"00:30:00": "藍", "02:00:00": "紫", "06:00:00": "橙", "12:00:00": "紅"}
# 每次花的金幣（配方表；藍 2000、紫 10K 跟她的畫面一致）。按鈕上的數字會被
# 金幣圖示干擾讀成 2900、2200，所以金幣檢查用這張表，不用讀到的數字。
COSTS = {"藍": 2000, "紫": 10_000, "橙": 100_000, "紅": 500_000}

# 出現就停下來：要花錢、資源不夠、帳號出事、或跳出要確認的視窗。
# 「加速」是鍛造中按鈕本身的字，不在這裡（只是永遠不點它）。
HALT_WORDS = ("不足", "花費", "花费", "消耗", "購買", "购买", "立即完成", "使用鑽石",
              "使用钻石", "其他設備", "其他设备", "重啟遊戲", "重启游戏", "確認", "确认",
              "已滿", "已满", "上限")
BENIGN_PARTS = ("加速器", "已滿級", "已满级")   # 「鍛造等級50 已滿級」是正常畫面


def norm(s):
    return re.sub(r"[^一-鿿0-9A-Za-z/:.]", "", s or "")


def number(s):
    """「2000」「10K」「1.66M」→ 整數。讀不懂回 None。"""
    s = (s or "").upper().replace(",", "")
    s = re.sub(r"^[LI](?=\.)", "1", s)          # 「1.66M」常被讀成「L.66M」
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([KMB]?)", s)
    if not m:
        return None
    return int(round(float(m.group(1)) * {"": 1, "K": 1e3, "M": 1e6, "B": 1e9}[m.group(2)]))


def ratio(s):
    """「1262/40」→ (1262, 40)。需要量不是四種之一就不算（避免把別的分數當成材料）。"""
    m = re.fullmatch(r"(\d+)/(\d+)", norm(s))
    if not m:
        return None
    have, need = int(m.group(1)), int(m.group(2))
    return (have, need) if need in NEEDS else None


def clock(s):
    """文字裡的「00:30:00」那段；沒有就回 None。"""
    m = re.search(r"\d\d:\d\d:\d\d", s or "")
    return m[0] if m else None


def game_columns(img):
    """遊戲畫面左右範圍：中段亮著的欄裡最長的一段（兩邊黑邊、1 像素的視窗框線都不算）。"""
    h, w = img.shape[:2]
    lit = (img[int(h * .2):int(h * .9)].max(axis=2) > 25).mean(axis=0) > .3
    runs, start = [], None
    for x, on in enumerate([*lit, False]):
        if on and start is None:
            start = x
        elif not on and start is not None:
            runs.append((start, x - 1))
            start = None
    best = max(runs, key=lambda r: r[1] - r[0], default=(0, w - 1))
    return best if best[1] - best[0] > w * .3 else (0, w - 1)


@dataclass
class Card:
    tier: str
    have: int
    need: int
    at: tuple | None = None      # 點這裡選卡（卡片下緣數字往上一點）

    @property
    def enough(self):
        return self.have >= self.need


@dataclass
class View:
    kind: str = "unknown"          # idle（可以按開始鍛造）/ forging / reward / unknown
    tab: str | None = None         # 目前分頁（從材料列名稱看）
    tabs: dict = field(default_factory=dict)       # 分頁名 → 位置
    cards: list = field(default_factory=list)      # 這個分頁讀得到的卡
    tier: str | None = None        # 選中的是哪種品質
    have: int | None = None        # 選中的材料有幾個
    material: str = ""             # 選中的材料名稱，例如「稀有槍械材料」
    start: tuple | None = None     # 開始鍛造按鈕
    gold: int | None = None        # 上方金幣（顯示到小數兩位，例如 1.66M）
    timer: int | None = None       # 鍛造中的倒數（秒）
    close: tuple | None = None     # 「點擊空白區域關閉」
    quick: str = "?"               # 快速兌換：off / on / ?（找不到或看不清）
    halt: str = ""                 # 看到要停下來的字
    unit: float = 1.0              # 遊戲畫面寬 / 1000

    @property
    def selected(self):
        if self.tier is None:
            return None
        card = next((c for c in self.cards if c.tier == self.tier), None)
        have = self.have if self.have is not None else card.have if card else None
        return None if have is None else Card(self.tier, have, NEED_OF[self.tier])

    def summary(self):
        if self.kind == "reward":
            return "恭喜獲得"
        if self.kind == "unknown":
            return "看不懂" + (f"（{self.halt}）" if self.halt else "")
        cards = " ".join(f"{c.tier}{c.have}/{c.need}" for c in self.cards)
        s = f"{'鍛造中' if self.kind == 'forging' else '鍛造畫面'} {self.tab}[{cards}]"
        sel = self.selected
        if sel:
            s += f" 選{sel.tier}{sel.have}"
        if self.kind == "idle":
            s += f" 快速兌換={self.quick}"
        if self.timer is not None:
            s += f" 倒數{self.timer}s"
        if self.halt:
            s += f" 停（{self.halt}）"
        return s


def checkbox(img, label, unit):
    """「快速兌換」左邊那個方框有沒有勾。找細黑框，框裡跟底色一樣就是沒勾。"""
    import cv2
    _, cx, cy, _ = label
    x0, y0 = max(0, int(cx - 140 * unit)), max(0, int(cy - 45 * unit))
    crop = img[y0:int(cy + 45 * unit), x0:int(cx - 10 * unit)]
    if crop.size == 0:
        return "?"
    dark = (crop.max(axis=2) < 90).astype(np.uint8)
    stats = cv2.connectedComponentsWithStats(dark)[2][1:]
    boxes = [s for s in stats if 30 * unit < s[2] < 65 * unit and 30 * unit < s[3] < 65 * unit
             and .75 < s[2] / s[3] < 1.33]
    if len(boxes) != 1:
        return "?"
    x, y, w, h, _ = boxes[0]
    m = max(4, int(w * .18))
    inner = crop[y + m:y + h - m, x + m:x + w - m].astype(int)
    if inner.size == 0:
        return "?"
    base = np.median(inner.reshape(-1, 3), axis=0)
    differs = (np.abs(inner - base).max(axis=2) > 40).mean()
    return "off" if differs < .03 else "on"


def read(img, items):
    """items 是 ocr() 的輸出 [(文字, x, y, 信心)]，座標是 img 的像素。"""
    gx0, gx1 = game_columns(img)
    unit = (gx1 - gx0) / 1000
    v = View(unit=unit)
    texts = [(norm(t), x, y, c) for t, x, y, c in items]

    def find(*keys, exact=False):
        hits = [it for it in texts for k in keys if (it[0] == k if exact else k in it[0])]
        return max(hits, key=lambda it: it[3]) if hits else None

    whole = "".join(t for t, *_ in texts)
    for b in BENIGN_PARTS:
        whole = whole.replace(b, "")
    v.halt = next((word for word in HALT_WORDS if word in whole), "")

    close = find("點擊空白區域關閉", "点击空白区域关闭")
    if close:
        v.kind = "reward"
        v.close = (close[1], close[2])
        return v

    level = find("鍛造等級", "锻造等级")
    if not level:
        return v
    for t, x, y, c in texts:
        for name in TABS:
            if t == name + "材料" and level[2] < y < level[2] + 200 * unit:
                v.tabs[name] = (x, y)
    if len(v.tabs) < 3:
        return v                       # 不是鍛造畫面
    tab_y = max(y for _, y in v.tabs.values())
    output = find("隨機產出", "随机产出")
    card_bottom = output[2] if output else tab_y + 330 * unit

    for t, x, y, c in texts:
        r = ratio(t)
        if r and tab_y < y < card_bottom:
            v.cards.append(Card(NEEDS[r[1]], *r, at=(x, int(y - 45 * unit))))
    v.cards.sort(key=lambda c: c.at[0])

    # 材料列：名稱「稀有槍械材料」、左邊圖示上的持有數、下面一條「持有/需要」
    name = next(((t, x, y) for t, x, y, c in texts
                 if y > card_bottom and re.fullmatch(r"\D{2,4}(槍械|防具|兵刃)材料", t)), None)
    bar = icon = None
    if name:
        v.material, v.tab = name[0], name[0][-4:-2]
        for t, x, y, c in texts:
            if name[2] < y < name[2] + 110 * unit:
                bar = bar or ratio(t)
                if x < name[1] - 100 * unit and re.fullmatch(r"\d+", t):
                    icon = int(t)

    start = find("開始鍛造", "开始锻造", exact=True)
    speed = find("加速", exact=True)
    if start and not speed:
        v.kind = "idle"
        v.start = (start[1], start[2])
        # 時鐘圖示常跟時間黏在一起讀成「L02:00:00」「C00:30:00」，只取時間那段
        times = {IDLE_TIMES[clock(t)] for t, x, y, c in texts
                 if clock(t) in IDLE_TIMES and name and name[2] < y < start[2]}
        votes = times | ({NEEDS[bar[1]]} if bar else set())
        if len(votes) == 1:            # 兩邊讀到的品質要一致
            v.tier = votes.pop()
            if bar:
                v.have = bar[0]
            elif icon is not None:
                v.have = icon
        q = find("快速兌換", "快速兑换")
        v.quick = checkbox(img, q, unit) if q else "?"
    elif speed and not start:
        v.kind = "forging"
        for t, x, y, c in texts:
            m = re.fullmatch(r"(\d\d):(\d\d):(\d\d)", clock(t) or "")
            if m and card_bottom < y < speed[2]:
                v.timer = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3])

    # 上方金幣：圖示在遊戲畫面寬的 0.6–0.8 之間（右邊 0.88 是鑽石）
    for t, x, y, c in texts:
        if y < level[2] - 500 * unit and .6 < (x - gx0) / (gx1 - gx0) < .8 and number(t):
            v.gold = number(t)
    return v


@dataclass
class Step:
    kind: str                 # tap / wait / done / stop
    at: tuple | None = None
    why: str = ""
    seconds: float = 0.0
    label: str = ""           # tap：要點的那個東西上的字，點之前再確認它還在


def plan(v, todo, tiers=TIERS, keep_gold=0, gold=None):
    """看一張畫面決定下一步。

    todo：還沒做完的分頁（依序），由主程式維護；回傳 done 時主程式把 todo[0] 拿掉
    （主程式要連兩張都說 done 才算，OCR 偶爾漏讀一張卡）。
    gold：這張讀不到金幣時，主程式最近一次讀到的值。
    """
    if v.halt:
        return Step("stop", why=f"畫面上有「{v.halt}」，不敢點")
    if v.kind == "reward":
        return Step("tap", v.close, "關掉「恭喜獲得」", label="點擊空白區域關閉")
    if v.kind == "forging":
        # 滿級約 2 秒就好：常常看，做好馬上關掉。等級低、倒數很長時才睡久一點
        wait = .25 if v.timer is None or v.timer < 5 else min(v.timer - 2, 60)
        return Step("wait", why="鍛造中（不按加速）", seconds=wait)
    if v.kind != "idle":
        return Step("wait", why="看不懂畫面", seconds=.3)     # 多半是換畫面的動畫，很快就好
    if v.quick == "on":
        return Step("stop", why="「快速兌換」是勾起來的，會用到通用材料，程式不鍛造")
    if v.quick != "off":
        return Step("wait", why="看不清「快速兌換」有沒有勾", seconds=1.0)
    if not todo:
        return Step("stop", why="全部做完")
    want = todo[0]
    if v.tab is None:
        return Step("wait", why="讀不到目前分頁", seconds=1.0)
    if v.tab != want:
        return Step("tap", v.tabs[want], f"切到{want}材料", label=f"{want}材料")
    sel = v.selected
    if sel is None:
        return Step("wait", why="讀不到選中的是哪種材料", seconds=1.0)
    if not (sel.tier in tiers and sel.enough):
        ok = [c for c in v.cards if c.tier in tiers and c.enough and c.tier != sel.tier]
        if not ok:
            return Step("done", why=want)
        c = ok[0]
        return Step("tap", c.at, f"選{c.tier}色{want}材料（{c.have}/{c.need}）",
                    label=f"{c.have}/{c.need}")
    gold = v.gold if v.gold is not None else gold
    if gold is None:
        return Step("wait", why="讀不到目前金幣", seconds=1.0)
    cost = COSTS[sel.tier]
    # 上方金幣只顯示到小數兩位（1.66M 可能是 1,655,000），保守一點多算一格
    if gold - cost - gold // 200 < keep_gold:
        return Step("stop", why=f"金幣約 {gold:,}，再做一次（{cost:,}）會低於保留的 {keep_gold:,}")
    return Step("tap", v.start, f"開始鍛造 {sel.tier}色{want}（{sel.have}/{sel.need}，{cost:,} 金幣）",
                label="開始鍛造")

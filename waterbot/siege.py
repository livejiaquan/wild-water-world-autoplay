"""城戰模式的畫面判讀：目標清單、城市彈窗、選擇艦隊視窗。

城戰（台灣時間 19:00–20:00）的流程：
    左側目標清單點「防守堡壘F2」→ 地圖跳過去 → 點城市 → 城市彈窗
    → 點按鈕 → 選擇艦隊 → 受損的按「維修」、完好空閒的勾選 → 出征

這裡只負責「看懂畫面」，不點任何東西。點擊與流程在主程式。

辨識準確度的做法
----------------
* 整張先粗讀一次，用「遠征艦隊」這幾個字定出每一列的位置。
* 每一列的狀態格再**裁出來放大三倍**重讀 —— 實測放大後
  空閒中／維修／倒數的信心值大多是 1.00。
* 「能不能出征」不只靠文字。艦船下方的黃色耐久條是純顏色判斷，
  跟 OCR 完全獨立；兩者都說完好才算完好，對不上就不出征。
"""
import re
from dataclasses import dataclass, field

import cv2
import numpy as np

from ocr import ocr

ZOOM = 3                   # 狀態格放大倍數
BAR_FULL = 0.97            # 耐久條比例 >= 這個才算滿。實測滿格 0.99、
                           # 最接近滿的未滿 0.93，中間留了足夠間隔
CHECK_MIN = 0.05           # 綠色勾勾佔比 >= 這個算已勾選（實測 0.12–0.14 vs 0）

TIMER_RE = re.compile(r"(\d{1,2})\s*[:：]\s*(\d{2})")
# 「空閒中」實測會被讀成「空間中」「空開中」（閒→間、開，形近字）
IDLE_WORDS = ("空閒", "空間", "空開", "空闲", "空间", "空开")
ROW_ZOOMS = (3, 4, 5)
BUSY_WORDS = ("排隊", "排队", "行軍", "行军", "維修中", "维修中", "戰鬥中", "战斗中",
              "佔領中", "占领中")
# 維修鈕用顏色找的門檻。實測藍色色塊面積（佔右側那一塊的比例）：
#   空閒＋維修鈕 0.196–0.202；倒數列的 >> 鈕 0.167–0.172；
#   空閒且被勾選時只有藍色外框 0.076–0.092；其他 0
REPAIR_BLUE_MIN = 0.14      # 狀態讀不到就換倍率重讀（實測 ×3 讀錯時 ×4 常讀對）


# --------------------------------------------------------------- 文字工具
def norm_code(s):
    """把目標代號正規化。OCR 會把 E1 讀成 EI、F0 讀成 FO。"""
    s = re.sub(r"\s+", "", s or "").upper()
    return s.replace("O", "0").replace("I", "1").replace("L", "1")


def split_target(name):
    """「防守堡壘F2」→ ("防守", "堡壘", "F2")。讀不出來回 None。

    城市類型不只堡壘、營地：實機還有要塞、哨塔（她 12/11「城市：哨塔J8」）。
    以前只認前兩種，哨塔、要塞的標題讀得再清楚都被當成「沒讀清楚」，
    每次都要重讀好幾輪才按。現在任何兩個中文字的類型都接受。
    """
    s = re.sub(r"\s+", "", name or "")
    s = s.replace("堡量", "堡壘").replace("堡曡", "堡壘").replace("營池", "營地")
    m = re.search(r"(防守|進攻|进攻)?([\u4e00-\u9fff]{2})([A-Za-z0-9]{1,3})$", s)
    if not m:
        return None
    side = {"进攻": "進攻"}.get(m.group(1), m.group(1))
    kind = {"堡垒": "堡壘", "营地": "營地"}.get(m.group(2), m.group(2))
    if kind in ("防守", "進攻", "进攻", "城市"):
        return None                 # 「防守F2」「城市J8」：類型沒讀到
    return side, kind, norm_code(m.group(3))


def same_target(a, b):
    """兩個目標名稱是否指同一個城市（只比類型和代號，忽略防守／進攻字樣）。"""
    ta, tb = split_target(a), split_target(b)
    return bool(ta and tb and ta[1:] == tb[1:])


# --------------------------------------------------------------- 艦隊列
@dataclass
class Fleet:
    index: int                    # 第幾列（1 起算）
    anchor_y: int                 # 「遠征艦隊」字樣的 y
    status: str                   # idle / garrison / battle / timer / unknown
    timer: int | None = None      # 倒數秒數（行軍、回程、維修中）
    repair_at: tuple | None = None  # 「維修」按鈕位置；None 代表沒看到
    bar: float | None = None      # 耐久條比例
    selected: bool = False        # 是否已勾選
    tap_at: tuple = (0, 0)        # 要勾選這支艦隊時點哪裡（艦船圖）
    raw: list = field(default_factory=list)  # 放大後 OCR 讀到的字，除錯用
    repair_by: str | None = None  # 維修鈕是怎麼找到的：「字」或「顏色(面積)」
    low: bool = False             # 這列寫著「耐久不足」

    @property
    def busy(self):
        """確定在忙（行軍、維修中、駐防、交戰）。"""
        return self.status in ("timer", "garrison", "battle")

    @property
    def needs_repair(self):
        # 狀態讀不到但看得到維修鈕，也算 —— 維修鈕只出現在受損且空閒的艦隊上
        return self.repair_at is not None and not self.busy

    @property
    def surely_not_ready(self):
        """**確定**不能出征。讀不到狀態（unknown）不算 —— 不知道就不要動它。"""
        return self.busy or self.needs_repair or self.low

    @property
    def ready(self):
        """可以出征：狀態是空閒（沒有倒數），而且右邊沒有維修鈕。

        耐久條不參與判斷。原本用它當第二個證據，但它是靠位置去量的，
        使用者的 Mac 視窗比例不同，滿格被量成沒滿，結果完好的艦隊都不派。
        維修鈕現在有「讀字」和「看顏色」兩種找法，比耐久條可靠；
        而且受損的艦隊一定會出現維修鈕（使用者確認的規則）。
        """
        return self.status == "idle" and self.repair_at is None and not self.low

    def describe(self):
        """給人看的一句話。不放會跳動的數字（倒數、耐久小數），
        這樣同一個狀態不會每秒印一次。"""
        if self.needs_repair:
            return "要維修"
        if self.low:
            return "耐久不足（沒找到維修鈕）"
        if self.status == "garrison":
            return "駐防中"
        if self.status == "battle":
            return "交戰中"
        if self.status == "timer":
            return "倒數中"
        if self.status == "idle":
            return "空閒・可出征"
        return "狀態讀不到"

    def detail(self):
        """寫進 log 的完整讀值，出問題時拿來查。"""
        bar = f"{self.bar:.2f}" if self.bar is not None else "None"
        return (f"第{self.index}支 status={self.status} timer={self.timer} "
                f"耐久={bar}(滿={BAR_FULL}) 維修鈕={self.repair_by or '無'} "
                f"已勾={self.selected} 耐久不足={self.low} ready={self.ready} "
                f"OCR={self.raw[:6]}")

    @property
    def disagree(self):
        """文字說完好但耐久條說沒滿（或反過來）。這種情況一律不出征。"""
        return (self.status == "idle" and self.repair_at is None
                and self.bar is not None and self.bar < BAR_FULL)


D_DEFAULT = 0.197        # 讀不到狀態字時，d 用「畫面高度 × 這個值」估


def _ruler(img, ax, status_x):
    """這一列的尺：「遠征艦隊」字樣到狀態字的距離。"""
    h = img.shape[0]
    if status_x is not None and status_x - ax > 0.08 * h:
        return status_x - ax
    return D_DEFAULT * h


def _bar_fill(img, ax, ay, d):
    """艦船下方黃色耐久條的填滿比例。

    只數「深色空槽」，其餘都算填滿。條的右端是淺黃漸層，
    用黃色門檻去數會漏掉而系統性偏低（實測滿格只量到 0.85）。
    """
    x0, x1 = max(0, int(ax - 0.725 * d)), max(1, int(ax - 0.117 * d))
    y0, y1 = int(ay + 0.228 * d), int(ay + 0.507 * d)
    roi = img[y0:y1, x0:x1]
    if roi.size == 0:
        return None
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    yellow = ((hsv[..., 0] >= 10) & (hsv[..., 0] <= 38)
              & (hsv[..., 1] >= 80) & (hsv[..., 2] >= 150))
    if yellow.sum() < 10:
        return None
    r = int(np.argmax(yellow.sum(axis=1)))          # 條的中線
    dark = hsv[r][:, 2] <= 90
    xs = np.where(dark | yellow[r])[0]
    if len(xs) < 10:
        return None
    left, right = xs[0] + 3, xs[-1] - 2              # 扣掉外框
    total = max(1, right - left)
    return 1.0 - dark[left:right].sum() / total


def _checked(img, ax, ay, d):
    roi = img[max(0, int(ay - 0.178 * d)):int(ay + 0.025 * d),
              max(0, int(ax - 0.749 * d)):max(1, int(ax - 0.538 * d))]
    if roi.size == 0:
        return False
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    g = ((hsv[..., 0] >= 40) & (hsv[..., 0] <= 85)
         & (hsv[..., 1] >= 120) & (hsv[..., 2] >= 120))
    return g.mean() >= CHECK_MIN


def _read_row(img, ax, ay, index, ocr_fn):
    """讀一列。狀態讀不清楚就換放大倍率再讀，三種都讀不到才回 unknown。

    「維修」鈕只要任何一次讀到就算有 —— 它只會出現在受損且空閒的艦隊上，
    本身就是很強的證據。
    """
    h, w = img.shape[:2]
    status, timer, repair_at, raw, status_x = "unknown", None, None, [], None
    for z in ROW_ZOOMS:
        st, tm, rp, items, sx = _read_row_once(img, ay, ocr_fn, z)
        raw += [i[0] for i in items]
        repair_at = repair_at or rp
        if st != "unknown":
            status, timer, status_x = st, tm, sx
            break

    # 「維修」兩個字在某些解析度下讀不出來（使用者回報：看得到維修鈕卻不修）。
    # 狀態**確定是空閒**時，右邊那顆藍色按鈕就只可能是維修鈕，改用顏色找。
    # 狀態讀不到時不用這招：倒數中的列也有一顆藍色 >> 鈕，不知道它做什麼，
    # 可能是要花鑽石的加速，絕對不能誤按。
    # 列上寫著「耐久不足」= 受損（使用者 12/2 城戰：程式看到這四個字就整個收工，
    # 一次都沒修）。這種列一定不派；它的藍色鈕也只會是維修鈕，所以狀態讀不到
    # 也可以用顏色找。
    low = any(LOW_DURABILITY in re.sub(r"\s+", "", t) for t in raw)
    repair_by = "字" if repair_at else None
    if repair_at is None and (status == "idle" or (low and status == "unknown")):
        area, centre = _blue_button(img, ay, status_x)
        if area >= REPAIR_BLUE_MIN:
            repair_at, repair_by = centre, f"顏色({area:.2f})"
    d = _ruler(img, ax, status_x)
    return Fleet(
        index=index, anchor_y=int(ay), status=status, timer=timer,
        repair_at=repair_at, bar=_bar_fill(img, ax, ay, d),
        selected=_checked(img, ax, ay, d),
        tap_at=(int(ax - 0.445 * d), int(ay + 0.178 * d)),   # 艦船圖
        raw=raw, repair_by=repair_by, low=low)


def _blue_button(img, ay, status_x=None):
    """在狀態字右邊找藍色按鈕，回傳 (面積比例, 中心點)。

    搜尋範圍從狀態字往右，而不是固定的視窗比例：寬一點的視窗裡
    對話框位置會偏，固定比例可能整個找錯地方。面積比例以固定寬度
    （視窗寬的 0.195）計算，門檻在不同搜尋起點下才有可比性。
    """
    h, w = img.shape[:2]
    x1 = int(0.995 * w)
    x0 = int(status_x + 0.06 * w) if status_x is not None else int(0.80 * w)
    x0 = max(0, min(x0, x1 - int(0.10 * w)))
    norm_w = int(0.195 * w)
    y0, y1 = max(0, int(ay - 0.025 * h)), min(h, int(ay + 0.045 * h))
    roi = img[y0:y1, x0:x1]
    if roi.size == 0:
        return 0.0, None
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    m = ((hsv[..., 0] >= 95) & (hsv[..., 0] <= 125)
         & (hsv[..., 1] >= 110) & (hsv[..., 2] >= 150)).astype(np.uint8)
    n, _, st, cen = cv2.connectedComponentsWithStats(m)
    if n <= 1:
        return 0.0, None
    i = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    return (st[i, cv2.CC_STAT_AREA] / (norm_w * (y1 - y0)),
            (int(x0 + cen[i][0]), int(y0 + cen[i][1])))


def _read_row_once(img, ay, ocr_fn, zoom):
    h, w = img.shape[:2]
    y0, y1 = max(0, int(ay - 0.02 * h)), min(h, int(ay + 0.09 * h))
    x0, x1 = int(0.05 * w), int(0.97 * w)
    crop = cv2.resize(img[y0:y1, x0:x1], None, fx=zoom, fy=zoom,
                      interpolation=cv2.INTER_CUBIC)
    ch, cw = crop.shape[:2]
    items = ocr_fn(crop)

    status, timer, repair_at, status_x = "unknown", None, None, None
    repair_cands = []
    for text, cx, cy, conf in items:
        t = re.sub(r"\s+", "", text)
        fx, fy = cx / cw, cy / ch
        if fy > 0.45:                       # 只看上半部（下半部是英雄頭像）
            continue
        gx = int(x0 + cx / zoom)
        gy = int(y0 + cy / zoom)
        if "修" in t:                       # 維修／维修／維脩被讀錯一個字也認
            repair_cands.append((gx, gy, fx))
            continue
        if fx < 0.60 or fx > 0.92:          # 狀態格大約在 0.79，留寬一點給不同比例的視窗
            continue
        if any(k in t for k in IDLE_WORDS):
            status, status_x = "idle", gx
        elif "駐防" in t or "驻防" in t:
            status = "garrison"
        elif "交戰" in t or "交战" in t:
            status = "battle"
        elif any(k in t for k in BUSY_WORDS):
            # 錄影裡沒看過，但遊戲協定裡艦隊還有這些狀態（GitHub
            # 47167113/CrazyWaterWorld game-protocol.js）。當成在忙，不動它。
            status = "battle"
        else:
            m = TIMER_RE.search(t)
            if m:
                status, timer = "timer", int(m.group(1)) * 60 + int(m.group(2))
    # 維修鈕在狀態字的右邊。用相對位置判斷，不用固定的視窗比例 ——
    # 使用者的 Mac 視窗比例（0.58）跟手機錄影（0.46）不同，固定比例會錯位。
    for gx, gy, fx in repair_cands:
        if (status_x is not None and gx > status_x) or fx > 0.80:
            repair_at = (gx, gy)
    return status, timer, repair_at, items, status_x


# --------------------------------------------------------------- 整個畫面
@dataclass
class SiegeScreen:
    kind: str                     # fleets / city / panel / map / reward / unknown
    fleets: list = field(default_factory=list)
    send_at: tuple | None = None  # 「出征」
    close_at: tuple | None = None
    city: str | None = None       # 彈窗標題「城市：堡壘F2」裡的名稱
    buttons: dict = field(default_factory=dict)   # 城市彈窗的四顆鈕
    targets: dict = field(default_factory=dict)   # 左側清單：名稱 -> 位置
    toast: str | None = None      # 例如「未選擇任何艦隊」
    size: tuple = (0, 0)          # 截圖的 (寬, 高)
    titled: bool = True           # 城市彈窗有讀到「城市：」標題
    online: "OnlineReward | None" = None   # 城市爭奪戰面板裡的「城戰在線獎勵」那一排
    war_icon: tuple | None = None # 地圖上方「城戰」圖示（點了開城市爭奪戰面板）
    # 地圖左下角「我的艦隊」那一排每支的狀態（idle / timer / garrison / busy），
    # 由左到右；None 代表沒找到那一排
    map_fleets: list | None = None


def _read_title(img, title, ocr_fn):
    """讀城市彈窗標題裡的城市名稱。讀不完整就回 None（代表不確定）。

    低解析度下實測標題會被讀成「堡壘F」「堡壘P」，少了或錯了代號。
    這不代表開錯城市，只是沒讀清楚。所以把標題那一條放大幾次重讀，
    挑一個完整的（類型＋至少兩碼代號）；都不完整就回 None，讓上層再看一次。
    """
    h, w = img.shape[:2]
    first = re.split(r"[：:]", title[0], maxsplit=1)[-1].strip()
    cands = [first]
    y0, y1 = max(0, int(title[2] - 0.03 * h)), min(h, int(title[2] + 0.03 * h))
    for z in (3, 4):
        band = cv2.resize(img[y0:y1, int(0.15 * w):int(0.85 * w)], None,
                          fx=z, fy=z, interpolation=cv2.INTER_CUBIC)
        for t, *_ in ocr_fn(band):
            if "城市" in t and re.search(r"[：:]", t):
                cands.append(re.split(r"[：:]", t, maxsplit=1)[-1].strip())
    complete = [c for c in cands
                if (st := split_target(c)) and len(st[2]) >= 2]
    return complete[0] if complete else None


def _close_x(img, top_y):
    """面板右上角紅色 ✕ 的位置。實測在 (0.88w, 標題同一列)。"""
    h, w = img.shape[:2]
    y0, y1 = max(0, int(top_y - 0.04 * h)), min(h, int(top_y + 0.04 * h))
    x0 = int(0.65 * w)
    px = img[y0:y1, x0:].astype(int)
    red = (px[:, :, 2] > 170) & (px[:, :, 1] < 90) & (px[:, :, 0] < 90)
    ys, xs = np.nonzero(red)
    if len(xs) >= 40:
        return int(xs.mean()) + x0, int(ys.mean()) + y0
    return int(0.88 * w), int(top_y)


# 右上角 ✕ 相對於第一列「遠征艦隊」字樣的位置，單位是一列的高度。
# 11 張圖（444 寬錄影到她的 Mac）量到 2.04–2.05、0.38–0.40
CLOSE_RIGHT, CLOSE_UP = 2.045, 0.39


def _fleet_rows(items, w, h):
    """「遠征艦隊」每一列的位置 [(y, x), …]，由上到下。"""
    rows = []
    for y, x in sorted((y, x) for t, x, y, c in items
                       if ("遠征" in t or "远征" in t) and 0.15 < y / h < 0.75):
        # 同一列可能被讀成兩段，距離太近的合併
        if not rows or y - rows[-1][0] > 0.05 * h:
            rows.append((y, x))
    return rows


def _rows_are_dialog(items, rows, w, h):
    """標題被跑馬燈蓋住時，靠內容認選擇艦隊視窗（她 12/24 的截圖）：
    兩列以上左右對齊的「遠征艦隊」，下面有「出征」或「艦隊詳情」。"""
    if len(rows) < 2 or max(x for _, x in rows) - min(x for _, x in rows) > 0.05 * w:
        return False
    return any(re.sub(r"\s+", "", t) in ("出征", "艦隊詳情", "舰队详情")
               and rows[-1][0] < y < 0.9 * h for t, x, y, c in items)


def _close_from_rows(img, rows):
    """標題讀不到時，用艦隊列推算 ✕ 的位置。那裡沒有白色的 ✕ 就回 None（不亂點）。"""
    d = (rows[-1][0] - rows[0][0]) / (len(rows) - 1)
    if len(rows) == 2 and d > 0.2 * img.shape[0]:
        d /= 2                                 # 中間那一列沒讀到
    x, y, r = rows[0][1] + CLOSE_RIGHT * d, rows[0][0] - CLOSE_UP * d, 0.13 * d
    y0, x0 = max(0, int(y - r)), max(0, int(x - r))
    hsv = cv2.cvtColor(img[y0:int(y + r), x0:int(x + r)], cv2.COLOR_BGR2HSV)
    ys, xs = np.nonzero((hsv[..., 1] <= 50) & (hsv[..., 2] >= 225))
    if len(xs) < 0.1 * hsv.shape[0] * hsv.shape[1]:
        return None
    return int(x0 + xs.mean()), int(y0 + ys.mean())


def _dialog_close(img, title):
    """選擇艦隊視窗右上角的白色 ✕。回傳位置，找不到回 None。

    標題列是紫色底，上面只有「選擇艦隊」四個字和 ✕ 是白的，所以在標題那一列、
    標題字的右邊找最靠右的白色色塊。用顏色找而不是固定比例：她的 Mac 視窗
    左右有黑邊，視窗裡的對話框比手機錄影窄。"""
    h, w = img.shape[:2]
    tx, ty = int(title[1]), int(title[2])
    y0, y1 = max(0, ty - int(0.018 * h)), min(h, ty + int(0.018 * h))
    x0 = min(w - 1, tx + int(0.12 * w))
    hsv = cv2.cvtColor(img[y0:y1, x0:], cv2.COLOR_BGR2HSV)
    white = ((hsv[..., 1] <= 50) & (hsv[..., 2] >= 225)).astype(np.uint8)
    n, _, st, cen = cv2.connectedComponentsWithStats(white)
    side = y1 - y0
    best = None
    for i in range(1, n):
        bw, bh, area = st[i, cv2.CC_STAT_WIDTH], st[i, cv2.CC_STAT_HEIGHT], st[i, cv2.CC_STAT_AREA]
        # ✕ 大約是正方形、佔了標題列高度的一大半；細線和雜點不算
        if bh < 0.4 * side or not 0.6 <= bw / bh <= 1.6 or area < 0.15 * bw * bh:
            continue
        if best is None or cen[i][0] > cen[best][0]:
            best = i
    if best is None:
        return None
    return int(x0 + cen[best][0]), int(y0 + cen[best][1])


MY_FLEETS = ("我的", "艦隊", "舰队", "我的艦隊", "我的舰队")
MAP_IDLE_RE = re.compile(r"空.{0,2}中")      # 低解析度實測讀成「空閱中」「空開中」


def read_map_fleets(img, items, ocr_fn=ocr):
    """地圖左下角「我的艦隊」那一排：每支艦隊頭像下面寫著 空閒中／駐防中／倒數。

    回傳由左到右的狀態（idle / timer / garrison / busy）；找不到那一排回 None。
    用「我的 艦隊」那兩個字定位，把它左邊那一條裁出來放大重讀。實測三張圖
    （手機錄影 444 寬、664 寬、她的 Mac 1182 寬）放大後三支都讀得到；
    整張直接讀的話 444 寬那張一支都讀不到。"""
    h, w = img.shape[:2]
    marks = [(cx, cy) for t, cx, cy, c in items
             if re.sub(r"\s+", "", t) in MY_FLEETS and cy / h > 0.6 and cx / w < 0.65]
    if not marks:
        return None
    ax = min(m[0] for m in marks)
    ay = sum(m[1] for m in marks) / len(marks)
    y0, y1 = max(0, int(ay - 0.005 * h)), min(h, int(ay + 0.035 * h))
    x1 = int(ax - 0.03 * w)
    if x1 < 0.1 * w or y1 <= y0:
        return None
    best = []
    for z in (4, 3, 5):
        band = cv2.resize(img[y0:y1, 0:x1], None, fx=z, fy=z, interpolation=cv2.INTER_CUBIC)
        got = []
        for text, cx, cy, conf in ocr_fn(band):
            t = re.sub(r"\s+", "", text)
            if MAP_IDLE_RE.search(t) or any(k in t for k in IDLE_WORDS):
                got.append((cx / z, "idle"))
            elif "駐防" in t or "驻防" in t:
                got.append((cx / z, "garrison"))
            elif TIMER_RE.search(t):
                got.append((cx / z, "timer"))
            elif t.endswith("中") and len(t) >= 3:
                got.append((cx / z, "busy"))
        if len(got) > len(best):
            best = got
        if len(best) >= 3:
            break
    return [s for _, s in sorted(best)] or None


MAP_FLEET_NAMES = {"idle": "空閒中", "timer": "倒數中", "garrison": "駐防中", "busy": "忙碌中"}


def _find(items, *keys):
    for text, cx, cy, conf in items:
        t = re.sub(r"\s+", "", text)
        if any(k in t for k in keys):
            return (text, cx, cy, conf)
    return None


ROW_LABELS = ("集結", "徵募", "守軍")     # 城市彈窗下排前三顆，前往／進攻在它們右邊


def _popup_row(items, w, h):
    """城市彈窗下排的那一排字：同一排、兩段以上的字裡認得出集結／徵募／守軍其中兩個。

    回傳 (那一排的 y, 認得出來的最右邊那段字的 x)，不是彈窗就回 None。
    只認一個不夠：地圖上玩家的名字或城市旁也讀到過「守軍」（12/22 實測）。"""
    marks = []
    for text, cx, cy, conf in items:
        t = re.sub(r"\s+", "", text)
        keys = [k for k in ROW_LABELS if k in t]
        if keys and 0.55 < cy / h < 0.84 and 0.2 < cx / w < 0.75:
            marks.append((cx, cy, keys))
    for _, y, _ in marks:
        row = [m for m in marks if abs(m[1] - y) < 0.015 * h]
        if len(row) >= 2 and len({k for m in row for k in m[2]}) >= 2:
            return sum(m[1] for m in row) / len(row), max(m[0] for m in row)
    return None


def _is_send(text):
    """「前往」疊在地圖的字上會讀成「z往」「7往」（12/22 營地F9），有「往」就算。
    那一格也可能是「宣戰」，字裡有「宣」一律不算。"""
    return "往" in text and "宣" not in text


def _find_send(img, items, row, ocr_fn):
    """在彈窗那一排的最右邊找「前往」。回傳字的位置；讀不到就回 None，不猜。"""
    h, w = img.shape[:2]
    y, right = row
    hit = None
    for text, cx, cy, conf in items:
        if _is_send(text) and abs(cy - y) < 0.015 * h and right <= cx < 0.85 * w:
            hit = (cx, cy)
            if re.sub(r"\s+", "", text) == SEND_BUTTON:
                return hit                      # 單獨讀到兩個字，位置就是準的
    if hit is None:
        # 整張讀不到，把右邊那一格裁出來放大再讀
        x0, x1 = int(0.60 * w), int(0.80 * w)
        y0, y1 = int(y - 0.018 * h), int(y + 0.018 * h)
        for z in (3, 4):
            crop = cv2.resize(img[y0:y1, x0:x1], None, fx=z, fy=z,
                              interpolation=cv2.INTER_CUBIC)
            for text, cx, cy, conf in ocr_fn(crop):
                if _is_send(text):
                    hit = (x0 + cx / z, y0 + cy / z)
            if hit:
                break
    if hit is None:
        return None
    # 字和旁邊的字黏成一段時，中心會偏到兩顆中間（實測偏 46px，圓圈半徑 57px）。
    # 四顆鈕左右對稱，「集結」單獨讀到的話用它的對稱位置校正。
    for text, cx, cy, conf in items:
        if re.sub(r"\s+", "", text) == "集結" and abs(cy - y) < 0.015 * h:
            if abs((w - cx) - hit[0]) < 0.06 * w:
                hit = (w - cx, hit[1])
    return hit


def _popup_buttons(img, items, ocr_fn):
    """城市彈窗下排的按鈕 -> 位置。

    下排按鈕都在 y > 0.55（正中央的城市標籤在 0.51，不會算進來）。
    「進攻」要整段字就是進攻，而且在畫面中間那一帶：左側清單有
    「進攻營地F0」、最下面聊天室和任務也可能有「進攻」字樣，不能誤點。"""
    h, w = img.shape[:2]
    low = [i for i in items if i[2] / h > 0.55]
    lift = int(ICON_ABOVE_LABEL * h)
    buttons = {}
    row = _popup_row(items, w, h)
    # 認得出那一排時，「前往」只在那一排找（聊天室也會有人打「前往」）
    for key in ROW_LABELS if row else (*ROW_LABELS, SEND_BUTTON):
        hit = _find(low, key)
        if hit:
            buttons[key] = (hit[1], hit[2] - lift)
    for text, cx, cy, conf in low:
        if (re.sub(r"\s+", "", text) in ATTACK_BUTTONS
                and 0.25 < cx / w < 0.85 and cy / h < 0.84):
            buttons[ATTACK_KEY] = (cx, cy - lift)
            break
    if row and ATTACK_KEY not in buttons:
        send = _find_send(img, items, row, ocr_fn)
        if send:
            buttons[SEND_BUTTON] = (int(send[0]), int(send[1]) - lift)
    return buttons


def go_button(screen):
    """城市彈窗上派艦隊的那顆：有前往按前往，沒有就按進攻。回傳 (名稱, 位置) 或 None。"""
    for key in (SEND_BUTTON, ATTACK_KEY):
        if key in screen.buttons:
            return key, screen.buttons[key]
    return None


def read(img, items=None, ocr_fn=ocr, want_list=True):
    """判讀城戰相關畫面。items 是整張 OCR 結果（已經讀過就傳進來省一次）。

    want_list=False：地圖畫面不讀左側清單（點正中央模式用不到，還省三次 OCR）。
    """
    h, w = img.shape[:2]
    items = items if items is not None else ocr_fn(img)

    toast = _find(items, "未選擇任何艦隊", "未选择任何舰队")

    # 「恭喜獲得」之類的獎勵畫面，下方寫「點擊空白區域關閉」
    close_hint = _find(items, "點擊空白區域關閉", "点击空白区域关闭")
    if close_hint and not _find(items, "選擇艦隊", "城市："):
        return SiegeScreen(kind="reward", close_at=(close_hint[1], close_hint[2]),
                           size=(w, h))

    # ---- 選擇艦隊視窗
    dialog, rows = _find(items, "選擇艦隊", "选择舰队"), _fleet_rows(items, w, h)
    if dialog or _rows_are_dialog(items, rows, w, h):
        fleets = [_read_row(img, x, y, i + 1, ocr_fn)
                  for i, (y, x) in enumerate(rows)]
        send = _find(items, "出征")
        return SiegeScreen(
            kind="fleets", fleets=fleets,
            send_at=(send[1], send[2]) if send else None,
            close_at=_dialog_close(img, dialog) if dialog else _close_from_rows(img, rows),
            toast=toast[0] if toast else None, size=(w, h))

    # ---- 城市彈窗
    title = _find(items, "城市：", "城市:")
    if title:
        name = _read_title(img, title, ocr_fn)
        return SiegeScreen(kind="city", city=name, buttons=_popup_buttons(img, items, ocr_fn),
                           size=(w, h), map_fleets=read_map_fleets(img, items, ocr_fn))

    # ---- 「城市爭奪戰」總覽面板（今日城戰任務、在線獎勵）
    # 實測 IMG_8939 141–204 秒一直開著。它也有「城戰進行中」字樣，
    # 舊版會把它當成地圖，一直點正中央（點到面板裡的獎勵說明），永遠叫不出城市。
    panel = _find(items, "城市爭奪戰", "城市争夺战", "今日城戰任務", "今日城战任务")
    if panel:
        head = _find(items, "城市爭奪戰", "城市争夺战")
        top_y = head[2] if head else panel[2] - 0.14 * h
        return SiegeScreen(kind="panel", close_at=_close_x(img, top_y),
                           online=read_online_reward(img, items), size=(w, h))

    # ---- 沒讀到「城市：」標題的彈窗（使用者回報：敵方城市點正中央後有彈窗，
    # 程式卻不按下方的「進攻」）。標題讀不到時舊版會當成地圖，一直點正中央，
    # 游標就一直閃。下排有一顆「進攻」、或認得出集結／徵募／守軍那一排，就當成
    # 城市彈窗。後者是她 12/22 的情況：跑馬燈（某某斬獲 5 連勝）剛好蓋住標題，
    # 10 張「叫不出彈窗」的截圖彈窗全都開著。放在面板判斷之後，
    # 面板裡的字才不會被當成彈窗。
    buttons = _popup_buttons(img, items, ocr_fn)
    if ATTACK_KEY in buttons or _popup_row(items, w, h):
        return SiegeScreen(kind="city", city=None, buttons=buttons, titled=False,
                           size=(w, h), map_fleets=read_map_fleets(img, items, ocr_fn))

    # ---- 地圖：讀左側目標清單
    # 整張讀會漏字：實測「防守堡壘E1」被讀成「防守堡壘E」，代號整個不見。
    # 把左邊那一條裁出來放大三倍重讀就正確了，所以清單一律放大讀。
    if not (_find(items, "城戰進行中", "城战进行中")
            or any(cx / w < 0.2 and split_target(t) for t, cx, cy, c in items)):
        return SiegeScreen(kind="unknown", size=(w, h))
    return SiegeScreen(kind="map",
                       targets=_read_target_list(img, ocr_fn) if want_list else {},
                       war_icon=_war_icon(items, w, h), size=(w, h),
                       map_fleets=read_map_fleets(img, items, ocr_fn))


# --------------------------------------------------------------- 城戰在線獎勵
# 城市爭奪戰面板中間有一排寶箱「城戰在線獎勵」（實測 lowres_war_panel*.jpg）：
#   已領   金色整圈 + 綠色勾勾
#   可以領 金色整圈、沒有勾勾、底下沒有倒數
#   倒數中 黑框上只有一小段金色弧線，底下寫 00:03:31
#   還沒開 黑框、灰色寶箱
# 國服數值表（📄 47167113/CrazyWaterWorld world-online-tables.json）：每天 7 檔，
# 從「上一檔領完」起算分別要等 0/1/2/3/4/5/5 分鐘。lowres_reward.jpg 那張
# 「種子 10K、功勳 12K、科技點 8000、汽油 17K、鑽石 60」正好是第 4 檔的雙倍，
# 所以國際服也是這張表。
WAIT_RE = re.compile(r"(\d{1,2})\s*[:：]\s*(\d{2})\s*[:：]\s*(\d{2})")
RING_GREEN_MIN = 0.03     # 金圈範圍內綠色佔比 >= 這個算已領（實測已領 0.086–0.089、可領 0）


@dataclass
class OnlineReward:
    found: bool = False            # 有讀到「城戰在線獎勵」這一排
    ready_at: tuple | None = None  # 可以領的寶箱位置
    claimed: int = 0               # 畫面上看得到幾個已領的（這排會左右捲，不是總數）
    wait: int | None = None        # 下一個寶箱還要等幾秒


def read_online_reward(img, items):
    """讀面板裡的「城戰在線獎勵」那一排。

    位置不用固定比例：上界是「城戰在線獎勵」標題，下界是下一個標題
    「占領城池可獲得獎勵」，寶箱就在兩個標題中間。
    """
    h, w = img.shape[:2]
    # 只認「城戰在線」：最下面那行「盟主和副盟主可獲得雙倍在線獎勵」也有「在線獎」
    head = _find(items, "城戰在線", "城战在线")
    if not head:
        return OnlineReward()
    foot = _find(items, "占領城池", "佔領城池", "占领城池")
    gap = foot[2] - head[2] if foot and foot[2] > head[2] else 0.105 * h
    y0, y1 = int(head[2] + 0.11 * gap), int(head[2] + 0.88 * gap)
    out = OnlineReward(found=True)

    for text, cx, cy, conf in items:
        m = WAIT_RE.search(re.sub(r"\s+", "", text))
        if m and head[2] < cy < head[2] + gap:
            out.wait = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))

    band = img[y0:y1]
    if band.size == 0:
        return out
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    gold = ((H >= 18) & (H <= 34) & (S >= 140) & (V >= 170)).astype(np.uint8)
    green = (H >= 40) & (H <= 85) & (S >= 120) & (V >= 150)

    # 金圈常被勾勾或寶箱切成上下兩段，左右重疊的合併成一個
    n, _, st, _ = cv2.connectedComponentsWithStats(gold)
    boxes = sorted([list(st[i, :4]) for i in range(1, n) if st[i, 4] >= 15],
                   key=lambda b: b[0])
    groups = []
    for x, y, bw, bh in boxes:
        for g in groups:
            if x < g[2] and x + bw > g[0]:
                g[:] = [min(g[0], x), min(g[1], y), max(g[2], x + bw), max(g[3], y + bh)]
                break
        else:
            groups.append([x, y, x + bw, y + bh])

    for gx0, gy0, gx1, gy1 in sorted(groups):
        bw, bh = gx1 - gx0, gy1 - gy0
        # 整圈才算：夠高、接近正圓。倒數中的那一小段弧線、被捲到邊緣只剩半個的都不算
        if bh < 0.6 * (y1 - y0) or not 0.7 <= bw / bh <= 1.4:
            continue
        if green[gy0:gy1, gx0:gx1].mean() >= RING_GREEN_MIN:
            out.claimed += 1
        elif out.ready_at is None:
            out.ready_at = (int((gx0 + gx1) / 2), int(y0 + (gy0 + gy1) / 2))
    return out


def _war_icon(items, w, h):
    """地圖上方的「城戰」圖示。字在圖示正下方，點字上面一點的圖。

    只認剛好兩個字「城戰」：左下的「城戰進行中」、聊天室的「…城戰中…」都不是。"""
    for text, cx, cy, conf in items:
        if (re.sub(r"\s+", "", text) in ("城戰", "城战")
                and cy < 0.3 * h and 0.15 * w < cx < 0.7 * w):
            return int(cx), int(cy - 0.025 * h)
    return None


# 同一塊清單用幾種不同的裁切寬度與放大倍率各讀一次。
# 實測五種組合裡有一種會把「E1」讀成「E」，換一種就讀對；
# 單一組合調不穩，所以多讀幾次互相補。
LIST_VARIANTS = ((0.17, 3), (0.22, 4), (0.22, 2))


def _read_target_list(img, ocr_fn):
    """讀左側目標清單，回傳 {名稱: 位置}。

    每個位置收集各次讀到的代號：
      * 讀到完整代號的採用，被截斷的（只有「E」）丟掉
      * 同一個位置讀出兩種不同的完整代號 = 不確定，整個位置不採用
    """
    h, w = img.shape[:2]
    y0, y1 = int(0.18 * h), int(0.75 * h)
    spots = []                                   # [[y, x, {名稱: 次數}]]
    for xr, z in LIST_VARIANTS:
        strip = cv2.resize(img[y0:y1, 0:int(xr * w)], None, fx=z, fy=z,
                           interpolation=cv2.INTER_CUBIC)
        for text, cx, cy, conf in ocr_fn(strip):
            t = split_target(text)
            if not t or len(t[2]) < 2:           # 代號被截斷就不算
                continue
            gx, gy = int(cx / z), int(y0 + cy / z)
            for s in spots:
                if abs(s[0] - gy) < 0.02 * h:
                    s[2][t] = s[2].get(t, 0) + 1
                    break
            else:
                spots.append([gy, gx, {t: 1}])

    targets = {}
    for gy, gx, seen in spots:
        codes = {t[1:] for t in seen}            # (類型, 代號)
        if len(codes) != 1:
            continue                             # 讀出互相矛盾的代號，不採用
        side, kind, code = max(seen, key=seen.get)
        targets[f"{side or ''}{kind}{code}"] = (gx, gy)
    return targets


# --------------------------------------------------------------- 決策
# 出現這些字代表畫面要花錢或加速。城戰模式一律不碰：什麼都不點，等它消失。
# 只認「要花」的說法。單獨的「鑽石」不算：實測城戰中會跳「恭喜獲得」
# 獎勵畫面，上面列著「鑽石 ×60」—— 那是拿到的，程式卻因此停掉。
COST_WORDS = ("加速", "花費", "花费", "消耗", "購買", "购买", "立即完成",
              "使用鑽石", "使用钻石")
# 含有要花錢的字、但本身是道具名稱的，比對前先拿掉。12/16「恭喜獲得」上的
# 獎品「加速器」讓城戰整場停掉。拿掉的只有道具名稱本身：「購買加速器」
# 還是會被「購買」抓到。
BENIGN_PARTS = ("加速器",)


def costly(text):
    """這段字看起來是要花錢的畫面嗎（道具名稱不算）。"""
    for b in BENIGN_PARTS:
        text = text.replace(b, "")
    return any(w in text for w in COST_WORDS)


# 遇到就停下來通知人。都是「繼續點下去也沒用、或可能出事」的畫面：
#   不足：汽油不夠維修、耐久不足（協定提示碼 51）、資源不足時常接著跳「用鑽石補」
#   其他設備登入／重啟遊戲：帳號被擠掉。island-bot 的維護筆記特別寫了不要去點
HALT_WORDS = ("不足", "其他設備", "其他设备", "其他裝置", "重啟遊戲", "重启游戏")
# 「耐久不足」不停：使用者 12/2 城戰，程式一看到就收工，一支都沒修。
# 艦隊受損本來就是要維修，交給艦隊視窗的維修流程；其他畫面上（例如按進攻後
# 跳的提示）先等一下，等艦隊視窗出來再修。
LOW_DURABILITY = "耐久不足"
# 「操作過於頻繁」（協定提示碼 70）：先停手一陣子再看
SLOW_WORDS = ("頻繁", "频繁")

SEND_BUTTON = "前往"      # 城市彈窗上派艦隊出去的那顆（使用者確認過）
ATTACK_BUTTONS = ("進攻", "进攻")
ATTACK_KEY = "進攻"       # 不管 OCR 讀成哪種寫法，buttons 裡都用這個名字
# 彈窗的按鈕是圓形圖示，字寫在圖示**下面**。點字的中心會落在圓圈外，
# 使用者實機截圖（12/2 城戰）：點了五次「進攻」的字，彈窗動都沒動。
# 量了兩張圖：字的中心比圓圈中心低 0.032（錄影 664x1440）、0.036（她的 Mac），
# 圓圈半徑約 0.026，所以往上 0.033 會落在圓圈正中間附近。
ICON_ABOVE_LABEL = 0.033

# 「前往」在鏡頭還沒對準城市時只會把鏡頭移過去、關掉彈窗，不會開出征畫面；
# 鏡頭已經在城市上時才會開出征畫面。實測影片 IMG_8927：5.8 秒按前往只移了
# 鏡頭，10.8 秒第三次叫出彈窗才出現選擇艦隊。鏡頭移好後城市固定在畫面
# 正中央（四個時間點量到 0.49–0.50, 0.50–0.51），但標籤被戰鬥特效蓋住，
# OCR 讀成「PEY遴盟F2」「堡些记」，所以靠位置點，不靠讀字。
CITY_CENTER = (0.50, 0.51)
CENTER_TRIES = 2          # 點正中央幾次叫不出正確彈窗，就退回點左側清單


@dataclass
class Action:
    kind: str                     # tap / wait / hold / stop / reset
    # hold：畫面上有可能要花錢的字。主程式什麼都不點，等它消失再繼續
    at: tuple | None = None       # tap 的位置（截圖像素）
    seconds: float = 0.0          # wait 多久
    why: str = ""


def plan(screen, target, items=(), camera_on_city=False, center_tries=0,
         centre_only=False, open_panel=False, stay_on_map=False, may_open=True,
         reward_only=False):
    """看目前畫面，決定**下一個**動作。一次只回一個，做完要重新看畫面。

    原則：
      * 只點這幾種東西：清單上的目標、標題吻合的城市彈窗的「前往」、
        「維修」、艦隊列（勾選或取消勾選）、「出征」。其餘一律不點。
      * 維修只按「維修」，從不加速、不花鑽石。
      * 只有完好（空閒、沒有倒數、沒有維修鈕）的艦隊會被派出去。

    open_panel=True：在線獎勵該看了，地圖上先點「城戰」圖示打開城市爭奪戰面板。
    面板上有可以領的寶箱就點它（不管是不是程式自己打開的）。

    stay_on_map=True：沒事做的時候留在地圖上，不要一直開著選擇艦隊視窗
    （使用者要看著地圖上還有多少敵人來打，才知道要不要換一座城守）。
    艦隊視窗裡沒有能派、能修的就按 ✕ 回地圖；地圖和城市彈窗上，
    may_open=False 時不點城市、不按前往。may_open 由主程式決定：
    左下角「我的艦隊」有一支寫空閒中才是 True。

    reward_only=True：只領在線獎勵，不派兵。不點城市、不按前往／進攻、
    不勾艦隊、不維修；艦隊視窗開著就按 ✕ 關掉。

    centre_only=True 是「使用者自己把鏡頭移到目標城市上」的模式：
    地圖上一律點畫面正中央叫彈窗，不去讀、不去點左側清單（清單太長
    會顯示不完）。target 可以是 None，代表正中央是哪座城就派去哪座。
    """
    for text, *_ in items:
        if LOW_DURABILITY in re.sub(r"\s+", "", text):
            if screen.kind == "fleets":
                continue            # 艦隊視窗：下面的維修流程會處理
            return Action("wait", seconds=3,
                          why="畫面出現「耐久不足」：艦隊受損，等艦隊視窗出來再修")
        if any(w in text for w in HALT_WORDS):
            return Action("stop", why=f"畫面出現「{text.strip()}」，停下來請人看")
        if any(w in text for w in SLOW_WORDS):
            return Action("wait", seconds=15, why=f"畫面出現「{text.strip()}」，先停手 15 秒")
        # 獎勵畫面只會點「點擊空白區域關閉」，碰不到要錢的東西，上面列的是拿到的獎品
        if screen.kind != "reward" and costly(text):
            # 不收工：什麼都不點、等它消失。收工的話一個誤判（玩家名字、
            # 活動圖示）整場城戰就沒了，而人常常沒看到通知
            return Action("hold", why=f"畫面出現「{text.strip()}」，可能要花錢")

    if reward_only and screen.kind == "fleets":
        if screen.close_at:
            return Action("tap", screen.close_at, why="只領獎勵模式不派兵，按 ✕ 關掉艦隊視窗")
        return Action("wait", seconds=2, why="只領獎勵模式不派兵，艦隊視窗開著")
    if reward_only and screen.kind == "city":
        return Action("wait", seconds=2, why="城市彈窗開著，只領獎勵模式不按前往／進攻")

    if screen.kind == "fleets":
        for f in screen.fleets:
            if f.needs_repair:
                return Action("tap", f.repair_at, why=f"第 {f.index} 支受損，按維修")
        # 已勾選但**確定**沒準備好的先取消，免得按出征時把它一起送出去。
        # 狀態讀不到的不算：實測一次讀不到就把完好的艦隊取消勾選、下一幀
        # 又勾回來，來回翻。不知道就不要動它。
        for f in screen.fleets:
            if f.selected and f.surely_not_ready:
                return Action("tap", f.tap_at,
                              why=f"第 {f.index} 支還沒準備好卻被勾著，取消勾選")
        for f in screen.fleets:
            if f.ready and not f.selected:
                return Action("tap", f.tap_at,
                              why=f"第 {f.index} 支完好空閒（耐久 {f.bar:.2f}），勾選")
        # 有勾選的艦隊狀態沒讀清楚 → 先不要出征，再看一次（可能是受損的）
        if any(f.selected and f.status == "unknown" and not f.needs_repair
               for f in screen.fleets):
            return Action("wait", seconds=0.3, why="有勾選的艦隊狀態沒讀清楚，再看一次")
        if any(f.ready and f.selected for f in screen.fleets) and screen.send_at:
            n = sum(f.ready and f.selected for f in screen.fleets)
            return Action("tap", screen.send_at, why=f"出征（{n} 支）")
        timers = [f.timer for f in screen.fleets if f.timer]
        wait = min(max(min(timers) - 1, 1), 5) if timers else 3
        states = "／".join(f"{f.index} {f.describe()}" for f in screen.fleets)
        if stay_on_map and screen.close_at:
            return Action("tap", screen.close_at,
                          why=f"沒有可出征的艦隊（{states}），按 ✕ 回地圖")
        return Action("wait", seconds=wait,
                      why=f"沒有可出征的艦隊（{states}）")

    if screen.kind == "city":
        go = go_button(screen)
        if stay_on_map and not may_open:
            # 不是程式自己叫出來的彈窗（使用者自己點城市看守軍之類）：不要搶著按前往
            if screen.map_fleets:
                return Action("wait", seconds=1, why="城市彈窗開著，但沒有空閒的艦隊，不按前往")
            return Action("wait", seconds=1,
                          why="這個城市彈窗不是程式點開的，先不按前往（關掉彈窗就會繼續派兵）")
        if not screen.titled and not go:
            return Action("wait", seconds=0.5, why="城市彈窗開著，還讀不到「前往」或「進攻」，再看一次")
        if screen.city is None:
            # 沒有標題的彈窗是點正中央叫出來的，就是使用者對準的城市。
            # 沒指定目標時直接按；有指定目標就不能確認是不是同一座，先別按。
            if not screen.titled and go and not target and centre_only:
                return Action("tap", go[1], why=f"正中央城市的彈窗（沒有標題），按{go[0]}")
            return Action("wait", seconds=0.3, why="城市標題沒讀清楚，再看一次")
        if target and not same_target(screen.city, target):
            return Action("reset", why=f"開到的是「{screen.city}」，不是「{target}」")

        # 敵方城市的彈窗是「進攻」不是「前往」（使用者回報），按下去一樣進選擇艦隊
        if go:
            return Action("tap", go[1], why=f"城市是「{screen.city}」，按{go[0]}")
        return Action("wait", seconds=1, why="城市彈窗開著，還讀不到「前往」或「進攻」，再看一次")

    if screen.kind == "panel":
        if screen.online and screen.online.ready_at:
            return Action("tap", screen.online.ready_at, why="城戰在線獎勵可以領了，點寶箱")
        if reward_only:
            # 只領獎勵沒別的事做，不用回地圖：停在面板上看倒數，少開關一次面板
            o = screen.online
            secs = min(max(o.wait, 1), 5) if o and o.wait else 3
            return Action("wait", seconds=secs, why="只領獎勵：停在面板上等下一個寶箱")
        return Action("tap", screen.close_at, why="城市爭奪戰面板，按右上角 ✕ 關掉")

    if screen.kind == "reward":
        return Action("tap", screen.close_at, why="獎勵畫面，點空白處關掉")

    if screen.kind == "map":
        if open_panel and screen.war_icon:
            return Action("tap", screen.war_icon, why="打開城戰面板，看在線獎勵")
        if reward_only:
            if open_panel:
                return Action("wait", seconds=2, why="想領在線獎勵，但地圖上找不到城戰圖示")
            return Action("wait", seconds=2, why="只領獎勵：等下一個在線獎勵的倒數")
        if stay_on_map and not may_open:
            names = "／".join(MAP_FLEET_NAMES[s] for s in screen.map_fleets or ())
            if "idle" in (screen.map_fleets or ()):
                return Action("wait", seconds=1,
                              why=f"剛從艦隊視窗回來，等一下再進去看（我的艦隊：{names}）")
            if not names:
                return Action("wait", seconds=1,
                              why="讀不到左下角「我的艦隊」，留在地圖上，隔一陣子進去看一次")
            return Action("wait", seconds=1,
                          why=f"沒有空閒的艦隊，留在地圖上（我的艦隊：{names}）")
        # 鏡頭已經停在城市上（剛按過前往、或剛出征完）：直接點正中央的城市
        if screen.size[0] and (centre_only
                               or (camera_on_city and center_tries < CENTER_TRIES)):
            w, h = screen.size
            return Action("tap", (int(CITY_CENTER[0] * w), int(CITY_CENTER[1] * h)),
                          why="鏡頭已經在城市上，點正中央的城市叫出彈窗")
        hit = find_target(screen, target)
        if hit:
            return Action("tap", hit[1], why=f"點左側目標「{hit[0]}」")
        return Action("wait", seconds=2, why=f"左側清單找不到「{target}」")

    return Action("wait", seconds=1, why="看不懂這個畫面（載入中或其他頁面）")


def find_target(screen, wanted):
    """在左側清單裡找使用者設定的目標，回傳 (讀到的名稱, 位置) 或 None。"""
    want = split_target(wanted)
    if not want:
        return None
    loose = None
    for name, pos in screen.targets.items():
        got = split_target(name)
        if not got:
            continue
        if got == want:
            return name, pos
        # 實測會讀成「堡壘F2」少了「防守」。類型和代號都對、只是前綴沒讀到，
        # 可以接受；但前綴讀到了而且不一樣（進攻 vs 防守），就不算。
        if got[0] is None and got[1:] == want[1:]:
            loose = (name, pos)
    return loose

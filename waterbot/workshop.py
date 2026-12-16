"""家園工坊：看懂畫面（棋盤格子、選取資訊列、訂單列、彈窗），不做任何點擊。

畫面上所有東西都跟著棋盤一起縮放，所以位置一律用「棋盤格子」當單位：
先找到 7×9 的棋盤，其他按鈕（倉庫、訂單、完成、彈窗的 ✕）都用格子寬度換算。
這些相對位置是從女友錄的四段影片量出來的（720 寬的畫面，格子約 69 像素）。

棋盤怎麼找：空格是淺藍、深藍交錯的棋盤格，兩種藍的交界就是格線。
收集所有「淺藍↔深藍」交界的位置，找出等間距的那組線，就是格子大小和位置。
找不到（例如棋盤快滿、彈窗把畫面變暗）就沿用上一次找到的位置。
"""
import re
from dataclasses import dataclass, field

import cv2
import numpy as np

import workshop_data as wd

COLS, ROWS = 7, 9

# 以下都是「格子」單位，原點在棋盤左上角，從錄影量出來的
CELL_ASPECT = 68.3 / 69.1           # 格子高 ÷ 寬
WAREHOUSE_AT = (0.08, 10.43)        # 左下「倉庫」按鈕（字的位置）
HOME_AT = (6.74, 10.43)             # 右下「家園」按鈕，絕對不點
INFO_BAR = (0.5, 9.25, 6.0, 10.35)  # 下方選取資訊列（名稱、說明、刪除鈕）
DELETE_BTN = (5.3, 9.3, 6.6, 10.2)  # 資訊列右邊的刪除／賣出鈕，絕對不點
ORDER_BAND = (-1.75, -0.55)         # 訂單列：+N 獎勵到托盤底
REWARD_BOX_AT = (0.02, -1.30)       # 訂單列最左邊的獎勵區箱子
ENERGY_BAND = (-3.4, -2.7)          # 最上面一排：體力、家園幣、鑽石
POPUP_CLOSE = (7.05, -1.45)         # 圖鑑／倉庫彈窗右上角的 ✕
ORDER_OCR = (-0.5, -1.9, 7.5, -0.4)  # 訂單列裁下來另外讀字的範圍
BUTTON_OCR = (-0.6, 9.85, 7.6, 11.0)  # 最下面一排按鈕（倉庫、家園），位置自檢用
OCR_CW = 90.0                       # 裁下來的區域縮放到格子 90 像素寬再讀字


@dataclass
class Grid:
    x0: float
    y0: float
    cw: float
    ch: float

    def center(self, r, c):
        return (int(round(self.x0 + (c + 0.5) * self.cw)),
                int(round(self.y0 + (r + 0.5) * self.ch)))

    def rect(self, r, c, inset=0.0):
        xa = self.x0 + (c + inset) * self.cw
        ya = self.y0 + (r + inset) * self.ch
        xb = self.x0 + (c + 1 - inset) * self.cw
        yb = self.y0 + (r + 1 - inset) * self.ch
        return int(xa), int(ya), int(xb), int(yb)

    def at(self, u, v):
        """格子單位 → 像素（u 往右、v 往下，都以格子寬度為單位）。"""
        return int(round(self.x0 + u * self.cw)), int(round(self.y0 + v * self.cw))

    def to_cell(self, x, y):
        c = int((x - self.x0) // self.cw)
        r = int((y - self.y0) // self.ch)
        if 0 <= r < ROWS and 0 <= c < COLS:
            return r, c
        return None

    def box(self, u0, v0, u1, v1):
        xa, ya = self.at(u0, v0)
        xb, yb = self.at(u1, v1)
        return xa, ya, xb, yb


# ---------------------------------------------------------------- 找棋盤
def content_rect(img):
    """去掉錄影兩側的黑邊，回傳遊戲畫面 (x0, y0, x1, y1)。Mac 截圖本來就沒有黑邊。"""
    g = img.max(axis=2)

    def longest(flags):
        best, start = (0, len(flags)), None
        for i, f in enumerate(list(flags) + [False]):
            if f and start is None:
                start = i
            elif not f and start is not None:
                if i - start > best[1] - best[0] or best == (0, len(flags)):
                    best = (start, i)
                start = None
        return best

    # 錄影的黑邊外面還有一圈圓角邊框，所以取「最長的一段亮欄」
    x0, x1 = longest((np.median(g, axis=0) > 40))
    y0, y1 = longest((np.median(g[:, x0:x1], axis=1) > 40))
    if x1 - x0 < 50 or y1 - y0 < 50:
        return 0, 0, img.shape[1], img.shape[0]
    return int(x0), int(y0), int(x1), int(y1)


def board_blue(img):
    """空格的兩種藍。回傳 (是棋盤藍的遮罩, 亮度值 G+R)。"""
    b, g, r = (img[..., i].astype(np.int16) for i in range(3))
    mask = (b > 185) & (b - r > 85) & (b - g > 40) & (g > 120)
    return mask, g + r


def _transitions(mask, lum, axis, thr):
    """沿某個方向找「淺藍↔深藍」交界。兩邊各 5 像素都要是同一種藍。"""
    if axis == 1:
        mask, lum = mask.T, lum.T
    lab = np.where(lum > thr, 1, -1) * mask
    k = 5
    # 每個位置左邊 k 格、右邊 k 格是否都是同一種
    n = lab.shape[1]
    left = np.zeros_like(lab, dtype=np.int16)
    right = np.zeros_like(lab, dtype=np.int16)
    cs = np.cumsum(np.pad(lab, ((0, 0), (1, 0))), axis=1)
    idx = np.arange(k, n - k)
    left[:, idx] = cs[:, idx] - cs[:, idx - k]
    right[:, idx] = cs[:, idx + k] - cs[:, idx]
    hit = ((left == k) & (right == -k)) | ((left == -k) & (right == k))
    return np.nonzero(hit)[1]


def _comb(pos, s_lo, s_hi, step=0.25):
    """在一堆交界位置裡找等間距的格線：回傳 (間距, 相位, 命中數)。"""
    if len(pos) < 20:
        return None
    pos = pos.astype(np.float64)
    best = None
    for s in np.arange(s_lo, s_hi, step):
        ph = np.mod(pos, s)
        hist, edges = np.histogram(ph, bins=int(s * 2), range=(0, s))
        # 環狀平滑，容許 ±1.5 像素
        sm = hist + np.roll(hist, 1) + np.roll(hist, -1) + np.roll(hist, 2) + np.roll(hist, -2)
        i = int(np.argmax(sm))
        score = sm[i] / len(pos)
        if best is None or score > best[2]:
            best = (s, (edges[i] + edges[i + 1]) / 2, score)
    # 用落在格線 ±3 像素內的交界點做直線擬合，修正間距的小誤差（9 格累積起來會差好幾像素）
    s, ph, score = best
    k = np.round((pos - ph) / s)
    near = np.abs(pos - (ph + k * s)) <= 3
    if near.sum() >= 10 and len(np.unique(k[near])) >= 3:
        s, ph = np.polyfit(k[near], pos[near], 1)
    return float(s), float(ph), float(score)


def find_grid(img, items=None):
    """找 7×9 棋盤。items 是整張圖的 OCR 結果，用「倉庫」字樣定上下位置。"""
    cx0, cy0, cx1, cy1 = content_rect(img)
    wc = cx1 - cx0
    s0 = 0.1234 * wc                         # 錄影量到：格寬 ≈ 畫面寬 × 0.1234
    mask, lum = board_blue(img)
    if mask.sum() < 30 * s0 * s0 * 0.3:      # 看得到的空格太少
        return None
    vals = lum[mask]
    thr = float(np.median(vals))
    lo, hi = vals[vals <= thr], vals[vals > thr]
    if len(lo) and len(hi):
        thr = (float(lo.mean()) + float(hi.mean())) / 2
    xs = _transitions(mask, lum, 0, thr)
    ys = _transitions(mask, lum, 1, thr)
    fx = _comb(xs, s0 * 0.9, s0 * 1.1)
    fy = _comb(ys, s0 * 0.85, s0 * 1.08)
    if not fx or not fy or fx[2] < 0.3 or fy[2] < 0.3:
        return None
    cw, ph_x, _ = fx
    ch, ph_y, _ = fy
    # 左右：棋盤置中
    want_x = (cx0 + cx1) / 2 - 3.5 * cw
    x0 = ph_x + round((want_x - ph_x) / cw) * cw
    # 上下：「倉庫」字在棋盤底下 1.5 格；沒讀到就用畫面比例估
    wy = None
    for t, x, y, *_ in items or ():
        if t.strip() in ("倉庫", "仓库") and x < (cx0 + cx1) / 2:
            wy = y - (WAREHOUSE_AT[1] * cw)
            break
    if wy is None:
        wy = cy0 + 0.2375 * (wc / 0.56)
    y0 = ph_y + round((wy - ph_y) / ch) * ch
    return Grid(float(x0), float(y0), float(cw), float(ch))


# ---------------------------------------------------------------- 局部讀字
def crop_ocr(img, grid, box, ocr_fn, target_cw=OCR_CW):
    """把 box（格子單位）裁下來、縮放到格子 target_cw 像素寬再讀字，座標換回整張圖。

    整張圖一起讀時，訂單上的小字「+32」常被漏掉或讀成別的（錄影 13 張只對 10 張）；
    裁下來放大到固定大小再讀，不管視窗多大都是同樣的字級。
    """
    xa, ya, xb, yb = grid.box(*box)
    xa, ya = max(xa, 0), max(ya, 0)
    xb, yb = min(xb, img.shape[1]), min(yb, img.shape[0])
    if xb - xa < 4 or yb - ya < 4:
        return []
    crop = img[ya:yb, xa:xb]
    f = target_cw / grid.cw
    if abs(f - 1) > 0.05:
        crop = cv2.resize(crop, None, fx=f, fy=f,
                          interpolation=cv2.INTER_CUBIC if f > 1 else cv2.INTER_AREA)
    else:
        f = 1.0
    return [(t, int(round(xa + x / f)), int(round(ya + y / f)), c) for t, x, y, c in ocr_fn(crop)]


def with_crop_ocr(img, items, grid, ocr_fn):
    """訂單列：整張讀到的字換成裁切放大後讀的（兩份都留會多出讀錯的假訂單）。
    按鈕列：兩份都留（「倉庫」兩個字單獨裁下來讀，有時反而讀成「倉庄」）。"""
    xa, ya, xb, yb = grid.box(*ORDER_OCR)
    out = [it for it in items if not (xa <= it[1] < xb and ya <= it[2] < yb)]
    out += crop_ocr(img, grid, ORDER_OCR, ocr_fn)
    out += crop_ocr(img, grid, BUTTON_OCR, ocr_fn)
    return out


# ---------------------------------------------------------------- 位置自檢
@dataclass
class Check:
    name: str
    ok: bool
    value: str
    want: str

    def __str__(self):
        return f"{'PASS' if self.ok else 'FAIL'}  {self.name}：{self.value}（應該是 {self.want}）"


BAND_MAX = 0.35     # 位置對的 13 張：上 ≤0.16、下 ≤0.13、左 ≤0.18、右 0.21–0.26；錯一格 ≥0.40


def check_geometry(img, items, grid):
    """找到的棋盤位置對不對：用幾個彼此獨立的地標交叉檢查。

    find_grid 只靠藍色格線和「倉庫」字，格線是等距的，整個錯一列或一欄
    也一樣對得上，所以要另外看：
      * 格子大小跟畫面寬的比例（錄影 0.1219–0.1225；find_grid 本來就只找 ±10%）
      * 「倉庫」「家園」兩顆按鈕的字落在預期的格子座標
      * 上面訂單的「+N」高度：跟倉庫無關的另一個錨點。一定要讀得到，
        因為棋盤下面多出空白（倉庫往下移）時，只有它抓得到「整個往下錯兩列」
      * 棋盤外圍半格寬的一圈不該是棋盤藍（錯一列或一欄時會有 0.35 以上）
    items 要先用 with_crop_ocr 把訂單列和按鈕列放大重讀（小視窗時整張讀會漏字）。
    回傳 [Check]，全部 ok 才可以點。
    """
    out = []
    cx0, cy0, cx1, cy1 = content_rect(img)
    r = grid.cw / max(cx1 - cx0, 1)
    out.append(Check("格寬 ÷ 遊戲畫面寬", 0.110 <= r <= 0.136, f"{r:.4f}", "0.110–0.136"))
    a = grid.ch / grid.cw
    out.append(Check("格子高 ÷ 寬", 0.96 <= a <= 1.04, f"{a:.3f}", "0.96–1.04"))

    def units(x, y):
        return (x - grid.x0) / grid.cw, (y - grid.y0) / grid.cw

    # 只要有其中一個字就算（兩個字的按鈕常被讀成「倉庄」「家囧」），
    # 但只看預期位置 1.5 格內的，免得資訊列說明裡的「家園幣」被當成家園鈕
    for word, chars, (eu, ev), need in (("倉庫", "倉仓庫库", WAREHOUSE_AT, True),
                                        ("家園", "家園园圆", HOME_AT, False)):
        hits = [units(x, y) for t, x, y, *_ in items if any(ch in t for ch in chars)]
        hits = [(u, v) for u, v in hits if abs(u - eu) <= 1.5 and abs(v - ev) <= 1.5]
        if hits:
            u, v = min(hits, key=lambda p: abs(p[0] - eu) + abs(p[1] - ev))
            ok = abs(u - eu) <= 0.3 and abs(v - ev) <= 0.3
            out.append(Check(f"「{word}」位置（格）", ok, f"({u:.2f}, {v:.2f})",
                             f"({eu:.2f}, {ev:.2f}) ±0.3"))
        elif need:
            out.append(Check(f"「{word}」位置（格）", False, "沒讀到", "要讀得到"))
    vs = [units(x, y)[1] for t, x, y, *_ in items
          if REWARD_RE.match(t.strip()) and grid.y0 - 3 * grid.cw < y < grid.y0]
    if vs:
        ok = all(-1.85 <= v <= -1.25 for v in vs)
        out.append(Check("訂單「+N」高度（格）", ok, ", ".join(f"{v:.2f}" for v in vs),
                         "−1.85 到 −1.25"))
    else:
        out.append(Check("訂單「+N」高度（格）", False, "棋盤上方三格內沒讀到", "要讀得到"))
    mask, _ = board_blue(img)
    h, w = mask.shape
    bottom = grid.ch * ROWS / grid.cw
    for side, box in (("上", (0, -0.5, 7, 0)), ("下", (0, bottom, 7, bottom + 0.5)),
                      ("左", (-0.5, 0, 0, bottom)), ("右", (7, 0, 7.5, bottom))):
        xa, ya, xb, yb = grid.box(*box)
        xa, ya, xb, yb = max(xa, 0), max(ya, 0), min(xb, w), min(yb, h)
        if xb - xa < 2 or yb - ya < 2:
            out.append(Check(f"棋盤{side}外圍", False, "超出畫面", "在畫面內"))
            continue
        frac = float(mask[ya:yb, xa:xb].mean())
        out.append(Check(f"棋盤{side}外圍的棋盤藍比例", frac <= BAND_MAX, f"{frac:.2f}",
                         f"≤ {BAND_MAX:.2f}"))
    return out


# ---------------------------------------------------------------- 格子內容
@dataclass
class Cell:
    r: int
    c: int
    kind: str              # empty 空格、wood 木板（鎖住）、web 蜘蛛網（半鎖，只能當合成目標）、piece 棋子
    gen: bool = False      # 右下角有閃電：生產器
    tick: bool = False     # 左下角綠勾：訂單要的而且已經有了
    sel: bool = False      # 青色框：目前選取中
    sig: np.ndarray = None  # 外觀特徵，用來判斷是不是同一種棋子

    @property
    def rc(self):
        return self.r, self.c


def _hsv_frac(hsv, h0, h1, s0, s1, v0, v1):
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    return float(((h >= h0) & (h <= h1) & (s >= s0) & (s <= s1) & (v >= v0) & (v <= v1)).mean())


def signature(crop):
    """棋子外觀特徵：去掉藍色背景後的顏色分布 + 8×8 縮圖。

    棋子有待機動畫（會輕微縮放、冒星星），所以只比大致外觀。
    """
    mask, _ = board_blue(crop)
    fg = ~mask
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    m8 = fg.astype(np.uint8) * 255
    hist = cv2.calcHist([hsv], [0, 1], m8, [18, 4], [0, 180, 0, 256]).flatten()
    hist /= max(hist.sum(), 1.0)
    g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
    g[mask] = 0
    small = cv2.resize(g, (8, 8), interpolation=cv2.INTER_AREA).flatten()
    small /= max(np.linalg.norm(small), 1.0)
    return np.concatenate([hist * 2.0, small]).astype(np.float32)


def sig_dist(a, b):
    if a is None or b is None:
        return 9.0
    return float(np.abs(a - b).sum())


def _cyan_corners(hsv):
    """選取框：四個角都有亮青色的括號。框比格子大一點，會跨到隔壁格的
    一兩個角，所以要四個角裡至少三個有才算。回傳有幾個角是青色的。"""
    n = hsv.shape[0]
    q = max(int(n * .2), 2)
    corners = [hsv[:q, :q], hsv[:q, -q:], hsv[-q:, :q], hsv[-q:, -q:]]
    return sum(float(((k[..., 0] >= 80) & (k[..., 0] <= 100) & (k[..., 1] > 60)
                      & (k[..., 2] > 200)).mean()) > 0.04 for k in corners)


def _corners_at(img, grid, rc):
    xa, ya, xb, yb = grid.rect(*rc, inset=0.05)
    crop = img[max(ya, 0):yb, max(xa, 0):xb]
    if crop.size == 0:
        return 0
    return _cyan_corners(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))


def is_selected(img, grid, rc):
    """這一格現在是不是選取中。點完棋子用來確認真的點到了，
    不然下方資訊列顯示的還是上一個選取的東西。

    平常要 3 個角以上。只看到 2 個角時（她的海水過濾器：左下皇冠、右下閃電把角蓋住），
    旁邊 8 格都沒有 3 個角以上的才算 —— 隔壁格被選取時，框只會沾到這格 1–2 個角，
    而那個隔壁格自己一定有 3 個角以上（錄影和她的截圖都是）。
    """
    n = _corners_at(img, grid, rc)
    if n >= 3:
        return True
    if n < 2:
        return False
    r, c = rc
    return not any(_corners_at(img, grid, (r + dr, c + dc)) >= 3
                   for dr in (-1, 0, 1) for dc in (-1, 0, 1)
                   if (dr or dc) and 0 <= r + dr < ROWS and 0 <= c + dc < COLS)


def _plain_tile(crop, hsv):
    """空格上印著淡淡的底圖（人影、圓圈），顏色比棋盤藍暗一點，board_blue 不收，
    以前被當成有東西：她 12/16 合成成功了，程式卻因為原格「還不是空的」判成失敗，
    連兩次就停機。整格都是同一族的藍、又沒有任何輪廓線，就是空格。

    量過：空格（有沒有底圖）藍族比例 ≥ 0.98、輪廓 0；棋子最高 0.86（彈珠汽水），
    藍色家園幣 0.71，而且都有輪廓線。
    """
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    fam = float(((h >= 100) & (h <= 116) & (s >= 45) & (s <= 150) & (v >= 170)).mean())
    if fam < 0.95:
        return False
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY).astype(np.float32)
    mag = np.hypot(cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1))
    return float((mag > 120).mean()) < 0.01


# 蜘蛛網格的米色比例。原本 0.15，她 12/16：米色的「舊布」被選取時，選取框的白角
# 加上布紋被當成蛛絲，0.16 剛好過線，就被當成蜘蛛網（「解鎖」把舊布拖到舊布上）。
# 量過：真的蜘蛛網 ≥ 0.207（18 張截圖、198 格），舊布 0.12–0.16
WEB_WOOD = 0.185


def read_cells(img, grid):
    hsv_all = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    cells = []
    twos = []
    for r in range(ROWS):
        for c in range(COLS):
            xa, ya, xb, yb = grid.rect(r, c, inset=0.05)
            crop = img[ya:yb, xa:xb]
            hsv = hsv_all[ya:yb, xa:xb]
            if crop.size == 0:
                cells.append(Cell(r, c, "wood"))
                continue
            mask, _ = board_blue(crop)
            blue = float(mask.mean())
            n, m = hsv.shape[:2]
            wood = _hsv_frac(hsv, 10, 40, 25, 120, 90, 210)
            yy, xx = np.mgrid[0:n, 0:m]
            ll = (yy - xx) > n * 0.15                        # 左下三角
            white = (hsv[..., 1] < 45) & (hsv[..., 2] > 200)
            web_lines = float((white & ll).sum()) / max(int(ll.sum()), 1)
            br = hsv[int(n * .6):, int(m * .6):]
            bolt = _hsv_frac(br, 20, 34, 150, 255, 200, 255)
            bl = hsv[int(n * .55):, :int(m * .45)]
            tick = _hsv_frac(bl, 45, 80, 140, 255, 150, 255)
            cyan = _cyan_corners(hsv)
            if blue > 0.93 or _plain_tile(crop, hsv):
                kind = "empty"
            elif blue < 0.08 and wood > 0.5:
                kind = "wood"
            elif wood > WEB_WOOD and web_lines > 0.05:
                kind = "web"
            else:
                kind = "piece"
            cell = Cell(r, c, kind, gen=bolt > 0.12, tick=tick > 0.08, sel=cyan >= 3)
            if kind in ("piece", "web"):
                cell.sig = signature(img[ya:yb, xa:xb])
            cells.append(cell)
            if cyan == 2:
                twos.append(cell)
    # 整個棋盤都沒有 3 個角以上的，只有一格看得到 2 個角：角被皇冠、閃電蓋住的選取（見 is_selected）
    if len(twos) == 1 and not any(c.sel for c in cells):
        twos[0].sel = True
    return cells


# ---------------------------------------------------------------- 文字
NAME_RE = re.compile(r"^(.+?)\s*[（(｛{\[［]\s*等\s*[級级經]?\s*(\d{1,2})")
LEVEL_RE = re.compile(r"^等\s*[級级]\s*(\d{1,2})$")


@dataclass
class Info:
    """下方資訊列：目前選了什麼。"""
    name: str = None
    level: int = None
    none: bool = False         # 「點擊棋子以在此處閱讀其詳細資訊」：什麼都沒選
    producer: bool = False     # 「點擊以生成新棋子」：點它會出東西（生產器、箱子、瓶子）
    max_level: bool = False    # 「已達最高等級」

    @property
    def kind(self):
        return wd.lookup(self.name, self.level) if self.name else None


def _in(box, x, y):
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def read_info(items, grid):
    box = grid.box(*INFO_BAR)
    info = Info()
    for t, x, y, *_ in items:
        if not _in(box, x, y):
            continue
        t = t.strip()
        m = NAME_RE.match(t)
        if m and info.name is None:
            info.name, info.level = m.group(1).strip(), int(m.group(2))
        if "點擊棋子" in t or "详细资讯" in t or "詳細資訊" in t:
            info.none = True
        if "生成新棋子" in t:
            info.producer = True
        if "最高等" in t:
            info.max_level = True
    return info


@dataclass
class Popup:
    """圖鑑彈窗（點棋子的「!」或訂單上的東西會跳）或倉庫。"""
    kind: str                  # chain 物品圖鑑、gen 生產器／箱子圖鑑、warehouse 倉庫
    title: str = None
    level: int = None
    close_at: tuple = None


def read_popup(items, grid):
    lvl = None
    has_from = has_make = has_more = False
    title = None
    for t, x, y, *_ in items:
        t = t.strip()
        m = LEVEL_RE.match(t)
        if m and grid.at(0, -1.2)[1] < y < grid.at(0, -0.3)[1]:
            lvl = (int(m.group(1)), x, y)
        if t == "產自" or t == "产自":
            has_from = True
        if t == "可生成":
            has_make = True
        # 倉庫：「增加格子」常被讀錯（錄影裡讀成「塯加楁」），
        # 所以標題「倉庫」出現在棋盤上方也算（下面那顆倉庫按鈕在棋盤下方）
        if "增加格子" in t or (t == "倉庫" and y < grid.y0):
            has_more = True
    close = grid.at(*POPUP_CLOSE)
    if has_more:
        return Popup("warehouse", title="倉庫", close_at=close)
    if lvl is None:
        return None
    # 標題在「等級N」正上方約 0.85 格
    ty = lvl[2] - 0.85 * grid.cw
    cands = [(abs(y - ty) + abs(x - lvl[1]) * 0.3, t.strip()) for t, x, y, *_ in items
             if abs(y - ty) < 0.45 * grid.cw and abs(x - lvl[1]) < 2.5 * grid.cw
             and t.strip() and not LEVEL_RE.match(t.strip())]
    if cands:
        title = min(cands)[1]
    kind = "chain" if has_from else ("gen" if has_make else "chain")
    return Popup(kind, title=title, level=lvl[0], close_at=close)


def find_text(items, *words, box=None):
    for t, x, y, *_ in items:
        s = t.strip()
        if any(w == s or (len(w) > 1 and w in s) for w in words):
            if box is None or _in(box, x, y):
                return x, y
    return None


def read_energy(items, grid):
    """最上面一排第一個數字就是體力（數字左邊是閃電）。"""
    ya, yb = grid.at(0, ENERGY_BAND[0])[1], grid.at(0, ENERGY_BAND[1])[1]
    nums = sorted((x, t.strip()) for t, x, y, *_ in items
                  if ya <= y <= yb and re.fullmatch(r"\d{1,3}", t.strip()))
    xa = grid.at(-0.2, 0)[0]
    xb = grid.at(2.0, 0)[0]
    for x, t in nums:
        if xa <= x <= xb:
            return int(t)
    return None


def reward_badge(img, grid):
    """訂單列最左邊的獎勵區箱子上有沒有紅色數字（有東西可以拿）。

    看的是箱子右上角那顆紅色菱形：大小、位置都要對，不是只算紅色有多少。
    原本只算紅色比例（> 0.015 就算有），結果她 12/8 那次沒有獎勵箱、
    第一張訂單是海鮮披薩，披薩上的紅色加上客人的紅頭髮就超過門檻，
    程式一直去點不存在的箱子，點三次沒反應就收工。

    實測（格寬為單位）：
      真的紅點 8 張：面積 0.054–0.060、寬高 0.29–0.32、中心在 (0.55–0.56, 0.32–0.34)
      披薩＋紅頭髮 8 張：最大一塊面積 ≤ 0.037，中心在最上緣（y ≤ 0.11）或最下緣（0.87）
    """
    xa, ya, xb, yb = grid.box(-0.3, -2.0, 0.9, -0.9)
    crop = img[max(ya, 0):max(yb, 0), max(xa, 0):max(xb, 0)]
    if crop.size == 0:
        return False
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    red = (((H >= 160) | (H <= 8)) & (S >= 150) & (V >= 150)).astype(np.uint8)
    red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, _, st, cen = cv2.connectedComponentsWithStats(red)
    if n <= 1:
        return False
    i = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    w, h, area = (st[i, cv2.CC_STAT_WIDTH] / grid.cw, st[i, cv2.CC_STAT_HEIGHT] / grid.cw,
                  st[i, cv2.CC_STAT_AREA] / grid.cw ** 2)
    cx, cy = cen[i][0] / crop.shape[1], cen[i][1] / crop.shape[0]
    return bool(0.042 <= area <= 0.09 and 0.22 <= w <= 0.42 and 0.22 <= h <= 0.42
                and 0.35 <= cx <= 0.80 and 0.18 <= cy <= 0.60)


# ---------------------------------------------------------------- 訂單列
REWARD_RE = re.compile(r"^[+＋](\d{1,3})$")


def tray_span(px, u):
    """獎勵字中心 x → 托盤左右邊界。托盤寬約 2.25 格，右緣在獎勵字右邊 0.3 格。

    試過用托盤的顏色找邊界，但綠勾、物品陰影會把邊緣切斷，量出來忽長忽短；
    固定比例在四段錄影的每張訂單上誤差都在 0.1 格以內。
    """
    b = px + 0.3 * u
    return int(b - 2.25 * u), int(b)


SLOT_FRACTIONS = (0.30, 0.65, 0.5, 0.17, 0.83)


def slot_guesses(tray, py, u):
    """托盤上可能放物品的位置，照這個順序點：

      * 一樣東西在正中間，兩樣在 30% 和 65%（錄影量的）。
      * 三樣（她 12/16 說有）還沒量過，猜是三等分：17%、50%、83%。

    直接用畫面找物品的邊界不可靠（漁夫帽這種淡色的東西跟托盤分不開），
    所以程式會依序點這幾個位置，看跳出的圖鑑名字決定訂單要什麼。
    前三個點完就看得出是一樣還是兩樣的單，那時候就不用點後兩個。
    """
    if tray is None:
        return []
    a, b = tray
    y = int(py + 0.45 * u)
    return [(int(a + f * (b - a)), y) for f in SLOT_FRACTIONS]


ORDER_PITCH = 2.62      # 相鄰兩張訂單「+N」的間距（格）；她的 Mac 截圖 +32→+38 是 2.62
BAR_EDGE = (-0.6, 7.6)  # 遊戲畫面左右邊緣（格），訂單列在這之外就看不到


def bar_may_hide(orders, grid):
    """訂單列左邊、右邊可能還有看不到的訂單嗎：(左, 右)。

    下一張（上一張）訂單的「+N」如果會落在畫面裡，卻沒讀到，就是真的沒有；
    會落在畫面外，就可能被捲走了，要滑過去看。
    """
    if not orders:
        return False, False
    left, right = grid.at(BAR_EDGE[0], 0)[0], grid.at(BAR_EDGE[1], 0)[0]
    step = ORDER_PITCH * grid.cw
    return orders[0].x - step < left, orders[-1].x + step > right


ORDER_SIG_SAME = 0.045   # 托盤縮圖平均差（0–1）：她的截圖同一張單 0.007–0.018、不同單 0.081–0.095


def tray_sig(img, tray, py, u):
    """托盤上那一條（放物品的地方）縮成 24×8 灰階，拿來分辨獎勵一樣的訂單。"""
    if tray is None:
        return None
    a, b = tray
    y0, y1 = int(py + 0.15 * u), int(py + 0.85 * u)
    if a < 0 or b > img.shape[1] or y0 < 0 or y1 > img.shape[0] or b - a < 4 or y1 - y0 < 4:
        return None
    crop = cv2.cvtColor(img[y0:y1, a:b], cv2.COLOR_BGR2GRAY)
    return cv2.resize(crop, (24, 8), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0


def _same_order(a, b):
    if a.reward != b.reward:
        return False
    if a.sig is None or b.sig is None:
        return True
    return float(np.mean(np.abs(a.sig - b.sig))) < ORDER_SIG_SAME


def bar_shift(before, after, grid, expect=None):
    """訂單列滑了多少像素（往左滑是負的）：用前後兩張畫面上同一張訂單對齊。

    每一種可能的位移都檢查「前後兩張畫面看得到的地方是不是全部對得上」，
    （獎勵一樣的訂單靠托盤縮圖分辨）。對得上的不只一個時：
      - 原地也全部對得上，就是沒動（滑到底了）；
      - 不然挑最接近 expect（這次應該滑多少）的。
    都對不上回傳 None。
    """
    tol = 0.3 * grid.cw
    lo, hi = grid.at(BAR_EDGE[0] + 0.5, 0)[0], grid.at(BAR_EDGE[1] - 0.5, 0)[0]

    def fits(dx, same):
        hits = 0
        for src, dst, d in ((before, after, dx), (after, before, -dx)):
            for o in src:
                p = o.x + d
                if not lo <= p <= hi:
                    continue
                if not any(abs(q.x - p) <= tol and same(o, q) for q in dst):
                    return None
                hits += 1
        return hits

    def solve(same, keep=lambda dx: True):
        cands = sorted({round(a.x - b.x) for b in before for a in after if same(a, b)})
        return [(dx, h) for dx in cands if keep(dx) for h in [fits(dx, same)] if h]

    ok = solve(_same_order)
    if not ok and expect is not None:
        # 托盤縮圖不可靠的時候：托盤上的東西會上下晃（她 12/16 同一張單差到 0.075），
        # 系統廣播「恭喜 XXX 招募…」的橫幅會整條蓋過托盤（差到 0.24）。
        # 改成只比獎勵和位置，但只收「整條只有這一種對法」而且位移接近這次應該滑的量
        # （或沒動）的。有兩種以上對得上（獎勵重複、滑到一半卡到底）就不猜
        loose = sorted(solve(lambda a, b: a.reward == b.reward))
        groups = []                         # 每張單算出來的位移差幾個像素，算同一種對法
        for dx, h in loose:
            if groups and dx - groups[-1][-1][0] <= tol:
                groups[-1].append((dx, h))
            else:
                groups.append([(dx, h)])
        if len(groups) == 1:
            dx = max(groups[0], key=lambda t: t[1])[0]
            if abs(dx - expect) <= 0.5 * grid.cw or abs(dx) <= tol:
                ok = groups[0]
    if not ok:
        return None
    still = [dx for dx, h in ok if abs(dx) <= tol]
    if still:
        return still[0]                     # 原地也全部對得上：沒動
    if expect is None:
        return max(ok, key=lambda t: (t[1], -abs(t[0])))[0]
    return min(ok, key=lambda t: abs(t[0] - expect))[0]


def read_orders(img, items, grid):
    """看得到的訂單：獎勵 +N、托盤上的物品位置、綠勾、完成按鈕。

    要知道每樣東西的名字和等級，得點那個圖示看圖鑑，這裡不做。
    """
    ya, yb = grid.at(0, ORDER_BAND[0])[1], grid.at(0, ORDER_BAND[1])[1]
    orders = []
    for t, x, y, *_ in items:
        m = REWARD_RE.match(t.strip())
        if not m or not (ya <= y <= yb):
            continue
        o = wd.Order(reward=int(m.group(1)), x=x)
        o.tray = tray_span(x, grid.cw)
        o.sig = tray_sig(img, o.tray, y, grid.cw)
        # 訂單列捲到一半、托盤被視窗邊緣切掉的，不點（猜的位置可能在視窗外面）
        # （視窗左右有黑邊，要用遊戲畫面的邊緣算，不是視窗的）
        left, right = grid.at(BAR_EDGE[0], 0)[0], grid.at(BAR_EDGE[1], 0)[0]
        if o.tray[0] >= max(left, 0) and o.tray[1] <= min(right, img.shape[1]):
            o.slots = slot_guesses(o.tray, y, grid.cw)
        orders.append(o)
    # 「完成」按鈕歸給它正下方那張訂單
    for t, x, y, *_ in items:
        if t.strip() == "完成" and ya - 0.3 * grid.cw <= y <= yb:
            best = min(orders, key=lambda o: abs(o.x - 0.9 * grid.cw - x), default=None)
            if best is not None:
                best.done_at = (x, y)
    orders.sort(key=lambda o: o.x)
    return orders

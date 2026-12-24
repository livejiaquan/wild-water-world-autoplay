"""在城戰地圖上找城市頭上那個「VS」，推算城市在哪裡。

正中央點不開城市小視窗時的備援（siege_bot）。用圖形比對、不讀字：
OCR 會把它讀成「V5」「VSO」，旁邊的比數和玩家名字也常黏在一起。
實測 4 張地圖相似度都在 0.9 以上，小視窗／艦隊視窗／面板最高不到 0.6。

樣板直接寫在程式裡，因為更新程式只會複製 waterbot/*.py。
"""
import base64

import cv2
import numpy as np

_PNG = (
    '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'
)

_TPL = cv2.imdecode(np.frombuffer(base64.b64decode(_PNG), np.uint8), cv2.IMREAD_GRAYSCALE)
_TPL_H = 1288              # 樣板取自這個高度的畫面

MATCH_MIN = 0.75           # 相似度門檻（有 VS 的 >= 0.9，沒有的 < 0.6）
WORK_H = 960               # 縮到這個高度再比，省時間
NEAR = 0.12                # 推算的城市離畫面中央超過這個（佔畫面高）就不算，可能是別座城
LABEL_BELOW = 1.15         # 城市名牌在 VS 下方幾個「VS 字高」
BODY_BELOW = 2.6           # 城市本體在 VS 下方幾個「VS 字高」


def find_vs(img, centre):
    """找離 centre（比例）最近的 VS。回傳 (VS 的 x, y, 字高)，找不到回 None。"""
    h, w = img.shape[:2]
    k = min(1.0, WORK_H / h)
    x0, x1 = int(0.15 * w), int(0.85 * w)
    y0, y1 = int(0.30 * h), int(0.70 * h)
    area = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    if k < 1:
        area = cv2.resize(area, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    cx, cy = (centre[0] * w - x0) * k, (centre[1] * h - y0) * k
    hits = []
    for z in np.arange(0.70, 1.21, 0.05):
        z *= h * k / _TPL_H
        tpl = cv2.resize(_TPL, None, fx=z, fy=z, interpolation=cv2.INTER_AREA)
        th, tw = tpl.shape
        if th >= area.shape[0] or tw >= area.shape[1]:
            continue
        score = cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED)
        for y, x in zip(*np.nonzero(score >= MATCH_MIN)):
            hits.append((float(score[y, x]), x + tw / 2, y + th / 2, th))
    if not hits:
        return None
    # 同一個 VS 會在好幾個大小、好幾個像素上命中：先找離中央最近的，再取它附近最像的
    near = min(hits, key=lambda m: (m[1] - cx) ** 2 + (m[2] - cy) ** 2)
    _, x, y, th = max(m for m in hits
                      if abs(m[1] - near[1]) < near[3] and abs(m[2] - near[2]) < near[3])
    return int(x / k) + x0, int(y / k) + y0, th / k


def _score_middle(img, x, y, th):
    """整排比數（0+4 VS 13+716）左右的中間。

    城市在整排比數的正下方，不是在 VS 的正下方：兩邊數字長短不同，VS 會偏掉。
    比數是白字，從 VS 往左右把相鄰的白字接起來。"""
    h, w = img.shape[:2]
    band = img[max(0, int(y - 0.4 * th)):int(y + 0.4 * th)]
    hsv = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
    cols = np.nonzero(((hsv[..., 1] <= 60) & (hsv[..., 2] >= 190)).sum(axis=0) >= 0.20 * th)[0]
    ends = []
    for side in (-1, 1):
        edge = x + side * 0.6 * th
        for c in (cols[::-1] if side < 0 else cols):
            gap = (c - edge) * side
            if gap > 0.7 * th or (c - x) * side > 6 * th:
                break
            if gap > 0:
                edge = c
        ends.append(edge)
    return int(sum(ends) / 2)


def city_points(img, centre):
    """用 VS 推算城市的兩個落點：(名牌, 本體)。沒看到 VS、或離中央太遠回 None。

    點在 VS 字上沒反應（使用者實測），所以落點都在它下方。"""
    hit = find_vs(img, centre)
    if hit is None:
        return None
    h, w = img.shape[:2]
    x, y, th = hit
    x = _score_middle(img, x, y, th)
    label = (x, int(y + LABEL_BELOW * th))
    if abs(label[0] - centre[0] * w) > NEAR * h or abs(label[1] - centre[1] * h) > NEAR * h:
        return None
    return label, (x, int(y + BODY_BELOW * th))

"""介面上的吉祥物：胖鯊鯊、瘦鯊鯊和蕉蕉。

平常安靜躲在卡片上框後面；隔一陣子會冒出來站在框線上蹦一蹦、走一走、
講一句（鯊鯊只會說「鯊鯊鯊」，蕉蕉只會說「蕉」），再縮回去。
點牠們會有小反應，雙擊空白處也能隨時把牠們叫出來玩；任務收工或遇到狀況時
也會低調探頭陪你（有冷卻時間，不會搶走對執行紀錄的注意力）。
"""
import math
import random
import time
import tkinter as tk

from widgets import C, font, mix, rounded_points, rounded_rect

INK = "#22303f"
MOUTH = "#9b3344"
TONGUE = "#ff8296"
BLUSH = "#ff9db0"
BELLY = "#f6f8fb"
YEL, YEL2, STEM, SHOE = "#ffd95a", "#e9b82c", "#7a5534", "#ff7b7b"

FRAME_MS = 33                 # 約 30 fps
FIRST_GAP = (8, 18)           # 開介面後多久第一次出場（秒）
GAP = (40, 115)               # 之後每段之間隔多久（秒）


# ---- 幾何小工具 ---------------------------------------------------------
def _cubic(p0, p1, p2, p3, n=12):
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append((u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                    u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]))
    return out


def _quad(p0, p1, p2, n=8):
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0],
                    u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
    return out


def _path(start, *segs):
    """segs: ("C", p1, p2, p3) / ("Q", p1, p2) / ("L", p)。回傳折線頂點。"""
    pts, cur = [start], start
    for s in segs:
        if s[0] == "C":
            pts += _cubic(cur, s[1], s[2], s[3])
        elif s[0] == "Q":
            pts += _quad(cur, s[1], s[2])
        else:
            pts.append(s[1])
        cur = pts[-1]
    return pts


def _ellipse(cx, cy, rx, ry, rot=0.0, n=24):
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    out = []
    for i in range(n):
        a = 2 * math.pi * i / n
        x, y = rx * math.cos(a), ry * math.sin(a)
        out.append((cx + x * c - y * s, cy + x * s + y * c))
    return out


def _clip(subject, clipper):
    """Sutherland–Hodgman：把多邊形 subject 裁到凸多邊形 clipper 裡面（鯊魚白肚子用）。"""
    def inside(p, a, b, sign):
        return sign * ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) >= 0

    def cross(p, q, a, b):
        x1, y1, x2, y2 = p[0], p[1], q[0], q[1]
        x3, y3, x4, y4 = a[0], a[1], b[0], b[1]
        d = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
        if abs(d) < 1e-9:
            return q
        t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / d
        return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))

    area = sum(clipper[i - 1][0] * clipper[i][1] - clipper[i][0] * clipper[i - 1][1]
               for i in range(len(clipper)))
    sign = 1 if area > 0 else -1
    out = subject
    for i in range(len(clipper)):
        a, b = clipper[i - 1], clipper[i]
        src, out = out, []
        for j in range(len(src)):
            p, q = src[j - 1], src[j]
            if inside(q, a, b, sign):
                if not inside(p, a, b, sign):
                    out.append(cross(p, q, a, b))
                out.append(q)
            elif inside(p, a, b, sign):
                out.append(cross(p, q, a, b))
        if not out:
            break
    return out


def _rot(pts, pivot, deg):
    if not deg:
        return pts
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    px, py = pivot
    return [(px + (x - px) * c - (y - py) * s, py + (x - px) * s + (y - py) * c) for x, y in pts]


# ---- 角色造型 -----------------------------------------------------------
def _shark_shapes(a, b, body, edge):
    cx, cy, x0 = 100, 80, 100 - a
    sw = 2.4
    bodyp = _path((x0, cy),
                  ("C", (cx - a * .6, cy - b), (cx + a * .45, cy - b * 1.15), (cx + a, cy - b * .1)),
                  ("C", (cx + a * 1.08, cy + b * .3), (cx + a * .9, cy + b * .9), (cx + a * .5, cy + b * .95)),
                  ("C", (cx, cy + b * 1.05), (cx - a * .6, cy + b * .8), (x0, cy)))[:-1]
    fx, ft = cx - a * .12, cy - b * .84
    ex, ey, r = cx + a * .55, cy - b * .08, max(6.2, b * .2)
    mx, my = cx + a * .76, cy + b * .42
    px, py = cx + a * .12, cy + b * .6
    gx = cx + a * .3
    fin = dict(fill=body, outline=edge, width=sw)
    gill = mix(body, edge, .55)
    shapes = [
        ("poly", _path((x0 + 6, cy - 2), ("C", (x0 - 6, cy - 8), (x0 - 20, cy - 26), (x0 - 14, cy - 31)),
                       ("C", (x0 - 6, cy - 33), (x0 + 2, cy - 16), (x0 + 8, cy - 6))), "tail", None, fin),
        ("poly", _path((x0 + 6, cy + 2), ("C", (x0 - 4, cy + 6), (x0 - 16, cy + 18), (x0 - 12, cy + 23)),
                       ("C", (x0 - 4, cy + 24), (x0 + 2, cy + 12), (x0 + 8, cy + 5))), "tail", None, fin),
        ("poly", _path((fx - 13, ft + 8), ("C", (fx - 9, ft - 8), (fx - 1, ft - 17), (fx + 5, ft - 16)),
                       ("C", (fx + 10, ft - 15), (fx + 10, ft - 4), (fx + 14, ft + 8))), None, None, fin),
        ("poly", bodyp, None, None, dict(fill=body, outline="", width=0)),
        ("poly", _clip(_ellipse(cx + a * .15, cy + b * .82, a * 1.02, b * .56, n=40), bodyp),
         None, None, dict(fill=BELLY, outline="", width=0)),
        ("poly", bodyp, None, None, dict(fill="", outline=edge, width=sw)),
        ("line", _path((gx, cy - b * .28), ("Q", (gx - 3, cy - b * .06), (gx, cy + b * .16))),
         None, None, dict(fill=gill, width=1.6)),
        ("line", _path((gx + 5, cy - b * .3), ("Q", (gx + 2, cy - b * .08), (gx + 5, cy + b * .14))),
         None, None, dict(fill=gill, width=1.6)),
        ("poly", _ellipse(px - 3, py + 8, 6, 10.5, 38), "fin", None, fin),
        ("poly", _ellipse(ex, ey, r, r, n=20), "eye", None, dict(fill=INK, outline="", width=0)),
        ("poly", _ellipse(ex + r * .32, ey - r * .36, r * .4, r * .4, n=12), "eye", None,
         dict(fill="#ffffff", outline="", width=0)),
        ("poly", _ellipse(ex - r * .35, ey + r * .38, r * .17, r * .17, n=10), "eye", None,
         dict(fill="#ffffff", outline="", width=0)),
        ("poly", _ellipse(ex - r - 3, ey + r + 2, 6.5, 3.6, n=16), None, None,
         dict(fill=mix(body, BLUSH, .75), outline="", width=0)),
        ("line", _path((mx - 6, my), ("Q", (mx - 3, my + 4), (mx, my)), ("Q", (mx + 3, my + 4), (mx + 6, my))),
         None, "closed", dict(fill=INK, width=2)),
        ("poly", _path((mx - 5, my - 1), ("Q", (mx, my + 11), (mx + 5, my - 1))), None, "open",
         dict(fill=MOUTH, outline=INK, width=1.8)),
        ("poly", _path((mx - 2.6, my + 4.5), ("Q", (mx, my + 8), (mx + 2.6, my + 4.5))), None, "open",
         dict(fill=TONGUE, outline="", width=0)),
    ]
    pivots = {"tail": (x0 + 8, cy), "fin": (px, py), "eye": (ex, ey)}
    return shapes, pivots


def _banana_shapes():
    blush = mix(YEL, BLUSH, .8)
    arm = dict(fill=STEM, width=5)
    hand = dict(fill="#ffffff", outline=STEM, width=2)
    shapes = [
        ("line", [(40, 156), (37, 172)], "legL", None, arm),
        ("poly", _ellipse(34, 175, 8.5, 5, n=16), "legL", None, dict(fill=SHOE, outline="", width=0)),
        ("line", [(62, 156), (65, 172)], "legR", None, arm),
        ("poly", _ellipse(68, 175, 8.5, 5, n=16), "legR", None, dict(fill=SHOE, outline="", width=0)),
        ("line", [(22, 116), (10, 126)], "armL", None, arm),
        ("poly", _ellipse(8, 128, 5.5, 5.5, n=14), "armL", None, hand),
        ("line", [(80, 114), (92, 124)], "armR", None, arm),
        ("poly", _ellipse(94, 126, 5.5, 5.5, n=14), "armR", None, hand),
        ("poly", _path((60, 32), ("C", (20, 50), (12, 122), (42, 156)), ("C", (55, 170), (80, 168), (84, 154)),
                       ("C", (72, 126), (72, 84), (80, 42)))[:-1], None, None,
         dict(fill=YEL, outline=YEL2, width=3)),
        ("line", _path((78, 52), ("C", (71, 86), (71, 124), (80, 150))), None, None,
         dict(fill=mix(YEL, YEL2, .6), width=3)),
        ("poly", _path((60, 32), ("L", (63, 17)), ("Q", (68, 12), (74, 16)), ("L", (80, 42))), None, None,
         dict(fill=STEM, outline="", width=0)),
        ("poly", _ellipse(38, 100, 5.4, 5.4, n=16), "eye", None, dict(fill=INK, outline="", width=0)),
        ("poly", _ellipse(59, 98, 5.4, 5.4, n=16), "eye", None, dict(fill=INK, outline="", width=0)),
        ("poly", _ellipse(39.8, 98, 2.1, 2.1, n=10), "eye", None, dict(fill="#ffffff", outline="", width=0)),
        ("poly", _ellipse(60.8, 96, 2.1, 2.1, n=10), "eye", None, dict(fill="#ffffff", outline="", width=0)),
        ("poly", _ellipse(30, 110, 6, 3.6, n=14), None, None, dict(fill=blush, outline="", width=0)),
        ("poly", _ellipse(68, 107, 6, 3.6, n=14), None, None, dict(fill=blush, outline="", width=0)),
        ("line", _path((43, 111), ("Q", (46, 115), (49, 111)), ("Q", (52, 115), (55, 111))), None, "closed",
         dict(fill=INK, width=2.4)),
        ("poly", _path((43, 110), ("Q", (49, 124), (56, 110))), None, "open",
         dict(fill=MOUTH, outline=INK, width=2)),
        ("poly", _path((46, 116), ("Q", (49, 120), (53, 116))), None, "open", dict(fill=TONGUE, outline="", width=0)),
    ]
    pivots = {"legL": (40, 156), "legR": (62, 156), "armL": (22, 116), "armR": (80, 114), "eye": (48.5, 99)}
    return shapes, pivots


class Actor:
    """一隻角色：造型 + 目前的狀態（位置、冒出來多少、姿勢、眨眼、嘴巴）。"""

    def __init__(self, canvas, kind, height, line, **look):
        self.cv, self.kind, self.line = canvas, kind, line
        if kind == "shark":
            a, b = look["a"], look["b"]
            self.shapes, self.pivots = _shark_shapes(a, b, look["body"], look["edge"])
            # 鯊鯊頭朝上站著：整隻轉 -90 度，尾巴尖當腳底
            x0 = 100 - a
            self.anchor = (80, -(x0 - 17.5))
            top = -(100 + a * 1.1 + 3)
            self.unit_w = 2 * b + 44
            self.unit_h = self.anchor[1] - top
        else:
            self.shapes, self.pivots = _banana_shapes()
            self.anchor = (51, 180)
            self.unit_w, self.unit_h = 96, 168
        self.s = height / self.unit_h
        self.w, self.h = self.unit_w * self.s, height
        self.st = dict(x=0.0, rise=1.0, dy=0.0, sx=1.0, sy=1.0, theta=0.0, eye=1.0,
                       tail=0.0, fin=0.0, legL=0.0, legR=0.0, armL=0.0, armR=0.0)
        self.flip, self.mouth, self.text, self.side = 1, False, None, None
        self.phase = random.random() * 10
        self.next_blink = 0.0
        self.poked_until = 0.0
        self.last_rect = None
        # 腳底在卡片邊框上的微弱接觸陰影
        self.shadow = canvas.create_oval(0, 0, 1, 1,
                                         fill=mix(C["BG"], C["SHADOW"], 0.45), outline="")
        self.items = []
        for kind_, _pts, _part, _show, style in self.shapes:
            if kind_ == "poly":
                it = canvas.create_polygon(0, 0, 0, 0, 0, 0, fill=style["fill"],
                                           outline=style.get("outline", ""), width=style["width"] * self.s,
                                           joinstyle=tk.ROUND)
            else:
                it = canvas.create_line(0, 0, 0, 0, fill=style["fill"], width=style["width"] * self.s,
                                        capstyle=tk.ROUND, joinstyle=tk.ROUND)
            self.items.append(it)
        self.bubble = [
            rounded_rect(canvas, 0, 0, 1, 1, 7,
                         fill=C["BUBBLE_BG"], outline=C["BUBBLE_EDGE"], width=1),
            canvas.create_polygon(0, 0, 0, 0, 0, 0, fill=C["BUBBLE_BG"], outline=""),
            canvas.create_text(0, 0, text="", fill=C["BUBBLE_FG"], font=font(10, "bold")),
        ]
        for it in [self.shadow, *self.items, *self.bubble]:
            canvas.itemconfigure(it, state="hidden")

    @property
    def max_x(self):
        return max(0.0, self.cv.winfo_width() - self.w - 8)

    @property
    def out(self):
        return self.st["rise"] < 0.95

    def face(self, d):
        """d>0 面向右。鯊鯊預設臉朝左；蕉蕉是正面，不用翻。"""
        if self.kind == "shark" and d:
            self.flip = -1 if d > 0 else 1

    def hit_test(self, x, y):
        if not self.out or not self.last_rect:
            return False
        x0, y0, x1, y1 = self.last_rect
        return (x0 - 6) <= x <= (x1 + 6) and (y0 - 6) <= y <= (y1 + 6)

    def draw(self, now, ground):
        st = self.st
        if not self.out:
            self.last_rect = None
            for it in [self.shadow, *self.items, *self.bubble]:
                self.cv.itemconfigure(it, state="hidden")
            return
        breath = math.sin((now + self.phase) * 2 * math.pi / 3.6)
        sx = st["sx"] * (1 - .012 * breath)
        sy = st["sy"] * (1 + .02 * breath)
        th = math.radians(st["theta"])
        c, s_ = math.cos(th), math.sin(th)
        ax, ay = self.anchor
        k = self.s
        base_x = st["x"] + self.w / 2 + 4
        base_y = ground + st["rise"] * (self.h + 8) - st["dy"]
        self.last_rect = (base_x - self.w / 2, base_y - self.h,
                          base_x + self.w / 2, min(ground, base_y))

        # 腳底接觸陰影（跳起來時縮一點）
        sh_scale = max(0.35, 1.0 - st["dy"] / 18.0) * max(0.0, 1.0 - st["rise"])
        if sh_scale > 0.12:
            sw = self.w * 0.34 * sh_scale
            self.cv.coords(self.shadow, base_x - sw, ground - 3, base_x + sw, ground + 1)
            self.cv.itemconfigure(self.shadow, state="normal")
        else:
            self.cv.itemconfigure(self.shadow, state="hidden")

        angles = dict(st)
        if self.kind == "shark":
            angles["tail"] = st["tail"] + 4 * math.sin((now + self.phase) * 2 * math.pi / 2.6)
        upright = self.kind == "shark"
        for it, (kind_, pts, part, show, _style) in zip(self.items, self.shapes):
            if show and (show == "open") != self.mouth:
                self.cv.itemconfigure(it, state="hidden")
                continue
            if part == "eye":
                px, py = self.pivots["eye"]
                e = st["eye"]
                pts = [(px + (x - px) * e, y) for x, y in pts] if upright else \
                      [(x, py + (y - py) * e) for x, y in pts]
            elif part:
                pts = _rot(pts, self.pivots[part], angles[part])
            flat = []
            for x, y in pts:
                if upright:
                    x, y = y, -x
                qx, qy = (x - ax) * self.flip * sx, (y - ay) * sy
                flat += (base_x + (qx * c - qy * s_) * k, base_y + (qx * s_ + qy * c) * k)
            self.cv.coords(it, *flat)
            self.cv.itemconfigure(it, state="normal")
        self._draw_bubble(base_x, base_y - self.h)

    def _draw_bubble(self, cx, top):
        box, tip, txt = self.bubble
        if not self.text:
            self.side = None
            for it in self.bubble:
                self.cv.itemconfigure(it, state="hidden")
            return
        self.cv.itemconfigure(txt, text=self.text, state="normal")
        x0, y0, x1, y1 = self.cv.bbox(txt)
        tw, thh = x1 - x0, y1 - y0
        bw, bh = tw + 14, thh + 4
        W = self.cv.winfo_width()
        by = top + 4 - bh - 4
        if by >= 1:
            bx = min(max(cx - bw / 2, 2), max(2, W - bw - 2))
            tx = min(max(cx, bx + 8), bx + bw - 8)
            tip_pts = (tx - 3.5, by + bh - 1, tx + 3.5, by + bh - 1, tx, by + bh + 4)
        else:
            by = 2
            if self.side is None:
                self.side = cx < W / 2
            right = self.side
            bx = cx + self.w * 0.48 if right else cx - self.w * 0.48 - bw
            bx = min(max(bx, 2), max(2, W - bw - 2))
            tx = bx if right else bx + bw
            mid_y = min(by + bh - 5, max(by + 5, top + 12))
            tip_pts = (tx + (2 if right else -2), mid_y - 3.5,
                       tx + (2 if right else -2), mid_y + 3.5,
                       tx + (-4 if right else 4), mid_y)
        self.cv.coords(txt, bx + bw / 2, by + bh / 2)
        self.cv.coords(box, *rounded_points(bx, by, bx + bw, by + bh, 7))
        self.cv.itemconfigure(box, state="normal")
        self.cv.coords(tip, *tip_pts)
        self.cv.itemconfigure(tip, state="normal")
        self.cv.tag_raise(box)
        self.cv.tag_raise(tip)
        self.cv.tag_raise(txt)


EASE = {
    "linear": lambda t: t,
    "in": lambda t: t * t,
    "out": lambda t: 1 - (1 - t) ** 2,
    "inout": lambda t: 3 * t * t - 2 * t * t * t,
}


class MascotLane(tk.Canvas):
    """卡片上緣的彩蛋舞台：底邊緊貼下面主卡片的上框。"""

    def __init__(self, master, bg=None, scale=1.0, first_gap=FIRST_GAP, gap=GAP):
        bg = C["BG"] if bg is None else bg
        super().__init__(master, bg=bg, height=int(52 * scale),
                         highlightthickness=0, bd=0)
        self.gap = gap
        self.enabled = True
        self.fat = Actor(self, "shark", 42 * scale, "鯊鯊鯊", a=54, b=41, body="#6aa7dc", edge="#4a87c2")
        self.slim = Actor(self, "shark", 46 * scale, "鯊鯊鯊", a=62, b=25, body="#7fb6e4", edge="#5a93c9")
        self.ban = Actor(self, "banana", 36 * scale, "蕉")
        self.actors = [self.fat, self.slim, self.ban]
        self.tweens, self.jobs = [], []
        self.running = False
        self._last_react = {"done": 0.0, "warn": 0.0}
        self._timer = None

        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda e: self.configure(cursor="arrow"))
        self.bind("<Button-1>", self._on_click)
        self.bind("<Double-Button-1>", self._on_double_click)
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._schedule(first_gap)

    def _on_destroy(self, e):
        if e.widget is self:
            self.enabled = False
            if self._timer is not None:
                try:
                    self.after_cancel(self._timer)
                except tk.TclError:
                    pass
                self._timer = None

    def _schedule(self, span):
        if self._timer is not None:
            try:
                self.after_cancel(self._timer)
            except tk.TclError:
                pass
            self._timer = None
        if self.enabled:
            self._timer = self.after(int(random.uniform(*span) * 1000), self.play)

    def set_enabled(self, v):
        self.enabled = bool(v)
        if not self.enabled:
            if self._timer is not None:
                try:
                    self.after_cancel(self._timer)
                except tk.TclError:
                    pass
                self._timer = None
            self.tweens.clear()
            self.jobs.clear()
            self.running = False
            for a in self.actors:
                a.st["rise"] = 1.0
                a.text = None
                a.draw(time.monotonic(), self.winfo_height())
        else:
            if not self.running and self._timer is None:
                self._schedule((2, 6))

    # ---- 滑鼠互動 -------------------------------------------------------
    def _actor_at(self, x, y):
        for a in reversed(self.actors):
            if a.hit_test(x, y):
                return a
        return None

    def _on_motion(self, e):
        hit = self._actor_at(e.x, e.y) if self.enabled else None
        self.configure(cursor="hand2" if hit else "arrow")

    def _on_click(self, e):
        if not self.enabled:
            return
        a = self._actor_at(e.x, e.y)
        now = time.monotonic()
        if a and now >= a.poked_until:
            a.poked_until = now + 1.2
            self.spawn(self._poke(a))
            if not self.running:
                self.running = True
                self._frame()

    def _on_double_click(self, e):
        if self.enabled and not self.running and not self._actor_at(e.x, e.y):
            self.play()

    # ---- 動畫引擎：補間 + generator 劇本 --------------------------------
    def T(self, actor, ms, ease="inout", **to):
        now = time.monotonic()
        for k, v in to.items():
            self.tweens = [t for t in self.tweens if not (t[0] is actor and t[1] == k)]
            self.tweens.append([actor, k, actor.st[k], v, now, ms / 1000, EASE[ease]])
        return ms

    def spawn(self, gen):
        job = {"gen": gen, "wake": 0.0, "done": False}
        self.jobs.append(job)
        return job

    def together(self, *gens):
        jobs = [self.spawn(g) for g in gens]
        while not all(j["done"] for j in jobs):
            yield FRAME_MS

    def play(self):
        """隨機演一段戲。"""
        self._timer = None
        if not self.enabled:
            return
        if self.running or not self.winfo_ismapped() or self.winfo_width() < 56:
            self._schedule(self.gap)
            return
        self.running = True
        self.spawn(self._episode())
        self._frame()

    def react(self, kind):
        """對執行狀態做低調反應（done / warn），內建冷卻避免洗版。"""
        if not self.enabled or self.running or not self.winfo_ismapped() or self.winfo_width() < 56:
            return
        now = time.monotonic()
        cooldown = 25.0 if kind == "done" else 45.0
        if now - self._last_react.get(kind, 0.0) < cooldown:
            return
        self._last_react[kind] = now
        if self._timer is not None:
            try:
                self.after_cancel(self._timer)
            except tk.TclError:
                pass
            self._timer = None
        self.running = True
        self.spawn(self._celebrate() if kind == "done" else self._curious())
        self._frame()

    def _frame(self):
        if not self.enabled:
            return
        now = time.monotonic()
        for t in self.tweens[:]:
            actor, key, a, b, t0, dur, ease = t
            p = 1.0 if dur <= 0 else min(1.0, (now - t0) / dur)
            actor.st[key] = a + (b - a) * ease(p)
            if p >= 1:
                self.tweens.remove(t)
        for job in self.jobs[:]:
            while not job["done"] and job["wake"] <= now:
                try:
                    job["wake"] = now + next(job["gen"]) / 1000
                except StopIteration:
                    job["done"] = True
                    self.jobs.remove(job)
        for a in self.actors:
            if a.out and now >= a.next_blink:
                a.next_blink = now + random.uniform(1.8, 4.5)
                self.spawn(self._blink(a, twice=random.random() < .25))
        ground = self.winfo_height()
        for a in self.actors:
            a.draw(now, ground)
        if self.jobs or self.tweens:
            self.after(FRAME_MS, self._frame)
        else:
            self.running = False
            for a in self.actors:
                a.draw(now, ground)
            self._schedule(self.gap)

    # ---- 小動作 ---------------------------------------------------------
    def _blink(self, a, twice=False):
        for _ in range(2 if twice else 1):
            yield self.T(a, 80, "in", eye=.08)
            yield self.T(a, 90, "out", eye=1)
            yield 90

    def up(self, a, to=0.0, ms=620):
        a.next_blink = time.monotonic() + random.uniform(.6, 1.5)
        yield self.T(a, ms * .7, "out", rise=to - .06)
        yield self.T(a, ms * .3, "inout", rise=to)

    def down(self, a, ms=520):
        yield self.T(a, ms * .25, "out", rise=a.st["rise"] - .05)
        yield self.T(a, ms * .75, "in", rise=1.0)
        a.text = None

    def hop(self, a, height=6):
        yield self.T(a, 85, "out", sx=1.1, sy=.88)
        yield self.T(a, 190, "out", sx=.95, sy=1.05, dy=height)
        yield self.T(a, 190, "in", sx=1.0, sy=1.0, dy=0)
        yield self.T(a, 70, "out", sx=1.07, sy=.93)
        yield self.T(a, 90, "inout", sx=1.0, sy=1.0)

    def say(self, a):
        for i in range(len(a.line)):
            a.text, a.mouth = a.line[:i + 1], True
            yield self.T(a, 100, "out", sx=1.04, sy=.96)
            yield self.T(a, 70, "inout", sx=1.0, sy=1.0)
            a.mouth = False
            yield 110
        yield 1000
        a.text = None
        yield 150

    def _poke(self, a):
        yield from self.together(self.hop(a, 9), self.wave(a))
        if not a.text:
            yield from self.say(a)

    def move_to(self, a, x):
        x = max(0.0, min(a.max_x, x))
        d = x - a.st["x"]
        if abs(d) < 1:
            return
        a.face(d)
        if a.kind == "shark":
            while abs(x - a.st["x"]) > 1:
                nx = a.st["x"] + math.copysign(min(12, abs(x - a.st["x"])), d)
                self.T(a, 535, "inout", x=nx)
                yield from self.hop(a, 5)
                yield random.uniform(60, 220)
        else:
            steps = max(1, round(abs(d) / 8))
            self.T(a, steps * 210, "linear", x=x)
            for i in range(steps):
                s = 1 if i % 2 else -1
                yield self.T(a, 210, "inout", legL=22 * s, legR=-22 * s, theta=-3 * s, dy=1.5 * (i % 2))
            yield self.T(a, 160, "inout", legL=0, legR=0, theta=0, dy=0)

    def wave(self, a):
        part, seq = ("armR", (-80, -50, -80, 0)) if a.kind == "banana" else ("fin", (-30, -5, -30, 0))
        for v in seq:
            yield self.T(a, 275, "inout", **{part: v})

    def sway(self, a):
        arms = a.kind == "banana"
        for _ in range(2):
            for th, dy in ((-7, 2), (0, 0), (7, 2), (0, 0)):
                extra = dict(armL=50 if th else 0, armR=-50 if th else 0) if arms else {}
                yield self.T(a, 325, "inout", theta=th, dy=dy, **extra)

    # ---- 劇本：隨機抽一段 + 狀態反應 ------------------------------------
    def _episode(self):
        yield from random.choice((self._peek, self._cross, self._duet, self._parade))()

    def _celebrate(self):
        a = random.choice(self.actors)
        a.st["x"] = random.uniform(a.max_x * 0.2, max(a.max_x * 0.8, 1.0))
        a.face(random.choice((-1, 1)))
        yield from self.up(a, 0.0, 520)
        yield from self.together(self.hop(a, 8), self.wave(a))
        yield from self.say(a)
        yield from self.down(a, 460)

    def _curious(self):
        a = random.choice(self.actors)
        a.st["x"] = random.uniform(a.max_x * 0.55, max(a.max_x * 0.92, 1.0))
        a.face(-1)
        yield from self.up(a, 0.52, 620)
        yield 550
        yield from self._blink(a, twice=True)
        yield 800
        yield from self.down(a, 460)

    def _peek(self):
        """只探出上半身，眨眨眼，有時說一句。"""
        a = random.choice(self.actors)
        a.st["x"] = random.uniform(0, a.max_x)
        a.face(random.choice((-1, 1)))
        yield from self.up(a, .45, 700)
        yield 700
        yield from self._blink(a)
        yield 400
        if random.random() < .6:
            yield from self.say(a)
        else:
            yield 600
        yield from self.down(a, 480)

    def _cross(self):
        """從一邊冒出來，走到中間講一句，再走到另一邊縮回去。"""
        a = random.choice(self.actors)
        right = random.random() < .5
        a.st["x"] = a.max_x if right else 0.0
        a.face(-1 if right else 1)
        yield from self.up(a)
        yield 400
        yield from self.move_to(a, a.max_x * (.45 if right else .55))
        yield 300
        yield from self.say(a)
        if random.random() < .5:
            yield from self.wave(a)
        yield from self.move_to(a, 0.0 if right else a.max_x)
        yield 250
        yield from self.down(a)

    def _duet(self):
        """鯊鯊說鯊鯊鯊，蕉蕉從另一邊冒出來回一聲蕉。"""
        s, b = random.choice((self.fat, self.slim)), self.ban
        s.st["x"], b.st["x"] = 4.0, max(4.0, b.max_x - 4)
        s.face(1)
        yield from self.up(s)
        yield 300
        yield from self.hop(s)
        yield from self.say(s)
        yield from self.up(b)
        yield 200
        yield from self.say(b)
        yield from self.together(self.hop(s), self.wave(b))
        yield 400
        self.spawn(self.down(s))
        yield 180
        yield from self.down(b)

    def _parade(self):
        """三隻排隊冒出來，一起慢慢晃兩下。"""
        order = [self.fat, self.ban, self.slim]
        room = max(0.0, self.winfo_width() - 8 - sum(a.w for a in order))
        gap = max(0.0, room / 2)
        x = 0.0
        for a in order:
            a.st["x"] = x
            x += a.w + gap
        self.fat.face(1)
        self.slim.face(-1)
        for a in order:
            self.spawn(self.up(a))
            yield 260
        yield 700
        jobs = []
        for i, a in enumerate(order):
            jobs.append(self.spawn(self._delayed(i * 120, self.sway(a))))
        while not all(j["done"] for j in jobs):
            yield FRAME_MS
        yield from self.say(self.fat)
        yield from self.say(self.ban)
        for a in (self.slim, self.ban, self.fat):
            self.spawn(self.down(a))
            yield 200
        yield 600

    @staticmethod
    def _delayed(ms, gen):
        yield ms
        yield from gen

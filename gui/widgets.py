"""介面用的自製元件與視覺設計系統。

macOS 上 Tkinter 原生按鈕與圓角控制項受限，所以卡片、輸入框、按鈕、分段切換、
滑動開關、狀態膠囊都透過 Canvas 幾何繪製，確保 Retina 螢幕下線條銳利、對齊工整。
"""
import math
import tkinter as tk

# ---- 配色（沉穩深海板岩 + 柔和海水青綠）------------------------------
BG = "#0c1016"          # 視窗底色
CARD = "#141a23"        # 主卡片底色
CARD_HI = "#1b2330"     # 卡片內柔和高亮區（選項槽、統計格、輸入框）
CARD_HOVER = "#222c3c"  # 滑過微亮底色
BORDER = "#242e3d"      # 1px 細邊框
BORDER_HI = "#324054"   # 較強調的邊框
TEXT = "#eef2f6"
MUTED = "#94a3b8"
FAINT = "#64748b"
ACCENT = "#2dd4bf"      # 海水青綠
GREEN = "#22c55e"
AMBER = "#f59e0b"
RED = "#ef4444"
BLUE = "#60a5fa"
LOG_BG = "#090d12"      # 執行紀錄深槽底色

FONT = "PingFang TC"
MONO = "Menlo"


def font(size, weight="normal"):
    return (FONT, size, weight)


def mix(color, other, t):
    """兩個顏色線性混合，t=0 是 color，t=1 是 other。"""
    t = max(0.0, min(1.0, t))
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def rounded_points(x0, y0, x1, y1, r, steps=7):
    """產生真圓弧角的頂點座標，確保 Retina 下邊角滑順不捏扁。"""
    w = max(0.0, x1 - x0)
    h = max(0.0, y1 - y0)
    r = max(0.0, min(r, w / 2, h / 2))
    if r <= 0.5:
        return [x0, y0, x1, y0, x1, y1, x0, y1]
    pts = []
    corners = (
        (x1 - r, y0 + r, -math.pi / 2, 0.0),
        (x1 - r, y1 - r, 0.0, math.pi / 2),
        (x0 + r, y1 - r, math.pi / 2, math.pi),
        (x0 + r, y0 + r, math.pi, 3 * math.pi / 2),
    )
    for cx, cy, a0, a1 in corners:
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * (i / steps)
            pts.append(cx + r * math.cos(a))
            pts.append(cy + r * math.sin(a))
    return pts


def rounded_rect(canvas, x0, y0, x1, y1, r, **kw):
    """畫真圓角矩形。"""
    return canvas.create_polygon(rounded_points(x0, y0, x1, y1, r), **kw)


class RoundedCard(tk.Frame):
    """真圓角卡片容器：底層 Canvas 繪製圓角與 1px 細邊框，內層對齊留白。"""

    def __init__(self, master, *, bg=BG, fill=CARD, border=BORDER,
                 radius=14, padx=20, pady=16):
        super().__init__(master, bg=bg, highlightthickness=0, bd=0)
        self._fill = fill
        self._border = border
        self._radius = radius
        self._bg_canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self._bg_canvas.place(x=0, y=0, relwidth=1, relheight=1)

        # 內縮避開四角弧線；實際視覺 padding = inset + inner_pad，維持總留白等於 padx/pady
        inset_x = max(6, min(padx, radius // 2 + 2)) if padx else 4
        inset_y = max(6, min(pady, radius // 2 + 2)) if pady else 4
        self.inner = tk.Frame(
            self, bg=fill,
            padx=max(0, padx - inset_x),
            pady=max(0, pady - inset_y),
        )
        self.inner.pack(fill="both", expand=True, padx=inset_x, pady=inset_y)
        self._last_size = (0, 0)
        self.bind("<Configure>", self._on_configure, add="+")

    def _on_configure(self, e):
        size = (e.width, e.height)
        if size == self._last_size or e.width < 8 or e.height < 8:
            return
        self._last_size = size
        self._redraw(e.width, e.height)

    def _redraw(self, w, h):
        cv = self._bg_canvas
        cv.delete("all")
        rounded_rect(cv, 1, 1, w - 1, h - 1, self._radius,
                     fill=self._fill, outline=self._border, width=1)
        # 頂緣極淡高光，帶出沉穩的層次感
        r = min(self._radius, w / 2 - 2)
        if self._border and w > 2 * r + 10:
            cv.create_line(r + 2, 2, w - r - 2, 2,
                           fill=mix(self._fill, "#ffffff", 0.045), width=1)

    def set_style(self, *, fill=None, border=None):
        if fill is not None:
            self._fill = fill
            self.inner.configure(bg=fill)
        if border is not None:
            self._border = border
        w, h = self.winfo_width(), self.winfo_height()
        if w >= 8 and h >= 8:
            self._redraw(w, h)


def card(master, padx=20, pady=16, *, bg=BG, fill=CARD, border=BORDER, radius=14):
    """建立一張圓角卡片，回傳 (outer, inner)。"""
    outer = RoundedCard(master, bg=bg, fill=fill, border=border,
                        radius=radius, padx=padx, pady=pady)
    return outer, outer.inner


class RoundButton(tk.Canvas):
    """圓角按鈕。style: "solid"（實心）、"outline"（外框）或 "soft"（淡底色）。"""

    def __init__(self, master, text, command, color, *, width=150, height=44,
                 radius=11, size=14, style="solid", bg=BG):
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.text, self.command, self.color = text, command, color
        self.w, self.h, self.r, self.size, self.style = width, height, radius, size, style
        self.enabled, self.hover, self.pressed = True, False, False
        self.bind("<Enter>", lambda e: self._set_state(hover=True))
        self.bind("<Leave>", lambda e: self._set_state(hover=False, pressed=False))
        self.bind("<ButtonPress-1>", lambda e: self._set_state(pressed=True))
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Configure>", self._on_resize, add="+")
        self._draw()

    def _on_resize(self, e):
        if e.width > 10 and e.height > 10 and (e.width != self.w or e.height != self.h):
            self.w, self.h = e.width, e.height
            self._draw()

    def _set_state(self, *, hover=None, pressed=None):
        if hover is not None:
            self.hover = hover
        if pressed is not None:
            self.pressed = pressed if self.enabled else False
        self._draw()

    def _release(self, e):
        was_pressed = self.pressed
        self.pressed = False
        inside = 0 <= e.x <= self.w and 0 <= e.y <= self.h
        self._draw()
        if self.enabled and was_pressed and inside and self.command:
            self.command()

    def set_enabled(self, v):
        self.enabled = bool(v)
        if not self.enabled:
            self.pressed = False
        self.configure(cursor="hand2" if self.enabled else "arrow")
        self._draw()

    def set_text(self, text, color=None):
        self.text = text
        if color:
            self.color = color
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = max(12, self.w), max(12, self.h)
        c = self.color
        if not self.enabled:
            fill = self["bg"] if self.style == "outline" else mix(BG, CARD_HI, 0.7)
            line, fg = BORDER, FAINT
        elif self.style == "outline":
            t = 0.22 if self.pressed else (0.12 if self.hover else 0.0)
            fill = mix(self["bg"], c, t)
            line = mix(c, BORDER_HI, 0.35 if not self.hover else 0.05)
            fg = mix(c, TEXT, 0.15)
        elif self.style == "soft":
            t = 0.26 if self.pressed else (0.18 if self.hover else 0.11)
            fill = mix(self["bg"], c, t)
            line = mix(self["bg"], c, 0.48 if self.hover else 0.30)
            fg = mix(c, "#ffffff", 0.22)
        else:
            if self.pressed:
                fill = mix(c, "#000000", 0.14)
            elif self.hover:
                fill = mix(c, "#ffffff", 0.10)
            else:
                fill = c
            line, fg = fill, "#081014"
        dy = 1 if self.pressed and self.enabled else 0
        rounded_rect(self, 1, 1 + dy, w - 1, h - 1, self.r,
                     fill=fill, outline=line, width=1)
        if self.enabled and self.style == "solid" and not self.pressed:
            r = min(self.r, w / 2 - 4)
            if w > 2 * r + 10:
                self.create_line(r + 2, 2, w - r - 2, 2,
                                 fill=mix(fill, "#ffffff", 0.24), width=1)
        self.create_text(w / 2, h / 2 + dy * 0.5, text=self.text, fill=fg,
                         font=font(self.size, "bold"))


class Segmented(tk.Canvas):
    """分段切換控制列：支援像素級圓點對齊與優雅 Hover 反饋。"""

    def __init__(self, master, items, command, *, width=335, height=38,
                 bg=BG, track=CARD, pill=CARD_HI, text_size=13):
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.items, self.command = list(items), command
        self.w, self.h, self.index = width, height, 0
        self.track, self.pill, self.text_size = track, pill, text_size
        self.hover_idx = None
        self.dots = {}
        self.badge_colors = {}
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._set_hover(None))
        self.bind("<Configure>", self._on_resize, add="+")
        self._draw()

    def _on_resize(self, e):
        if e.width > 20 and (e.width != self.w or e.height != self.h):
            self.w, self.h = e.width, e.height
            self._draw()

    def _seg_at(self, x):
        if not self.items:
            return 0
        return min(len(self.items) - 1, max(0, int(x / (self.w / len(self.items)))))

    def _motion(self, e):
        self._set_hover(self._seg_at(e.x))

    def _set_hover(self, idx):
        if idx != self.hover_idx:
            self.hover_idx = idx
            self._draw()

    def _click(self, e):
        self.select(self._seg_at(e.x))

    def select(self, i, notify=True):
        self.index = i
        self._draw()
        if notify and self.command:
            self.command(i)

    def set_dot(self, i, color=None):
        if color is None:
            self.dots.pop(i, None)
        else:
            self.dots[i] = color
        self._draw()

    def set_badge_color(self, i, color=None):
        if color is None:
            self.badge_colors.pop(i, None)
        else:
            self.badge_colors[i] = color
        self._draw()

    def _draw(self):
        self.delete("all")
        w, h = max(40, self.w), max(24, self.h)
        rounded_rect(self, 1, 1, w - 1, h - 1, 11,
                     fill=self.track, outline=BORDER, width=1)
        n = max(1, len(self.items))
        seg = w / n
        if self.hover_idx is not None and self.hover_idx != self.index:
            hx0 = self.hover_idx * seg + 3
            rounded_rect(self, hx0, 3, hx0 + seg - 6, h - 3, 8,
                         fill=mix(self.track, self.pill, 0.5), outline="")
        active_col = self.badge_colors.get(self.index, ACCENT)
        x0 = self.index * seg + 3
        rounded_rect(self, x0, 3, x0 + seg - 6, h - 3, 8,
                     fill=self.pill, outline=mix(BORDER_HI, active_col, 0.45), width=1)
        for i, name in enumerate(self.items):
            cx = seg * i + seg / 2
            dot = self.dots.get(i)
            tx = cx + (4 if dot else 0)
            tid = self.create_text(
                tx, h / 2, text=name,
                fill=TEXT if i == self.index else (TEXT if i == self.hover_idx else MUTED),
                font=font(self.text_size, "bold" if i == self.index else "normal"),
            )
            if dot:
                bx0, _, _, _ = self.bbox(tid)
                dx = max(seg * i + 10, bx0 - 6)
                self.create_oval(dx - 3, h / 2 - 3, dx + 3, h / 2 + 3,
                                 fill=dot, outline="")


class SwitchRow(tk.Frame):
    """整列可點擊的滑動開關列，內距工整對齊。"""

    def __init__(self, master, text, variable, *, bg=CARD_HI, hint=None, pady=7, padx=14):
        super().__init__(master, bg=bg, padx=padx, pady=pady, cursor="hand2")
        self.var = variable
        self._bg = bg
        self._enabled = True

        left = tk.Frame(self, bg=bg)
        left.pack(side="left", fill="x", expand=True)
        self.label = tk.Label(left, text=text, bg=bg, fg=TEXT,
                              font=font(13), anchor="w", justify="left")
        self.label.pack(anchor="w", fill="x")
        self.hint_lbl = None
        if hint:
            self.hint_lbl = tk.Label(left, text=hint, bg=bg, fg=FAINT,
                                     font=font(11), anchor="w", justify="left")
            self.hint_lbl.pack(anchor="w", fill="x", pady=(1, 0))

        self.sw = tk.Canvas(self, width=38, height=22, bg=bg,
                            highlightthickness=0, bd=0)
        self.sw.pack(side="right", padx=(12, 0))

        self._parts = [self, left, self.label, self.sw]
        if self.hint_lbl:
            self._parts.append(self.hint_lbl)
        for w in self._parts:
            w.bind("<ButtonRelease-1>", self._toggle)
            w.bind("<Enter>", lambda e: self._set_hover(True))
            w.bind("<Leave>", lambda e: self._set_hover(False))
        self.var.trace_add("write", lambda *_: self._draw())
        self._draw()

    def _toggle(self, _):
        if self._enabled:
            self.var.set(not self.var.get())

    def _set_hover(self, v):
        bg = mix(self._bg, CARD_HOVER, 0.5) if (v and self._enabled) else self._bg
        for w in self._parts:
            w.configure(bg=bg)

    def set_enabled(self, v):
        self._enabled = bool(v)
        self.configure(cursor="hand2" if self._enabled else "arrow")
        if not self._enabled:
            self._set_hover(False)
        self._draw()

    def _draw(self):
        on = bool(self.var.get())
        self.label.configure(
            fg=(TEXT if on else MUTED) if self._enabled else FAINT)
        if self.hint_lbl:
            self.hint_lbl.configure(fg=MUTED if (self._enabled and on) else FAINT)
        cv = self.sw
        cv.delete("all")
        if not self._enabled:
            track_fill = mix(self._bg, BORDER, 0.4)
            track_line = BORDER
            knob_fill = FAINT
        elif on:
            track_fill = ACCENT
            track_line = ACCENT
            knob_fill = "#081014"
        else:
            track_fill = CARD
            track_line = BORDER_HI
            knob_fill = MUTED
        rounded_rect(cv, 1, 1, 37, 21, 10, fill=track_fill,
                     outline=track_line, width=1)
        kx = 26 if on else 11
        cv.create_oval(kx - 7, 4, kx + 7, 18, fill=knob_fill, outline="")


Toggle = SwitchRow


class InputBox(RoundedCard):
    """圓角輸入框容器：焦點或錯誤時外框平順變色，消除傳統直角框的突兀感。"""

    def __init__(self, master, var, *, width=14, bg=CARD, fill=CARD_HI):
        super().__init__(master, bg=bg, fill=fill, border=BORDER,
                         radius=10, padx=10, pady=6)
        self._state_border = BORDER
        self._focused = False
        self.entry = tk.Entry(
            self.inner, textvariable=var, width=width, font=font(13),
            bg=fill, fg=TEXT, insertbackground=TEXT, relief="flat",
            highlightthickness=0, bd=0,
            disabledbackground=fill, disabledforeground=FAINT,
        )
        self.entry.pack(fill="x", expand=True)
        self.entry.bind("<FocusIn>", lambda e: self._set_focus(True))
        self.entry.bind("<FocusOut>", lambda e: self._set_focus(False))

    def _set_focus(self, v):
        self._focused = v
        self._apply_border()

    def set_border_color(self, color):
        self._state_border = color
        self._apply_border()

    def set_disabled(self, disabled):
        self.entry.configure(state="disabled" if disabled else "normal")
        self.set_style(
            fill=mix(CARD, CARD_HI, 0.45) if disabled else CARD_HI,
            border=BORDER,
        )
        self.entry.configure(bg=self._fill)

    def _apply_border(self):
        b = ACCENT if (self._focused and self._state_border == BORDER) else self._state_border
        self.set_style(border=b)


class Badge(tk.Label):
    """精簡克制的資訊標籤。"""

    def __init__(self, master, text, color=BLUE, *, bg=CARD, size=11):
        super().__init__(
            master, text=text,
            bg=mix(bg, color, 0.14), fg=mix(color, "#ffffff", 0.18),
            font=font(size, "bold"), padx=9, pady=2,
        )


def entry(master, var, width=14, *, bg=CARD_HI):
    return tk.Entry(master, textvariable=var, width=width, font=font(13),
                    bg=bg, fg=TEXT, insertbackground=TEXT, relief="flat",
                    highlightthickness=1, highlightbackground=BORDER,
                    highlightcolor=ACCENT, bd=5,
                    disabledbackground=CARD, disabledforeground=FAINT)


def link(master, text, command, bg=BG, fg=MUTED, hover_fg=TEXT, size=12):
    lbl = tk.Label(master, text=text, bg=bg, fg=fg, font=font(size), cursor="hand2")
    lbl.bind("<Enter>", lambda e: lbl.configure(fg=hover_fg))
    lbl.bind("<Leave>", lambda e: lbl.configure(fg=fg))
    lbl.bind("<ButtonRelease-1>", lambda e: command())
    return lbl

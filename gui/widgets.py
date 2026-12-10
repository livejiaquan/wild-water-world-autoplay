"""介面用的自製元件與視覺設計系統。

支援「深海夜色（dark）」與「淺海晨霧（light）」雙主題；卡片、輸入框、
圓角按鈕（含向量圖示）、分段切換、滑動開關皆由 Canvas 繪製，確保 Retina 下銳利對齊。
"""
import math
import tkinter as tk

THEMES = {
    "dark": {
        "BG": "#0f151f",
        "CARD": "#161e2b",
        "CARD_HI": "#1d2738",
        "CARD_HOVER": "#253247",
        "BORDER": "#273449",
        "BORDER_HI": "#384a66",
        "TEXT": "#eef2f6",
        "MUTED": "#94a3b8",
        "FAINT": "#64748b",
        "ACCENT": "#2dd4bf",
        "GREEN": "#0e9f6e",
        "AMBER": "#f59e0b",
        "RED": "#ef4444",
        "BLUE": "#60a5fa",
        "LOG_BG": "#111824",
        "LOG_FG": "#cbd5e1",
        "SOLID_FG": "#ffffff",
        "KNOB_ON": "#081014",
        "SHADOW": "#06090e",
        "BUBBLE_BG": "#ffffff",
        "BUBBLE_FG": "#1b2430",
        "BUBBLE_EDGE": "#273449",
    },
    "light": {
        "BG": "#eef3f8",
        "CARD": "#ffffff",
        "CARD_HI": "#f3f6fa",
        "CARD_HOVER": "#e6edf5",
        "BORDER": "#d8e2ee",
        "BORDER_HI": "#bccad9",
        "TEXT": "#0f172a",
        "MUTED": "#475569",
        "FAINT": "#94a3b8",
        "ACCENT": "#0d9488",
        "GREEN": "#059669",
        "AMBER": "#d97706",
        "RED": "#dc2626",
        "BLUE": "#2563eb",
        "LOG_BG": "#f7f9fc",
        "LOG_FG": "#334155",
        "SOLID_FG": "#ffffff",
        "KNOB_ON": "#ffffff",
        "SHADOW": "#94a3b8",
        "BUBBLE_BG": "#ffffff",
        "BUBBLE_FG": "#0f172a",
        "BUBBLE_EDGE": "#cbd5e1",
    },
}

_current_theme = "dark"
C = dict(THEMES["dark"])

# 維持模組層級常用常數供外部匯入相容
BG = C["BG"]
CARD = C["CARD"]
CARD_HI = C["CARD_HI"]
CARD_HOVER = C["CARD_HOVER"]
BORDER = C["BORDER"]
BORDER_HI = C["BORDER_HI"]
TEXT = C["TEXT"]
MUTED = C["MUTED"]
FAINT = C["FAINT"]
ACCENT = C["ACCENT"]
GREEN = C["GREEN"]
AMBER = C["AMBER"]
RED = C["RED"]
BLUE = C["BLUE"]
LOG_BG = C["LOG_BG"]

FONT = "PingFang TC"
MONO = "Menlo"


def set_theme(name):
    """切換目前主題並同步更新模組色彩表。"""
    global _current_theme
    if name not in THEMES:
        name = "dark"
    _current_theme = name
    C.clear()
    C.update(THEMES[name])
    globals().update({k: C[k] for k in (
        "BG", "CARD", "CARD_HI", "CARD_HOVER", "BORDER", "BORDER_HI",
        "TEXT", "MUTED", "FAINT", "ACCENT", "GREEN", "AMBER", "RED", "BLUE", "LOG_BG",
    )})
    return name


def get_theme():
    return _current_theme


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

    def __init__(self, master, *, bg=None, fill=None, border=None,
                 radius=14, padx=20, pady=16):
        bg = C["BG"] if bg is None else bg
        fill = C["CARD"] if fill is None else fill
        border = C["BORDER"] if border is None else border
        super().__init__(master, bg=bg, highlightthickness=0, bd=0)
        self._fill = fill
        self._border = border
        self._radius = radius
        self._bg_canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self._bg_canvas.place(x=0, y=0, relwidth=1, relheight=1)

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
        if self._border and _current_theme == "dark":
            r = min(self._radius, w / 2 - 2)
            if w > 2 * r + 10:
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


def card(master, padx=20, pady=16, *, bg=None, fill=None, border=None, radius=14):
    """建立一張圓角卡片，回傳 (outer, inner)。"""
    outer = RoundedCard(master, bg=bg, fill=fill, border=border,
                        radius=radius, padx=padx, pady=pady)
    return outer, outer.inner


class RoundButton(tk.Canvas):
    """圓角按鈕，支援向量圖示（play / pause / stop）與三種樣式。"""

    def __init__(self, master, text, command, color, *, width=150, height=44,
                 radius=11, size=14, style="solid", bg=None, icon=None):
        bg = C["BG"] if bg is None else bg
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.text, self.command, self.color = text, command, color
        self.w, self.h, self.r, self.size, self.style = width, height, radius, size, style
        self.icon = icon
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

    def set_text(self, text, color=None, icon=None):
        self.text = text
        if color:
            self.color = color
        if icon is not None:
            self.icon = icon
        self._draw()

    def _draw_icon(self, ix, iy, fg):
        if self.icon == "play":
            self.create_polygon(ix - 4, iy - 5, ix - 4, iy + 5, ix + 5, iy,
                                fill=fg, outline=fg, joinstyle=tk.ROUND)
        elif self.icon == "pause":
            self.create_rectangle(ix - 4, iy - 5, ix - 1.5, iy + 5, fill=fg, outline="")
            self.create_rectangle(ix + 1.5, iy - 5, ix + 4, iy + 5, fill=fg, outline="")
        elif self.icon == "stop":
            rounded_rect(self, ix - 4.5, iy - 4.5, ix + 4.5, iy + 4.5, 2,
                         fill=fg, outline="")

    def _draw(self):
        self.delete("all")
        w, h = max(12, self.w), max(12, self.h)
        c = self.color
        if not self.enabled:
            fill = self["bg"] if self.style == "outline" else mix(C["BG"], C["CARD_HI"], 0.7)
            line, fg = C["BORDER"], C["FAINT"]
        elif self.style == "outline":
            t = 0.20 if self.pressed else (0.10 if self.hover else 0.0)
            fill = mix(self["bg"], c, t)
            line = mix(c, C["BORDER_HI"], 0.35 if not self.hover else 0.05)
            fg = c if _current_theme == "light" else mix(c, C["TEXT"], 0.15)
        elif self.style == "soft":
            t = 0.26 if self.pressed else (0.18 if self.hover else 0.12)
            fill = mix(self["bg"], c, t)
            line = mix(self["bg"], c, 0.45 if self.hover else 0.28)
            fg = mix(c, C["TEXT"], 0.12) if _current_theme == "light" else mix(c, "#ffffff", 0.20)
        else:
            if self.pressed:
                fill = mix(c, "#000000", 0.12)
            elif self.hover:
                fill = mix(c, "#ffffff", 0.10) if _current_theme == "dark" else mix(c, "#000000", 0.06)
            else:
                fill = c
            line, fg = fill, C["SOLID_FG"]

        dy = 1 if self.pressed and self.enabled else 0
        rounded_rect(self, 1, 1 + dy, w - 1, h - 1, self.r,
                     fill=fill, outline=line, width=1)
        if self.enabled and self.style == "solid" and not self.pressed and _current_theme == "dark":
            r = min(self.r, w / 2 - 4)
            if w > 2 * r + 10:
                self.create_line(r + 2, 2, w - r - 2, 2,
                                 fill=mix(fill, "#ffffff", 0.20), width=1)

        cy = h / 2 + dy * 0.5
        if self.icon:
            tid = self.create_text(w / 2 + 8, cy, text=self.text, fill=fg,
                                   font=font(self.size, "bold"))
            x0, _, x1, _ = self.bbox(tid)
            tw = x1 - x0
            total = 11 + 6 + tw
            left_x = (w - total) / 2
            self.coords(tid, left_x + 17 + tw / 2, cy)
            self._draw_icon(left_x + 5, cy, fg)
        else:
            self.create_text(w / 2, cy, text=self.text, fill=fg,
                             font=font(self.size, "bold"))


class Segmented(tk.Canvas):
    """分段切換控制列：支援像素級圓點對齊與優雅 Hover 反饋。"""

    def __init__(self, master, items, command, *, width=335, height=38,
                 bg=None, track=None, pill=None, text_size=13):
        bg = C["BG"] if bg is None else bg
        track = C["CARD"] if track is None else track
        pill = C["CARD_HI"] if pill is None else pill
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
                     fill=self.track, outline=C["BORDER"], width=1)
        n = max(1, len(self.items))
        seg = w / n
        if self.hover_idx is not None and self.hover_idx != self.index:
            hx0 = self.hover_idx * seg + 3
            rounded_rect(self, hx0, 3, hx0 + seg - 6, h - 3, 8,
                         fill=mix(self.track, self.pill, 0.5), outline="")
        active_col = self.badge_colors.get(self.index, C["ACCENT"])
        x0 = self.index * seg + 3
        rounded_rect(self, x0, 3, x0 + seg - 6, h - 3, 8,
                     fill=self.pill, outline=mix(C["BORDER_HI"], active_col, 0.45), width=1)
        for i, name in enumerate(self.items):
            cx = seg * i + seg / 2
            dot = self.dots.get(i)
            tx = cx + (4 if dot else 0)
            tid = self.create_text(
                tx, h / 2, text=name,
                fill=C["TEXT"] if i == self.index else (
                    C["TEXT"] if i == self.hover_idx else C["MUTED"]),
                font=font(self.text_size, "bold" if i == self.index else "normal"),
            )
            if dot:
                bx0, _, _, _ = self.bbox(tid)
                dx = max(seg * i + 10, bx0 - 6)
                self.create_oval(dx - 3, h / 2 - 3, dx + 3, h / 2 + 3,
                                 fill=dot, outline="")


class SwitchRow(tk.Frame):
    """整列可點擊的滑動開關列，內距工整對齊。"""

    def __init__(self, master, text, variable, *, bg=None, hint=None, pady=7, padx=14):
        bg = C["CARD_HI"] if bg is None else bg
        super().__init__(master, bg=bg, padx=padx, pady=pady, cursor="hand2")
        self.var = variable
        self._bg = bg
        self._enabled = True

        left = tk.Frame(self, bg=bg)
        left.pack(side="left", fill="x", expand=True)
        self.label = tk.Label(left, text=text, bg=bg, fg=C["TEXT"],
                              font=font(13), anchor="w", justify="left")
        self.label.pack(anchor="w", fill="x")
        self.hint_lbl = None
        if hint:
            self.hint_lbl = tk.Label(left, text=hint, bg=bg, fg=C["FAINT"],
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
        self._trace_id = self.var.trace_add("write", lambda *_: self._draw())
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._draw()

    def _on_destroy(self, e):
        if e.widget is self and self._trace_id:
            try:
                self.var.trace_remove("write", self._trace_id)
            except tk.TclError:
                pass
            self._trace_id = None

    def _toggle(self, _):
        if self._enabled:
            self.var.set(not self.var.get())

    def _set_hover(self, v):
        bg = mix(self._bg, C["CARD_HOVER"], 0.55) if (v and self._enabled) else self._bg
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
            fg=(C["TEXT"] if on else C["MUTED"]) if self._enabled else C["FAINT"])
        if self.hint_lbl:
            self.hint_lbl.configure(fg=C["MUTED"] if (self._enabled and on) else C["FAINT"])
        cv = self.sw
        cv.delete("all")
        if not self._enabled:
            track_fill = mix(self._bg, C["BORDER"], 0.4)
            track_line = C["BORDER"]
            knob_fill = C["FAINT"]
        elif on:
            track_fill = C["ACCENT"]
            track_line = C["ACCENT"]
            knob_fill = C["KNOB_ON"]
        else:
            track_fill = C["CARD"]
            track_line = C["BORDER_HI"]
            knob_fill = C["MUTED"]
        rounded_rect(cv, 1, 1, 37, 21, 10, fill=track_fill,
                     outline=track_line, width=1)
        kx = 26 if on else 11
        cv.create_oval(kx - 7, 4, kx + 7, 18, fill=knob_fill, outline="")


Toggle = SwitchRow


class InputBox(RoundedCard):
    """圓角輸入框容器：焦點或錯誤時外框平順變色。"""

    def __init__(self, master, var, *, width=14, bg=None, fill=None):
        bg = C["CARD"] if bg is None else bg
        fill = C["CARD_HI"] if fill is None else fill
        super().__init__(master, bg=bg, fill=fill, border=C["BORDER"],
                         radius=10, padx=10, pady=6)
        self._state_border = C["BORDER"]
        self._focused = False
        self.entry = tk.Entry(
            self.inner, textvariable=var, width=width, font=font(13),
            bg=fill, fg=C["TEXT"], insertbackground=C["TEXT"], relief="flat",
            highlightthickness=0, bd=0,
            disabledbackground=fill, disabledforeground=C["FAINT"],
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
        new_fill = mix(C["CARD"], C["CARD_HI"], 0.45) if disabled else C["CARD_HI"]
        self.set_style(fill=new_fill, border=C["BORDER"])
        self.entry.configure(bg=new_fill)

    def _apply_border(self):
        b = C["ACCENT"] if (self._focused and self._state_border == C["BORDER"]) else self._state_border
        self.set_style(border=b)


class Badge(tk.Label):
    """精簡克制的資訊標籤。"""

    def __init__(self, master, text, color=None, *, bg=None, size=11):
        color = C["BLUE"] if color is None else color
        bg = C["CARD"] if bg is None else bg
        fg = color if _current_theme == "light" else mix(color, "#ffffff", 0.18)
        super().__init__(
            master, text=text,
            bg=mix(bg, color, 0.13), fg=fg,
            font=font(size, "bold"), padx=9, pady=2,
        )


def entry(master, var, width=14, *, bg=None):
    bg = C["CARD_HI"] if bg is None else bg
    return tk.Entry(master, textvariable=var, width=width, font=font(13),
                    bg=bg, fg=C["TEXT"], insertbackground=C["TEXT"], relief="flat",
                    highlightthickness=1, highlightbackground=C["BORDER"],
                    highlightcolor=C["ACCENT"], bd=5,
                    disabledbackground=C["CARD"], disabledforeground=C["FAINT"])


def link(master, text, command, bg=None, fg=None, hover_fg=None, size=12):
    bg = C["BG"] if bg is None else bg
    fg = C["MUTED"] if fg is None else fg
    hover_fg = C["TEXT"] if hover_fg is None else hover_fg
    lbl = tk.Label(master, text=text, bg=bg, fg=fg, font=font(size), cursor="hand2")
    lbl.bind("<Enter>", lambda e: lbl.configure(fg=hover_fg))
    lbl.bind("<Leave>", lambda e: lbl.configure(fg=fg))
    lbl.bind("<ButtonRelease-1>", lambda e: command())
    return lbl

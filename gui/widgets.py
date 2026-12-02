"""介面用的自製元件。

macOS 上 Tkinter 原生按鈕不能改顏色、不能圓角，所以按鈕、分段切換、勾選框
都用 Canvas / Label 自己畫。顏色和字型集中在這裡，改風格只要改這個檔。
"""
import os
import tkinter as tk

# ---- 配色（深色、海洋感）------------------------------------------
BG = "#0d1117"          # 視窗底色
CARD = "#161b22"        # 卡片
CARD_HI = "#1c2430"     # 卡片裡再一層（統計格、輸入框）
BORDER = "#263241"
TEXT = "#e6edf3"
MUTED = "#8b98a5"
FAINT = "#5c6773"
ACCENT = "#2dd4bf"      # 海水綠，選取中的分段、焦點框
GREEN = "#22c55e"
AMBER = "#f59e0b"
RED = "#ef4444"
BLUE = "#60a5fa"

FONT = "PingFang TC"
MONO = "Menlo"


# ---- 整體大小 -------------------------------------------------------
# 1.0 是原本的大小。預設縮成 0.8，比較不佔螢幕；
# 想調整就在啟動前設環境變數，例如 WATERBOT_UI_SCALE=0.9。
try:
    SCALE = min(1.5, max(0.6, float(os.environ.get("WATERBOT_UI_SCALE", "0.8"))))
except ValueError:
    SCALE = 0.8


def px(n):
    """把設計時的像素數照 SCALE 縮放。非零的值至少留 1。"""
    return 0 if n == 0 else max(1, round(n * SCALE))


def font(size, weight="normal"):
    return (FONT, max(9, round(size * SCALE)), weight)


def mix(color, other, t):
    """兩個顏色混合，t=0 是 color，t=1 是 other。拿來做滑過變亮、停用變暗。"""
    a = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def rounded_rect(canvas, x0, y0, x1, y1, r, **kw):
    """畫圓角矩形。Tk 沒有內建，用平滑多邊形湊出來。"""
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
           x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return canvas.create_polygon(pts, smooth=True, **kw)


class RoundButton(tk.Canvas):
    """圓角按鈕。style: "solid"（實心）或 "outline"（外框）。"""

    def __init__(self, master, text, command, color, *, width=150, height=46,
                 radius=14, size=15, style="solid", bg=CARD):
        width, height, radius = px(width), px(height), px(radius)
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0)
        self.text, self.command, self.color = text, command, color
        self.w, self.h, self.r, self.size, self.style = width, height, radius, size, style
        self.enabled, self.hover = True, False
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._click)
        self._draw()

    def _set_hover(self, v):
        self.hover = v
        self._draw()

    def _click(self, _):
        if self.enabled and self.command:
            self.command()

    def set_enabled(self, v):
        self.enabled = v
        self.configure(cursor="hand2" if v else "arrow")
        self._draw()

    def set_text(self, text, color=None):
        self.text = text
        if color:
            self.color = color
        self._draw()

    def _draw(self):
        self.delete("all")
        c = self.color
        if not self.enabled:
            fill, line, fg = (CARD_HI, BORDER, FAINT)
            if self.style == "outline":
                fill = self["bg"]
        elif self.style == "outline":
            fill = mix(self["bg"], c, 0.18 if self.hover else 0.0)
            line, fg = c, c
        else:
            fill = mix(c, "#ffffff", 0.12) if self.hover else c
            line, fg = fill, "#0b1015"
        rounded_rect(self, 1, 1, self.w - 1, self.h - 1, self.r,
                     fill=fill, outline=line, width=1.5)
        self.create_text(self.w / 2, self.h / 2, text=self.text, fill=fg,
                         font=font(self.size, "bold"))


class Segmented(tk.Canvas):
    """分段切換（像 iOS 的 Segmented Control），取代原生分頁。"""

    def __init__(self, master, items, command, *, width=360, height=40, bg=BG):
        width, height = px(width), px(height)
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self.items, self.command = items, command
        self.w, self.h, self.index = width, height, 0
        self.bind("<ButtonRelease-1>", self._click)
        self._draw()

    def _click(self, e):
        i = min(len(self.items) - 1, max(0, int(e.x / (self.w / len(self.items)))))
        self.select(i)

    def select(self, i, notify=True):
        self.index = i
        self._draw()
        if notify and self.command:
            self.command(i)

    def _draw(self):
        self.delete("all")
        rounded_rect(self, 1, 1, self.w - 1, self.h - 1, px(12), fill=CARD, outline=BORDER)
        seg = self.w / len(self.items)
        g = px(4)
        x0 = self.index * seg + g
        rounded_rect(self, x0, g, x0 + seg - 2 * g, self.h - g, px(9),
                     fill=CARD_HI, outline=ACCENT)
        for i, name in enumerate(self.items):
            self.create_text(seg * i + seg / 2, self.h / 2, text=name,
                             fill=TEXT if i == self.index else MUTED,
                             font=font(14, "bold" if i == self.index else "normal"))


class Toggle(tk.Frame):
    """勾選框：方框 + 文字，點整行都可以切換。"""

    def __init__(self, master, text, variable, bg=CARD):
        super().__init__(master, bg=bg, cursor="hand2")
        self.var = variable
        self.box = tk.Canvas(self, width=px(20), height=px(20), bg=bg, highlightthickness=0)
        self.box.pack(side="left")
        self.label = tk.Label(self, text=text, bg=bg, fg=MUTED, font=font(13))
        self.label.pack(side="left", padx=(px(8), 0))
        for w in (self, self.box, self.label):
            w.bind("<ButtonRelease-1>", lambda e: self.var.set(not self.var.get()))
        self.var.trace_add("write", lambda *_: self._draw())
        self._draw()

    def _draw(self):
        self.box.delete("all")
        on = bool(self.var.get())
        rounded_rect(self.box, px(2), px(2), px(18), px(18), px(5),
                     fill=ACCENT if on else CARD_HI,
                     outline=ACCENT if on else BORDER, width=1.5)
        if on:
            self.box.create_line(*(px(v) for v in (6, 10, 9, 13, 14, 7)),
                                 fill="#0b1015", width=2.2,
                                 capstyle="round", joinstyle="round")


def card(master, padx=20, pady=18):
    """一張卡片：深一點的底、細邊框。回傳裡面放東西的 Frame。"""
    outer = tk.Frame(master, bg=BORDER, padx=1, pady=1)
    inner = tk.Frame(outer, bg=CARD, padx=px(padx), pady=px(pady))
    inner.pack(fill="both", expand=True)
    return outer, inner


def entry(master, var, width=14):
    """深色輸入框，有焦點時框線變海水綠。"""
    return tk.Entry(master, textvariable=var, width=width, font=font(14),
                    bg=CARD_HI, fg=TEXT, insertbackground=TEXT, relief="flat",
                    highlightthickness=1, highlightbackground=BORDER,
                    highlightcolor=ACCENT, bd=px(6))


def link(master, text, command, bg=BG):
    """文字連結樣式的小按鈕，滑過變亮。"""
    lbl = tk.Label(master, text=text, bg=bg, fg=MUTED, font=font(12), cursor="hand2")
    lbl.bind("<Enter>", lambda e: lbl.configure(fg=TEXT))
    lbl.bind("<Leave>", lambda e: lbl.configure(fg=MUTED))
    lbl.bind("<ButtonRelease-1>", lambda e: command())
    return lbl

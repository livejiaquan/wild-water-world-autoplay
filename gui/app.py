"""刷關・城戰・工坊 控制台 — 圖形介面。

只是一層外殼：按「開始」就在背景跑原本的 bot.py（刷關）、siege_bot.py（城戰）
或 workshop_bot.py（家園工坊），
畫面下方即時顯示它的輸出。遊戲判讀、點擊邏輯都在 waterbot/ 裡，這裡一行都不碰。

    ./waterbot/.venv/bin/python gui/app.py
"""
import atexit
import json
import os
import re
import subprocess
import sys
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import records                     # noqa: E402
from mascot import MascotLane      # noqa: E402
from runner import ROOT, TASKS, WATERBOT, Runner   # noqa: E402
from widgets import (C, MONO, Badge, InputBox, RoundButton, Segmented,   # noqa: E402
                     SwitchRow, card, font, get_theme, link, mix,
                     rounded_rect, set_theme)

sys.path.insert(0, WATERBOT)
import alerts                      # noqa: E402

CLEARS = os.path.join(ROOT, "通關紀錄.txt")
WS_RECORD = os.path.join(ROOT, "工坊紀錄.txt")
OUT = os.path.join(WATERBOT, "out")
SETTINGS = os.path.join(OUT, "gui_settings.json")


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(data):
    try:
        os.makedirs(OUT, exist_ok=True)
        with open(SETTINGS, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        pass


# 視窗標題絕對不能含遊戲名稱（水世界、Water World…）：刷關程式是用名稱找遊戲視窗的，
# 標題有這些字，它會把這個介面當成遊戲來點。實際發生過。
WIN_W = 640
WINDOW_TITLE = "刷關・城戰・工坊 控制台"

TASK_NAMES = {"stage": "刷關", "siege": "城戰", "workshop": "工坊",
              "check": "檢查環境", "update": "更新程式"}
MODES = ("stage", "siege", "workshop", "records", "notify")
PAGES = ("records", "notify")
# 工坊四種跑法：(代號, 按鈕文字, 標籤文字, 主題色彩鍵, 說明)
WS_MODES = (
    ("look", "只看不點", "唯讀自檢", "BLUE",
     "開工前自檢：權限、視窗、棋盤位置、通知。一下都不點，跑完會打開標註圖。第一次用或換視窗大小時先跑這個。"),
    ("dry", "試跑", "模擬不動棋盤", "ACCENT",
     "會點棋子和訂單來認東西，說出下一步想做什麼就停。不合成、不生產、不交單。"),
    ("run", "正式跑", "實際消耗體力", "GREEN",
     "交單、合成、生產，一直跑到體力用完。體力用完與回滿都會通知。"),
    ("nogen", "不生產", "不花體力整理", "AMBER",
     "只合成和交單，不點生產器、不花體力。只想整理棋盤的時候用。"),
)
WS_LOOK_PNG = os.path.join(OUT, "workshop", "look.png")
WS_PINS = (("目前的目標：", "goal"), ("現在做不出來的單", "stuck"), ("這次花了", "sum"))
MAX_LOG_LINES = 3000
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


def find_game():
    """找遊戲視窗，回傳 (找到沒, 說明)。跟刷關程式用同一份名稱清單，但排除自己。"""
    try:
        from bot import APP_HINTS
        from winio import find_windows
    except Exception as e:                # noqa: BLE001
        return False, f"無法檢查視窗（{type(e).__name__}）"
    hints = [h.lower() for h in APP_HINTS]
    for w in find_windows(min_size=300):
        if w["pid"] == os.getpid():
            continue
        if any(h in (w["owner"] + " " + w["title"]).lower() for h in hints):
            return True, f"已連上遊戲視窗  {w['w']}×{w['h']}"
    return False, "沒看到遊戲視窗，請先打開遊戲（不要縮到最小）"


def _bind_wrap(label, container, pad=40):
    """隨容器寬度自動調整文字換行寬度。"""
    def _update(e):
        w = max(220, e.width - pad)
        if int(label.cget("wraplength") or 0) != w:
            label.configure(wraplength=w)
    container.bind("<Configure>", _update, add="+")


class Pill(tk.Canvas):
    """狀態膠囊：簡潔的圓點與文字，運行時帶柔和脈動燈號。"""

    def __init__(self, master, bg=None):
        bg = C["BG"] if bg is None else bg
        super().__init__(master, width=128, height=30, bg=bg, highlightthickness=0, bd=0)
        self._text = "待命"
        self._color = C["FAINT"]
        self._pulse = False
        self._phase = False
        self._timer = None
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.set("待命", C["FAINT"])

    def _on_destroy(self, e):
        if e.widget is self:
            self._pulse = False
            if self._timer is not None:
                try:
                    self.after_cancel(self._timer)
                except tk.TclError:
                    pass
                self._timer = None

    def set(self, text, color, pulse=False):
        self._text, self._color, self._pulse = text, color, pulse
        if self._timer is not None:
            try:
                self.after_cancel(self._timer)
            except tk.TclError:
                pass
            self._timer = None
        self._phase = False
        self._draw()
        if pulse:
            self._tick()

    def _tick(self):
        if not self._pulse:
            return
        self._phase = not self._phase
        self._draw()
        self._timer = self.after(680, self._tick)

    def _draw(self):
        self.delete("all")
        w, h = 128, 30
        c = self._color
        bg = C["BG"]
        rounded_rect(self, 1, 1, w - 1, h - 1, 14,
                     fill=mix(bg, c, 0.12), outline=mix(bg, c, 0.36), width=1)
        dot_c = mix(bg, c, 0.45) if (self._pulse and self._phase) else c
        if self._pulse and not self._phase:
            self.create_oval(10, 8, 24, 22, fill=mix(bg, c, 0.24), outline="")
        self.create_oval(13, 11, 21, 19, fill=dot_c, outline="")
        self.create_text(29, 15, text=self._text, anchor="w",
                         fill=C["TEXT"], font=font(12, "bold"))


class App:
    def __init__(self, root):
        self.root = root
        self.run = Runner()
        self.started_at = None
        self.clears_mtime = None
        self.rec_view = "stage"
        self.collapsed = False
        self.mode = "stage"
        self._last_hud = ""
        self._auto_scroll = True
        self._status_state = ("待命", "FAINT", False)
        self._log_history = []      # [(text, tag), ...] 切換主題時保留既有輸出
        self._pin_texts = {"goal": "", "stuck": "", "sum": ""}

        settings = load_settings()
        set_theme(settings.get("theme", "dark"))
        self.mascot_on = settings.get("mascot_enabled", True)
        saved_ws = settings.get("workshop_mode", "look")
        keys = [m[0] for m in WS_MODES]
        self.ws_mode = self.ws_running = saved_ws if saved_ws in keys else "look"

        root.title(WINDOW_TITLE)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(WIN_W, sw // 2), min(900, sh - 100)
        root.geometry(f"{w}x{h}+{sw - w}+30")
        root.minsize(500, 580)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        atexit.register(lambda: self.run.stop(wait=True))

        self._init_vars(settings)
        self._build_ui()

        self.refresh_game()
        self.refresh_records()
        self.tick()
        root.bind("<space>", self._on_space_key)

    def _init_vars(self, settings):
        """建立一次變數與資料綁定，切換主題重繪介面時可直接沿用。"""
        self.stage_auto = tk.BooleanVar(value=settings.get("stage_auto", True))
        self.stage_auto.trace_add("write", lambda *_: self._on_stage_opt())
        self.stage_dry = tk.BooleanVar()
        self.stage_dry.trace_add("write", lambda *_: self._on_stage_opt())

        self.target = tk.StringVar()
        self.until = tk.StringVar(value="20:00")
        self.online_reward = tk.BooleanVar(value=settings.get("online_reward", True))
        self.online_reward.trace_add("write", lambda *_: save_settings(
            dict(load_settings(), online_reward=bool(self.online_reward.get()))))
        self.stay_on_map = tk.BooleanVar(value=settings.get("stay_on_map", True))
        self.stay_on_map.trace_add("write", lambda *_: save_settings(
            dict(load_settings(), stay_on_map=bool(self.stay_on_map.get()))))
        self.reward_only = tk.BooleanVar(value=False)
        self.siege_dry = tk.BooleanVar()
        self.until.trace_add("write", lambda *_: self._validate_siege_time())
        self.reward_only.trace_add("write", lambda *_: self._sync_siege_deps())
        self.siege_dry.trace_add("write", lambda *_: self._sync_start_label())

        cfg = alerts.load()
        self.nf_mac = tk.BooleanVar(value=cfg["mac"])
        self.nf_phone = tk.BooleanVar(value=cfg["phone"])
        self.nf_topic = tk.StringVar(value=cfg["topic"])
        self.nf_events = {k: tk.BooleanVar(value=cfg["events"].get(k, True))
                          for k, _ in alerts.EVENTS}
        for v in (self.nf_mac, self.nf_phone, self.nf_topic, *self.nf_events.values()):
            v.trace_add("write", lambda *_: self.save_notify())

    def _build_ui(self):
        self.root.configure(bg=C["BG"])
        self._style_widgets()

        self.page = tk.Frame(self.root, bg=C["BG"], padx=20, pady=14)
        self.page.pack(fill="both", expand=True)

        self._build_header()
        self._build_footer()

        self.left = tk.Frame(self.page, bg=C["BG"])
        self.left.pack(side="top", fill="x")
        self.right = tk.Frame(self.page, bg=C["BG"])
        self.right.pack(side="top", fill="both", expand=True, pady=(12, 0))

        self._build_controls()
        self._build_compact_bar()
        self._build_mode_card()
        self._build_log()

        self._restore_log_content()
        self._validate_siege_time()
        self._sync_siege_deps()
        self.seg.select(MODES.index(self.mode), notify=False)
        self._apply_mode_view(refresh=False)
        self.rec_seg.select(0 if self.rec_view == "stage" else 1, notify=True)
        txt, col_key, pulse = self._status_state
        self.pill.set(txt, C[col_key], pulse=pulse)
        self.show_game()
        self.refresh_records(force=True)

    # ---- 樣式與頁首 -----------------------------------------------
    def _style_widgets(self):
        st = ttk.Style()
        st.theme_use("clam")
        st.configure("Rec.Treeview", background=C["CARD"], fieldbackground=C["CARD"],
                     foreground=C["TEXT"], rowheight=29, borderwidth=0, font=font(12),
                     bordercolor=C["CARD"], lightcolor=C["CARD"], darkcolor=C["CARD"])
        st.layout("Rec.Treeview", [("Rec.Treeview.treearea", {"sticky": "nswe"})])
        st.configure("Rec.Treeview.Heading", background=C["CARD_HI"], foreground=C["MUTED"],
                     relief="flat", borderwidth=0, font=font(11, "bold"), padding=(0, 6))
        st.map("Rec.Treeview", background=[("selected", mix(C["CARD"], C["ACCENT"], 0.22))])
        st.map("Rec.Treeview.Heading", background=[("active", C["CARD_HI"])])

        st.configure("Dark.Vertical.TScrollbar", background=C["CARD_HI"], troughcolor=C["LOG_BG"],
                     bordercolor=C["LOG_BG"], lightcolor=C["CARD_HI"], darkcolor=C["CARD_HI"],
                     arrowcolor=C["MUTED"], gripcount=0, width=8)
        st.map("Dark.Vertical.TScrollbar", background=[("active", C["BORDER_HI"])])

    def _build_header(self):
        top = tk.Frame(self.page, bg=C["BG"])
        top.pack(fill="x")

        left = tk.Frame(top, bg=C["BG"])
        left.pack(side="left", fill="x", expand=True)
        status_row = tk.Frame(left, bg=C["BG"])
        status_row.pack(anchor="w", pady=(3, 0))
        self.game_dot = tk.Label(status_row, text="○", bg=C["BG"], fg=C["MUTED"],
                                 font=font(11, "bold"))
        self.game_dot.pack(side="left")
        self.game_label = tk.Label(status_row, text="檢查遊戲視窗中…", bg=C["BG"],
                                   fg=C["MUTED"], font=font(13))
        self.game_label.pack(side="left", padx=(6, 6))
        link(status_row, "↻", self.show_game, bg=C["BG"], fg=C["FAINT"],
             hover_fg=C["ACCENT"], size=13).pack(side="left")

        self.pill = Pill(top)
        self.pill.pack(side="right", anchor="n")

        nav_row = tk.Frame(self.page, bg=C["BG"])
        nav_row.pack(fill="x", pady=(10, 0))

        self.seg = Segmented(nav_row, ["刷關", "城戰", "工坊", "紀錄", "通知"],
                             self.select_mode, width=335, height=38, bg=C["BG"])
        self.seg.pack(side="left", pady=(0, 12))

        self.mascot = MascotLane(nav_row, bg=C["BG"], scale=0.86)
        self.mascot.pack(side="right", fill="both", expand=True, padx=(10, 0))
        self.mascot.set_enabled(self.mascot_on)

    def _build_compact_bar(self):
        outer, inner = card(self.left, padx=20, pady=10, fill=C["CARD"],
                            border=C["BORDER"], radius=12)
        self.compact_outer = outer
        self.compact_badge = Badge(inner, "待命", C["ACCENT"], bg=C["CARD"], size=11)
        self.compact_badge.pack(side="left")
        self.compact_text = tk.Label(inner, text="", bg=C["CARD"], fg=C["TEXT"],
                                     font=font(13), anchor="w")
        self.compact_text.pack(side="left", fill="x", expand=True, padx=(10, 8))
        link(inner, "展開設定", self.toggle_fold, bg=C["CARD"], fg=C["ACCENT"],
             hover_fg=C["TEXT"], size=12).pack(side="right")

    # ---- 主卡片分頁 -----------------------------------------------
    def _build_mode_card(self):
        outer, self.mode_card = card(self.left, padx=20, pady=15, radius=14)
        outer.pack(side="top", fill="x")
        self.mode_outer = outer
        self.mode_frames = {}

        self._build_stage_tab()
        self._build_siege_tab()
        self._build_workshop_tab()
        self._build_notify_page()
        self._build_records_tab()

    def _build_stage_tab(self):
        f = tk.Frame(self.mode_card, bg=C["CARD"])
        self.mode_frames["stage"] = f

        head = tk.Frame(f, bg=C["CARD"])
        head.pack(fill="x")
        tk.Label(head, text="自動刷關", bg=C["CARD"], fg=C["TEXT"],
                 font=font(17, "bold")).pack(side="left")
        tk.Label(head, text="開戰 › 跳過 › 下一關／再戰", bg=C["CARD"], fg=C["FAINT"],
                 font=font(12)).pack(side="right", pady=(3, 0))

        desc = tk.Label(f, text="一直刷下去，直到你按結束。看不懂的畫面一律不點，會停下來等你。",
                        bg=C["CARD"], fg=C["MUTED"], font=font(13), justify="left", anchor="w")
        desc.pack(anchor="w", fill="x", pady=(4, 11))
        _bind_wrap(desc, f)

        box_outer, box = card(f, padx=0, pady=2, bg=C["CARD"], fill=C["CARD_HI"],
                              border="", radius=10)
        box_outer.pack(fill="x")
        SwitchRow(box, "全自動模式", self.stage_auto,
                  hint="遊戲沒開時幫忙打開，並自動點掉已知活動彈窗", pady=6, padx=14).pack(fill="x")
        tk.Frame(box, bg=mix(C["CARD_HI"], C["BORDER"], 0.7), height=1).pack(fill="x", padx=14)
        SwitchRow(box, "乾跑測試", self.stage_dry,
                  hint="只記錄要點哪裡，不實際點擊畫面", pady=6, padx=14).pack(fill="x")

    def _build_siege_tab(self):
        f = tk.Frame(self.mode_card, bg=C["CARD"])
        self.mode_frames["siege"] = f

        head = tk.Frame(f, bg=C["CARD"])
        head.pack(fill="x")
        tk.Label(head, text="城戰自動派兵", bg=C["CARD"], fg=C["TEXT"],
                 font=font(17, "bold")).pack(side="left")
        Badge(head, "台灣時間 19:00–20:00", C["BLUE"], bg=C["CARD"], size=11).pack(
            side="right", pady=(2, 0))

        desc = tk.Label(f, text="只派耐久滿的艦隊；受損的按維修等它修好，不加速、不花鑽石。",
                        bg=C["CARD"], fg=C["MUTED"], font=font(13), justify="left", anchor="w")
        desc.pack(anchor="w", fill="x", pady=(4, 7))
        _bind_wrap(desc, f)

        steps_outer, steps = card(f, padx=10, pady=5, bg=C["CARD"], fill=C["CARD_HI"],
                                  border="", radius=10)
        steps_outer.pack(fill="x", pady=(0, 8))
        step_row = tk.Frame(steps, bg=C["CARD_HI"])
        step_row.pack(anchor="w")
        for i, s in enumerate(("1. 點目標", "2. 按前往", "3. 城市置中再開始")):
            if i:
                tk.Label(step_row, text="›", bg=C["CARD_HI"], fg=C["FAINT"],
                         font=font(12, "bold")).pack(side="left", padx=8)
            tk.Label(step_row, text=s, bg=C["CARD_HI"], fg=C["TEXT"],
                     font=font(12)).pack(side="left")

        form = tk.Frame(f, bg=C["CARD"])
        form.pack(fill="x", pady=(0, 8))
        form.columnconfigure(0, weight=3)
        form.columnconfigure(1, weight=2)

        tk.Label(form, text="目標名稱（選填）", bg=C["CARD"], fg=C["MUTED"],
                 font=font(12)).grid(row=0, column=0, sticky="w")
        tk.Label(form, text="收工時間", bg=C["CARD"], fg=C["MUTED"],
                 font=font(12)).grid(row=0, column=1, sticky="w", padx=(10, 0))

        self.target_box = InputBox(form, self.target, width=16, bg=C["CARD"], fill=C["CARD_HI"])
        self.target_box.grid(row=1, column=0, sticky="ew", pady=(3, 0))
        self.until_box = InputBox(form, self.until, width=8, bg=C["CARD"], fill=C["CARD_HI"])
        self.until_box.grid(row=1, column=1, sticky="ew", padx=(10, 0), pady=(3, 0))

        self.until_err = tk.Label(form, text="", bg=C["CARD"], fg=C["AMBER"], font=font(11))
        self.until_err.grid(row=2, column=1, sticky="w", padx=(10, 0), pady=(2, 0))
        self.until_err.grid_remove()
        self.siege_dep_hint = tk.Label(form, text="", bg=C["CARD"], fg=C["AMBER"], font=font(11))
        self.siege_dep_hint.grid(row=2, column=0, sticky="w", pady=(2, 0))
        self.siege_dep_hint.grid_remove()

        box_outer, box = card(f, padx=0, pady=2, bg=C["CARD"], fill=C["CARD_HI"],
                              border="", radius=10)
        box_outer.pack(fill="x")

        self.sw_online_reward = SwitchRow(box, "順便領城戰在線獎勵", self.online_reward,
                                          pady=5, padx=14)
        self.sw_online_reward.pack(fill="x")
        tk.Frame(box, bg=mix(C["CARD_HI"], C["BORDER"], 0.7), height=1).pack(fill="x", padx=14)
        self.sw_stay_on_map = SwitchRow(box, "平常留在地圖，有空閒艦隊才派",
                                        self.stay_on_map, pady=5, padx=14)
        self.sw_stay_on_map.pack(fill="x")
        tk.Frame(box, bg=mix(C["CARD_HI"], C["BORDER"], 0.7), height=1).pack(fill="x", padx=14)
        self.sw_reward_only = SwitchRow(box, "只領在線獎勵，不派兵",
                                        self.reward_only, pady=5, padx=14)
        self.sw_reward_only.pack(fill="x")
        tk.Frame(box, bg=mix(C["CARD_HI"], C["BORDER"], 0.7), height=1).pack(fill="x", padx=14)
        self.sw_siege_dry = SwitchRow(box, "乾跑測試（只記錄不點擊）",
                                      self.siege_dry, pady=5, padx=14)
        self.sw_siege_dry.pack(fill="x")

    def _build_workshop_tab(self):
        f = tk.Frame(self.mode_card, bg=C["CARD"])
        self.mode_frames["workshop"] = f

        head = tk.Frame(f, bg=C["CARD"])
        head.pack(fill="x")
        tk.Label(head, text="家園工坊自動合成", bg=C["CARD"], fg=C["TEXT"],
                 font=font(17, "bold")).pack(side="left")
        Badge(head, "測試版", C["AMBER"], bg=C["CARD"]).pack(side="right", pady=(2, 0))

        desc = tk.Label(
            f,
            text="遊戲先停在工坊棋盤，需看得到上方訂單與整個棋盤。不刪除、不賣、不花鑽石；卡住或需丟東西會停下通知。",
            bg=C["CARD"], fg=C["MUTED"], font=font(13), justify="left", anchor="w",
        )
        desc.pack(anchor="w", fill="x", pady=(4, 11))
        _bind_wrap(desc, f)

        keys = [m[0] for m in WS_MODES]
        self.ws_seg = Segmented(f, [m[1] for m in WS_MODES], self.select_ws_mode,
                                width=380, height=38, bg=C["CARD"], track=C["BG"],
                                pill=C["CARD_HI"], text_size=12)
        for idx, (_, _, _, col_key, _) in enumerate(WS_MODES):
            self.ws_seg.set_badge_color(idx, C[col_key])
        self.ws_seg.pack(fill="x")

        note_outer, note_inner = card(f, padx=14, pady=11, bg=C["CARD"], fill=C["CARD_HI"],
                                      border=C["BORDER"], radius=10)
        note_outer.pack(fill="x", pady=(10, 0))
        self.ws_note_card = note_outer
        top_row = tk.Frame(note_inner, bg=C["CARD_HI"])
        top_row.pack(fill="x")
        self.ws_badge = Badge(top_row, "", C["BLUE"], bg=C["CARD_HI"], size=11)
        self.ws_badge.pack(side="left")
        self.ws_note = tk.Label(note_inner, text="", bg=C["CARD_HI"], fg=C["TEXT"],
                                font=font(13), justify="left", anchor="nw")
        self.ws_note.pack(anchor="w", fill="x", pady=(6, 0))
        _bind_wrap(self.ws_note, note_inner, pad=28)
        self.ws_seg.select(keys.index(self.ws_mode) if self.ws_mode in keys else 0)

    def _build_records_tab(self):
        f = tk.Frame(self.mode_card, bg=C["CARD"])
        self.mode_frames["records"] = f

        top = tk.Frame(f, bg=C["CARD"])
        top.pack(fill="x", pady=(0, 10))
        self.rec_seg = Segmented(top, ["刷關", "工坊"], self.select_rec_view,
                                 width=176, height=34, bg=C["CARD"], track=C["BG"],
                                 pill=C["CARD_HI"], text_size=12)
        self.rec_seg.pack(side="left")
        link(top, "打開紀錄檔 ↗", lambda: self.open_path(
            WS_RECORD if self.rec_view == "workshop" else CLEARS),
            bg=C["CARD"], fg=C["ACCENT"], hover_fg=C["TEXT"]).pack(side="right", pady=6)

        self.rec_frames = {}
        self.stat_vars, self.table = self._build_records(
            "stage", f, records.summarize([]).keys(),
            ("關卡", "通過時間", "花了多久", "試了幾次"), (60, 126, 92, 72))
        self.ws_stat_vars, self.ws_table = self._build_records(
            "workshop", f, records.summarize_workshop([]).keys(),
            ("時間", "花的體力", "交單", "家園幣", "每點體力"), (116, 76, 56, 68, 76))
        self.rec_frames["stage"].pack(fill="x")

    def _build_records(self, key, master, names, cols, widths):
        f = tk.Frame(master, bg=C["CARD"])
        self.rec_frames[key] = f
        grid = tk.Frame(f, bg=C["CARD"])
        grid.pack(fill="x")
        stat_vars = {}
        for i, name in enumerate(names):
            tile_outer, cell = card(grid, padx=12, pady=8, bg=C["CARD"], fill=C["CARD_HI"],
                                    border=mix(C["BORDER"], C["ACCENT"], 0.3) if i == 0 else "",
                                    radius=10)
            tile_outer.grid(row=i // 3, column=i % 3, sticky="nsew",
                            padx=(0 if i % 3 == 0 else 8, 0),
                            pady=(0 if i < 3 else 7, 0))
            grid.columnconfigure(i % 3, weight=1)
            v = tk.StringVar(value="—")
            tk.Label(cell, textvariable=v, bg=C["CARD_HI"],
                     fg=C["ACCENT"] if i == 0 else C["TEXT"],
                     font=font(17, "bold")).pack(anchor="w")
            tk.Label(cell, text=name, bg=C["CARD_HI"], fg=C["MUTED"],
                     font=font(11)).pack(anchor="w")
            stat_vars[name] = v

        tbl_outer, tbl = card(f, padx=6, pady=6, bg=C["CARD"], fill=C["CARD"],
                              border=C["BORDER"], radius=10)
        tbl_outer.pack(fill="x", pady=(9, 0))
        table = ttk.Treeview(tbl, columns=cols, show="headings", height=4, style="Rec.Treeview")
        for c, w in zip(cols, widths):
            table.heading(c, text=c)
            table.column(c, width=w, minwidth=46, anchor="center")
        table.tag_configure("odd", background=C["CARD"])
        table.tag_configure("even", background=mix(C["CARD"], C["CARD_HI"], 0.6))
        sb = ttk.Scrollbar(tbl, orient="vertical", command=table.yview,
                           style="Dark.Vertical.TScrollbar")
        table.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        table.pack(side="left", fill="x", expand=True)
        return stat_vars, table

    def _build_notify_page(self):
        """通知設定：送到哪裡（Mac／手機）、哪幾種事要通知、送一則測試。"""
        f = tk.Frame(self.mode_card, bg=C["CARD"])
        self.mode_frames["notify"] = f

        tk.Label(f, text="通知推播", bg=C["CARD"], fg=C["TEXT"],
                 font=font(17, "bold")).pack(anchor="w")
        desc = tk.Label(f, text="卡住、出錯或收工時通知你，設定會自動儲存並立即生效。",
                        bg=C["CARD"], fg=C["MUTED"], font=font(13), justify="left", anchor="w")
        desc.pack(anchor="w", fill="x", pady=(4, 10))
        _bind_wrap(desc, f)

        ch_outer, ch = card(f, padx=0, pady=2, bg=C["CARD"], fill=C["CARD_HI"],
                            border="", radius=10)
        ch_outer.pack(fill="x")
        SwitchRow(ch, "Mac 系統通知（右上角跳推播）", self.nf_mac, pady=6, padx=14).pack(fill="x")
        tk.Frame(ch, bg=mix(C["CARD_HI"], C["BORDER"], 0.7), height=1).pack(fill="x", padx=14)
        SwitchRow(ch, "手機也收到（免費 ntfy app）", self.nf_phone, pady=6, padx=14).pack(fill="x")

        self.nf_box = tk.Frame(ch, bg=C["CARD_HI"], padx=14, pady=8)
        row = tk.Frame(self.nf_box, bg=C["CARD_HI"])
        row.pack(fill="x")
        tk.Label(row, text="頻道名稱", bg=C["CARD_HI"], fg=C["MUTED"],
                 font=font(12)).pack(side="left")
        InputBox(row, self.nf_topic, width=16, bg=C["CARD_HI"], fill=C["CARD"]).pack(
            side="left", padx=(8, 0), fill="x", expand=True)
        link(row, "複製", self.copy_topic, bg=C["CARD_HI"], fg=C["ACCENT"]).pack(
            side="left", padx=(10, 0))
        link(row, "換一個", self.new_topic, bg=C["CARD_HI"]).pack(side="left", padx=(10, 0))
        nf_help = tk.Label(self.nf_box,
                           text="手機裝 ntfy → 右上角＋ → 貼上頻道名稱 → Subscribe（勿分享給他人）",
                           bg=C["CARD_HI"], fg=C["MUTED"], font=font(11),
                           justify="left", anchor="w")
        nf_help.pack(anchor="w", fill="x", pady=(6, 0))
        _bind_wrap(nf_help, self.nf_box, pad=28)

        self.nf_box_after = tk.Frame(f, bg=C["CARD"])
        self.nf_box_after.pack(anchor="w", fill="x")
        g = self.nf_box_after
        tk.Label(g, text="通知事件", bg=C["CARD"], fg=C["MUTED"],
                 font=font(12, "bold")).pack(anchor="w", pady=(11, 5))

        ev_outer, ev_box = card(g, padx=4, pady=2, bg=C["CARD"], fill=C["CARD_HI"],
                                border="", radius=10)
        ev_outer.pack(fill="x")
        ev_box.columnconfigure(0, weight=1)
        ev_box.columnconfigure(1, weight=1)
        for i, (k, text) in enumerate(alerts.EVENTS):
            SwitchRow(ev_box, text, self.nf_events[k], pady=5, padx=10).grid(
                row=i // 2, column=i % 2, sticky="ew")

        row = tk.Frame(g, bg=C["CARD"])
        row.pack(anchor="w", fill="x", pady=(11, 0))
        self.nf_test = RoundButton(row, "送一則測試通知", self.test_notify, C["ACCENT"],
                                   width=156, height=36, radius=10, size=12,
                                   style="soft", bg=C["CARD"])
        self.nf_test.pack(side="left")
        self.nf_result = tk.Label(row, text="", bg=C["CARD"], fg=C["MUTED"], font=font(12),
                                  justify="left", anchor="w")
        self.nf_result.pack(side="left", fill="x", expand=True, padx=(12, 0))
        _bind_wrap(self.nf_result, row, pad=180)

        self.show_phone_box()

    # ---- 控制按鈕與執行紀錄 ---------------------------------------
    def _build_controls(self):
        bar = tk.Frame(self.left, bg=C["BG"])
        bar.pack(side="bottom", fill="x", pady=(11, 0))
        bar.columnconfigure(0, weight=5)
        bar.columnconfigure(1, weight=3)
        bar.columnconfigure(2, weight=3)
        self.ctrl_bar = bar
        self.btn_start = RoundButton(bar, "開始刷關", self.on_start, C["GREEN"],
                                     width=190, height=44, radius=11, size=14,
                                     bg=C["BG"], icon="play")
        self.btn_pause = RoundButton(bar, "暫停", self.on_pause, C["AMBER"],
                                     width=110, height=44, radius=11, size=14,
                                     style="soft", bg=C["BG"], icon="pause")
        self.btn_stop = RoundButton(bar, "結束", self.on_stop, C["RED"],
                                    width=110, height=44, radius=11, size=14,
                                    style="outline", bg=C["BG"], icon="stop")
        self.btn_start.grid(row=0, column=0, sticky="ew")
        self.btn_pause.grid(row=0, column=1, sticky="ew", padx=(10, 0))
        self.btn_stop.grid(row=0, column=2, sticky="ew", padx=(10, 0))

    def _build_log(self):
        outer, inner = card(self.right, padx=0, pady=0, radius=14,
                            fill=C["CARD"], border=C["BORDER"])
        outer.pack(fill="both", expand=True)

        head = tk.Frame(inner, bg=C["CARD"], padx=16, pady=9)
        head.pack(fill="x")
        self.log_head = head
        self.log_title = tk.Label(head, text="執行紀錄", bg=C["CARD"], fg=C["TEXT"],
                                  font=font(13, "bold"))
        self.log_title.pack(side="left")

        self.hud_lbl = tk.Label(head, text="", bg=C["CARD"], fg=C["ACCENT"], font=(MONO, 11))
        self.hud_lbl.pack(side="left", padx=(10, 0))

        link(head, "清除", self.clear_log, bg=C["CARD"]).pack(side="right")
        tk.Label(head, text="·", bg=C["CARD"], fg=C["FAINT"]).pack(side="right", padx=6)
        self.link_fold = link(head, "收起設定", self.toggle_fold, bg=C["CARD"])
        self.link_fold.pack(side="right")
        tk.Label(head, text="·", bg=C["CARD"], fg=C["FAINT"]).pack(side="right", padx=6)
        self.link_copy_log = link(head, "複製", self.copy_log, bg=C["CARD"])
        self.link_copy_log.pack(side="right")

        self.jump_btn = link(head, "↓ 最新", self.jump_to_bottom, bg=C["CARD"],
                             fg=C["ACCENT"], hover_fg=C["TEXT"], size=11)

        self.pin_bar = tk.Frame(inner, bg=mix(C["CARD"], C["ACCENT"], 0.08), padx=16, pady=6)
        self.pins = {}
        for key, col_key in (("goal", "TEXT"), ("stuck", "AMBER"), ("sum", "ACCENT")):
            self.pins[key] = tk.Label(self.pin_bar, text="", bg=self.pin_bar["bg"],
                                      fg=C[col_key], font=font(12), justify="left", anchor="w")
        self.pin_bar.bind("<Configure>", lambda e: [
            l.configure(wraplength=max(200, e.width - 32)) for l in self.pins.values()])

        # 圓角內槽：把 Log 柔和融進卡片裡，不再像硬貼上去的黑色終端機
        tray_wrap = tk.Frame(inner, bg=C["CARD"], padx=6, pady=0)
        tray_wrap.pack(fill="both", expand=True, pady=(0, 6))
        self.log_body = tray_wrap

        tray_outer, body = card(tray_wrap, padx=10, pady=8, radius=10,
                                bg=C["CARD"], fill=C["LOG_BG"], border="")
        tray_outer.pack(fill="both", expand=True)

        self.log = tk.Text(body, height=4, wrap="word", state="disabled",
                           font=(MONO, 11), relief="flat", bd=0,
                           background=C["LOG_BG"], foreground=C["LOG_FG"],
                           insertbackground=C["TEXT"], padx=4, pady=2,
                           selectbackground=mix(C["CARD"], C["ACCENT"], 0.35),
                           highlightthickness=0, spacing1=2, spacing3=1)
        self.log.tag_configure("head", foreground=C["ACCENT"], font=(MONO, 11, "bold"))
        self.log.tag_configure("ok", foreground=C["GREEN"])
        self.log.tag_configure("warn", foreground=C["AMBER"])
        self.log.tag_configure("err", foreground=C["RED"])

        sb = ttk.Scrollbar(body, orient="vertical", command=self._on_log_scroll_cmd,
                           style="Dark.Vertical.TScrollbar")
        self.log.configure(yscrollcommand=lambda first, last: self._on_log_yview(sb, first, last))
        sb.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)

    def _build_footer(self):
        bar = tk.Frame(self.page, bg=C["BG"])
        bar.pack(side="bottom", fill="x", pady=(11, 0))
        self.link_check = link(bar, "檢查環境", self.on_check)
        self.link_update = link(bar, "更新程式", self.on_update)
        self.link_check.pack(side="left")
        tk.Label(bar, text="·", bg=C["BG"], fg=C["FAINT"]).pack(side="left", padx=7)
        self.link_update.pack(side="left")
        tk.Label(bar, text="·", bg=C["BG"], fg=C["FAINT"]).pack(side="left", padx=7)
        self.link_theme = link(bar, "主題：深海" if get_theme() == "dark" else "主題：淺海",
                               self.toggle_theme, fg=C["MUTED"], hover_fg=C["ACCENT"])
        self.link_theme.pack(side="left")
        tk.Label(bar, text="·", bg=C["BG"], fg=C["FAINT"]).pack(side="left", padx=7)
        self.link_mascot = link(bar, "彩蛋：開" if self.mascot_on else "彩蛋：關",
                                self.toggle_mascot, fg=C["FAINT"], hover_fg=C["ACCENT"])
        self.link_mascot.pack(side="left")

        link(bar, "紀錄資料夾", lambda: self.open_path(OUT)).pack(side="right")
        tk.Label(bar, text="·", bg=C["BG"], fg=C["FAINT"]).pack(side="right", padx=7)
        link(bar, "通關紀錄檔", lambda: self.open_path(CLEARS)).pack(side="right")

    # ---- 主題切換與設定聯動 ---------------------------------------
    def toggle_theme(self):
        new_theme = "light" if get_theme() == "dark" else "dark"
        set_theme(new_theme)
        save_settings(dict(load_settings(), theme=new_theme))
        self.page.destroy()
        self._build_ui()

    def _on_stage_opt(self):
        save_settings(dict(load_settings(), stage_auto=bool(self.stage_auto.get())))
        self._sync_start_label()
        self.show_game()

    def _validate_siege_time(self):
        if not hasattr(self, "until_box"):
            return True
        val = self.until.get().strip()
        ok = bool(TIME_RE.match(val))
        if ok:
            self.until_box.set_border_color(C["BORDER"])
            self.until_err.grid_remove()
        else:
            self.until_box.set_border_color(C["AMBER"])
            self.until_err.configure(text="請寫成 HH:MM（例如 20:00）")
            self.until_err.grid()
        return ok

    def _sync_siege_deps(self):
        if not hasattr(self, "sw_online_reward"):
            return
        ro = bool(self.reward_only.get())
        self.sw_online_reward.set_enabled(not ro)
        self.sw_stay_on_map.set_enabled(not ro)
        self.target_box.set_disabled(ro)
        if ro:
            self.siege_dep_hint.configure(text="只領獎勵模式：派兵、地圖與目標名稱將略過")
            self.siege_dep_hint.grid()
        else:
            self.siege_dep_hint.grid_remove()
        self._sync_start_label()

    def _sync_start_label(self):
        if not hasattr(self, "btn_start"):
            return
        what = TASK_NAMES.get(self.mode, "刷關")
        suffix = ""
        if self.mode == "stage" and self.stage_dry.get():
            suffix = "（乾跑）"
        elif self.mode == "siege":
            if self.siege_dry.get():
                suffix = "（乾跑）"
            elif self.reward_only.get():
                suffix = "（只領獎勵）"
        elif self.mode == "workshop":
            label = dict((m[0], m[1]) for m in WS_MODES).get(self.ws_mode, "")
            if label:
                suffix = f"（{label}）"
        self.btn_start.set_text(f"開始{what}{suffix}", C["GREEN"], icon="play")

    def toggle_mascot(self):
        self.mascot_on = not self.mascot_on
        self.mascot.set_enabled(self.mascot_on)
        self.link_mascot.configure(text="彩蛋：開" if self.mascot_on else "彩蛋：關")
        save_settings(dict(load_settings(), mascot_enabled=self.mascot_on))

    # ---- 通知頁面邏輯 ---------------------------------------------
    def show_phone_box(self):
        if not hasattr(self, "nf_box"):
            return
        if self.nf_phone.get():
            self.nf_box.pack(anchor="w", fill="x", pady=(2, 6))
        else:
            self.nf_box.pack_forget()

    def save_notify(self):
        if self.nf_phone.get() and not self.nf_topic.get().strip():
            self.nf_topic.set(alerts.new_topic())
            return
        self.show_phone_box()
        try:
            alerts.save({"mac": bool(self.nf_mac.get()), "phone": bool(self.nf_phone.get()),
                         "topic": self.nf_topic.get().strip(),
                         "events": {k: bool(v.get()) for k, v in self.nf_events.items()}})
        except OSError as e:
            if hasattr(self, "nf_result"):
                self.nf_result.configure(text=f"存不起來：{e}", fg=C["RED"])

    def copy_topic(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.nf_topic.get().strip())
        self.nf_result.configure(text="頻道名稱已複製", fg=C["ACCENT"])

    def new_topic(self):
        if self.nf_topic.get().strip() and not messagebox.askokcancel(
                "換頻道", "換了之後，手機要重新訂閱新的頻道名稱才收得到。要換嗎？"):
            return
        self.nf_topic.set(alerts.new_topic())

    def test_notify(self):
        if not (self.nf_mac.get() or self.nf_phone.get()):
            self.nf_result.configure(text="Mac 和手機都關掉了，沒地方送", fg=C["AMBER"])
            return
        self.nf_test.set_enabled(False)
        self.nf_result.configure(text="送出中…", fg=C["MUTED"])

        def work():
            res = alerts.send("test", "測試通知", "收到這則，代表通知設定好了")
            self.root.after(0, lambda: self.test_done(res))
        threading.Thread(target=work, daemon=True).start()

    def test_done(self, res):
        self.nf_test.set_enabled(True)
        if res is True:
            self.nf_result.configure(text="送出了，看一下手機", fg=C["GREEN"])
        elif res is None:
            self.nf_result.configure(text="Mac 通知送出了（手機沒開）", fg=C["MUTED"])
        else:
            self.nf_result.configure(text=f"手機送不出去：{res}", fg=C["RED"])

    # ---- Log 輸出與捲動 -------------------------------------------
    def _on_log_scroll_cmd(self, *args):
        self.log.yview(*args)
        _, last = self.log.yview()
        self._set_auto_scroll(last >= 0.98)

    def _on_log_yview(self, sb, first, last):
        sb.set(first, last)
        self._set_auto_scroll(float(last) >= 0.98)

    def _set_auto_scroll(self, on):
        self._auto_scroll = on
        if on:
            self.jump_btn.pack_forget()
        else:
            self.jump_btn.pack(side="right", padx=(0, 8))

    def jump_to_bottom(self):
        self._set_auto_scroll(True)
        self.log.see("end")

    def copy_log(self):
        content = self.log.get("1.0", "end-1c")
        if not content.strip():
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        old = self.link_copy_log.cget("text")
        self.link_copy_log.configure(text="已複製", fg=C["GREEN"])
        self.root.after(1500, lambda: self.link_copy_log.configure(text=old, fg=C["MUTED"]))

    def _detect_tag(self, text):
        if text.startswith("────"):
            return "head"
        if any(k in text for k in ("出錯", "失敗", "❌", "Error", "Traceback")):
            return "err"
        if any(k in text for k in ("找不到", "看不懂", "⚠", "暫停", "卡住", "收工中")):
            return "warn"
        if any(k in text for k in ("✅", "通關", "勝利", "完成", "交單", "送出了")):
            return "ok"
        return None

    def write(self, text, tag=None):
        if tag is None:
            tag = self._detect_tag(text)
        self._log_history.append((text, tag))
        if len(self._log_history) > MAX_LOG_LINES:
            self._log_history = self._log_history[-MAX_LOG_LINES:]

        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag or ())
        extra = int(self.log.index("end-1c").split(".")[0]) - MAX_LOG_LINES
        if extra > 0:
            self.log.delete("1.0", f"{extra + 1}.0")
        if self._auto_scroll:
            self.log.see("end")
        self.log.configure(state="disabled")
        if tag in ("warn", "err"):
            self.mascot.react("warn")

    def _restore_log_content(self):
        if self._log_history:
            self.log.configure(state="normal")
            for text, tag in self._log_history:
                self.log.insert("end", text + "\n", tag or ())
            if self._auto_scroll:
                self.log.see("end")
            self.log.configure(state="disabled")
        for key, txt in self._pin_texts.items():
            self.pins[key].configure(text=txt)
        self.show_pins()

    def pin(self, line):
        """工坊輸出裡講目標、做不出來的單、收工結算的那幾行，另外釘在紀錄上方。"""
        for mark, key in WS_PINS:
            if mark in line:
                txt = line[line.index(mark):].strip()
                self._pin_texts[key] = txt
                self.pins[key].configure(text=txt)
                self.show_pins()
                return

    def show_pins(self, clear=False):
        if clear:
            for k in self._pin_texts:
                self._pin_texts[k] = ""
            for l in self.pins.values():
                l.configure(text="")
        for l in self.pins.values():
            l.pack_forget()
        shown = [l for l in self.pins.values() if l.cget("text")]
        for l in shown:
            l.pack(anchor="w", fill="x")
        if shown:
            self.pin_bar.pack(fill="x", before=self.log_body)
        else:
            self.pin_bar.pack_forget()

    def clear_log(self):
        self._log_history.clear()
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def set_status(self, text, color_key, pulse=False):
        self._status_state = (text, color_key, pulse)
        self.pill.set(text, C[color_key], pulse=pulse)

    # ---- 狀態同步與 HUD -------------------------------------------
    def _compact_summary(self):
        if self.run.running and self.run.kind in TASKS:
            k = self.run.kind
            name = TASK_NAMES[k]
            if k == "stage":
                extra = "乾跑" if self.stage_dry.get() else ("全自動" if self.stage_auto.get() else "標準")
            elif k == "siege":
                if self.siege_dry.get():
                    extra = "乾跑"
                elif self.reward_only.get():
                    extra = "只領獎勵"
                else:
                    extra = f"收工 {self.until.get().strip()}"
            else:
                extra = dict((m[0], m[1]) for m in WS_MODES).get(self.ws_running, "")
            badge_txt = "暫停中" if self.run.paused else f"{name}中"
            badge_col = C["AMBER"] if self.run.paused else C["GREEN"]
            return badge_txt, badge_col, f"{name} · {extra}（空白鍵可暫停／繼續）"
        return TASK_NAMES.get(self.mode, ""), C["ACCENT"], "設定已收起"

    def sync_buttons(self):
        busy = self.run.running
        task = self.run.kind in TASKS
        self.btn_start.set_enabled(not busy)
        self.btn_pause.set_enabled(busy and task)
        self.btn_stop.set_enabled(busy)
        self.btn_pause.set_text(
            "繼續" if self.run.paused else "暫停",
            C["GREEN"] if self.run.paused else C["AMBER"],
            icon="play" if self.run.paused else "pause",
        )
        for l in (self.link_check, self.link_update):
            l.configure(fg=C["FAINT"] if busy else C["MUTED"],
                        cursor="arrow" if busy else "hand2")

        for i, m in enumerate(MODES):
            if busy and self.run.kind == m:
                self.seg.set_dot(i, C["AMBER"] if self.run.paused else C["GREEN"])
            else:
                self.seg.set_dot(i, None)

        hide = self.collapsed and self.mode not in PAGES
        self.link_fold.configure(text="展開設定" if hide else "收起設定")

        log = busy or self.mode != "notify"
        if log != bool(self.right.winfo_manager()):
            if log:
                self.right.pack(side="top", fill="both", expand=True, pady=(12, 0))
            else:
                self.right.pack_forget()

        bar = busy or self.mode not in PAGES
        if bar != bool(self.ctrl_bar.winfo_manager()):
            if bar:
                self.ctrl_bar.pack(side="bottom", fill="x", pady=(11, 0))
            else:
                self.ctrl_bar.pack_forget()

        if hide:
            btxt, bcol, desc = self._compact_summary()
            fg_col = bcol if get_theme() == "light" else mix(bcol, "#ffffff", 0.18)
            self.compact_badge.configure(text=btxt, bg=mix(C["CARD"], bcol, 0.14), fg=fg_col)
            self.compact_text.configure(text=desc)
            if self.mode_outer.winfo_manager():
                self.mode_outer.pack_forget()
            if not self.compact_outer.winfo_manager():
                self.compact_outer.pack(side="top", fill="x")
        else:
            if self.compact_outer.winfo_manager():
                self.compact_outer.pack_forget()
            if not self.mode_outer.winfo_manager():
                self.mode_outer.pack(side="top", fill="x")

        self._update_hud()

    def _update_hud(self):
        if not self.started_at:
            txt = ""
        elif self.run.running and self.run.kind in TASKS:
            sec = int(max(0, (datetime.now() - self.started_at).total_seconds()))
            m, s = divmod(sec, 60)
            h, m = divmod(m, 60)
            clock = f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
            extra = ""
            if self.run.kind == "stage":
                cleared = self.stat_vars["這次執行通過"].get()
                if cleared and cleared != "—":
                    extra = f" · 本次 {cleared}"
            txt = f"⏱ {clock}{extra}"
        else:
            txt = ""
        if txt != self._last_hud:
            self._last_hud = txt
            self.hud_lbl.configure(text=txt)

    # ---- 分段切換 -------------------------------------------------
    def _apply_mode_view(self, refresh=True):
        for f in self.mode_frames.values():
            f.pack_forget()
        self.mode_frames[self.mode].pack(fill="x")
        self._sync_start_label()
        self.collapsed = self.run.running and self.run.kind in TASKS
        self.sync_buttons()
        if refresh:
            self.show_game()
            if self.mode == "records":
                self.refresh_records(force=True)

    def select_mode(self, i):
        self.mode = MODES[i]
        self._apply_mode_view(refresh=True)

    def toggle_fold(self):
        self.collapsed = not self.collapsed
        self.sync_buttons()

    def select_rec_view(self, i):
        self.rec_view = ("stage", "workshop")[i]
        for f in self.rec_frames.values():
            f.pack_forget()
        self.rec_frames[self.rec_view].pack(fill="x")

    def select_ws_mode(self, i):
        key, _, tag, col_key, note = WS_MODES[i]
        col = C[col_key]
        self.ws_mode = key
        fg_col = col if get_theme() == "light" else mix(col, "#ffffff", 0.18)
        self.ws_badge.configure(text=tag, bg=mix(C["CARD_HI"], col, 0.14), fg=fg_col)
        self.ws_note_card.set_style(border=mix(C["BORDER"], col, 0.35))
        self.ws_note.configure(text=note)
        save_settings(dict(load_settings(), workshop_mode=key))
        self._sync_start_label()

    def current_tab(self):
        return self.mode

    # ---- 按鈕與快捷鍵 ---------------------------------------------
    def _on_space_key(self, e):
        if isinstance(e.widget, tk.Entry):
            return
        if self.run.running and self.run.kind in TASKS:
            self.on_pause()
            return "break"

    def on_start(self):
        if self.mode not in TASKS:
            return
        tab = self.mode
        try:
            if tab == "workshop":
                self.run.start_workshop(self.ws_mode)
                self.ws_running = self.ws_mode
                self.show_pins(clear=True)
            elif tab == "stage":
                self.run.start_stage(dry_run=self.stage_dry.get(),
                                     auto=self.stage_auto.get())
            else:
                until = self.until.get().strip()
                if not self._validate_siege_time():
                    messagebox.showwarning("看不懂", "「收工時間」請寫成 20:00 這種格式。")
                    return
                self.run.start_siege(target=self.target.get().strip() or None,
                                     until=until, dry_run=self.siege_dry.get(),
                                     online_reward=self.online_reward.get(),
                                     stay_on_map=self.stay_on_map.get(),
                                     reward_only=self.reward_only.get())
        except Exception as e:            # noqa: BLE001
            messagebox.showerror("沒辦法開始", str(e))
            return
        self.started_at = datetime.now()
        self.write(f"──── {self.started_at:%H:%M:%S} 開始{TASK_NAMES[tab]} ────")
        self.set_status(f"{TASK_NAMES[tab]}中", "GREEN", pulse=True)
        self.collapsed = True
        self.sync_buttons()

    def on_pause(self):
        paused = self.run.toggle_pause()
        name = TASK_NAMES.get(self.run.kind, "")
        if paused:
            self.write("⏸ 已暫停。可以自己操作遊戲，按「繼續」或空白鍵接著跑。", "warn")
            self.set_status("暫停中", "AMBER", pulse=False)
        else:
            self.write("▶ 繼續。", "head")
            self.set_status(f"{name}中", "GREEN", pulse=True)
        self.sync_buttons()

    def on_stop(self):
        self.write("正在收工，等它把紀錄寫完…", "warn")
        self.set_status("收工中", "FAINT", pulse=True)
        self.run.stop()
        self.btn_stop.set_enabled(False)
        self.btn_pause.set_enabled(False)

    def on_check(self):
        if self.run.running:
            return
        self.write("──── 檢查環境 ────")
        self.run.start_check()
        self.set_status("檢查中", "BLUE", pulse=True)
        self.sync_buttons()

    def on_update(self):
        if self.run.running:
            return
        if not messagebox.askokcancel(
                "更新程式", "會從網路下載最新版，只換程式碼，"
                "不會動到你的通關紀錄。\n更新完請關掉這個視窗再重新打開。"):
            return
        self.write("──── 更新程式 ────")
        self.run.start_update()
        self.set_status("更新中", "BLUE", pulse=True)
        self.sync_buttons()

    def open_path(self, path):
        if not os.path.exists(path):
            messagebox.showinfo("還沒有", "還沒有這個檔案，跑過一次就會有。")
            return
        subprocess.run(["open", path], check=False)

    def on_close(self):
        if self.run.running:
            if not messagebox.askokcancel("還在跑", "程式還在跑，要讓它收工並關閉嗎？"):
                return
            self.run.stop(wait=True)
        self.root.destroy()

    # ---- 定時更新 -------------------------------------------------
    def tick(self):
        """每 0.2 秒拿一次程式輸出；程式結束時更新狀態。"""
        while True:
            try:
                line = self.run.lines.get_nowait()
            except Exception:             # noqa: BLE001
                break
            if line is None:
                self.on_finished()
            else:
                self.write(line)
                if self.run.kind == "workshop":
                    self.pin(line)
        self._update_hud()
        self.root.after(200, self.tick)

    def on_finished(self):
        kind = self.run.kind
        code = self.run.returncode()
        name = TASK_NAMES.get(kind, "")
        self.write(f"──── {name}結束（{'正常' if code == 0 else f'代碼 {code}'}） ────",
                   "ok" if code == 0 else "err")
        if kind == "update" and code == 0:
            self.write("更新好了，請關掉這個視窗再重新打開，才會用到新版。", "warn")
        if kind == "workshop" and self.ws_running == "look" and os.path.exists(WS_LOOK_PNG):
            subprocess.run(["open", WS_LOOK_PNG], check=False)
        if kind in ("stage", "workshop"):
            self.rec_seg.select(0 if kind == "stage" else 1)
        self.set_status("待命", "FAINT", pulse=False)
        self.sync_buttons()
        self.refresh_records(force=True)
        if code == 0:
            self.mascot.react("done")

    def show_game(self):
        found, text = find_game()
        dot, color = ("●", C["GREEN"]) if found else ("○", C["RED"])
        if not found and self.mode == "stage" and self.stage_auto.get():
            dot, text, color = "◐", "遊戲還沒開，按開始刷關會幫你打開", C["AMBER"]
        self.game_dot.configure(text=dot, fg=color)
        self.game_label.configure(text=text, fg=C["TEXT"] if found else color)

    def refresh_game(self):
        self.show_game()
        self.root.after(5000, self.refresh_game)

    def refresh_records(self, force=False):
        try:
            mtime = os.path.getmtime(CLEARS)
        except OSError:
            mtime = None
        if force or mtime != self.clears_mtime or self.started_at:
            self.clears_mtime = mtime
            rows = records.load(CLEARS)
            for k, v in records.summarize(rows, since=self.started_at).items():
                self.stat_vars[k].set(v)
            self.table.delete(*self.table.get_children())
            for i, r in enumerate(rows[:200]):
                self.table.insert("", "end", values=(
                    r.stage, f"{r.when:%m/%d %H:%M:%S}", r.duration_text, f"{r.attempts} 次"),
                    tags=("odd" if i % 2 == 0 else "even",))
            runs = records.load_workshop(WS_RECORD)
            for k, v in records.summarize_workshop(runs).items():
                self.ws_stat_vars[k].set(v)
            self.ws_table.delete(*self.ws_table.get_children())
            for i, r in enumerate(runs[:200]):
                self.ws_table.insert("", "end", values=(
                    f"{r.when:%m/%d %H:%M}", f"{r.energy} 點", f"{r.orders} 張",
                    f"{r.coins} 個", r.rate_text),
                    tags=("odd" if i % 2 == 0 else "even",))
        if not force:
            self.root.after(3000, self.refresh_records)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()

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
from mascot import MascotLane     # noqa: E402
from runner import ROOT, TASKS, WATERBOT, Runner   # noqa: E402
from widgets import (ACCENT, AMBER, BG, BLUE, BORDER, CARD, CARD_HI, FAINT,   # noqa: E402
                     GREEN, MONO, MUTED, RED, TEXT, RoundButton, Segmented,
                     Toggle, card, entry, font, link, mix, rounded_rect)

sys.path.insert(0, WATERBOT)
import alerts                      # noqa: E402
CLEARS = os.path.join(ROOT, "通關紀錄.txt")
WS_RECORD = os.path.join(ROOT, "工坊紀錄.txt")
OUT = os.path.join(WATERBOT, "out")
# 介面的開關記在這裡（out/ 不會被更新蓋掉）。關掉在線獎勵後，下次開介面還是關的。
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
WIN_W = 640         # 視窗最寬多少（實際上取這個和半個螢幕較小的）
LEFT_W = 440        # 分段切換的寬度、說明文字換行寬度
WINDOW_TITLE = "刷關・城戰・工坊 控制台"

TASK_NAMES = {"stage": "刷關", "siege": "城戰", "workshop": "工坊", "rank": "調職", "forge": "鍛造",
              "check": "檢查環境", "update": "更新程式"}
MODES = ("stage", "siege", "workshop", "rank", "forge", "records", "notify")
PAGES = ("records", "notify")      # 只是看或設定的分頁，沒有東西可以「開始」
# 工坊的四種跑法：(runner 用的代號, 按鈕上的字, 選到時下面的說明)
WS_MODES = (
    ("look", "只看不點", "開工前自檢：權限、視窗、棋盤位置、通知。一下都不點，跑完會打開標註圖。"
                         "第一次用、或換了視窗大小時先跑這個。"),
    ("dry", "試跑", "會點棋子和訂單來認東西，說它下一步想做什麼就停。不生產、不交單。"),
    ("run", "正式跑", "生產、合成、交單，一直跑到體力用完。"),
    ("nogen", "不生產", "不點生產器、不花體力：只交單、收家園幣、開箱子。"),
)
# 合成方式：(代號, 按鈕上的字, 說明)。遊戲齒輪裡的開關要跟選的一樣，不一樣程式會停下來說
WS_MERGE = (
    ("auto", "自動合成", "先把齒輪裡「自動合成」「自動提交」都打開。\n"
                         "比較快：只點生產器，合成和交單讓遊戲做。"),
    ("drag", "手動合成", "先把齒輪裡「自動合成」「自動提交」都關掉。\n"
                         "比較慢，但做好的東西不會被合掉。"),
)
WS_LOOK_PNG = os.path.join(OUT, "workshop", "look.png")
# 工坊輸出裡要另外釘在紀錄上方的幾行：(這行裡有的字, 釘在哪一格)
WS_PINS = (("目前的目標：", "goal"), ("現在做不出來的單", "stuck"), ("這次花了", "sum"))
MAX_LOG_LINES = 3000
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


def find_game(owner_only=False):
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
        label = w["owner"] if owner_only else w["owner"] + " " + w["title"]
        if any(h in label.lower() for h in hints):
            return True, f"已連上遊戲視窗  {w['w']}×{w['h']}"
    return False, "沒看到遊戲視窗，請先打開遊戲（不要縮到最小）"


class Pill(tk.Canvas):
    """狀態膠囊：圓點 + 文字，底色是狀態色的淡色版。"""

    def __init__(self, master, bg=BG):
        super().__init__(master, width=150, height=34, bg=bg, highlightthickness=0)
        self.set("待命", FAINT)

    def set(self, text, color):
        self.delete("all")
        w = 150
        rounded_rect(self, 1, 1, w - 1, 33, 16, fill=mix(BG, color, 0.16),
                     outline=mix(BG, color, 0.45))
        self.create_oval(16, 12, 26, 22, fill=color, outline="")
        self.create_text(36, 17, text=text, anchor="w", fill=TEXT, font=font(13, "bold"))


class App:
    def __init__(self, root):
        self.root = root
        self.run = Runner()
        self.started_at = None            # 這次按「開始」的時間，算「這次執行」用
        self.clears_mtime = None
        self.rec_view = "stage"           # 紀錄分頁現在看的是刷關還是工坊
        self.collapsed = False            # 上面的設定卡片收起來了（把空間讓給執行紀錄）
        self.mode = "stage"
        self.ws_mode = self.ws_running = "look"
        self.ws_merge = "auto"

        root.title(WINDOW_TITLE)
        root.configure(bg=BG)
        # 佔螢幕右半邊、上下拉滿：遊戲放左半邊，介面才不會蓋住遊戲的按鈕
        # （被蓋住的按鈕截圖看得到、卻點不到）。
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(WIN_W, sw // 2), min(900, sh - 100)
        root.geometry(f"{w}x{h}+{sw - w}+30")
        root.minsize(520, 600)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        # 不管視窗是怎麼關掉的（包括程式出錯），背景的程式都要跟著收工
        atexit.register(lambda: self.run.stop(wait=True))
        self._style_table()

        self.page = tk.Frame(root, bg=BG, padx=22, pady=14)
        self.page.pack(fill="both", expand=True)
        self._build_header()
        self._build_footer()      # 先固定在最下面，視窗縮小時才不會被擠掉
        # 上：模式卡片和按鈕（固定高度）；下：執行紀錄（拿剩下的空間）
        self.left = tk.Frame(self.page, bg=BG)
        self.left.pack(side="top", fill="x")
        self.right = tk.Frame(self.page, bg=BG)
        self.right.pack(side="top", fill="both", expand=True, pady=(14, 0))
        self._build_controls()
        self._build_mode_card()
        self._build_log()

        self.select_mode(0)
        self.sync_buttons()
        self.refresh_game()
        self.refresh_records()
        self.tick()

        # 鯊鯊和蕉蕉：哪裡有空位就站哪裡。視窗夠寬時在右上角（狀態膠囊下面、
        # 分頁列右邊，踩著下面卡片的上框）；太窄就改到「執行紀錄」標題列中間，
        # 踩著標題和紀錄之間的分隔線。兩個都放不下就不出來
        self.mascot_top = MascotLane(self.page)
        self.mascot_log = MascotLane(self.log_head, bg=CARD, scale=0.74)
        for w in (self.page, self.left, self.seg, self.log_head, self.link_fold):
            w.bind("<Configure>", lambda e: self.root.after_idle(self._place_mascot), add="+")

    def _place_mascot(self):
        x0 = self.seg.winfo_x() + self.seg.winfo_width() + 8
        x1 = self.left.winfo_x() + self.left.winfo_width()
        y0 = self.pill.master.winfo_y() + self.pill.winfo_y() + self.pill.winfo_height() + 2
        y1 = self.left.winfo_y()
        if x1 - x0 >= 100 and y1 - y0 >= 50:
            self.mascot_log.place_forget()
            self.mascot_top.place(x=x0, y=y0, width=x1 - x0, height=y1 - y0)
            return
        self.mascot_top.place_forget()
        # 標題列有 padding，畫布要蓋到上下邊才能踩在分隔線上。
        # place 的座標會自動加上 padding，所以要先扣回來
        px, py = int(self.log_head["padx"]), int(self.log_head["pady"])
        lx0 = self.log_title.winfo_x() + self.log_title.winfo_width() + 16
        lx1 = self.link_fold.winfo_x() - 16
        if lx1 - lx0 >= 100:
            self.mascot_log.place(x=lx0 - px, y=-py, width=lx1 - lx0,
                                  height=self.log_head.winfo_height())
        else:
            self.mascot_log.place_forget()

    # ---- 版面 -----------------------------------------------------
    def _style_table(self):
        st = ttk.Style()
        st.theme_use("clam")      # aqua 主題不讓表格換顏色
        st.configure("Rec.Treeview", background=CARD, fieldbackground=CARD,
                     foreground=TEXT, rowheight=30, borderwidth=0, font=font(13),
                     bordercolor=CARD, lightcolor=CARD, darkcolor=CARD)
        st.layout("Rec.Treeview", [("Rec.Treeview.treearea", {"sticky": "nswe"})])  # 拿掉外框
        st.configure("Rec.Treeview.Heading", background=CARD_HI, foreground=MUTED,
                     relief="flat", borderwidth=0, font=font(12, "bold"))
        st.map("Rec.Treeview", background=[("selected", mix(CARD, ACCENT, 0.25))])
        st.map("Rec.Treeview.Heading", background=[("active", CARD_HI)])
        # 不放捲軸（Tk 的捲軸在深色底上很突兀），用滑鼠滾輪／觸控板捲動

    def _build_header(self):
        top = tk.Frame(self.page, bg=BG)
        top.pack(fill="x")
        left = tk.Frame(top, bg=BG)
        left.pack(side="left")
        # 不再放大標題（視窗標題列已經有了）：她的筆電視窗只有 500×600 左右，
        # 大標題會把右邊的狀態擠出去，也佔掉執行紀錄的高度
        self.game_label = tk.Label(left, text="", bg=BG, fg=MUTED, font=font(13))
        self.game_label.pack(anchor="w", pady=(8, 0))
        self.pill = Pill(top)
        self.pill.pack(side="right", anchor="n", pady=(4, 0))

        self.seg = Segmented(self.page, ["刷關", "城戰", "工坊", "調職", "鍛造", "紀錄", "通知"], self.select_mode,
                             width=LEFT_W, height=40)
        self.seg.pack(anchor="w", pady=(12, 12))

    def _build_mode_card(self):
        outer, self.mode_card = card(self.left, padx=20, pady=16)
        outer.pack(side="top", fill="x")
        self.mode_outer = outer
        self.mode_frames = {}

        # 刷關 ---------------------------------------------------------
        f = tk.Frame(self.mode_card, bg=CARD)
        self.mode_frames["stage"] = f
        tk.Label(f, text="自動刷關", bg=CARD, fg=TEXT, font=font(17, "bold")).pack(anchor="w")
        tk.Label(f, text="一直刷下去，直到你按結束。看不懂的畫面一律不點，會停下來等你。",
                 bg=CARD, fg=MUTED, font=font(13), wraplength=LEFT_W - 50,
                 justify="left").pack(anchor="w", pady=(4, 14))
        flow = tk.Frame(f, bg=CARD)
        flow.pack(anchor="w")
        for i, step in enumerate(("開戰", "跳過", "下一關／再戰一次")):
            if i:
                tk.Label(flow, text="→", bg=CARD, fg=FAINT, font=font(14)).pack(side="left", padx=8)
            tk.Label(flow, text=step, bg=CARD_HI, fg=TEXT, font=font(13),
                     padx=12, pady=5).pack(side="left")
        # 全自動：遊戲沒開就幫忙開、活動彈窗點旁邊關掉。記住上次的選擇
        self.stage_auto = tk.BooleanVar(value=load_settings().get("stage_auto", True))
        self.stage_auto.trace_add("write", lambda *_: save_settings(
            dict(load_settings(), stage_auto=bool(self.stage_auto.get()))))
        Toggle(f, "全自動：幫我打開遊戲、關掉活動彈窗", self.stage_auto).pack(anchor="w", pady=(18, 0))
        self.stage_dry = tk.BooleanVar()
        Toggle(f, "乾跑：只說要點哪裡，不真的點（測試用）", self.stage_dry).pack(anchor="w", pady=(6, 0))
        # 同一關失敗太多次：發一次通知問要不要調整位置（不停下來）。記住上次填的次數
        warn = tk.Frame(f, bg=CARD)
        warn.pack(anchor="w", pady=(14, 0))
        tk.Label(warn, text="同一關失敗超過", bg=CARD, fg=MUTED, font=font(12)).pack(side="left")
        # 舊版每次開始都把 30 存進 stage_warn_tries，換新名字才不會沿用那個 30
        self.stage_warn = tk.StringVar(value=str(load_settings().get("stage_warn_tries_v2", 0)))
        entry(warn, self.stage_warn, 4).pack(side="left", padx=6)
        tk.Label(warn, text="次，通知我調整位置（0 = 不通知）", bg=CARD, fg=MUTED,
                 font=font(12)).pack(side="left")
        # 點之前等一下：隨機（像人在點）或固定秒數。記住上次的選擇
        self.stage_random = tk.BooleanVar(value=load_settings().get("stage_random_delay", True))
        self.stage_random.trace_add("write", lambda *_: save_settings(
            dict(load_settings(), stage_random_delay=bool(self.stage_random.get()))))
        Toggle(f, "點之前隨機等 0.6–1.4 秒，位置也偏一點（像人在點）",
               self.stage_random).pack(anchor="w", pady=(14, 0))
        fixed = tk.Frame(f, bg=CARD)
        fixed.pack(anchor="w", pady=(6, 0))
        tk.Label(fixed, text="沒勾隨機時，每次點之前固定等", bg=CARD, fg=MUTED,
                 font=font(12)).pack(side="left")
        self.stage_fixed = tk.StringVar(value=str(load_settings().get("stage_fixed_delay", 0)))
        entry(fixed, self.stage_fixed, 4).pack(side="left", padx=6)
        tk.Label(fixed, text="秒（0 = 看到就點）", bg=CARD, fg=MUTED,
                 font=font(12)).pack(side="left")

        # 城戰 ---------------------------------------------------------
        f = tk.Frame(self.mode_card, bg=CARD)
        self.mode_frames["siege"] = f
        head = tk.Frame(f, bg=CARD)
        head.pack(fill="x")
        tk.Label(head, text="城戰自動派兵", bg=CARD, fg=TEXT, font=font(17, "bold")).pack(side="left")
        tk.Label(head, text="台灣時間 19:00–20:00", bg=mix(CARD, BLUE, 0.18), fg=BLUE,
                 font=font(12), padx=10, pady=2).pack(side="left", padx=12)
        tk.Label(f, text="只派耐久滿的艦隊；受損的按維修等它修好，不加速、不花鑽石。",
                 bg=CARD, fg=MUTED, font=font(13), wraplength=LEFT_W - 50,
                 justify="left").pack(anchor="w", pady=(4, 8))
        steps = tk.Frame(f, bg=CARD)
        steps.pack(anchor="w")
        for i, s in enumerate(("點左邊清單上的目標", "按「前往」", "確認城市停在畫面正中央，再按開始"), 1):
            row = tk.Frame(steps, bg=CARD)
            row.pack(anchor="w", pady=1)
            c = tk.Canvas(row, width=24, height=24, bg=CARD, highlightthickness=0)
            c.create_oval(2, 2, 22, 22, fill=mix(CARD, ACCENT, 0.25), outline="")
            c.create_text(12, 12, text=str(i), fill=ACCENT, font=font(11, "bold"))
            c.pack(side="left")
            tk.Label(row, text=s, bg=CARD, fg=TEXT, font=font(13)).pack(side="left", padx=(10, 0))
        form = tk.Frame(f, bg=CARD)
        form.pack(anchor="w", pady=(10, 0))
        tk.Label(form, text="目標名稱（選填）", bg=CARD, fg=MUTED, font=font(12)).grid(row=0, column=0, sticky="w")
        tk.Label(form, text="收工時間", bg=CARD, fg=MUTED, font=font(12)).grid(row=0, column=1, sticky="w", padx=(18, 0))
        self.target = tk.StringVar()
        self.until = tk.StringVar(value="20:00")
        entry(form, self.target, 16).grid(row=1, column=0, sticky="w", pady=(4, 0))
        entry(form, self.until, 7).grid(row=1, column=1, sticky="w", padx=(18, 0), pady=(4, 0))
        # 在線獎勵開關：出問題時關掉它，派兵完全不受影響（就是原本的城戰）
        self.online_reward = tk.BooleanVar(value=load_settings().get("online_reward", True))
        self.online_reward.trace_add("write", lambda *_: save_settings(
            dict(load_settings(), online_reward=bool(self.online_reward.get()))))
        Toggle(f, "順便領城戰在線獎勵（有問題就取消勾選，派兵照常）",
               self.online_reward).pack(anchor="w", pady=(10, 0))
        # 平常留在地圖：新做法出問題時關掉它，就回到原本「一直開著選擇艦隊」的城戰
        self.stay_on_map = tk.BooleanVar(value=load_settings().get("stay_on_map", True))
        self.stay_on_map.trace_add("write", lambda *_: save_settings(
            dict(load_settings(), stay_on_map=bool(self.stay_on_map.get()))))
        Toggle(f, "平常留在地圖看戰況，有艦隊空閒才進去派",
               self.stay_on_map).pack(anchor="w", pady=(6, 0))
        # 只領獎勵：每次開介面都是關的，免得忘了關、城戰當天沒派兵
        self.reward_only = tk.BooleanVar(value=False)
        Toggle(f, "只領在線獎勵，不派兵（不點城市、不按進攻、不維修）",
               self.reward_only).pack(anchor="w", pady=(6, 0))
        self.siege_dry = tk.BooleanVar()
        Toggle(f, "乾跑：只說要做什麼，不真的點（測試用）", self.siege_dry).pack(anchor="w", pady=(6, 0))

        # 家園工坊 -----------------------------------------------------
        f = tk.Frame(self.mode_card, bg=CARD)
        self.mode_frames["workshop"] = f
        head = tk.Frame(f, bg=CARD)
        head.pack(fill="x")
        tk.Label(head, text="家園工坊", bg=CARD, fg=TEXT, font=font(17, "bold")).pack(side="left")
        tk.Label(head, text="測試版", bg=mix(CARD, AMBER, 0.18), fg=AMBER,
                 font=font(12), padx=10, pady=2).pack(side="left", padx=12)
        tk.Label(f, text="遊戲先停在家園工坊的棋盤，看得到上面的訂單和整個棋盤。"
                         "不刪除、不賣、不花鑽石；要丟東西或卡住會停下來通知。",
                 bg=CARD, fg=MUTED, font=font(13), wraplength=LEFT_W - 50,
                 justify="left").pack(anchor="w", pady=(4, 12))
        saved = load_settings().get("workshop_mode", "look")    # 沒跑過就先停在自檢
        keys = [m[0] for m in WS_MODES]
        self.ws_seg = Segmented(f, [m[1] for m in WS_MODES], self.select_ws_mode,
                                width=LEFT_W - 40, height=36, bg=CARD)
        self.ws_seg.pack(anchor="w")
        self.ws_note = tk.Label(f, text="", bg=CARD, fg=TEXT, font=font(13),
                                wraplength=LEFT_W - 50, justify="left", height=3, anchor="nw")
        self.ws_note.pack(anchor="w", fill="x", pady=(10, 0))
        saved = load_settings().get("workshop_merge", "auto")
        merges = [m[0] for m in WS_MERGE]
        self.ws_merge_seg = Segmented(f, [m[1] for m in WS_MERGE], self.select_ws_merge,
                                      width=LEFT_W - 40, height=36, bg=CARD)
        self.ws_merge_seg.pack(anchor="w", pady=(6, 0))
        self.ws_merge_note = tk.Label(f, text="", bg=CARD, fg=TEXT, font=font(13),
                                      wraplength=LEFT_W - 50, justify="left", anchor="nw")
        self.ws_merge_note.pack(anchor="w", fill="x", pady=(10, 0))
        self.ws_merge_seg.select(merges.index(saved) if saved in merges else 0)
        self.ws_seg.select(keys.index(saved) if saved in keys else 0)

        f = tk.Frame(self.mode_card, bg=CARD)
        self.mode_frames["rank"] = f
        tk.Label(f, text="聯盟調職", bg=CARD, fg=TEXT, font=font(17, "bold")).pack(anchor="w")
        tk.Label(f, text="打開成員列表，展開 R3、R2，讓遊戲視窗完整露出。"
                         "依右側功勳選出 20 人，同分保留原職。每次按開始只跑一輪。",
                 bg=CARD, fg=MUTED, font=font(13), wraplength=LEFT_W - 50,
                 justify="left").pack(anchor="w", pady=(6, 10))
        self.rank_preview = tk.BooleanVar(value=False)
        Toggle(f, "只掃描並列出建議，不變更職位", self.rank_preview).pack(anchor="w")
        tk.Label(f, text="未開啟「只掃描」時，按開始就會先降再升。", bg=CARD,
                 fg=AMBER, font=font(13)).pack(anchor="w", pady=(8, 0))

        # 裝備廠鍛造 ---------------------------------------------------
        f = tk.Frame(self.mode_card, bg=CARD)
        self.mode_frames["forge"] = f
        tk.Label(f, text="裝備廠鍛造", bg=CARD, fg=TEXT, font=font(17, "bold")).pack(anchor="w")
        tk.Label(f, text="遊戲先停在裝備廠的鍛造畫面。槍械、防具、兵刃依序做，"
                         "每種材料做到不夠一份為止。不按加速、不勾快速兌換、不按兌換，"
                         "通用材料一個都不用；「快速兌換」勾起來就不做。",
                 bg=CARD, fg=MUTED, font=font(13), wraplength=LEFT_W - 50,
                 justify="left").pack(anchor="w", pady=(6, 10))
        self.forge_dry = tk.BooleanVar(value=False)
        Toggle(f, "試跑：只說它想做什麼，不點", self.forge_dry).pack(anchor="w")

        self._build_notify_page()

        # 通關紀錄 -----------------------------------------------------
        f = tk.Frame(self.mode_card, bg=CARD)
        self.mode_frames["records"] = f
        top = tk.Frame(f, bg=CARD)
        top.pack(fill="x", pady=(0, 12))
        self.rec_seg = Segmented(top, ["刷關", "工坊"], self.select_rec_view,
                                 width=180, height=32, bg=CARD)
        self.rec_seg.pack(side="left")
        link(top, "打開紀錄檔", lambda: self.open_path(
            WS_RECORD if self.rec_view == "workshop" else CLEARS), bg=CARD).pack(side="right")
        self.rec_frames = {}
        self.stat_vars, self.table = self._build_records(
            "stage", f, records.summarize([]).keys(),
            ("關卡", "通過時間", "花了多久", "試了幾次"), (64, 130, 96, 74))
        self.ws_stat_vars, self.ws_table = self._build_records(
            "workshop", f, records.summarize_workshop([]).keys(),
            ("時間", "花的體力", "交單", "家園幣", "每點體力", "合成"), (110, 74, 54, 64, 72, 48))
        self.rec_frames["stage"].pack(fill="x")

    def _build_notify_page(self):
        """通知設定：送到哪裡（Mac／手機）、哪幾種事要通知、送一則測試。
        存在 waterbot/out/notify.json，三種模式的程式每次要通知時都會重讀。"""
        f = tk.Frame(self.mode_card, bg=CARD)
        self.mode_frames["notify"] = f
        cfg = alerts.load()
        tk.Label(f, text="卡住、出錯或收工時通知你。改了馬上生效。",
                 bg=CARD, fg=MUTED, font=font(13), wraplength=LEFT_W - 50,
                 justify="left").pack(anchor="w", pady=(0, 8))

        self.nf_mac = tk.BooleanVar(value=cfg["mac"])
        self.nf_phone = tk.BooleanVar(value=cfg["phone"])
        self.nf_topic = tk.StringVar(value=cfg["topic"])
        self.nf_events = {k: tk.BooleanVar(value=cfg["events"].get(k, True))
                          for k, _ in alerts.EVENTS}
        Toggle(f, "Mac 右上角跳通知", self.nf_mac).pack(anchor="w")
        Toggle(f, "手機也收到（用免費的 ntfy app）", self.nf_phone).pack(anchor="w", pady=(6, 0))

        self.nf_box = tk.Frame(f, bg=CARD_HI, padx=12, pady=10)
        row = tk.Frame(self.nf_box, bg=CARD_HI)
        row.pack(fill="x")
        tk.Label(row, text="頻道名稱", bg=CARD_HI, fg=MUTED, font=font(12)).pack(side="left")
        entry(row, self.nf_topic, 17).pack(side="left", padx=(10, 0))
        link(row, "複製", self.copy_topic, bg=CARD_HI).pack(side="left", padx=(10, 0))
        link(row, "換一個", self.new_topic, bg=CARD_HI).pack(side="left", padx=(10, 0))
        tk.Label(self.nf_box, text="手機裝 ntfy → 右上角＋ → 貼上頻道名稱 → Subscribe。"
                                   "知道名稱的人都收得到，不要給別人。",
                 bg=CARD_HI, fg=MUTED, font=font(12), wraplength=LEFT_W - 80,
                 justify="left").pack(anchor="w", pady=(8, 0))
        self.nf_box_after = tk.Frame(f, bg=CARD)    # 放在手機框下面的東西都掛這裡，框收起來才不會亂序
        self.nf_box_after.pack(anchor="w", fill="x")

        g = self.nf_box_after
        tk.Label(g, text="要通知哪些事", bg=CARD, fg=MUTED,
                 font=font(12, "bold")).pack(anchor="w", pady=(10, 4))
        box = tk.Frame(g, bg=CARD)                   # 兩欄，省高度
        box.pack(anchor="w")
        for i, (k, text) in enumerate(alerts.EVENTS):
            Toggle(box, text, self.nf_events[k]).grid(row=i // 2, column=i % 2, sticky="w",
                                                      padx=(0, 18), pady=(0, 4))
        row = tk.Frame(g, bg=CARD)
        row.pack(anchor="w", fill="x", pady=(8, 0))
        self.nf_test = RoundButton(row, "送一則測試通知", self.test_notify, ACCENT,
                                   width=170, height=36, size=13, style="outline")
        self.nf_test.pack(side="left")
        self.nf_result = tk.Label(row, text="", bg=CARD, fg=MUTED, font=font(12),
                                  wraplength=LEFT_W - 240, justify="left")
        self.nf_result.pack(side="left", padx=(12, 0))

        for v in (self.nf_mac, self.nf_phone, self.nf_topic, *self.nf_events.values()):
            v.trace_add("write", lambda *_: self.save_notify())
        self.show_phone_box()

    def show_phone_box(self):
        if self.nf_phone.get():
            self.nf_box.pack(anchor="w", fill="x", pady=(8, 0), before=self.nf_box_after)
        else:
            self.nf_box.pack_forget()

    def save_notify(self):
        if self.nf_phone.get() and not self.nf_topic.get().strip():
            self.nf_topic.set(alerts.new_topic())     # 第一次打開手機通知：直接給一個猜不到的名稱
            return                                    # set 會再觸發一次存檔
        self.show_phone_box()
        try:
            alerts.save({"mac": bool(self.nf_mac.get()), "phone": bool(self.nf_phone.get()),
                         "topic": self.nf_topic.get().strip(),
                         "events": {k: bool(v.get()) for k, v in self.nf_events.items()}})
        except OSError as e:
            self.nf_result.configure(text=f"存不起來：{e}", fg=RED)

    def copy_topic(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.nf_topic.get().strip())
        self.nf_result.configure(text="頻道名稱複製好了", fg=MUTED)

    def new_topic(self):
        if self.nf_topic.get().strip() and not messagebox.askokcancel(
                "換頻道", "換了之後，手機要重新訂閱新的頻道名稱才收得到。要換嗎？"):
            return
        self.nf_topic.set(alerts.new_topic())

    def test_notify(self):
        if not (self.nf_mac.get() or self.nf_phone.get()):
            self.nf_result.configure(text="Mac 和手機都關掉了，沒地方送", fg=AMBER)
            return
        self.nf_test.set_enabled(False)
        self.nf_result.configure(text="送出中…", fg=MUTED)

        def work():                      # 送手機要連網路，最多等 8 秒，不要卡住介面
            res = alerts.send("test", "測試通知", "收到這則，代表通知設定好了")
            self.root.after(0, lambda: self.test_done(res))
        threading.Thread(target=work, daemon=True).start()

    def test_done(self, res):
        self.nf_test.set_enabled(True)
        if res is True:
            self.nf_result.configure(text="送出了，看一下手機", fg=GREEN)
        elif res is None:
            self.nf_result.configure(text="Mac 通知送出了（手機沒開）", fg=MUTED)
        else:
            self.nf_result.configure(text=f"手機送不出去：{res}", fg=RED)

    def _build_records(self, key, master, names, cols, widths):
        """紀錄分頁的一份內容：上面六格數字、下面一張表。回傳（數字的變數, 表格）。"""
        f = tk.Frame(master, bg=CARD)
        self.rec_frames[key] = f
        grid = tk.Frame(f, bg=CARD)
        grid.pack(fill="x")
        stat_vars = {}
        for i, name in enumerate(names):
            cell = tk.Frame(grid, bg=CARD_HI, padx=10, pady=8)
            cell.grid(row=i // 3, column=i % 3, sticky="nsew", padx=(0 if i % 3 == 0 else 8, 0),
                      pady=(0 if i < 3 else 8, 0))
            grid.columnconfigure(i % 3, weight=1)
            v = tk.StringVar(value="—")
            tk.Label(cell, textvariable=v, bg=CARD_HI, fg=ACCENT if i == 0 else TEXT,
                     font=font(18, "bold")).pack(anchor="w")
            tk.Label(cell, text=name, bg=CARD_HI, fg=MUTED, font=font(12)).pack(anchor="w")
            stat_vars[name] = v
        tbl = tk.Frame(f, bg=CARD)
        tbl.pack(fill="x", pady=(14, 0))
        table = ttk.Treeview(tbl, columns=cols, show="headings", height=4, style="Rec.Treeview")
        for c, w in zip(cols, widths):
            table.heading(c, text=c)
            table.column(c, width=w, anchor="center")
        table.pack(fill="x", expand=True)
        return stat_vars, table

    def _build_controls(self):
        bar = tk.Frame(self.left, bg=BG)
        bar.pack(side="bottom", fill="x", pady=(14, 0))
        self.ctrl_bar = bar
        self.btn_start = RoundButton(bar, "▶  開始刷關", self.on_start, GREEN,
                                     width=196, height=48, size=16, bg=BG)
        self.btn_pause = RoundButton(bar, "暫停", self.on_pause, AMBER, width=110,
                                     height=48, style="outline", bg=BG)
        self.btn_stop = RoundButton(bar, "結束", self.on_stop, RED, width=110,
                                    height=48, style="outline", bg=BG)
        self.btn_start.pack(side="left")
        self.btn_pause.pack(side="left", padx=(10, 0))
        self.btn_stop.pack(side="left", padx=(10, 0))

    def _build_log(self):
        outer, inner = card(self.right, padx=0, pady=0)
        outer.pack(fill="both", expand=True)
        head = tk.Frame(inner, bg=CARD, padx=16, pady=10)
        head.pack(fill="x")
        self.log_head = head
        self.log_title = tk.Label(head, text="執行紀錄", bg=CARD, fg=MUTED, font=font(12, "bold"))
        self.log_title.pack(side="left")
        link(head, "清除", self.clear_log, bg=CARD).pack(side="right")
        tk.Label(head, text="·", bg=CARD, fg=FAINT).pack(side="right", padx=8)
        self.link_fold = link(head, "收起設定", self.toggle_fold, bg=CARD)
        self.link_fold.pack(side="right")
        tk.Frame(inner, bg=BORDER, height=1).pack(fill="x")
        # 工坊在做哪張單：釘在紀錄上方，不會被後面的輸出洗掉。有內容才顯示
        self.pin_bar = tk.Frame(inner, bg=mix(CARD, ACCENT, 0.10), padx=16, pady=6)
        self.pins = {}
        for key, color in (("goal", TEXT), ("stuck", AMBER), ("sum", ACCENT)):
            self.pins[key] = tk.Label(self.pin_bar, text="", bg=self.pin_bar["bg"], fg=color,
                                      font=font(12), justify="left", anchor="w")
        self.pin_bar.bind("<Configure>", lambda e: [
            l.configure(wraplength=max(200, e.width - 36)) for l in self.pins.values()])
        body = tk.Frame(inner, bg="#0a0e13")
        body.pack(fill="both", expand=True)
        self.log_body = body
        self.log = tk.Text(body, height=6, wrap="word", state="disabled",
                           font=(MONO, 11), relief="flat", bd=0,
                           background="#0a0e13", foreground="#c9d4df",
                           insertbackground=TEXT, padx=16, pady=12,
                           selectbackground=mix(CARD, ACCENT, 0.35),
                           highlightthickness=0, spacing1=1)
        self.log.tag_configure("head", foreground=ACCENT)
        self.log.tag_configure("warn", foreground=AMBER)
        # 捲軸：觸控板滑不動時也能拖。用深色樣式，免得在深色底上很突兀
        st = ttk.Style()
        st.configure("Log.Vertical.TScrollbar", background=CARD_HI, troughcolor="#0a0e13",
                     bordercolor="#0a0e13", lightcolor=CARD_HI, darkcolor=CARD_HI,
                     arrowcolor=MUTED, gripcount=0)
        st.map("Log.Vertical.TScrollbar", background=[("active", BORDER)])
        sb = ttk.Scrollbar(body, orient="vertical", command=self.log.yview,
                           style="Log.Vertical.TScrollbar")
        self.log.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)

    def _build_footer(self):
        bar = tk.Frame(self.page, bg=BG)
        bar.pack(side="bottom", fill="x", pady=(14, 0))
        self.link_check = link(bar, "檢查環境", self.on_check)
        self.link_update = link(bar, "更新程式", self.on_update)
        self.link_check.pack(side="left")
        tk.Label(bar, text="·", bg=BG, fg=FAINT).pack(side="left", padx=8)
        self.link_update.pack(side="left")
        link(bar, "紀錄資料夾", lambda: self.open_path(OUT)).pack(side="right")
        tk.Label(bar, text="·", bg=BG, fg=FAINT).pack(side="right", padx=8)
        link(bar, "通關紀錄檔", lambda: self.open_path(CLEARS)).pack(side="right")

    # ---- 輸出 -----------------------------------------------------
    def write(self, text, tag=None):
        self.log.configure(state="normal")
        if tag is None and text.startswith("────"):
            tag = "head"
        elif tag is None and any(k in text for k in ("找不到", "看不懂", "出錯", "失敗", "⚠")):
            tag = "warn"
        self.log.insert("end", text + "\n", tag or ())
        extra = int(self.log.index("end-1c").split(".")[0]) - MAX_LOG_LINES
        if extra > 0:
            self.log.delete("1.0", f"{extra + 1}.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def pin(self, line):
        """工坊輸出裡講目標、做不出來的單、收工結算的那幾行，另外釘在紀錄上方。"""
        for mark, key in WS_PINS:
            if mark in line:
                self.pins[key].configure(text=line[line.index(mark):].strip())
                self.show_pins()
                return

    def show_pins(self, clear=False):
        if clear:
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
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def set_status(self, text, color):
        self.pill.set(text, color)

    def sync_buttons(self):
        busy = self.run.running
        task = self.run.kind in TASKS
        self.btn_start.set_enabled(not busy)
        self.btn_pause.set_enabled(busy and task)
        self.btn_stop.set_enabled(busy)
        self.btn_pause.set_text("繼續" if self.run.paused else "暫停",
                                GREEN if self.run.paused else AMBER)
        for l in (self.link_check, self.link_update):
            l.configure(fg=FAINT if busy else MUTED, cursor="arrow" if busy else "hand2")
        # 刷關／城戰／工坊跑起來後收起說明卡片，把空間讓給執行紀錄
        # （使用者回報：筆電上紀錄只剩一小條）。切到「通關紀錄」分頁時照樣顯示。
        # 跑完**不會**自己展開：使用者回報出錯停下來時卡片彈回來，紀錄被擠成一小條，
        # 來不及看發生什麼事。要再看設定就點上面的分頁，或紀錄右上角的「顯示設定」。
        hide = self.collapsed and self.mode not in PAGES
        self.link_fold.configure(text="顯示設定" if hide else "收起設定")
        log = busy or self.mode != "notify"
        if log != bool(self.right.winfo_manager()):
            if log:
                self.right.pack(side="top", fill="both", expand=True, pady=(14, 0))
            else:
                self.right.pack_forget()
        # 紀錄分頁沒有東西可以開始：待命時整列按鈕收起來，免得以為按了是看紀錄，結果開始刷關。
        # 有程式在跑的時候留著，才能在這頁暫停、結束。
        bar = busy or self.mode not in PAGES
        if bar != bool(self.ctrl_bar.winfo_manager()):
            if bar:
                self.ctrl_bar.pack(side="bottom", fill="x", pady=(14, 0))
            else:
                self.ctrl_bar.pack_forget()
        shown = bool(self.mode_outer.winfo_manager())
        if hide and shown:
            self.mode_outer.pack_forget()
        elif not hide and not shown:
            self.mode_outer.pack(side="top", fill="x")

    # ---- 分段切換 -------------------------------------------------
    def select_mode(self, i):
        self.mode = MODES[i]
        for f in self.mode_frames.values():
            f.pack_forget()
        self.mode_frames[self.mode].pack(fill="x")
        what = TASK_NAMES.get(self.mode, "刷關")
        self.btn_start.set_text(f"▶  開始{what}")
        # 點分頁 = 想看這一頁的設定，展開；正在跑的時候維持收起，紀錄才看得到
        self.collapsed = self.run.running and self.run.kind in TASKS
        self.sync_buttons()
        self.show_game()                # 上面那行遊戲狀態的說法跟分頁有關
        if self.mode == "records":
            self.refresh_records(force=True)

    def toggle_fold(self):
        self.collapsed = not self.collapsed
        self.sync_buttons()

    def select_rec_view(self, i):
        self.rec_view = ("stage", "workshop")[i]
        for f in self.rec_frames.values():
            f.pack_forget()
        self.rec_frames[self.rec_view].pack(fill="x")

    def select_ws_mode(self, i):
        key, _, note = WS_MODES[i]
        self.ws_mode = key
        self.ws_note.configure(text=note)
        save_settings(dict(load_settings(), workshop_mode=key))

    def select_ws_merge(self, i):
        key, _, note = WS_MERGE[i]
        self.ws_merge = key
        self.ws_merge_note.configure(text=note)
        save_settings(dict(load_settings(), workshop_merge=key))

    def current_tab(self):
        return self.mode

    # ---- 按鈕 -----------------------------------------------------
    def on_start(self):
        if self.mode not in TASKS:
            return
        tab = self.mode
        try:
            if tab == "rank":
                self.run.start_rank(apply=not self.rank_preview.get())
            elif tab == "forge":
                self.run.start_forge(dry_run=self.forge_dry.get())
            elif tab == "workshop":
                self.run.start_workshop(self.ws_mode, drag=self.ws_merge == "drag")
                self.ws_running = self.ws_mode
                self.show_pins(clear=True)
            elif tab == "stage":
                tries = self.stage_warn.get().strip()
                if not tries.isdigit():
                    messagebox.showwarning("看不懂", "「同一關失敗超過幾次」請填數字，例如 100；不想收通知填 0。")
                    return
                save_settings(dict(load_settings(), stage_warn_tries_v2=int(tries)))
                if self.stage_random.get():
                    delay = "0.6-1.4"
                else:
                    try:
                        secs = float(self.stage_fixed.get().strip())
                        if not 0 <= secs <= 10:
                            raise ValueError
                    except ValueError:
                        messagebox.showwarning("看不懂", "「固定等幾秒」請填 0 到 10 的數字，例如 0.5；看到就點填 0。")
                        return
                    save_settings(dict(load_settings(), stage_fixed_delay=secs))
                    delay = f"{secs:g}"
                self.run.start_stage(dry_run=self.stage_dry.get(),
                                     auto=self.stage_auto.get(),
                                     warn_tries=int(tries),
                                     click_delay=delay)
            else:
                until = self.until.get().strip()
                if not TIME_RE.match(until):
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
        self.set_status(f"{TASK_NAMES[tab]}中", GREEN)
        self.collapsed = True
        self.sync_buttons()

    def on_pause(self):
        paused = self.run.toggle_pause()
        name = TASK_NAMES.get(self.run.kind, "")
        if paused:
            self.write("⏸ 已暫停。可以自己操作遊戲，按「繼續」接著跑。", "warn")
            self.set_status("暫停中", AMBER)
        else:
            self.write("▶ 繼續。", "head")
            self.set_status(f"{name}中", GREEN)
        self.sync_buttons()

    def on_stop(self):
        self.write("正在收工，等它把紀錄寫完…", "warn")
        self.set_status("收工中", FAINT)
        self.run.stop()
        self.btn_stop.set_enabled(False)
        self.btn_pause.set_enabled(False)

    def on_check(self):
        if self.run.running:
            return
        self.write("──── 檢查環境 ────")
        self.run.start_check()
        self.set_status("檢查中", BLUE)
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
        self.set_status("更新中", BLUE)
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
            except Exception:             # noqa: BLE001 — 佇列空了
                break
            if line is None:
                self.on_finished()
            else:
                self.write(line)
                if self.run.kind == "workshop":
                    self.pin(line)
        self.root.after(200, self.tick)

    def on_finished(self):
        kind = self.run.kind
        code = self.run.returncode()
        name = TASK_NAMES.get(kind, "")
        self.write(f"──── {name}結束（{'正常' if code == 0 else f'代碼 {code}'}） ────")
        if kind == "update" and code == 0:
            self.write("更新好了，請關掉這個視窗再重新打開，才會用到新版。", "warn")
        if kind == "workshop" and self.ws_running == "look" and os.path.exists(WS_LOOK_PNG):
            subprocess.run(["open", WS_LOOK_PNG], check=False)   # 跟 終端機版-工坊.command 一樣
        if kind in ("stage", "workshop"):        # 紀錄分頁先給剛跑完的那一種
            self.rec_seg.select(0 if kind == "stage" else 1)
        self.set_status("待命", FAINT)
        self.sync_buttons()
        self.refresh_records(force=True)

    def show_game(self):
        found, text = find_game(owner_only=self.mode in ("rank", "forge"))
        color = GREEN if found else RED
        if not found and self.mode == "stage" and self.stage_auto.get():
            text, color = "遊戲還沒開，按開始刷關會幫你打開", AMBER     # 只有刷關會幫忙開遊戲
        self.game_label.configure(text=("● " if found else "○ ") + text, fg=color)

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
            for r in rows[:200]:
                self.table.insert("", "end", values=(
                    r.stage, f"{r.when:%m/%d %H:%M:%S}", r.duration_text, f"{r.attempts} 次"))
            runs = records.load_workshop(WS_RECORD)
            for k, v in records.summarize_workshop(runs).items():
                self.ws_stat_vars[k].set(v)
            self.ws_table.delete(*self.ws_table.get_children())
            for r in runs[:200]:
                self.ws_table.insert("", "end", values=(
                    f"{r.when:%m/%d %H:%M}", f"{r.energy} 點", f"{r.orders} 張",
                    f"{r.coins} 個", r.rate_text, r.how or "—"))
        if not force:
            self.root.after(3000, self.refresh_records)


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()

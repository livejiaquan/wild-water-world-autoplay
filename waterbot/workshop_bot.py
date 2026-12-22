#!/usr/bin/env python3
"""家園工坊自動合成：照她的玩法流程生產、合成、交訂單，體力用完就停下來通知。

開始前，遊戲停在家園工坊的棋盤畫面（看得到訂單列和 7×9 棋盤），
合成有兩種方式，跟工坊左下角齒輪裡的開關要對得上：
    自動（預設）：「自動合成棋子」（最好連「自動提交需求」）打開，只點生產器，合成交給遊戲（plan_auto）。
    手動（--drag）：兩個都關掉，程式自己拖曳合成，做好的東西不會被合上去（plan）。

    python3 workshop_bot.py --look       # 什麼都不點，只看畫面，存一張標註圖（第一次先跑這個）
    python3 workshop_bot.py --dry-run    # 會點棋子認名字、點訂單看要什麼，但不生產、不交單
    python3 workshop_bot.py --no-generate  # 不點生產器（不花體力）：只交單、收家園幣、開箱子
    python3 workshop_bot.py              # 正常跑
    python3 workshop_bot.py --drag       # 手動合成：遊戲的自動合成關掉，程式自己拖曳

每次只做一個動作，做完重新看畫面再決定下一個：
    認棋子：沒看過的棋子點一下，讀下方「名稱（等級N）」。點一下只會選取，不花體力；
            已經選取的不再點（生產器、體力瓶選取中再點一下就會用掉）。
    讀訂單：點訂單托盤上的東西會跳圖鑑，讀標題和等級，再按 ✕ 關掉。
    決定：交單 → 解鎖蜘蛛網 → 合訂單要的 → 生產（留 2 格空）→ 騰空間。規則在 workshop_plan.py。

絕對不做：刪除、賣出、花鑽石、加速、按「增加格子」、拿生產器去合成。
要丟東西、拖曳一直失敗、帳號在別處登入、看不懂畫面太久：停下來通知。

換一台 Mac、視窗大小不同時，每次點之前都會檢查（guard）：
    棋盤位置要通過自檢（倉庫鈕、訂單、格子大小、外圍顏色互相對得上）；
    要點的地方不能在刪除鈕、家園鈕、最上面的鑽石列；
    視窗沒有被移動、沒有被蓋住、沒有超出螢幕；人正在用滑鼠就先等。
每一步的畫面和出問題的截圖存起來，收工時打包成 zip 放 out/workshop/紀錄（留最近 30 次，workshop_report.py）。
"""
import argparse
import csv
import json
import os
import signal
import sys
import time
from collections import Counter
from datetime import datetime, timedelta

import cv2

import workshop as W
import workshop_data as wd
import workshop_plan as P
import workshop_report as R
import alerts
from bot import APP_HINTS, keep_awake, notify, pick_window
from keys import Keys
from ocr import ocr
from runlog import RunLog, pad
from winio import (click_bg, covered_by, drag, find_windows, grab, img_scale, mouse_down,
                   on_screen, screens, user_idle)

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out", "workshop")
NAMES_FILE = "學到的名字.json"   # 放在 OUT 裡：跑的時候學到的台版名字，下次開也記得
# 每次收工記一列：花多少體力、交幾張單、拿多少家園幣。放主資料夾，給人看的（介面的紀錄分頁也讀它）
RECORD_FILE = os.path.join(os.path.dirname(HERE), "工坊紀錄.txt")
RECORD_HEAD = (pad("時間", 20) + pad("花的體力", 12) + pad("交單", 10) + pad("家園幣", 12)
               + pad("每點體力換幾個", 18) + "合成方式\n", "-" * 82 + "\n")
AUTO, DRAG = "自動", "手動"       # 合成方式：遊戲自動合成／程式自己拖曳
ORDERS_CSV = "訂單紀錄.csv"       # 放在 OUT 裡：每交一張單記一列（預估 vs 實際，拿來校正估算）
ORDERS_HEAD = ["交單時間", "家園幣", "要什麼", "開始時預估體力", "實際花的體力", "預估差多少",
               "各生產器點幾下", "花了幾分鐘", "怎麼交的", "合成方式"]
RATES_FILE = "生產紀錄.json"     # 放在 OUT 裡：每種生產器實際生出什麼（估體力用，越跑越準）
DRY_STOP = 10           # 連續生產幾次都沒有任何合成或交單就停（體力在白花）
KNOWN_MAX = 40          # 用托盤樣子記住的訂單最多幾筆
SCAN_RETRY = 60         # 滑訂單列被打斷 3 次、或有單沒讀完整：隔幾秒再滑一次（不放棄）
PARTIAL_RESCANS = 2     # 為了沒讀完整的單最多重滑幾次（之後等交單再說）
BAR_SHOTS = 12          # 每次執行最多存幾張滑訂單列的截圖
STOP_FILE = os.path.join(HERE, "STOP")
PAUSE_FILE = os.path.join(HERE, "PAUSE")

SETTLE_TAP = 0.45       # 點完等畫面反應
UNKNOWN_SAME = 4        # 同一種表上查不到的東西累積幾個就停（多半是台版名字跟表不一樣）
INFO_WAIT = 1.2         # 點完沒看到選取框或名字，最多再等這麼久
SWIPE_V = -1.75         # 滑訂單列的高度（格）：角色身上，避開最上面一排、托盤和右上角購物車
SWIPE_U = (5.8, 1.3)    # 一次滑 4.5 格（不到一個畫面寬，前後兩張畫面一定有同一張訂單可以對齊）
SWIPES_MAX = 6          # 單方向最多滑幾次
SETTLE_SWIPE = 0.9      # 滑完等訂單列停下來
SETTLE_DRAG = 0.8       # 拖完等合成動畫
SETTLE_POPUP = 0.7      # 圖鑑彈窗跳出來的時間
# 外觀距離小於這個就當成同一種棋子。錄影量到：同一種棋子（含跳動、閃光動畫）
# 最大 2.51，不同種最小 3.68。認錯的代價很小：用掉／生產前會先讀名字確認，
# 合成會檢查結果，錯了就重新認。
SIG_SAME = 3.0
TAPS_PER_LOOK = 10      # 每輪最多點幾個沒看過的棋子（不要一次認完才動）
DRAG_FAILS_STOP = 2     # 連續幾次拖了沒合成就停下來通知
UNKNOWN_STOP = 40       # 幾秒看不懂畫面就停
IDLE_STOP = 60          # 同一個「沒事可做」持續幾秒就收工
IDLE_BEFORE_DRAG = 1.0  # 拖曳會借走滑鼠：人剛動過滑鼠就先等一下
NOEFFECT_STOP = 3       # 連續幾個動作畫面都沒變就停下來通知
ACT_IDLE = 0.5          # 點之前，人至少要這麼久沒動滑鼠鍵盤（而且沒按著滑鼠）
BLOCKED_STOP = 60       # 遊戲被蓋住、或要點的地方在螢幕外，超過幾秒就停下來通知
WINDOW_WAIT = 60        # 遊戲視窗不見了（縮小、切到別的桌面）等幾秒
MISMATCH_STOP = 2       # 點 A 格、選取框卻跑到 B 格幾次就停（座標換算錯了）
NOBOARD_SHOT = 3        # 連續幾張找不到棋盤才截圖
MIN_CELL_PX = 45        # 格子小於這個像素，字會讀錯（--look 會說要把視窗拉大）
ENERGY_CAP = 200        # 體力上限（她的答案：200）
ENERGY_MINUTES = 4      # 每 4 分鐘回 1 點
HALT_WORDS = ("其他設備", "其他设备", "其他裝置", "重啟遊戲", "重启游戏", "重新登入")
ENERGY_WORDS = ("體力不足", "体力不足", "補充體力", "购买体力", "購買體力", "恢復體力")
FREE_WORDS = ("免費", "免费")
GIFT_WORDS = ("點擊空白區域關閉", "点击空白区域关闭", "恭喜獲得", "恭喜获得")
ENERGY_TITLE = ("購買體力", "购买体力")
ENERGY_CLOSE = (6.95, -0.12)   # 「購買體力」視窗右上角的 ✕（格）：她 12/11 的截圖量的
GIFT_TAP = (-0.35, 4.5)   # 關「恭喜獲得」點哪裡（格）：棋盤左邊框外的空隙，畫面回來後點到也不會怎樣
NOSEL_BLANK = 2         # 同一格點了幾次都沒有選取框，就當成空格上的污漬，不再點
FREE_TRIES = 3          # 「購買體力」視窗上的「免費」連續點幾次還在，就改按 ✕
BLANK_RECHECK = 300     # 當成污漬的格子，過幾秒再點一次確認（真的棋子可能被誤判）
# 遊戲的自動合成（預設；--drag 是舊的拖曳合成）
AUTO_SETTLE = 3.0       # 生產完最多等幾秒讓遊戲自己合完（她的錄影一路合到 7 級不到 1 秒）
AUTO_STEP = 0.3         # 等的時候隔多久看一次棋盤
VERIFY = object()        # check_auto_merging：先重讀格子再判斷
LOSS_READ_MAX = 6       # 總數對不上時最多重讀幾顆（外觀變最多的先讀）
SELF_MERGE_STOP = 2     # 手動合成：看到幾次遊戲自己把東西合上去，就停下來叫她關掉自動合成
AUTO_DUP_STOP = 2       # 連續幾次生出來的東西旁邊有一樣的卻沒被合掉，就當成遊戲沒開自動合成
AUTO_NEED_TWO = 30      # 東西都有了卻一直沒交，幾秒後才當成「要兩個一樣的」（遊戲自動交單可能有延遲）
BATCH_GAP = 0.7         # 連點生產器，每下之間隔幾秒（讓生出來的東西飛到位），之後自己調
BATCH_GAP_MIN, BATCH_GAP_MAX = 0.5, 1.2
PIN_EVERY = 10          # 介面頂端「目前的目標」：同一張單每花幾點體力更新一次
AUTO_TAPS_EXTRA = 10    # 一張單點的次數超過 max(估的 3 倍, 估的 + 這個) 還做不出來就先跳過

running = True


class Halt(Exception):
    """要馬上停下來、通知她的狀況。kind 是回報資料夾的種類（workshop_report.KINDS）。"""

    def __init__(self, msg, kind="stop"):
        super().__init__(msg)
        self.kind = kind


def load_json(name):
    try:
        with open(os.path.join(OUT, name), encoding="utf-8") as f:
            return dict(json.load(f))
    except (OSError, ValueError):
        return {}


def save_json(name, data):
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def load_names():
    return load_json(NAMES_FILE)


def merged(pa, pb):
    """兩個一樣的棋子合成後是什麼：(名字, 等級)。認不出來或已經最高級回傳 None。"""
    ka, kb = (pa.kind if pa else None), (pb.kind if pb else None)
    if not ka or not kb or (ka.chain, ka.level) != (kb.chain, kb.level) or ka.is_max:
        return None
    names = wd.chain_names(ka.chain)
    return names[ka.level], ka.level + 1


def window_now(wid):
    """同一個視窗（用視窗編號認）現在的位置和大小。不在畫面上（縮小、別的桌面）回傳 None。"""
    return next((w for w in find_windows(min_size=1) if w["wid"] == wid), None)


def same_bounds(a, b, tol=1):
    return a is not None and b is not None and \
        all(abs(a[k] - b[k]) <= tol for k in ("x", "y", "w", "h"))


def same_grid(g, v, tol=0.15):
    """兩個棋盤位置差不到 tol 格：比四個角（左上、右下），格子寬高變了也抓得到。"""
    t = tol * v.cw
    return all(abs(a - b) <= t for a, b in (
        (g.x0, v.x0), (g.y0, v.y0),
        (g.x0 + W.COLS * g.cw, v.x0 + W.COLS * v.cw),
        (g.y0 + W.ROWS * g.ch, v.y0 + W.ROWS * v.ch)))


def forbidden(grid, x, y, allow_store=False):
    """(x, y) 是不是絕對不能點的地方。回傳那個地方的名字，可以點就回傳 None。

    格子單位：u 往右、v 往下，原點是棋盤左上角。可以點的只有棋盤、上面的訂單列，
    和（放倉庫時）左下的倉庫鈕。
    """
    u, v = (x - grid.x0) / grid.cw, (y - grid.y0) / grid.cw
    xa, ya, xb, yb = W.DELETE_BTN
    if xa - 0.2 <= u <= xb + 0.2 and ya - 0.2 <= v <= yb + 0.2:
        return "刪除／賣出鈕"
    hu, hv = W.HOME_AT
    if abs(u - hu) <= 1.0 and abs(v - hv) <= 1.0:
        return "家園鈕"
    bottom = W.ROWS * grid.ch / grid.cw
    if v > bottom + 0.15 and not (allow_store and u <= 0.9):
        return "棋盤下面的按鈕區"
    if v < -2.3:
        return "最上面的體力／鑽石列"
    if u < -0.6 or u > 7.6:
        return "棋盤左右兩邊外面"
    return None


def _layout_done(hits, found):
    """托盤前三個位置（30%、65%、50%）點完，看不看得出是一樣還是兩樣的單。

    一樣：三個位置都點到同一個東西。兩樣：讀到兩個不同的，而且正中間是空的。
    其他情況可能是三樣，要再點兩邊（17%、83%）。
    """
    if len(hits) < 3:
        return False
    if len(found) == 1 and all(h is not None for h in hits):
        return True
    return len(found) == 2 and hits[2] is None


def on_sigint(*_):
    global running
    running = False


class Bot:
    def __init__(self, win, log, can_generate=True, report=None, auto=False):
        self.win, self.log = win, log
        self.can_generate = can_generate
        self.auto = auto          # 遊戲開了「自動合成棋子」：只點生產器，讓遊戲自己合
        self.must_read = set()    # 自動合成改變過的格子：要點來讀名字，不用外觀猜
        self.fresh_cells = set()  # 最近一次生產後變了的格子（檢查遊戲有沒有真的在自動合成）
        self.dup_rounds = 0       # 連續幾次生出來的東西旁邊有一樣的卻沒被合掉
        self.dup_verify = set()   # 為了上面那個判斷，已經點來重讀過的「一樣的那一顆」
        self.target = None        # 自動合成模式正在做的單：(order_sig, 獎勵)
        self.target_taps = 0      # 為這張單點了幾下生產器
        self.target_est = 0.0     # 開始做這張單時估要點幾下
        self.skip = set()         # 點了很多下還做不出來、先跳過的單（order_sig）
        self.webs_said = 0        # 上次說過蜘蛛網底下有幾格
        # 遊戲自動交單偵測：開著自動合成，訂單要的那幾條鏈，棋盤上的總單位數只會因為生產變多
        # （合成不改變總數）。變少了就是有單被遊戲交掉，重掃訂單列，比對前後少了哪幾張
        self.ledger = None        # {鏈: 總單位數}：上一次棋盤全部認得時
        self.bar_before = None    # 那時候的訂單列（order_sig 的 Counter）
        self.pending = None       # 有單被交掉、等重掃：(重掃前的訂單列, 當時掃過幾次)
        self.expect_done = False  # 剛剛連點的那幾下應該會把正在做的單做完
        self.merge_ok = False     # 親眼看過生出來的東西被遊戲自動合掉：之後才連點（沒開的話不白花）
        self.batch_gap = BATCH_GAP    # 連點間隔：有幾下遊戲沒收到（體力沒扣）就放慢，都收到就慢慢加快
        # 總數守恆：連點完，生產器那幾條鏈的總數應該剛好多「體力扣了幾」個 1 級單位。
        # 少了就是有格子被原地合上去、外觀又像到沒看出來（她 12/21 魚餅 3 → 烤魚丸 5，
        # 距離 2.89 < 3.0），或遊戲自動交了單：先重讀那幾條鏈的舊棋子，再判斷是哪一種
        self.conserve = None      # (連點前各產物鏈總數, 體力扣了幾)
        self.batch_seen = set()   # 這批連點後變了、已經重讀過的格子
        self.loss_verify = set()  # 為了總數對不上而重讀的格子
        self.verify_old = {}      # 上面兩種重讀之前記的棋子：讀不到就放回去（標成猜的）
        self.rate_pending = None  # 剛連點完、等棋盤讀完再算產率：(生產器鏈, 生了幾個, 點之前各鏈總數)
        self.target_spent = 0     # 正在做的那張單已經花了幾點體力
        self.target_plan = None   # 開始做這張單時：(預估總體力, 開始時間, 要什麼)
        self.target_gens = Counter()  # 正在做的那張單：各生產器點了幾下（扣了幾點體力）
        self.book = {}            # 手動合成同時顧好幾張單：{order_sig: [預估, 開始時間, 要什麼, 已花, 各生產器]}
        self.book_sig = None      # 現在點生產器是為了哪張單
        self.drag_rank = []       # 手動合成：[(還要幾點體力, 訂單)]，照要做的順序
        self.self_merge = {}      # 手動合成：沒去動它、外觀卻變了的格子 → 原本是什麼（等重讀）
        self.self_merged = 0      # 手動合成：確定遊戲自己合上去幾次
        self.queue = []           # 估算清單上排在後面的單（家園幣），介面頂端「下一張」用
        self.pinned = None        # 上次給介面頂端送的時候：((哪張單, 湊齊了沒), 已花多少)
        self.stdout_tty = sys.stdout.isatty()
        self.scans = 0            # 完整掃過訂單列幾次
        self.stall_t = {}         # 自動合成模式：訂單 key -> 從什麼時候開始「東西都有了卻沒交」
        self.report = report      # 出問題時截圖分類存起來（workshop_report.Report）
        self.scale = 1.0
        self.grid = None
        self.fresh = False        # 這一張畫面有沒有找到棋盤（找不到就沿用上一次的位置）
        self.verified = None      # 通過位置自檢的棋盤位置；還沒有就什麼都不點
        self.checks = []          # 最近一次位置自檢的結果
        self.geom_bad = False     # 這一張找到了棋盤，但位置自檢沒過
        self.small = False        # 自檢沒過時，格子是不是太小（視窗太小）
        self.look_bounds = None   # 看畫面那時候視窗的位置和大小（點之前要一樣）
        self.blocked_since = None  # 從什麼時候開始一直點不下去（被蓋住、在螢幕外）
        self.mismatch = 0         # 點 A 格選取框卻跑到 B 格的次數
        self.prev_sel = None      # 點下去之前選著哪一格（確定的才記）
        self.sel_ok = True        # 最近一次 info_now(rc) 那一格有沒有選取框
        self.noboard = 0          # 連續幾張找不到棋盤
        self.layout_id = 0        # 版面編號：視窗移動、改大小、棋盤位置變了就加一，
        self.layout_key = None    # 用舊版面算出來的點位就作廢
        self.sent = 0             # 真的送出去的點擊和拖曳次數
        self.just_tapped = None   # 剛點了哪一格、還沒確認有沒有選起來
        self.img, self.items = None, []   # 最近一次看到的畫面（停下來時截圖用）
        self.cells = {}
        self.pieces = {}          # (r, c) -> Piece（認得名字的）
        self.sigs = {}            # (r, c) -> 外觀特徵（認名字那時候的）
        self.cache = []           # [(特徵, 名字, 等級)]：認過的外觀
        self.unreadable = {}      # (r, c) -> 什麼時候點了卻讀不到名字
        self.guessed = set()      # 只靠外觀猜的格子（家園幣、體力瓶各級長很像，拖之前要先確認）
        self.selected = None      # 目前選取的格子（再點一次生產器就會生產！）
        self.sel_known = False    # selected 是確認過的，還是猜的
        self.orders_seen = {}     # 訂單的 key -> needs
        # 讀過的單也用「獎勵 + 托盤的樣子」記：訂單列每次滑回來位置都差半格左右，只靠位置認的話
        # 同一張單會被當成新的，一直重點（她 12/20 那次一張單讀了 4、5 遍，每遍十幾秒）
        self.known = []           # [(獎勵, 托盤縮圖, needs)]
        self.scan_retry_at = None # 什麼時候再滑一次訂單列（被打斷、或有單沒讀完整）
        self.partial_rescans = 0  # 為了沒讀完整的單重滑了幾次（交單後歸零）
        self.partial = set()      # 有位置沒讀成、還沒記下來的訂單 key
        self.bar_off = 0.0        # 訂單列從最左邊往左捲了幾像素（key 用「捲到最左邊時的位置」）
        self.hidden = {}          # 掃訂單列時看過的訂單：key -> Order
        self.scan_due = True      # 要不要掃一次訂單列（剛開始、交單之後）
        self.scan_tried = set()   # 看不到的單湊齊了、為它掃過一次的（避免一直來回滑）
        self.scan_fails = 0       # 連續幾次掃到一半被打斷
        self.bar_shots = 0
        self.expect = {}          # (r, c) -> 合成出來「應該是」什麼（wd.Kind），讀到名字時拿來學台版名字
        self.expect_up = {}       # (r, c) -> 兩個表上沒有的 (名字, 等級) 合出來的，讀到結果時反推它是哪條鏈
        self.nomerge = set()      # 表上沒有、試過拖在一起也合不起來的 (名字, 等級)
        self.born = {}            # (r, c) -> 剛生出來、還沒認的棋子是哪種生產器生的
        self.dry = 0              # 連續生產幾次都沒有合成或交單
        self.goal = None          # 上次說過的目標（訂單順序），換了才再說
        self.nosel = {}           # (r, c) -> 點了沒出現選取框的次數
        self.last_info = None     # confirm 最後一次讀到的資訊列
        self.nouse = set()        # 選起來看過、遊戲沒說「處於最高等級」的格子：不點來用
        self.taps_on = {}         # (r, c) -> 會用完的生產器（海水過濾器）這台已經點了幾下
        self.built = set()        # 這次自己合出來的那幾台（全新的，用完時的次數就是它能點幾次）
        self.blank = {}           # (r, c) -> 外觀：其實是空格（底圖有污漬被看成棋子），外觀沒變就不再點
        self.blank_at = {}        # (r, c) -> 什麼時候當成污漬的（過 BLANK_RECHECK 秒要再確認）
        self.coins = 0            # 這次交單拿到的家園幣
        self.energy = None
        self.free_tried = False   # 體力 0 時點過生產器看免費體力了沒
        self.warehouse_full = False
        self.drag_fails = 0
        self.noeffect = 0         # 連續幾個動作點了沒反應
        self.stall = {}           # 訂單 key -> 東西都有了卻沒出現「完成」的次數
        self.size = (0, 0)        # 截圖寬高（像素），點擊前檢查有沒有超出視窗
        self.stats = {"合成": 0, "生產": 0, "交單": 0, "認棋子": 0, "放倉庫": 0}

    # ------------------------------------------------------------ 留證據
    def state(self):
        """程式當下怎麼想的，跟截圖一起存（回報用）。"""
        g = self.grid
        return {
            "視窗": {k: self.win.get(k) for k in ("owner", "title", "x", "y", "w", "h")},
            "截圖縮放": round(self.scale, 3),
            "棋盤": g and {"x0": round(g.x0, 1), "y0": round(g.y0, 1),
                          "cw": round(g.cw, 2), "ch": round(g.ch, 2)},
            "位置自檢": [str(c) for c in self.checks],
            "選取": [self.selected, self.sel_known],
            "體力": self.energy,
            "認得的棋子": {f"{r},{c}": f"{p.name}{p.level}" for (r, c), p in self.pieces.items()},
            "拖曳失敗": self.drag_fails, "沒反應": self.noeffect, "點錯格": self.mismatch,
            "統計": self.stats,
        }

    def evidence(self, kind, img=None, items=None, note="", force=False, extra_images=None):
        if self.report is None:
            return None
        img = self.img if img is None else img
        items = self.items if items is None else items
        try:
            path = self.report.add(kind, img, items, note=note, state=self.state(),
                                   force=force, extra_images=extra_images)
        except Exception as e:      # noqa: BLE001 — 存證據失敗不能讓主流程停
            self.log.line(f"  [存回報截圖失敗] {type(e).__name__}: {e}")
            return None
        if path:
            self.log.line(f"  截圖：{os.path.relpath(path, OUT)}（{note}）")
        return path

    # ------------------------------------------------------------ 看
    def refresh_window(self):
        """用視窗編號找同一個遊戲視窗現在的位置。不見了就等，等太久就停。

        不重新挑視窗：挑到別的視窗（例如另一個同名 App）就會點錯地方。
        """
        t0 = None
        while True:
            w = window_now(self.win["wid"])
            if w is not None:
                if t0 is not None:
                    self.log.say("遊戲視窗回來了")
                self.win = w
                return
            if t0 is None:
                t0 = time.time()
                self.log.say("看不到遊戲視窗（被縮小、切到別的桌面、或關掉了），等它回來")
            if not running or time.time() - t0 > WINDOW_WAIT:
                raise Halt("遊戲視窗不見了（被縮小、切到別的桌面、或關掉了）", "stop")
            time.sleep(2)

    def look(self):
        self.refresh_window()
        img = grab(self.win)
        self.scale = img_scale(self.win, img)
        size = (img.shape[1], img.shape[0])
        if size != self.size and self.verified is not None:
            self.log.say(f"遊戲視窗大小變了（{self.size[0]}×{self.size[1]} → "
                         f"{size[0]}×{size[1]}），重新確認棋盤位置")
            self.verified = None
        self.size = size
        self.look_bounds = dict(self.win)
        key = (self.win["x"], self.win["y"], self.win["w"], self.win["h"], size)
        if key != self.layout_key:
            self.layout_key = key
            self.layout_id += 1
        items = ocr(img)
        g = W.find_grid(img, items)
        self.geom_bad = False               # 這張有找到棋盤、但自檢沒過時才會變 True
        if g is not None:
            items = W.with_crop_ocr(img, items, g, ocr)
            g = self.accept(img, items, g)
        self.fresh = g is not None
        if g is not None:
            self.grid = g
            self.noboard = 0
        self.img, self.items = img, items
        return img, items

    def accept(self, img, items, g):
        """這張畫面找到的棋盤位置能不能用。回傳可以用的 Grid，不能用回傳 None。

        跟上次通過自檢的位置差不到 0.15 格就直接用（點完棋子跳出來的提示、
        訂單捲動會擋住自檢要看的字，不能每張都要求全部通過）。
        其他情況要整套自檢都過，才換成新的位置。
        """
        v = self.verified
        if v is not None and same_grid(g, v):
            self.geom_bad = False
            return g
        self.layout_id += 1                 # 位置跟上次確認的不一樣：之前算的點位都作廢
        self.checks = W.check_geometry(img, items, g)
        if all(c.ok for c in self.checks):
            self.log.line(("棋盤位置變了，新位置" if v else "棋盤位置") + "通過自檢："
                          f"左上 ({g.x0:.0f},{g.y0:.0f})，格子 {g.cw:.1f}×{g.ch:.1f} 像素")
            self.verified = g
            self.geom_bad = False
            return g
        self.geom_bad = True
        self.small = g.cw < MIN_CELL_PX
        bad = "；".join(str(c) for c in self.checks if not c.ok)
        self.log.line(f"找到的棋盤位置沒通過自檢，先不點：{bad}")
        self.evidence("geometry", img, items, note=bad,
                      extra_images={"標註": annotate(img, items, g)})
        return None

    def info_now(self, rc=None):
        """只讀下方資訊列（點完棋子用，比整張 OCR 快）。

        給 rc 的話，那一格沒有選取框就回傳空的 Info：點擊沒生效時，
        資訊列顯示的還是上一個選的東西，不能拿來當這一格的名字。
        """
        self.sel_ok = True
        tapped, self.just_tapped = self.just_tapped == rc, None
        # 選取框和資訊列是動畫慢慢出來的（她的 Mac 上生產器常常 0.45 秒還沒出來），
        # 所以沒看到就再等一下重看，最多 INFO_WAIT 秒
        end = time.time() + (INFO_WAIT if rc is not None else 0)
        while True:
            img = grab(self.win)
            sel = rc is None or W.is_selected(img, self.grid, rc)
            info = W.Info()
            if sel:
                info = W.read_info(W.crop_ocr(img, self.grid, W.INFO_BAR, ocr), self.grid)
                if rc is None:
                    break
                if info.name:
                    # 選取框出來了，資訊列可能還是上一個東西的名字：隔一下再讀一次，一樣才算
                    time.sleep(0.2)
                    again = W.read_info(W.crop_ocr(grab(self.win), self.grid, W.INFO_BAR, ocr),
                                        self.grid)
                    if (again.name, again.level) == (info.name, info.level):
                        break
                    info = W.Info()
            if time.time() >= end:
                break
            time.sleep(0.25)
        if not sel:
            self.sel_ok = False
            self.where_selected(img, rc, tapped)
            return W.Info()
        if rc is not None and tapped:
            self.mismatch = 0               # 剛點的那一格確實選起來了
        return info

    def where_selected(self, img, rc, tapped):
        """rc 沒選起來：看選取框在哪，順便記下現在選著哪一格。

        剛剛才點了 rc，選取框卻在別格（不是 rc、也不是點之前選著的那格），
        就是點的位置算錯了，連續幾次就停下來。沒點只是讀，不算。
        """
        sel = [c.rc for c in W.read_cells(img, self.grid) if c.sel]
        self.selected, self.sel_known = (sel[0], True) if len(sel) == 1 else (None, False)
        if not tapped or len(sel) != 1 or self.prev_sel is False or sel[0] in (rc, self.prev_sel):
            return                          # 沒點、點之前不確定選著哪一格、或根本沒反應：分不出來
        self.mismatch += 1
        note = f"點 {rc}，選取框卻出現在 {sel[0]}"
        self.log.say(note)
        self.evidence("mismatch", img, [], note=note)
        if self.mismatch >= MISMATCH_STOP:
            raise Halt(f"點的位置跟畫面對不上（{note}），先停下來", "mismatch")

    def empty_set(self, img=None):
        """空格。底圖有污漬、已經確認過是空格的（self.blank）也算，外觀沒變的話：
        規劃器把它們算成空格，這裡不算的話，規劃器說「有 2 格可以生產」、generate 卻說
        「只剩 1 格」，每一輪都這樣，一直原地打轉；東西生在污漬格上也會被當成沒反應"""
        cells = W.read_cells(img, self.grid) if img is not None else self.cells.values()
        return {c.rc for c in cells if c.kind == "empty" or (
            c.kind == "piece" and c.rc in self.blank
            and W.sig_dist(self.blank[c.rc], c.sig) < SIG_SAME)}

    def empties(self, img=None):
        return len(self.empty_set(img))

    # ------------------------------------------------------------ 動
    def inside(self, x, y):
        w, h = self.size
        return 0 <= x < w and 0 <= y < h

    def user_busy(self, need=ACT_IDLE):
        return user_idle() < need or mouse_down()

    def guard(self, pts, why, is_drag=False, allow_store=False, lid=None):
        """每次點、拖之前的檢查。可以動回傳 True；這次先不動回傳 False；要停下來就丟 Halt。

        lid：算出這些點位時的版面編號。版面之後變過（視窗移動、改大小、棋盤位置變了），
        點位就不能用了。
        """
        if not running:
            return False
        if self.verified is None:
            self.log.line("  棋盤位置還沒通過自檢，不點")
            return False
        if self.geom_bad:
            self.log.line("  這張畫面的棋盤位置沒通過自檢，不點")
            return False
        if lid is not None and lid != self.layout_id:
            self.log.line("  畫面版面變了，剛剛算好的位置作廢，重新看畫面")
            return False
        for x, y in pts:
            if not self.inside(x, y):
                self.log.line(f"  ({x},{y}) 在遊戲視窗外面，不點")
                return False
            bad = forbidden(self.grid, x, y, allow_store)
            if bad:
                raise Halt(f"要{why}的位置 ({x},{y}) 落在{bad}，棋盤位置可能算錯了，先停下來",
                           "mismatch")
        if self.user_busy(IDLE_BEFORE_DRAG if is_drag else ACT_IDLE):
            # 她正在用滑鼠或鍵盤：這次不點，回主迴圈等她停手（主迴圈等的時候
            # 還是會看 q、STOP、暫停），停手後重新看畫面再決定
            self.log.line("  有人在用滑鼠或鍵盤，先不點")
            time.sleep(0.3)
            return False
        now = window_now(self.win["wid"])
        if now is None or not same_bounds(now, self.look_bounds):
            self.log.say("遊戲視窗被移動或改了大小，重新看畫面")
            return False
        margin = 0.3 * self.grid.cw / self.scale
        for x, y in pts:
            gx, gy = self.win["x"] + x / self.scale, self.win["y"] + y / self.scale
            if not on_screen(gx, gy, margin):
                return self.blocked("要點的地方在螢幕外面或被 Dock 擋住，請把遊戲視窗整個拉進螢幕")
            blk = covered_by(self.win, x, y, self.scale)
            if blk:
                return self.blocked(f"遊戲被 {blk[0]} 蓋住了")
        self.blocked_since = None
        return True

    def blocked(self, why):
        now = time.time()
        if self.blocked_since is None:
            self.blocked_since = now
            self.log.say(f"{why}，等它移開")
        elif now - self.blocked_since > BLOCKED_STOP:
            raise Halt(f"{why}，等了 {BLOCKED_STOP} 秒還是一樣", "stop")
        time.sleep(2)
        return False

    def tap(self, x, y, why, lid=None):
        self.log.line(f"點 ({x},{y})：{why}")
        if not self.guard([(x, y)], why, lid=lid):
            return False
        click_bg(self.win, x, y, self.scale)
        self.sent += 1
        return True

    def tap_cell(self, rc, why):
        x, y = self.grid.center(*rc)
        prev = self.selected if self.sel_known else False
        if not self.tap(x, y, why):
            return False
        self.prev_sel = prev
        self.just_tapped = rc
        self.selected, self.sel_known = rc, False     # 點了不一定有生效，要讀畫面確認
        return True

    def drag_to(self, p0, p1, why, slow=False, allow_store=False):
        self.log.line(f"拖 {p0} → {p1}：{why}")
        if not self.guard([p0, p1], why, is_drag=True, allow_store=allow_store):
            return False
        drag(self.win, p0, p1, self.scale,
             steps=60 if slow else 14, duration=2.0 if slow else 0.35)
        self.sent += 1
        return True

    # ------------------------------------------------------------ 認棋子
    def sync(self, img):
        """用畫面更新棋盤模型：空掉的格子拿掉，外觀變了的格子重新認。回傳還不認得的格子。"""
        cells = W.read_cells(img, self.grid)
        self.cells = {c.rc: c for c in cells}
        sel = [c.rc for c in cells if c.sel]
        if sel:
            self.selected, self.sel_known = sel[0], True
        elif self.sel_known and self.selected is not None:
            self.sel_known = False      # 以為選著某格，畫面上卻沒有選取框：不要再相信記得的
        todo = []
        webs = 0
        for c in cells:
            recheck = False
            if c.kind in ("empty", "wood"):
                self.forget(c.rc)
                self.nosel.pop(c.rc, None)
                self.must_read.discard(c.rc)
                continue
            if c.rc in self.must_read:
                self.forget(c.rc)           # 自動合成換掉了：點來讀，不用外觀猜
                if time.time() - self.unreadable.get(c.rc, 0) > 120:
                    todo.append(c)
                continue
            if self.auto and c.kind == "web":
                # 蜘蛛網底下的不能拖、不能交，遊戲自動合成時也不算數：不用點來認。
                # 遊戲把一樣的合上去解開的話，格子會變成一般棋子，到時候再點來讀
                self.forget(c.rc)
                webs += 1
                continue
            p = self.pieces.get(c.rc)
            # 讀過名字的棋子（不是用外觀猜的）：格子沒空過就還是它。外觀會因為選取框、
            # 動畫變很多，以前這時候改用外觀猜，把魚丸猜成衣服、衣服猜成粗紙，
            # 確認完下一輪又猜錯，整晚卡在同一步（她 12/8 那次 777 次）。
            if p is not None and (c.rc not in self.guessed or
                                  W.sig_dist(self.sigs.get(c.rc), c.sig) < SIG_SAME):
                p.web = c.kind == "web"
                continue
            if c.rc in self.blank:
                fresh = time.time() - self.blank_at.get(c.rc, 0) < BLANK_RECHECK
                if fresh and W.sig_dist(self.blank[c.rc], c.sig) < SIG_SAME:
                    self.forget(c.rc)
                    continue                # 還是那塊污漬
                # 外觀變了（真的有東西放上來），或當成污漬太久了：再點一次確認。
                # 真的棋子剛好兩次都沒反應（動畫還沒跑完）會被誤當污漬，不能永遠不理
                del self.blank[c.rc]
                self.blank_at.pop(c.rc, None)
                self.nosel.pop(c.rc, None)
                recheck = True              # 要點來確認，不能用外觀猜（污漬會被猜成玻璃）
            # 污漬要先擋：她 12/11 那次一格有污漬的空格長得像 1 級玻璃（透明的），
            # 先用外觀猜成玻璃 → 點了讀不到名字 → 下一輪又猜成玻璃，點了 805 次
            # 點過卻沒選起來的格子也一樣：要點到確定為止，不用外觀猜
            hit = None if recheck or self.nosel.get(c.rc) else self._from_cache(c.sig)
            if hit:
                self.pieces[c.rc] = P.Piece(c.rc, hit[0], hit[1], web=c.kind == "web",
                                            gen=c.gen or self._is_gen(hit[0], hit[1]))
                self.sigs[c.rc] = c.sig
                self.guessed.add(c.rc)
                continue
            self.forget(c.rc)
            if time.time() - self.unreadable.get(c.rc, 0) > 120:
                todo.append(c)
        if webs != self.webs_said:
            self.webs_said = webs
            if webs:
                self.log.say(f"蜘蛛網底下有 {webs} 格：不能拖也不能交，不點它們"
                             "（遊戲合上去解開之後會再讀）")
        for rc in [rc for rc in self.blank if self.cells[rc].kind != "piece"]:
            del self.blank[rc]
            self.blank_at.pop(rc, None)
            self.nosel.pop(rc, None)
        return todo

    def forget(self, rc):
        self.nouse.discard(rc)
        self.pieces.pop(rc, None)
        self.sigs.pop(rc, None)
        self.guessed.discard(rc)

    def learn(self, rc, info):
        """rc 是合成出來的、我們知道它「應該是」哪條鏈幾級：讀到的名字表上沒有但等級對，
        就是台版名字跟表不一樣（例如舊布 = 碎布），記下來。回傳學到的 Kind 或 None。"""
        k = self.expect.pop(rc, None)
        if not k or not info.name or info.level != k.level or wd.lookup(info.name, info.level):
            return None
        self._remember(info.name, k)
        return k

    def learn_up(self, rc, info):
        """rc 是兩個表上沒有的東西合出來的：結果的名字表上有，就知道原本那個是同一條鏈的低一級
        （例如兩個「舊布」合出「長繩（2 級）」，舊布就是布鏈 1 級）。"""
        src = self.expect_up.pop(rc, None)
        if not src or not info.name or info.level != src[1] + 1:
            return
        k = wd.lookup(info.name, info.level)
        if k and wd.lookup(src[0], src[1]) is None:
            self._remember(src[0], wd.lookup(wd.chain_names(k.chain)[src[1] - 1], src[1]))

    def _remember(self, name, k):
        wd.ALIASES[wd.norm(name)] = k.name
        self.log.say(f"學到新名字：{name} = {k.name}（{k.chain} {k.level} 級）")
        try:
            known = load_names()
            known[wd.norm(name)] = k.name
            save_json(NAMES_FILE, known)
        except OSError as e:
            self.log.line(f"  [記名字失敗] {e}")

    def announce(self, orders):
        """目標換了就說一次：現在在做哪張單、還差多少體力、後面排哪幾張。"""
        gens = [p for p in self.pieces.values() if p.gen and p.kind is not None]
        if self.auto:
            ranked = P.rank_auto(orders, P.items_of(self.pieces), gens,
                                 self.target and self.target[0], self.skip, self.uses_left())
        else:
            ranked, _, _ = P.schedule(orders, P.items_of(self.pieces), gens)
        todo = [(c, o) for _, c, o in ranked if c is not None and c > 0]
        self.drag_rank = [] if self.auto else todo
        gk = {p.rc: p.kind for p in gens if not p.web}
        stuck = []                          # 現在做不出來的單，和缺的是哪樣東西
        for _, c, o in ranked:
            if c is None and o.needs:
                lack = [n.name for n in o.needs
                        if n.kind is None or P.best_generator(n.kind.chain, gk) is None]
                if self.auto and not lack and len({(n.name, n.level) for n in o.needs}) \
                        < len(o.needs):
                    lack = ["要兩個一樣的，自動合成開著留不住"]
                elif self.auto and not lack and P.order_sig(o) in self.skip:
                    lack = ["點了很多下都沒做出來，跳過"]
                stuck.append(f"+{o.reward}（{'、'.join(lack) or '?'}）")
        # 自動合成模式用內容認單（位置每次滑訂單列都會差一點，會一直重報）
        ident = P.order_sig if self.auto else self.order_key
        if self.auto:
            # 只有「先做哪張」或「有哪些單」變了才重印（她 12/20 那次印了 110 次）
            key = (todo and ident(todo[0][1]), tuple(sorted({repr(ident(o)) for _, o in todo})),
                   tuple(sorted(set(stuck))))
        else:
            key = (tuple(ident(o) for _, o in todo), tuple(stuck))
        if key == self.goal or not (todo or stuck):
            return
        self.goal = key
        if self.auto:
            self._announce_auto(ranked, stuck)
            return
        if todo:
            cost, o = todo[0]
            what = "、".join(f"{n.name}（{n.level}級）" for n in o.needs) or "還沒讀到內容"
            self.log.say(f"目前的目標：訂單 +{o.reward}（{what}），整張單大約還要 {cost:.0f} 點體力"
                         + ("；之後依序：" + " → ".join(f"+{x.reward}" for _, x in todo[1:])
                            if len(todo) > 1 else ""))
        if stuck:
            self.log.say("現在做不出來的單（棋盤上沒有能生它的生產器）：" + "、".join(stuck))

    def _announce_auto(self, ranked, stuck):
        """自動合成模式：每張單要花多少體力、CP 多少、先做哪張，一次列出來。"""
        def what(o):
            return "、".join(f"{n.name}{n.level}" for n in o.needs) or "還沒讀到"
        lines, first = [], True
        self.queue = []
        for cp, c, o in ranked:
            if c is None:
                continue
            if c == 0:
                lines.append(f"  +{o.reward}（{what(o)}）：東西都有了，等遊戲交")
                continue
            spent = self.target_spent if self.target and self.target[0] == P.order_sig(o) else 0
            total = spent + c
            if not first:
                self.queue.append(o.reward)
            lines.append(f"  +{o.reward}（{what(o)}）：" + (
                f"已花 {spent}、還要約 {c:.0f}，總共約 {total:.0f} 體力" if spent
                else f"約 {c:.0f} 體力") + f"，CP {o.reward / max(total, 0.5):.2f}"
                + ("  ← 先做這張" if first else ""))
            first = False
        unread = [o for _, c, o in ranked if c is None and not o.needs]
        if unread:
            lines.append("  還沒讀到要什麼：" + "、".join(f"+{o.reward}" for o in unread))
        if stuck:
            lines.append("  做不出來：" + "、".join(stuck))
        self.log.say("訂單估算（CP = 家園幣 ÷ 整張單的體力，越高越划算；一次只做一張，做完再換）：\n"
                     + "\n".join(lines))

    def pin_progress(self, act):
        """圖形介面頂端固定那一行：正在做哪張、花了多少、還要多少、大概幾分鐘。
        只在介面裡跑時送（介面讀「目前的目標：」那行釘在紀錄上方）；終端機版動作那行已經有這些數字，
        也不寫進 run.log。介面也會把這行印進紀錄，所以換單、湊齊、每花 PIN_EVERY 點體力才送一次。"""
        o = act.order
        if o is None or self.stdout_tty or not (act.detail.get("generate") or act.detail.get("ready")):
            return
        what = "、".join(f"{n.name}{n.level}" for n in o.needs)
        head = f"目前的目標：訂單 +{o.reward}（{what}）"
        sig = P.order_sig(o)
        spent = self.target_spent if self.auto else self.book.get(sig, (0, 0, 0, 0))[3]
        queue = self.queue if self.auto else \
            [x.reward for _, x in self.drag_rank if P.order_sig(x) != sig]
        if act.detail.get("ready"):
            text = head + "　東西都有了，等遊戲交單"
        else:
            cost = act.detail.get("cost") or 0.0
            t0 = self.target_plan[1] if self.target_plan else None
            if not self.auto:
                b = self.book.get(P.order_sig(o))
                t0 = b[1] if b else None
            total = act.detail.get("total") or spent + cost
            text = (head + f"　已花 {spent}／預估共 {total:.0f} 體力，還要約 {cost:.0f} 下")
            if t0 is not None and spent >= 3:
                mins = (time.time() - t0) / spent * cost / 60
                text += f"（約 {max(mins, 1):.0f} 分鐘）"
            text += f"　CP {o.reward / max(total, 0.5):.2f}"
        if self.energy is not None:
            text += f"　體力 {self.energy}"
        if queue:
            text += "　下一張 +" + str(queue[0])
        mark = (sig, bool(act.detail.get("ready")))
        if self.pinned is not None and self.pinned[0] == mark and \
                spent - self.pinned[1] < PIN_EVERY:
            return
        self.pinned = (mark, spent)
        print(text, flush=True)

    def used_up(self, rc, gen):
        """會用完的生產器消失了：記下它點了幾下。自己合出來的那台是全新的，次數就是答案；
        本來就在棋盤上的可能用過，只有比目前估的多才更新。"""
        n, chain = self.taps_on.pop(rc, 0), gen.kind.chain
        fresh = rc in self.built
        self.built.discard(rc)
        self.forget(rc)
        self.log.say(f"{gen.name} 用完了，這台點了 {n} 下" + ("（全新的，記下來）" if fresh else ""))
        if n and (fresh or n > wd.uses(chain)):
            wd.OBSERVED.setdefault("#uses", {})[chain] = n

    def settle_born(self):
        """剛生出來的棋子認出來了：記下這種生產器實際生了什麼（估體力用）。"""
        for rc, gen_chain in list(self.born.items()):
            p = self.pieces.get(rc)
            if p is None:
                c = self.cells.get(rc)
                if c is None or c.kind == "empty":
                    del self.born[rc]
                continue
            del self.born[rc]
            k = p.kind
            if k and any(c == k.chain for c, _ in wd.PRODUCES.get(gen_chain, [])):
                wd.observe(gen_chain, k.chain, wd.units(k.level))

    def _from_cache(self, sig):
        best = None
        for s, name, lv in self.cache:
            d = W.sig_dist(s, sig)
            if d < SIG_SAME and (best is None or d < best[0]):
                best = (d, name, lv)
        return best[1:] if best else None

    @staticmethod
    def _is_gen(name, lv):
        k = wd.lookup(name, lv)
        return bool(k and k.kind == "gen")

    def tap_safe(self, rc):
        """現在點 rc 會不會只是選取。

        生產器、體力瓶、家園幣、箱子「已經選著再點一下」就會生產或用掉。
        選取狀態確定、而且選著的是別格，就安全；不確定時讀下方資訊列：
        沒選東西、或選著的是普通物品（普通物品點兩下也不會怎樣）都安全；
        選著的是會被點掉的東西、又分不出是不是 rc，就先把選取移走。
        """
        if self.sel_known and self.selected != rc:
            return True
        info = self.info_now()
        if info.none:
            self.selected, self.sel_known = None, True
            return True
        k = wd.lookup(info.name, info.level) if info.name else None
        if k and k.kind == "item" and not info.producer:
            return True                     # 選著的是普通物品
        mine = self.pieces.get(rc)
        if info.name and mine and rc not in self.guessed and \
                (wd.norm(info.name), info.level) != (wd.norm(mine.name), mine.level):
            return True                     # 選著的是別的東西（rc 是用外觀猜的就不能這樣推）
        return self._move_selection(rc)

    def _move_selection(self, rc):
        """把選取移到一個點了不會怎樣的地方：認得的普通物品，或空格。"""
        for prc, p in self.pieces.items():
            k = p.kind
            if prc != rc and k and k.kind == "item" and not p.web:
                if not self.tap_cell(prc, "先點一個普通物品，確定選取在哪"):
                    return False
                time.sleep(SETTLE_TAP)
                if W.is_selected(grab(self.win), self.grid, prc):
                    self.selected, self.sel_known = prc, True
                    return True
                break
        empty = next((c.rc for c in self.cells.values() if c.kind == "empty"), None)
        if empty:
            if not self.tap(*self.grid.center(*empty), "點空格，取消選取"):
                return False
            time.sleep(SETTLE_TAP)
            if self.info_now().none:
                self.selected, self.sel_known = None, True
                return True
        self.log.line(f"  {rc} 點下去可能會生產或用掉東西，不確定它是不是已經選著，先不點")
        return False

    def identify(self, todo):
        """點沒看過的棋子，讀名字。點一下只會選取；已經選取的不再點，直接讀。
        沒閃電的先點，選取位置確定了再點生產器。

        回傳 0 代表這輪什麼都沒做（剩下的都不敢點），可以拿現有的認識去規劃；
        其他代表做了事或被打斷，要重新看畫面。
        """
        n = done = 0
        for c in sorted(todo, key=lambda c: c.gen):
            if n >= TAPS_PER_LOOK or not running:
                break
            if c.rc != self.selected:
                if not self.tap_safe(c.rc):
                    self.give_up_verify(c)              # 只是為了確認才讀的：不敢點就算了，別卡住
                    continue
                if not self.tap_cell(c.rc, "認棋子"):
                    return 1                # 這次點不下去（有人在用滑鼠、被蓋住）：重新看畫面
                time.sleep(SETTLE_TAP)
                n += 1
            info = self.info_now(c.rc)
            if not info.name:
                self.unreadable[c.rc] = time.time()
                self.give_up_verify(c)
                if self.sel_ok:
                    self.selected, self.sel_known = None, False
                    note = f"{c.rc} 選起來了，下面卻讀不到名字"
                    self.evidence("unreadable", grab(self.win), [], note=note)
                else:
                    note = f"{c.rc} 點了沒有出現選取框"
                    self.evidence("noeffect", grab(self.win), [], note=note)
                    self.nosel[c.rc] = self.nosel.get(c.rc, 0) + 1
                    if self.nosel[c.rc] >= NOSEL_BLANK and c.kind == "piece":
                        # 她的棋盤底圖有幾格有深色污漬，看起來不像空格，點了當然沒反應
                        self.blank[c.rc] = c.sig
                        self.blank_at[c.rc] = time.time()
                        note += f"（第 {self.nosel[c.rc]} 次，當成空格，不再點）"
                self.log.line(f"  {note}")
                continue
            self.selected, self.sel_known = c.rc, True
            self.must_read.discard(c.rc)
            self.verify_old.pop(c.rc, None)
            self.nosel.pop(c.rc, None)          # 讀到了：以前沒反應的次數不算數（不然整晚累積兩次就被當污漬）
            self.learn(c.rc, info)              # 合成出來的、外觀變了要重認：順便學名字
            self.learn_up(c.rc, info)
            p = P.Piece(c.rc, info.name, info.level, web=c.kind == "web",
                        gen=c.gen or self._is_gen(info.name, info.level))
            self.pieces[c.rc] = p
            self.sigs[c.rc] = c.sig
            self.guessed.discard(c.rc)
            if c.sig is not None:
                self.cache.append((c.sig, info.name, info.level))
            self.stats["認棋子"] += 1
            done += 1
            self.log.line(f"  {c.rc} = {info.name}（等級{info.level}）"
                          f"{'' if p.kind else '  ← 表上查不到，照名字處理'}")
        return n + done

    # ------------------------------------------------------------ 訂單
    def order_key(self, o):
        if o.hidden and o.key is not None:
            return o.key                    # 看不到的單：用掃到它那時候記下的位置
        return (o.reward, round((o.x + self.bar_off) / self.grid.cw))

    @staticmethod
    def same_look(a_reward, a_sig, b):
        """獎勵一樣、托盤看起來一樣：同一張單（或內容一樣的另一張，要的東西也一樣）。"""
        b_sig = getattr(b, "sig", None)
        return (a_reward == b.reward and a_sig is not None and b_sig is not None
                and float(abs(a_sig - b_sig).mean()) < W.ORDER_SIG_SAME)

    def recall(self, o):
        """這張單讀過嗎：用托盤的樣子找，找不到再用位置。回傳 needs 或 None。"""
        for reward, sig, needs in self.known:
            if self.same_look(reward, sig, o):
                return list(needs)
        key = self.order_key(o)
        if key in self.orders_seen:
            needs = list(self.orders_seen[key])
            self._learn_look(o, needs)      # 托盤多了綠勾之類的：這個樣子也記下來
            return needs
        return None

    def _learn_look(self, o, needs):
        sig = getattr(o, "sig", None)
        if sig is not None and not any(self.same_look(r, s_, o) for r, s_, _ in self.known):
            self.known.append((o.reward, sig, list(needs)))
            del self.known[:-KNOWN_MAX]

    def swipe_bar(self, forward):
        """滑訂單列：forward 看右邊（後面）的單。回傳 (新畫面, 讀到的字)，點不下去回傳 None。"""
        u0, u1 = SWIPE_U if forward else SWIPE_U[::-1]
        if not self.drag_to(self.grid.at(u0, SWIPE_V), self.grid.at(u1, SWIPE_V),
                            "滑訂單列，看其他訂單", slow=True):
            return None
        time.sleep(SETTLE_SWIPE)
        img, items = self.look()
        if self.bar_shots < BAR_SHOTS:
            self.bar_shots += 1
            got = W.read_orders(img, items, self.grid) if self.fresh else []
            self.evidence("bar", img, items, force=True,
                          note=f"滑訂單列（{'看右邊' if forward else '看左邊'}）之後：讀到 " +
                          ("、".join(f"+{o.reward}@{(o.x - self.grid.x0) / self.grid.cw:.1f}格"
                                     for o in got) or "沒有訂單"))
        if not self.fresh:
            return None
        return img, items

    def swipe_px(self, forward):
        """滑一次訂單列「應該」移多少像素（往左是負的）。實際會差一點，只拿來在對不準時挑最接近的。"""
        d = (SWIPE_U[0] - SWIPE_U[1]) * self.grid.cw
        return -d if forward else d

    def _needs_more(self, orders):
        """特地滑過來交、東西都有了卻沒「完成」：跟 check_quantities 一樣，當成要兩個。"""
        alloc, _ = P.allocate(orders, P.items_of(self.pieces))
        for o in orders:
            key = self.order_key(o)
            if key in self.scan_tried and o.needs and not o.done_at and all(alloc[id(o)]) \
                    and len(o.needs) == 1:
                n = o.needs[0]
                o.needs.append(wd.Need(n.name, n.level, n.kind))
                self._remember_needs(o, o.needs)
                self.scan_tried.discard(key)    # 湊齊兩個之後還要再滑過來交
                self.log.say(f"訂單 +{o.reward} 的 {n.name} 有了卻不能交，應該是要兩個")

    def _swipe_to_start(self, orders):
        """一直往右滑，直到訂單列不動（捲到最左邊）。"""
        for _ in range(SWIPES_MAX):
            r = self.swipe_bar(False)
            if r is None:
                return None
            new = W.read_orders(*r, self.grid)
            dx = W.bar_shift(orders, new, self.grid, expect=self.swipe_px(False))
            orders = new
            if dx is not None and abs(dx) < 0.3 * self.grid.cw:
                break
        self.bar_off = 0.0
        return r

    def scan_orders(self):
        """掃一次訂單列。被打斷就把看到一半的全部丟掉、下一輪重掃（重掃會先滑回最左邊）；
        連續 3 次都被打斷，就先只看畫面上的單，等下次交單再試。"""
        r = self._scan()
        if r is None:
            # 被打斷：之前掃到的單留著（用托盤的樣子跟畫面上的對，不會重複算），
            # 以前整個清掉，正在做的單一下子看不到，目標就跳去別張
            self.bar_off = 0.0
            self.scan_fails += 1
            self.scan_due = self.scan_fails < 3
            if not self.scan_due:
                # 不放棄：以前要等到下次交單才再掃，後面的單一直沒看到
                self.scan_retry_at = time.time() + SCAN_RETRY
                self.scan_fails = 0
                self.log.say(f"滑訂單列一直被打斷，先只看畫面上的單，{SCAN_RETRY} 秒後再滑一次")
            return None
        self.scan_fails, self.scan_due = 0, False
        self.scans += 1
        if self.partial & set(self.hidden) and self.partial_rescans < PARTIAL_RESCANS:
            # 有單只讀到一部分（看不到的那幾張不會在主迴圈重點）：等一下再滑一次
            self.partial_rescans += 1
            self.scan_retry_at = time.time() + SCAN_RETRY
            self.log.say(f"有訂單沒讀完整，{SCAN_RETRY} 秒後再滑一次訂單列")
        return True

    def _scan(self):
        """把訂單列從最左邊滑到最右邊，每張單都讀內容。看完滑回最左邊。

        中途看到可以交的單就停在那裡，讓主迴圈去按完成。
        回傳 True 看完（要重新看畫面）；None 被打斷。
        """
        img, items = self.img, self.items
        orders = W.read_orders(img, items, self.grid)
        # 不用「下一張應該在哪」去猜還有沒有單（漏讀一個 +N 就會猜錯）：
        # 兩邊都真的滑到訂單列不動為止，才算全部看過
        self.log.say("滑訂單列，左右兩邊都滑到底，把每張單看過一遍")
        r = self._swipe_to_start(orders)
        if r is None:
            return None
        img, items = r
        self.bar_off, seen, swiped = 0.0, {}, False
        for n in range(SWIPES_MAX + 1):
            got = self.probe_orders(img, items)
            if got is None:
                return None
            for o in got:
                o.key = self.order_key(o)
                if any(self.same_look(h.reward, getattr(h, "sig", None), o)
                       and h.needs == o.needs for h in seen.values()):
                    continue                # 滑完位置算偏了，同一張單又看到一次
                seen[o.key] = o
            self._needs_more(got)
            if any(o.done_at for o in got):
                self.log.say("有一張可以交了，先交")
                self.hidden = seen
                return True
            if n == SWIPES_MAX:
                self.log.say(f"往右滑了 {SWIPES_MAX} 次還沒到底，後面可能還有單沒看到")
                break
            r = self.swipe_bar(True)
            if r is None:
                return None
            swiped = True
            img, items = r
            dx = W.bar_shift(got, W.read_orders(img, items, self.grid), self.grid,
                             expect=self.swipe_px(True))
            if dx is None:
                self.log.say("滑完對不起來，不知道滑了多少，先不看後面的單")
                self.evidence("order", img, items, note="滑訂單列之後對不起來")
                break
            if abs(dx) < 0.3 * self.grid.cw:
                self.log.line("  訂單列不動了，右邊到底")
                break
            self.bar_off -= dx
        self.hidden = seen
        self.log.say(f"訂單列一共 {len(seen)} 張：" + "、".join(
            f"+{o.reward}" for _, o in sorted(seen.items(), key=lambda kv: kv[0][1])))
        # 對不起來就跳出來的時候 bar_off 沒更新，但列其實已經捲了：有滑過就一定滑回去，
        # 不然畫面上的單會用錯的位置當名字（同一張單被當成看得到和看不到的兩張）
        if self.bar_off or swiped:
            if self._swipe_to_start(W.read_orders(img, items, self.grid)) is None:
                return None
        return True

    def with_hidden(self, orders):
        """畫面上的訂單 + 掃訂單列時看過、現在捲走的訂單（標成 hidden）。"""
        vis = {self.order_key(o) for o in orders}
        out = list(orders)
        # 畫面上每張單抵掉一張掃到的（掃訂單列時畫面上的也掃到了）。托盤長得一樣的優先，
        # 其次內容一樣的：托盤多了綠勾樣子會變，她 12/20 的估算清單 +64、+70 各出現兩次
        left = Counter(P.order_sig(o) for o in orders if o.needs)
        for k, h in self.hidden.items():
            sig = P.order_sig(h) if h.needs else None
            if any(self.same_look(o.reward, getattr(o, "sig", None), h) for o in orders):
                if left.get(sig):
                    left[sig] -= 1
                continue                    # 其實就在畫面上（位置對不上而已）
            if sig is not None and left.get(sig):
                left[sig] -= 1
                continue
            if k not in vis and h.needs:
                h.hidden, h.done_at, h.slots = True, None, []
                out.append(h)
        return out

    def probe_orders(self, img, items):
        """讀訂單要什麼：點托盤上的東西看圖鑑。讀過的記起來，訂單沒變就不再點。

        圖鑑關不掉的話回傳 None（這一輪不要再做別的，交給主迴圈處理彈窗）。
        一張單只要有一個位置沒讀成（點不下去、圖鑑上的字沒讀到），這張就不記，
        下次重點：以前記成「只要一樣」，之後還會被猜成「要兩個一樣的」。
        """
        orders = W.read_orders(img, items, self.grid)
        lid = self.layout_id                # 托盤的位置是用這張畫面算的
        if not orders:
            self.evidence("order", img, items, note="訂單列一張都沒讀到")
        for o in orders:
            key = self.order_key(o)
            known = self.recall(o)
            if known is not None:
                o.needs = known
                self.orders_seen.setdefault(key, list(known))
                continue
            if o.done_at:
                continue                    # 可以交的單直接交，不用知道內容
            if not o.slots:
                continue
            r = self._probe_one(o, lid)
            if r is None:
                return None
            found, ok = r
            if ok and found:
                self._remember_needs(o, found)
                self.log.say(f"訂單 +{o.reward}：" + "、".join(
                    f"{n.name}（{n.level}級）{'' if n.kind else '?'}" for n in found))
            elif found:
                self.partial.add(key)
                self.log.line(f"訂單 +{o.reward}：只讀到 " + "、".join(n.name for n in found)
                              + "，有位置沒讀成，先不記，下次再點")
            else:
                self.log.line(f"訂單 +{o.reward}：點了托盤沒跳圖鑑")
        return orders

    def _probe_one(self, o, lid):
        """依序點一張單托盤上的位置。回傳 (讀到的東西, 每個位置都有讀成)；要中斷回傳 None。"""
        found, hits, ok = [], [], True
        for i, slot in enumerate(o.slots):
            if len(found) >= 3 or not running:
                break
            if i == 3 and _layout_done(hits, found):
                break
            if i == 3 and len(found) == 2 and hits[2] is not None:
                continue                    # 兩樣、正中間點到其中一樣：左邊 17% 一定也是第一樣，
                                            # 只要看右邊 83% 有沒有第三樣
            got = None
            for attempt in range(2):        # 沒跳圖鑑：可能是點的那下沒收到，再點一次
                if not self.tap(*slot, f"看訂單 +{o.reward} 要什麼", lid=lid):
                    if lid != self.layout_id:
                        return None         # 版面變了，剩下的托盤位置都不能用
                    ok = False              # 這次點不下去（有人在用滑鼠）：這張先不記
                    break
                time.sleep(SETTLE_POPUP)
                pimg, pitems = self.look()
                pop = W.read_popup(pitems, self.grid)
                if pop is None and self.fresh and lid == self.layout_id:
                    time.sleep(SETTLE_POPUP)    # 圖鑑可能還在跳出來
                    pimg, pitems = self.look()
                    pop = W.read_popup(pitems, self.grid)
                if pop is None:
                    if not self.fresh or lid != self.layout_id:
                        # 棋盤被不認得的東西蓋住（可能是圖鑑開了但字沒讀到）：
                        # 不要再點下一個，交給主迴圈
                        self.evidence("order", pimg, pitems,
                                      note=f"點訂單 +{o.reward} 的托盤 {slot}，畫面看不懂")
                        return None
                    continue                # 托盤上的空位，或點的那下沒收到：再點一次
                if pop.title and pop.level:
                    got = (pop.title, pop.level)
                    if not any((f.name, f.level) == got for f in found):
                        found.append(wd.Need(pop.title, pop.level,
                                             wd.lookup(pop.title, pop.level)))
                else:
                    ok = False              # 圖鑑開了，字沒讀到
                if not self.close_popup(pop):
                    return None             # 沒讀完整，不記；下次重讀
                break
            hits.append(got)
            if not ok:
                break
        return found, ok

    def _remember_needs(self, o, needs):
        key = self.order_key(o)
        self.orders_seen[key] = list(needs)
        o.needs = list(needs)
        self.partial.discard(key)
        for i, (r, sig, _) in enumerate(self.known):    # 改過內容（例如要兩個）：一起改
            if self.same_look(r, sig, o):
                self.known[i] = (r, sig, list(needs))
        self._learn_look(o, needs)

    def check_quantities(self, orders):
        """點圖鑑只知道要什麼，不知道要幾個：同一張單上兩個一樣的東西會被當成一個。
        東西看起來都有了，卻連續幾輪沒出現「完成」，就當成要兩個。"""
        alloc, _ = P.allocate(orders, P.items_of(self.pieces))
        for o in orders:
            key = self.order_key(o)
            if o.needs and not o.done_at and all(alloc[id(o)]):
                self.stall[key] = self.stall.get(key, 0) + 1
                # 開著自動合成要等久一點：遊戲自動交單可能有延遲，判斷錯了這張單就永遠不做
                t0 = self.stall_t.setdefault(key, time.time())
                due = (time.time() - t0 >= AUTO_NEED_TWO) if self.auto else self.stall[key] == 3
                if due and len(o.needs) == 1:
                    n = o.needs[0]
                    o.needs.append(wd.Need(n.name, n.level, n.kind))
                    self._remember_needs(o, o.needs)
                    self.log.say(f"訂單 +{o.reward} 的 {n.name} 有了卻不能交，應該是要兩個")
            else:
                self.stall.pop(key, None)
                self.stall_t.pop(key, None)

    def close_popup(self, pop):
        """按 ✕ 關掉彈窗，回傳有沒有關掉（彈窗不見了、而且棋盤又看得到了才算）。"""
        if pop and pop.close_at:
            self.tap(*pop.close_at, f"關掉{pop.title or '彈窗'}")
            time.sleep(SETTLE_TAP)
        _, items = self.look()
        return W.read_popup(items, self.grid) is None and self.fresh

    # ------------------------------------------------------------ 執行
    def progress(self, ok, what):
        """記錄這個動作有沒有讓畫面變化。連續幾次都沒有就停下來（不要一直點）。"""
        if ok:
            self.noeffect = 0
            return None
        self.noeffect += 1
        self.log.line(f"  {what}：畫面沒變（連續第 {self.noeffect} 次）")
        self.evidence("noeffect", note=f"{what}：畫面沒變（連續第 {self.noeffect} 次）")
        if self.noeffect >= NOEFFECT_STOP:
            return f"連續 {self.noeffect} 次{what}都沒反應，請看一下遊戲畫面"
        return None

    def do(self, act):
        """執行一個動作並確認結果。回傳 None 繼續；字串 = 要停下來的原因。"""
        self.log.say(act.why)
        if act.kind == "tap" and act.detail.get("generate"):
            self.expect_done = bool(act.detail.get("finish"))
            return self.generate(act.at, act.detail.get("batch", 1))
        self.ledger = None          # 自己用掉、收進倉庫、交單：棋盤上的東西本來就會變少
        self.conserve = None
        self.expect_done = False
        self.rate_pending = None
        if act.kind == "tap":                       # 交單
            if not self.tap(*act.at, act.why):
                return None
            time.sleep(1.2)
            img, items = self.look()
            # 交掉的那張還在原位、還有「完成」才算沒交成（別張滑過來剛好也能交不算）
            o0 = act.order
            still = any(o.done_at and abs(o.done_at[0] - act.at[0]) < 0.6 * self.grid.cw
                        and (o0 is None or (o.reward == o0.reward
                                            and abs(o.x - o0.x) < 0.6 * self.grid.cw))
                        for o in W.read_orders(img, items, self.grid))
            if not still:
                self.submitted(o0.reward if o0 is not None else 0,
                               sig=P.order_sig(o0) if not self.auto and o0 is not None else None)
            return self.progress(not still, "按完成")
        if act.kind == "use":
            if not self.confirm(act.at):
                return None
            k = self.pieces[act.at].kind if act.at in self.pieces else None
            if k is not None and k.kind == "use" and not self.last_info.max_level:
                # 她的規則：家園幣、體力瓶這些要合到最高等級才能用。表上的「最高級」是抄來的，
                # 以遊戲自己寫的「該棋子處於最高等級」為準，沒看到就不點
                self.nouse.add(act.at)
                self.log.say(f"{self.pieces[act.at].name} 下面沒寫「處於最高等級」，先不用（留著繼續合）")
                return None
            before = self.empties()
            old = self.cells.get(act.at)
            pre = dict(self.cells)
            if not self.tap_cell(act.at, act.why):
                return None
            time.sleep(SETTLE_DRAG)
            if self.auto:
                self.wait_still()           # 箱子生的東西也會被自動合掉
            img, cell = self._cell_after(act.at)
            self.reread(pre, img, act.at)
            changed = cell.kind == "empty" or self.empties(img) < before or \
                W.sig_dist(old.sig if old else None, cell.sig) >= SIG_SAME
            self.pieces.pop(act.at, None)
            return self.progress(changed, f"點{act.at}")
        if act.kind == "drag":
            return self.merge(act.at, act.to, act.why)
        if act.kind == "store":
            return self.store(act.at)
        if act.kind == "reward":
            before = self.empties()
            pre = dict(self.cells)
            if not self.tap(*self.grid.at(*W.REWARD_BOX_AT), act.why):
                return None
            time.sleep(SETTLE_DRAG)
            if self.auto:
                self.wait_still()
            img, _ = self.look()
            self.reread(pre, img, None)
            return self.progress(self.fresh and self.empties(img) < before, "拿獎勵區")
        return None

    def submitted(self, reward, rescan=True, sig=None):
        """交掉一張單（自己按完成，或遊戲自動交）：記下來，訂單列重讀。
        rescan=False：交掉之後已經重掃過訂單列了（遊戲自動交的，是重掃才確認的）。
        sig：交掉的是哪張（order_sig）；是正在做的那張就記一列預估 vs 實際。"""
        if not self.auto:
            b = self.book.pop(sig, None)        # 沒為它點過生產器（現貨就夠）的不記：沒有預估可以比
            if b is not None:
                self.log_order(reward, "按完成", *b)
        elif self.target is not None and self.target_plan is not None and \
                (self.target[0] == sig if sig is not None else self.target[1] == reward):
            self.log_order(reward, "遊戲自動交" if not rescan else "按完成",
                           *self.target_plan, self.target_spent, self.target_gens)
        self.stats["交單"] += 1
        self.coins += reward
        self.dry = 0
        if rescan:
            self.orders_seen.clear()        # 訂單列會往前補，重讀
            self.hidden, self.scan_tried = {}, set()
            self.partial, self.partial_rescans = set(), 0
            self.scan_due = True
        self.stall.clear()
        self.stall_t.clear()
        self.target, self.target_taps = None, 0
        self.target_spent, self.target_plan = 0, None
        self.ledger, self.bar_before = None, None
        self.conserve = None

    def track(self, act):
        """手動合成：記下這一下生產是為了哪張單。會同時顧好幾張單，所以每張分開記；
        順便掉給別張單的，體力還是記在當時要做的那張。"""
        self.book_sig = None
        if act.order is None or not act.detail.get("generate"):
            return
        sig = P.order_sig(act.order)
        cost = next((c for c, o in self.drag_rank if P.order_sig(o) == sig), 0.0)
        act.detail["cost"] = cost
        self.book_sig = sig
        what = "、".join(f"{n.name}{n.level}" for n in act.order.needs)
        if sig not in self.book:
            # 湊到一個才發現要兩個（check_quantities）：內容變了，還是同一張單，接著記
            alive = {P.order_sig(o) for _, o in self.drag_rank}
            old = next((k for k in self.book if k not in alive and k[0] == sig[0]
                        and set(k[1]) == set(sig[1])), None)
            self.book[sig] = self.book.pop(old) if old else [cost, time.time(), what, 0, Counter()]
            self.book[sig][2] = what
        spent = self.book[sig][3]
        total = spent + cost
        act.why = (f"點 {self.pieces[act.at].name} 生產（訂單 +{act.order.reward}；這張預估總共約 "
                   f"{total:.0f} 體力{f'（已花 {spent}）' if spent else ''}，還要約 {cost:.0f}，"
                   f"CP {act.order.reward / max(total, 0.5):.2f}）")

    def log_order(self, reward, how, est, t0, what, spent, gens):
        """交掉正在做的那張單：在訂單紀錄.csv 加一列（這次的紀錄 zip 裡也放一份）。"""
        diff = f"{(est - spent) / spent:+.0%}" if spent else ""
        row = [datetime.now().strftime("%Y-%m-%d %H:%M:%S"), reward, what, round(est), spent, diff,
               " ".join(f"{k}×{v}" for k, v in gens.most_common()),
               round((time.time() - t0) / 60, 1), how, AUTO if self.auto else DRAG]
        self.log.say(f"交了 +{reward} 這張：開始時估 {est:.0f} 體力，實際花 {spent}"
                     + ((f"（估得{'多' if est > spent else '少'}了 {abs(est - spent) / spent:.0%}）"
                         if round(est) != spent else "（剛好）") if spent else "")
                     + f"，做了 {row[7]} 分鐘")
        dirs = [OUT] + ([self.report.dir] if self.report is not None else [])
        for d in dirs:
            try:
                path = os.path.join(d, ORDERS_CSV)
                new = not os.path.exists(path)
                os.makedirs(d, exist_ok=True)
                if not new:
                    upgrade_orders_csv(path)
                with open(path, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
                    w = csv.writer(f)
                    if new:
                        w.writerow(ORDERS_HEAD)
                    w.writerow(row)
            except OSError as ex:
                self.log.line(f"  [記訂單紀錄失敗] {ex}")

    def follow(self, act):
        """自動合成模式：記下正在做哪張單、為它點了幾下。點了遠比估的多還沒做出來
        （生產器生的跟表上寫的不一樣），就先跳過這張，換下一張。回傳 True 代表剛跳過。"""
        o = act.order
        if o is None or not (act.detail.get("generate") or act.detail.get("ready")):
            return False
        sig = P.order_sig(o)
        if self.target is None or self.target[0] != sig:
            self.target = (sig, o.reward)
            self.target_taps = 0
            self.target_spent = 0
            self.target_est = act.detail.get("cost") or 0.0
            self.target_gens = Counter()
            self.target_plan = (self.target_est, time.time(),
                                "、".join(f"{n.name}{n.level}" for n in o.needs))
        if not act.detail.get("generate"):
            return False
        self.target_taps += 1
        limit = max(3 * self.target_est, self.target_est + AUTO_TAPS_EXTRA)
        if self.target_taps <= limit:
            return False
        what = "、".join(f"{n.name}（{n.level}級）" for n in o.needs)
        self.log.say(f"訂單 +{o.reward}（{what}）點了 {self.target_taps - 1} 下還沒做出來"
                     f"（原本估 {self.target_est:.0f} 下），生產器生的可能跟表上不一樣，先跳過這張")
        self.evidence("unknown", note=f"訂單 +{o.reward} 點了 {self.target_taps - 1} 下還沒做出來",
                      force=True)
        self.skip.add(sig)
        self.target, self.target_taps = None, 0
        return True

    def board_check(self, orders):
        """遊戲的「自動提交需求」：湊齊的單遊戲自己交掉，程式沒按「完成」也要知道。

        開著自動合成，訂單要的那幾條鏈，棋盤上的總單位數只會因為生產變多（兩個合一個總數不變）。
        棋盤全部認得之後，總數比上次少了，就是有單被交掉：清掉記住的訂單內容，重掃訂單列，
        掃完比對前後的訂單列少了哪幾張，那幾張就是交掉的（不靠訂單位置，位置會被補上來的單佔走）。
        回傳 True 代表這一輪先不要做別的（要重掃訂單列）。"""
        if self.must_read:
            return False                # 還有變過的格子沒讀：總數還不準
        sigs = Counter(P.order_sig(o) for o in orders) if all(o.needs for o in orders) else None
        if self.pending is not None:
            before, mark = self.pending
            if self.scans <= mark or sigs is None:
                return False            # 還沒掃完、或還有單沒讀到內容
            self.pending = None
            gone = before - sigs
            for sig in gone.elements():
                self.log.say(f"訂單 +{sig[0]} 被遊戲自動交掉了")
                self.submitted(sig[0], rescan=False, sig=sig)
            if not gone:
                self.log.line("  棋盤上訂單要的東西變少了，訂單列卻沒少單（可能是被合到蜘蛛網上）")
            self.ledger, self.bar_before = None, sigs
            return False
        chains = {n.kind.chain for o in orders for n in o.needs if n.kind}
        items = P.items_of(self.pieces)
        now = {c: P._chain_on_board(items, c)[0] for c in chains}
        if self.loss_check(now):
            return True                 # 先重讀，下一輪用讀對的記憶再判斷
        prev, self.ledger = self.ledger, now
        dropped = prev is not None and any(now.get(c, 0) < t for c, t in prev.items())
        # 連點生產器那幾秒內，最後一樣東西做出來就被遊戲交掉了：前後都看不到它，總數也可能沒少。
        # 這次連點本來就該做完那張單，點完卻沒湊齊、那張單也不在畫面上，就重掃確認
        self.learn_rates(dropped)
        expect, self.expect_done = self.expect_done, False
        if expect and not dropped and self.target is not None:
            tgt = next((o for o in orders if P.order_sig(o) == self.target[0]), None)
            gens = [p for p in self.pieces.values() if p.gen and p.kind is not None]
            done = tgt is not None and P.auto_cost(tgt, items, gens, self.uses_left()) == 0
            dropped = not done and (tgt is None or tgt.hidden)
        if not dropped or self.bar_before is None:
            if sigs is not None:
                self.bar_before = sigs
            return False
        self.pending = (self.bar_before, self.scans)
        self.orders_seen.clear()        # 訂單位置會被補上來的單佔走：每張都重讀
        self.hidden, self.scan_tried = {}, set()
        self.partial, self.partial_rescans = set(), 0
        self.scan_due = True
        self.log.line("  訂單要的東西從棋盤上少了，可能是遊戲自動交單：重掃訂單列確認")
        return True

    def give_up_verify(self, c):
        """只是為了確認記憶才重讀（dup_verify / loss_verify）的格子，這次讀不到或不敢點：
        不要留在 must_read（board_check 會一直不看，遊戲自己交了單也不知道，繼續白點），
        把原本記的放回去、標成猜的：總數不會因為少算它而看起來像「少了」（又誤判交單），
        猜的也不會被拿去當「一樣的那一顆」。最差就是跟沒重讀一樣。"""
        if c.rc not in self.dup_verify and c.rc not in self.loss_verify:
            return
        self.must_read.discard(c.rc)
        old = self.verify_old.pop(c.rc, None)
        if old is not None and c.rc not in self.pieces:
            self.pieces[c.rc] = old
            self.guessed.add(c.rc)
            if c.sig is not None:
                self.sigs[c.rc] = c.sig

    def loss_check(self, now):
        """總數對不上（比上次少，或連點完多出來的不等於體力扣掉的）：把那幾條鏈記憶裡的舊棋子
        排進 must_read 重讀，回傳 True（這一輪先不判斷交單、不規劃）。每次對不上只重讀一次。"""
        short = {c for c, t in (self.ledger or {}).items() if now.get(c, 0) < t}
        if self.conserve is not None:
            tot0, made = self.conserve
            unknown = any(self.pieces.get(rc) is not None and self.pieces[rc].kind is None
                          for rc in self.batch_seen)
            # 多了也要查：一格被合走、新生的又剛好落在同一格而且長得像，記憶就會多算，
            # 拿它當下一次的基準，之後讀對了反而像是「少了」，又誤判成遊戲交單
            if not unknown and sum(self.chain_totals(tot0).values()) != sum(tot0.values()) + made:
                short |= set(tot0)
        verified, self.loss_verify = bool(self.loss_verify), set()
        self.conserve = None
        if not short or verified:
            return False
        now_t = time.time()
        sus = [rc for rc, p in self.pieces.items()
               if p.kind is not None and p.kind.chain in short and not p.web and not p.gen
               and rc not in self.batch_seen and now_t - self.unreadable.get(rc, 0) > 120]
        if not sus:
            return False

        def moved(rc):                  # 外觀跟讀名字那時差多少：被換掉的通常差比較多
            c = self.cells.get(rc)
            return W.sig_dist(self.sigs.get(rc), c.sig if c else None)
        sus = set(sorted(sus, key=moved, reverse=True)[:LOSS_READ_MAX])
        self.loss_verify = sus
        self.verify_old.update({rc: self.pieces[rc] for rc in sus})
        self.must_read |= sus
        self.log.line(f"  {'、'.join(sorted(short))} 的總數對不上，先重讀 "
                      f"{'、'.join(map(str, sorted(sus)))} 確認（可能被原地合上去了，也可能是遊戲交了單）")
        return True

    def chain_totals(self, chains):
        """各條鏈棋盤上總共幾個 1 級單位（蜘蛛網底下的不算；玻璃這種算生產器的也算）。"""
        allp = {rc: p for rc, p in self.pieces.items() if p.kind is not None}
        return {c: P._chain_on_board(allp, c)[0] for c in chains}

    def uses_left(self):
        """會用完的生產器還能點幾下：{格子: 次數}。"""
        out = {}
        for rc, p in self.pieces.items():
            if p.gen and p.kind is not None and p.kind.chain in wd.USES:
                out[rc] = max(wd.uses(p.kind.chain) - self.taps_on.get(rc, 0), 1)
        return out

    def learn_rates(self, dropped):
        """連點完、變了的格子都讀過之後：各條鏈的總數多了多少，就是這幾下生出來的。
        中間有單被交掉（總數變少）就不算，免得把交掉的算成沒生出來。"""
        if self.rate_pending is None:
            return
        gen_chain, made, before = self.rate_pending
        self.rate_pending = None
        if dropped:
            return
        now = self.chain_totals(before)
        got = {c: now[c] - t for c, t in before.items()}
        if any(v < 0 for v in got.values()) or sum(got.values()) > made:
            return                          # 對不起來（被合到蜘蛛網上、有東西沒認出來）：不記
        wd.observe_many(gen_chain, made, got)
        self.log.line(f"  產率：{gen_chain} 生產器 {made} 下 → "
                      + "、".join(f"{c} {v} 個" for c, v in got.items()))

    def reread(self, pre, img, skip):
        """自動合成模式：動作之後有變的格子，點來重新讀名字。"""
        if not self.auto or not self.fresh or img is None:
            return set()
        changed = self.changed_cells(pre, img, skip)
        now_empty = self.empty_set(img)
        for c in changed:
            self.forget(c)
            if c not in now_empty:
                self.must_read.add(c)
        return changed

    def check_auto_merging(self):
        """選了自動合成模式，遊戲卻沒開：生出來的東西旁邊有一樣的，一直沒被合掉。
        回傳要停下來的原因；要先重讀格子回傳 VERIFY（主迴圈這一輪什麼都不做，重看畫面）；
        沒事回傳 None。剛變過的格子都讀到名字了才判斷。"""
        if not self.fresh_cells or (self.fresh_cells | self.dup_verify) & self.must_read:
            return None
        twin, partners = None, set()
        for rc in self.fresh_cells:
            p = self.pieces.get(rc)
            if p is None or p.web or p.gen or rc in self.guessed or p.kind is None \
                    or p.kind.kind not in ("item", "use") or p.kind.is_max:
                continue
            for q in self.pieces.values():
                if q.rc != rc and q.key == p.key and not q.web and not q.gen \
                        and q.rc not in self.guessed:
                    twin = p
                    partners.add(q.rc)
        # 「一樣的那一顆」是以前讀的：遊戲可能早就把它原地合上去了，外觀又差不多看不出來
        # （她 12/21：(4,6) 的魚餅 3 級被合成烤魚丸 5 級，外觀距離 2.89 < 3.0，程式還記成魚餅，
        # 新生的魚餅就被當成「沒被合掉」，正常在合卻停下來叫她去開自動合成）。先點來重讀再算
        verify = partners - self.dup_verify - self.fresh_cells
        if twin is not None and verify:
            self.must_read |= verify            # 下一輪 sync 會忘掉記的、點來讀名字
            self.dup_verify |= verify
            self.verify_old.update({rc: self.pieces[rc] for rc in verify if rc in self.pieces})
            self.log.line(f"  生出來的 {twin.name}（{twin.level}級）好像有一樣的在 "
                          f"{'、'.join(map(str, sorted(verify)))}，先點來重讀確認")
            return VERIFY
        self.fresh_cells = set()
        self.dup_verify = set()
        if twin is None:
            self.dup_rounds = 0
            return None
        self.dup_rounds += 1
        self.log.say(f"生出來的 {twin.name}（{twin.level}級）旁邊有一樣的，卻沒有被自動合掉"
                     f"（連續第 {self.dup_rounds} 次）")
        if self.dup_rounds >= AUTO_DUP_STOP:
            return ("選了「遊戲開了自動合成」，可是一樣的東西一直沒有被合起來。"
                    "請確認工坊左下角齒輪裡的「自動合成棋子」有打開，或改選「手動」")
        return None

    def check_self_merge(self):
        """手動合成，遊戲的自動合成卻開著：沒去動它的棋子自己升級了。回傳要停下來的原因或 None。"""
        for rc, old in list(self.self_merge.items()):
            if rc in self.must_read:
                continue                    # 還沒重讀到
            del self.self_merge[rc]
            p = self.pieces.get(rc)
            if p is None or p.kind is None or rc in self.guessed \
                    or p.kind.chain != old.kind.chain or p.kind.level <= old.kind.level:
                continue
            self.self_merged += 1
            self.log.say(f"沒有拖它，{old.name}（{old.level}級）卻自己變成 {p.name}（{p.level}級）"
                         f"（第 {self.self_merged} 次）")
        if self.self_merged >= SELF_MERGE_STOP:
            return ("選了「手動」合成，遊戲卻自己在合。請到工坊左下角齒輪把「自動合成棋子」"
                    "關掉，或改選「自動」")
        return None

    def wait_still(self):
        """自動合成：生出來的東西會自己一路合上去，等棋盤連續兩次看起來一樣再繼續。"""
        prev, end = None, time.time() + AUTO_SETTLE
        while True:
            now = [(c.kind, c.sig) for c in W.read_cells(grab(self.win), self.grid)]
            if prev is not None and all(
                    a[0] == b[0] and ((a[1] is None and b[1] is None)
                                      or W.sig_dist(a[1], b[1]) < SIG_SAME)
                    for a, b in zip(prev, now)):
                return
            if time.time() >= end:
                return
            prev = now
            time.sleep(AUTO_STEP)

    def changed_cells(self, pre, img, skip):
        """跟生產前比，哪些格子變了（生產器自己那格不算：選取框會讓它看起來不一樣）。"""
        out = set()
        for c in W.read_cells(img, self.grid):
            a = pre.get(c.rc)
            if c.rc == skip or a is None:
                continue
            if a.kind != c.kind or (c.kind in ("piece", "web")
                                    and W.sig_dist(a.sig, c.sig) >= SIG_SAME):
                out.add(c.rc)
        return out

    def confirm(self, rc):
        """會花東西的點擊（生產、用掉）之前：選取它，讀下方名字，跟以為的一樣才繼續。

        外觀快取可能認錯，點錯生產器或把要留的瓶子用掉都很可惜。
        名字不一樣就改成讀到的名字，這次不點，下一輪重新決定。
        """
        p = self.pieces.get(rc)
        if self.selected != rc:
            if not self.tap_safe(rc):
                return False                # 不確定它是不是已經選著，點下去可能就用掉了
            if not self.tap_cell(rc, "先選取"):
                return False
            time.sleep(SETTLE_TAP)
        info = self.last_info = self.info_now(rc)
        if info.name:
            self.nosel.pop(rc, None)            # 讀到了：以前沒反應的次數不算數
        else:
            self.selected, self.sel_known = None, False
            self.nosel[rc] = self.nosel.get(rc, 0) + 1
            cell = self.cells.get(rc)
            if self.nosel[rc] >= NOSEL_BLANK and cell is not None and cell.kind == "piece":
                self.blank[rc] = cell.sig
                self.blank_at[rc] = time.time()
                self.log.say(f"{rc} 點了 {self.nosel[rc]} 次都讀不到名字，"
                             f"應該是空格上的污漬，之後不再點它")
        if p and info.name and wd.norm(info.name) == wd.norm(p.name) and info.level == p.level:
            self.selected, self.sel_known = rc, True
            self.guessed.discard(rc)
            self.expect.pop(rc, None)
            return True
        if p and self.learn(rc, info):
            self.selected, self.sel_known = rc, True
            self.guessed.discard(rc)
            return True
        self.log.say(f"{rc} 原本以為是 {p.name if p else '?'}，"
                     f"下面寫的是 {info.name}（等級{info.level}），這次先不點")
        if info.name and self.sigs.get(rc) is not None:
            # 把這個外觀記成讀到的名字：之後長得最像的就是它，不會再猜成原本那個
            self.cache.append((self.sigs[rc], info.name, info.level))
        if info.name:
            self.pieces[rc] = P.Piece(rc, info.name, info.level, web=bool(p and p.web),
                                      gen=bool(p and p.gen) or self._is_gen(info.name, info.level))
            self.guessed.discard(rc)
            self.selected, self.sel_known = rc, True
        else:
            self.forget(rc)
        return False

    def _cell_after(self, rc):
        img, _ = self.look()
        return img, {c.rc: c for c in W.read_cells(img, self.grid)}[rc]

    def became(self, b, pa, pb):
        """拖完之後，下面資訊列寫的是不是「升一級」的名字（合成後遊戲會選著目標那格）。"""
        self.just_tapped = None                     # 這次沒點，選取框不在這格也不算點錯
        info = self.info_now(b)
        if not info.name or pa is None:
            return False
        up = merged(pa, pb)
        if up:
            k = wd.lookup(info.name, info.level)
            want = wd.lookup(*up)
            return k is not None and want is not None and (k.chain, k.level) == (want.chain, want.level)
        return pa.kind is None and pb is not None and pa.key == pb.key \
            and info.level == (pa.level or 0) + 1

    def merge(self, a, b, why):
        # 只靠外觀猜的先點一下讀名字。她的錄影裡家園幣「大量」「一疊」、各級體力瓶長得很像，
        # 猜錯就變成兩個不一樣的東西互換位置，連續幾次就停機了
        for rc in (a, b):
            if rc in self.guessed and not self.confirm(rc):
                return None                         # 認錯了，已經改成讀到的名字，重新規劃
        pa, pb = self.pieces.get(a), self.pieces.get(b)
        if not self.drag_to(self.grid.center(*a), self.grid.center(*b), why,
                            slow=self.drag_fails > 0):
            return None
        self.selected = b
        time.sleep(SETTLE_DRAG)
        img, cell = self._cell_after(a)
        if cell.kind != "empty":                    # 動畫慢的話再等一下
            time.sleep(0.6)
            img, cell = self._cell_after(a)
        done = cell.kind == "empty"
        if not done and self.became(b, pa, pb):
            # 原格看起來「還有東西」，可是目標那格已經升級了：合成功了，看到的是空格的底圖。
            # 她 12/16 兩次都因為這樣被當成拖曳失敗停機（9 次「失敗」其實全部合成了）
            self.log.line(f"  {a} 看起來還有東西，但 {b} 已經升級：合成功了，{a} 是空格的底圖")
            done = True
            self.blank[a] = cell.sig
            self.blank_at[a] = time.time()
        bad = [s for s in (self.sigs.get(a), self.sigs.get(b)) if s is not None]
        for rc in (a, b):                           # 兩格都變了
            self.forget(rc)
        if done:
            # 合成結果是確定的：同一條鏈升一級。直接記下來，不要下一輪又用外觀猜
            up = merged(pa, pb)
            if up:
                bc = {c.rc: c for c in W.read_cells(img, self.grid)}.get(b)
                self.pieces[b] = P.Piece(b, up[0], up[1], web=bool(bc and bc.kind == "web"),
                                         gen=self._is_gen(*up))
                self.expect[b] = wd.lookup(*up)
                if self.expect[b] and self.expect[b].kind == "gen" and self.expect[b].chain in wd.USES:
                    self.built.add(b)               # 自己合出一台會用完的生產器
                    self.taps_on[b] = 0
                if bc is not None and bc.sig is not None:
                    self.sigs[b] = bc.sig
            elif pa and pb and pa.kind is None and pa.key == pb.key:
                self.expect_up[b] = (pa.name, pa.level)
            self.drag_fails = 0
            self.dry = 0
            self.noeffect = 0
            self.stats["合成"] += 1
            return None
        # 沒合成：可能根本沒拖動，或兩個其實不是同一種、交換了位置。
        # 不管哪種，先把這兩格的外觀從快取拿掉，避免一直認錯一直拖。
        self.drag_fails += 1
        if pa and pb and pa.kind is None and pa.name:
            self.nomerge.add((wd.norm(pa.name), pa.level))   # 表上沒有的：不再試這一種
        self.cache = [e for e in self.cache if not any(e[0] is s for s in bad)]
        self.evidence("drag_fail", img, [], note=f"{why}：{a} 拖到 {b}，{a} 還不是空的")
        if self.drag_fails >= DRAG_FAILS_STOP:
            return "拖曳合成連續失敗，請看一下遊戲畫面"
        self.log.say("這次沒合成，下次改慢慢拖")
        return None

    def store(self, rc):
        u, v = W.WAREHOUSE_AT
        target = self.grid.at(u, v - 0.45)          # 倉庫圖示在字的上面
        if not self.drag_to(self.grid.center(*rc), target, "放進倉庫", allow_store=True):
            return None
        time.sleep(SETTLE_DRAG)
        _, cell = self._cell_after(rc)
        self.pieces.pop(rc, None)
        if cell.kind == "empty":
            self.stats["放倉庫"] += 1
        else:
            self.warehouse_full = True
            self.log.say("倉庫放不進去，當作滿了")
        return None

    def generate(self, rc, n=1):
        """點生產器出東西。沒選取的要先點一下選取（不花體力），再點才會生產。

        n > 1（自動合成模式、已經算好要點幾下）：連點 n 下，中間不讀格子，點完再一起看結果。
        每下之前都確認生產器還是選取著（被彈窗蓋住、選取跑掉就停），點的次數也不超過體力。
        """
        if not self.confirm(rc):
            return None
        img, _ = self.look()                        # 確認選取花了點時間，用新畫面再數一次空格
        if not self.fresh:
            return None
        was_empty = self.empty_set(img)
        before = len(was_empty)
        pre = {c.rc: c for c in W.read_cells(img, self.grid)}
        if before < P.MIN_FREE:
            self.log.line(f"  只剩 {before} 格空，先不生產")
            return None
        gen = self.pieces.get(rc)
        e0 = self.energy
        # 學產率只學「這一級已經會出所有產物」的生產器：4 級魚桶還不出魚皮，記成 0 會把 5 級的拉低
        prods = wd.PRODUCES.get(gen.kind.chain, []) if gen is not None and gen.kind is not None else []
        outs = [c for c, _ in prods] if prods and all(gen.kind.level >= lv for _, lv in prods) else []
        totals0 = self.chain_totals(outs)
        every = [c for c, _ in prods]           # 守恆要看全部產物（這一級還沒開的那條，總數就不會變）
        every0 = self.chain_totals(every)
        if not self.tap_cell(rc, "生產" if n == 1 else f"生產 1/{n}"):
            return None
        done = 1
        while done < n and running:
            time.sleep(self.batch_gap)
            try:
                still = W.is_selected(grab(self.win), self.grid, rc)
            except Exception:               # noqa: BLE001 — 截不到圖：先停，交給主迴圈
                still = False
            if not still:
                self.log.line(f"  生產器沒有選取著了（可能跳了視窗），點了 {done} 下先停")
                break
            if not self.tap(*self.grid.center(*rc), f"生產 {done + 1}/{n}"):
                break
            self.selected, self.sel_known = rc, True
            done += 1
        time.sleep(SETTLE_DRAG)
        if self.auto:
            self.wait_still()
        img, items = self.look()
        if W.find_text(items, "棋盤已滿"):
            self.log.say("遊戲說棋盤已滿")
            return self.progress(False, "生產")
        now_empty = self.empty_set(img) if self.fresh else set()
        # 會用完的生產器點最後一下：東西生出來、它自己消失，空格數不變，但這是成功
        gone = rc in now_empty and bool(was_empty - now_empty)
        # 自動合成：生出來的東西可能馬上合進原本的那一個，空格數不變，但有格子變了
        changed = self.changed_cells(pre, img, rc) if self.auto and self.fresh else set()
        e1 = W.read_energy(items, self.grid) if self.fresh else None
        # 體力有扣就是有生：最後一下剛好湊齊、遊戲馬上交掉，棋盤可能跟點之前一模一樣
        paid = e0 is not None and e1 is not None and 0 < e0 - e1 <= done
        if self.fresh and (len(now_empty) < before or gone or changed or paid):
            made = e0 - e1 if e0 is not None and e1 is not None and 0 < e0 - e1 <= done else done
            if done > 1:
                # 她 12/20：隔 0.6 秒連點 10 下，體力只扣 7（畫面上 155→148→141），有 3 下遊戲沒收到
                lost = done - made
                old = self.batch_gap
                self.batch_gap = min(old + 0.15, BATCH_GAP_MAX) if lost else \
                    max(old - 0.05, BATCH_GAP_MIN)
                self.log.line(f"  連點 {done} 下，體力扣了 {made}"
                              + (f"（{lost} 下遊戲沒收到，間隔 {old:.2f} → {self.batch_gap:.2f} 秒）"
                                 if lost else ""))
                self.target_taps += made - 1        # follow() 已經算了第一下
            self.target_spent += made
            if gen is not None:
                self.target_gens[gen.name] += made
                if self.book_sig in self.book:
                    self.book[self.book_sig][3] += made
                    self.book[self.book_sig][4][gen.name] += made
            if self.auto and outs and made:
                self.rate_pending = (gen.kind.chain, made, totals0)
            if e1 is not None:
                self.energy = e1
            self.stats["生產"] += made
            self.noeffect = 0
            new = was_empty - now_empty
            if self.auto:
                for c in changed:
                    self.forget(c)
                    if c not in now_empty:
                        self.must_read.add(c)
                self.fresh_cells = changed - now_empty
                self.dup_verify = set()     # 重讀過的只算這一批，下一批要重新確認
                self.batch_seen = changed - now_empty
                self.loss_verify = set()
                self.verify_old = {}
                # 體力扣了幾下是算得出來的才比（體力讀不到就不知道該多幾個）
                self.conserve = (every0, made) if paid and every else None
            elif paid and not new and not gone:
                # 體力扣了，卻沒有多出一格東西：遊戲可能自己把它合進別的棋子了。
                # 只看以前讀過名字的那幾格，下一輪重讀，真的升級了才算（見 check_self_merge）
                for c in self.changed_cells(pre, img, rc):
                    p = self.pieces.get(c)
                    if p is not None and p.kind is not None and not p.web \
                            and c not in self.guessed and c not in now_empty:
                        self.self_merge[c] = p
                        self.forget(c)
                        self.must_read.add(c)
            # 自動合成合過的不記：落在新格子上的可能已經是合過的高級品，會把產量記多
            # （自動合成模式改用「總數不變」學產率，見 board_check）
            if len(new) == 1 and done == 1 and gen is not None and gen.kind is not None \
                    and not self.auto:
                self.born[new.pop()] = gen.kind.chain
            if gen is not None and gen.kind is not None and gen.kind.chain in wd.USES:
                self.taps_on[rc] = self.taps_on.get(rc, 0) + made
                if gone:
                    self.used_up(rc, gen)
            # 自動合成模式：生出來的東西被合掉（空格沒變少）就算有合成
            merged = self.auto and len(now_empty) >= before and not gone
            self.merge_ok = self.merge_ok or merged
            self.dry = 0 if merged else self.dry + 1
            if self.dry >= DRY_STOP:
                return f"連續生產 {self.dry} 次，生出來的東西都沒辦法合成，體力可能在白花，先停下來"
            return None
        # 體力視窗長什麼樣子還沒看過，只認得有「體力」字樣的。
        # 畫面最上面的體力是圖示不是字，所以棋盤被蓋住又讀到「體力」幾乎就是它。
        # 其他彈窗（沒關掉的圖鑑之類）交給主迴圈處理，不能當成體力用完。
        # 下方資訊列的說明文字可能也有「體力」（例如體力瓶），不算
        info_y = self.grid.at(0, W.INFO_BAR[1])[1]
        texts = [t for t, x, y, *_ in items if y < info_y]
        if any(w in t for t in texts for w in ENERGY_WORDS) or \
                (not self.fresh and W.read_popup(items, self.grid) is None
                 and any("體力" in t or "体力" in t for t in texts)):
            return self.energy_popup(img, items)
        if not self.fresh:
            self.evidence("unknown", img, items, note="點生產器後畫面被蓋住，不是體力視窗")
            return None
        return self.progress(False, "生產")

    def energy_popup(self, img, items):
        """點生產器沒出東西、跳了視窗：有免費的就領，沒有就算體力用完。

        還沒看過這個視窗長什麼樣子（她沒錄到），所以只點寫著「免費」的地方，
        其他什麼都不點（尤其是鑽石），截圖留著之後對照。
        """
        self.evidence("energy", img, items, note="點生產器跳出體力視窗", force=True)
        info_y = self.grid.at(0, W.INFO_BAR[1])[1]     # 下方資訊列的說明文字不算
        free = W.find_text([it for it in items if it[2] < info_y], *FREE_WORDS)
        if free and forbidden(self.grid, *free):
            self.log.say(f"「免費」字樣在{forbidden(self.grid, *free)}，不敢點")
            free = None
        if free:
            if not self.tap(*free, "免費領體力"):
                return None                 # 這次點不下去，下一輪再看
            time.sleep(1.2)
            self.log.say("領了免費體力")
            self.energy = None
            self.free_tried = False
            return None
        self.energy = 0
        return "體力用完"


def wait_full(log, energy):
    """體力用完：通知，等到回滿再通知一次，然後收工（她說回滿要等她叫才繼續）。"""
    need = max(ENERGY_CAP - (energy or 0), 0) * ENERGY_MINUTES * 60
    full_at = datetime.now() + timedelta(seconds=need)
    msg = f"體力用完了，大約 {full_at:%m/%d %H:%M} 回滿 {ENERGY_CAP}"
    notify("工坊體力用完", msg, kind="energy")
    log.say(msg + "，到時候會再通知一次（按 Ctrl+C 可以直接結束）")
    end = time.time() + need
    while running and time.time() < end:
        if os.path.exists(STOP_FILE):
            return
        time.sleep(5)
    if running:
        notify("工坊體力回滿了", f"體力應該回到 {ENERGY_CAP} 了，要繼續的話再開一次",
               kind="energy")
        log.say("體力回滿了，已通知")


# ---------------------------------------------------------------- 只看不點
KIND_MARK = {"empty": "·", "wood": "#", "web": "w", "piece": "o"}


def look_only(win, log, report):
    """開工前自檢，什麼都不點：權限、視窗、螢幕、棋盤位置、讀字、通知。

    結果印在畫面上；標註圖 look.png、原圖 look_raw.png、全部數值 look.json，
    也放進回報資料夾（--look 一定會打包 zip，方便 AirDrop 過來對照）。
    """
    import preflight
    rows, bad, data = [], [], {}

    def add(ok, name, value):
        mark = {True: "PASS", False: "FAIL", None: "    "}[ok]
        rows.append(f"{mark}  {name}：{value}")
        data[name] = {"ok": ok, "value": value}
        if ok is False:
            bad.append(name)

    sr, msg = preflight.check_screen_recording()
    add(sr, "螢幕錄影權限（看畫面要用）", msg or ("有" if sr else "沒有"))
    ax, _ = preflight.check_accessibility()
    add(ax, "輔助使用權限（點擊要用）", "有" if ax else "沒有")
    add(None, "遊戲視窗", f"[{win['owner']}] {win['title'] or '(無標題)'}  "
                         f"{win['w']}×{win['h']} 點，左上 ({win['x']},{win['y']})")
    sc = screens()
    add(None, "螢幕可用範圍（扣掉選單列和 Dock）", "；".join(
        f"({x:.0f},{y:.0f}) {w:.0f}×{h:.0f} 點 ×{k:g}" for x, y, w, h, k in sc) or "讀不到")
    img = grab(win)
    scale = img_scale(win, img)
    add(None, "截圖", f"{img.shape[1]}×{img.shape[0]} 像素（每點 {scale:.2f} 像素）")
    cx0, cy0, cx1, cy1 = W.content_rect(img)
    add(None, "遊戲畫面寬 ÷ 高", f"{(cx1 - cx0) / max(cy1 - cy0, 1):.3f}（手機錄影是 0.563）")
    items = ocr(img)
    g = W.find_grid(img, items)
    ann = img
    if g is None:
        add(False, "找到棋盤", "沒有（遊戲要停在家園工坊，整個棋盤和上面的訂單都要看得到）")
    else:
        items = W.with_crop_ocr(img, items, g, ocr)
        add(True, "找到棋盤", f"左上 ({g.x0:.0f},{g.y0:.0f})，格子 {g.cw:.1f}×{g.ch:.1f} 像素")
        add(g.cw >= MIN_CELL_PX, f"格子夠大（至少 {MIN_CELL_PX} 像素，太小字會讀錯，請把視窗拉大）",
            f"{g.cw:.0f} 像素")
        for c in W.check_geometry(img, items, g):
            add(c.ok, "位置自檢：" + c.name, f"{c.value}（應該是 {c.want}）")
        # 會點到的範圍（訂單列到倉庫鈕）四個角都要在螢幕可用範圍內
        xa, ya, xb, yb = g.box(-0.6, -2.3, 7.6, W.WAREHOUSE_AT[1])
        corners = [(win["x"] + x / scale, win["y"] + y / scale)
                   for x in (xa, xb) for y in (ya, yb)]
        off = [p for p in corners if not on_screen(*p, margin=0.3 * g.cw / scale)]
        add(not off, "會點到的範圍都在螢幕上（沒被 Dock 或螢幕邊緣切到）",
            "是" if not off else f"有 {len(off)} 個角在外面")
        blk = covered_by(win, *g.center(4, 3), scale)
        add(not blk, "棋盤沒被別的視窗蓋住", blk[0] if blk else "沒有")
        rows += ["", describe(img, items, g)]
        ann = annotate(img, items, g)
    res = notify("工坊自檢", "收到這則通知，代表通知設定正常", kind="test")
    add(None if res is None else res is True, "手機通知（ntfy）",
        "沒開，只有 Mac 通知（在介面的「通知」分頁設定）" if res is None else
        "送出了，手機應該會收到" if res is True else f"送不出去：{res}")
    verdict = "可以開始" if not bad else "先不要開始，這幾項沒過：" + "、".join(bad)
    rows += ["", verdict]
    text = "\n".join(rows)
    log.say(text)
    cv2.imwrite(os.path.join(OUT, "look_raw.png"), img)
    cv2.imwrite(os.path.join(OUT, "look.png"), ann)
    with open(os.path.join(OUT, "look.json"), "w", encoding="utf-8") as f:
        json.dump({"結論": verdict, "檢查": data, "視窗": win, "螢幕": sc,
                   "棋盤": g and {"x0": g.x0, "y0": g.y0, "cw": g.cw, "ch": g.ch},
                   "讀到的字": [list(it) for it in items]},
                  f, ensure_ascii=False, indent=2, default=str)
    report.add("look", img, items, note=text, force=True, extra_images={"標註": ann})
    return 0 if not bad else 1


def describe(img, items, g):
    cells = W.read_cells(img, g)
    info = W.read_info(items, g)
    out = [f"棋盤：左上 ({g.x0:.0f},{g.y0:.0f})，格子 {g.cw:.1f}×{g.ch:.1f} 像素",
           f"體力：{W.read_energy(items, g)}　獎勵區有東西：{W.reward_badge(img, g)}",
           f"選取中：{info.name or '（沒有）'}" + (f"（等級{info.level}）" if info.level else "")]
    for o in W.read_orders(img, items, g):
        out.append(f"訂單 +{o.reward}{'（可以交）' if o.done_at else ''}")
    by = {c.rc: c for c in cells}
    for r in range(W.ROWS):
        row = ""
        for c in range(W.COLS):
            cell = by[(r, c)]
            row += ("⚡" if cell.gen else KIND_MARK[cell.kind]) + ("*" if cell.sel else " ")
        out.append("  " + row)
    out.append("（· 空格  # 木板  w 蜘蛛網  o 棋子  ⚡ 生產器  * 選取中）")
    return "\n".join(out)


def annotate(img, items, g):
    """標註圖：格子分類、訂單托盤、絕對不點的地方（紅框）、倉庫（綠圈）。"""
    out = img.copy()
    colors = {"empty": (200, 200, 200), "wood": (40, 80, 140), "web": (255, 255, 255),
              "piece": (0, 200, 0)}
    for cell in W.read_cells(img, g):
        xa, ya, xb, yb = g.rect(cell.r, cell.c, inset=0.06)
        cv2.rectangle(out, (xa, ya), (xb, yb), colors[cell.kind], 2)
        if cell.gen:
            cv2.circle(out, ((xa + xb) // 2, (ya + yb) // 2), 6, (0, 220, 255), -1)
    cv2.rectangle(out, g.at(0, 0), (int(g.x0 + W.COLS * g.cw), int(g.y0 + W.ROWS * g.ch)),
                  (0, 255, 255), 2)
    for o in W.read_orders(img, items, g):
        if not o.slots:                     # 托盤被視窗邊緣切掉的訂單不點，也不畫
            continue
        a, b = o.tray
        y = o.slots[0][1]
        cv2.rectangle(out, (a, y - int(0.4 * g.cw)), (b, y + int(0.4 * g.cw)), (255, 0, 255), 2)
        for sx, sy in o.slots:
            cv2.circle(out, (sx, sy), 4, (255, 0, 255), -1)
    red = (0, 0, 255)
    xa, ya, xb, yb = g.box(*W.DELETE_BTN)
    cv2.rectangle(out, (xa, ya), (xb, yb), red, 3)
    hu, hv = W.HOME_AT
    cv2.rectangle(out, g.at(hu - 1.0, hv - 1.0), g.at(hu + 1.0, hv + 1.0), red, 3)
    cv2.rectangle(out, g.at(-0.6, -3.6), g.at(7.6, -2.3), red, 3)
    wu, wv = W.WAREHOUSE_AT
    cv2.circle(out, g.at(wu, wv - 0.45), int(0.35 * g.cw), (0, 200, 0), 3)
    return out


NORMAL_ENDS = ("體力用完", "按了 q", "看到 STOP 檔", "乾跑看完一輪", "正常結束")


def main(argv=None):
    ap = argparse.ArgumentParser(description="家園工坊自動合成")
    ap.add_argument("--app", default=",".join(APP_HINTS))
    ap.add_argument("--look", action="store_true", help="什麼都不點，開工前自檢、存標註圖")
    ap.add_argument("--dry-run", action="store_true",
                    help="點棋子認名字、點訂單看內容，說它想做什麼，但不合成、不生產、不交單")
    ap.add_argument("--no-generate", action="store_true", help="不點生產器（不花體力）")
    ap.add_argument("--drag", action="store_true",
                    help="手動合成：遊戲的「自動合成棋子」關掉，程式自己拖曳合成")
    ap.add_argument("--max-actions", type=int, default=0, help="做幾個動作就停（0 = 不限）")
    ap.add_argument("--auto-merge", action="store_true",
                    help="（現在是預設，留著給舊的捷徑用）只點生產器讓遊戲自己合，不拖曳")
    args = ap.parse_args(argv)

    signal.signal(signal.SIGINT, on_sigint)
    os.makedirs(OUT, exist_ok=True)
    wd.ALIASES.update(load_names())         # 之前跑的時候學到的台版名字
    wd.OBSERVED.clear()
    wd.OBSERVED.update(load_json(RATES_FILE))   # 之前記下的「每種生產器實際生出什麼」
    if os.path.exists(STOP_FILE):
        os.remove(STOP_FILE)
    logpath = os.path.join(OUT, "run.log")
    log_from = os.path.getsize(logpath) if os.path.exists(logpath) else 0
    log = RunLog(OUT)
    report = R.Report(OUT, log.logpath, clock=time.time, log_from=log_from)
    log.line(f"工坊模式 參數: {vars(args)}")
    win = pick_window(args.app)
    if not win:
        log.say("找不到遊戲視窗。請確認遊戲開著、停在家園工坊的棋盤。")
        log.line("畫面上夠大的視窗：" + "、".join(
            f"[{w['owner']}] {w['w']}x{w['h']}" for w in find_windows(min_size=300)))
        log.finish({}, "找不到遊戲視窗")
        pack(report, "找不到遊戲視窗", {}, always=True)
        return 1
    log.line(f"遊戲視窗：[{win['owner']}] {win['title']}  {win['w']}x{win['h']} "
             f"@({win['x']},{win['y']})  wid={win['wid']}")
    if args.look:
        try:
            rc = look_only(win, log, report)
        except Exception as ex:             # noqa: BLE001
            log.exception("自檢", ex)
            rc = 1
        log.finish({}, "只看不點")
        pack(report, "只看不點", {}, always=True)
        return rc

    kb = Keys()
    keep_awake()
    bot = Bot(win, log, can_generate=not args.no_generate, report=report, auto=not args.drag)
    if bot.auto:
        log.say("家園工坊（遊戲開了自動合成）：一次做一張單，只點生產器、讓遊戲自己合，"
                "湊齊了等遊戲交單；體力用完會通知")
    else:
        log.say("家園工坊（手動合成）：交單 → 解鎖 → 拖曳合成訂單要的 → 生產，體力用完會通知")
        log.say("工坊左下角齒輪裡的「自動合成棋子」「自動提交需求」要關掉")
    log.say("不刪除、不賣、不花鑽石；要丟東西或卡住會停下來叫你")
    if kb.ok:
        log.say("按 空白鍵 暫停／繼續，按 q 結束")
    if args.dry_run:
        log.say("** 乾跑：會點棋子和訂單來認東西，但不合成、不生產、不交單 **")
    cfg = alerts.load()
    if not (cfg["phone"] and cfg["topic"]):
        log.say("（沒開手機通知，只會跳 Mac 通知；在介面的「通知」分頁設定）")

    paused = file_paused = False
    reason = "正常結束"
    unknown_since = None
    idle_since, last_why = None, None
    actions = popup_tries = gift_tries = energy_tries = free_tries = 0
    busy_said = False
    try:
        while running:
            if os.path.exists(STOP_FILE):
                reason = "看到 STOP 檔"
                break
            want = os.path.exists(PAUSE_FILE)
            if want != file_paused:
                file_paused = paused = want
                log.say("⏸  已暫停" if paused else "▶️  繼續")
            k = kb.get()
            if k == "q":
                reason = "按了 q"
                break
            if k in (" ", "p"):
                paused = not paused
                log.say("⏸  已暫停，按空白鍵繼續" if paused else "▶️  繼續")
            if paused:
                time.sleep(0.1)
                continue
            if bot.user_busy():
                if not busy_said:
                    log.line("有人在用滑鼠或鍵盤，等停手再繼續")
                    busy_said = True
                    bot.guessed.update(bot.pieces)  # 她可能自己動了棋子：之後要用到的先重新確認
                    bot.ledger = bot.conserve = None
                time.sleep(0.5)
                continue
            busy_said = False

            img, items = bot.look()
            lid = bot.layout_id
            # 跟城戰一樣只看畫面中間：最上面的跑馬燈、最下面的聊天室有人講
            # 「重啟遊戲」不能讓工坊停掉（帳號被擠掉的提示是畫面正中央的彈窗）
            ih = img.shape[0]
            if any(h in t for t, x, y, *_ in items if 0.12 * ih < y < 0.84 * ih
                   for h in HALT_WORDS):
                notify("工坊停下來了", "帳號好像在別的地方登入了")
                reason = "帳號在別處登入，不搶"
                break
            if bot.grid is not None and W.find_text(items, *GIFT_WORDS):
                # 領完免費體力（或其他獎勵）會停在「恭喜獲得」，點空白的地方才會關
                if gift_tries >= 4:
                    notify("工坊停下來了", "「恭喜獲得」的畫面關不掉，請手動點一下")
                    reason = "「恭喜獲得」關不掉"
                    break
                sent = bot.sent
                bot.tap(*bot.grid.at(*GIFT_TAP), "關掉「恭喜獲得」")
                gift_tries += bot.sent > sent
                time.sleep(SETTLE_POPUP)
                continue
            gift_tries = 0
            if bot.grid is not None and W.find_text(
                    [it for it in items if it[2] < bot.grid.y0], *ENERGY_TITLE):
                # 領完免費體力、關掉「恭喜獲得」之後，「購買體力」視窗還開著（她 12/11 那次）。
                # 還有免費的就領；沒有就按 ✕，絕不點鑽石或付費禮包
                if energy_tries >= 3:
                    notify("工坊停下來了", "「購買體力」視窗關不掉，請手動按右上角 ✕")
                    reason = "「購買體力」視窗關不掉"
                    break
                if W.find_text([it for it in items if it[2] < bot.grid.at(0, W.INFO_BAR[1])[1]],
                               *FREE_WORDS) and free_tries < FREE_TRIES:
                    # 以前這條路不計次：「免費」在不能點的地方、或點了視窗還在，就每兩秒存一張圖
                    # 永遠轉下去。領幾次之後還在就改按 ✕
                    free_tries += 1
                    bot.energy_popup(img, items)
                else:
                    sent = bot.sent
                    bot.tap(*bot.grid.at(*ENERGY_CLOSE), "關掉「購買體力」視窗")
                    energy_tries += bot.sent > sent
                time.sleep(SETTLE_POPUP)
                continue
            energy_tries = free_tries = 0
            pop = W.read_popup(items, bot.grid) if bot.grid else None
            if pop is not None:
                if popup_tries >= 4:            # ✕ 的位置在這台 Mac 上可能不一樣
                    notify("工坊停下來了", f"{pop.title or '彈窗'}關不掉，請手動關一下")
                    reason = "彈窗關不掉"
                    break
                if popup_tries >= 1:
                    bot.evidence("noeffect", img, items, note=f"按了 ✕ 但{pop.title or '彈窗'}還在")
                sent = bot.sent
                bot.close_popup(pop)
                popup_tries += bot.sent > sent  # 只算真的點下去的（被蓋住沒點到的不算）
                continue
            popup_tries = 0
            if not bot.fresh:
                unknown_since = unknown_since or time.time()
                if not bot.geom_bad:
                    bot.noboard += 1
                    if bot.noboard >= NOBOARD_SHOT:
                        bot.evidence("no_board", img, items,
                                     note=f"連續 {bot.noboard} 張找不到棋盤")
                if time.time() - unknown_since > UNKNOWN_STOP:
                    if bot.geom_bad and bot.small:
                        notify("工坊停下來了", "遊戲視窗太小、字讀不清楚，請把視窗拉大再開")
                        reason = "遊戲視窗太小，請拉大再開"
                    elif bot.geom_bad:
                        notify("工坊停下來了", "棋盤位置自檢一直沒過，請把紀錄資料夾裡最新的 zip 傳給開發者")
                        reason = "棋盤位置自檢一直沒過"
                    else:
                        notify("工坊停下來了", "看不到工坊棋盤，請切回家園工坊")
                        reason = "看不到工坊棋盤"
                    break
                time.sleep(1)
                continue
            unknown_since = None
            e = W.read_energy(items, bot.grid)
            if e is not None:
                bot.energy = e

            todo = bot.sync(img)
            if todo and bot.identify(todo):
                continue
            bot.settle_born()
            if bot.scan_retry_at is not None and time.time() >= bot.scan_retry_at \
                    and not (bot.auto and bot.target):     # 正在做一張單：做完再重滑，不要中途打斷
                bot.scan_retry_at, bot.scan_due = None, True
            if bot.scan_due:
                bot.scan_orders()
                continue                        # 滑過訂單列：重新看畫面
            orders = bot.probe_orders(img, items)
            if orders is None or bot.layout_id != lid:
                continue                        # 圖鑑沒關掉、或版面變了：重新看畫面
            odd = Counter(p.name for p in bot.pieces.values() if p.kind is None and not p.gen)
            if odd and odd.most_common(1)[0][1] >= UNKNOWN_SAME:
                # 她第一次正式跑：線團生出的「舊布」表上沒有，認不出能合，一直生到棋盤塞滿
                name, n = odd.most_common(1)[0]
                note = f"棋盤上有 {n} 個表上查不到的「{name}」，不知道能不能合，先停下來"
                bot.evidence("unknown", img, items, note=note, force=True)
                notify("工坊停下來了", note)
                reason = note
                break
            bot.check_quantities(orders)        # 只看畫面上的（看不到的單本來就不會有「完成」）
            orders = bot.with_hidden(orders)
            if bot.auto:
                if bot.board_check(orders):
                    continue                    # 可能是遊戲自己交掉了：重掃訂單列確認
                stop = bot.check_auto_merging()
                if stop is VERIFY:
                    continue                    # 先重讀「一樣的那一顆」，這一輪不規劃、不生產
                if stop:
                    bot.evidence("stop", img, items, note=stop, force=True)
                    notify("工坊停下來了", stop)
                    reason = stop
                    break
            else:
                stop = bot.check_self_merge()
                if stop:
                    bot.evidence("stop", img, items, note=stop, force=True)
                    notify("工坊停下來了", stop)
                    reason = stop
                    break
            alloc, _ = P.allocate(orders, P.items_of(bot.pieces))
            ready = [o for o in orders if o.hidden and all(alloc[id(o)])
                     and bot.order_key(o) not in bot.scan_tried]
            if ready:                           # 看不到的單湊齊了：滑過去交
                bot.scan_tried.update(bot.order_key(o) for o in ready)
                bot.scan_due = True
                continue
            empties = [rc for rc, c in bot.cells.items() if c.kind == "empty" or rc in bot.blank]
            wood = {rc for rc, c in bot.cells.items() if c.kind == "wood"}
            bot.announce(orders)
            if bot.auto:
                act = P.plan_auto(bot.pieces, empties, orders, bot.energy,
                                  warehouse_full=bot.warehouse_full,
                                  reward_waiting=W.reward_badge(img, bot.grid),
                                  can_generate=bot.can_generate, selected=bot.selected,
                                  nouse=bot.nouse, keep=bot.target and bot.target[0],
                                  skip=bot.skip, batch_max=P.BATCH_MAX if bot.merge_ok else 1,
                                  left=bot.uses_left(), spent=bot.target_spent)
                if bot.follow(act):
                    continue                    # 這張點太多下還做不出來，跳過，重新挑
                bot.pin_progress(act)
            else:
                act = P.plan(bot.pieces, empties, wood, orders, bot.energy,
                             warehouse_full=bot.warehouse_full,
                             reward_waiting=W.reward_badge(img, bot.grid),
                             can_generate=bot.can_generate, selected=bot.selected,
                             nomerge=bot.nomerge, nouse=bot.nouse)
                bot.track(act)
                bot.pin_progress(act)
            if args.dry_run:
                log.say(f"［乾跑］認得 {len(bot.pieces)} 個棋子，體力 {bot.energy}，"
                        f"訂單 {len(orders)} 張")
                for o in orders:
                    log.say(f"  訂單 +{o.reward}: " + ("、".join(
                        f"{x.name}({x.level})" for x in o.needs) or "（沒讀到）"))
                log.say(f"［乾跑］下一步會：{act.why}")
                reason = "乾跑看完一輪"
                break
            if act.kind == "stop":
                report.frame(img, f"停：{act.why}")
                if act.detail.get("energy") and act.at and not bot.free_tried:
                    # 體力 0 的時候點生產器會跳體力視窗，裡面可能有一次免費的
                    bot.free_tried = True
                    log.say("體力 0，點生產器看看有沒有免費體力")
                    if bot.generate(act.at) is None:
                        continue
                    act.detail["energy"] = True
                if act.detail.get("energy"):
                    reason = "體力用完"
                    wait_full(log, bot.energy)
                else:
                    notify("工坊停下來了", act.why)
                    reason = act.why
                break
            if act.kind == "wait":
                if act.why != last_why:
                    report.frame(img, f"等：{act.why}")
                    log.say(act.why)
                    idle_since, last_why = time.time(), act.why
                if time.time() - idle_since > IDLE_STOP:
                    notify("工坊停下來了", act.why)
                    reason = act.why
                    break
                time.sleep(3)
                continue
            idle_since, last_why = None, None
            report.frame(img, act.why)
            stop = bot.do(act)
            if stop == "體力用完":
                reason = stop
                wait_full(log, bot.energy)
                break
            if stop:
                notify("工坊停下來了", stop)
                reason = stop
                break
            actions += 1
            if args.max_actions and actions >= args.max_actions:
                reason = f"做滿 {actions} 個動作"
                break
    except Halt as h:
        notify("工坊停下來了", str(h))
        reason = str(h)
    except Exception as ex:                 # noqa: BLE001 — 出錯要通知，不要默默死掉
        log.exception("主迴圈", ex)
        notify("工坊停下來了", f"程式出錯：{type(ex).__name__}", kind="error")
        reason = f"程式出錯：{ex}"
    finally:
        kb.restore()
        try:
            if wd.OBSERVED:
                save_json(RATES_FILE, wd.OBSERVED)
        except OSError as ex:
            log.line(f"  [記生產紀錄失敗] {ex}")
    problem = not (reason in NORMAL_ENDS or reason.startswith("做滿"))
    if problem and bot.img is not None:
        bot.evidence("stop", note=reason, force=True)
    spent = bot.stats["生產"]
    log.say(f"這次花了 {spent} 點體力生產，交了 {bot.stats['交單']} 張單，拿到 {bot.coins} 家園幣"
            + (f"（每點體力 {bot.coins / spent:.2f} 個）" if spent else ""))
    if not args.dry_run and (spent or bot.stats["交單"]):      # 什麼都沒做的那次不記
        try:
            record_run(RECORD_FILE, datetime.now(), spent, bot.stats["交單"], bot.coins,
                       AUTO if bot.auto else DRAG)
        except OSError as ex:
            log.line(f"  [記工坊紀錄失敗] {ex}")
    log.say(f"收工：{reason}")
    if reason.startswith("做滿"):          # 自己收工才報；體力用完、卡住都另外通知過了
        notify("工坊收工", f"{reason}：交了 {bot.stats['交單']} 張單，拿到 {bot.coins} 家園幣",
               kind="done")
    log.finish(bot.stats, reason)
    pack(report, reason, bot.stats, always=args.dry_run or problem)
    return 0


def upgrade_orders_csv(path):
    """以前的訂單紀錄.csv 沒有「合成方式」那欄：換上新表頭，舊的列（那時只有自動）補「自動」。"""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if not rows or rows[0] == ORDERS_HEAD or rows[0] != ORDERS_HEAD[:-1]:
        return
    rows = [ORDERS_HEAD] + [r + [AUTO] if len(r) == len(ORDERS_HEAD) - 1 else r for r in rows[1:]]
    with open(path + ".tmp", "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)
    os.replace(path + ".tmp", path)


def record_run(path, when, spent, orders, coins, how=AUTO):
    """在工坊紀錄最上面加一列（最新的在最上面，跟通關紀錄一樣）。
    先寫暫存檔再換名，寫到一半被中斷也不會弄壞原檔。"""
    rows = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            rows = [l for l in f.readlines()[len(RECORD_HEAD):] if l.strip()]
    row = (pad(f"{when:%Y/%m/%d %H:%M}", 20) + pad(f"{spent} 點", 12) + pad(f"{orders} 張", 10)
           + pad(f"{coins} 個", 12) + pad(f"{coins / spent:.2f}" if spent else "—", 18)
           + how + "\n")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.writelines(list(RECORD_HEAD) + [row] + rows)
    os.replace(path + ".tmp", path)


def pack(report, reason, stats, always=False):
    """把這次的截圖和紀錄打包進紀錄資料夾。log 已經關了，所以直接印出來。"""
    try:
        path = report.finish(reason, stats, always=always)
    except Exception as e:                  # noqa: BLE001 — 打包失敗不影響收工
        print(f"打包回報失敗：{type(e).__name__}: {e}（資料夾在 {report.dir}）")
        return None
    if report.kept:
        print(f"\n這次的完整紀錄（含每一步的畫面）存在：{report.kept}"
              f"（只留最近 {R.KEEP} 次，介面右下角「紀錄資料夾」→ workshop → 紀錄）")
    if path:
        print("要回報問題的話，把這個 zip 用 AirDrop 傳給開發者就好（在紀錄資料夾裡，檔名是這次的日期時間）。")
    return path


if __name__ == "__main__":
    raise SystemExit(main())

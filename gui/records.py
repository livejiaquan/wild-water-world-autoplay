"""讀主目錄的「通關紀錄.txt」和「工坊紀錄.txt」，整理成介面要顯示的表格和統計。

紀錄檔是 waterbot/runlog.py 寫的，給人看的格式，每列長這樣：
    885     11/28 21:03:15      1分30秒     2 次
最新的在最上面。這裡只讀不寫，格式以 runlog.py 為準。

工坊紀錄是 waterbot/workshop_bot.py 每次收工寫的，一次一列：
    2026/12/08 00:16    249 點      7 張      152 個      0.61
"""
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

ROW_RE = re.compile(
    r"^\s*(\d+)\s+(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2}):(\d{2})\s+(\S+)\s+(\d+)\s*次")
DUR_RE = re.compile(r"^(?:(\d+)小時)?(?:(\d+)分)?(?:(\d+)秒)?$")


@dataclass
class Clear:
    stage: int
    when: datetime
    seconds: int          # 這一關花了多久
    attempts: int         # 試了幾次（含成功那次）
    duration_text: str    # 原文，例如「1分30秒」


def parse_duration(text):
    """runlog.human_time 的反向：「1分30秒」→ 90。看不懂回 None。"""
    m = DUR_RE.match(text.strip())
    if not m or not any(m.groups()):
        return None
    h, mi, s = (int(g) if g else 0 for g in m.groups())
    return h * 3600 + mi * 60 + s


def parse_line(line, now=None):
    """把一列紀錄變成 Clear；表頭、分隔線、看不懂的列都回 None。

    紀錄裡只有月/日沒有年份。先當作今年；算出來比現在晚一天以上，
    就是去年的紀錄（例如一月打開，看到十二月的紀錄）。
    """
    m = ROW_RE.match(line)
    if not m:
        return None
    now = now or datetime.now()
    stage, mon, day, hh, mm, ss, dur, att = m.groups()
    seconds = parse_duration(dur)
    if seconds is None:
        return None
    try:
        when = datetime(now.year, int(mon), int(day), int(hh), int(mm), int(ss))
    except ValueError:
        return None
    if when > now + timedelta(days=1):
        when = when.replace(year=now.year - 1)
    return Clear(int(stage), when, seconds, int(att), dur)


def load(path, now=None):
    """讀整份紀錄，最新的在前面。檔案不存在就回空的。"""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        rows = [parse_line(l, now) for l in f]
    return [r for r in rows if r is not None]


def human(seconds):
    """秒數寫成人看的樣子，跟 runlog.human_time 一致。"""
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}秒"
    m, s = divmod(seconds, 60)
    if m < 60:
        return f"{m}分{s}秒" if s else f"{m}分"
    h, m = divmod(m, 60)
    return f"{h}小時{m}分" if m else f"{h}小時"


def summarize(clears, now=None, since=None):
    """算出介面上方那幾格數字。

    since：這次按「開始」的時間，用來算「這次執行」過了幾關。
    """
    now = now or datetime.now()
    today = [c for c in clears if c.when.date() == now.date()]
    this_run = [c for c in clears if since and c.when >= since]

    def avg(rows):
        return human(sum(c.seconds for c in rows) / len(rows)) if rows else "—"

    return {
        "最高關卡": str(max(c.stage for c in clears)) if clears else "—",
        "今天通過": f"{len(today)} 關",
        "今天平均每關": avg(today),
        "這次執行通過": f"{len(this_run)} 關" if since else "—",
        "累計通過": f"{len(clears)} 關",
        "最近 20 關平均": avg(clears[:20]),
    }


# ---- 工坊紀錄 ---------------------------------------------------------
RUN_RE = re.compile(
    r"^\s*(\d{4})/(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2})\s+(\d+)\s*點\s+(\d+)\s*張\s+(\d+)\s*個"
    r"(?:\s+\S+\s+(自動|手動))?")


@dataclass
class Run:
    when: datetime
    energy: int           # 這次花在生產上的體力
    orders: int           # 交了幾張單
    coins: int            # 拿到幾個家園幣
    how: str = ""         # 合成方式：自動、手動；以前的紀錄沒記就是空的

    @property
    def rate_text(self):
        return f"{self.coins / self.energy:.2f}" if self.energy else "—"


def parse_run(line):
    m = RUN_RE.match(line)
    if not m:
        return None
    y, mon, d, hh, mm, energy, orders, coins = (int(g) for g in m.groups()[:8])
    try:
        return Run(datetime(y, mon, d, hh, mm), energy, orders, coins, m.group(9) or "")
    except ValueError:
        return None


def load_workshop(path):
    """讀整份工坊紀錄，最新的在前面。檔案不存在就回空的。"""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        rows = [parse_run(l) for l in f]
    return [r for r in rows if r is not None]


def summarize_workshop(runs, now=None):
    """工坊那幾格數字。每點體力換幾個家園幣 = 家園幣總和 ÷ 體力總和（不是各次比值的平均，
    不然只花 3 點體力的那次會跟花 200 點的一樣重）。"""
    now = now or datetime.now()
    today = [r for r in runs if r.when.date() == now.date()]

    def rate(rows):
        energy = sum(r.energy for r in rows)
        return f"{sum(r.coins for r in rows) / energy:.2f}" if energy else "—"

    return {
        "每點體力換幾個（累計）": rate(runs),
        "手動合成每點體力": rate([r for r in runs if r.how == "手動"]),
        "自動合成每點體力": rate([r for r in runs if r.how == "自動"]),
        "今天拿到": f"{sum(r.coins for r in today)} 家園幣",
        "今天花的體力": f"{sum(r.energy for r in today)} 點",
        "最近 5 次每點體力": rate(runs[:5]),
        "累計家園幣": f"{sum(r.coins for r in runs)} 個",
        "累計交單": f"{sum(r.orders for r in runs)} 張",
    }

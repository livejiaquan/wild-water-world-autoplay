"""介面讀通關紀錄的測試：用 runlog.py 真的寫一份紀錄，再讀回來。

    ./waterbot/.venv/bin/python tests/test_gui_records.py
"""
import os
import shutil
import sys
import tempfile
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "waterbot"))
sys.path.insert(0, os.path.join(ROOT, "gui"))

from runlog import RunLog, human_time   # noqa: E402
import records                          # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {got!r}")
    if not ok:
        fails.append(f"{name}: 得到 {got!r}，預期 {want!r}")


print("── 時間字串讀回秒數，要跟 runlog 寫的一致 ──")
# 超過一小時，紀錄檔只寫到「分」，秒數本來就沒存下來
for s in (0, 45, 59, 60, 90, 120, 3599, 3600, 3661, 7200):
    want = s if s < 3600 else s - s % 60
    check(f"{s} 秒來回", records.parse_duration(human_time(s)), want)
    check(f"{s} 秒寫法一致", records.human(s), human_time(s))
check("看不懂的字", records.parse_duration("快一點"), None)
check("空字串", records.parse_duration(""), None)

print("── 用 runlog 真的寫一份，再讀回來 ──")
tmp = tempfile.mkdtemp()
try:
    path = os.path.join(tmp, "通關紀錄.txt")
    log = RunLog(os.path.join(tmp, "out"), clears_path=path)
    log.clear(100, 45, 1)
    log.clear(101, 90, 3)
    log.clear(102, 3661, 2)
    log.finish({}, "測試")
    rows = records.load(path)
    check("讀到 3 列（表頭和分隔線不算）", len(rows), 3)
    check("最新在最前面", [r.stage for r in rows], [102, 101, 100])
    check("秒數（超過一小時只到分）", [r.seconds for r in rows], [3660, 90, 45])
    check("次數", [r.attempts for r in rows], [2, 3, 1])
    check("時間是今天", all(r.when.date() == datetime.now().date() for r in rows), True)

    s = records.summarize(rows, since=datetime(2000, 1, 1))
    check("最高關卡", s["最高關卡"], "102")
    check("今天通過", s["今天通過"], "3 關")
    check("今天平均", s["今天平均每關"], human_time((45 + 90 + 3660) / 3))
    check("這次執行", s["這次執行通過"], "3 關")
    check("沒按開始時不算這次執行", records.summarize(rows)["這次執行通過"], "—")
finally:
    shutil.rmtree(tmp)

print("── 工坊紀錄：用 workshop_bot 真的寫，再讀回來 ──")
import workshop_bot as B                # noqa: E402
tmp = tempfile.mkdtemp()
try:
    path = os.path.join(tmp, "工坊紀錄.txt")
    check("還沒有檔案", records.load_workshop(path), [])
    now = datetime.now().replace(second=0, microsecond=0)
    B.record_run(path, datetime(2020, 12, 7, 22, 48), 72, 0, 0)
    B.record_run(path, datetime(2020, 12, 8, 0, 16), 249, 7, 152, "手動")
    B.record_run(path, now, 0, 1, 12)           # 只交單、沒花體力
    runs = records.load_workshop(path)
    check("讀到 3 列，最新在最前面", [(r.energy, r.orders, r.coins) for r in runs],
          [(0, 1, 12), (249, 7, 152), (72, 0, 0)])
    check("時間", runs[1].when, datetime(2020, 12, 8, 0, 16))
    check("每點體力", [r.rate_text for r in runs], ["—", "0.61", "0.00"])
    s = records.summarize_workshop(runs)
    check("累計是總和相除，不是各次平均", s["每點體力換幾個（累計）"], f"{164 / 321:.2f}")
    check("合成方式", [r.how for r in runs], ["自動", "手動", "自動"])
    check("手動、自動分開算", (s["手動合成每點體力"], s["自動合成每點體力"]), ("0.61", f"{12 / 72:.2f}"))
    old = records.parse_run("2026/12/16 22:55   135 點   5 張   106 個   0.79")
    check("以前沒記合成方式的列照樣讀得到", (old.energy, old.coins, old.how), (135, 106, ""))
    check("今天", (s["今天拿到"], s["今天花的體力"]), ("12 家園幣", "0 點"))
    check("累計", (s["累計家園幣"], s["累計交單"]), ("164 個", "8 張"))
    check("空的", records.summarize_workshop([])["每點體力換幾個（累計）"], "—")
    with open(path, encoding="utf-8") as f:
        check("表頭只有一份", sum(l.startswith("時間") for l in f), 1)
finally:
    shutil.rmtree(tmp)

print("── 年份推算 ──")
jan = datetime(2027, 1, 2, 10, 0, 0)
r = records.parse_line("885     12/31 23:59:00      1分         1 次", now=jan)
check("一月看到十二月的紀錄 → 去年", r.when.year, 2026)
r = records.parse_line("885     01/02 09:00:00      1分         1 次", now=jan)
check("當天的紀錄 → 今年", r.when.year, 2027)
check("表頭不算", records.parse_line("關卡    通過時間            花了多久    試了幾次", jan), None)
check("空檔案", records.load(os.path.join(tempfile.gettempdir(), "不存在的檔案.txt")), [])
check("空紀錄的統計", records.summarize([])["最高關卡"], "—")

print()
if fails:
    print(f"❌ {len(fails)} 項失敗：")
    for f in fails:
        print("  - " + f)
    sys.exit(1)
print("✅ 全部通過")

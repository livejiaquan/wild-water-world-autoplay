"""介面「開、停、暫停」的測試。用假程式代替 bot.py，不需要遊戲也不會點任何東西。

    ./waterbot/.venv/bin/python tests/test_gui_runner.py
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "gui"))

import runner   # noqa: E402

fails = []


def check(name, got, want):
    ok = got == want
    print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {got!r}")
    if not ok:
        fails.append(f"{name}: 得到 {got!r}，預期 {want!r}")


def drain(r, timeout=10):
    """拿完所有輸出，直到程式結束（None）。"""
    out, end = [], time.time() + timeout
    while time.time() < end:
        try:
            x = r.lines.get(timeout=0.2)
        except Exception:
            continue
        if x is None:
            return out
        out.append(x)
    return out


# 假的 bot：每 0.1 秒印一個數字，看到 STOP 檔就印「收工」離開，跟真的 bot 一樣
FAKE = """
import os, time
i = 0
while True:
    if os.path.exists(os.environ['STOPF']):
        print('收工'); break
    if os.path.exists(os.environ['PAUSEF']):
        time.sleep(0.05); continue
    print(i, flush=True); i += 1
    time.sleep(0.1)
"""
# 不理 STOP 檔、也不理 Ctrl-C 的頑固程式
STUBBORN = """
import signal, time
signal.signal(signal.SIGINT, signal.SIG_IGN)
print('不走', flush=True)
while True: time.sleep(0.1)
"""

tmp = tempfile.mkdtemp()
stopf = os.path.join(tmp, "STOP")
pausef = os.path.join(tmp, "PAUSE")
runner.STOP_FILE, runner.PAUSE_FILE = stopf, pausef
os.environ["STOPF"], os.environ["PAUSEF"] = stopf, pausef


def spawn(r, code):
    path = os.path.join(tmp, "fake.py")
    with open(path, "w") as f:
        f.write(code)
    r._spawn("stage", [sys.executable, "-u", path], tmp)


print("── 顏色碼要拿掉 ──")
check("ANSI 顏色", runner.clean("\x1b[32m✅ 更新完成\x1b[0m\n"), "✅ 更新完成")

print("── 結束：靠 STOP 檔好好收工 ──")
r = runner.Runner()
spawn(r, FAKE)
time.sleep(0.5)
r.stop(wait=True)
out = drain(r)
check("有收到輸出", len(out) > 2, True)
check("最後一行是收工（不是被砍掉的）", out[-1], "收工")
check("STOP 檔用完清掉", os.path.exists(stopf), False)
check("程式結束了", r.running, False)

print("── 暫停：放 PAUSE 檔時不再輸出，繼續後恢復 ──")
r = runner.Runner()
spawn(r, FAKE)
time.sleep(0.5)
check("暫停", r.toggle_pause(), True)
check("PAUSE 檔放好了", os.path.exists(pausef), True)
time.sleep(0.3)
while not r.lines.empty():
    r.lines.get()
time.sleep(1.0)
check("暫停期間沒有新輸出", r.lines.empty(), True)
check("繼續", r.toggle_pause(), False)
check("PAUSE 檔拿掉了", os.path.exists(pausef), False)
time.sleep(0.5)
check("繼續後有輸出", r.lines.empty(), False)

print("── 暫停中按結束，也要能收工 ──")
r.toggle_pause()
r.stop(wait=True)
out = drain(r)
check("暫停中結束 → 正常收工", out[-1] if out else None, "收工")
check("結束後不留 PAUSE 檔", os.path.exists(pausef), False)

print("── 上次留下的 PAUSE 檔，開新工作時要清掉 ──")
open(pausef, "w").close()
r = runner.Runner()
spawn(r, FAKE)
time.sleep(0.6)
check("舊 PAUSE 檔被清掉", os.path.exists(pausef), False)
check("有在跑（沒有被舊檔暫停）", r.lines.empty(), False)
r.stop(wait=True)

print("── 頑固程式最後會被強制結束 ──")
runner.STOP_GRACE, runner.INT_GRACE = 0.5, 0.5
r = runner.Runner()
spawn(r, STUBBORN)
time.sleep(0.5)
t0 = time.time()
r.stop(wait=True)
check("有結束", r.running, False)
check("沒卡太久（< 6 秒）", time.time() - t0 < 6, True)

print("── 工坊：四種跑法對到 workshop_bot.py 的參數，也能暫停和收工 ──")
r = runner.Runner()
seen = []
r._spawn = lambda kind, cmd, cwd: seen.append((kind, cmd[2:], cwd))
for mode in ("look", "dry", "run", "nogen"):
    r.start_workshop(mode)
check("參數", [c for _, c, _ in seen],
      [["workshop_bot.py", "--look"], ["workshop_bot.py", "--dry-run"],
       ["workshop_bot.py"], ["workshop_bot.py", "--no-generate"]])
seen.clear()
for mode in ("look", "dry", "run", "nogen"):
    r.start_workshop(mode, drag=True)
check("手動合成：加 --drag（只看不點不用）", [c for _, c, _ in seen],
      [["workshop_bot.py", "--look"], ["workshop_bot.py", "--dry-run", "--drag"],
       ["workshop_bot.py", "--drag"], ["workshop_bot.py", "--no-generate", "--drag"]])
check("在 waterbot 資料夾裡跑", {(k, d) for k, _, d in seen}, {("workshop", runner.WATERBOT)})
r = runner.Runner()
path = os.path.join(tmp, "fake.py")
with open(path, "w") as f:
    f.write(FAKE)
r._spawn("workshop", [sys.executable, "-u", path], tmp)
time.sleep(0.5)
check("工坊可以暫停", r.toggle_pause(), True)
r.stop(wait=True)
out = drain(r)
check("工坊暫停中結束 → 正常收工", out[-1] if out else None, "收工")

print("── 刷關：失敗幾次通知的門檻帶給 bot.py ──")
r = runner.Runner()
seen = []
r._spawn = lambda kind, cmd, cwd: seen.append(cmd[2:])
r.start_stage()
r.start_stage(warn_tries=30)
r.start_stage(warn_tries=50, auto=True)
check("預設 0（關閉）", seen[0][:3], ["bot.py", "--warn-after-tries", "0"])
check("自訂 30", seen[1][:3], ["bot.py", "--warn-after-tries", "30"])
check("自訂 50 + 全自動", seen[2], ["bot.py", "--warn-after-tries", "50", "--auto"])

print("── 城戰：「平常留在地圖」關掉時才加 --wait-in-dialog ──")
r = runner.Runner()
seen = []
r._spawn = lambda kind, cmd, cwd: seen.append(cmd[2:])
r.start_siege(until="20:00")
r.start_siege(until="20:00", stay_on_map=False)
check("預設（留在地圖）", "--wait-in-dialog" in seen[0], False)
check("關掉", "--wait-in-dialog" in seen[1], True)
r.start_siege(until="20:00", reward_only=True, online_reward=False, stay_on_map=False)
check("只領獎勵：加 --reward-only", "--reward-only" in seen[2], True)
check("只領獎勵：不會同時加 --no-online-reward／--wait-in-dialog",
      {"--no-online-reward", "--wait-in-dialog"} & set(seen[2]), set())
check("預設沒有 --reward-only", "--reward-only" in seen[0], False)

print("── 同時只能跑一個 ──")
r = runner.Runner()
spawn(r, FAKE)
try:
    spawn(r, FAKE)
    check("第二個被擋下", False, True)
except RuntimeError:
    check("第二個被擋下", True, True)
r.stop(wait=True)

print()
if fails:
    print(f"❌ {len(fails)} 項失敗：")
    for f in fails:
        print("  - " + f)
    sys.exit(1)
print("✅ 全部通過")

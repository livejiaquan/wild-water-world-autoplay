"""在背景跑原本的程式（bot.py、siege_bot.py、workshop_bot.py、更新程式.command），把輸出一行一行交給介面。

介面不重寫任何遊戲邏輯，只負責「開、停、看」：
  開始  → 用同一個 Python 啟動 waterbot 裡的程式
  暫停  → 放 PAUSE 檔，程式在安全的時間點自己停下（不會停在點擊到一半，
          也不會把暫停的時間算進「卡住」或「這關花多久」）；拿掉就繼續
  結束  → 先放 STOP 檔（兩支程式本來就認得，會好好收尾、寫完紀錄），
          等不到才送 Ctrl-C，再等不到才強制結束
三支程式（刷關、城戰、工坊）都認得這兩個檔。
"""
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time

GUI = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(GUI)
WATERBOT = os.path.join(ROOT, "waterbot")
STOP_FILE = os.path.join(WATERBOT, "STOP")
PAUSE_FILE = os.path.join(WATERBOT, "PAUSE")

TASKS = ("stage", "siege", "workshop", "rank", "forge")      # 可以暫停、認得 STOP 檔的工作
# 工坊的四種跑法 → workshop_bot.py 的參數（跟 終端機版-工坊.command 的 1–4 一樣）
WORKSHOP_FLAGS = {"look": ["--look"], "dry": ["--dry-run"], "run": [],
                  "nogen": ["--no-generate"]}

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

# 結束時各階段最多等幾秒
STOP_GRACE = 8.0      # 放了 STOP 檔之後
INT_GRACE = 5.0       # 送了 Ctrl-C 之後


def clean(line):
    """拿掉終端機顏色碼和清畫面碼，介面上才不會出現亂碼。"""
    return ANSI_RE.sub("", line).replace("\x1bc", "").rstrip("\r\n")


class Runner:
    """一次只跑一個程式。lines 是輸出佇列，介面定時去拿。"""

    def __init__(self, python=None):
        self.python = python or sys.executable
        self.proc = None
        self.kind = None          # "stage" / "siege" / "workshop" / "check" / "update"
        self.paused = False
        self.lines = queue.Queue()
        self._stopping = False

    # ---- 狀態 -----------------------------------------------------
    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def returncode(self):
        return None if self.proc is None else self.proc.poll()

    # ---- 開始 -----------------------------------------------------
    def _spawn(self, kind, cmd, cwd):
        if self.running:
            raise RuntimeError("已經有程式在跑了")
        for f in (STOP_FILE, PAUSE_FILE):   # 上次留下來的
            _remove(f)
        env = dict(os.environ, PYTHONUNBUFFERED="1", TERM="dumb")
        self.proc = subprocess.Popen(
            cmd, cwd=cwd, env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", bufsize=1,
            start_new_session=True)   # 自成一組，暫停／結束時連子程式一起處理
        self.kind, self.paused, self._stopping = kind, False, False
        threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()

    def _pump(self, proc):
        for line in proc.stdout:
            text = clean(line)
            if text.strip():
                self.lines.put(text)
        proc.wait()
        self.lines.put(None)      # None = 程式結束了

    def start_stage(self, stop_after=None, dry_run=False, auto=False, warn_tries=0,
                    click_delay="0.6-1.4"):
        cmd = [self.python, "-u", "bot.py", "--warn-after-tries", str(int(warn_tries)),
               "--click-delay", str(click_delay)]
        if auto:
            cmd.append("--auto")
        if stop_after:
            cmd += ["--stop-after-stage", str(int(stop_after))]
        if dry_run:
            cmd.append("--dry-run")
        self._spawn("stage", cmd, WATERBOT)

    def start_siege(self, target=None, until="20:00", dry_run=False, online_reward=True,
                    stay_on_map=True, reward_only=False):
        cmd = [self.python, "-u", "siege_bot.py", "--until", until]
        if reward_only:
            cmd.append("--reward-only")      # 只領獎勵：派兵相關的開關都用不到
        if not stay_on_map and not reward_only:
            cmd.append("--wait-in-dialog")
        if not online_reward and not reward_only:
            cmd.append("--no-online-reward")
        if target:
            cmd += ["--target", target]
        if dry_run:
            cmd.append("--dry-run")
        self._spawn("siege", cmd, WATERBOT)

    def start_workshop(self, mode="run", drag=False):
        """drag：手動合成（程式自己拖曳，遊戲的自動合成要關掉）。只看不點什麼都不合，不用分。"""
        cmd = [self.python, "-u", "workshop_bot.py"] + WORKSHOP_FLAGS[mode]
        if drag and mode != "look":
            cmd.append("--drag")
        self._spawn("workshop", cmd, WATERBOT)

    def start_rank(self, apply=False):
        cmd = [self.python, "-u", "rank_bot.py"]
        if apply:
            cmd.append("--apply")
        self._spawn("rank", cmd, WATERBOT)

    def start_forge(self, dry_run=False):
        cmd = [self.python, "-u", "forge_bot.py"]
        if dry_run:
            cmd.append("--dry-run")
        self._spawn("forge", cmd, WATERBOT)

    def start_check(self):
        self._spawn("check", [self.python, "-u", "bot.py", "--check"], WATERBOT)

    def start_update(self):
        self._spawn("update", ["/bin/bash", os.path.join(ROOT, "更新程式.command")], ROOT)

    # ---- 暫停／繼續 -----------------------------------------------
    def toggle_pause(self):
        """回傳暫停後的狀態。更新和檢查不給暫停。"""
        if not self.running or self.kind not in TASKS or self._stopping:
            return self.paused
        self.paused = not self.paused
        if self.paused:
            open(PAUSE_FILE, "w").close()
        else:
            _remove(PAUSE_FILE)
        return self.paused

    # ---- 結束 -----------------------------------------------------
    def stop(self, wait=False):
        """請程式收工。wait=False 時在背景慢慢等，介面不會卡住。"""
        if not self.running or self._stopping:
            return
        self._stopping = True
        proc = self.proc
        _remove(PAUSE_FILE)                 # 兩支程式暫停中也看得到 STOP 檔，
        self.paused = False                 # 這裡拿掉只是不要留到下次
        if self.kind in TASKS:
            open(STOP_FILE, "w").close()
        t = threading.Thread(target=self._escalate, args=(proc,), daemon=True)
        t.start()
        if wait:
            t.join()

    def _escalate(self, proc):
        for sig, grace in ((None, STOP_GRACE), (signal.SIGINT, INT_GRACE),
                           (signal.SIGTERM, 3.0), (signal.SIGKILL, 0)):
            if sig is not None and proc.poll() is None:
                try:
                    os.killpg(proc.pid, sig)
                except (ProcessLookupError, PermissionError):
                    pass
            end = time.time() + grace
            while proc.poll() is None and time.time() < end:
                time.sleep(0.1)
            if proc.poll() is not None:
                break
        if self.proc is proc:        # 這段時間沒開新的工作，才清掉 STOP 檔
            _remove(STOP_FILE)


def _remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass

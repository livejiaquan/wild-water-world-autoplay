"""每次執行都留紀錄：做每個動作前的畫面、出問題的截圖、這次的 run.log。

收工時打包成一個 zip 放在 out/workshop/紀錄/，只留最近 KEEP 次（舊的自動刪掉）；
出問題停下來的那次，同一個 zip 另外放一份到桌面，方便她 AirDrop 過來。
打開就知道是哪一種問題、當時畫面長怎樣、程式在想什麼，沒出問題的那幾次也能回頭查。
只截遊戲視窗（跟程式平常看的是同一張），不會拍到桌面或其他 App。

    回報/20261207_213000/
        摘要.txt                 這次跑了多久、為什麼停、每種問題幾張
        run.log                  這次執行的完整紀錄
        畫面紀錄.txt             每張畫面的編號、時間、程式要做什麼
        畫面/0001_213001.jpg     每個動作之前看到的畫面（縮小存）
        1_找不到棋盤/213512_01.png + 213512_01.txt
        3_認不出棋子/...
"""
import json
import os
import shutil
import subprocess
import time
import zipfile
from datetime import datetime

import cv2

KINDS = {
    "look": "0_位置自檢",
    "stop": "0_停下來時的畫面",
    "no_board": "1_找不到棋盤",
    "geometry": "2_位置檢查沒過",
    "unreadable": "3_認不出棋子",
    "mismatch": "4_點的位置對不上",
    "drag_fail": "5_拖了沒合成",
    "noeffect": "6_點了沒反應",
    "unknown": "7_沒看過的畫面",
    "energy": "8_體力視窗",
    "order": "9_訂單讀不到",
    "bar": "10_訂單列滑動",
}
PER_KIND = 10       # 每種最多存幾張（一整晚出同一個錯不要塞爆硬碟）
GAP = 5.0           # 同一種至少隔幾秒才再存
PNG_FIRST = 3       # 每種前幾張存 PNG（顏色、細節不失真），之後存 JPEG 省空間
PACK_DIR = os.path.expanduser("~/Desktop")
REVEAL = True       # 打包完在 Finder 裡選起來，方便直接 AirDrop
KEEP = 6            # 紀錄資料夾留最近幾次的 zip（每次執行一個）
FRAME_W = 640       # 畫面紀錄縮到多寬（像素）
FRAME_Q = 70        # 畫面紀錄的 JPEG 品質


class Report:
    def __init__(self, outdir, logpath, clock=time.time, log_from=None):
        """log_from：這次執行從 run.log 的第幾個位元組開始（要在開 log 之前量）。"""
        self.started = datetime.now()
        self.keep_dir = os.path.join(outdir, "紀錄")
        name = f"{self.started:%Y%m%d_%H%M%S}"
        self.dir = os.path.join(outdir, "回報", name)
        n = 2
        while os.path.exists(self.dir) or os.path.exists(       # 同一秒開了兩次（測試）
                os.path.join(self.keep_dir, f"工坊紀錄_{os.path.basename(self.dir)}.zip")):
            self.dir = os.path.join(outdir, "回報", f"{name}_{n:02d}")
            n += 1
        os.makedirs(self.dir, exist_ok=True)     # 先佔住這個名字
        self.kept = None                    # 收工時存在紀錄資料夾的 zip
        self.frames = 0
        self.logpath = logpath
        if log_from is None:
            log_from = os.path.getsize(logpath) if os.path.exists(logpath) else 0
        self.log_from = log_from
        self.clock = clock
        self.count, self.last = {}, {}

    # ------------------------------------------------------------ 存一筆
    def add(self, kind, img, items=None, note="", state=None, force=False, extra_images=None):
        """存一張截圖和說明。同一種太頻繁或太多就略過（force 例外）。回傳存的路徑或 None。"""
        n = self.count.get(kind, 0)
        now = self.clock()
        if not force and (n >= PER_KIND or now - self.last.get(kind, -1e9) < GAP):
            return None
        folder = os.path.join(self.dir, KINDS[kind])
        os.makedirs(folder, exist_ok=True)
        stem = os.path.join(folder, f"{datetime.now():%H%M%S}_{n + 1:02d}")
        ext = ".png" if n < PNG_FIRST else ".jpg"
        if img is not None and not cv2.imwrite(
                stem + ext, img, [cv2.IMWRITE_JPEG_QUALITY, 92] if ext == ".jpg" else []):
            return None                     # 存不進去（磁碟滿了之類）就不算這一張
        self.count[kind], self.last[kind] = n + 1, now
        for suffix, im in (extra_images or {}).items():
            cv2.imwrite(f"{stem}_{suffix}.png", im)
        lines = [f"時間：{datetime.now():%Y-%m-%d %H:%M:%S}",
                 f"種類：{KINDS[kind]}",
                 f"說明：{note}"]
        if state:
            lines += ["", "程式當時的狀態：",
                      json.dumps(state, ensure_ascii=False, indent=2, default=str)]
        if items is not None:
            lines += ["", f"畫面上讀到的字（{len(items)} 段，(x,y) 是截圖像素）："]
            lines += [f"  ({int(x)},{int(y)}) {t}" for t, x, y, *_ in
                      sorted(items, key=lambda r: (r[2], r[1]))]
        lines += ["", "出事前的紀錄（最後 40 行）："] + self.tail(40)
        with open(stem + ".txt", "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        return stem + (ext if img is not None else ".txt")

    def frame(self, img, note):
        """記一張畫面（每個動作之前看到的），縮小存，旁邊寫這時候要做什麼。"""
        if img is None:
            return
        try:
            folder = os.path.join(self.dir, "畫面")
            os.makedirs(folder, exist_ok=True)
            h, w = img.shape[:2]
            if w > FRAME_W:
                img = cv2.resize(img, (FRAME_W, int(h * FRAME_W / w)),
                                 interpolation=cv2.INTER_AREA)
            self.frames += 1
            stamp = f"{datetime.now():%H%M%S}"
            name = f"{self.frames:04d}_{stamp}.jpg"
            cv2.imwrite(os.path.join(folder, name), img, [cv2.IMWRITE_JPEG_QUALITY, FRAME_Q])
            with open(os.path.join(self.dir, "畫面紀錄.txt"), "a", encoding="utf-8") as f:
                f.write(f"{name}  {note}\n")
        except Exception:       # noqa: BLE001 — 存不了畫面不能讓主流程停
            pass

    def tail(self, n):
        return self.run_log().splitlines()[-n:]

    def run_log(self):
        """這次執行寫進 run.log 的部分（run.log 是好幾次執行接在一起的）。"""
        if not os.path.exists(self.logpath):
            return ""
        with open(self.logpath, encoding="utf-8", errors="replace") as f:
            f.seek(self.log_from)
            return f.read()

    # ------------------------------------------------------------ 收尾
    def finish(self, reason, stats, always=False):
        """寫摘要、附上這次的紀錄，打包成 zip 存進紀錄資料夾（只留最近 KEEP 次）。

        出了問題（存過問題截圖）或 always，同一個 zip 再放一份到桌面，回傳桌面那份的路徑；
        沒有就回傳 None。"""
        os.makedirs(self.dir, exist_ok=True)
        took = datetime.now() - self.started
        lines = [f"開始：{self.started:%Y-%m-%d %H:%M:%S}",
                 f"跑了：{int(took.total_seconds() // 60)} 分鐘",
                 f"停下來的原因：{reason}",
                 "做了什麼：" + "  ".join(f"{k}×{v}" for k, v in stats.items()),
                 "", "存下來的問題畫面："]
        for kind, name in KINDS.items():
            if self.count.get(kind):
                lines.append(f"  {name}：{self.count[kind]} 張")
        if not self.count:
            lines.append("  （沒有）")
        lines.insert(4, f"畫面紀錄：{self.frames} 張（畫面/，對照 畫面紀錄.txt）")
        with open(os.path.join(self.dir, "摘要.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        with open(os.path.join(self.dir, "run.log"), "w", encoding="utf-8") as f:
            f.write(self.run_log())
        os.makedirs(self.keep_dir, exist_ok=True)
        self.kept = os.path.join(self.keep_dir, f"工坊紀錄_{os.path.basename(self.dir)}.zip")
        self._zip(self.kept)
        self.prune()
        if not self.count and not always:
            return None
        return self.pack()

    def _zip(self, dest):
        base = os.path.dirname(self.dir)
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _, files in os.walk(self.dir):
                for fn in files:
                    p = os.path.join(root, fn)
                    z.write(p, os.path.relpath(p, base))

    def prune(self):
        """紀錄資料夾只留最近 KEEP 個 zip；回報底下的工作資料夾也只留最近 KEEP 個。"""
        def age(folder, f):                 # 照存的先後排（同一秒的也分得出來）
            return os.stat(os.path.join(folder, f)).st_mtime_ns, f
        zips = sorted((f for f in os.listdir(self.keep_dir)
                       if f.startswith("工坊紀錄_") and f.endswith(".zip")),
                      key=lambda f: age(self.keep_dir, f))
        for f in zips[:-KEEP]:
            try:
                os.remove(os.path.join(self.keep_dir, f))
            except OSError:
                pass
        root = os.path.dirname(self.dir)
        dirs = sorted((d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))),
                      key=lambda d: age(root, d))
        for d in dirs[:-KEEP]:
            if os.path.join(root, d) != self.dir:
                shutil.rmtree(os.path.join(root, d), ignore_errors=True)

    def pack(self):
        os.makedirs(PACK_DIR, exist_ok=True)
        dest = os.path.join(PACK_DIR, f"工坊回報_{os.path.basename(self.dir)}.zip")
        if self.kept and os.path.exists(self.kept):
            shutil.copyfile(self.kept, dest)
        else:
            self._zip(dest)
        if REVEAL:
            try:
                subprocess.run(["open", "-R", dest], capture_output=True, timeout=5)
            except Exception:       # noqa: BLE001 — 打不開 Finder 不影響
                pass
        return dest

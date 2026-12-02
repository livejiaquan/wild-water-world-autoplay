"""找不到遊戲視窗時，自己把遊戲打開。

遊戲在 Mac 上是一個 .app（iPhone 版直接裝在 Mac 上），名字可能是中文或英文。
先用 Spotlight 找出它在哪，再用 macOS 內建的 `open` 打開 —— 跟在 Finder
雙擊一樣，不碰遊戲本身。找不到或找到好幾個不確定的，就不猜，交給人。
"""
import subprocess
import time

NAMES = ("瘋狂水世界", "疯狂水世界", "Wild Water World", "Crazy Water World")


def find_app():
    """回傳遊戲 .app 的路徑，找不到回 None。"""
    found = []
    for name in NAMES:
        try:
            out = subprocess.run(
                ["mdfind", f'kMDItemContentType == "com.apple.application-bundle"'
                           f' && kMDItemDisplayName == "*{name}*"c'],
                capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for path in out.splitlines():
            if path.endswith(".app") and path not in found:
                found.append(path)
    # 優先放在「應用程式」資料夾裡的那一個
    found.sort(key=lambda p: (not p.startswith("/Applications/"), len(p)))
    return found[0] if found else None


def launch(pick_window, app_hint, log, wait=90):
    """打開遊戲並等視窗出現。回傳視窗（dict）或 None。

    pick_window 由呼叫的人傳進來，這樣這裡不必知道怎麼挑視窗。"""
    path = find_app()
    if not path:
        log.say("找不到遊戲 App（用 Spotlight 搜「水世界」沒結果），請自己打開遊戲。")
        return None
    log.say(f"遊戲沒開，幫你打開：{path}")
    try:
        subprocess.run(["open", path], check=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        log.say(f"打不開遊戲：{e}")
        return None
    end = time.time() + wait
    while time.time() < end:
        win = pick_window(app_hint)
        if win:
            log.say("遊戲視窗出現了，等它載入")
            return win
        time.sleep(1)
    log.say(f"等了 {wait} 秒遊戲視窗都沒出現，請看一下遊戲")
    return None

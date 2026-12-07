"""視窗 I/O：找視窗、截背景視窗的圖、對背景視窗送點擊（游標不動、視窗不跳前景）。"""
import time
import numpy as np
import Quartz


def find_windows(owner_substr=None, min_size=200):
    out = []
    wins = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly
        | Quartz.kCGWindowListExcludeDesktopElements,
        Quartz.kCGNullWindowID) or []
    for w in wins:
        b = w["kCGWindowBounds"]
        if b["Width"] < min_size or b["Height"] < min_size:
            continue
        owner = w.get("kCGWindowOwnerName", "") or ""
        if owner_substr and owner_substr.lower() not in owner.lower():
            continue
        out.append({
            "pid": w["kCGWindowOwnerPID"],
            "wid": w["kCGWindowNumber"],
            "owner": owner,
            "title": w.get("kCGWindowName", "") or "",
            "x": int(b["X"]), "y": int(b["Y"]),
            "w": int(b["Width"]), "h": int(b["Height"]),
        })
    return out


def grab(win) -> np.ndarray:
    """只截這一個視窗，不需要它在前景。回傳 BGR numpy 影像。

    取 Retina 原生解析度：實測降到一半解析度時 OCR 就會漏判「跳過」，
    所以寧可多花十幾毫秒。影像像素數可能是視窗點數的 2 倍，
    座標換算交給 img_scale()。
    """
    img = Quartz.CGWindowListCreateImage(
        Quartz.CGRectNull,
        Quartz.kCGWindowListOptionIncludingWindow,
        win["wid"],
        Quartz.kCGWindowImageBoundsIgnoreFraming
        | Quartz.kCGWindowImageBestResolution,
    )
    if img is None:
        raise RuntimeError("截圖失敗：視窗可能被最小化，或沒給螢幕錄影權限")
    w = Quartz.CGImageGetWidth(img)
    h = Quartz.CGImageGetHeight(img)
    bpr = Quartz.CGImageGetBytesPerRow(img)
    data = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(img))
    buf = np.frombuffer(data, dtype=np.uint8)
    buf = buf[: h * bpr].reshape(h, bpr // 4, 4)[:, :w, :]
    return np.ascontiguousarray(buf[:, :, :3])   # BGRA -> BGR


def img_scale(win, img) -> float:
    """截圖像素 ÷ 視窗點數。Retina 上是 2.0。"""
    return img.shape[1] / float(win["w"])


def user_idle():
    """距離使用者上次真的動鍵盤或滑鼠過了幾秒。

    用來分辨「人在電腦前」和「人走開了」：人在的時候不該把遊戲
    搶到前景打斷他，人不在的時候就可以放手突破遮擋。
    """
    src = Quartz.kCGEventSourceStateHIDSystemState
    return min(
        Quartz.CGEventSourceSecondsSinceLastEventType(src, t)
        for t in (Quartz.kCGEventKeyDown, Quartz.kCGEventMouseMoved,
                  Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown,
                  Quartz.kCGEventScrollWheel))


def cursor_pos():
    return Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))


def covered_by(win, px, py, scale=1.0):
    """檢查視窗內的 (px, py)（截圖像素座標）有沒有被別的視窗蓋住。

    為什麼需要這個：截圖和點擊走的是兩套機制。截圖跟 WindowServer 要
    某一個視窗的圖層，被蓋住也照樣看得到；但點擊送的是「螢幕上某個座標」，
    會被最上層的視窗接走。實測確認過：目標被蓋住時，腳本看得到按鈕，
    點擊卻跑去蓋在上面的那個 App。所以每次點之前都要檢查。

    回傳擋住的視窗描述（list），空的代表沒被擋、可以安全點。
    """
    gx = win["x"] + px / scale
    gy = win["y"] + py / scale
    blockers = []
    for w in find_windows(min_size=50):      # 由上而下排序
        if w["wid"] == win["wid"]:
            break                            # 到自己了，上面的都檢查完了
        if not (w["x"] <= gx <= w["x"] + w["w"]
                and w["y"] <= gy <= w["y"] + w["h"]):
            continue
        if passes_through(w, gx, gy):
            continue
        blockers.append(f"{w['owner']}/{w['title'] or '(無標題)'}")
    return blockers


# 通知橫幅出現在螢幕右上角，大約 370x100 點。這裡抓寬一點當安全邊界。
BANNER_W, BANNER_H = 460, 260


def passes_through(w, gx, gy):
    """這個視窗雖然蓋住了該點，但點擊其實穿得過去嗎？

    有通知時，macOS 會把 Notification Center 這個視窗的範圍報成整個螢幕
    （實測是 0,0 1920x1080），但實際上只有右上角那塊橫幅會接走點擊，
    其餘位置都是穿透的。實測對照：

        沒有通知   covered_by 說沒被擋   點擊生效
        通知跳出   covered_by 說被擋     點擊仍然生效  <- 誤判

    不修的話，通知顯示的那幾秒會白白跳過；通知若是「提醒」樣式不會自動
    消失，就會一路空轉到逾時、整個程式結束。

    只放行這一種視窗。像 Cmd+Shift+5 的截圖工具（owner 是 Screenshot）
    同樣是全螢幕覆蓋層，但它**真的會攔截**所有滑鼠輸入，必須照擋。
    """
    if w["owner"] != "Notification Center":
        return False
    # 落在右上角橫幅範圍內就當真的被擋，其餘位置視為穿透
    in_banner = (gx >= w["x"] + w["w"] - BANNER_W
                 and gy <= w["y"] + BANNER_H)
    return not in_banner


def click_front(win, px, py, scale=1.0):
    """把遊戲帶到前景再點，點完立刻把焦點還給原本的 App。

    這是備案。平常用 click_bg 就夠（不搶焦點），但實際掛機時遇過
    背景點擊完全不生效的情況 —— 畫面一直停在同一頁、點了二十次都沒反應，
    人回來手動點卻正常。把視窗帶到前景會讓 App 真的處理事件，
    代價是焦點短暫被搶走，所以只在連續點不動時才用。
    """
    import AppKit
    ws = AppKit.NSWorkspace.sharedWorkspace()
    prev = ws.frontmostApplication()
    app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(
        win["pid"])
    if app is not None:
        app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
        time.sleep(0.25)
    out = click_bg(win, px, py, scale)
    time.sleep(0.15)
    if prev is not None and app is not None and prev.processIdentifier() != win["pid"]:
        prev.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps)
    return out


def click_bg(win, px, py, scale=1.0, restore_cursor=True):
    """點視窗內的某個位置。(px, py) 是『截圖像素』座標。

    實測結論（見 README）：
      * CGEventPostToPid 對滑鼠事件完全無效，前景背景都一樣，不能用。
      * 全域 CGEventPost 可以點中背景視窗，而且**不會把它拉到前景**，
        鍵盤焦點留在使用者正在用的 App。唯一代價是游標會瞬移過去，
        所以點完立刻把游標移回原位，整個過程約 150ms。
    """
    before = cursor_pos() if restore_cursor else None
    gx = win["x"] + px / scale
    gy = win["y"] + py / scale
    pos = Quartz.CGPointMake(gx, gy)
    for kind in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
        ev = Quartz.CGEventCreateMouseEvent(
            None, kind, pos, Quartz.kCGMouseButtonLeft)
        Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGMouseEventClickState, 1)
        Quartz.CGEventPost(Quartz.kCGSessionEventTap, ev)
        time.sleep(0.03)
    if before is not None:
        Quartz.CGWarpMouseCursorPosition(before)
        # 瞬移游標後 macOS 會把真的滑鼠移動擋掉約 0.25 秒，使用者會覺得
        # 滑鼠每隔一下就卡住、跳一下。重新綁定滑鼠和游標可以馬上解除。
        try:
            Quartz.CGAssociateMouseAndMouseCursorPosition(True)
        except Exception:   # noqa: BLE001 — 舊版 macOS 沒有也不影響點擊
            pass
    return int(gx), int(gy)


def drag(win, p0, p1, scale=1.0, steps=14, duration=0.35, hold=0.08,
         restore_cursor=True):
    """從 p0 拖到 p1（截圖像素座標），合成棋子、把棋子拖進倉庫都靠它。

    跟 click_bg 一樣走全域 CGEventPost，遊戲不用在前景。
    按下 → 一路送「拖曳中」事件 → 放開。只送起點和終點的話，
    很多遊戲會當成點兩下而不是拖曳，所以中間要有路徑。
    落點常跑掉時（她用 AI 操作時遇過），把 duration 拉長、steps 加多。
    整段大約 duration + 0.2 秒，期間游標會被借走，結束後放回原位。
    """
    before = cursor_pos() if restore_cursor else None

    def glob(p):
        return (win["x"] + p[0] / scale, win["y"] + p[1] / scale)

    (ax, ay), (bx, by) = glob(p0), glob(p1)

    def post(kind, x, y):
        ev = Quartz.CGEventCreateMouseEvent(
            None, kind, Quartz.CGPointMake(x, y), Quartz.kCGMouseButtonLeft)
        Quartz.CGEventSetIntegerValueField(ev, Quartz.kCGMouseEventClickState, 1)
        Quartz.CGEventPost(Quartz.kCGSessionEventTap, ev)

    post(Quartz.kCGEventMouseMoved, ax, ay)
    time.sleep(0.02)
    post(Quartz.kCGEventLeftMouseDown, ax, ay)
    time.sleep(hold)
    for i in range(1, steps + 1):
        t = i / steps
        t = t * t * (3 - 2 * t)                 # 起步和收尾慢一點，比較像手指
        post(Quartz.kCGEventLeftMouseDragged, ax + (bx - ax) * t, ay + (by - ay) * t)
        time.sleep(duration / steps)
    time.sleep(hold)
    post(Quartz.kCGEventLeftMouseUp, bx, by)
    time.sleep(0.03)
    if before is not None:
        Quartz.CGWarpMouseCursorPosition(before)
        try:
            Quartz.CGAssociateMouseAndMouseCursorPosition(True)
        except Exception:   # noqa: BLE001
            pass
    return (int(ax), int(ay)), (int(bx), int(by))


def screens():
    """每個螢幕的可用範圍（扣掉選單列和 Dock），全域座標、單位是點。

    回傳 [(left, top, width, height, 縮放倍數)]。NSScreen 的座標原點在主螢幕
    左下角、y 往上；CGEvent 的原點在左上角、y 往下，這裡換成後者。
    """
    import AppKit
    out = []
    lst = AppKit.NSScreen.screens() or []
    if not lst:
        return out
    main_h = lst[0].frame().size.height
    for s in lst:
        vf = s.visibleFrame()
        out.append((vf.origin.x, main_h - (vf.origin.y + vf.size.height),
                    vf.size.width, vf.size.height, float(s.backingScaleFactor())))
    return out


def on_screen(gx, gy, margin=0.0):
    """全域座標 (gx, gy) 在不在某個螢幕的可用範圍內，離邊緣至少 margin 點。

    視窗下緣超出螢幕或被 Dock 蓋住時，點擊會落到 Dock 或別的地方。
    """
    sc = screens()
    if not sc:
        return True                          # 讀不到螢幕資訊就不擋（交給遮擋檢查）
    return any(l + margin <= gx <= l + w - margin and t + margin <= gy <= t + h - margin
               for l, t, w, h, _ in sc)


def mouse_down():
    """使用者現在有沒有按著滑鼠左鍵（觸控板按下也算）。"""
    return bool(Quartz.CGEventSourceButtonState(
        Quartz.kCGEventSourceStateHIDSystemState, Quartz.kCGMouseButtonLeft))

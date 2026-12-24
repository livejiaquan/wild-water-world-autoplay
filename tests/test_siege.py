"""城戰畫面判讀的測試。所有測試圖都是從實際遊戲錄影擷取的。

預期答案是放大畫面逐列目視核對過的，不是程式自己說了算。
最重要的是最後一欄：**只有真的完好的艦隊才能被判成可以出征**。

    ./waterbot/.venv/bin/python tests/test_siege.py
"""
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "waterbot"))

import siege   # noqa: E402
import siege_vs   # noqa: E402

FIX = os.path.join(HERE, "fixtures", "siege")
fails = []


def check(name, got, want):
    ok = got == want
    print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {got}")
    if not ok:
        print(f"        預期 {want}")
        fails.append(name)


def decision(f):
    if f.needs_repair:
        return "修"
    if f.ready:
        return "派"
    return "等"


# 檔名 -> 每一列 (狀態, 倒數秒數, 是否已勾選, 決定)
FLEETS = {
    # 第一支剛回來受損（耐久一半、有維修鈕）；第二支行軍中；第三支駐防
    "fleets_repair_needed": [("idle", None, True, "修"),
                             ("timer", 20, False, "等"),
                             ("garrison", None, False, "等")],
    # 第一支維修中（扳手倒數）；第二支修好空閒、耐久滿；第三支行軍中
    "fleets_idle_full":     [("timer", 100, False, "等"),
                             ("idle", None, True, "派"),
                             ("timer", 33, False, "等")],
    # 第三支空閒且耐久滿、已勾選 —— 影片裡這一支接著就被派出去了
    "fleets_selected_idle": [("timer", 34, False, "等"),
                             ("garrison", None, False, "等"),
                             ("idle", None, True, "派")],
    "fleets_all_timers":    [("timer", 18, False, "等"),
                             ("timer", 38, False, "等"),
                             ("timer", 17, False, "等")],
    "fleets_in_battle":     [("timer", None, False, "等"),
                             ("timer", None, False, "等"),
                             ("battle", None, False, "等")],
    # 維修後勾選被清掉，按出征跳「未選擇任何艦隊」
    "fleets_none_selected": [("timer", 51, False, "等"),
                             ("garrison", None, False, "等"),
                             ("timer", 40, False, "等")],
}

for name, rows in FLEETS.items():
    print(f"\n── {name} ──")
    s = siege.read(cv2.imread(os.path.join(FIX, name + ".jpg")))
    check("畫面種類", s.kind, "fleets")
    check("讀到三支艦隊", len(s.fleets), 3)
    check("找到出征鈕", s.send_at is not None, True)
    for f, (st, timer, sel, dec) in zip(s.fleets, rows):
        tag = f"#{f.index}"
        check(f"{tag} 狀態", f.status, st)
        if timer is not None:
            check(f"{tag} 倒數秒數", f.timer, timer)
        check(f"{tag} 已勾選", f.selected, sel)
        check(f"{tag} 決定（修/派/等）", decision(f), dec)

s = siege.read(cv2.imread(os.path.join(FIX, "fleets_none_selected.jpg")))
check("\n讀到「未選擇任何艦隊」提示", bool(s.toast), True)

print("\n── 城市彈窗 ──")
s = siege.read(cv2.imread(os.path.join(FIX, "city_popup.jpg")))
check("畫面種類", s.kind, "city")
check("標題是堡壘F2", siege.same_target(s.city, "防守堡壘F2"), True)
check("四顆鈕都找到", sorted(s.buttons), sorted(["集結", "徵募", "守軍", "前往"]))

print("\n── 地圖左側目標清單 ──")
s = siege.read(cv2.imread(os.path.join(FIX, "map_target_list.jpg")))
check("畫面種類", s.kind, "map")
for want in ("防守堡壘F2", "防守堡壘E1", "防守營地E0", "進攻營地F0"):
    hit = siege.find_target(s, want)
    check(f"找得到「{want}」", bool(hit), True)
check("不會把 F2 當成 E1", siege.find_target(s, "防守堡壘F2")[0] != "防守堡壘EI", True)

print("\n── 鏡頭已經在城市上時，點正中央而不是清單 ──")
s = siege.read(cv2.imread(os.path.join(FIX, "map_target_list.jpg")))
a = siege.plan(s, "防守堡壘F2", camera_on_city=True, center_tries=0)
w, h = s.size
check("點正中央", (a.kind, a.at), ("tap", (int(0.50 * w), int(0.51 * h))))
a = siege.plan(s, "防守堡壘F2", camera_on_city=True, center_tries=siege.CENTER_TRIES)
check("正中央試太多次就退回點清單", a.why.startswith("點左側目標"), True)
a = siege.plan(s, "防守堡壘F2", camera_on_city=False)
check("鏡頭不在城市上時點清單", a.why.startswith("點左側目標"), True)
a = siege.plan(s, None, camera_on_city=False, centre_only=True)
check("點中央模式：不管鏡頭狀態都點正中央", a.at, (int(0.50 * w), int(0.51 * h)))
s = siege.read(cv2.imread(os.path.join(FIX, "city_popup.jpg")))
a = siege.plan(s, None, centre_only=True)
check("沒指定目標：彈窗直接按前往", a.why.endswith("按前往"), True)
a = siege.plan(s, "防守堡壘E1", centre_only=True)
check("指定目標但彈窗是別的城：不按前往", a.kind, "reset")


print("\n── 低解析度實機錄影（IMG_8939，444x960）出問題的畫面 ──")
# 這些都是第一版判錯的畫面，每一個都對應一個修正
LOWRES = [
    ("lowres_send_one", "tap", "出征",
     "第 3 支空閒＋勾選＋耐久 1.00，該出征"),
    ("lowres_status_flicker", None, None,
     "第 3 支狀態讀成「空開中」。舊版當成讀不到、把它取消勾選；不能取消"),
    ("lowres_three_damaged", "tap", "第 1 支受損，按維修",
     "三支都受損；第 3 支狀態讀成「空開中」但看得到維修鈕，也要算受損"),
    ("lowres_all_ready", "tap", "第 2 支完好空閒",
     "三支都修好，這一幀只有第 1 支勾著。舊版把第 1 支（讀成「空開中」）"
     "誤判成沒準備好、連取消 5 次；正確是接著勾第 2 支"),
    ("lowres_reward", "tap", "獎勵畫面，點空白處關掉",
     "「恭喜獲得 鑽石×60」是拿到的；舊版看到鑽石就停止"),
    ("lowres_title_truncated", None, None,
     "標題讀成「堡壘F」。舊版當成開錯城市；應該再看一次，不能 reset"),
]
for name, kind, why, note in LOWRES:
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    from ocr import ocr as _ocr
    items = _ocr(img)
    h = img.shape[0]
    mid = [i for i in items if 0.12 * h < i[2] < 0.84 * h and "系統" not in i[0]]
    a = siege.plan(siege.read(img, items), "防守堡壘F2", mid)
    print(f"   ({note})")
    if name == "lowres_status_flicker":
        check(name + " 不可以取消勾選", "取消勾選" in a.why, False)
        check(name + " 也不可以停止", a.kind == "stop", False)
    elif name == "lowres_title_truncated":
        check(name + " 不可以判成開錯城市", a.kind == "reset", False)
    else:
        check(name, (a.kind, a.why.startswith(why)), (kind, True))
    if name == "lowres_all_ready":
        s3 = siege.read(img, items)
        check("   三支都判成可以出征", [f.ready for f in s3.fleets], [True, True, True])
    if name == "lowres_three_damaged":
        s3 = siege.read(img, items)
        check("   三支都判成需要維修", [f.needs_repair for f in s3.fleets],
              [True, True, True])

print("\n── 清單前綴漏讀（實測「防守堡壘F2」被讀成「堡壘F2」）──")
s = siege.SiegeScreen("map", targets={"堡壘F2": (10, 10), "防守堡壘E1": (10, 50)})
check("「堡壘F2」仍找得到防守堡壘F2", bool(siege.find_target(s, "防守堡壘F2")), True)
s = siege.SiegeScreen("map", targets={"進攻堡壘F2": (10, 10)})
check("前綴讀到而且不同（進攻 vs 防守），不能算", siege.find_target(s, "防守堡壘F2"), None)

print("\n── 「鑽石」本身不等於要花錢 ──")
check("獎勵上的鑽石不停", siege.plan(siege.SiegeScreen("unknown"), "防守堡壘F2",
                                    [("鑽石", 1, 1, 1.0)]).kind == "stop", False)
check("「花費 50 鑽石」不點", siege.plan(siege.SiegeScreen("unknown"), "防守堡壘F2",
                                    [("花費50鑽石", 1, 1, 1.0)]).kind, "hold")
check("「加速」不點", siege.plan(siege.SiegeScreen("unknown"), "防守堡壘F2",
                                [("加速", 1, 1, 1.0)]).kind, "hold")

print("\n── 「恭喜獲得」上的加速器（12/16 城戰因此整場停掉）──")
rw = siege.SiegeScreen("reward", close_at=(300, 900), size=(600, 1000))
gift = [("恭喜擭得", 300, 170, 1.0), ("加速器", 150, 410, 1.0), ("鑽石", 150, 580, 1.0)]
check("獎勵畫面有加速器 → 點空白處關掉", siege.plan(rw, None, gift).kind, "tap")
check("別的畫面單獨出現「加速器」也不算要花錢",
      siege.plan(siege.SiegeScreen("unknown"), None, [("加速器", 1, 1, 1.0)]).kind == "hold",
      False)
check("「購買加速器」還是不點",
      siege.plan(siege.SiegeScreen("unknown"), None, [("購買加速器", 1, 1, 1.0)]).kind, "hold")
check("「加速器加速」還是不點（拿掉道具名稱後還有「加速」）",
      siege.plan(siege.SiegeScreen("unknown"), None, [("加速器加速", 1, 1, 1.0)]).kind, "hold")
check("獎勵畫面還是會因為帳號被擠掉而停",
      siege.plan(rw, None, [("您的帳號在其他設備登入", 1, 1, 1.0)]).kind, "stop")
check("地圖上出現要花錢的字（例如玩家名字）→ 不點、不收工",
      siege.plan(siege.SiegeScreen("map", size=(600, 1000)), None,
                 [("加速王", 300, 500, 1.0)]).kind, "hold")

print("\n── 協定裡的提示（汽油不足、帳號被擠掉、操作太頻繁）──")
u = siege.SiegeScreen("fleets")
check("汽油不足要停", siege.plan(u, None, [("汽油不足", 1, 1, 1.0)]).kind, "stop")
check("艦隊視窗出現耐久不足 → 不停（交給維修流程）",
      siege.plan(u, None, [("耐久不足", 1, 1, 1.0)]).kind == "stop", False)
check("別的畫面出現耐久不足 → 等一下，不收工",
      siege.plan(siege.SiegeScreen("map", size=(600, 1000)), None,
                 [("艦隊耐久不足", 1, 1, 1.0)]).kind, "wait")
f = siege.Fleet(1, 0, "idle", low=True)
check("寫著耐久不足的艦隊不派", f.ready, False)
check("寫著耐久不足、已勾選 → 算確定沒準備好", f.surely_not_ready, True)
fl = siege.SiegeScreen("fleets", fleets=[
    siege.Fleet(1, 0, "unknown", repair_at=(50, 60), low=True),
    siege.Fleet(2, 0, "idle", tap_at=(10, 20))], send_at=(5, 5))
a = siege.plan(fl, None, [("耐久不足", 1, 1, 1.0)])
check("耐久不足的那支有維修鈕 → 按維修", (a.kind, a.at), ("tap", (50, 60)))
check("其他設備登入要停",
      siege.plan(u, None, [("您的帳號在其他設備登入", 1, 1, 1.0)]).kind, "stop")
a = siege.plan(u, None, [("操作過於頻繁", 1, 1, 1.0)])
check("操作頻繁先等", (a.kind, a.seconds >= 10), ("wait", True))

print("\n── 讀不到「維修」兩個字時，靠顏色也要找到維修鈕 ──")
# 使用者回報：畫面上明明有維修鈕，程式卻說「空閒・耐久沒滿」不去修。
# 這裡故意把 OCR 讀到的「修」字全部丟掉，模擬那台電腦的情況。
from ocr import ocr as _real_ocr


def blind_ocr(img, *a, **k):
    return [i for i in _real_ocr(img, *a, **k) if "修" not in i[0]]


# (畫面, 每一列是否應該判成要維修)
BLIND = {
    "fleets_repair_needed":  [True, False, False],
    "lowres_three_damaged":  [True, True, True],
    "fleets_idle_full":      [False, False, False],   # 第 2 支空閒、耐久滿、有勾選外框
    "fleets_selected_idle":  [False, False, False],   # 第 3 支同上
    "lowres_all_ready":      [False, False, False],
    "lowres_send_one":       [False, False, False],
    "fleets_all_timers":     [False, False, False],   # 倒數列有藍色 >> 鈕，絕不能當成維修
}
for name, want in BLIND.items():
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    sc = siege.read(img, ocr_fn=blind_ocr)
    got = [f.needs_repair for f in sc.fleets]
    how = [f.repair_by or "-" for f in sc.fleets]
    check(f"{name} 要維修 {how}", got, want)

print("\n── 比較寬的視窗（使用者的 Mac 是 0.58，錄影是 0.46）──")
# 使用者回報滿耐久被判成「耐久沒滿」：位置是用視窗比例算的，寬視窗下全偏掉。
# 這裡把畫面左右補邊撐到 0.58，判斷、勾選、點擊位置都要跟原本一樣。
def pillar(img, aspect=0.578):
    h, w = img.shape[:2]
    pad = (int(h * aspect) - w) // 2
    return cv2.copyMakeBorder(img, 0, 0, pad, pad, cv2.BORDER_CONSTANT,
                              value=(20, 20, 20)), pad


def summary(sc):
    return [("修" if f.needs_repair else "派" if f.ready else "等", f.selected)
            for f in sc.fleets]


for name in ("fleets_repair_needed", "fleets_idle_full", "fleets_selected_idle",
             "lowres_all_ready", "lowres_three_damaged", "fleets_all_timers"):
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    base = siege.read(img)
    wide_img, pad = pillar(img)
    wide = siege.read(wide_img)
    blind_wide = siege.read(wide_img, ocr_fn=blind_ocr)
    check(f"{name} 寬視窗判斷一樣", summary(wide), summary(base))
    check(f"{name} 寬視窗＋讀不到維修字也一樣", summary(blind_wide), summary(base))
    drift = max(abs(b.tap_at[0] - pad - a.tap_at[0]) + abs(b.tap_at[1] - a.tap_at[1])
                for a, b in zip(base.fleets, wide.fleets))
    check(f"{name} 點擊位置偏差 <= 4px", drift <= 4, True)

print("\n── 點中央模式的實機畫面（IMG_8939）──")
# 城市爭奪戰面板也寫著「城戰進行中」，舊版當成地圖、一直點正中央。
for name in ("lowres_war_panel", "lowres_war_panel2"):
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    sc = siege.read(img, want_list=False)
    a = siege.plan(sc, None, centre_only=True)
    h, w = img.shape[:2]
    check(f"{name} 認成面板", sc.kind, "panel")
    # 右上角紅色 ✕ 目視在 (0.88, 0.20)
    check(f"{name} 找到右上角 ✕",
          abs(sc.close_at[0] / w - 0.88) < 0.03 and abs(sc.close_at[1] / h - 0.20) < 0.03, True)
    # 面板1 有可以領的在線獎勵寶箱，先點寶箱（細節在 test_online_reward.py）
    want = "城戰在線獎勵可以領了，點寶箱" if name == "lowres_war_panel" else \
        "城市爭奪戰面板，按右上角 ✕ 關掉"
    check(f"{name} 的動作", a.why, want)
# 地圖左下角「我的艦隊」那一排：有一支空閒中才去點城市（平常留在地圖上看戰況）
for name, want in (("lowres_map_on_city", ["timer", "idle", "timer"]),
                   ("map_target_list", ["timer", "timer", "garrison"])):
    sc = siege.read(cv2.imread(os.path.join(FIX, name + ".jpg")), want_list=False)
    check(f"{name} 左下角三支艦隊的狀態", sc.map_fleets, want)
    a = siege.plan(sc, None, centre_only=True, stay_on_map=True, may_open="idle" in want)
    check(f"{name} 有空閒才點城市", a.kind, "tap" if "idle" in want else "wait")
# 選擇艦隊視窗右上角的白色 ✕（目視在 0.95, 0.23）；沒有能派能修的就按它回地圖
for name in ("fleets_all_timers", "fleets_in_battle", "lowres_status_flicker"):
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    sc = siege.read(img)
    h, w = img.shape[:2]
    check(f"{name} 找到艦隊視窗的 ✕", sc.close_at is not None
          and abs(sc.close_at[0] / w - 0.95) < 0.02 and abs(sc.close_at[1] / h - 0.23) < 0.02, True)
a = siege.plan(siege.read(cv2.imread(os.path.join(FIX, "fleets_all_timers.jpg"))), None,
               stay_on_map=True)
check("三支都在倒數 → 按 ✕ 回地圖", (a.kind, a.why.endswith("按 ✕ 回地圖")), ("tap", True))
a = siege.plan(siege.read(cv2.imread(os.path.join(FIX, "fleets_all_timers.jpg"))), None)
check("沒開「留在地圖」時照舊在視窗裡等", a.kind, "wait")
sc = siege.read(cv2.imread(os.path.join(FIX, "fleets_repair_needed.jpg")))
a = siege.plan(sc, None, stay_on_map=True)
check("有要維修的 → 先按維修，不是關視窗", "維修" in a.why, True)

print("\n── 跑馬燈蓋住「選擇艦隊」標題（她 12/24）：靠「遠征艦隊」那幾列認出來 ──")
img = cv2.imread(os.path.join(FIX, "fleets_banner_title.jpg"))
sc = siege.read(img)
check("認得出艦隊視窗", sc.kind, "fleets")
check("三支的倒數", [f.timer for f in sc.fleets], [10, 7, 11])
check("找到出征鈕", sc.send_at is not None, True)
a = siege.plan(sc, None, stay_on_map=True)
check("三支都在倒數 → 按 ✕ 回地圖", a.why.endswith("按 ✕ 回地圖"), True)
check("✕ 的位置（目視 764, 189）", sc.close_at is not None
      and abs(sc.close_at[0] - 764) < 12 and abs(sc.close_at[1] - 189) < 12, True)


def no_title_ocr(img, *a, **k):
    return [i for i in _real_ocr(img, *a, **k) if "選擇艦隊" not in i[0]]


for name in FLEETS:             # 每一張艦隊視窗都把標題拿掉，判斷和 ✕ 要跟原本一樣
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    base, bare = siege.read(img), siege.read(img, ocr_fn=no_title_ocr)
    check(f"{name} 沒有標題也判斷一樣", (bare.kind, summary(bare)), ("fleets", summary(base)))
    check(f"{name} 沒有標題時 ✕ 偏差 <= 8px", bare.close_at is not None and
          max(abs(p - q) for p, q in zip(bare.close_at, base.close_at)) <= 8, True)
W0, H0 = 900, 1200
row = [("遠征艦隊", 340, 270, 1.0), ("遠征艦隊", 340, 470, 1.0)]
blank = np.zeros((H0, W0, 3), np.uint8)
for label, items in (("只有一列", row[:1] + [("出征", 580, 940, 1.0)]),
                     ("沒有出征也沒有艦隊詳情", row),
                     ("沒有對齊", [row[0], ("遠征艦隊", 600, 470, 1.0), ("出征", 580, 940, 1.0)])):
    check(f"{label} → 不算艦隊視窗", siege.read(blank, items, ocr_fn=lambda *a: []).kind, "unknown")
sc = siege.read(blank, row + [("出征", 580, 940, 1.0)], ocr_fn=lambda *a: [])
check("算艦隊視窗，但那裡沒有白色的 ✕ 就不點", (sc.kind, sc.close_at), ("fleets", None))

print("\n── 用 VS 推算城市位置（正中央點不開時的備援）──")
# (名牌, 城市本體) 的目視位置
for name, label, body in (("map_vs_F7", (411, 661), (411, 705)),
                          ("map_vs_crowded", (470, 655), (470, 705)),
                          ("lowres_map_on_city", (222, 488), (222, 520)),
                          ("map_target_list", (307, 870), (307, 920))):
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    got = siege_vs.city_points(img, siege.CITY_CENTER)
    tol = 0.02 * img.shape[0]
    check(f"{name} 名牌和城市本體 {got}", got is not None and all(
        abs(p - q) <= tol for g, want in zip(got, (label, body)) for p, q in zip(g, want)), True)
for f in sorted(os.listdir(FIX)):
    if "map_" not in f:
        check(f"{f} 沒有 VS", siege_vs.find_vs(cv2.imread(os.path.join(FIX, f)), siege.CITY_CENTER), None)
img = cv2.imread(os.path.join(FIX, "map_vs_F7.jpg"))
far = np.roll(img, -int(0.13 * img.shape[0]), axis=0)      # 城市被推到上面去：可能是別座城
check("離中央太遠的不點", (siege_vs.find_vs(far, siege.CITY_CENTER) is not None,
                      siege_vs.city_points(far, siege.CITY_CENTER)), (True, None))

# 鏡頭停在城市上：點的位置要落在「堡壘F2」標籤上（OCR 量到 0.49, 0.51）
img = cv2.imread(os.path.join(FIX, "lowres_map_on_city.jpg"))
sc = siege.read(img, want_list=False)
a = siege.plan(sc, None, centre_only=True)
h, w = img.shape[:2]
check("鏡頭在城市上：認成地圖", sc.kind, "map")
check("點的位置離城市標籤 < 3% 畫面",
      abs(a.at[0] / w - 0.49) < 0.03 and abs(a.at[1] / h - 0.51) < 0.03, True)
s2 = siege.SiegeScreen("city", city="堡壘F2", buttons={"進攻": (100, 900)})
check("敵城只有「進攻」鈕也會按", siege.plan(s2, None, centre_only=True).at, (100, 900))

print("\n── 敵方城市彈窗：下方是「進攻」不是「前往」──")
import numpy as np   # noqa: E402
W, H = 600, 1000
blank = np.zeros((H, W, 3), np.uint8)


def fake(*texts):
    """(字, x 比例, y 比例) -> OCR 結果"""
    return [(t, int(x * W), int(y * H), 1.0) for t, x, y in texts]


MAP = ("城戰進行中", 0.5, 0.08)
ROW = [("集結", 0.3, 0.66), ("進攻", 0.7, 0.66)]
s = siege.read(blank, fake(MAP, *ROW), ocr_fn=lambda *a, **k: [])
check("沒讀到標題、下排有進攻 → 城市彈窗", s.kind, "city")
a = siege.plan(s, None, centre_only=True)
check("→ 按進攻", (a.kind, a.at), ("tap", (int(0.7 * W), int(0.66 * H) - int(0.033 * H))))
a = siege.plan(s, "進攻營地F0", centre_only=True)
check("有指定目標、標題讀不到 → 先不按（交給讀不清楚的備案）", a.kind, "wait")
s = siege.read(blank, fake(MAP, ("进攻", 0.7, 0.66)), ocr_fn=lambda *a, **k: [])
check("簡體「进攻」也認得", siege.go_button(s)[0] if s.kind == "city" else None, "進攻")

s = siege.read(blank, fake(("城市：", 0.4, 0.40), *ROW), ocr_fn=lambda *a, **k: [])
s.city = "進攻營地F0"           # 假裝標題讀到了
a = siege.plan(s, None, centre_only=True)
check("有標題的敵方彈窗 → 按進攻", (a.kind, a.at), ("tap", (int(0.7 * W), int(0.66 * H) - int(0.033 * H))))

for name, texts in [
        ("左側清單的「進攻營地F0」", [MAP, ("進攻營地F0", 0.1, 0.6)]),
        ("清單裡只有「進攻」兩字（x 太左）", [MAP, ("進攻", 0.1, 0.6)]),
        ("最下面聊天室的「進攻」", [MAP, ("進攻", 0.5, 0.92)]),
        ("正中央的城市標籤", [MAP, ("進攻", 0.5, 0.51)]),
        ("聊天裡的長句", [MAP, ("我們去進攻吧", 0.5, 0.7)])]:
    s = siege.read(blank, fake(*texts), ocr_fn=lambda *a, **k: [])
    check(f"{name} 不算彈窗", s.kind, "map")
s = siege.read(blank, fake(("城市爭奪戰", 0.5, 0.25), ("進攻", 0.6, 0.7)),
               ocr_fn=lambda *a, **k: [])
check("城市爭奪戰面板裡的「進攻」字樣 → 還是面板", s.kind, "panel")
s = siege.read(blank, fake(("城市：", 0.4, 0.40), ("前往", 0.7, 0.66), ("進攻", 0.5, 0.7)),
               ocr_fn=lambda *a, **k: [])
check("前往和進攻都有 → 前往優先", siege.go_button(s)[0], "前往")

print("\n── 代號正規化（OCR 會把 1 讀成 I、0 讀成 O）──")
check("EI = E1", siege.same_target("防守堡壘EI", "防守堡壘E1"), True)
check("FO = F0", siege.same_target("進攻營地FO", "進攻營地F0"), True)
check("堡量 = 堡壘（形近字）", siege.same_target("堡量F2", "防守堡壘F2"), True)
check("F2 ≠ E2", siege.same_target("防守堡壘F2", "防守堡壘E2"), False)
check("堡壘 ≠ 營地", siege.same_target("防守堡壘F2", "防守營地F2"), False)

print("\n── 城市類型不只堡壘、營地：哨塔、要塞也要認得 ──")
for text, want in [("防守堡壘F2", ("防守", "堡壘", "F2")), ("哨塔J8", (None, "哨塔", "J8")),
                   ("要塞F6", (None, "要塞", "F6")), ("進攻哨塔J8", ("進攻", "哨塔", "J8")),
                   ("城市J8", None), ("防守F2", None)]:
    check(f"split_target({text})", siege.split_target(text), want)
check("哨塔J8 和左側清單的「進攻哨塔J8」是同一座", siege.same_target("哨塔J8", "進攻哨塔J8"), True)
check("哨塔J8 和堡壘J8 不是同一座", siege.same_target("哨塔J8", "堡壘J8"), False)

# 她 12/11 的實機截圖：標題「城市：哨塔J8」讀得很清楚，以前卻一直說「標題沒讀清楚」
from ocr import ocr   # noqa: E402
img = cv2.imread(os.path.join(FIX, "city_popup_sentry_J8.jpg"))
s = siege.read(img, ocr(img), want_list=False)
check("實機截圖：哨塔J8 的彈窗讀得到城市名稱", (s.kind, s.city), ("city", "哨塔J8"))

print("\n── 她 12/22 的實機截圖：小視窗開著，程式卻說叫不出來、沒按前往 ──")
# 跑馬燈蓋住標題，舊版當成地圖一直點正中央；營地F9 那座城的「前往」疊在地圖的
# 「7級工廠」上，讀成「z往」「7往」，舊版一直等「還沒完全出現」。
# 四顆鈕的圓圈中心目視在 x = 401 / 551 / 698 / 847、y = 1446，半徑約 57。
for name, city in (("popup_banner_F8", None), ("popup_banner_F9", None),
                   ("popup_merged_labels_F8", None), ("popup_go_overlap_F9", "營地F9")):
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    s = siege.read(img, ocr(img), want_list=False)
    check(f"{name} 認成城市彈窗", (s.kind, s.city), ("city", city))
    a = siege.plan(s, None, centre_only=True, stay_on_map=True, may_open=True)
    check(f"{name} 按前往", (a.kind, a.why.endswith("按前往")), ("tap", True))
    check(f"{name} 點在圓圈裡（離中心 < 40）",
          a.at is not None and np.hypot(a.at[0] - 847, a.at[1] - 1446) < 40, True)

POPUP = [("集結", 0.32, 0.81), ("徵募", 0.44, 0.81), ("守軍", 0.56, 0.81)]
no_ocr = lambda *a, **k: []   # noqa: E731
s = siege.read(blank, fake(MAP, *POPUP), ocr_fn=no_ocr)
check("沒標題、讀到集結／徵募／守軍 → 城市彈窗", s.kind, "city")
a = siege.plan(s, None, centre_only=True)
check("第四顆讀不到 → 不猜位置，先不點", a.kind, "wait")
check("→ 說得出是讀不到按鈕", "讀不到「前往」" in a.why, True)
s = siege.read(blank, fake(MAP, *POPUP), ocr_fn=lambda *a, **k: [("前往", 100, 100, 1.0)])
check("整張讀不到、放大那一格讀到 → 按前往", siege.go_button(s)[0] if siege.go_button(s) else None, "前往")
for label in ("宣戰", "取消宣戰", "宣戰往"):
    s = siege.read(blank, fake(MAP, *POPUP, (label, 0.68, 0.81)),
                   ocr_fn=lambda *a, **k: [(label, 100, 100, 1.0)])
    check(f"第四顆是「{label}」→ 不按", siege.go_button(s), None)
for name, texts in [("只有一個「守軍」", [MAP, ("守軍", 0.56, 0.81)]),
                    ("不在同一排", [MAP, ("集結", 0.32, 0.60), ("守軍", 0.56, 0.81)]),
                    ("聊天室", [MAP, ("集結", 0.32, 0.90), ("守軍", 0.56, 0.90)])]:
    s = siege.read(blank, fake(*texts), ocr_fn=no_ocr)
    check(f"{name} 不算彈窗", s.kind, "map")
s = siege.read(blank, fake(("城市：", 0.4, 0.30), *POPUP, ("快前往F8", 0.4, 0.92)), ocr_fn=no_ocr)
check("聊天室的「前往」不會被當成按鈕", siege.go_button(s), None)

print("\n── 不按前往的時候，要說出真正的原因 ──")
s = siege.SiegeScreen("city", city="營地F9", buttons={"前往": (1, 1)}, size=(W, H))
a = siege.plan(s, None, centre_only=True, stay_on_map=True, may_open=False)
check("看不到我的艦隊 → 不說「沒有空閒的艦隊」", ("沒有空閒" in a.why, a.kind), (False, "wait"))
s.map_fleets = ["timer", "garrison"]
a = siege.plan(s, None, centre_only=True, stay_on_map=True, may_open=False)
check("看得到而且都在忙 → 說沒有空閒的艦隊", "沒有空閒的艦隊" in a.why, True)
s = siege.SiegeScreen("map", size=(W, H))
a = siege.plan(s, None, centre_only=True, stay_on_map=True, may_open=False)
check("地圖上讀不到我的艦隊 → 不說「沒有空閒的艦隊」", ("沒有空閒" in a.why, a.kind), (False, "wait"))

print()
if fails:
    print(f"{len(fails)} 個失敗：")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("全部通過。")

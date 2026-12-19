"""裝備廠鍛造的測試。測試圖是她 12/20 錄影裡擷取的（國際服繁中、鍛造等級 50）。

預期答案是放大畫面目視核對過的。最重要的是：鍛造中只等、不點；
「快速兌換」勾起來就不做；材料不夠一份就不按開始鍛造。

    ./waterbot/.venv/bin/python tests/test_forge.py
"""
import os
import sys

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "waterbot"))

import forge                       # noqa: E402
from forge import Card, View       # noqa: E402
from forge_bot import too_close    # noqa: E402
from ocr import ocr                # noqa: E402

FIX = os.path.join(HERE, "fixtures", "forge")
ALL = ["槍械", "防具", "兵刃"]
fails = []


def check(name, got, want):
    ok = got == want
    print(f"[{'ok  ' if ok else 'FAIL'}] {name}: {got}")
    if not ok:
        print(f"        預期 {want}")
        fails.append(name)


def load(name):
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    items = ocr(img)
    return img, items, forge.read(img, items)


# ---- 真實畫面 ----------------------------------------------------------
img, items, v = load("idle_blue")
check("鍛造畫面：認得出來", v.kind, "idle")
check("鍛造畫面：分頁", v.tab, "槍械")
check("鍛造畫面：藍紫橙三張卡（紅卡 0/800 是紅字，有時讀不到，不檢查）",
      [(c.tier, c.have, c.need) for c in v.cards][:3],
      [("藍", 1262, 40), ("紫", 736, 160), ("橙", 1083, 400)])
check("鍛造畫面：選中藍色 1262", (v.selected.tier, v.selected.have), ("藍", 1262))
check("鍛造畫面：快速兌換沒勾", v.quick, "off")
check("鍛造畫面：金幣 1.66M", v.gold, 1_660_000)
check("鍛造畫面：三個分頁都找得到", sorted(v.tabs), sorted(ALL))
step = forge.plan(v, ALL)
check("鍛造畫面：下一步按開始鍛造", (step.kind, step.at), ("tap", v.start))
check("開始鍛造的位置旁邊沒有不能碰的字", too_close(step.at, items, v.unit), None)

# 合成：在同一張圖的方框裡畫一個勾（沒有真的勾起來的截圖，先用畫的）
tick = img.copy()
q = next(i for i in items if "快速兌換" in i[0])
u = v.unit
x0, y = int(q[1] - 75 * u), q[2]
cv2.line(tick, (x0, y), (x0 + int(10 * u), y + int(12 * u)), (60, 180, 60), max(3, int(5 * u)))
cv2.line(tick, (x0 + int(10 * u), y + int(12 * u)), (x0 + int(30 * u), y - int(15 * u)),
         (60, 180, 60), max(3, int(5 * u)))
vt = forge.read(tick, items)
check("（合成）快速兌換打勾 → 看得出來", vt.quick, "on")
check("（合成）快速兌換打勾 → 不做", forge.plan(vt, ALL).kind, "stop")

img, items, v = load("forging")
check("鍛造中：認得出來", (v.kind, v.timer), ("forging", 1))
check("鍛造中：只等，不點", forge.plan(v, ALL).kind, "wait")
speed = next(i for i in items if forge.norm(i[0]) == "加速")
check("加速按鈕上 → 不能點", too_close((speed[1], speed[2]), items, v.unit), "加速")

img, items, v = load("reward")
step = forge.plan(v, ALL)
check("恭喜獲得：點「點擊空白區域關閉」", (v.kind, step.kind), ("reward", "tap"))

# 材料列的「576/160」被讀成「576/1C」：靠表定時間 02:00:00 認出是紫色
img, items, v = load("idle_purple_bar_misread")
check("材料列讀錯：還是認得出選中紫色 576", (v.selected.tier, v.selected.have), ("紫", 576))
check("材料列讀錯：金幣用表上的 10K", forge.plan(v, ALL).why, "開始鍛造 紫色槍械（576/160，10,000 金幣）")

img, items, v = load("idle_purple_card_hidden")
step = forge.plan(v, ALL)
check("選中的紫卡被選取框蓋住讀不到：照樣做紫色，不會跳去點藍卡",
      step.why.startswith("開始鍛造 紫色"), True)

# ---- 點之前重讀那一小塊 -------------------------------------------------
from forge_bot import still_there   # noqa: E402
img, items, v = load("idle_blue")
start = forge.plan(v, ALL)
fimg = cv2.imread(os.path.join(FIX, "forging.jpg"))
rimg, ritems, rv = load("reward")
close = forge.plan(rv, ALL)
check("點之前確認：開始鍛造還在 → 可以點", still_there(img, start, v.unit)[0], True)
check("點之前確認：同一個位置變成加速 → 不點", still_there(fimg, start, v.unit)[0], False)
check("點之前確認：恭喜獲得還在 → 可以點", still_there(rimg, close, rv.unit)[0], True)
check("點之前確認：恭喜獲得已經關了（那裡是開始鍛造）→ 不點", still_there(img, close, v.unit)[0], False)
purple = next(c for c in v.cards if c.tier == "紫")
card = forge.Step("tap", purple.at, "選紫", label=f"{purple.have}/{purple.need}")
check("點之前確認：紫卡的數字還在 → 可以點", still_there(img, card, v.unit)[0], True)

# ---- 規則（用造出來的 View）----------------------------------------------
def idle(tab="槍械", cards=(), tier="藍", have=1262, gold=1_660_000, quick="off"):
    return View(kind="idle", tab=tab, tabs={t: (i * 100, 0) for i, t in enumerate(ALL)},
                cards=list(cards), tier=tier, have=have, start=(500, 900), gold=gold, quick=quick)


blue = Card("藍", 1262, 40, (100, 500))
purple_low = Card("紫", 100, 160, (200, 500))
orange = Card("橙", 1083, 400, (300, 500))

v = idle(cards=[Card("藍", 30, 40, (100, 500)), purple_low, orange], tier="藍", have=30)
step = forge.plan(v, ALL)
check("選中的不夠 → 點下一張夠的（橙）", (step.kind, step.at), ("tap", orange.at))
v = idle(cards=[Card("藍", 30, 40, (100, 500)), purple_low], tier="藍", have=30)
check("這分頁都不夠 → 做完", forge.plan(v, ALL).kind, "done")
v = idle(cards=[blue, orange], tier="藍", have=1262)
check("只做紫色時，藍、橙夠也不做", forge.plan(v, ALL, tiers=("紫",)).kind, "done")
v = idle(tab="槍械", cards=[blue])
step = forge.plan(v, ["防具", "兵刃"])
check("槍械做完 → 切到防具", (step.kind, step.at), ("tap", (100, 0)))
check("全部做完 → 收工", forge.plan(idle(cards=[blue]), []).kind, "stop")
v = idle(cards=[blue, orange], tier="橙", have=1083, gold=150_000)
check("金幣 15 萬、橙要 10 萬、要留 10 萬 → 停", forge.plan(v, ALL, keep_gold=100_000).kind, "stop")
check("金幣 15 萬、橙要 10 萬、不留 → 做", forge.plan(v, ALL).kind, "tap")
v = idle(cards=[blue], gold=None)
check("這張讀不到金幣 → 用之前讀到的", forge.plan(v, ALL, gold=1_000_000).kind, "tap")
check("從來沒讀到金幣 → 等", forge.plan(v, ALL).kind, "wait")
check("快速兌換看不清 → 等，不按", forge.plan(idle(cards=[blue], quick="?"), ALL).kind, "wait")
v = idle(cards=[blue])
v.halt = "不足"
check("畫面上有「不足」→ 停", forge.plan(v, ALL).kind, "stop")
v = View(kind="forging", timer=3600)
check("倒數一小時（等級低）→ 睡一分鐘再看，不點", (forge.plan(v, ALL).kind, forge.plan(v, ALL).seconds),
      ("wait", 60))
check("「加速器」是道具名，不算要停的字",
      forge.read(cv2.imread(os.path.join(FIX, "reward.jpg")), [("獲得 加速器×3", 10, 10, 1.0)]).halt, "")
check("「已滿級」是正常畫面，不算「已滿」", forge.read(
    cv2.imread(os.path.join(FIX, "reward.jpg")), [("鍛造等級50", 10, 10, 1.0), ("已滿級", 50, 10, 1.0)]).halt, "")
check("數字：1.66M / L.66M / 10K / 2000", [forge.number(s) for s in ("1.66M", "L.66M", "10K", "2000")],
      [1_660_000, 1_660_000, 10_000, 2000])

print()
if fails:
    print(f"{len(fails)} 個失敗：")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print("全部通過。")

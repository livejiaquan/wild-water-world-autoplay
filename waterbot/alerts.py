"""通知：Mac 右上角的通知，加上（有設定的話）手機上的 ntfy 推播。

要通知什麼、送到哪裡，記在 out/notify.json，介面的「通知」分頁可以改：

    {"mac": true, "phone": true, "topic": "waterbot-xxxx",
     "events": {"stuck": true, "error": true, "done": true, "energy": true}}

手機那邊：裝 ntfy app（iOS / Android 都有），訂閱同一個頻道名稱就會收到。
ntfy.sh 的頻道是公開的，知道名字的人都看得到，所以頻道名稱用亂碼。
"""
import json
import os
import secrets
import subprocess
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "out", "notify.json")
LEGACY_TOPIC = os.path.join(HERE, "ntfy_topic.txt")   # 舊版手動建的頻道檔，還是認得
SERVER = "https://ntfy.sh/"

# 可以分開開關的通知種類：(代號, 介面上的說明)
EVENTS = (
    ("stuck", "卡住、需要你處理"),
    ("error", "程式出錯停下來"),
    ("done", "自動收工時的摘要"),
    ("energy", "工坊體力用完／回滿"),
)
DEFAULTS = {"mac": True, "phone": False, "topic": "",
            "events": {k: True for k, _ in EVENTS}}


def load():
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        with open(CONFIG, encoding="utf-8") as f:
            saved = json.load(f)
        if not isinstance(saved, dict):         # 檔案被改壞了：當成沒設定過，不要讓程式停掉
            raise ValueError("notify.json 不是設定")
        cfg.update({k: v for k, v in saved.items() if k in ("mac", "phone", "topic")})
        if isinstance(saved.get("events"), dict):
            cfg["events"].update(saved["events"])
    except (OSError, ValueError):
        # 還沒用介面設定過：沿用舊的 ntfy_topic.txt / WATERBOT_NTFY
        topic = os.environ.get("WATERBOT_NTFY", "").strip()
        if not topic and os.path.exists(LEGACY_TOPIC):
            with open(LEGACY_TOPIC, encoding="utf-8") as f:
                topic = f.read().strip()
        if topic:
            cfg.update(phone=True, topic=topic)
    return cfg


def save(cfg):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    tmp = CONFIG + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CONFIG)


def new_topic():
    """產生一個別人猜不到的頻道名稱。"""
    return "waterbot-" + secrets.token_hex(6)


def mac(title, msg):
    try:
        subprocess.run(
            ["osascript", "-e",
             f'display notification {json.dumps(msg)} with title {json.dumps(title)}'],
            capture_output=True, timeout=5)
    except Exception:            # noqa: BLE001 — 通知失敗不該影響主流程
        pass


def phone(topic, title, msg):
    """回傳 True 送出了，或失敗原因字串。"""
    body = json.dumps({"topic": topic, "title": title, "message": msg}).encode("utf-8")
    try:
        req = urllib.request.Request(SERVER, data=body,
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=8).read()
        return True
    except Exception as e:       # noqa: BLE001 — 通知失敗不影響主流程
        return f"{type(e).__name__}: {e}"


def send(kind, title, msg):
    """kind 是 EVENTS 裡的代號；"test" 一律送（自檢、介面的測試按鈕用）。

    回傳手機那邊的結果：None 沒開手機通知（或這種通知關掉了）、True 送出了、字串是失敗原因。
    """
    try:
        cfg = load()
        if kind != "test" and not cfg["events"].get(kind, True):
            return None
        if cfg.get("mac", True):
            mac(title, msg)
        topic = str(cfg.get("topic") or "").strip()
        if not (cfg.get("phone") and topic):
            return None
        return phone(topic, title, msg)
    except Exception as e:       # noqa: BLE001 — 三支主程式都直接呼叫這裡，通知出錯不能讓它們停掉
        return f"{type(e).__name__}: {e}"

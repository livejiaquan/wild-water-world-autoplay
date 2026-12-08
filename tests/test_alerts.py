"""通知設定：分類開關、Mac／手機開關、舊的 ntfy_topic.txt 還認得。不真的送出去。

    ./waterbot/.venv/bin/python tests/test_alerts.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "waterbot"))
import alerts  # noqa: E402

tmp = tempfile.mkdtemp()
alerts.CONFIG = os.path.join(tmp, "out", "notify.json")
alerts.LEGACY_TOPIC = os.path.join(tmp, "ntfy_topic.txt")
os.environ.pop("WATERBOT_NTFY", None)
sent = []
alerts.mac = lambda t, m: sent.append(("mac", m))
alerts.phone = lambda topic, t, m: sent.append(("phone", topic, m)) or True


def check(name, ok):
    print(("✅" if ok else "❌"), name)
    if not ok:
        sys.exit(1)


# 什麼都沒設定：只有 Mac，每一種都通知
check("預設只送 Mac", alerts.send("stuck", "t", "a") is None and sent == [("mac", "a")])

# 舊版的 ntfy_topic.txt：手機自動打開
with open(alerts.LEGACY_TOPIC, "w", encoding="utf-8") as f:
    f.write("waterbot-old\n")
sent.clear()
check("舊的頻道檔還認得", alerts.send("error", "t", "b") is True
      and ("phone", "waterbot-old", "b") in sent)

# 介面存過設定之後，以設定為準；關掉的種類不送
cfg = alerts.load()
cfg.update(mac=False, phone=True, topic="waterbot-new")
cfg["events"]["done"] = False
alerts.save(cfg)
sent.clear()
check("關掉的種類不送", alerts.send("done", "t", "c") is None and sent == [])
check("其他種類照送、只送手機", alerts.send("stuck", "t", "d") is True
      and sent == [("phone", "waterbot-new", "d")])
sent.clear()
check("測試通知不管開關都送", alerts.send("test", "t", "e") is True and len(sent) == 1)

# 手機開著但頻道是空的：不送手機
cfg["topic"] = ""
alerts.save(cfg)
sent.clear()
check("沒有頻道名稱不送手機", alerts.send("stuck", "t", "f") is None and sent == [])

# 設定檔被改壞（是 JSON 但不是設定）：當成沒設定過，照樣送 Mac，不能讓主程式停掉
for bad in ("[]", '"hello"', '{"events": 3, "topic": 5, "phone": true}'):
    with open(alerts.CONFIG, "w", encoding="utf-8") as f:
        f.write(bad)
    sent.clear()
    res = alerts.send("stuck", "t", "g")
    check(f"設定檔壞掉（{bad[:12]}）也不會出錯", ("mac", "g") in sent and not isinstance(res, Exception))

check("頻道名稱猜不到", alerts.new_topic() != alerts.new_topic())
print("全部通過。")

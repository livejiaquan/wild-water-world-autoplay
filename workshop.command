#!/bin/bash
# 雙擊開始家園工坊自動合成。
cd "$(dirname "$0")" || exit 1
BOLD=$'\033[1m'; OFF=$'\033[0m'

if [ ! -x waterbot/.venv/bin/python ]; then
    echo "還沒安裝。請先雙擊 install.command。"
    echo; echo "按 Enter 關閉視窗。"; read -r; exit 1
fi

clear
echo "${BOLD}瘋狂水世界 家園工坊自動合成${OFF}"
echo
echo "開始前，遊戲停在家園工坊的棋盤（看得到上面的訂單和整個棋盤）。"
echo
echo "  1  只看不點：確認程式看得懂畫面（第一次先跑這個）"
echo "  2  試跑：會點棋子和訂單來認東西，說它下一步想做什麼，但不合成、不生產"
echo "  3  正式跑：交單、合成、生產，體力用完會通知"
echo "  4  只合成和交單，不點生產器（不花體力）"
echo
read -r -p "選哪一個（1–4）：" pick
echo
case "$pick" in
    1) ./waterbot/.venv/bin/python waterbot/workshop_bot.py --look
       open waterbot/out/workshop/look.png 2>/dev/null ;;
    2) ./waterbot/.venv/bin/python waterbot/workshop_bot.py --dry-run ;;
    3) ./waterbot/.venv/bin/python waterbot/workshop_bot.py ;;
    4) ./waterbot/.venv/bin/python waterbot/workshop_bot.py --no-generate ;;
    *) echo "沒有這個選項。" ;;
esac

echo
echo "紀錄在 waterbot/out/workshop/run.log，出問題的截圖在 waterbot/out/workshop/shots。"
echo "按 Enter 關閉視窗。"
read -r

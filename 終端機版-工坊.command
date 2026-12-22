#!/bin/bash
# 雙擊開始家園工坊自動合成。
cd "$(dirname "$0")" || exit 1
BOLD=$'\033[1m'; OFF=$'\033[0m'

if [ ! -x waterbot/.venv/bin/python ]; then
    echo "還沒安裝。請先雙擊 第一次安裝.command。"
    echo; echo "按 Enter 關閉視窗。"; read -r; exit 1
fi

clear
echo "${BOLD}瘋狂水世界 家園工坊自動合成${OFF}"
echo
echo "開始前，遊戲停在家園工坊的棋盤（看得到上面的訂單和整個棋盤），"
echo
echo "  1  只看不點：開工前自檢，確認程式看得懂畫面、不會點錯（第一次先跑這個）"
echo "  2  試跑：會點棋子和訂單來認東西，說它下一步想做什麼，但不生產、不交單"
echo "  3  正式跑：生產、合成、交單，體力用完會通知"
echo "  4  不生產：只交單、收家園幣、開箱子（不花體力）"
echo
read -r -p "選哪一個（1–4）：" pick
echo
MERGE=()
case "$pick" in 2|3|4)
    echo "合成方式（工坊左下角齒輪裡的開關要跟選的一樣，不一樣會停下來說）："
    echo "  1  自動：「自動合成棋子」「自動提交需求」都打開。比較快，合成和交單讓遊戲做"
    echo "  2  手動：兩個都關掉。比較省體力，程式自己拖，做好的東西不會被合掉"
    echo
    read -r -p "選哪一個（1–2，直接按 Enter 是自動）：" how
    echo
    [ "$how" = 2 ] && MERGE=(--drag) ;;
esac
case "$pick" in
    1) ./waterbot/.venv/bin/python waterbot/workshop_bot.py --look
       open waterbot/out/workshop/look.png 2>/dev/null ;;
    2) ./waterbot/.venv/bin/python waterbot/workshop_bot.py --dry-run "${MERGE[@]}" ;;
    3) ./waterbot/.venv/bin/python waterbot/workshop_bot.py "${MERGE[@]}" ;;
    4) ./waterbot/.venv/bin/python waterbot/workshop_bot.py --no-generate "${MERGE[@]}" ;;
    *) echo "沒有這個選項。" ;;
esac

echo
echo "每次的紀錄存在 waterbot/out/workshop/紀錄（留最近 30 次）；要回報問題時，把那次日期時間的 zip 用 AirDrop 傳給開發者就好。"
echo "按 Enter 關閉視窗。"
read -r

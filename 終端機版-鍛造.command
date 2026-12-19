#!/bin/bash
# 雙擊開始裝備廠自動鍛造。
cd "$(dirname "$0")" || exit 1
BOLD=$'\033[1m'; OFF=$'\033[0m'

if [ ! -x waterbot/.venv/bin/python ]; then
    echo "還沒安裝。請先雙擊 第一次安裝.command。"
    echo; echo "按 Enter 關閉視窗。"; read -r; exit 1
fi

clear
echo "${BOLD}瘋狂水世界 裝備廠自動鍛造${OFF}"
echo
echo "開始前，遊戲停在裝備廠的鍛造畫面（看得到「開始鍛造」）。"
echo "槍械、防具、兵刃依序做，每種材料做到不夠一份為止。"
echo "不按加速、不勾快速兌換、不按兌換，通用材料一個都不用。"
echo
echo "  1  只看不點：讀一次畫面，說它看到什麼、下一步想做什麼（第一次先跑這個）"
echo "  2  試跑：說它想做什麼，走到要按「開始鍛造」就停，一下都不點"
echo "  3  正式跑：做到材料用完"
echo
read -r -p "選哪一個（1–3）：" pick
echo
case "$pick" in
    1) ./waterbot/.venv/bin/python waterbot/forge_bot.py --look ;;
    2) ./waterbot/.venv/bin/python waterbot/forge_bot.py --dry-run ;;
    3) ./waterbot/.venv/bin/python waterbot/forge_bot.py ;;
    *) echo "沒有這個選項。" ;;
esac

echo
echo "按 Enter 關閉視窗。"
read -r

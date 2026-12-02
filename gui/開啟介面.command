#!/bin/bash
# 雙擊打開圖形介面（刷關、城戰、通關紀錄都在裡面）。
cd "$(dirname "$0")/.." || exit 1

if [ ! -x waterbot/.venv/bin/python ]; then
    echo "還沒安裝。請先雙擊主資料夾裡的 install.command。"
    echo; echo "按 Enter 關閉視窗。"; read -r; exit 1
fi

if ! ./waterbot/.venv/bin/python -c "import tkinter" 2>/dev/null; then
    echo "這台電腦的 Python 沒有附介面元件（tkinter），介面開不起來。"
    echo "原本的 start.command、citywar.command 還是可以照常用。"
    echo "請把這個畫面截圖回報。"
    echo; echo "按 Enter 關閉視窗。"; read -r; exit 1
fi

# 介面大小：1.0 是原本的大小，0.8 是預設（小一點）。想再小改 0.7，想大一點改 0.9。
export WATERBOT_UI_SCALE="${WATERBOT_UI_SCALE:-0.8}"

# 介面開起來後這個終端機視窗就不用看了，可以縮到最小，但不要關。
./waterbot/.venv/bin/python gui/app.py

#!/bin/bash
# 雙擊打開圖形介面（刷關、城戰、工坊、紀錄、更新程式都在裡面）。平常只要點這個。
cd "$(dirname "$0")" || exit 1

# 啟動檔改成中文名之前的舊檔。新的都到齊了才拿掉，免得同一個功能有兩個檔、不知道點哪個。
# 只拿掉這七個啟動檔，紀錄和設定都不碰。
if [ -f 開啟介面.command ] && [ -f 更新程式.command ] && [ -f 第一次安裝.command ] \
   && [ -f 檢查環境.command ] && [ -f 終端機版-刷關.command ] \
   && [ -f 終端機版-城戰.command ] && [ -f 終端機版-工坊.command ]; then
    rm -f install.command update.command check.command start.command \
          citywar.command workshop.command gui/開啟介面.command
fi

if [ ! -x waterbot/.venv/bin/python ]; then
    echo "還沒安裝。請先雙擊 第一次安裝.command。"
    echo; echo "按 Enter 關閉視窗。"; read -r; exit 1
fi

if ! ./waterbot/.venv/bin/python -c "import tkinter" 2>/dev/null; then
    echo "這台電腦的 Python 沒有附介面元件（tkinter），介面開不起來。"
    echo "原本的 終端機版-刷關.command、終端機版-城戰.command 還是可以照常用。"
    echo "請把這個畫面截圖回報。"
    echo; echo "按 Enter 關閉視窗。"; read -r; exit 1
fi

# 介面開起來後這個終端機視窗就不用看了，可以縮到最小，但不要關。
# 關掉介面時，這個視窗會自己跟著關。
./waterbot/.venv/bin/python gui/app.py
rc=$?

# 介面出錯結束：視窗留著，錯誤訊息才看得到、能截圖回報。
if [ "$rc" -ne 0 ]; then
    echo
    echo "介面意外結束了（代碼 $rc）。請把這個畫面截圖回報。"
    echo; echo "按 Enter 關閉視窗。"; read -r; exit "$rc"
fi

# 正常關掉介面：等這個啟動檔結束後，請終端機關掉這一個視窗（其他終端機視窗不動）。
# 要等它結束才關，不然終端機會問「要終止正在執行的程式嗎」。
TTY="$(tty)"
nohup /bin/bash -c 'sleep 0.5; osascript -e "tell application \"Terminal\" to close (every window whose tty of selected tab is \"$1\")"' \
    _ "$TTY" </dev/null >/dev/null 2>&1 &
exit 0

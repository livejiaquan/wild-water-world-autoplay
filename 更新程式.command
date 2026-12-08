#!/bin/bash
# 雙擊這個檔案就會更新到最新版。不需要 git。
# 只換程式碼，不會動到已經裝好的環境，也不會刪掉你的通關紀錄。
cd "$(dirname "$0")" || exit 1

REPO="livejiaquan/wild-water-world-autoplay"
URL="https://github.com/$REPO/archive/refs/heads/main.tar.gz"

BOLD=$'\033[1m'; RED=$'\033[31m'; GRN=$'\033[32m'; OFF=$'\033[0m'
ok()  { printf "${GRN}✅ %s${OFF}\n" "$*"; }
die() { printf "${RED}❌ %s${OFF}\n" "$*"; printf "\n按 Enter 關閉視窗。\n"; read -r; exit 1; }

clear
printf "${BOLD}瘋狂水世界 — 更新程式${OFF}\n\n"

TMP="$(mktemp -d)" || die "無法建立暫存資料夾。"
trap 'rm -rf "$TMP"' EXIT

echo "正在下載最新版..."
curl -fsSL "$URL" | tar xz -C "$TMP" || die "下載失敗，請確認網路連線。"

SRC="$TMP/$(ls "$TMP" | head -1)"
[ -d "$SRC/waterbot" ] || die "下載的內容不對，請回報。"

echo "正在更新程式..."
# 只覆蓋程式碼。waterbot/.venv（已裝好的環境）和 waterbot/out（你的紀錄）
# 都不在複製範圍內，所以不會被動到。
cp "$SRC"/*.command "$SRC"/*.md "$SRC"/LICENSE . 2>/dev/null
cp "$SRC"/waterbot/*.py waterbot/ 2>/dev/null
mkdir -p tests
cp -R "$SRC"/tests/. tests/ 2>/dev/null
# 圖形介面（gui 資料夾）
if [ -d "$SRC/gui" ]; then
    mkdir -p gui
    cp -R "$SRC"/gui/. gui/ 2>/dev/null
fi
# 說明文件（docs 資料夾）
if [ -d "$SRC/docs" ]; then
    mkdir -p docs
    cp -R "$SRC"/docs/. docs/ 2>/dev/null
fi
chmod +x ./*.command 2>/dev/null

# 啟動檔改成中文名之前的舊檔。新的都到齊了才拿掉，免得同一個功能有兩個檔、不知道點哪個。
# 只拿掉這七個啟動檔，紀錄和設定都不碰。
if [ -f 開啟介面.command ] && [ -f 更新程式.command ] && [ -f 第一次安裝.command ] \
   && [ -f 檢查環境.command ] && [ -f 終端機版-刷關.command ] \
   && [ -f 終端機版-城戰.command ] && [ -f 終端機版-工坊.command ]; then
    rm -f install.command update.command check.command start.command \
          citywar.command workshop.command gui/開啟介面.command
fi

ok "更新完成"
echo
if [ -x waterbot/.venv/bin/python ]; then
    echo "環境還在，直接雙擊 ${BOLD}開啟介面.command${OFF} 就可以用。"
    if [ -f 通關紀錄.txt ] || [ -f waterbot/out/通關紀錄.txt ]; then
        echo "你的通關紀錄也還在。"
    fi
else
    echo "還沒安裝過環境，請先雙擊 ${BOLD}第一次安裝.command${OFF}。"
fi
echo
echo "按 Enter 關閉視窗。"
read -r

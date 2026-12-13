# 新版 QT 影片上傳與網站同步操作手冊（v2）

> 本流程專門處理 `D:\AI成品\qt新影片\資料\量產輸出\` 產出的新版水彩繪本影片，**不會動到舊版 2,709 支影片與 `/qt-video/`**。

---

## 1. Windows 端：打包成片到區網共用（略過 `_work` 暫存）

等 `qt新影片` 新約影片全部產出並 `verified` 後，在 Windows 執行：

```powershell
# 先試跑確認數量與大小（不複製檔案）
python D:\AI成品\qt新影片\程式\sync_to_lan.py --testament nt --dry-run

# 正式增量同步到 C:\區網共用\qt_v2_queue
python D:\AI成品\qt新影片\程式\sync_to_lan.py --testament nt
```

只會複製 `<id>.mp4`、`<id>_thumb.jpg`、`<id>_youtube.json` 三個必要檔（略過龐大的 `_work/` 暫存夾）。

---

## 2. Mac mini（192.168.68.231）：同步到家目錄並啟用排序滴傳

### 2.1 若 Mac 尚未掛載 Windows 共用夾
```bash
# 方式 A：如果桌面的「區網共用」已經能直接看到 qt_v2_queue 就可略過掛載
# 方式 B：用 SMB 掛載 Windows (192.168.68.230) 的 LANShare
bash ~/Desktop/區網共用/mac-connect.sh
```

### 2.2 更新 repo 並把影片拉進 Mac 家目錄（避開 macOS Desktop TCC 權限阻擋）
```bash
cd ~/qtproject
git pull --rebase --autostash origin main
bash tasks/mac-handover/pull_v2_from_win.sh
```

### 2.3 先檢查隊列順序與試傳 1 支（確認是從馬太福音第 1 章開始）
```bash
bash tasks/mac-handover/upload_mac_v2.sh --check
bash tasks/mac-handover/upload_mac_v2.sh
```

確認 YouTube 頻道已公開上架第 1 支、影片縮圖正常、且對應文章的「經文引文下方、`1.` 標題上方」已嵌入播放器後，再啟用每小時 `:05` 排程：

```bash
sed -e "s|__REPO__|${HOME}/qtproject|g" -e "s|__HOME__|${HOME}|g" \
  tasks/mac-handover/com.cmtc.qtupload.v2.plist > ~/Library/LaunchAgents/com.cmtc.qtupload.v2.plist

launchctl bootstrap "gui/$(id -u)" ~/Library/LaunchAgents/com.cmtc.qtupload.v2.plist
launchctl list | grep qtupload
```

---

## 3. 停用排程（全部傳完時）

```bash
launchctl bootout "gui/$(id -u)/com.cmtc.qtupload.v2"
```

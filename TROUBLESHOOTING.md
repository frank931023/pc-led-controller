# 故障排除

先找症狀，再照步驟查。會動實機的處理（Home、移動）照 [SOP.md](SOP.md) 做。

- [裝置、Pi 與健康監控](#裝置pi-與健康監控)
- [3D 房間與 setup 被拒絕](#3d-房間與-setup-被拒絕)
- [測試與開發環境](#測試與開發環境)

## 裝置、Pi 與健康監控

### 裝置顯示 🔴 Offline

1. Pi 和 PC 在同一個網路嗎？`ping <pi_host>`
2. Pi 上的容器在跑嗎？`sudo docker compose ps`
3. 連接埠 5000 被防火牆擋了嗎？在 Pi 上：`sudo ufw allow 5000`
4. 裝置設定的 IP 對嗎？在 Pi 上用 `hostname -I` 確認

### 裝置顯示 🟡 No Arduino

網路是通的，問題在 Pi 與 Arduino 之間。到那台 Pi 上查：

```bash
sudo docker compose logs -f      # 看 Serial 的錯誤訊息
ls -la /dev/tty*                 # Arduino 真的在嗎
curl http://localhost:5000/api/ping
```

也可以按 Devices 頁的 **Pi page ↗**，開那台 Pi 的唯讀網頁（`http://<Pi IP>:5000/`）看 Arduino 狀態、最近錯誤與指令紀錄。詳見 Pi 端 README 的「故障排除」。

### 顯示 🟢 Online，但車沒有動

綠燈代表指令有送到 Arduino 並收到 `OK`／`ERROR`，問題多半在韌體狀態或設定（指令紀錄裡看得到 Arduino 回的每一行）：

1. 紀錄顯示 **Error**，Arduino 的回應說看不懂指令：那台 Pi 的車種設錯了，按鈕跟韌體對不起來。
   檢查 inventory 的 `cart`（標題下小字、Pi page ↗ 開的 Pi 網頁的 Cart 欄位），改好重跑 Ansible
2. 紀錄顯示 **Out of range**（`Exceeded Max travel.`、`Range must be between …`）：目標超出校正行程或韌體範圍；**Not calibrated**：那一軸還沒校正，從 Custom command 送一次那一軸的校正指令（例如 `SXC`；錯誤訊息會寫是哪一個）。這是正常行為
3. Arduino 重開機（Pi 重開、重新部署、USB 拔插）之後，滑軌 / 旋轉 / 桌面要先 **Home** 才能用絕對位置移動；
   什麼都不會自動歸位：Devices 頁會先跳 **Axis not homed** 提醒，Live / ACQUA 會拒絕，都要自己按 Home
4. Camera lift 的升降只收 82 ~ 182 cm、桌面只收 725 ~ 775 mm，超出的值網頁不會送出

### 指令顯示 Busy

那台裝置正在跑另一個指令（可能是別的分頁、Home & park、ACQUA，或直接打 Pi API 的腳本）。等它結束即可；
清單上那台的圓點會轉圈，面板上的按鈕也會鎖住。

### Controls 顯示「Cannot load the controls from this Pi」

那台 Pi 的程式是舊版，還沒有 `/api/commands`。更新那台 Pi（`git pull && docker compose up -d --build`，
或重跑 Ansible）即可。

### 網頁跳出「API token required」

控制中心的 `.env` 設了 `API_TOKEN`。輸入同一個值，瀏覽器會記住；輸入錯誤時下次操作會再問一次。

### Health 顯示「Not linked to a monitoring agent」

這台被手動 **Unlink** 過，不會自動綁定。從下拉選單選 agent 按 **Link**，或按 **Auto-link** 恢復自動綁定。

### 同一台 Pi 在 Unlinked agents 一直出現

刪除裝置時勾了「從 Beszel 移除」，但那台 Pi 的 agent 還在跑，所以又重新註冊了。按 **Add** 重新加回來，
或在那台 Pi 上停用 agent（`.env` 拿掉 `COMPOSE_PROFILES=monitoring`，再 `docker compose up -d --remove-orphans`）。

### Health 顯示「No monitoring agent found」

1. 那台 Pi 的 `.env` 有 `COMPOSE_PROFILES=monitoring` 嗎？`docker compose ps` 應該看得到 `beszel-agent`
2. `docker compose logs beszel-agent` 要看到 `WebSocket connected`。連不上的話在 Pi 上
   `curl http://<PC IP>:8090` 試試——多半是 Windows 防火牆沒開 8090，或 `BESZEL_HUB_URL` 寫成 localhost
3. 連上了還是沒對應到：看裝置清單下方的 **Unlinked agents** 有沒有它——有的話，在 Health 區塊的下拉選單選它按
   **Link** 即可（之後就會一直記住）。根本原因通常是 Pi 的 `PI_ID` 跟這裡的 Device ID 不一樣

### Health 顯示「Beszel login failed」

`.env` 的 `BESZEL_EMAIL` / `BESZEL_PASSWORD` 跟 hub 裡的帳號不一致，多半是 hub 建好之後才改了 `.env`
（帳密只在第一次啟動時生效，見 [注意事項](README.md#注意事項)）。Beszel 網頁也會因此登不進去。

**不刪資料、把 hub 帳號改成 `.env` 的值**（PC 上執行，指令要跑幾十秒）：

```bash
# 1. 用 .env 的帳密建立 / 更新 hub 的超級管理員（Git Bash；PowerShell 不需要 MSYS_NO_PATHCONV=1）
set -a; . ./.env; set +a
MSYS_NO_PATHCONV=1 docker exec beszel /beszel superuser upsert "$BESZEL_EMAIL" "$BESZEL_PASSWORD"
```

2. 開 `http://localhost:8090/_/`，用剛才的帳密登入 PocketBase 管理後台 → **users** →
   點那個 admin 使用者，把 email 和 password 改成 `.env` 的值 → Save。
3. 回到 `http://localhost:8090` 用 `.env` 的帳密登入；控制中心 10 秒內會自動重新連上。

**如果還沒有任何 Pi 接上、不在乎歷史資料**，也可以直接重建：`docker compose down`、刪掉 `beszel_data/`、
`docker compose up -d`。hub 會用 `.env` 的帳密重新建立帳號——但 `KEY` 與 token 會換新，已經設定過的 Pi
要再跑一次 `ansible-playbook site.yml`（手動設定的 Pi 重新貼一次 **⚙** 給的四行）。

### 網頁打不開

```bash
docker compose ps                # 容器在跑嗎
docker compose logs              # 有錯誤嗎
```

`HOST_PORT`（預設 5001）或 `BESZEL_PORT`（預設 8090）被別的程式佔用的話，改 `.env` 換一個埠。

### 改了程式或網頁，但畫面沒變

Dockerfile 是 `COPY . .`，程式、`templates/`、`static/` 是 build 時**烤進 image** 的（只有 `data/` 是掛載的）：

```bash
docker compose up -d --build
```

直接用 `python app.py` 跑時，非 debug 模式下 Flask 會快取模板，一樣要重啟。（Docker 裡是 gunicorn。）
JS/CSS 網址帶有版本號，重啟後瀏覽器一定會拿到新檔案，不需要清快取。

## 3D 房間與 setup 被拒絕

Apply（和 ACQUA 的移動作業）在動任何一軸之前把整個 setup 檢查完；被拒絕時**沒有任何東西動過**，訊息下面會列出每一個原因。
檢查的順序見 [ARCHITECTURE.md](ARCHITECTURE.md#一個-setup-怎麼走完)。

| 訊息開頭 | 狀態碼 | 意思與處理 |
|---|---|---|
| `The setup has invalid axes` | 400 | 某軸不存在、不是數字、超出行程或韌體範圍。照列出的範圍改 setup |
| `Some axes are not measured on the real rig yet` | 503 | 那根軸在 `rig_survey.json` 還有 estimated 的點，實機不動它。量好後在 Settings 輸入 |
| `Another setup is still moving` | 409 | 等它結束，或在工作視窗按 Stop |
| `Some devices cannot move right now` | 503 / 409 | 用到的 Pi 不在線（503）或正在跑別的指令（409）。看 Devices 頁那台的燈號 |
| `Some axes are not homed since their Arduino last restarted` | 409 | 列出的車先 Home（不會自動 Home），再按一次 Apply |
| `The setup breaks the order of the carts` | 400 | 順序規則（例如 Front table ≥ HAT ≥ Rear table）在最後或途中某一步不成立。`on the way` 表示途中：先把擋路的車移開，或改 setup |
| `Where every cart is must be known before anything moves` | 409 | 列出的車有軸位置不知道（例如 `Cart B: Z not known`）。按 Check all positions（不會動）；還是不知道的就 Home 那台車或動那一軸一次 |
| `The order of the carts cannot be checked` | 409 | 規則裡某台車的位置不知道：Home 它或按 Check all positions |
| `The setup cannot keep a cart facing the carts it gets closer to` | 400 | HAT 需要先轉才不會背對靠近的桌子，但它在不能轉的地方（靠牆），或要同時面向兩邊。先把 HAT 移離牆邊 |
| `Which way the carts face cannot be checked` | 409 | HAT 的位置或角度不知道：Home 它 |
| `The axis table is not usable` | 503 | `mcc/rig_survey.json` 讀不進來或格式錯。訊息會說哪一行哪一欄；改好不用重啟 |

### ACQUA 送不進來 / ⚙ 收不到回報

| 現象 | 原因與處理 |
|---|---|
| ACQUA 拿到 `503 ACQUA is not set up on the control center` | 控制中心的 ⚙ 還沒存 IP 和 Token（或 PC 欄被清空）。存好就生效，不用重啟 |
| ACQUA 拿到 `401 Missing or wrong token` | 兩邊的 Token 不一樣。ACQUA ⚙ 的 Token 要跟控制中心 ⚙ 存的同一個（不是 `.env` 的 `API_TOKEN`） |
| ACQUA 拿到 `404 No setup "…"` | 控制中心沒有這個 id 或名稱的 setup（大小寫不分）。範例用 id，例如 `teams-v5-01` |
| 測試腳本全部失敗、log 寫 HTTP 503 | 同第一列：腳本用 ⚙ 的 Token，先設定 ACQUA |
| ⚙ Reports 寫 `not delivered: ConnectionError` | ACQUA 那台沒在聽區網：它的 `.env` 要 `ACQUA_WEB_HOST=0.0.0.0` 並重開；或 ⚙ 的 IP 填錯；或防火牆擋 5000 |
| ⚙ Reports 寫 `HTTP 401` | ACQUA 那邊的 Token 跟這邊不一樣 |
| ACQUA 一直是 `queued`、然後 `aborted: No one pressed Run…` | ⚙ 的 Ask before running 開著，沒人在控制中心按 Run。開著 Devices 頁或 3D 房間就會跳 modal；要全自動就取消勾選 |
| 3D 房間 / 腳本回 `Another setup is waiting for someone to press Run` | ACQUA 的作業在等 Run / Cancel：先回答那個 modal |

回報送不到不影響作業：ACQUA 仍以每秒輪詢為準。只看來源 IP 擋不住別人：Docker Desktop 把每個連線的來源都改成 `172.17.0.1`，所以靠 Token。

### 3D 房間的位置跟現場不一樣

控制中心只知道它送過的指令和 Check all positions 的回答。車在斷電時被推過、或從 Pi 本機網頁動過，位置就不準：
按 **Check all positions**，還是不對就 Home 那台。

### Settings 存不進去

伺服器檢查過才寫檔。紅字會說哪個值不合理（超出房間、韌體範圍、從錯的牆量、喇叭疊法不成立）。
有 setup 正在動時也不能改（409）。

## 測試與開發環境

### `python scripts/check.py` 說某個工具 is not installed

`pip install -r requirements-dev.txt`；JS 檢查要 Node.js 18 以上。少了工具那一步就算失敗：沒跑的檢查不算通過。

### coverage 低於門檻

`coverage report` 列出每個檔案；`htmlcov/index.html` 標出沒跑到的行。補測試，不要調低 `scripts/check.py` 的 `FAIL_UNDER`。

### e2e 出現 `UnicodeEncodeError: 'cp950' codec`

Windows 的主控台編碼。用 `python e2e/run_all.py` 跑（它會設 `PYTHONIOENCODING=utf-8`），或自己先 `set PYTHONIOENCODING=utf-8`。

### e2e 卡住或說 port 被佔用

每支腳本在 5095–5098 開自己的伺服器，同時只能跑一份 `run_all.py`。上一次被中斷留下的 `python -c "import app..."` 程序要先關掉。

### 改了 `mcc/rig_survey.json` 之後測試壞了

測試不該依賴機台數字。如果是 `test_bundled_survey.py` 壞：新檔案的結構跟 `tests/rig_survey_sample.json` 不一樣，或某個值不合理（例如點不在直線上），
照訊息修檔案。其他測試壞了是測試的問題，回報；不要把新量的數字抄進測試。

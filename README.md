# Motion Control Center

多台 Raspberry Pi + Arduino 控制系統的 **PC 端**：用一個網頁統一控制所有裝置的 X/Y/Z 滑台、旋轉、傾角，
並透過內建的 [Beszel](https://github.com/henrygd/beszel) 監看每台 Pi 的 CPU、記憶體、溫度等健康狀態。

**目錄**

1. [系統架構](#系統架構)
2. [快速開始](#快速開始)
3. [網頁操作](#網頁操作)
4. [Pi 健康監控（Beszel）](#pi-健康監控beszel)
5. [設定（.env）](#設定env)
6. [資料存放](#資料存放)
7. [API 端點](#api-端點)
8. [用 Ansible 部署多台 Pi](#用-ansible-部署多台-pi)
9. [測試](#測試)
10. [故障排除](#故障排除)
11. [設計備註與已知限制](#設計備註與已知限制)
12. [相關文件](#相關文件)

---

## 系統架構

```
PC (Windows / Linux / Mac) ── docker compose up -d 一次啟動兩個容器
├── Motion Control Center (Flask, port 5001)   ← 這個專案
│     ├── 網頁介面（Devices 頁 + Monitoring 頁）
│     ├── REST API
│     ├── 背景狀態輪詢（每 5 秒）
│     └── 背景健康同步 + 告警（每 10 秒）
└── Beszel hub (port 8090)                     ← 健康資料的收集與儲存（不需要打開它的網頁）
          │ HTTP（控制指令）                          ▲ WebSocket（agent 主動連進來）
          ├──────► Raspberry Pi #1 (Flask, port 5000) ──Serial──► Arduino
          │          └── beszel-agent（選用）─────────┘
          └──────► Raspberry Pi #2 (Flask, port 5000) ──Serial──► Arduino
                     └── beszel-agent（選用）
```

- 控制指令：PC → Pi（HTTP）→ Arduino（Serial）。Pi 端程式在 `../pi-arduino-connection-test-0717/`。
- 健康資料：每台 Pi 的 beszel-agent **主動**連到 PC 上的 hub，控制中心再從 hub 讀取，
  所有畫面（數值、圖表、容器、告警）都在控制中心裡，用同一套風格，不用登入或切換到 Beszel。

### 程式結構

```
app.py                  進入點（Docker 用 gunicorn app:app；開發用 python app.py）
mcc/                    應用程式本體
  __init__.py             create_app()：建立 Flask app、註冊路由、API token 檢查、錯誤處理
  config.py               所有環境變數設定（.env）集中在這裡
  services.py             所有路由共用的長駐物件（裝置清單、狀態監控、健康同步、告警、3D 房間）
  dispatch.py             送一個韌體指令（指令 API 和 setup 工作共用：同一把鎖、同樣更新歸位狀態）
  positions.py            Check all positions：問一台每一軸在哪裡（只送位置查詢），回答位置 = 已 Home，並記進控制中心
  room/                   3D 房間與 setup 工作
    axes.py                 軸對應表（RoomConfig）、單位換算、韌體回應判斷
    state.py                歸位 / 位置狀態（RoomState）、模擬設定與假裝位置（Simulation）
    jobs.py                 setup 工作（Room）：送出前全部檢查（歸位、順序規則…）、一次一軸、一台車的 Home、停止、模擬的手動回報
    runners.py              一軸怎麼走：實機（RigRunner）或模擬（SimulatedRunner）
    survey.py               實測機台：讀 rig_survey.json，建出軸對應表，韌體數值 ↔ 房間絕對座標（cm）；追蹤點、喇叭疊法，3D 房間改的數字直接寫回 mcc/rig_survey.json（原地寫、保留排版和換行）
    keypoints.py            每台車的關鍵點在房間哪裡（x, y, z cm）：跟 3D 房間算的一樣（追蹤點、喇叭 1–8 正面中心、桌面）
    review.py               檢查一個 setup 在現在量的機台上會不會被拒絕、關鍵點跟存的時候比移動了多少（列 setup 時每次都跑）
  rig_survey.json         實測機台：房間尺寸、每台車量到的位置（cm）、規則。所有現場數字只寫在這裡（3D 房間的 Settings 直接改這份，git diff 看得到）
  scripts/                測試腳本（沒有 Pi 也能測整條 ACQUA → 控制中心）
    runner.py               一次跑一個、記錄 log、可停止；跑完把模擬設定還原
    acqua.py                假的 ACQUA：照 ACQUA 的 HttpCrane 送 POST、每秒輪詢
    catalog.py              腳本本身（一個函式一個，用 @script 註冊）
  setups.py               存好的 setup（data/setups/）與內建範例（setup_library/），含 overlays
  setup_library/          內建範例 setup（唯讀）：MS Teams V5 的 14 個 test setup
  inventory.py            讀 deploy/ansible/inventory.yml = 裝置清單（ID、名稱、車種、IP、port），檔案一改就重讀
  devices.py              inventory 的 Pi + 網頁上設的東西（data/device_settings.json：顯示名稱、停車位置、監控綁定）
  speakers.py             Camera lift cart 的 8 顆喇叭：編號、每顆要送的 SXML / SXMR + ESP
  monitor.py              背景狀態輪詢 + 「每台裝置同時只跑一個指令」的鎖
  pi_client.py            呼叫 Pi 的 HTTP（錯誤統一轉成 PiError，附帶它代表的裝置狀態）
  beszel.py               Beszel：健康資料、歷史、容器、與裝置清單雙向同步、agent 設定
  alerts.py               告警規則、觸發 / 解除判斷、webhook 通知（data/alerts.json）
  storage.py              data/ 下 JSON 檔的原子寫入
  web.py                  路由共用：JSON 回應、請求解析、輸入驗證
  routes/                 HTTP 路由，依功能分成 Blueprint
    pages.py                首頁、/api/health
    devices.py              裝置清單：列出、新增、更新、改名 / 停車位置、移除
    commands.py             測試連線、指令表、送指令（含逾時決定）、問每一軸的位置（/positions）
    monitoring.py           健康監控：綁定 agent、歷史、容器、agent 設定
    alerts.py               告警規則與 webhook 測試
    room.py                 3D 房間頁、套用 setup、工作進度、存好的 setup、模擬開關
    motion.py               給 ACQUA 的移動作業 API（/api/motion/jobs）：韌體數值 → 軸 → 同一個 setup 工作
    scripts.py              測試腳本 API（/api/scripts）
    speakers.py             喇叭按鈕的規劃（/api/pi/<id>/speakers）
templates/index.html    頁面骨架與對話框
templates/room.html     3D 房間頁（three.js r169 放在 static/vendor/three-0.169.0，不需要 build、也不需要連外網）
static/style.css        樣式（沿用 ACQUA-Automation 的設計：主色 #009B85 + 白），依區塊分段
static/motion.js        工作視窗（每一頁都有）：setup 進度、可縮小；模擬設定
static/positions.js     Check all positions 的面板（Devices 頁和 3D 房間共用）：問每台每一軸在哪裡，不會動
static/js/              前端，依功能分檔、照順序載入、不需要 build
  core.js                 設定、共用狀態、api()、API token、通知、確認視窗
  devices.js              Devices 頁：裝置清單、控制面板、指令紀錄（讀 Pi 的 /api/log）、改名
  health.js               裝置面板的 Health 區塊、綁定 agent、agent 設定說明
  charts.js               健康歷史圖表
  monitoring.js           Monitoring 頁、容器清單、告警規則
  park.js                 停車位置、Home & park
  speakers.js             Camera lift cart 的 Speakers 區塊：1–8 號喇叭按鈕、設定
  scripts.js              Test scripts 頁：執行腳本、看即時 log
  main.js                 定時刷新、事件處理、啟動
  preview.js              只在 /preview 載入：假裝置、所有 API 在瀏覽器裡回答（按鈕不送任何指令）
static/catalogs.json    各車按鈕清單（Pi 專案 commands.py 的複本）：Pi 還沒回應前先畫出按鈕（鎖住），以及 /preview
static/room/            3D 房間（從 ACQUA Automation 的 soundproofroom 移植，ES module）
  spec.js / look.js / config.js / builders.js / interaction.js   場景（模型尺寸、外觀、物件、拖曳），從 ACQUA 移植，註解改成英文
  carts.js                                                       7 台車的模型放在哪：軸值（房間 cm）→ 場景，拖曳 → 軸值；追蹤點；位置未知的紅光
  main.js / live.js / setups.js / ui.js                          面板、即時模式、setup 存取、對話框、cm / m 切換鈕（接本專案 API）
  overlays.js                                                    示意圓、標記點、距離（固定 / 調整時自動量測）
  viewpanel.js                                                   3D 畫面左上角 Show 按鈕開的視窗：每台車一列，勾關鍵點（標在 3D 上）、距離、示意圓
  cartsettings.js                                                車的 Settings 視窗：rig_survey.json 裡這台車的每個數字
  rig.js / roomcoords.js / units.js                              實測機台圖層（Measured rig 按鈕開的視窗）、房間座標 ↔ 場景（追蹤點公式、順序規則的上下限）、cm / m 顯示切換
  speakers.js                                                    Camera lift 卡片的 Speakers 區塊（跟 Devices 頁同一份喇叭計畫）
tests/                  pytest（不需要 Pi 或 Beszel）
deploy/ansible/         一次部署所有 Pi 並註冊到這裡（見下方「用 Ansible 部署多台 Pi」）
docker-compose.yml      控制中心 + Beszel hub
```

---

## 快速開始

### 方法 1：Docker（推薦）

```bash
cp .env.example .env      # 至少要改 BESZEL_PASSWORD
docker compose up -d      # 控制中心 + Beszel hub 一起啟動

docker compose logs -f    # 查看日誌
docker compose down       # 停止
```

開瀏覽器：

- 控制中心：**http://\<PC 的 IP\>:5001**——日常只需要這個，健康數據與歷史圖表都在裡面
- Beszel 管理頁：http://\<PC 的 IP\>:8090（帳密是 `.env` 的 `BESZEL_EMAIL` / `BESZEL_PASSWORD`），
  只有要設定告警通知這類進階功能時才需要開

> 修改程式或網頁之後要 `docker compose up -d --build`，見[故障排除](#改了程式或網頁但畫面沒變)。

### 方法 2：直接執行（適合開發）

```bash
pip install -r requirements.txt
python app.py
```

- 直接執行時**不會讀 `.env`**（那是 Docker Compose 的功能），設定要用環境變數帶入；連接埠固定 5001。
- 不會啟動 Beszel hub；沒設 `BESZEL_URL` 時健康監控自動關閉，其他功能不受影響。

### 第一次部署檢查清單

1. PC：`.env` 設好 `BESZEL_PASSWORD`，`docker compose up -d`
2. Windows PC：防火牆開放 **8090** 輸入連線（Pi 的 agent 要連進來），見 [Pi 健康監控](#第一次設定)
3. 把 Pi 寫進 `deploy/ansible/inventory.yml`（從 `inventory.example.yml` 複製）：**這個檔案就是裝置清單**，
   網頁直接讀它，見[裝置清單 = inventory.yml](#裝置清單--inventoryyml)
4. **多台 Pi（推薦）**：用 [Ansible](#用-ansible-部署多台-pi) 一次部署——自動產生每台的 `.env`、啟用健康監控，第 5、6 步都不用做
5. 手動的話：每台 Pi 照 Pi 專案 README 部署，`.env` 的 `PI_ID` 設成跟 inventory 的主機名稱一樣（例如 `pi-01`）
6. （手動時選用）網頁左側 **⚙** 展開 **Pi deployed without Ansible?** 取得 agent 設定，貼到每台 Pi 的 `.env` 啟用健康監控

---

## 網頁操作

英文介面、一頁式版面（整頁不捲動，各區塊自己捲動）：

```
┌──┬─────────────┬───────────────────────────────────────────────┐
│▦ │ Devices     │ floor c ✎             Online  Pi page ↗  Test  │
│◔ │ ● floor c   │ pi-01 · 172.18.177.105:5000                    │
│⚙ │   CPU 12%   │ HEALTH  Agent CPU Memory … Uptime  History ▸   │
│  │ ● front 1 a │ PARKING  X 200 mm · Y 500 mm   Edit  Home&park │
│  │ ◌ Rear ceil │ SPEAKERS（只有 Camera lift cart）[1][2]…[8]      │
│  │   No IP yet │ CONTROLS                                       │
│  │             │ [X Axis] [Y Axis] [Z Axis] [Rotation] [Cart]   │
│  │             │ （按鈕依那台的車種，見下方 Controls）            │
│  │ Check pos.  │ Custom command ................... [Send]      │
│● │ Test all    │ 指令紀錄（那台 Pi 最近 50 筆，最新在上）        │
└──┴─────────────┴───────────────────────────────────────────────┘
```

**會讓實體機構移動或旋轉的動作，一律先跳同一種確認視窗**（每種車、每顆按鈕都一樣，沒有特例）：Controls 的按鈕與輸入欄、Custom command、喇叭 1–8、Home & park。視窗依序列出每台裝置要送的每一步，用那台按鈕上的名稱寫（例如 `1. Camera Slider · Left cameras to center (SXML)`、`2. Elevator · Move to 118 cm (ESP,118)`；按鈕清單以外的指令寫成 `Custom command`），多步驟的動作最上面多一行說明（例如 `Speaker 3 to the middle at 130 cm.`），最後提醒確認路徑上沒有東西或人；有沒 Home 的軸時標題變 **Axis not homed**、加上警告、按鈕變 **Send anyway**（同一個動作裡先送了那一軸的 Home 就不算，例如 Home & park）。按 Cancel（或 Esc）什麼都不送。只查詢的按鈕（Position、Angle、Front or rear?，指令表標成 `query: true`）和 `?` 直接送；自訂指令不在查詢清單裡的一律當成會動。

| 區塊 | 功能 |
|---|---|
| 左側欄 | **▦** Devices 頁、**◔** Monitoring 頁（紅色數字 = 目前的告警數）、**⬚** 3D 房間與 setup（見[3D 房間與 setup](#3d-房間與-setup)）、**⚙** 健康監控怎麼裝（`site.yml` 自動裝；沒用 Ansible 時的手動四行）、底部圓點 = 與控制中心伺服器的連線 |
| 裝置清單 | 就是 `deploy/ansible/inventory.yml` 裡的 Pi（見[裝置清單 = inventory.yml](#裝置清單--inventoryyml)），沒填 `ansible_host` 的顯示 **No IP yet**；inventory 有錯（找不到檔案、車種打錯、兩台同 IP）時清單上方顯示紅框；點一台切換右邊面板；顯示狀態徽章、IP、CPU／溫度、⚠ 告警數；正在跑指令時圓點變成轉圈 |
| Check all positions | **不會動**，所以不跳確認。問每台有 IP 的裝置每一軸在哪裡（`SXP` / `SYP` / `SZP` / `RP` / `EGP` / `TP`，那台指令表裡的位置查詢），右邊跳出一個**不擋操作的面板**：一台一台填進來，每軸列出指令、韌體的原始回答、狀態。回答位置 = **Known**，已 Home：數字（升降是絕對位置，不用 Home；Camera lift 的攝影機滑軌 `SXP` 只會回 0 或最遠端，兩個都是位置）、Dixie 旋轉 `Rotation: T` / `B`；回答別的（`Slider_X needs homing`、`Rotation: U`）= **Needs Home**；Pi 連不到、忙、韌體回 `ERROR` = **No answer**（第一個失敗之後那台其餘的軸就不再問）。**Known 的軸記進控制中心**：那一軸算已歸位、位置就是韌體回答的那個（左 / 右、上 / 下也一樣），所以在 Pi 網頁或腳本做的 Home，Check 一次之後 3D 房間和 Live 也知道。桌子的 `TP` 例外：韌體回的是高度 ÷ 586（0 或 1），只證明 Home 過，記成已歸位、高度和打開 / 收起不改。上方只寫 `n% not done`（每一軸都知道位置時是綠色的 `0% not done`）和進度條，每一軸的回答在各台底下；點裝置名稱打開那台；**Check again** 重問、× 關閉。3D 房間側欄最上面也有同一顆（同一個面板）。見[歸位與停車位置](#歸位與停車位置) |
| Test all connections | 先跳確認視窗說明會做什麼（不會動），再測試所有有 IP 的裝置，結束時顯示「幾台 online」 |
| Test（面板右上） | 先跳確認視窗說明：送 `?` 給 Arduino（問機台名稱）、最多等 3 秒、不會動。有回應：狀態變 **Online**，`?` 和 Arduino 的回答（名稱、`OK`）出現在指令紀錄；沒回應：狀態顯示原因（**No Arduino** = Pi 有回、Arduino 沒回；**Offline** = 連不到 Pi）。狀態本來每 5 秒自動檢查，Test 是馬上檢查一次 |
| Pi page ↗（面板右上） | 在新分頁開那台 Pi 自己的**唯讀**網頁 `http://<Pi IP>:5000/`：Arduino 狀態、機台名稱、心跳、序列埠與版本，以及最近 50 個指令和 Arduino 的回應。那個網頁不能送任何指令，所以這顆按鈕不跳確認、Offline / No Arduino / Busy 時照樣可按（正好用來查）；只有還沒有 IP 時停用 |
| 面板標題 | 點大標題直接改名（Enter 或點旁邊儲存、Esc 取消、清空 = 恢復原名）；下方小字是正式名稱、位址、Pi 程式版本 |
| Health | 目前的 CPU／記憶體／磁碟／溫度；**History** 開歷史圖表，見 [Pi 健康監控](#pi-健康監控beszel)；**Unlink** 先跳確認視窗，寫清楚之後會怎樣（不再顯示這個 agent 的資料、不會自動再綁、什麼都不刪、控制照常）與怎麼復原 |
| Parking | 這台的停車位置；**Edit** 設定、**Home & park** 只對這台執行歸位 + 停車（先確認，列出會送的指令） |
| Speakers | 只有 Camera lift cart：1–8 號喇叭各一顆按鈕，按下確認後把那顆移到中間、指定高度，見[喇叭 1–8](#喇叭-18camera-lift-cart) |
| Controls | 依那台的車種（inventory 的 `cart`）：滑軌 Home／Position、**Move to**（`SXMA,<mm>`）與 **Move by**（`SXMR,<mm>`）、Rotation（`RM`）、Camera lift 的升降（`ESP`，韌體數值 82–182，不是離地 cm）與左右攝影機（`SXML` / `SXMR`）、Dixie 的上下（`RT` / `RB`）、Table 的打開／收起（`TO`，725–775 mm／`TF`）。輸入欄按 Enter 即送出，超出韌體範圍的值不會送出；確認送出後輸入欄自動清空（按 Cancel 則保留，方便修改）。**按鈕、每個指令的逾時、Home & park 的歸位順序都來自那台 Pi 的指令表**（Pi 專案的 `commands.py`），所以永遠跟它的韌體一致。**沒有 Calibrate 按鈕**：校正一次就存在 Arduino 的 EEPROM，真的要重做時從 Custom command 送（`SXC` / `SYC` / `SZC` / `RC` / `TC`）。**還沒 Home 的軸**按絕對移動（Move to / Rotate to / Open to、`SXML` / `SXMR`、`RT` / `RB`、喇叭 1–8）會先跳 **Axis not homed** 警告，按 **Send anyway** 才送，見[歸位與停車位置](#歸位與停車位置) |
| Custom command | 按鈕清單以外的韌體指令（例如除錯用），Enter 即送出（查詢以外都先確認），送出後清空；逾時用那台 Pi 的 `COMMAND_TIMEOUT` |
| 鎖定（黃框） | **按鈕永遠全部顯示**（Pi 還沒回應前用 `static/catalogs.json` 依 inventory 的 `cart` 畫出），但**有任何問題就全部鎖住**——Controls 的按鈕與輸入欄、Custom command、喇叭 1–8、Home & park——面板上方黃框寫出原因；問題解決後幾秒內自動解鎖。依序檢查：① 連不到控制中心伺服器 ② inventory 裡兩台同一個位址（指令可能送錯車）③ 沒有 IP（**No IP yet**）④ 剛開始檢查連線（**Checking**）⑤ 連不到 Pi（**Offline**）⑥ Pi 有回應但 Arduino 沒有（**No Arduino**）⑦ inventory 的 `cart` 跟 Pi 實際跑的車種不同（要重跑 Ansible）⑧ 按鈕清單還沒從 Pi 拿到 / 拿不到。正在跑指令（**Busy**，不論誰送的）不算問題，只是按鈕等它跑完。**Test** 在 Offline / No Arduino 時仍可按（用來重新檢查）。Check all positions 不會動，所以不鎖：每台都問，問不到的寫出原因 |
| 指令紀錄 | 讀那台 Pi 自己的紀錄（Pi 的 `GET /api/log`，最近 50 筆）：**不論從哪裡送的**（這頁、別的電腦、ACQUA、腳本）都看得到，重新整理也還在（Pi 容器重啟才清空）。每筆列出 Arduino 回的每一行（最多 20 行，多的顯示 `… N more lines`）；執行中每秒更新，邊跑邊看到已收到的行。結果為 **Done**（`OK`）/ **Out of range**（`Range must be between …` 或 `Exceeded Max travel`，沒有實際移動）/ **Not calibrated**（`Max Travel = -1`）/ **Error**（其他 `ERROR`，原因在上面幾行）/ 連線錯誤原因。Pi 還是舊版（沒有 `/api/log`）時改顯示這個分頁送過的指令，並提示要重新部署 |

**預覽頁 `http://<PC IP>:5001/preview`**：同一個 Devices 頁，但裝置是假的——每種車一台，再加一台
**Test cart (every button)** 放了所有車的所有按鈕。按鈕都按得下去、指令紀錄會出現，但**什麼都不會送到 Pi**
（所有 API 都在瀏覽器裡用假資料回答，見 `static/js/preview.js`；只有喇叭的升降數字是真的：頁面從 `rig_survey.json`
帶過來，算法跟伺服器一樣）；改名、停車位置只存在那個分頁，重新整理就清掉。
用來看介面長怎樣、練習操作；上方黃色橫條提醒你在預覽頁。

**各車按鈕清單的複本 `static/catalogs.json`**（Pi 專案 `commands.py` 的複本）：預覽頁用它，Devices 頁也用它在 Pi
還沒回應前先把那台車的按鈕全部畫出來（鎖住）。`commands.py` 改了要重新產生（`tests/test_homing.py` 會檢查兩邊一樣）：

```bash
python -c "import json,sys; sys.path.insert(0,'../pi-arduino-connection-test-0717'); import commands; open('static/catalogs.json','w',encoding='utf-8',newline='\n').write(json.dumps({c: commands.catalog(c,130) for c in commands.CARTS},indent=1,ensure_ascii=False)+'\n')"
```

### 歸位與停車位置

**歸位（Home）** 由韌體定義：每一軸往極限開關移動，碰到後就是該軸的 0 點，所以每台都一樣、不用設定。
順序依車種寫在 Pi 專案的 `commands.py`（`home_sequence`，例如 HAT cart 是 `SXH → SYH → SZH → RH`、
Table cart 是 `TH → SYH`）。Camera lift 的升降（`ESP`）沒有歸位指令；歸位前要先校正過。

**歸位由人手動做，沒有 Home all**：連上 Pi、開網頁、送 setup 都不會送 Home，只有你在每台按的 **Home**、從 Custom command 送的校正指令（`SXC` 等）、
**Home & park** 才會。全部 Home 完之後按裝置清單下方（或 3D 房間側欄）的 **Check all positions** 確認：每一軸都回位置（Known）才算完成，
面板寫出還有幾 % 沒完成、是哪幾軸；Known 的軸同時記成已歸位、位置照韌體的回答。Arduino 重開機（Pi 重開、重新部署、USB 重插；Pi 打開序列埠時也會讓
Arduino 重開）之後，每一軸都算「未歸位」：韌體從開機時的位置開始算，絕對移動會到不知道哪裡。所以：

- **Devices 頁**：未歸位的軸按絕對移動（`SXMA` / `SYMA` / `SZMA` / `RM` / `TO`，以及固定位置 `SXML` / `SXMR` / `RT` / `RB`、
  喇叭按鈕）的確認視窗會變成 **Axis not homed**，多一段警告、按鈕變 **Send anyway**；**Move by**（`SXMR,<mm>` 相對移動）、
  Home、校正指令、升降 `ESP` 只有一般的移動確認。
  只是警告不擋：控制中心只知道經過它送的 Home，直接打 Pi API 的腳本送的 Home 它看不到（按一次 Check all positions 就會記上）
- **3D 房間 Live / ACQUA**：未歸位的軸**直接拒絕**（`409`，說明要先按哪個 Home），Live 的拉桿鎖住並顯示原因；
  按了 Home 之後幾秒內解鎖
- 「已歸位」= 這次 Arduino 開機後，經過控制中心送過那一軸的 Home 或校正指令（`SXC` 等）而且成功（Home 失敗不算），
  或 Check all positions 問到那一軸的位置

**停車位置（Parking）** 是每台各自的待命位置，在裝置面板的 Parking 列按 **Edit** 設定：

- 每個有絕對移動的軸一格（X / Y / Z mm、Rotation 角度、升降 cm、桌面 mm），欄位從那台 Pi 的指令表產生
- 留空 = 那一軸停在歸位的位置；**Clear all** 清除全部
- 設定後，**Home & park** 會：先跑完歸位，再依序移動到停車位置
  （例如 `SXH → SYH → SZH → RH → SXMA,200 → SYMA,500 → RM,90`）
- 存在 `data/device_settings.json` 的 `park`（以韌體的絕對移動指令為鍵，例如 `{"SXMA": 200, "RM": 90}`）；
  改 inventory.yml 或重新部署都不會清掉它

### 喇叭 1–8（Camera lift cart）

Camera lift cart（`pi-01`）上的喇叭陣列是 2 欄 × 4 列。Devices 頁選這台時，Parking 下方多一個 **Speakers** 區塊：

```
SPEAKERS  to the middle at [130] cm  Update                 Settings
 [ 1 ] [ 2 ]    從正面看：1 = 左上 … 8 = 右下
 [ 3 ] [ 4 ]    All 8 reach 116 … 130 cm (ESP 82 … 182 puts the bottom of
 [ 5 ] [ 6 ]    speakers 7 and 8 26 … 125 cm above the floor)
 [ 7 ] [ 8 ]    Rows' centres above the bottom of speakers 7 and 8: 90 / 66 / 37 / 5 cm
```

- **編號**：站在喇叭正前方看，左到右、上到下：第 1 列 `1 2`、第 2 列 `3 4`、第 3 列 `5 6`、第 4 列 `7 8`
- **按一顆** = 依序送兩個指令：那一欄移到中間（左欄 1 3 5 7 → `SXML`、右欄 2 4 6 8 → `SXMR`），
  再把升降移到讓那顆喇叭的中心在指定高度。任一步失敗就停，指令紀錄裡看得到
- **3D 房間**的 Camera lift 卡片也有同樣的按鈕（**Speakers** 區塊），用的是同一個 API、同一份設定，
  所以同一顆喇叭、同一個高度，兩邊送的完全一樣，見[3D 房間與 setup](#3d-房間與-setup)
- **升降的數字**（跟 3D 房間同一份 `rig_survey.json` 的 `cameraLift`，Devices 頁不另外存）：
  - `ESP` 的數值**不是離地高度**：實測 `ESP,82` → 喇叭 7、8 底面離地 26 cm、`ESP,182` → 125 cm（每 1 = 0.99 cm；
    是 Camera lift cart ⚙ Settings 裡 Height 那根軸的兩個量測點）
  - 每一列喇叭中心比 7、8 底面高多少，由 `cameraLift` 的 offsets 疊出來：喇叭高度 `speaker_height`（10 cm）和
    相鄰兩列**底面到底面**的距離 `pitch_12_34`、`pitch_34_56`、`pitch_56_78`（24 / 29 / 32 cm，就是捲尺量的數字）。
    最下排中心 = 半顆喇叭高（5 cm），往上每一列再加它跟下一列底面到底面的距離 → 90 / 66 / 37 / 5 cm，
    整組 95 cm 高（1、2 底面 85 + 10）。在 3D 房間的 Speakers → ⚙ Settings 改（Devices 頁的按鈕也跟著用）
  - `ESP = round((高度 − 那一列中心比 7、8 底面高多少 − 26 cm 那條線的截距) / 0.99)`。
    例如 130 cm：1、2 號 → `ESP,96`；3、4 號 → `ESP,120`；5、6 號 → `ESP,150`；7、8 號 → `ESP,182`
- **高度**：輸入框（離地公分），預設是設定裡的 Default height；改了按 **Update**（或 Enter）重新計算。
  搆不到的喇叭會變灰並顯示它搆得到的範圍；右邊會寫「8 顆都搆得到的高度範圍」（目前 116 ~ 130 cm）
- **Settings**：
  - Default height（預設 130 cm）
  - 左欄 / 右欄要送哪個指令（`SXML` / `SXMR` / 不左右移動）：實機方向跟預設相反時在這裡對調
  - **Defaults** 回到預設
- 存在 `data/device_settings.json` 那台的 `speakers`（只有 `target_cm`、`column_commands`）；
  以前存的 `row_offsets_cm` 不再使用，下次存設定時會被拿掉。規則在 `mcc/speakers.py`

### Monitoring 頁

左側欄 **◔** 切換到 Monitoring 頁，一次看所有 Pi：

- **Active alerts**：目前觸發中的告警，最上方紅框
- **每台一張卡片**：控制連線狀態、agent 狀態、CPU／記憶體／磁碟／溫度長條（顏色跟著告警門檻）、負載、運行時間；
  **History** 開歷史圖表、**Containers** 看那台 Pi 上每個 Docker 容器的狀態、CPU、記憶體
- **Unlinked agents**：回報中但沒綁定裝置的 Pi；把它加進 inventory.yml 就會自動綁定，或從裝置的 Health 區塊手動 **Link**
- **Recent alert events**：最近的觸發 / 解除紀錄
- 右上 **Alert rules** 設定告警，見[告警](#告警)

網址加上 `#health` 會直接打開 Monitoring 頁；`#device=pi-01` 直接打開那台裝置。

### 3D 房間與 setup

左側欄 **⬚** 打開 `/room`：聲學測試室的 3D 模擬（從 ACQUA Automation 移植，同一份場景）。

- **側欄**：最上面是 Live / Setup 切換和 Live 狀態、**Check all positions**（跟 Devices 頁同一個面板，開在側欄左邊；不會動，見[網頁操作](#網頁操作)的 Check all positions），下面三個分頁，最下面固定是 **View**（Iso / Top / Front / Side）。
  開著哪個分頁、哪幾張卡片是打開的，重新整理後會記得（存在這個瀏覽器）。
  - **Carts**：7 台車各一張可以收合的卡片（照 `rig_survey.json` 的順序）。
    **收起來**：車名、哪台 Pi，一行列出每根軸現在的值（例如 HAT `X 311 cm  Y 90 cm  Z 120 cm  Rotation 0.0°`：嘴的位置，見追蹤點）；
    現在的位置不能旋轉時標 `⛔ No rotation here`，有還沒量到的軸時標 `estimated`；Live 模式正在動的那台卡片框會亮。
    右邊的 **⚙ Settings**（每台車都有）開這台車的設定視窗，見下面「車的 Settings」。
    **打開**：分成幾塊——
    **Position**：拉桿設的是哪一點、固定不動的座標（例如 Dixie `Fixed: x 170.5 cm from the left wall · y 45 cm from the Dixie wall`）、
    每根軸一個拉桿，只寫**距離**（房間座標 cm / 度，例如 `X from the left wall`、`Z above the floor`），不寫韌體指令，旋轉軸都是 ±180°。
    **也可以直接打數字**：點拉桿上面的數值變成輸入框（用現在的單位 cm / m、度；會轉的車打的是追蹤點），Enter 或點別處套用、Esc 取消。
    只收行程內、而且不違反順序規則（其他車不動）的值，取到 0.1 cm / 1°；超出的框變紅、不套用，提示寫允許的範圍和是哪條規則
    （例如 `Rear ceiling cart — Y: 40 – 437 cm (Y: Front ceiling ≥ Rear ceiling + 35 cm)`）。Live 模式打完一樣先跳確認視窗，控制中心再檢查一次。
    **會轉的車（天車、HAT）拉桿設的是追蹤點**：天車 = 麥克風圓環上的黃點、HAT = 嘴（MRP），不是轉盤中心。
    轉的時候是點在動、車不動，所以 X / Y 的數字和拉桿範圍會跟著角度變（Limits 寫 `… at 30.0°`）；
    軸、setup、ACQUA 存的還是參考點（轉盤中心），只是側欄換算顯示；
    **Tracked point**（天車、HAT）：公式、From the centre（水平距離）、Above the centre（高度差），
    數字用頁面的 cm / m（旋轉半徑在 ⚙ Settings 改）。打字 3D 馬上跟著變（還沒存）；**Save…** 確認後寫進控制中心的 `mcc/rig_survey.json`
    （3D、setup 轉換、ACQUA 之後都用新的；改過的值拿掉 `estimated`，依據寫 `set in the 3D room on <日期>`），**Undo** 回到存好的值；
    **Speakers**（只有 Camera lift cart）：跟 Devices 頁一樣的 1–8 號喇叭按鈕，見[喇叭 1–8](#喇叭-18camera-lift-cart)。
    輸入框標 `Speaker centre above the floor`：要讓**那顆喇叭的中心**離地多高（跟著頁面的 cm / m），預設是 Devices 頁設定裡的
    Default height，這裡改了不會存。按鈕只寫編號（Height 會到哪寫在滑鼠提示和確認視窗），搆不到的變灰並寫它搆得到的範圍；
    下面一行寫目前的喇叭高度和每兩列底面到底面的距離。按一顆 = 同時設 **Height** 和 **Cameras in the middle**（那顆所在的欄移到中間）：
    Setup 模式只移 3D；Live 模式跳跟套用 setup 一樣的確認視窗（列出兩根軸從哪到哪），按 Move 才動實機。
    這一塊的 **⚙ Settings** 開這台車的設定視窗、直接捲到 **Speakers** 那段（見下面「車的 Settings」）：左邊是照比例畫的
    喇叭陣列正面圖（1–8 號、地板、Height = 地板到 7、8 底面，寫 26 ~ 125 cm 和升降面板顯示的 82 ~ 182、1-2 列中心比 7、8
    底面高多少、喇叭高度、每兩列底面到底面），右邊改 Speaker height 和三個 `Bottom of 1-2 to bottom of 3-4`…
    （比喇叭高度小 = 兩列疊在一起，框變紅、不能存），打字圖和各列中心馬上跟著變，下面用目前的高度算一個例子
    （`Speaker 1 to 130 cm: Height 130 cm − 90 cm = 40 cm`）；存了以後 3D 的喇叭排列、這裡和 Devices 頁的按鈕、setup 都用新的；
    **Mechanism**：只有兩個位置的機構（桌子 folded / open、Dixie 攝影機 top / bottom、Camera lift 左或右那組攝影機移到中間 left / right），是按鈕；
    **Limits**：每根軸一行（行程、Home 在哪、還沒量到的標 `estimated: 3D and simulation only`；追蹤點是點的範圍）、旋轉半徑、這台車的規則。
    不能旋轉的規則在車子現在的位置不能轉時會亮起來（例如 `⛔ No rotation near a wall · here now: 30 cm or less from the right wall`），
    Live 模式要轉它時確認視窗也會警告（目前只警告，不擋）。
    **順序規則**（`Y: Front ceiling ≥ Rear ceiling + 35 cm`、`Y: Front table ≥ HAT ≥ Rear table`，比的是參考點的 Y，
    規則有 `gap` 就要再多隔那麼遠）：Setup 模式拉桿或拖曳到會違反的地方就停住，下方提示是哪條規則；Live 模式由控制中心拒絕並說明（見下）。
    **朝向規則**（`Never backs into a table`）：HAT 和桌子 Y 距離變近（誰動都算）時，HAT 不能背對那張桌子；
    這是移動過程的規則：Apply / Live 移動時控制中心會在那一步之前**自動先轉 HAT** 面向那張桌子，最後再轉回 setup 的角度，
    確認清單列出這些轉動和原因；Setup 模式拉桿不擋，Moves 會提醒 HAT 可能先轉。
    旋轉軸那行會寫 `0° faces the …, +90° the …`（沒量的標 `estimated`）
    **車的 Settings**（卡片標題的 ⚙ Settings）：這台車在 `rig_survey.json` 裡所有量的數字，用捲尺量的方式寫
    （到參考點的中心，不是邊緣）。一段一段：
    - **每根會動的軸**：照比例畫在兩面牆之間的長條（牆、行程、不能轉的地方用紅色、量測點和它的韌體值、`· Home`、
      到牆的距離箭頭），下面每個量測點一行 `At firmware [0] mm the point is [30] cm from the [left wall]`
      （就是使用者的筆記：韌體值、離哪面牆幾 cm；Z 是離地），⌂ 標 Home 那一端；最下面寫行程、每個韌體單位幾 cm、Home 往哪走
    - **固定的座標**（例如 Dixie 的 Y：`It stands [45] cm from the [Dixie wall]`；Camera lift 的 Y 從 elevator 牆量到背板背面：
      `It stands [12] cm from the [elevator wall]`）、**選項的位置**（Camera lift 滑台 left / right 的 X）：跟量測點一樣選從哪面牆量，
      長條上箭頭從那面牆畫，下面寫離兩面牆各幾 cm
    - **Rotation radius**：離牆多近不能轉，打字長條上紅色的範圍馬上跟著變
    - **Speakers**（只有 Camera lift cart）：上面那段喇叭疊法
    - **指向某面牆的 offset**（`rig_survey.json` 寫了 `toward`）放在那根軸的段落、畫在那根軸的長條上：
      Camera lift 的 Y 段有 `Speaker front`（背板背面到喇叭前端，往 Dixie 牆）、Dixie 的 Y 段有 `Display face`（往 elevator 牆），
      箭頭從參考點畫到那個點，下面寫它離兩面牆各幾 cm；改這個深度，長條上的點馬上跟著動。
      從車能在的位置量，這個點會穿過它指向的那面牆時（例如 Camera lift 的 `It stands` 選成 Dixie wall：
      喇叭前端會在房間外），框變紅、下面紅字寫 `Speaker front: 18 cm beyond the Dixie wall`，不能存
    - **Other numbers**：沒有指向哪面牆的其他 offsets（例如 Dixie 螢幕下緣離地 64 cm、寬 150 cm、高 100 cm，3D 的螢幕照這些畫，中心 = 下緣 + 高的一半）；沒有的車就不顯示這段
    沒量過的數字標 `estimated`（滑鼠提示是依據）。打錯（超出房間、韌體值超出那個 channel 的範圍、負的）框會變紅、不能存。
    **Save and reload** 只送改過的數字寫進控制中心的 `mcc/rig_survey.json`（改過的拿掉 `estimated`，依據寫
    `set in the 3D room on <日期>`），然後重新載入頁面：軸對應表、拉桿、3D 模型都是從這些數字建的。什麼都不會動，
    但**之後同一個 cm 的 setup 會送不一樣的韌體值**。有 job 在跑時不能存（`409`）。Cancel / Esc 不存
  - **Setups**：Setup 模式存 / 載入 setup；Live 模式把 setup 套用到實機、或把實機位置存成 setup。
    Load 旁邊的 **Moves**：跳視窗列出選的 setup 套用時會送的每一步，**照 Apply 的順序**（軸對應表的順序，一次一軸，由上到下），
    按車分組（車名 · 哪台 Pi）：軸、要到的值（車的參考點，setup 存的就是這個）、韌體位置（例如 `2403 mm`）、完整指令（`SYMA,2403`）；
    桌子 open 寫在它的 Table height 那一步（`TO,755` 就會打開），還沒量完的軸標 `estimated`，setup 的問題列在最下面。
    Apply 還可能先轉 HAT（朝向規則，看當下各車在哪），Moves 會寫一行提醒。
    什麼都不會動，也可以照這張表到 Devices 頁手動一步一步送。跟 Apply 用同一套算法（`live.js` 的 `setupSteps` / `moveCommand`，測試比對過控制中心送的）
    **Reset**（正在編輯的 setup 或載入的範例才有）：畫面回到它**最後存檔**的樣子（軸和 overlays，先重新向控制中心讀一次）；
    有改過才問一次，沒改過只提示 `Nothing changed since it was saved`。只動畫面
    **每次列出 setup 時控制中心都會用現在量的機台重新檢查每一個**（`mcc/room/review.py`）：
    套用時不管車在哪都會被拒絕的原因（到不了、還沒量完的軸、setup 自己設的車最後的位置違反順序規則；
    中途的順序和歸位要看套用時車在哪，Apply 時才檢查），以及**關鍵點跟存的時候比移動超過 0.5 cm 的**
    （存 setup 時會一起存下每台車關鍵點的 x, y, z；之後在 Settings 改了數字，同一組軸值的關鍵點就會跑到別的地方，
    例如 HAT 的 above 57 → 73，嘴就高了 16 cm）。有問題的 setup 在選單後面標 `· ⚠ N`，選到時下方紅字
    `⛔ N problems on the rig as measured now` 列出來（打開的），轉換舊 setup 時的警告另外一塊 `⚠ N values changed…`；
    Live 模式 Apply 的確認視窗也會列出
  - **Overlays**：這個 setup 的參考圓、標記點、釘選距離
- **3D 模型**：Camera lift 按 left / right 時，喇叭陣列會沿著地上的滑軌滑過去；
  桌子 folded 是桌面從中間（左牆到右牆方向的那條線）切成兩半，各往房間的一端（Dixie 牆、elevator 牆）垂下，open 才是平的；
  天車的直桿長度固定，Z 只讓圓環（麥克風）沿著桿子上下；Dixie 螢幕一側有攝影機和亮著的綠色指示燈，
  按 top / bottom 時螢幕繞著轉盤轉 180°，攝影機換到上面或下面
- **Setup 模式**：拖曳物件或拉桿排出一組位置，存成 setup。不會動到任何機構
- **Live 模式**：3D 顯示控制中心回報的實機位置；側欄有橘色邊，最上面寫 `Live · Real rig` 或 `Live · Simulation`，
  說明（為什麼鎖住等）收在 `notes` 裡。
  - **位置未知的車整台發紅光**，上面標 `⚠ Position unknown`，卡片紅邊並標 `Position unknown: Home first`；
    狀態下方列出這些車（點名字跳到那張卡片）。有位置了就恢復原樣。
    升降（沒有 Home 開關）和 Dixie 攝影機（RH 後不知道在上或下）Home 之後還是未知，卡片寫 `move it once`：動一次就知道
  - **卡片標題的 ⌂ Home**（Home this cart）：跳視窗列出會依序送的指令（那台 Pi 的 Home 順序，加上規則，例如桌子 `TH → TF → SYH`），
    確認後才送。還沒歸位的軸拉桿鎖住，Home 完才解鎖；模擬也一樣（開模擬時每一軸都是未歸位）
  - 拉桿放手 / 按選項 / 喇叭按鈕 / Apply：**先問控制中心會不會接受**（`"check": true`，什麼都不動），
    不會的話跳視窗寫原因（未歸位、順序規則、裝置不在線…），不會出現確認；會的話才跳確認（從哪到哪、多遠、多久、哪個韌體指令；
    追蹤點會寫「黃點到 300 cm，圓環中心到 280 cm」；朝向規則要先轉 HAT 時也列出來、指令一起寫），按 Move 才動
  - 也可以選一個存好的 setup **Apply to the rig**，或把目前實機位置存成 setup；確認清單是控制中心排好的計畫
    （含自動插入的 HAT 轉動，每一步寫原因，例如 `turns to face Rear table cart first (Never backs into a table)`）

**setup 由這個專案執行**：ACQUA Automation 送「擺位名稱 + 每台 Pi 的目標（韌體數值）」到
`POST /api/motion/jobs`，再每秒輪詢直到完成，見 [API](#post-apimotionjobs給-acqua-automation-用)。
（`POST /api/room/apply` 是同一件事、用房間座標 cm / 度和軸 id 表示，3D 房間用它。）
控制中心負責：

1. **對應**：哪根軸在哪台 Pi、哪個韌體軸、房間 cm 換算成韌體數值，都從實測機台 `mcc/rig_survey.json` 算出來（見下方軸對應表）
2. **順序**：**一次只動一軸**，目前照 `rig_survey.json` 裡車和軸的排列順序（考慮物理限制的移動順序之後再做）
3. **歸位（不會自動做）**：Arduino 重開機後（Pi 重開、重新部署、USB 重插都會）每一軸的位置都會歸零失準。
   Pi 會回報 `arduino_session`，每次重開都不同；控制中心偵測到變了，就把那台的軸標成「未歸位」。
   **setup 裡有未歸位的軸就整個拒絕**（`409`，`problems` 寫 `Not homed: hat.x (pi-05 SXH)`），一根軸都不動，
   要先 Home（3D 房間卡片上的 Home this cart，或 Devices 頁的 Home / Home & park）。執行中途 Arduino 重開，那一步算失敗、後面的軸跳過，
   不會自己歸位重送。模擬模式也一樣不會自己歸位
4. **順序規則**（`rig_survey.json` 的 `order`）：每一步之後都檢查（一次動一軸，所以中途也要守住），
   違反就整個拒絕（`400`，途中才違反的會寫 `on the way`）；規則裡有車位置未知就無法檢查（`409`，先 Home 它）
5. **失敗判斷**：韌體回 `ERROR` 就算失敗並停止後面的軸。錯誤訊息用 `ERROR` 前面那一行（例如 `Range must be between 82cm to 182cm`）；`Exceeded Max travel`（沒校正或超出校正行程）會附上韌體回報的 `Max Travel`

手動按 Home（3D 房間卡片的 Home、Devices 頁、Home & park）或送校正指令就是歸位；Camera lift 的升降（`ESP`）沒有歸位，隨時可以動。

#### 軸對應表（從 `rig_survey.json` 建出）

沒有另外一份軸對應表：`GET /api/room/axes` 是控制中心從 `rig_survey.json` 每根軸量到的兩個點算出來的。
軸 id 是 `<車>.<軸>`，值是房間座標（cm，從 `from` 那面牆量；旋轉是度），換算成韌體數值是
`韌體數值 = round((值 − origin) × scale)`（`scale` 的正負就是方向，不需要另外標反向）。

| Pi | 車（`model`） | 軸 |
|---|---|---|
| `pi-01` | `cameraLift` Camera lift（speakers） | 參考點 = 背板背面的中間、跟喇叭 7、8 底面同高；Y 固定，從 elevator 牆量到背板背面（`speaker_front` = 背板背面到喇叭前端）；`z` 升降 `ESP`；`cameras` left / right = `SXML` / `SXMR`（左 / 右那組攝影機移到中間；Home `SXH` 停在 right） |
| `pi-02` / `pi-03` | `frontCeiling` / `rearCeiling` 天車（ceiling） | `x` `y` `z` 滑軌 `SX` `SY` `SZ`、`rot` 旋轉 `R` |
| `pi-04` | `dixie` Dixie（display） | 背板（轉盤）固定在離 Dixie 牆 45 cm（韌體 Y position 0：韌體有 `SYH` 往 Dixie 牆歸位，但 3D 房間和 setup 不移動它，所以沒有軸）；`camera` top / bottom = `RT` / `RB` |
| `pi-05` | `hat` HAT（hats） | `x` `y` `z` 滑軌、`rot` 旋轉（沒有頭部傾角） |
| `pi-06` / `pi-07` | `frontTable` / `rearTable` 桌子（table） | `y` 滑軌 `SY`、`top` 桌面高度 `TO`（72 ~ 75 / 77 cm）；`table` folded = `TF`，open = 設定 `top`（桌子收著時 open 一定會送 `TO`） |

`model` 是 3D 房間要畫哪一種模型（ceiling / hats / table / display / speakers）。

**只有兩端都量過的軸才會真的動**：還有 `estimated` 的軸（目前沒有：`frontTable.y` 的 min 端 2026-12-21 量到，離 Dixie 牆 182 cm）在 3D 房間和模擬模式照常可以用，側欄標 `estimated`，
但真的 setup 只要包含它就整個拒絕（`503`，一軸都不動），訊息會列出是哪幾軸；Apply 存好的 setup 時會跳過並註明。
量到之後在 `rig_survey.json` 改數字、拿掉 `estimated` 就能動。

改法：在 3D 房間那台車的 **⚙ Settings** 改（量測點、固定座標、選項位置、旋轉半徑、offsets；見「車的 Settings」），存檔就生效，不用重建 image
（直接寫進 `mcc/rig_survey.json`，見下面「追蹤點」那段最後）。其他的（規則、車、軸、說明）直接編輯同一個檔案，也是幾秒內生效；寫壞時會沿用上一版並在 3D 房間顯示錯誤。
下面這些也算寫壞，錯誤訊息會說是哪一台哪一軸：韌體軸跟單位不合、量到的 `fw` 範圍和韌體接受的範圍
（例如 `TO` 725 ~ 775 mm）沒有重疊、同一台車兩根軸用同一個韌體軸、同一台 Pi 出現在兩台車。
⚠️ ACQUA 是用「Pi + 指令」送目標（韌體數值）的，不受房間座標影響；但車和 Pi 的對應改了，ACQUA 的 `acqua/crane.py` 也要改成一樣。

#### 工作視窗（ACQUA 送擺位時跳出來）

每一頁（儀表板、3D 房間）都有。有 setup 工作時：

- **自動跳出**：ACQUA 或測試腳本送來的工作會跳出視窗，顯示進度條、每一軸的狀態
  （✓ 完成、▶ 移動中、⌂ 歸位中（Home this cart 的步驟，`Move` 欄寫 `Home`）、– 跳過、✗ 失敗）、已經過幾秒、大約還要多久
- **縮小（Minimize）不會停止任何東西**：工作在伺服器上跑，網頁可以照常操作；
  縮小後變成底部（3D 房間在上方）的小卡片，持續更新進度，點它再打開。按 Esc 或點背景也是縮小
- 縮小過一次之後，**之後的工作也維持縮小**（連續送 14 個擺位不會一直跳），直到你再打開
- **Stop after this axis**：正在動的那一軸會走完（韌體沒有停止指令），後面的跳過
- 結束後顯示結果（✓ Done / ✗ 原因 / ■ Stopped）。3D 房間自己按的移動不會跳出（面板上已經有進度）

#### 模擬模式（還沒有 Pi 的時候）

點底部的 **Simulation off** 小按鈕打開設定：

| 設定 | 作用 |
|---|---|
| **Simulation on** | setup 工作（ACQUA、3D 房間、測試腳本）**不送任何指令給 Pi**，也不檢查 Pi 在不在線 |
| **Automatic** | 工作自己一軸一軸跑完（看得到進度、3D 物件會動），然後回報 done。**Speed** 1× ~ 100× 是比真機快幾倍 |
| **Manual** | 工作停在視窗裡等你按 **✓ Mark as done** 或 **Mark as failed…**（填原因）；ACQUA 拿到的就是你的回答 |

- 模擬的位置另外存在 `data/simulation.json`，**不會混進真實的歸位 / 位置狀態**；關掉模擬就回到真實狀態
- **模擬也要先歸位**：剛開模擬時每一軸都是未歸位（3D 發紅光、拉桿鎖住），用 3D 卡片的 Home（模擬，不送指令）；
  測試腳本開模擬時會先把全部模擬歸位（像有人在真的機台上把每一軸都 Home 過）
- 有工作在跑的時候不能開關模擬（模式和速度可以改）。接上真的 Pi 前記得關掉

#### 測試腳本（左側欄 ▷）

沒有 Pi 也能把「ACQUA → 控制中心」整條路跑一遍。每個腳本都扮演 ACQUA：照 ACQUA 的格式
`POST /api/motion/jobs`、每秒輪詢，並檢查 ACQUA 會依賴的結果。跑的時候自動開模擬，跑完把模擬設定還原。

| 腳本 | 測什麼 |
|---|---|
| ACQUA sends one setup | 送一個擺位（第一個 Teams 範例），等到 done，回報的位置 = 送出的目標 |
| Every example setup, one after another | 14 個 Teams 範例依序送，前一個 done 才送下一個 |
| The same setup twice | 第二次全部已到位：馬上 done、一軸都不動 |
| A move fails halfway | 第 2 軸回「Exceeded Max travel.」：ACQUA 拿到 error 和看得懂的原因、後面的軸跳過、失敗的軸不算到位 |
| Stop a setup halfway | 第 2 軸移動中按停止：那一軸走完、後面跳過、ACQUA 看到 aborted |
| A second setup while one is still moving | 第一個還在跑時再送：回 409，第一個不受影響 |
| Bad requests are refused | 不存在的 Pi、不認得的指令、行程 ±1 的邊界、文字數字、true、空的、不是 JSON：全部 400 且沒有工作開始 |
| Both ends of the travel | 行程的兩端（0 mm 和最遠）都接受、都到得了 |
| Wait for you: Mark as done | 手動模式：視窗跳出等你按（標 **needs you**） |

右邊顯示即時 log（✓ 通過、✗ 失敗、每次輪詢的進度），上方可選速度。一次只能跑一個；有真的 setup 在動時不能跑。

#### 示意圓、標記點、距離

兩層：

**Setup 帶的示意**（側欄的 **Overlays** 分頁，跟著 setup 一起存，不會動到機構）：

| 項目 | 說明 |
|---|---|
| 標記點 | 掛在某個物件上 + 位移 (x, y, z)，跟著物件動。樣式：DUT（橘）、人工道具（紫，房間沒有對應軸的東西）、一般標記 |
| 示意圓 | 白色虛線圓，圓心是任一物件或標記點；多個半徑、整圈或半圈（開口朝 HATS 嘴）、畫在圓心高度或 HATS 嘴高度 |
| 固定距離 | 任兩點一直顯示：**水平距離 · ↕ 高度差**（測試規範給的都是水平距離） |

**要看哪些**（3D 畫面左上角 **Show** 按鈕開的視窗，只影響自己的畫面、記在瀏覽器，不存進 setup）：
每個物件一列（有關鍵點的 6 台車，再來是 setup 的標記點），每種要看的東西一欄，勾了 3D 馬上跟著變（視窗後面看得到畫面）。
Esc、×、點視窗外面都會關掉。

| 欄 | 說明 |
|---|---|
| Point | 車：關鍵點**直接標在 3D 上**（淺藍點 + `短名稱 (x, y, z)`，x 從左牆、y 從 Dixie 牆、z 從地板，單位跟著頁面的 cm / m），跟著拉桿 / 拖曳 / 實機即時更新，用來在房間裡快速定位要放的東西（預設全部標）。setup 的標記點：要不要畫 |
| Distance · From / To | **From** 選一個基準（預設 HAT cart），**To** 勾要一直顯示距離的物件（黃色虛線；基準那列沒有 To） |
| Circle | 每台車都能勾一個快速示意圓、自己填半徑（例如 `100, 150`） |

表格下面：setup 帶的示意圓、固定距離（**This setup**，個別開關）；**While adjusting an object**：拖曳 / 拉桿 / 實機移動某個物件時，
暫時顯示它到勾選物件的距離，沒勾任何物件時只顯示到基準的那一條；**Short labels**：標籤只顯示數字。

**名稱**：清單、選單裡都只用車名（`Front ceiling cart`、`HAT cart`…，滑鼠停在 Show 那一列上會顯示是哪一點）；
3D 畫面上的標籤用短名稱（車名去掉結尾的 `cart`：`Front ceiling (32, 432, 71) cm`、`HAT → Webcam: …`），Measured rig 的 `Front ceiling home (…)` 也一樣。
setup 的標記點用它自己的名稱。

每台車的關鍵點：天車 = 圓環上的黃點（追蹤點）、HAT = 嘴（HATS MRP，追蹤點）、前 / 後桌 = 桌面中心、
Camera lift = **一顆喇叭的正面中心**，在它那一列的選單選 Speaker 1–8（1、2 最上排，單數 = 左欄 = x 比較小那欄；
兩欄距離 = 滑台左 / 右兩個位置的 x 差、各排高度 = 喇叭計畫的排列、正面 = 背板背面往房間 `speaker_front`），選哪顆會記住，距離和示意圓也用那一顆。
Dixie 沒有關鍵點（螢幕中心不拿來定位；setup 的標記點照樣可以掛在它上面）。標籤重疊時會自動錯開。

**內建範例**：`mcc/setup_library/` 有 MS Teams Audio Spec V5 的 14 個 test setup（來源：`zoom和meet測試規定/teams_v5_setups`），
附 DUT 位置、嘴到 DUT 的距離、Talker 1 / 2 圓（1 m / 1.5 m）、Talker 2、HRR 反射板等示意（#07、#08 的螢幕就是 Dixie，webcam 掛在 Dixie 上面）。
在 3D 房間的選單 **Examples · MS Teams V5** 下，可以直接載入、套用到實機，或另存一份再修改。
推導過程與待確認事項見那個資料夾的 README（軸值標 `[推估]`、`[我的決定]` 的都還沒對過現場）。
範例跟存好的 setup 一樣，每次列出時都用現在量的機台檢查（見上面 Setups）。

#### 實測機台與房間絕對座標（`rig_survey.json`）

房間座標（cm）：原點在**站在 Dixie 那一端、面向 camera elevator 時左手邊的地上角落**；
`x` 短邊（左牆 0 → 右牆 341）、`y` 長邊（Dixie 牆 0 → elevator 牆 520）、`z` 往上。

`mcc/rig_survey.json` 是所有現場數字的唯一來源（程式裡不寫數字）：房間內部尺寸、每台車的參考點
（天車 = 麥克風圓環中心、HATS = 平台頂板中心、Camera lift = 背板背面、跟喇叭 7、8 底面同高…）、旋轉半徑，以及每根軸量到的點：
「韌體位置 `fw` 時，參考點離 `from` 牆 `cm` 公分」（量到參考點，例如圓環、平台的**中心**，不是邊緣）。
不會沿某根軸動的車，那根軸寫站在哪（`"y": {"value": 17, "from": "elevator"}`，沒寫 `from` = 左牆 / Dixie 牆，或 `"centre"` = 房間中間），
選項的位置（`at`）也一樣。兩點決定一條直線（和房間尺寸的誤差攤在整段行程上，
不偷偷修正；`scale` 顯示和韌體單位差多少，例如 Front ceiling Z 920 走了 82 cm）。
`home` = Home 會開到哪一端：Front ceiling Y、HAT X、Front table Y 是開到**最大**那端。
選項也可以帶位置（`at`）：Camera lift 的 left / right 把陣列放在離左牆 193.5 / 147.5 cm（推估：滑台移動半個欄距，3D 模型 46 cm）；
`home` 是 Home 之後停在哪個選項。
還沒量的值標 `estimated` 並寫 `basis`（依據），量到後改數字、拿掉標記即可。`rules` 是不能做的事
（`label` 是 3D 上的短字，`reason` 是完整說明），用 `kind` 分五種，全部照同一套規則畫和檢查：

| `kind` | 意思 | 目前 |
|---|---|---|
| `before-home` | `command` 之前要先做 `needs` | 兩張桌子：Home（`SYH`）前先收（`TF`） |
| `no-rotation` | 參考點離 `from` 牆 `cm` 以內不能轉；`from: walls` = 四面牆、距離 = 那台車的 `rotation_radius` | 天車和 HAT 離牆在旋轉半徑內不能轉（HAT 半徑 30 cm，X 兩端剛好離牆 30 cm → 兩端都不能轉）；HAT 離 elevator 牆 123 cm（Y 的盡頭，離 camera 1 只有 1 m）不能轉 |
| `note` | 某一軸要知道的事 | Rear table：沒有端點開關，撞到 HAT 才停 |
| `order` | 沿著 `axis`（x / y / z），`carts` 的參考點照順序排，每台至少比下一台遠 `gap` cm（沒寫 = 0）；job 每一步之後都檢查 | `Y: Front ceiling ≥ Rear ceiling + 35 cm`（使用者：Front 的韌體 Y 位置 ≥ Rear 的；同一個位置兩台參考點差 35 cm，3211 / 3320 差點撞）、`Y: Front table ≥ HAT ≥ Rear table` |
| `facing` | `cart`（會轉的）和 `toward` 裡的車沿 `axis` 距離變近（誰動都算）時，`cart` 要面向它：朝向離它不超過 90°，不能背對。job 照軸表順序一步一步模擬，那一步之前它背對的話**先插一步轉**：setup 自己的角度面向它就轉到那裡（之後它自己那步省掉），不然轉到正對它（±180° 走近的那邊），最後再轉回 setup 的角度；要轉的地方不能轉（`no-rotation`）或一步同時靠近兩邊 → `400`；位置或角度不知道 → `409` | `Never backs into a table`：HAT 靠近 Front table 時 −90 … 90°（0° 最好），靠近 Rear table 時 90 … 180° 或 −180 … −90°（±180° 最好）。T5-07 從 Home：Rear table 往上之前 HAT 先轉 180°，最後轉回 0° |

**旋轉軸的 `zero` / `plus_90`**：0° 和 +90° 時車子朝哪面牆（`dixie` / `right` / `elevator` / `left`；`plus_90` 要是 `zero` 隔壁那面）。
沒寫 = 0° Dixie 牆、+90° 照 3D 模型轉四分之一圈，都標 `estimated`。使用者 2026-12-21：Front ceiling 180° 朝 Dixie 牆、0° 朝 elevator 牆、
90° 朝右牆、−90° 朝左牆；HAT 0° 人頭面向 elevator 牆。Rear ceiling 和 HAT 的 +90° 推定跟 Front ceiling 一樣（`estimated`）。
車子朝的方向 h（heading，Dixie 0、右 90、elevator 180、左 270）= zero 那面牆 ± 角度（+90° 朝 `plus_90`）：這三台都是 h = 180° − 角度。

**追蹤點 `tracked_point`**（會轉的車才有）：車子真正要對準的那一點，在車子朝的方向上。
`distance` = 離參考點的水平距離、`above` = 比參考點高多少；朝向 h 時（h 0 朝 Dixie 牆、90 朝右牆）：

```
x = 參考點 x + distance · sin(h)
y = 參考點 y − distance · cos(h)
z = 參考點 z + above
```

| 車 | 追蹤點 | `distance` | `above` |
|---|---|---|---|
| Front ceiling | 麥克風圓環上的黃點（0° 時朝 elevator 牆） | 20 cm（旋轉半徑，量的） | 0 |
| Rear ceiling | 同上 | 20 cm（量的：兩台天車都在 20 cm 內轉） | 0 |
| HAT | 嘴（HATS MRP） | 5 cm（在 3D 房間設的，2026-12-21） | 73 cm（在 3D 房間設的） |

3D 房間的拉桿、距離量測都用追蹤點；setup 存的、ACQUA 送的還是參考點（舊 setup 的 `hats.mrp` 換算時減掉 `above`）。
在 3D 房間 **Tracked point** 改的數字、車的 **⚙ Settings** 改的數字（量測點、固定座標、選項位置、`rotation_radius`、offsets，含喇叭疊法）
**直接寫進 `mcc/rig_survey.json`**：git 追蹤的就是這份，Docker 把 checkout 裡的這個檔案掛進容器（`docker-compose.yml`），沒有另一份副本。
存檔時保留檔案的排版（`format_survey`：放得下 110 字就寫在同一行、最上層和每台車之間空一行）和換行（Windows 的 checkout 是 CRLF），
而且是原地寫（同一個檔案，掛載才不會斷），所以 `git diff mcc/rig_survey.json` 只看到改的那幾個數字。

**哪裡改、怎麼進 git**：數字只在 production 控制中心（.81）的 3D 房間改（Tracked point、⚙ Settings），那裡是唯一要改的地方。
改完在 .81 上 `git diff mcc/rig_survey.json` 看過再 commit、push；其他電腦 `git pull` 就拿到，Docker 掛的是同一個檔案，pull 完幾秒內生效。
.81 上改了還沒 commit 就 `git pull`，會跟 pull 進來的數字衝突，所以先 commit 再 pull。
舊版用的 `data/rig_survey.json` 已經不讀了（裡面的數字要先收進 `mcc/rig_survey.json` 再升級）。

3D 畫面左上角 **Measured rig** 按鈕開的視窗（`GET /api/room/survey`，每次載入頁面重讀檔案；勾了馬上看得到，Esc、×、點外面關掉）：

| 項目 | 說明 |
|---|---|
| Origin & walls | `(0, 0, 0)` 和 x / y / z 箭頭；四面牆的名字和座標 |
| Home | 每台車 Home 後參考點在哪（黃點 + `車名 home (x, y, z)`） |
| Travel | 每根軸的行程（藍線；有推估的部分是橘色虛線）、Home 端（黃）和另一端（灰，標韌體位置與座標）；帶位置的選項（Camera lift 滑台）畫兩個位置 |
| Reach | 參考點到得了的範圍（青色方塊；有推估或一端沒量的是橘色虛線）：方塊外面就是這台車碰不到的地方 |
| Rotation | 旋轉半徑圓 |
| Rules | 兩張桌子：紅圈 **Fold before Home (TF)**（桌子打開時 Home 會撞到東西）；不能旋轉的地方畫紅色帶子（在車子到得了的範圍裡；剛好在行程盡頭的是一條線）：HAT 的 X 兩端、Y 盡頭（camera 1），Rear ceiling 的 Y 起點（離 Dixie 牆 20 cm = 旋轉半徑）；Rear table：沒有端點開關，撞到 HAT 才停 |
| 視窗 | 整層開關；**Show** 勾選要看哪幾項（上面幾列）、**Carts** 勾選要看哪幾台車（All / None），兩者都勾才顯示，都記在瀏覽器；**Carts: Home and reach** 列出每台車的參考點、Home 座標、到得了的範圍，以及沿著它會動的方向離每面牆最近多少（例如 Front ceiling 永遠到不了離左牆 32 cm 以內）；規則全文；還沒量的值。**cm / m** 切換在兩個按鈕旁邊（所有頁共用，預設 cm） |

3D 模型直接用這套座標：每台車的模型放在它的軸值上（`static/room/carts.js`），參考點和量測時一樣，
距離量測（例如 HATS 嘴到 DUT）用的就是房間 cm。模型本身的大小在 `static/room/spec.js`，只影響畫面。

**舊的 setup**（公尺、舊軸 id，例如 `hats.mrp`）啟動時自動轉成房間 cm，原檔留在 `data/setups/_old/`；
到不了的值改成最近的端點，沒有馬達的軸拿掉，都寫在 setup 的 `warnings`（載入時顯示在上方）。
內建的 14 個 Teams 範例也已轉好（每個有 2 條這樣的警告：桌面高度）。舊 setup 裡的螢幕位置（Dixie 不會動）直接拿掉；
已經轉好、還帶著 `dixie.y` 的 setup 載入時會略過那一軸。

> ⚠ 需要新版 Pi 程式（會回報 `arduino_session`）。舊版 Pi 不回報時，控制中心無法偵測重開機，
> 它的軸永遠算「未歸位」，Live / ACQUA 都會拒絕。更新方式：Pi 專案 push 後重跑 Ansible。

### 非阻塞操作

- 指令執行時**只鎖那一台**的按鈕，其他裝置、切換、改名、新增、測試都照常可用
- 5 秒自動刷新只更新有變的部分，不會清掉正在輸入的數值或改名框
- 跟伺服器斷線／恢復時會跳出提示；分頁在背景時暫停輪詢，切回來立刻刷新
- 移除裝置的確認是頁面內的對話框；同一台裝置被另一個分頁佔用時會顯示 *Busy*

### 裝置狀態

| 徽章 | 意義 | 該做什麼 |
|---|---|---|
| 🟢 **Online** | Pi 正常，且 Arduino 確實有回應 | 正常，可以控制 |
| 🟢 **Busy** | Pi 正常，正在跑一個指令——可能是別的分頁、Home & park，或**直接打 Pi API 的腳本 / ACQUA 送的** | 等它跑完；按鈕會鎖住，清單上顯示是哪個指令 |
| 🟡 **No Arduino** | Pi 連得到，但 Arduino 不通 | 查那台 Pi 的 USB 線、`SERIAL_PORT`、`BAUD_RATE`、韌體 |
| 🔴 **Offline** | 連不到 Pi 的 Flask | 查網路、IP、Pi 上的容器是否在跑 |
| ⚪ **Checking** | 剛新增，第一次檢測還沒完成 | 等幾秒 |
| ◌ **No IP yet** | inventory.yml 裡有這台，但 `ansible_host` 是空的，不會去連它 | inventory.yml 填 `ansible_host`（存檔幾秒內就生效），跑 Ansible 部署 |

**黃燈代表網路完全沒問題，別再查網路了**，問題在那台 Pi 跟它的 Arduino 之間。

> 綠燈的門檻是「Arduino 真的回話了」：檢測時 Pi 會實際送一次 `?` 給 Arduino 並等回應，所以韌體沒燒錄、
> `BAUD_RATE` 設錯這類「USB 插著但 Arduino 從不回話」的情況會顯示黃燈，而不是誤導人的綠燈。

### 裝置清單 = inventory.yml

**`deploy/ansible/inventory.yml` 是唯一的裝置清單**：Ansible 用它部署，控制中心也直接讀它，沒有第二份。
要新增、移除、改名、改 IP，**只改這個檔案**（網頁上沒有 + Add / Remove，API 也沒有）：

```yaml
        pi-02:                          # Device ID（= Pi 的主機名稱 = Pi 的 PI_ID）
          alias: Front ceiling cart     # 名稱
          cart: ceiling                 # 車種（camera-lift / ceiling / dixie / hat / table）
          ansible_host: 192.168.1.33    # IP；"" = 還沒部署（No IP yet）
          # pi_port: 5000               # 選填，預設 group_vars/all.yml 的 pi_port（5000）
          # register_host: ...          # 選填，控制中心要用別的位址連這台時才填
```

- **存檔幾秒內網頁就更新**，不用重啟或重建（Docker 把 `deploy/ansible` 唯讀掛進容器）
- 寫錯時（找不到檔案、YAML 壞掉、車種打錯、IP 格式錯、兩台同一個 IP）裝置清單上方會顯示紅框說明哪一行；
  YAML 壞掉時繼續用上一次讀到的清單，不會整頁變空
- `inventory.yml` 不進版控（`.gitignore`），**每台電腦一份**：換一台電腦跑控制中心，把這個檔案複製過去就好
- Ansible 部署前會先比對：控制中心讀到的 IP / port 跟你部署用的 inventory 不一樣（例如對著另一台電腦的控制中心）就停下來說明
- 網頁上設的東西（顯示名稱、停車位置、喇叭設定、監控綁定）存在 `data/device_settings.json`，以 Device ID 對應；
  從 inventory 拿掉一台再加回來，這些設定還在

### 三種名稱

| 欄位 | 顯示位置 | 用途 | 能改嗎 |
|---|---|---|---|
| Device ID（inventory 的主機名稱） | API 網址 | 唯一識別（`/api/pi/pi-01/...`），對應 Pi 的 `PI_ID` | 改 inventory.yml（網頁設定會跟著舊 ID 留著） |
| `name`（inventory 的 `alias`） | 大標題下方小字（IP 左邊） | 正式名稱 | 改 inventory.yml |
| `alternative_name` | 大標題、裝置清單 | 好記的名稱；清空就退回顯示 `name` | 隨時在網頁上改 |

> 從命令列改含中文的顯示名稱時，請用網頁或 `curl.exe`。Windows PowerShell 5.1 的 `Invoke-RestMethod`
> 不是用 UTF-8 送 body，中文在送出前就會變成 `???`，伺服器端救不回來。

---

## Pi 健康監控（Beszel）

[Beszel](https://github.com/henrygd/beszel) 是輕量的主機監控工具：

- **hub**（資料庫）跑在這台 PC，已寫在本專案 `docker-compose.yml`，跟控制中心一起啟動。
  控制中心直接讀它的資料，**所有畫面都在控制中心裡**；Beszel 自己的網頁（8090）只有維護時才需要
- **agent**（約 4 MB）每台 Pi 一個，已寫在 Pi 專案的 `docker-compose.yml`，**預設不啟動**

控制中心每 10 秒從 hub 讀一次資料：

- 裝置清單每台下面多一行 `CPU 12% · 48°C`
- 裝置面板多一排 **Health**：Agent（Up/Down）、CPU、Memory、Disk、Temp、Load、Uptime。
  超過門檻變黃／紅：CPU 80/95%、記憶體與磁碟 85/95%、溫度 70/80°C。Agent 斷線時顯示的是最後一次收到的數值
- **History** 在控制中心裡開歷史圖表（CPU、記憶體、磁碟、溫度、負載），可切換 1h / 12h / 24h / 1w / 30d，
  滑鼠移到任一張圖上，所有圖會一起顯示同一時間點的數值；開著時每分鐘自動更新。
  資料由控制中心用 `.env` 的帳密向 hub 取得，**不用另外登入 Beszel**。
  中間有斷掉的地方 = 那段時間 Pi 或 agent 沒有回報
- **Containers**（Monitoring 頁）：那台 Pi 上每個 Docker 容器的狀態、健康檢查、CPU、記憶體
- **告警**：見下方[告警](#告警)
- 名稱、新增、刪除兩邊會同步，見下方「與裝置清單同步」

### 告警

在 Monitoring 頁右上 **Alert rules** 設定，存在 `data/alerts.json`：

| 規則 | 預設 |
|---|---|
| Monitoring agent down（agent 停止回報） | 開 |
| CPU ≥ | 90% |
| Memory ≥ | 90% |
| Disk ≥ | 90% |
| Temperature ≥ | 80°C |

- 條件要**連續成立約 20 秒**（兩次同步）才觸發，避免瞬間尖峰誤報；條件消失就自動解除
- 觸發中的告警顯示在 Monitoring 頁最上方、那台的卡片、裝置清單（⚠）和左側欄的紅色數字
- **Webhook URL**（選填）：觸發與解除時送出 `{"text": "…"}`，Teams / Slack 的 incoming webhook 都吃這個格式；
  **Send test** 可以先試送一則
- agent 斷線時不判斷 CPU 等數值（那是斷線前的舊資料）
- 觸發 / 解除紀錄只存在記憶體（最近 200 筆），重啟控制中心會清空；規則本身會保存

### 第一次設定

1. **PC**：`.env` 設好 `BESZEL_PASSWORD`，`docker compose up -d`。hub 第一次啟動時會用
   `BESZEL_EMAIL` / `BESZEL_PASSWORD` 自動建立管理員，不需要在網頁上註冊。
2. **Windows 防火牆**開放 8090（系統管理員 PowerShell）：
   ```powershell
   New-NetFirewallRule -DisplayName "Beszel hub 8090" -Direction Inbound -Protocol TCP -LocalPort 8090 -Action Allow
   ```
3. **每台 Pi**：`deploy/ansible` 裡跑 `ansible-playbook site.yml`（一台就加 `--limit pi-08`）。
   部署時就會向控制中心要 hub 位址、KEY、TOKEN 寫進 Pi 的 `.env` 並啟動 agent，名稱 = inventory 的主機名稱，
   幾秒內就會出現 Health，**不用手動做任何事**（見 [deploy/ansible](deploy/ansible/README.md)）。
   PC 換 IP 後再跑一次，Pi 才會改連新的位址。

agent 用的是 hub 的**永久 universal token**，連進來時自動註冊，不需要在 Beszel 網頁上手動新增系統。

**沒用 Ansible 部署的 Pi**（備用做法）：用 PC 的區網 IP 開控制中心（不要用 localhost，否則給 Pi 的 `HUB_URL`
會指向 Pi 自己，視窗會警告；或在 `.env` 設 `BESZEL_PUBLIC_URL`），點左側 **⚙**，展開
**Pi deployed without Ansible?**，按 **Copy** 複製那四行貼到 Pi 專案的 `.env`，確認 `PI_ID` 等於 Device ID，
再 `docker compose up -d`。也可以直接開 `http://<PC IP>:5001/#monitoring`。之後用 Ansible 部署那台時，`.env` 會被覆蓋。

### 與裝置清單同步

裝置清單是 [inventory.yml](#裝置清單--inventoryyml)，每台可以綁定一個 Beszel 系統（綁定存在 `data/device_settings.json`）。控制中心在背景每 10 秒同步一次
（在控制中心做了變更時會立刻同步），兩邊都可以改：

| 你做的事 | 結果 |
|---|---|
| Pi 的 agent 第一次連上 | 自動綁定到名稱相符的裝置（見下方比對規則），並把 Beszel 系統名稱改成裝置的顯示名稱 |
| 控制中心改名 | Beszel 的系統名稱跟著改 |
| Beszel 網頁改系統名稱 | 控制中心的 `alternative_name` 跟著改（改回跟 `name` 一樣時清空） |
| 兩邊同時改名 | 以控制中心為準 |
| 從 inventory.yml 拿掉一台 | 它的 Beszel 系統變成 Unlinked agents（歷史保留）；不要了就到 Beszel 網頁刪掉 |
| Beszel 網頁刪除系統 | 控制中心解除綁定；之後同名的 agent 再連上時會重新自動綁定 |
| Pi 重灌 / 換 SD 卡 / 換 IP 後重新部署 | agent 是新的，Beszel 會多一個以 Pi 主機名稱（= inventory 名稱，例如 `pi-02`）命名的系統。裝置原本綁的系統**不是 up** 而新的是 up 時，自動改綁到新的；舊的那筆**是 down 且沒有別台在用才刪掉**（paused / pending 的不刪，也從不批次清理） |
| Health 區塊按 **Unlink** | 解除綁定，且**不再自動綁定**（`beszel_system_id` 設成 `none`）；要恢復按 **Auto-link** 或手動 **Link** |

綁定後是用 Beszel 的系統 ID 記住的，所以**之後兩邊怎麼改名都不會斷**。

**以 inventory 為準**：Pi 的主機名稱 = `inventory.yml` 的名稱 = Device ID，agent 就用這個名字註冊。
綁定時系統會立刻被改成裝置的顯示名稱，所以「名稱剛好等於某個 Device ID、又沒人綁」的系統一定是那台 Pi 剛註冊的 agent，
上表「重灌」那列就是靠這點自動處理的（`mcc/beszel.py` `_new_agent` / `_retire`）。按過 **Unlink**（`none`）的裝置不會被自動改綁。

**自動綁定的比對規則**（只在還沒綁定時用，取第一個符合、且還沒被別台綁走的系統）：

1. Beszel 系統名稱 == **Device ID**（Pi 的 compose 把 agent 名稱設成 `PI_ID`）
2. Beszel 系統名稱 == `name` 或 `alternative_name`
3. Beszel 記錄的主機 IP == 裝置的 host

> 第 3 條只是備援：hub 跑在 Docker Desktop 裡時，看到的來源位址是 Docker 閘道（實測 `192.168.250.1`），
> 不是 Pi 的真實 IP。所以**請讓 Pi 的 `PI_ID` 等於這裡的 Device ID**。

**沒綁定到任何裝置的 agent** 會列在裝置清單下方的 **Unlinked agents**：

- 把那台 Pi 加進 inventory.yml（主機名稱 = agent 名稱）就會自動綁定
- 或到某台裝置的 Health 區塊，從下拉選單選擇 agent 再按 **Link**（同一個 agent 只能綁一台，綁到新裝置時會從舊裝置移走）

> 在 Beszel 網頁刪掉系統後，**只要那台 Pi 的 agent 還在跑，幾秒後就會重新註冊**並出現在 Unlinked agents。
> 要永久移除，請在那台 Pi 的 `.env` 拿掉 `COMPOSE_PROFILES=monitoring` 後 `docker compose up -d --remove-orphans`。

### 注意事項

- ⚠ **帳密只在 hub 第一次啟動時生效**（`beszel_data/` 還是空的時候）。之後改 `.env` 不會改到既有帳號，
  控制中心會登入失敗（Health 顯示 *Beszel login failed*）。要改密碼：先在 Beszel 網頁改，再同步改 `.env`
  並 `docker compose up -d`。
- hub 的資料（帳號、系統、歷史數據）在 `beszel_data/`，已列入 `.gitignore`。
- **⚙** 給的 `BESZEL_TOKEN` 能讓任何 agent 註冊進 hub。控制中心本身沒有登入機制（連得到的人本來就能控制機台），
  所以沒有更暴露，但不要把它貼到公開的地方。
- 不想用健康監控：刪掉 `docker-compose.yml` 裡的 `beszel` 服務與 `depends_on`，並把 `BESZEL_URL` 設成空字串，
  網頁的 Health 區塊與側欄按鈕會自動隱藏。

---

## 設定（.env）

| 變數 | 說明 | 預設值 |
|---|---|---|
| `HOST_PORT` | 控制中心網頁 / API 連接埠（僅 Docker） | `5001` |
| `INVENTORY_FILE` | 裝置清單（Ansible inventory）的位置；Docker 裡是掛進來的 `deploy/ansible` | `deploy/ansible/inventory.yml` |
| `DATA_DIR` | `data/` 的位置（舊的 `CONFIG_FILE=/app/data/pi_config.json` 也還認得，取它的目錄） | `data` |
| `FLASK_DEBUG` | Flask debug 模式（只影響 `python app.py`），**請保持 `0`** | `0` |
| `API_TOKEN` | 選填。設定後，所有會改變東西的 API（和 agent 設定）都要帶 `Authorization: Bearer <API_TOKEN>`；網頁第一次操作時會要求輸入並記在瀏覽器裡 | 空（不驗證） |
| `DEFAULT_COMMAND_TIMEOUT` / `MAX_COMMAND_TIMEOUT` | 指令逾時預設值與上限（秒）。每台 Pi 會在 `/api/status` 回報自己的值並以 Pi 為準，這兩個只在還沒成功檢測過那台時使用 | `130` / `300` |
| `DOCKER_SUBNET` | Docker 內部網路的子網段，跟實體 LAN 撞網段時才需要改 | `192.168.250.0/24` |
| `BESZEL_EMAIL` | Beszel 管理員帳號；控制中心也用它讀健康資料 | `admin@example.com` |
| `BESZEL_PASSWORD` | Beszel 管理員密碼，**必填**（沒填 `docker compose up` 會直接報錯） | — |
| `BESZEL_PORT` | Beszel 網頁連接埠 | `8090` |
| `BESZEL_PUBLIC_URL` | 選填。Pi 與瀏覽器連到 hub 的網址，例如 `http://172.18.177.10:8090`；留空 = 用你開控制中心網頁時的主機位址 | 空 |

`docker-compose.yml` 另外設定 `BESZEL_URL=http://beszel:8090`（控制中心在容器網路裡連 hub 的位址），通常不用改。

> ⚠ **`FLASK_DEBUG=1` 會啟用 Werkzeug 互動式 debugger**。服務綁在 `0.0.0.0`，任何連得到這台 PC 的人都能
> 透過瀏覽器執行任意程式碼。只在本機開發時暫時開啟。

---

## 資料存放

| 位置 | 內容 | 版控 |
|---|---|---|
| `deploy/ansible/inventory.yml` | **裝置清單**（ID、名稱、車種、IP、port），Ansible 也用它部署 | ✗（`.gitignore`，範本是 `inventory.example.yml`） |
| `data/device_settings.json` | 網頁上設的東西：顯示名稱、停車位置、喇叭設定、Beszel 綁定（以 Device ID 對應） | ✗（`.gitignore`） |
| `data/alerts.json` | 告警規則與 webhook URL（第一次在網頁上儲存時產生） | ✗（`.gitignore`） |
| `mcc/rig_survey.json` | 實測機台：房間尺寸、每台車量到的位置（cm）、Home 端、規則；軸對應表（哪根軸在哪台 Pi、行程、移動順序、能不能真的動）也從它算出來（見[實測機台](#實測機台與房間絕對座標rig_surveyjson)）。Docker 掛載這個檔案，3D 房間的 Settings 直接改它、存檔就生效；`git diff` 看過再 commit | ✓ |
| `data/room_state.json` | 每台 Arduino 的開機識別、哪幾軸已歸位、每軸最後送出的位置（重啟控制中心後保留） | ✗ |
| `data/setups/` | 3D 房間存的 setup，一個檔案一個（含 overlays，房間 cm；`key_points` = 存的時候每台車關鍵點的 x, y, z，用來發現之後改數字讓它移動了）；`_old/` 是自動轉換前的舊檔 | ✗ |
| `data/simulation.json` | 模擬模式開關，以及模擬中每根軸的「假裝位置」（與真實狀態分開） | ✗ |
| `mcc/setup_library/` | 內建範例 setup（MS Teams V5 × 14，唯讀；要改請另存一份） | ✓ |
| `beszel_data/` | Beszel 帳號、系統、歷史數據 | ✗（`.gitignore`） |

`data/device_settings.json` 第一次啟動時自動產生，**只放網頁上設的東西**（Pi 本身的資料都在 inventory.yml）：

```json
{
  "devices": {
    "pi-01": {
      "alternative_name": "",
      "beszel_system_id": "6vybygh6a8h4829",
      "beszel_name": "Camera lift cart",
      "park": { "ESP": 120 },
      "speakers": { "target_cm": 140 }
    }
  }
}
```

- `beszel_system_id`：綁定的 Beszel 系統 ID；`""` = 還沒綁定（可自動綁定）、`"none"` = 手動解除綁定（不再自動綁定）
- `beszel_name`：上次同步時兩邊一致的名稱，用來判斷之後是哪一邊改了名，**不要手動改**
- `park`：停車位置，鍵是韌體的絕對移動指令（`SXMA` / `SYMA` / `SZMA` / `RM` / `ESP` / `TO`），沒列出的軸停在歸位位置
- `speakers`：Camera lift cart 的喇叭設定（`target_cm`、`column_commands`），只存改過的，`{}` = 全部預設
- **從舊版升級**：舊的 `data/pi_config.json`（以前裝置清單和設定混在一起）第一次啟動時只拿走上面這幾個設定，
  IP / 名稱一律以 inventory 為準；之後不再使用，確認沒問題可以刪掉
- **只存設定**：連線狀態只放在記憶體，輪詢不會一直改寫檔案
- **可以直接手動編輯**：伺服器偵測到檔案修改時間改變就重新讀取，不用重啟
- **壞掉時不會被覆蓋**：JSON 格式錯誤時，伺服器把壞檔另存成 `device_settings.json.broken-<時間>`、記錄錯誤，
  繼續用記憶體裡的設定；修好檔案後自動重新讀取

> Docker 掛載的是整個 `data/` **目錄**而不是單一檔案：bind-mount 一個還不存在的檔案時，Docker 會建出同名的
> **目錄**，程式寫入失敗——改的設定重啟後就消失，卻沒有任何錯誤訊息。

---

## API 端點

網頁用的就是這組 API，也可以給外部程式呼叫。所有回應皆為 JSON，含 `status`（`success` / `error`），
錯誤時另有 `error` 說明原因。

| 方法 | 路徑 | 用途 |
|---|---|---|
| `GET` | `/api/health` | 服務存活檢查（Docker healthcheck / Ansible），回報是否需要 token |
| `GET` | `/api/pis` | 所有裝置（= inventory.yml）+ 狀態 + 健康資料 + inventory 的錯誤（從記憶體回傳，不等 Pi） |
| `GET` | `/api/pi/<id>` | 單一裝置，當下即時檢測（最多等 8 秒） |
| `GET` | `/api/pi/<id>/commands` | 那台 Pi 的指令表（按鈕、逾時、歸位順序） |
| `GET` | `/api/pi/<id>/home-check?command=SXMA,500&command=...` | 哪些指令會動到「自 Arduino 重開後還沒 Home」的軸（`unhomed` 列出指令、軸、要按的 Home）；什麼都不送，Devices 頁送出前用它跳警告 |
| `POST` | `/api/pi/<id>/positions` | 問那台每一軸在哪裡（只送位置查詢，不會動）：`axes` 每軸 `axis`、`command`、`answer`（韌體原文）、`value`、`unit`、`absolute`、`reads`（`false` = 回答只證明 Home 過、不是位置：桌子 `TP`）、`state`（`known` / `needs_home` / `no_answer`）；Pi 連不到時依車種列出所有軸、全部 `no_answer`。`known` 的軸記成已歸位、位置照回答（跟 3D 房間、Live 用的是同一份） |
| `PATCH` | `/api/pi/<id>` | 修改 `alternative_name`、停車位置 `park`、喇叭設定 `speakers` |
| `GET` | `/api/pi/<id>/speakers` | Camera lift cart：1–8 號喇叭各要送什麼（`?height_cm=` 指定高度）；只計算，不送指令 |
| `POST` | `/api/pi/<id>/beszel` | 綁定 / 解除綁定 Beszel 系統 |
| `GET` | `/api/pi/<id>/health/history` | 健康數據歷史（網頁的 History 圖表） |
| `GET` | `/api/pi/<id>/containers` | 那台 Pi 上的 Docker 容器與資源用量 |
| `GET`/`POST` | `/api/pi/<id>/test` | 測試連線（請 Arduino 回應一次） |
| `POST` | `/api/pi/<id>/command` | 送韌體指令 |
| `GET` | `/api/pi/<id>/log` | 那台 Pi 最近 50 個指令與 Arduino 的回應（不論誰送的） |
| `GET` | `/api/beszel` | 健康監控狀態 + 未綁定的 agent |
| `GET` | `/api/beszel/agent-env` | 產生 Pi `.env` 的 agent 設定 |
| `GET` | `/api/alerts` | 告警規則、觸發中的告警、最近的觸發 / 解除紀錄 |
| `PUT` | `/api/alerts` | 儲存告警規則 / webhook URL |
| `POST` | `/api/alerts/test` | 對 webhook 送一則測試訊息 |
| `POST` | `/api/motion/jobs` | **ACQUA 送擺位**：`{label, targets: {pi: {SZMA: 350}}}`，馬上回 `job_id` |
| `GET` | `/api/motion/jobs/<id>` | ACQUA 輪詢：`running` / `done` / `error` / `aborted` + `positions` |
| `GET` | `/api/room/axes` | 軸對應表（順序 = 移動順序） |
| `GET` | `/api/room/survey` | 實測機台（cm）：每根軸的兩端、Home 端與座標、`scale`、推估標記、規則、追蹤點 |
| `PATCH` | `/api/room/survey/carts/<id>` | 3D 房間改一台車的數字（都任選）：`{"tracked_point": {"distance": 15, "above": 57}, "rotation_radius": 30, "offsets": {"speaker_height": 13}, "points": {"x": [{"fw": 0, "cm": 30, "from": "left"}, {"fw": 2808, "cm": 30, "from": "right"}]}, "fixed": {"y": {"cm": 17, "from": "elevator"}}, "places": {"cameras": {"left": {"x": {"cm": 193.5, "from": "left"}}}}}`。cm 0 ~ 500（`above` −500 ~ 500）；`points` 要送那根軸全部的點、cm 不能超出房間、`fw` 在那個 channel 的範圍內（例如 `E` 82 ~ 182）；`fixed` / `places` 是離 `from` 牆幾 cm（`from` 要是那根軸的牆）；`fixed` / `places` / offsets 只能改那台車已經有的、不能超出房間；指向某面牆的 offset（喇叭前端、螢幕正面）從車能在的任何位置量都不能穿過那面牆。喇叭兩列底面到底面不能小於喇叭高度。寫進 `mcc/rig_survey.json`（原地寫，保留排版和換行），回新的 survey；不合規則回 `400`、有 job 在跑回 `409`，什麼都不存 |
| `GET` | `/api/room/carts/<id>/home` | 這台車 Home 會依序送哪些指令（只計算） |
| `POST` | `/api/room/carts/<id>/home` | **Home this cart**：那台 Pi 的 Home 順序加上規則，一個一個送（job，`202`）；模擬模式只模擬 |
| `GET` | `/api/room/live` | 每根軸目前位置、目前的 setup 工作、相關裝置狀態 |
| `POST` | `/api/room/apply` | **移動到一個 setup**（馬上回 job，背景一次一軸執行）；加 `"check": true` 只檢查、回計畫（`200`），什麼都不動 |
| `POST` | `/api/room/move` | 移動單一軸（同樣是 job，也可 `"check": true`） |
| `GET` | `/api/room/jobs` / `/api/room/jobs/<id>` | setup 工作進度（輪詢到結束） |
| `POST` | `/api/room/stop` | 停止目前的 setup（正在動的那一軸會走完） |
| `GET` | `/api/room/current` | 最新的工作（進行中或已結束）+ 模擬設定：工作視窗每秒讀它，不會去問任何 Pi |
| `GET`/`POST` | `/api/room/simulation` | 模擬設定：查詢（含等待手動回報的工作）/ 修改 `{"on": true, "mode": "auto", "speed": 10}`（可只給其中幾項） |
| `POST` | `/api/room/jobs/<id>/finish` | 模擬手動模式：回報結果 `{"result": "done"}` 或 `{"result": "error", "error": "原因"}` |
| `GET` | `/api/scripts` | 測試腳本清單 + 最近一次執行 |
| `POST` | `/api/scripts/<id>/run` | 執行一個腳本 `{"speed": 1 ~ 100}` → `202`；已有腳本在跑或有 setup 在動 → `409` |
| `GET` | `/api/scripts/runs/<id>` | 一次執行的狀態與 log（`running` / `passed` / `failed` / `stopped` / `error`） |
| `POST` | `/api/scripts/stop` | 停止正在跑的腳本（它的工作也會停） |
| `GET`/`POST` | `/api/room/setups` | 存好的 setup：列出（每個附 `problems`：用現在量的機台檢查，套用會被拒絕的原因 + 關鍵點移動超過 0.5 cm 的）/ 新增（存下 `key_points`） |
| `GET`/`POST`/`DELETE` | `/api/room/setups/<id>` | 讀 / 更新 / 刪除一個 setup |

### `GET /api/pis`

```json
{ "status": "success", "pis": { "pi-01": {
    "host": "172.18.177.105", "port": 5000, "name": "pi-01", "alternative_name": "floor c",
    "status": "online", "running": null, "checked_ago": 2.1,
    "app_version": "main@1a2b3c4", "rig_name": "Ceiling Rig Front", "cart": "ceiling",
    "command_timeout": 130, "max_command_timeout": 300,
    "health": { "status": "up", "cpu": 12.3, "mem": 41.0, "disk": 23.5, "temp": 48.2,
                "uptime": 86400, "load": 0.42, "agent_version": "0.21.1", "system_id": "..." } } } }
```

- `host` / `port` / `name` / `cart` 來自 inventory.yml，其他設定欄位來自 `data/device_settings.json`
- `status`：`online` / `busy` / `no-arduino` / `offline` / `checking`（剛加進 inventory、還沒檢測完）/ `no-ip`（還沒有 IP，不會去連）
- `running`：這台正在跑的指令（例如 `"SXC"`），包含不是從這裡送的（ACQUA、腳本）；沒有則為 `null`
- `checked_ago`：距離上次檢測幾秒。只要有任何 API 呼叫（網頁、腳本、Ansible），背景每 5 秒檢測一次；
  30 秒沒有任何 API 呼叫就暫停，所以這個數字變大代表狀態可能過時了
- `app_version`、`rig_name`、`cart`、`command_timeout`、`max_command_timeout`：那台 Pi 上次回報的資訊。
  還沒上線過時 `cart` 用 inventory 的。`cart` 是那台 Pi `.env` 的 `CART`（`camera-lift` / `ceiling` / `dixie` / `hat` / `table`），決定那台的按鈕；
  名稱裡沒提到車種時，網頁會在裝置清單與標題下顯示它
- `health`：綁定的 Beszel 系統的健康資料；沒有綁定或沒開健康監控時為 `null`。`temp` 沒有感測器時為 `null`
- 回應最外層另有 `beszel`（同 `GET /api/beszel`），網頁每 5 秒用它更新 Unlinked agents
- 以及 `inventory`：`{"path", "error", "problems"}`——讀的是哪個 inventory 檔、讀不到的原因、哪幾台寫錯；
  網頁在裝置清單上方顯示，Ansible 部署前也用它比對是不是同一份
- 同一個 IP:port 在 inventory 裡出現兩次時，那兩台會有 `same_address_as`（裝置清單顯示紅字 **⚠ Same Pi as …**，控制鎖住）
- `cart_problem`：inventory 的 `cart` 跟 Pi 回報的車種不同時寫原因（要重跑 Ansible），否則 `null`；有值時控制鎖住

> 新增 / 移除 / 改名 / 改 IP **沒有 API**（舊版的 `POST /api/pi`、`PUT /api/pi/<id>`、`DELETE /api/pi/<id>` 已移除）：
> 裝置清單只有 inventory.yml 一份，改那個檔案就好。

### `GET /api/pi/<id>/commands`

轉發那台 Pi 的 `/api/commands`（格式見 Pi 專案 README），網頁用它產生按鈕。Pi 連不到時回 `502` / `504`。

### `PATCH /api/pi/<id>`

```json
{ "alternative_name": "Left rail", "park": { "SXMA": 200, "RM": 90 } }
```

兩個欄位都可以單獨送。回傳更新後的裝置：`{ "status": "success", "pi_id": "pi-01", "pi": { ... } }`

- `alternative_name`：空字串代表清掉（退回顯示 `name`），上限 64 字
- `park`：整組取代；值為 `null` 的軸會被拿掉，`{}` 清除全部。值不是數字時回 `400` 並指出是哪一軸
- `speakers`：整組取代，可以只給部分欄位（其他用預設），`{}` 回到預設：
  `{"target_cm": 130, "column_commands": ["SXML", "SXMR"]}`。
  `column_commands` 是左欄、右欄（`SXML` / `SXMR` / `""`），`target_cm` 0–400。
  不合規則或不認得的欄位（例如舊的 `row_offsets_cm`）回 `400`，什麼都不存。升降與每一列的高度不在這裡：在 `rig_survey.json`（3D 房間 Speakers → ⚙ Settings 改）

### `GET /api/pi/<id>/speakers`

只有 Camera lift cart（其他車回 `400`）。`?height_cm=140` 用這個高度計算，沒給就用設定的 `target_cm`。
`rig_survey.json` 讀不到或沒有量過的喇叭升降時回 `503`。

```json
{ "status": "success", "pi_id": "pi-01", "height_cm": 130,
  "layout": [[1, 2], [3, 4], [5, 6], [7, 8]], "common_reach_cm": [116, 130],
  "lift": { "esp": [82, 182], "slope": 0.99, "offset": -55.18, "reference_cm": [26, 125],
            "rows_above_cm": [90, 66, 37, 5], "estimated": false },
  "settings": { "target_cm": 130, "column_commands": ["SXML", "SXMR"] },
  "saved": {},
  "plans": [ { "speaker": 1, "name": "Speaker 1", "row": 1, "column": "left", "esp": 96,
               "reference_cm": 39.86, "column_command": "SXML",
               "reach_cm": [116, 215], "commands": ["SXML", "ESP,96"], "problem": null }, "..." ] }
```

- `lift`：從 `rig_survey.json` 來的升降：`ESP` 範圍、`reference_cm` = 那兩端時喇叭 7、8 底面離地幾 cm、
  `rows_above_cm` = 每一列中心比它高多少（上到下）、`estimated` = 列的高度還沒實測

- `plans[].commands`：依序送這些指令，那顆喇叭就到中間、`height_cm` 的高度。網頁的按鈕就是照這個送
- `plans[].reference_cm`：那個 `ESP` 讓喇叭 7、8 底面（升降的參考點）離地幾 cm；`plans[].column_command`：左右那一步
  （`""` = 不左右移動）。3D 房間用這兩個設 Height 和 Cameras in the middle
- `plans[].problem`：搆不到時寫原因（`"Speaker 1 reaches 104.5 … 203.5 cm, not 100 cm"`），否則 `null`
- `common_reach_cm`：8 顆都搆得到的高度範圍；沒有共同範圍時為 `null`
- `saved`：實際存起來的設定（沒改過的欄位不在裡面）

### `POST /api/pi/<id>/beszel`

```json
{ "system_id": "6vybygh6a8h4829" }
```

| `system_id` | 效果 |
|---|---|
| 系統 ID | 綁定到這個系統（如果已經綁給別台，會從那台移走）；下次同步會把系統名稱改成這台的顯示名稱 |
| `null` | 解除綁定，且不再自動綁定 |
| `""` | 解除綁定，恢復自動綁定 |

系統 ID 不存在時回 `404`。

### `GET|POST /api/pi/<id>/test`

請 Arduino 回應一次。回應一定含 `pi_status`（成功或失敗都有），方便直接得知原因：

```json
{ "status": "error", "pi_status": "no-arduino", "error": "SERIAL_DISCONNECTED" }
```

該台正在跑指令時回 `409`（不論指令是從這裡還是從 Pi 本機送的）。

### `POST /api/pi/<id>/command`

指令字串直接對應韌體指令表（`SXC`、`SXH`、`SXMA,500`、`SXMR,-20`、`RM,90`、`ESP,120`、`TO,750`……完整列表見 Pi 端 `commands.py`）。

```json
{ "command": "SXC", "timeout": 40 }
```

- `timeout`（選填，秒）：等待 Arduino 回應的上限。**不帶就用那台 Pi 回報的 `COMMAND_TIMEOUT`**（預設 130），
  上限是 Pi 回報的 `MAX_COMMAND_TIMEOUT`（預設 300）。PC 一定會把確定的數字轉發給 Pi，並且多等 5 秒，
  兩邊的逾時永遠一致
- 指令必須是**單行**、最多 64 字元（原因見[設計備註](#設計備註)）
- **同一台同時只能跑一個指令**：前一個還沒結束時再送，立即回 `409`（`"busy": true`）。
  Pi 本身也會檢查，所以直接打 Pi API 的腳本送的指令一樣擋得住

成功時 Pi 的回應原樣放在 `pi_response`：

```json
{
  "status": "success", "pi_id": "pi-01", "command": "SXMA,500",
  "pi_response": {
    "arduino_result": "OK",
    "arduino_response": ["Calling move x", "Max Travel = 1000", "moving toward: 500", "OK"]
  }
}
```

- `arduino_result`：`"OK"`，或 `"ERROR"`（韌體拒絕或做不了，原因在 `arduino_response`，例如
  `["Range must be between 82cm to 182cm", "ERROR"]`、超出行程的 `Exceeded Max travel.`；
  連線本身正常，所以還是 200）。網頁把超出範圍標成 **Out of range**

### `GET /api/pi/<id>/log`

轉發那台 Pi 的 `GET /api/log`：最近 50 個指令（最新在上，不論誰送的），Devices 頁的指令紀錄就是它。

```json
{ "status": "success", "pi_id": "pi-01", "now": 1765260000.5, "running": null,
  "log": [ { "id": 7, "command": "ESP,200", "at": 1765259990.0, "running": false, "seconds": 0.1,
             "lines": ["Range must be between 82cm to 182cm", "ERROR"], "result": "ERROR", "error": null } ] }
```

- `at`、`now` 都是 **Pi 的時鐘**：用 `now - at` 算多久以前，PC 跟 Pi 時鐘不同步也不影響
- 正在跑的指令 `running: true`、`seconds` 是目前經過的秒數、`lines` 是到目前為止收到的行
- `result` 是 `"OK"` / `"ERROR"`，沒收到收尾（逾時、斷線）時是 `null`、原因在 `error`
- Pi 還是舊版、沒有這個端點：`404`，多一個 `"outdated": true`（重新部署那台 Pi 即可）

### `GET /api/beszel`

```json
{ "status": "success", "beszel": {
    "enabled": true, "connected": true, "error": null, "systems": 3,
    "unlinked": [ { "system_id": "h6jr5of5mg7mc7z", "name": "pi-03", "host": "...", "status": "up" } ] } }
```

`unlinked`：Beszel 裡有、但沒有綁定到任何裝置的系統。

### `GET /api/pi/<id>/health/history`

`?range=1h`（預設）/ `12h` / `24h` / `1w` / `30d`。對應 Beszel 存的平均值：1h 每 1 分鐘一筆、12h 每 10 分鐘、
24h 每 20 分鐘、1w 每 2 小時、30d 每 8 小時。

```json
{ "status": "success", "pi_id": "pi-01", "range": "1h", "ranges": ["1h", "12h", "24h", "1w", "30d"],
  "from": 1767320000, "to": 1767323600, "interval": 60,
  "points": [ { "t": 1767323045, "cpu": 12.5, "mem": 40.1, "disk": 7.7, "temp": 51.2, "load": 0.42 } ] }
```

- 時間都是 Unix timestamp；`from` / `to` 是整個區間，`points` 由舊到新
- `temp` 取最熱的感測器，沒有感測器時為 `null`
- `404`：裝置不存在，或沒有綁定 agent；`400`：range 不對或沒開健康監控；`502`：連不到 hub

### `GET /api/pi/<id>/containers`

```json
{ "status": "success", "pi_id": "pi-01", "containers": [
    { "name": "pi-arduino-controller", "image": "ghcr.io/…", "status": "Up 2 hours", "health": "healthy",
      "cpu": 3.1, "memory": 48.0, "updated": 1767323045 } ] }
```

依 CPU 由高到低；`memory` 單位 MB；`health` 是 Docker 健康檢查（`healthy` / `unhealthy` / `starting`，沒設定時為 `null`）。
錯誤碼同 health/history。

### `GET /api/alerts` / `PUT /api/alerts`

```json
{ "rules": { "agent_down": { "enabled": true },
             "cpu":  { "enabled": true, "threshold": 90 }, "mem":  { "enabled": true, "threshold": 90 },
             "disk": { "enabled": true, "threshold": 90 }, "temp": { "enabled": true, "threshold": 80 } },
  "webhook_url": "https://…" }
```

`PUT` 送上面的格式（兩個欄位都可以單獨送；門檻 1–100，溫度 1–150）。`GET` 另外回傳：

- `active`：觸發中的告警 `[{ device_id, rule, text, value, since }]`（`GET /api/pis` 也會附上 `alerts`）
- `events`：最近的觸發 / 解除紀錄（最新在前，最多 200 筆，只在記憶體）
- `webhook_error`：上一次 webhook 送失敗的原因

`POST /api/alerts/test`：送一則測試訊息到目前的 webhook URL；沒設定時回 `400`，送失敗回 `502`。

### `POST /api/motion/jobs`（給 ACQUA Automation 用）

規格在 ACQUA 專案的 `docs/MCC_MOTION_API.md`，ACQUA 的 `acqua/crane.py`（`HttpCrane`）就是照這個送：

```json
{ "label": "location2",
  "targets": { "pi-05": { "SXMA": 300, "SYMA": 1100, "SZMA": 450, "RM": 0 },
               "pi-01": { "ESP": 120 } } }
```

指令鍵就是韌體的**絕對移動指令**：

| 鍵 | 軸 | 數值 |
|---|---|---|
| `SXMA` / `SYMA` / `SZMA` | 滑軌 | 離歸位開關幾 mm |
| `RM` | 旋轉（HAT、ceiling cart） | 角度，-180 ~ 180 |
| `ESP` | Camera lift 升降 | 韌體數值 82 ~ 182（不是離地 cm：82 → 喇叭 7、8 底面 26 cm、182 → 125 cm） |
| `TO` | 桌面打開的高度（table cart） | mm，725 ~ 775 |

⚠️ 舊的 `SXM` / `SYM` / `SZM` / `TM` 已經不收（回 `400`，訊息會列出正確的鍵）；ACQUA 的 `acqua/crane.py` 要改成上面的鍵，
裝置 ID 也要用 `pi-01` ~ `pi-07`。

收到之後控制中心這樣處理：

1. **翻譯**：每個「裝置 + 指令」對照軸對應表（`rig_survey.json`；`pi-05` + `SZMA` → `hat.z`），
   韌體數值換回房間 cm / 度，交給和 3D 房間**同一個 setup 工作**。送來的順序不重要
2. **先全部檢查**，有任何一項不通過就整個拒絕、一軸都不動，`error` 是一句看得懂的原因（ACQUA 會照抄記錄）：

   | 狀態碼 | 什麼時候 |
   |---|---|
   | `400` | 裝置不在軸對應表（例如 `pi-003`）、不認得的指令鍵、那台 Pi 沒有這個軸、不是數字、超出行程或韌體範圍（例如 `ESP,200`） |
   | `409` | 已經有工作在跑、某台裝置正在執行別的指令（例如有人在網頁手動操作）、**某根軸自 Arduino 重開後還沒 Home**（`error` 寫是哪根、要按哪個 Home） |
   | `503` | 某台裝置不在清單 / offline / no-arduino，或某根軸還沒量完（`rig_survey.json` 裡還有 `estimated`） |
   | `401` | 有設 `API_TOKEN` 但沒帶或帶錯 |

3. **執行**：照軸對應表的順序**一次一軸**；不會自動歸位（還沒歸位的軸在第 2 步就被拒絕）；已經在目標的軸不送指令
4. 回 `202 {"status": "success", "job_id": "4766a66731a7"}`

然後 ACQUA 每秒 `GET /api/motion/jobs/<job_id>`：

```json
{ "status": "success",
  "job": { "job_id": "4766a66731a7", "label": "location2", "state": "done", "error": null,
           "positions": { "pi-05": { "SXMA": 300, "SYMA": 1100, "SZMA": 450, "RM": 0 }, "pi-01": { "ESP": 120 } },
           "progress": { "done": 5, "total": 5, "unchanged": 0 }, "eta_seconds": 36.0,
           "simulated": false } }
```

- `state`：`running` → `done` / `error` / `aborted`（不會出現 `queued`，收到就開始）
- `done` 的條件：每個指令都回 `OK`。韌體回 `ERROR`（超出範圍、超出行程）就是 `error`，例如 `"pi-05 HAT cart — Z: SZMA,450: beyond the calibrated travel (...)"`
- `positions` 只在結束時給：每根要求的軸最後在哪（韌體數值）；失敗那一軸位置未知就不列
- `progress`、`eta_seconds`、`simulated` 是額外資訊，ACQUA 不需要讀
- 找不到 job（控制中心重啟過）回 `404`

> ⚠️ ACQUA 的 `acqua/crane.py` 目前寫 `pi-001` ~ `pi-007`，這邊是 `pi-01` ~ `pi-07`，要改成兩位數才對得上
> （現在送三位數會回 `400 "pi-003: no such device"`）。

### `POST /api/room/apply`（3D 房間 / 用房間座標表示的 setup）

```json
{ "name": "0915-1", "source": "acqua",
  "axes": { "hat.z": 120, "hat.rot": 90, "frontTable.table": "folded" } }
```

- `axes` 的鍵是 `/api/room/axes` 的軸 id，值是房間座標 cm（線性軸）/ 度（旋轉）/ 選項名稱（`folded`、`top`…），不用換算成韌體數值
- 也可以送 `{"setup_id": "..."}` 套用這裡存好的 setup
- **先全部檢查才開始動**，任何一項不通過就回錯誤、一軸都不動：
  - `400`：未知的軸、不是數字、超出行程 → `problems` 列出每一項
  - `400`：違反順序規則 → `problems` 例如 `Y: Front table ≥ HAT ≥ Rear table: moving … leaves … behind …`（途中才違反的加 `on the way`）
  - `409`：有 setup 正在跑、裝置正在執行別的指令 → `problems` 列出每一台；
    有軸自 Arduino 重開後還沒 Home → `problems` 是 `Not homed: <軸> (<裝置> <Home 指令>)`；
    順序規則裡有車位置未知 → `where <軸> is, is not known`
  - `503`：裝置不在清單 / 不在線上，或軸還沒量完（`rig_survey.json` 還有 `estimated`）→ `problems` 列出
- `"check": true`：同樣的檢查，通過就回 `200` 和會執行的 job（`check: true`），**什麼都不動**（3D 房間跳確認視窗前先問這個）
- 通過就回 `202` 和 job（這時還沒動完）：

```json
{ "status": "success", "job": { "id": "3f9c1a2b4d5e", "name": "0915-1", "state": "running",
    "index": 0, "eta": 42.5, "unchanged": ["hat.rot"],
    "steps": [ { "kind": "move", "axis": "hat.z", "device": "pi-05", "command": "SZMA,729", "state": "pending",
                 "from": 47, "to": 120, "error": null }, ... ] } }
```

然後每秒 `GET /api/room/jobs/<id>`，直到 `state` 不是 `running` / `aborting`：

| `state` | 意思 |
|---|---|
| `running` | 進行中；`index` 是正在處理第幾步，該步的 `state` 是 `moving`（Home this cart 的步驟是 `homing`，`kind: "home"`） |
| `aborting` | 收到停止，正在等目前這一軸走完 |
| `done` | 全部到位 |
| `error` | 某一軸失敗，`error` 說明原因，後面的軸 `skipped`（沒動） |
| `aborted` | 被停止，沒做的軸 `skipped` |

- 已經在目標位置的軸不會送指令，列在 `unchanged`；全部都在位置上時直接回 `state: "done"`、`steps: []`
- 完成的 job 只保留在記憶體（最近 20 個），控制中心重啟就查不到了
- setup 執行期間，手動對同一台裝置送指令（網頁按鈕、`/api/pi/<id>/command`）會回 `409`

### `GET /api/room/live`

```json
{ "axes": { "hat.z": { "value": 120, "estimated": false, "known": true, "homed": true, "ready": true }, ... },
  "job": { ... 目前（最近一次）的 job ... },
  "devices": { "pi-05": { "status": "online", "name": "HAT cart", "homed": ["SX", "SY"] } },
  "config": { "path": "/app/mcc/rig_survey.json", "error": null },
  "simulation": false }
```

- `ready: false`：那一軸在 `rig_survey.json` 還有 `estimated`（還沒量完），不會真的動
- `known: false`：位置未知——還沒歸位，或（升降這種不用歸位的軸）開機後還沒送過指令（`value` 是 Home 位置，沒有 Home 的軸是最低點，只給 3D 畫面用）
- `homed: false`：那一軸自 Arduino 上次開機後還沒歸位（模擬：還沒模擬歸位）；Live 的拉桿鎖住、那台車發紅光，setup 會被拒絕（`409`）
- `estimated: true`：正在移動中（依標稱速度推算）或位置未知

### `GET /api/beszel/agent-env`

回傳給 Pi `.env` 的四行（`env`：`COMPOSE_PROFILES`、`BESZEL_HUB_URL`、`BESZEL_KEY`、`BESZEL_TOKEN`），
另外也分開回傳 `hub_url`、`key`、`token` 給 Ansible 使用。有設 `API_TOKEN` 時需要 token（內含 Beszel 註冊 token）。
第一次呼叫時會在 hub 建立永久 universal token。頁面是用 localhost 開的話，`warning` 會提醒 `HUB_URL` 不能用。

### 狀態碼

| 狀態碼 | 意義 |
|---|---|
| `200` | 成功 |
| `400` | 請求有問題：body 不是 JSON 物件、欄位缺失或格式錯（錯誤訊息會說是哪一種） |
| `401` | 有設 `API_TOKEN`，但請求沒帶或帶錯 `Authorization: Bearer <API_TOKEN>` |
| `404` | 該裝置不在 inventory.yml；`/api/` 底下不存在的路徑也一律回 JSON |
| `409` | 該裝置正在跑另一個指令（從這裡或從 Pi 本機送的） |
| `500` | 伺服器內部錯誤，或 `data/device_settings.json` 存檔失敗（細節在伺服器 log） |
| `502` | 連不到 Pi、Pi 回報錯誤（含 Arduino 斷線），或連不到 Beszel |
| `504` | 連線 Pi 逾時 |

錯誤回應裡有 `pi_status` 時，代表這次失敗讓伺服器更新了裝置狀態。Pi 回 `4xx`（例如 Pi 看不懂請求）時不改狀態——
Pi 有回應，就不該被標成離線。

---

## 用 Ansible 部署多台 Pi

`deploy/ansible/` 對 inventory 裡的每台 Pi：裝 Docker → 取得程式碼或拉 image → 自動找 Arduino 的序列埠 →
產生 `.env`（含健康監控設定，從這裡的 `/api/beszel/agent-env` 取得）→ 啟動 → 等健康檢查 → 問這裡看不看得到它。
可以重複執行，沒有變更時不會動到任何東西。**不用註冊**：控制中心讀的就是同一份 `inventory.yml`；
部署前會先確認控制中心讀到的 IP / port 跟你的 inventory 一樣，不一樣（例如 `pc_urls` 找到的是另一台電腦的控制中心）就停下來說明。
還沒填 `ansible_host` 的 Pi 在網頁上顯示 **No IP yet**。

```bash
cd deploy/ansible
cp inventory.example.yml inventory.yml && nano inventory.yml
ansible-playbook site.yml
```

第一次設定（裝 WSL / Ansible、SSH key、建立 inventory、部署、疑難排解）照 [`deploy/ansible/TUTORIAL.md`](deploy/ansible/TUTORIAL.md) 一步步做；
指令與變數速查見 [`deploy/ansible/README.md`](deploy/ansible/README.md)。

---

## 測試

```bash
pip install -r requirements.txt pytest
python -m pytest
```

不需要 Pi 或 Beszel hub（共用的假 Pi 和小型實測機台 `rig_survey.json` 在 `tests/conftest.py`）。

**重新量機台不會讓測試壞掉**：要用整台機台的測試讀的是 `tests/rig_survey_sample.json`（`helpers.SAMPLE_SURVEY`），
`mcc/rig_survey.json` 某一版凍結的複本，所以預期的數字固定；程式不讀它。真正的 `mcc/rig_survey.json` 由
`test_bundled_survey.py` 檢查，只查跟數字無關的事。改 `mcc/rig_survey.json` 的數字不用動任何測試；
改它的**結構**（加車、加軸、加欄位）時，樣本也要照樣改，否則 `test_bundled_survey.py` 會說哪裡不一樣。


| 檔案 | 內容 |
|---|---|
| `test_pc.py` | 裝置清單、逾時決定方式、Pi 的 busy / 409 對應、指令表與指令紀錄（`/log`，含舊版 Pi 的 404）轉發、健康歷史、容器、停車位置、告警、API token |
| `test_room.py` | 從 `rig_survey.json` 建出的軸對應表（21 軸、哪幾軸還沒量完、每台車的 Pi 和韌體軸）、移動順序、未歸位就拒絕（不會自動歸位）、Arduino 重開後要重新手動歸位、移動中 / 兩軸之間 Arduino 重開、失敗與停止、送出前的檢查、setup 存取、overlays（cm）、Teams 範例的 HATS 嘴與喇叭高度 |
| `test_choices.py` | 兩個位置的機構：桌子 folded / open（open = 設定桌面高度，收著時一定送 `TO`）、模擬裡的狀態、Home 在最大那端；舊 setup 轉換（公尺 → 房間 cm、到不了的值改成端點並警告、overlays、存檔前留備份） |
| `test_homing.py` | 哪些指令需要先歸位（絕對移動、`SXML` / `SXMR` / `RT` / `RB`；相對移動、升降不用）、Devices 頁的 home-check（校正指令算、Home 失敗不算、重開後忘記）、`/preview` 頁（只讀假資料、不送任何指令、按鈕與 Pi 指令表一致、沒有校正按鈕）、確認視窗（在 node 跑真的前端：5 種車的**每一顆按鈕**都照同一個規則——查詢直接送，其他先問、格式一樣、Cancel 什麼都不送；按鈕名稱寫進視窗；自訂指令、喇叭、Home & park 用同一種視窗逐步列出；先送 Home 的軸不警告、沒 Home 的警告併在同一個視窗）、鎖定（每種問題各自鎖住全部按鈕與輸入欄、寫出原因、按鈕照樣顯示；Busy 只等不鎖；Test 在 Offline / No Arduino 仍可按；鎖住時就算點到也不送）、**Pi page ↗**（有 IP 就能開、任何狀態都能開、新分頁開 `http://<host>:<port>/`、不送任何東西；沒 IP 停用） |
| `test_positions.py` | Check all positions：讀韌體回答（數字含 `0` = Known、`Rotation: T` / `B` = Known、`needs homing` / `Rotation: U` = Needs Home、`ERROR` = No answer）、5 種車各問哪些軸（從指令表，`ERC` 不算）、位置查詢都不會動也不需要 Home、API 只送查詢、Known 記成已歸位與位置（樣本機台：攝影機滑台 0 = right、最遠 = left、Dixie T / B、HAT 旋轉、天車 X、升降）、桌子 `TP` 只記已歸位、第一個失敗後其餘不問、Pi 連不到時依車種列出全部軸、升降標成絕對位置；面板（在 node 跑真的前端：每台有 IP 的都問、不跳確認不送移動指令、馬上打開再一台台填、上方只有 `25% not done`、全部知道時綠色 `0% not done`、點名稱開那台、關閉）；Devices 頁、3D 房間、`/preview` 都載入同一個面板 |
| `test_live.py` | 用樣本機台：升降、天車未歸位被拒絕 / 手動 Home 後才動、Home 在最大那端、各種失敗訊息、停止、確認視窗的指令 = 實際送出的指令、選項設定誰（在 node 跑 live.js）、選項照檔案順序 |
| `test_survey.py` | 實測機台：每個量測點都落在量到的位置、直線與來回換算、Front ceiling Z 的 82 / 92 比例、Home 在哪一端、推估標記、沒有 X 滑軌的車在中線、Dixie 不動、Camera lift 的 Y 從 elevator 牆量到背板、位置的 `from` 要是那根軸的牆、Camera lift 滑台的兩個位置與 Home、不能旋轉的區域（四面牆 + camera 1）、壞檔案說出哪裡錯（含規則的 `kind`）；在 node 跑 `roomcoords.js`（房間座標 → 場景、Home 位置、到得了的範圍與離牆距離、還沒量的清單、某個位置能不能轉、朝向與追蹤點跟伺服器算的一樣（HAT 0° 朝 elevator 牆）、喇叭各列中心跟伺服器算的一樣（含 Settings 打字中的值）、Camera lift 的關鍵點 = 喇叭 1–8 正面中心、順序規則的上下限（含 `gap`））和 `units.js`（cm / m、範圍） |
| `test_channels.py` | 韌體軸（`SXMA` / `RM` / `ESP` / `TO`）：送出的指令與單位換算、四捨五入、韌體範圍的兩端與 ±1（82 / 182 cm、725 / 775 mm、±180°）、`ch` 與 `unit` 不合、手動送的指令怎麼影響已知位置（相對移動、`TF` 收桌、Camera 的 `SXMR` 不是相對移動） |
| `test_motion_api.py` | ACQUA 的 API：翻譯與順序、行程兩端與 ±1 的邊界、小數四捨五入、各種壞資料（文字數字、true、null、陣列、NaN、不是 JSON）、401 / 404 / 409 / 503、韌體回 `ERROR`（原因行、超出行程）、Pi 中途斷線 |
| `test_simulation.py` | 模擬設定（速度 1 / 100 邊界、0.99、100.01、inf、NaN…）、存檔與壞檔、自動模式（進度、時間依速度縮放、沒歸位就拒絕、停止、在第 1 / 中間 / 最後一軸注入失敗、注入只用一次）、手動模式、各路由 |
| `test_tracking.py` | 追蹤點（HAT 嘴 15 cm、天車黃點 20 cm、各朝向的座標；HAT 0° 朝 elevator 牆、沒寫 zero 的標 estimated、zero 要是側牆）、3D 房間改數字（寫回同一個檔案：改過的拿掉 `estimated` 但留著 label 且重讀後也一樣；原地寫、排版和 LF / CRLF 換行都保留，只有改的那項不一樣；沒改的保留、壞的不存、喇叭高度與底面到底面（比喇叭高度小不存）、只能改車子有的 offset、量測點（要送全部、不能超出房間、韌體範圍、改遠端那點整根軸變 measured）、固定座標與選項位置（從哪面牆量、Camera lift 從 elevator 牆、量的是 elevator 牆 12 cm 卻選成 Dixie 牆時喇叭前端穿牆被擋、在 HAT 的行程兩端都檢查、`from` 要是那根軸的牆、Dixie x 沒改就照舊）、有 job 在跑回 409、API）、順序規則（設定檢查、`gap` 要 ≥ 0、有 gap 時要多隔那麼遠、樣本機台的兩條、清單列出最後位置違反的 setup 從哪裡開始套用都被拒絕、最終與途中違反、位置未知、不相關的軸）、朝向規則與自動轉（0° elevator、+90° 右牆；面向 Front table −90 … 90° 直接走、背對先轉到 0°；Rear table 反過來、±180° 走近的那邊；桌子靠過來也算；遠離不轉；setup 的角度面向它就轉到那裡、自己那步省掉；最後轉回 setup 的角度；不能轉的地方 400；位置或角度不知道 409；Apply 的計畫列出轉動與原因、模擬真的照做；規則與 `plus_90` 設定檢查）、`"check": true`（回計畫不動、拒絕的跟真的一樣、不吃掉注入的失敗）、一台車的 Home（規則插在需要的指令前、桌子 `TH → TF → SYH`、實機送 Pi 自己的順序、要在線且沒有別的 job、失敗就停、模擬用 catalog 不送、手動模擬）、Camera 滑台 Home 後在 right |
| `test_keypoints.py` | 關鍵點（樣本機台）：Home 時每台在哪、Dixie 沒有、旋轉時追蹤點跟著轉、軸動了跟著動、喇叭 1–8 正面中心和滑台左右、跟 3D 房間（node 跑 `roomcoords.js`）算的一樣；setup 檢查：套用會被拒絕的原因（跟其他問題一起列出最後位置違反順序規則，只比 setup 自己設的車）、關鍵點移動（超過 0.5 cm 才算、存的時候沒記的不檢查）、存 setup 時記下 `key_points`、改了 HAT 的 `above` 後列出 setup 會標出嘴移動了 16 cm |
| `test_bundled_survey.py` | 真正的 `mcc/rig_survey.json`（不看數字）：結構跟樣本一樣、每根軸的直線通過它的每個量測點、Home、行程和指向牆的 offset 都在房間裡、檔案就是固定排版（`format_survey` 讀進寫出一字不差）、內建範例只用存在的軸和選項 |
| `test_scripts.py` | 每個腳本都要通過、只能同時跑一個、有 setup 在動時拒絕、停止、還原模擬設定、腳本失敗 / 當掉、log 上限、速度邊界、API token |
| `test_inventory.py` | 裝置清單 = inventory.yml：讀名稱 / 車種 / IP / port（含 group_vars、`register_host`、Jinja 忽略）、改檔不用重啟、寫錯會列出但不藏起那台、壞檔保留上一份；網頁設定分開存、跟著 ID 走、從舊 `pi_config.json` 只接手設定；No IP yet 不會去連；兩台同 IP 會標出；Beszel 重灌後自動改綁新 agent、舊紀錄只在 down 且沒人用時刪、可用的 agent 不會被換掉、Unlink 過的不動；inventory 的車種跟 Pi 實際跑的不同會標出（`cart_problem`） |
| `test_speakers.py` | 升降就是 `rig_survey.json` 量到的那條線（`ESP` 82 → 26 cm、182 → 125 cm，每列中心 78.5 / 54.5 / 30.5 / 6.5 cm 標推估）、各列由喇叭高度和兩列底面到底面疊出來（實測 10 cm、24 / 29 / 32 → 90 / 66 / 37 / 5、兩列剛好貼著也可以、高度 0 或底面到底面比喇叭高度小不行、缺欄位說出哪個）、喇叭編號、130 cm 時 8 顆各送什麼、每個計畫的參考點高度與左右指令（3D 房間用）、四捨五入、升降範圍兩端與 ±1、8 顆共同的高度、對調左右欄、沒有量過的升降就沒有計畫、設定驗證（舊的 `row_offsets_cm` 不收、存檔裡的被略過）、API（指定高度、存設定、壞設定不存、別的車沒有喇叭） |

Pi 端的序列埠協定測試在 Pi 專案裡。

---

## 故障排除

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
（帳密只在第一次啟動時生效，見 [注意事項](#注意事項)）。Beszel 網頁也會因此登不進去。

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

---

## 設計備註與已知限制

### 設計備註

- **狀態檢測在背景、每台各自獨立**：`/api/pis` 直接回記憶體裡的結果，頁面永遠不用等離線 Pi 的逾時；
  多開幾個分頁也不會多送查詢給 Arduino。每台的檢測互不等待——一台離線、要等滿 8 秒逾時，
  不會拖慢其他台的 5 秒更新。30 秒沒有任何 API 呼叫就暫停輪詢。
- **Busy 由 Pi 回報**：Pi 有指令在跑時，`/api/status` 不碰序列埠、直接回 `busy` 和指令名稱，所以從別處（ACQUA、腳本）
  送的長指令也不會讓這裡誤判成 Offline。這裡送出的指令期間則完全跳過檢測；檢測途中開始指令或收到更新的狀態時，
  那次結果也會被丟棄。
- **逾時以 Pi 為準，而且一定明確轉發**：以前 PC 沒帶 timeout 時只等 15 秒，Pi 卻預設等 130 秒——PC 先放棄、
  把裝置標成 Offline、放掉指令鎖，下一個指令再卡在 Pi 上。現在 PC 從 `/api/status` 讀 Pi 的
  `COMMAND_TIMEOUT` / `MAX_COMMAND_TIMEOUT`，每次都把確定的數字轉發給 Pi，自己多等 5 秒。
- **指令表由 Pi 提供**：按鈕、逾時、歸位順序來自每台 Pi 的 `/api/commands`，只在 Pi 維護
  一份；不同 Pi 燒了不同韌體也能各自顯示正確的按鈕。
- **指令限制單行**：Pi 會在指令後面補換行字元、原樣寫進 Serial。指令裡夾著換行的話會一次送出兩個指令，
  Pi 卻只等一個 `OK` / `ERROR`，之後的回應就全部錯位。
- **`timeout + 5` 秒緩衝**：PC 等 Pi 的時間比轉發給 Pi 的 `timeout` 多 5 秒，讓 Pi 有機會先回報明確的錯誤
  （`TIMEOUT_NO_TERMINAL` 等），而不是 PC 先斷線，變成看不出原因的連線失敗。
- **設定檔原子寫入**：先寫暫存檔再 `os.replace()`，全程持鎖；先寫檔成功才更新記憶體，存檔失敗時 API 回 500，
  不會假裝成功、重啟後才發現裝置不見。
- **壞檔不會被預設值覆蓋**：舊版讀檔失敗就回傳預設清單，下一次存檔就把整份清單蓋掉；現在會另存壞檔並保留記憶體中的清單。
- **綠燈包含 Arduino**：見[裝置狀態](#裝置狀態)。
- **後端分層**：`mcc/routes/` 只處理 HTTP（解析、驗證、回應），邏輯在 `devices` / `monitor` / `beszel` / `alerts`
  模組，共用物件集中在 `services.py`；`create_app()` 組裝全部。測試直接替換 `services` 裡的物件，不用啟動背景執行緒。
- **前端分檔、不需要 build**：`static/js/` 依功能分成 7 個一般 script，照順序載入、共用全域範圍；只有 `main.js` 在載入時執行。
- **健康監控全部原生**：數值、圖表、容器、告警都由控制中心向 Beszel 取資料自己畫，風格一致、不用登入 Beszel；
  Beszel 只負責收集與儲存。
- **告警要連續兩次成立才觸發**：一次 CPU 尖峰不會吵人；agent 斷線時不判斷數值（那是斷線前的舊資料）。
- **停車位置跟著指令表走**：以韌體的絕對移動指令（`SXMA`…）為鍵、欄位從 Pi 的指令表產生，韌體加了新軸不用改控制中心。
- **前端非阻塞**：所有請求經過 `core.js` 的 `api()`——一定有逾時、不拋例外、非 JSON 回應（例如 proxy 的 HTML 錯誤頁）
  也轉成看得懂的訊息。
- **前端不用 inline `onclick`**：按鈕用 `data-*` 屬性 + 單一事件委派，顯示文字一律跳脫，後端也限制裝置 ID 字元，
  避免名稱裡的引號變成可執行的 JS。
- **靜態檔網址帶版本號**（`?v=<啟動時間>`）：重新 build 後瀏覽器一定拿新的 JS/CSS，不會用舊快取呼叫已經改過的 API。
- **兩邊同步用「上次一致的名稱」判斷誰改了名**：`beszel_name` 記錄上次同步時兩邊一致的名稱。
  只有 Beszel 那邊跟它不同 → Beszel 改的，拉回來；控制中心這邊不同 → 推過去；兩邊都不同 → 控制中心為準。
  不這樣做的話，每次同步都分不出「哪邊是新的」，名稱會被來回覆蓋。
- **綁定用 Beszel 系統 ID，不用名稱**：名稱只在第一次自動綁定時用來比對，之後兩邊改名才不會斷線。
- **Beszel agent 用 universal token 自動註冊**：新增 Pi 不必在 Beszel 網頁上手動操作；token 設為永久，
  hub 重啟後仍有效（預設的臨時 token 一小時就失效）。
- **`debug` 預設關閉**：見[設定](#設定env)的警告。

### 已知限制

- **必須是單一程序**：狀態快取和指令鎖都在記憶體裡。Docker 裡用 gunicorn **1 個 worker** + 16 threads；
  不要調高 worker 數，多個 worker 會各自上鎖、各自輪詢。
- **指令紀錄存在每台 Pi 的記憶體裡**（最近 50 筆）：Pi 容器重啟就清空。告警的觸發 / 解除紀錄只存在伺服器記憶體，重啟會清空。
- **Home & park 由瀏覽器依序送出**：執行途中關掉或重新整理頁面，剩下的步驟就不會送。
- **桌子的 `TP` 不回高度**（`arduino_script/Table_Cart_released.ino`）：它印的是 `table_position / 586`，只會是 0 或 1，所以 Check all positions 只拿它證明 Home 過，高度和打開 / 收起照控制中心上次送的（`mcc/room/axes.py` 的 `query_reads=False`）。韌體不改。
- **`API_TOKEN` 只是共用密碼**：沒有使用者帳號，也沒有 HTTPS；讀取類的 API（狀態、健康資料）不需要 token。
  請只在受信任的區網使用。Pi 的 API 本身沒有驗證。
- **Ansible 不會刪除裝置**：從 inventory 拿掉的 Pi 要在網頁上 Remove。
- **順序規則會擋掉大部分內建範例**：job 照軸對應表的順序一次動一軸（Front ceiling → Rear ceiling → HAT → 桌子…），
  每一步之後都檢查順序。從 Home 套用 14 個 Teams 範例時，12 個會被拒絕（`on the way`：例如 Rear ceiling 先移到 205 cm，
  那時 HAT 還在 105 cm）；`teams-v5-10`、`teams-v5-14` 連最後的位置都違反（HAT Y 140 < 後面的車 205）。
  範例的數字和移動順序都還沒改。10、14 在 Setups 選單上標 ⚠（最後位置的那兩條）；中途才違反的要看套用時車在哪，選單上看不出來。

---

## 相關文件

- **Raspberry Pi 端**：`../pi-arduino-connection-test-0717/`——Pi 的部署、韌體指令表、Pi API、
  beszel-agent 啟用方式，以及單台 Pi 的唯讀本機網頁（`http://<Pi IP>:5000/`，Devices 頁的 Pi page ↗）
- **Beszel**：https://github.com/henrygd/beszel ・ 文件 https://beszel.dev

## 許可證

MIT

# 架構

Motion Control Center（MCC）是 PC 端的 Flask 程式：網頁、REST API、背景輪詢，透過 HTTP 控制每台 Raspberry Pi，
Pi 再用 Serial 控制 Arduino。部署圖與每個檔案的用途見 [README 的系統架構](README.md#系統架構)，這份只寫**怎麼分層、
資料從哪來、一個 setup 怎麼走完**，以及改程式時不能破壞的規則。

## 分層

```
瀏覽器 ── static/js/（Devices、Monitoring、Scripts 頁，一般 script）
       └─ static/room/（3D 房間，ES module）   static/motion.js、static/positions.js（兩邊共用）
   │ HTTP JSON
mcc/routes/*.py        只處理 HTTP：解析、驗證格式、回應。不放商業邏輯
   │
mcc/services.py        長駐物件（store、monitor、health、alerts、room、setups、scripts），create_app() 建一次，測試直接替換
   │
領域邏輯               mcc/room/（軸、規則、setup 工作）、devices、monitor、beszel、alerts、speakers、positions、setups
   │
I/O                    pi_client（呼叫 Pi）、storage（原子寫檔）、inventory（讀 inventory.yml）、survey.write_in_place
```

- 路由不直接碰檔案或 Pi，一律經過 `services` 裡的物件。
- `mcc/room/` 裡的檢查（`jobs.py` 的 `check_*`、`job_moves`、`review.py`、`keypoints.py`）是純邏輯：不讀檔、不連網，
  輸入是軸對應表和數字，所以能直接單元測試。
- 前端同一套公式只寫一次：房間座標、追蹤點、朝向、順序規則的上下限都在 `static/room/roomcoords.js`；伺服器在
  `mcc/room/survey.py` 用同樣的公式。兩邊一致由 `tests/test_survey.py`、`tests/test_keypoints.py` 在 node 跑真的 JS 來比對。

## 單一資料來源

每一種資料只存在一個地方，其他地方都從那裡讀：

| 資料 | 唯一來源 | 誰改它 |
|---|---|---|
| 機台的每個數字（房間尺寸、量測點、offset、規則） | `mcc/rig_survey.json`（進 git） | 3D 房間的 Settings（原地寫，保留排版與換行），或直接改檔 |
| 裝置清單（ID、車種、IP、port） | `deploy/ansible/inventory.yml`（不進 git） | 人工編輯；改檔不用重啟 |
| 每台車的按鈕、逾時、Home 順序 | 每台 Pi 的 `/api/commands` | Pi 專案；`static/catalogs.json` 只是給 `/preview` 和模擬用的複本 |
| 網頁上設的東西（顯示名稱、停車位置、監控綁定） | `data/device_settings.json` | 網頁 |
| 存好的 setup | `data/setups/`；內建範例 `mcc/setup_library/`（唯讀） | 3D 房間 |
| 歸位 / 位置狀態、模擬設定、告警設定 | `data/` 下的 JSON | 程式 |
| ACQUA 那台電腦的 IP 和 Token | `data/acqua.json`（不進 git） | ⚙ Settings 頁（`mcc/acqua.py`） |

程式碼裡**不寫機台數字**：新的量測值只改 `mcc/rig_survey.json`。測試用的是凍結的 `tests/rig_survey_sample.json`，
所以重新量機台不會讓測試壞掉（見 [TESTING.md](TESTING.md)）。

## 一個 setup 怎麼走完

3D 房間的 Apply、ACQUA 的 `POST /api/motion/jobs`（只送 `setup_id`：`SetupStore.find` 用 id 或名稱、大小寫不分找到 setup）、
測試腳本，最後都呼叫同一個 `Room.submit()`（`mcc/room/jobs.py`）。`/api/motion/*` 先過 ACQUA 的 Token
（`AcquaLink.refuse`；全域的 `API_TOKEN` 不管這段）。
只要有一項檢查不過，**一根軸都不動**：

| 順序 | 檢查 | 不過時 |
|---|---|---|
| 1 | `check_targets`：軸存在、數字有限、在行程與韌體範圍內、選項合法 | 400，列出每個問題 |
| 2 | `check_ready_for_rig`（只有實機）：軸的兩端都量過，不是 estimated | 503 |
| 3 | `_check_idle`：沒有別的 job 在跑 | 409 |
| 4 | `check_devices`（只有實機）：用到的 Pi 都在線、沒在跑別的指令 | 503；忙碌 409 |
| 5 | `check_homed`：要 Home 的軸自從 Arduino 上次重開後有人 Home 過（從不自動 Home） | 409 |
| 6 | `check_all_known`：**每一台車的每一根軸**位置都知道（不只這次要動的；選項排除的軸例外，例如收起的桌子沒有高度） | 409，列出每台車哪幾軸 |
| 7 | `check_order`：順序規則在**每一步之後**都成立（含 `gap`） | 400；位置未知 409 |
| 8 | `job_moves`：朝向規則，需要時先插入轉動（HAT 不背對靠近的桌子），最後轉回 setup 的角度 | 400（不能轉的地方、要同時面向兩邊）；位置未知 409 |
| 9 | `_plan` → runner | 實機 `RigRunner`、模擬 `SimulatedRunner`，一次一軸，照軸對應表順序 |

ACQUA 的作業在 ⚙ Ask before running 開著時不直接開始：`Room.submit(ask=True)` 把它留成 `queued`
（`_hold`，5 分鐘沒人按由 `_expire` 取消），每一頁的工作視窗（`static/motion.js`）跳 Run / Cancel；
`Room.approve` 再跑一次 `_prepare`（同一串檢查、重新規劃），通過才開始，被拒絕就繼續等；`Room.cancel` 取消。
等的時候它算「有 setup 在」（別的 setup 不收），但不鎖 Pi（`job_holding` 只看 `MOVING`），讓人能先修好再按 Run。

job 結束（含一送來就 done 的）時 `Room.on_finish` 在另一個 thread 拿到 job；ACQUA 的 job 由 `AcquaLink.job_ended`
回報給 ⚙ 綁定的 IP（`report_url` 只取 port 和路徑）。

`"check": true`（ACQUA 的 `POST /api/motion/check` 也是）跑完 1–8 只回計畫（3D 房間在確認視窗列出每一步和原因），不開始。
`review.refused()` 在列 setup 時用同樣的函式，標出 Apply 一定會拒絕的 setup。

## 房間座標

- 位置一律是**房間 cm，從某面牆量**（`from`: left / right / dixie / elevator / floor）。韌體值 ↔ 房間 cm 是每根軸量測點連成的直線。
- 方向 `heading`：0 = 面向 Dixie 牆，90 = 右牆、180 = elevator 牆、270 = 左牆。旋轉軸用 `zero`（0° 面向哪面牆）和
  `plus_90`（+90° 面向哪面牆，必須相鄰）定義：`heading = HEADINGS[zero] + sense · angle`。
- 追蹤點（HAT 嘴、天車黃點）在 `x = ref.x + d·sin(h)`、`y = ref.y − d·cos(h)`。

## 規則

`rig_survey.json` 的 `rules`，`kind` 只能是下面幾種（`RULE_KINDS`）；格式檢查在 `survey.py` 的 `_RULE_CHECKS`，
一種一個函式：

| kind | 意思 | 在哪裡執行 |
|---|---|---|
| `order` | 沿某軸，車要照順序，前一台至少多 `gap` cm | `check_order`、`ends_out_of_order`；前端 `orderBounds` 限制滑桿與輸入 |
| `facing` | 會轉的車靠近 `toward` 的車時不能背對它 | `job_moves` 自動先轉；前端 Moves 視窗說明 |
| `no-rotation` | 靠牆某範圍內不能轉 | `Survey.rotation_stops`、`job_moves`；前端 `rotationStops` |
| `before-home` | Home 某指令之前要先送另一個（桌子 `SYH` 前要 `TF`） | `home_plan` |
| `note` | 只是說明 | 3D 房間顯示 |

## 並行與程序

- **單一程序**：狀態快取、每台裝置的指令鎖、job 狀態都在記憶體裡。Docker 裡是 gunicorn 1 worker + 16 threads，不能加 worker。
- 背景執行緒：`StatusMonitor` 每 5 秒輪詢每台 Pi（30 秒沒人呼叫 API 就暫停）；`BeszelSync` 每 10 秒同步健康資料，同步完呼叫
  `AlertEngine.evaluate`。
- 每台裝置同時只跑一個指令（`monitor` 的鎖），`dispatch.py` 是唯一送韌體指令的地方：指令 API 和 setup 工作共用同一把鎖、
  同樣更新歸位狀態。

## 錯誤

| 例外 | 來源 | 轉成 |
|---|---|---|
| `RoomError(message, http_status, problems)` | setup / Home 被拒 | 那個狀態碼 + `problems` 清單 |
| `PiError(message, pi_status, http_status)` | 連不到 Pi、逾時、Pi 回錯 | 502 / 504 / Pi 的 4xx；`pi_status` 同時更新裝置狀態 |
| `SurveyError` | `rig_survey.json` 格式或 Settings 改的值不合理 | 400，不寫檔 |
| `AlertError`、`StoreError` | 設定不合理、存檔失敗 | 400 / 500 |

`/api/` 底下的錯誤都回 JSON（`mcc/__init__.py` 的 errorhandler；沒接住的例外記 log、回 500），前端 `core.js` 的 `api()` 一律有逾時、不拋例外。

## 擴充時改哪裡

| 要加 | 改這些 |
|---|---|
| 一種規則 | `RULE_KINDS` + `_RULE_CHECKS`（`survey.py`）、執行它的檢查（`jobs.py`）、前端 `roomcoords.js`、樣本 survey、測試 |
| 一台車或一根軸 | `mcc/rig_survey.json` 和 `tests/rig_survey_sample.json` 同樣的結構（`test_bundled_survey.py` 會比對）、3D 模型（`static/room/carts.js`） |
| 一個 API | `mcc/routes/` 的 Blueprint，邏輯放領域模組；README 的 API 章節 |
| 一個韌體指令 | Pi 專案的 `commands.py`；這裡更新 `static/catalogs.json` 的複本。Arduino 韌體不改 |

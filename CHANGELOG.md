# 變更紀錄

格式參考 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/)。專案沒有版本號，以日期分段；更早的細節見 `git log`。

## 未發佈

### 新增
- **⚙ Settings 頁**（左側欄齒輪）：綁定 ACQUA Automation 那台電腦的 IP 和 Token（`data/acqua.json`，不進 git；Token 不顯示、不回傳）。
  原本 ⚙ 的「健康監控怎麼裝」改從 Monitoring 頁的 **Set up agents** 開。
- **配合 ACQUA 的新 motion API**（ACQUA 的 `docs/MCC_MOTION_API.md`）：ACQUA 只送 `setup_id`（這裡 setup 的 id 或名稱，大小寫不分）。
  - `POST /api/motion/check {setup_id}`：預檢，什麼都不動，拒絕的理由跟送作業一樣。
  - `POST /api/motion/jobs {setup_id, request_id, report_url}`；輪詢的 job 帶回 `setup_id`、`request_id`。
  - 作業結束回報 `{request_id, job_id, setup_id, state, error}` 給 ⚙ 綁定的 IP（只取 `report_url` 的 port 和路徑），帶同一個 Token；
    最近 10 筆顯示在 ⚙。
  - `/api/motion/*` 一律要 ACQUA 的 Token（沒設定 503、錯 401），跟 `API_TOKEN` 分開。
- **所有位置都知道才動**：任何 setup（3D 房間 Apply / Live、ACQUA、測試腳本）要每一台車的每一根軸都知道位置才開始，
  否則 409 列出哪台車哪幾軸。不算的：這次會設定的軸（升降、停在中間的 Dixie 攝影機只能靠動一次知道）、收起的桌子的高度。移動順序沒變（防撞順序還在討論）。
- **Ask before running**（⚙ Settings，預設開）：ACQUA 送來的作業先停在 `queued`，Devices 頁和 3D 房間每一頁都跳
  Run / Cancel 的 modal（關不掉、任一頁按都算數）；Run 時重新檢查，被拒絕繼續等；5 分鐘沒人按自動取消，
  ACQUA 拿到 `aborted` 和原因。取消勾選就收到即跑。測試腳本跑的時候不問。
- 瀏覽器測試 `e2e_settings.py`、`e2e_ask.py`。
- 品質檢查一個指令跑完：`python scripts/check.py`（ruff lint、`node --check` 每個前端檔、pytest + coverage，門檻 89%）；
  `--e2e` 再跑瀏覽器測試。設定在 `ruff.toml`、`.coveragerc`，開發工具在 `requirements-dev.txt`。
- 瀏覽器測試進 repo：`e2e/`（9 支，Playwright + headless Chromium，各自開一份暫時的伺服器），`python e2e/run_all.py` 一次跑完並彙總。
- 文件：`ARCHITECTURE.md`、`DEVELOPMENT.md`、`TESTING.md`、`SOP.md`、`TROUBLESHOOTING.md`、`CHANGELOG.md`。
- 測試：告警判斷（門檻剛好、agent down、未上線、已移除的裝置）、Pi 逾時 504 / 連不到 502 / 沒有 IP 不連線。
- 測試：資料安全（寫檔失敗時舊檔完整、不留暫存檔；手改壞的 `device_settings.json` 保留設定並另存一份；存檔失敗時記憶體不變）。

### 改善（行為不變）
- `rig_survey.json` 的規則檢查拆成每種 `kind` 一個函式（`_RULE_CHECKS`），加一種規則不用改主流程。
- 3D 房間 Settings 寫回 survey 的流程拆成 `_set_number`、`_set_points`、`_edited_cart_problems`。
- setup 計畫：收集朝向規則獨立成 `_facing_rules`，單一目標的檢查獨立成 `_target_problem`。
- 告警：判斷誰該觸發的部分獨立成純函式 `over_limits`，`evaluate` 只管狀態變化與通知。
- 連不到 Pi 的錯誤保留原因鏈（`raise ... from`）。
- 測試共用 `helpers.read_text` / `read_json` / `needs_node` / `require_node` / `ROOT`：不再有沒關的檔案，不再依賴執行時的工作目錄。

### 變更（不相容）
- `POST /api/motion/jobs` 不再收 `{label, targets: {pi: {SZMA: …}}}`；ACQUA 已改成送 `setup_id`。
- 測試腳本改送範例 setup 的 id；「Both ends of the travel」拿掉（ACQUA 不能再指定韌體數值，行程兩端由 `test_live.py` / `test_channels.py` 測）。
- 模擬的「全部 Home」也把 Home 後還不知道的軸放在預設位置（同實機 Home + Check all positions）。

### 修正
- `e2e_preview_check`：跟上「每個移動都先確認、Home 也先確認」的現況；按鈕數從 `catalogs.json` 算，不寫死。
- `e2e_preview_speakers`：改用凍結的樣本 survey，重新量喇叭不會讓它壞。
- README「已知限制」：從 Home（模擬）套用 14 個內建範例，只有 `teams-v5-10`、`teams-v5-14` 被拒絕（最後位置違反 Front table ≥ HAT ≥ Rear table）。

## 2026-12-21
- Apply 的確認視窗列出伺服器規劃的每一步與原因；HAT 靠近桌子前自動轉向（`facing` 規則），最後轉回 setup 的角度。
- 順序規則加 `gap`：Front ceiling 的 Y ≥ Rear ceiling + 35 cm（韌體位置相同時兩台在房間差 35 cm）。
- 旋轉軸的 `zero` / `plus_90`：Front ceiling 與 HAT 0° 面向 elevator 牆、+90° 面向右牆。
- Front table Y 兩端量完（韌體 0 = 離 Dixie 牆 182 cm）。
- 車卡片的數值可以直接輸入，受行程與順序規則限制。
- Show 視窗與 Measured rig 圖層合成一個 View 列。

## 2026-12-17 – 2026-12-19
- 不做 Home all：改成 Check all positions（只問位置、不會動），Devices 頁和 3D 房間共用。
- 關鍵點（每台車的 x, y, z cm）畫在 3D 上；setup 存下關鍵點，survey 改了會標出移動多少。
- 3D 房間的 Settings 直接寫 `mcc/rig_survey.json`（原地寫、保留排版），看 `git diff` 再 commit。
- 測試改讀凍結的 `tests/rig_survey_sample.json`，真正的 survey 只做跟數字無關的檢查。

## 2026-12-07 – 2026-12-14
- `/preview`：Devices 頁的假資料版，按鈕不送任何指令。
- 裝置清單改成直接讀 `deploy/ansible/inventory.yml`。
- Pi page ↗：開那台 Pi 的唯讀網頁。

## 2026-11-24 – 2026-12-04
- 3D 房間、setup 工作、模擬模式、給 ACQUA 的 `/api/motion/jobs`、測試腳本。

## 2026-11-10 – 2026-11-17
- PC 端控制中心：Devices 頁、Pi client、Beszel 健康監控與雙向同步、告警、停車位置、API token、Ansible 部署。

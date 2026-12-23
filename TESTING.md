# 測試

給改程式的人：有哪些測試、怎麼跑、規則是什麼、哪些東西只能在實機上驗證。

## 一個指令

```bash
pip install -r requirements-dev.txt
python scripts/check.py           # 1 lint（ruff.toml）  2 node --check 每個前端檔  3 pytest + coverage
python scripts/check.py --e2e     # 再加 4 瀏覽器測試（e2e/，約 4 分鐘）
```

每一步都會跑（前面失敗也繼續），最後列出每一步 PASS / FAIL；全部 PASS 才回 0。少了工具那一步算失敗。
coverage 的 HTML 報告在 `htmlcov/index.html`。

只跑一部分：

```bash
python -m pytest tests/test_tracking.py -k facing     # 一個檔、名字有 facing 的
python e2e/run_all.py sidebar tracking                # 名字有這些字的 e2e
```

## 測試分層

| 層 | 在哪 | 怎麼測 | 需要 |
|---|---|---|---|
| 單元 | `tests/` | 純函式：換算、規則、計畫（`job_moves`）、告警判斷、喇叭計畫、韌體回應解析 | Python |
| 整合 | `tests/` | Flask test client 打真的路由；`FakePis` 取代 Pi；setup 工作真的跑完（模擬或假 Pi） | Python |
| 前端邏輯 | `tests/`（`needs_node`） | 在 node 跑真的 `static/` 模組，跟伺服器算的比對（座標、追蹤點、順序上下限、確認視窗、按鈕鎖定） | Node 18+ |
| 端到端 | `e2e/` | headless Chromium 開真的頁面、點按鈕、看畫面與 API；每支開自己的伺服器（port 5095–5098）、暫時的 `DATA_DIR` | Playwright + Chromium |
| 回歸 | 兩者 | 修過的錯誤都留著測試（例如天車 Y 差 35 cm 的 `gap`、HAT 背對桌子、`/preview` 不送任何東西） | |
| 負向 | 兩者 | 壞資料（文字數字、`true`、`NaN`、超出行程 ±1）、Pi 逾時 / 斷線、Arduino 重開、job 中途失敗與停止、壞的 survey | |

沒有任何測試連到真的 Pi、Arduino、Beszel hub、5001 的容器或 .81。

## 規則

1. **測試不依賴機台數字**：`tests/` 用凍結的 `tests/rig_survey_sample.json`（`helpers.SAMPLE_SURVEY`）或 `conftest.py` 的小機台；
   真正的 `mcc/rig_survey.json` 只由 `test_bundled_survey.py` 做跟數字無關的檢查（結構跟樣本一樣、點在直線上、排版不變）。
   改 `mcc/rig_survey.json` 的數字不用動任何測試；**不要把新量的數字抄進測試**。改它的結構時，樣本照樣改。
2. **mock 通過不等於實機通過**：`FakePis`、模擬模式、`fake_pi_positions.py` 只證明控制中心送出的指令和判斷是對的，
   不證明車真的走到那裡。見下面的「只能在實機驗證」。
3. **不為了通過而改預期**：測試失敗先確認是程式錯還是預期錯；預期錯要說得出為什麼（例如畫面改成先確認再移動）。
4. 共用的東西放 `tests/helpers.py`（`ROOT`、`read_text`、`read_json`、`needs_node`、`require_node`、API 小工具）與 `conftest.py`（fixture）。

## 每個測試檔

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
| `test_motion_api.py` | ACQUA 的 API（只送 `setup_id`）：用 id 或名稱找、大小寫不分、同名拒絕、不合規則的名稱、預檢不動且拒絕跟送作業一樣、未歸位 / 位置未知、Token（沒帶、帶錯、沒設定 = 503、跟 `API_TOKEN` 分開）、回報只送綁定的 IP（含一送來就 done、失敗、送不到）、Ask before running（等 Run、Cancel、5 分鐘沒人按、Run 時重新檢查且被拒絕繼續等、等的時候別的不收但 Pi 不鎖、沒東西要動不問、預檢不問、只有 ACQUA 的作業會等、舊設定檔預設會問）、⚙ Settings 不回傳 Token、壞設定檔；韌體回 ERROR、超出行程、Pi 中途斷線 |
| `test_simulation.py` | 模擬設定（速度 1 / 100 邊界、0.99、100.01、inf、NaN…）、存檔與壞檔、自動模式（進度、時間依速度縮放、沒歸位就拒絕、停止、在第 1 / 中間 / 最後一軸注入失敗、注入只用一次）、手動模式、各路由 |
| `test_tracking.py` | 追蹤點（HAT 嘴 15 cm、天車黃點 20 cm、各朝向的座標；HAT 0° 朝 elevator 牆、沒寫 zero 的標 estimated、zero 要是側牆）、3D 房間改數字（寫回同一個檔案：改過的拿掉 `estimated` 但留著 label 且重讀後也一樣；原地寫、排版和 LF / CRLF 換行都保留，只有改的那項不一樣；沒改的保留、壞的不存、喇叭高度與底面到底面（比喇叭高度小不存）、只能改車子有的 offset、量測點（要送全部、不能超出房間、韌體範圍、改遠端那點整根軸變 measured）、固定座標與選項位置（從哪面牆量、Camera lift 從 elevator 牆、量的是 elevator 牆 12 cm 卻選成 Dixie 牆時喇叭前端穿牆被擋、在 HAT 的行程兩端都檢查、`from` 要是那根軸的牆、Dixie x 沒改就照舊）、有 job 在跑回 409、API）、順序規則（設定檢查、`gap` 要 ≥ 0、有 gap 時要多隔那麼遠、樣本機台的兩條、清單列出最後位置違反的 setup 從哪裡開始套用都被拒絕、最終與途中違反、位置未知、不相關的軸）、朝向規則與自動轉（0° elevator、+90° 右牆；面向 Front table −90 … 90° 直接走、背對先轉到 0°；Rear table 反過來、±180° 走近的那邊；桌子靠過來也算；遠離不轉；setup 的角度面向它就轉到那裡、自己那步省掉；最後轉回 setup 的角度；不能轉的地方 400；位置或角度不知道 409；Apply 的計畫列出轉動與原因、模擬真的照做；規則與 `plus_90` 設定檢查）、`"check": true`（回計畫不動、拒絕的跟真的一樣、不吃掉注入的失敗）、一台車的 Home（規則插在需要的指令前、桌子 `TH → TF → SYH`、實機送 Pi 自己的順序、要在線且沒有別的 job、失敗就停、模擬用 catalog 不送、手動模擬）、Camera 滑台 Home 後在 right |
| `test_keypoints.py` | 關鍵點（樣本機台）：Home 時每台在哪、Dixie 沒有、旋轉時追蹤點跟著轉、軸動了跟著動、喇叭 1–8 正面中心和滑台左右、跟 3D 房間（node 跑 `roomcoords.js`）算的一樣；setup 檢查：套用會被拒絕的原因（跟其他問題一起列出最後位置違反順序規則，只比 setup 自己設的車）、關鍵點移動（超過 0.5 cm 才算、存的時候沒記的不檢查）、存 setup 時記下 `key_points`、改了 HAT 的 `above` 後列出 setup 會標出嘴移動了 16 cm |
| `test_bundled_survey.py` | 真正的 `mcc/rig_survey.json`（不看數字）：結構跟樣本一樣、每根軸的直線通過它的每個量測點、Home、行程和指向牆的 offset 都在房間裡、檔案就是固定排版（`format_survey` 讀進寫出一字不差）、內建範例只用存在的軸和選項 |
| `test_scripts.py` | 每個腳本都要通過、只能同時跑一個、有 setup 在動時拒絕、停止、還原模擬設定、腳本失敗 / 當掉、log 上限、速度邊界、API token |
| `test_inventory.py` | 裝置清單 = inventory.yml：讀名稱 / 車種 / IP / port（含 group_vars、`register_host`、Jinja 忽略）、改檔不用重啟、寫錯會列出但不藏起那台、壞檔保留上一份；網頁設定分開存、跟著 ID 走、從舊 `pi_config.json` 只接手設定；No IP yet 不會去連；兩台同 IP 會標出；Beszel 重灌後自動改綁新 agent、舊紀錄只在 down 且沒人用時刪、可用的 agent 不會被換掉、Unlink 過的不動；inventory 的車種跟 Pi 實際跑的不同會標出（`cart_problem`） |
| `test_speakers.py` | 升降就是 `rig_survey.json` 量到的那條線（`ESP` 82 → 26 cm、182 → 125 cm，每列中心 78.5 / 54.5 / 30.5 / 6.5 cm 標推估）、各列由喇叭高度和兩列底面到底面疊出來（實測 10 cm、24 / 29 / 32 → 90 / 66 / 37 / 5、兩列剛好貼著也可以、高度 0 或底面到底面比喇叭高度小不行、缺欄位說出哪個）、喇叭編號、130 cm 時 8 顆各送什麼、每個計畫的參考點高度與左右指令（3D 房間用）、四捨五入、升降範圍兩端與 ±1、8 顆共同的高度、對調左右欄、沒有量過的升降就沒有計畫、設定驗證（舊的 `row_offsets_cm` 不收、存檔裡的被略過）、API（指定高度、存設定、壞設定不存、別的車沒有喇叭） |
| `test_storage.py` | 資料安全：寫檔失敗時舊檔完整、不留暫存檔、自動建資料夾；手改壞的 `device_settings.json` 保留設定並另存 `.broken-*`、下次存檔寫回好的檔；存檔失敗（磁碟滿）時記憶體與檔案都不變 |

## 瀏覽器測試（`e2e/`）

| 腳本 | 內容 |
|---|---|
| `e2e_sidebar.py` | 3D 房間側欄：分頁、每台車一張卡片、cm / m、選項、輸入數值的限制、setup、Moves、Live（模擬）與 Apply 的確認步驟 |
| `e2e_tracking.py` | 追蹤點（黃點、HAT 嘴）、追蹤點編輯、順序規則（含 35 cm gap）、朝向、Live 的未知 / 拒絕 / 已知 |
| `e2e_cartsettings.py` | 每台車的 ⚙ Settings：數字照比例畫、修改、存回、重新載入 |
| `e2e_rig.py` | Measured rig 圖層、到得了的範圍、cm / m 切換 |
| `e2e_room_positions.py` | 3D 房間的 Check all positions（對三台假 Pi）、記下的位置、關鍵點、Show 視窗 |
| `e2e_speakers3d.py` | Camera lift 卡片的 Speakers：Setup 模式移動畫面、Live（模擬）先問再動 |
| `e2e_preview_check.py` | `/preview`：Test cart 的每顆按鈕、未 Home 警告、Home 與移動都先確認、喇叭計畫、不打任何 API |
| `e2e_preview_positions.py` | `/preview` 的 Check all positions：不阻塞、Home 之後改變 |
| `e2e_preview_speakers.py` | Devices 頁的喇叭區塊（`/preview` 和真的 API） |
| `e2e_ask.py` | Ask before running：ACQUA 的作業在 Devices 頁和 3D 房間同時跳 Run / Cancel、關不掉、任一頁按都算數、Cancel 什麼都不動且 ACQUA 拿到原因、關掉開關後直接跑 |
| `e2e_settings.py` | ⚙ Settings：存 ACQUA 的 IP 和 Token、Token 不顯示也不回傳、motion API 只認那個 Token、空 Token 欄保留原本的、Set up agents 還在 Monitoring 頁 |

`python e2e/run_all.py` 依序跑完並彙總：每支印出 `PASS` / `FAIL` 行，有 `FAIL`、沒跑完或沒有任何檢查都算失敗。
截圖在 `e2e/out/`（不進 git）。

**已知限制**：`e2e_preview_check.py`、`e2e_preview_speakers.py`、`e2e_settings.py`、`e2e_ask.py` 讀凍結樣本；其他 7 支讀真的 `mcc/rig_survey.json` 的**複本**
（只寫暫存資料夾，不會改到真檔），其中 `e2e_sidebar.py`、`e2e_tracking.py` 在複本裡固定了它們要比對的幾個值。
所以重新量機台後，這 7 支的部分預期值可能要跟著改；`tests/` 不受影響。
改成全部讀樣本需要先把樣本的規則與旋轉設定更新到現在的結構（天車 `gap`、`facing`、`zero` / `plus_90`），會連帶改到 pytest 的預期，待決定。

## Coverage

`python scripts/check.py` 用 `.coveragerc`（`mcc/` 與 `app.py`，含分支）量 pytest 的 coverage，低於 `scripts/check.py` 的 `FAIL_UNDER`（89%）就失敗。
e2e 不算進 coverage。

2026-12-21 量到的基準（820 個測試）：**89.9%**（3944 行、1212 個分支）。較低的檔案：

| 檔案 | coverage | 沒測到的主要是 |
|---|---|---|
| `mcc/routes/monitoring.py` | 43.5% | 綁定 / 解除 agent、容器清單、agent 設定的路由（要 Beszel hub） |
| `mcc/monitor.py` | 58.1% | 背景輪詢的執行緒迴圈（測試不啟動執行緒，直接呼叫一次檢查） |
| `app.py` | 63.6% | `python app.py` 直接執行的那幾行 |
| `mcc/beszel.py` | 67.6% | 真的連 Beszel hub 的 HTTP client（登入、token、錯誤重試） |

門檻只往上調，不為了通過而調低。

## 只能在實機驗證（Unverified）

下面這些測試證明不了，要在實驗室、人在現場看著做（[SOP.md](SOP.md)）：

- 車真的走到 setup 的位置；房間 cm 與韌體值的換算在現場量得到同樣的距離。
- HAT 自動轉向時真的不會撞到桌子；不能轉的區域在現場夠大。
- Front ceiling 與 Rear ceiling 的 35 cm `gap` 在現場真的不會撞。
- 韌體逾時、Arduino 重開、USB 拔插時的實際行為（測試用假 Pi 模擬回應）。
- 估計值（estimated）的軸：實機本來就不動它們（503），量好之前沒有驗證。
- Beszel hub、agent、webhook 告警的真實連線（測試用假的 client）。
- 多台 Pi 同時動作時的網路延遲與時序。

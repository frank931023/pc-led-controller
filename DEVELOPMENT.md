# 開發

給改這個專案程式的人：環境、怎麼在沒有 Pi 的情況下跑起來、程式規則、改完要做什麼。
架構見 [ARCHITECTURE.md](ARCHITECTURE.md)，測試見 [TESTING.md](TESTING.md)。

## 環境

| 需要 | 版本 | 用途 |
|---|---|---|
| Python | 3.11（Docker image 是 `python:3.11-slim`） | 程式本體、測試 |
| Node.js | 18 以上 | 測試在 node 裡跑真的前端；`node --check` 檢查 JS 語法 |
| Docker Desktop | | 正式執行（控制中心 + Beszel hub） |

```bash
pip install -r requirements-dev.txt          # requirements.txt + pytest、coverage、ruff、playwright
python -m playwright install chromium        # 只有跑瀏覽器測試（e2e/）才需要，裝一次
```

`requirements.txt` 是容器裡的執行期套件，只有 Flask、requests、Werkzeug、gunicorn、PyYAML。
**不要為了方便加新的執行期套件**；開發工具放 `requirements-dev.txt`。

## 沒有 Pi 也能跑

```bash
# Git Bash；資料放到暫存資料夾，不動 data/
DATA_DIR=$(mktemp -d) BESZEL_URL= python app.py        # http://localhost:5001
```

- **模擬模式**：3D 房間或工作視窗打開 Simulation，setup 照實機同樣的規則檢查、一軸一軸「走」，不送任何指令。
- **`/preview`**：Devices 頁的假資料版，所有 API 在瀏覽器裡回答，按鈕不送任何東西。
- **測試腳本**（左側欄 ▷）：假的 ACQUA 走完整條 ACQUA → 控制中心的流程。
- 要用別的機台檔：`SURVEY_FILE=tests/rig_survey_sample.json`。其他環境變數見 [README 的設定](README.md#設定env)。

不要拿 5001 上正在跑的容器或 .81（正式機）來試新程式。

## 程式規則

1. **一套流程，不做個案**：同一類的東西（車、按鈕、規則、錯誤）走同一條路。要多一種，就把它加進表格
   （例如規則的 `_RULE_CHECKS`），不要在流程裡寫 `if cart == ...`。
2. **機台數字只在 `mcc/rig_survey.json`**：程式碼、前端、測試都不寫死量測值。使用者給的數字是量測值，不標 estimated。
3. **路由只處理 HTTP**：邏輯放 `mcc/` 的領域模組，長駐物件放 `services.py`。
4. **送出前全部檢查**：會動實機的流程先把每個問題都檢查完、列出來，有一個不過就一根軸都不動（`RoomError` 帶 `problems`）。
5. **會動實機的動作一定先確認**：網頁上先跳確認視窗並列出每一步；不自動 Home。
6. **寫檔一律原子**：`storage.write_json_atomic`；`rig_survey.json` 用 `survey.write_in_place`（保留排版與換行）。
7. **前端不需要 build**：`static/js/` 是一般 script，`static/room/` 是 ES module；不用 inline `onclick`，顯示文字一律跳脫。
8. **網頁文字**：英文、越少越好、一眼看得懂；清單上只寫車名。
9. **Arduino 韌體（`arduino_script/`）不改**：韌體的怪處在控制中心處理。
10. **複雜度**：單一函式超過 15 個分支（ruff C901）就拆；新程式以 10 以下為目標。

## 改完之後

1. `python scripts/check.py`：lint、JS 語法、pytest + coverage，全部 PASS（見 [TESTING.md](TESTING.md)）。
2. 動到網頁的話：`python scripts/check.py --e2e`（或 `python e2e/run_all.py <名字>` 只跑相關的）。
3. 更新文件：README 裡被改到的說明、`ARCHITECTURE.md`（流程或分層變了）、`CHANGELOG.md`。
4. 重建本機容器再看一次：`docker compose up -d --build led-controller`，開 http://localhost:5001。
5. **commit 前先給人看過**，直接 commit 在 main，不開分支。`inventory.yml`、`.env` 不進 git。

## 檔案與換行

- `core.autocrlf=true`：工作目錄是 CRLF，git 裡是 LF。用腳本改檔時保留原本的換行。
- `mcc/rig_survey.json` 有固定排版（`format_survey`），`test_bundled_survey.py` 會檢查讀進寫出一字不差。
- `tests/rig_survey_sample.json` 是手排的凍結複本：用文字編輯，不要用 `format_survey` 重寫。

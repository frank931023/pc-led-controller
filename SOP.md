# 標準作業程序（SOP）

在實驗室操作控制中心、量機台、更新程式的固定步驟。每一件事只有一套做法；遇到這裡沒寫到的情況，先停下來問，不要自己變通。
畫面上每個按鈕的說明見 [README 的網頁操作](README.md#網頁操作)。

> **安全**：會動實機的動作，網頁一定先跳確認視窗列出每一步。按 **Move** 之前先確認車子周圍沒有人、沒有東西。
> 車子斷電時可能被人推過：**上次記得的位置不能當真**，以 Check all positions 或 Home 為準。

## 1. 開機後第一次動實機

1. 確認每台 Pi 在 Devices 頁是 🟢 Online（不是的話見 [TROUBLESHOOTING.md](TROUBLESHOOTING.md)）。
2. 按 **Check all positions**：只問每一軸的位置，不會動。回答位置的軸記成已 Home。
3. 還沒 Home 的車，一台一台 Home（3D 房間車卡片的 **Home this cart**，或 Devices 頁的 **Home**）。
   - 沒有 Home all，每台都由人按。
   - 桌子 Home Y 之前一定先收起（`TF`）：Home this cart 會自動照 `before-home` 規則先送。
4. Arduino 重開過（Pi 重開、重新部署、USB 拔插）的車，要重新 Home 才能做絕對移動。

## 2. 在實機套用 setup

1. 3D 房間切到 **Live**，選 setup。
2. 按 **Apply**：伺服器先把整個 setup 檢查完（行程、Home、順序規則、朝向規則），有問題就列出來，**一根軸都不動**。
3. 確認視窗列出每一步、從哪到哪、為什麼（例如 HAT 為了不背對桌子先轉）。看過再按確認。
4. 動的時候看著現場；有任何不對按 **Stop**。
5. 被拒絕時照訊息處理（Home、先把車移開不能轉的位置…），不要改規則或數字來「讓它過」。

## 3. 重新量機台、改數字

1. 在 3D 房間那台車的 **Settings** 輸入量到的數字，存檔。伺服器檢查過才寫進 `mcc/rig_survey.json`（原地寫）。
2. 量到的數字就是量測值，不標 estimated；`basis` 會記下在哪裡、哪天改的。
3. 在 PC 上 `git diff mcc/rig_survey.json` 確認只改了該改的。
4. 跑 `python scripts/check.py`：數字變了，測試不應該壞（測試用的是凍結樣本）；`test_bundled_survey.py` 會檢查新檔案的結構。
5. 給負責人看過再 commit。

規則（`rules`）的改動同樣只在 `rig_survey.json`，例如「Front ceiling 的韌體 Y ≥ Rear ceiling + 35 cm」寫成 `order` 規則的 `gap`。

## 4. 更新 PC 上的控制中心

```bash
git pull
docker compose up -d --build led-controller     # 程式和網頁是 build 時烤進 image 的
docker compose ps                               # pc-led-controller 是 healthy / running
```

開 `http://<PC IP>:5001`，左上角能進 Devices 頁、3D 房間能開即可。

**正式機（.81）升級前**：.81 舊版可能還有 `data/rig_survey.json` 裡、沒進 git 的數字。先從 .81 現在的
`GET /api/room/survey`（`overrides`）讀出來、寫進 `mcc/rig_survey.json`、看過並 commit，**之後**才在 .81 `git pull` 和重建。
新版不再讀那個檔案，沒搬過來的數字會默默失效。

## 5. 加一台 Pi

1. 在 `deploy/ansible/inventory.yml` 加一台（ID、`cart` 車種、IP）：這個檔案就是裝置清單，網頁幾秒內就讀到。
2. `cd deploy/ansible && ansible-playbook site.yml`（詳見 [deploy/ansible/TUTORIAL.md](deploy/ansible/TUTORIAL.md)）。
3. Devices 頁那台變 🟢 後，按 **Test**，再照第 1 節 Home。

## 6. 改程式的發佈流程

1. 照 [DEVELOPMENT.md](DEVELOPMENT.md) 改程式，`python scripts/check.py` 全部 PASS；動到網頁再跑 `--e2e`。
2. 更新文件與 `CHANGELOG.md`。
3. 本機重建容器（第 4 節），用模擬模式走一次相關的流程。
4. 給負責人看過 diff 才 commit（main，不開分支）。
5. 實機上的第一次：照第 1、2 節，人在現場看著。**模擬或測試通過不代表實機沒問題。**

# 從零開始：用 Ansible 部署所有 Pi

這份教學帶你從一台什麼都沒裝的 Windows 電腦和全新的 Raspberry Pi 開始，做到**一行指令部署 / 更新所有 Pi**。
照順序做，每一步最後都有「✅ 確認」，確認過再往下。

> 只想查指令和變數？看同目錄的 [README.md](README.md)。

---

## 目錄

0. [先搞懂整體在做什麼](#0-先搞懂整體在做什麼)
1. [把 Pi 程式推上 GitHub](#1-把-pi-程式推上-github)
2. [啟動 PC 控制中心](#2-啟動-pc-控制中心)
3. [準備每一台 Pi](#3-準備每一台-pi)
4. [在 Windows 裝 WSL 和 Ansible](#4-在-windows-裝-wsl-和-ansible)
5. [設定 SSH key（免密碼登入每台 Pi）](#5-設定-ssh-key免密碼登入每台-pi)
6. [建立 inventory 與設定檔](#6-建立-inventory-與設定檔)
7. [部署前檢查](#7-部署前檢查)
8. [第一次部署](#8-第一次部署)
9. [日常操作](#9-日常操作)
10. [（選用）用 CI 建好的 image，部署更快](#10-選用用-ci-建好的-image部署更快)
11. [疑難排解](#11-疑難排解)
12. [完成檢查清單](#12-完成檢查清單)

---

## 0. 先搞懂整體在做什麼

```
你的 Windows 電腦
 ├─ WSL (Ubuntu) ── Ansible ──SSH──▶ pi-01 ─ Arduino（Camera lift cart）
 │                         ──SSH──▶ pi-02 ─ Arduino（Front ceiling cart）
 │                         ──SSH──▶ ...   ─ Arduino（Rear table cart）
 │                                    │
 │                                    └─ git clone ◀── GitHub（Pi 程式）
 └─ Docker ── PC 控制中心 :5001 ◀─────── Ansible 登記每台 Pi
            └ Beszel hub   :8090 ◀────── 每台 Pi 的監控 agent
```

Ansible 對**每一台 Pi** 做的事：

1. 沒有 Docker 就裝 Docker、裝 git
2. 從 GitHub 抓 Pi 程式到 `/opt/pi-arduino-controller`
3. 自動找出 Arduino 的序列埠
4. 產生 `.env`（`PI_ID` = 你在 inventory 取的名字）
5. `docker compose up` 啟動
6. 等 Pi 服務起來，把它登記到 PC 控制中心

**你需要準備：**

| 東西 | 說明 |
|---|---|
| Windows 電腦 | 跑 PC 控制中心（Docker Desktop）和 Ansible（WSL） |
| N 台 Raspberry Pi + microSD | 每台 Pi 接 **一台** 車的 Arduino |
| 同一個區網 | 電腦和所有 Pi 互相連得到 |
| GitHub 帳號 | Pi 程式要在 GitHub 上，Pi 才抓得到 |

先準備一張表，邊做邊填（後面會一直用到）：

| inventory 名稱 | IP | alias（用途） | cart（車種） |
|---|---|---|---|
| pi-01 | | Camera lift cart | camera-lift |
| pi-02 | | Front ceiling cart | ceiling |
| pi-03 | | Rear ceiling cart | ceiling |
| pi-04 | | Dixie cart | dixie |
| pi-05 | | HAT cart | hat |
| pi-06 | | Front table cart | table |
| pi-07 | | Rear table cart | table |

> **名稱很重要**：inventory 名稱 = Pi 的 `PI_ID` = 控制中心的 Device ID = Beszel 裡的名稱。
> 取好就不要再改。建議用 `pi-01`、`pi-02` … 這種格式。
>
> **inventory.yml 就是控制中心的裝置清單**：控制中心直接讀這個檔案，存檔幾秒內網頁就更新。
> 還沒填 `ansible_host` 的會顯示 **No IP yet**。改名、改 IP、加減台數都只改這裡，沒有第二份要同步。

---

## 1. 把 Pi 程式推上 GitHub

Ansible 是讓每台 Pi **自己從 GitHub 下載**程式，不是從你的電腦複製過去。
所以 Pi 程式（`pi-arduino-connection-test-0717`）有任何改動，都要先 push：

```powershell
cd "D:\frank\Logitech Intern\pi-arduino-connection-test-0717"
git status          # 看有哪些改動
git add -A
git commit -m "說明這次改了什麼"
git push
```

PC 專案（`pc-led-controller`，Ansible 檔案在這裡）是在你電腦本機執行的，不 push 也能用，但建議一起 commit 保存。

✅ **確認**：瀏覽器打開 `https://github.com/frank931023/pi-arduino-connection-test-0717`，最新 commit 是你剛推的。
repo 必須是 **public**（目前是），否則 Pi 沒有權限下載。

---

## 2. 啟動 PC 控制中心

### 2.1 找出 PC 的區網 IP

PowerShell：

```powershell
ipconfig
```

找你**連到 Pi 那個網路**的網卡（乙太網路或 Wi-Fi）的 `IPv4 位址`，例如 `192.168.1.17`。
**不要**用 `vEthernet (WSL)`、`Docker` 開頭的那些。

> 建議到路由器把這個 IP 設成固定（DHCP 保留），不然 PC 的 IP 一變，所有 Pi 的監控都要重新部署。

### 2.2 啟動

```powershell
cd "D:\frank\Logitech Intern\pc-led-controller"
copy .env.example .env      # 第一次才需要；之後打開 .env 確認 BESZEL_PASSWORD 有填
docker compose up -d --build
```

✅ **確認**：

- 瀏覽器打開 `http://<PC IP>:5001`（用 IP，不要用 localhost）看得到控制中心
- 打開 `http://<PC IP>:5001/api/health` 看到 `"status": "success"`

> 打不開？Windows 防火牆可能擋了 5001 / 8090。第一次執行 Docker 時跳出的防火牆視窗要按「允許」，
> 或到「Windows Defender 防火牆 → 允許應用程式」勾選 Docker Desktop 的私人網路。

---

## 3. 準備每一台 Pi

### 3.1 燒錄系統（每張 microSD 都做一次）

1. 下載並安裝 [Raspberry Pi Imager](https://www.raspberrypi.com/software/)
2. 選擇裝置 → 你的 Pi 型號；作業系統 → **Raspberry Pi OS Lite (64-bit)**（不需要桌面）
3. 按「下一步」→「編輯設定」(OS customisation)：
   - **主機名稱**：跟 inventory 名稱一樣，例如 `pi-01`
   - **使用者名稱**：**也跟主機名稱一樣**（`pi-01` 這台就是 `pi-01`）。
     inventory 寫的是 `ansible_user: "{{ inventory_hostname }}"`，Ansible 會用 `pi-01` 這個帳號登入 `pi-01`
   - **密碼**：建議**也跟主機名稱一樣**（`pi-01` 的密碼是 `pi-01`），步驟 5.2 就不用輸入任何密碼。
     要用別的密碼，所有 Pi 用同一個比較方便
   - **Wi-Fi**：用 Wi-Fi 才要填；能接網路線更穩定
   - **服務** 分頁：勾選 **啟用 SSH**，二選一：
     - **只允許公鑰驗證**（推薦）：貼上 WSL 裡 `cat ~/.ssh/id_ed25519.pub` 印出的那一行（還沒有金鑰就先做 5.1）。
       這樣**步驟 5.2 可以跳過**
     - **使用密碼登入**：之後要做一次步驟 5.2
4. 寫入，插回 Pi，接上 Arduino 和電源

> 換新的 Pi、或 SD 卡重燒過，同一個 IP 的 SSH 指紋會變，SSH 會拒絕連線（`REMOTE HOST IDENTIFICATION HAS CHANGED`）。
> 在 WSL 執行 `ssh-keygen -R <那台 IP>` 清掉舊的就好。

### 3.2 找出每台 Pi 的 IP

任一種方式：

- 路由器管理頁面的「已連線裝置」清單
- PowerShell：`ping pi-01.local`（主機名稱 + `.local`），回應裡就是 IP

**強烈建議**在路由器把每台 Pi 設成固定 IP（DHCP 保留），否則 Pi 重開機換了 IP，控制中心就找不到它。

把 IP 填進步驟 0 的表。

### 3.3 第一次登入（選用，確認 Pi 活著、Arduino 有被認到）

帳號 = 主機名稱，在 WSL 裡：

```bash
ssh pi-01@192.168.1.58 ls -l /dev/serial/by-id/
```

第一次會問 `Are you sure you want to continue connecting?` → 輸入 `yes`（用密碼登入的話再輸入密碼）。
印出來的是 Arduino 的裝置（Uno / Mega 原廠板通常指向 `ttyACM0`，副廠 CH340 板指向 `ttyUSB0`）。

✅ **確認**：每台 Pi 都能 SSH 登入，`/dev/serial/by-id/` 底下有一個 Arduino 開頭的裝置。
沒接 Arduino 也能繼續，部署會成功，只是控制中心顯示 **No Arduino**。

> 不用自己裝 Docker、git、iptables：playbook 都會裝（Raspberry Pi OS trixie 沒有 iptables，Docker 容器會沒網路，playbook 會先裝好它）。

---

## 4. 在 Windows 裝 WSL 和 Ansible

Ansible 的控制端不支援 Windows（PowerShell 裡裝不起來），**一定要在 WSL（Windows 內建的 Linux）裡跑**。
PC 控制中心照樣用 PowerShell / Docker Desktop，只有 `ansible`、`ansible-playbook`、`ssh-copy-id` 這些在 WSL 裡打。

### 4.1 安裝 WSL（已經有就跳過）

以**系統管理員**身分開 PowerShell：

```powershell
wsl --install -d Ubuntu
```

完成後**重開機**。開機後會自動跳出 Ubuntu 視窗，要你設定 Linux 的使用者名稱和密碼（跟 Windows 無關，自己記得）。

之後要進 WSL：開始選單搜尋「Ubuntu」，或在 PowerShell 輸入 `wsl`。

### 4.2 安裝 Ansible

以下都在 **WSL (Ubuntu)** 裡執行：

```bash
sudo apt update
sudo apt install -y pipx openssh-client curl
pipx ensurepath
```

**關掉 Ubuntu 視窗再重開一次**（讓 PATH 生效），然後：

```bash
pipx install ansible-core
```

✅ **確認**：

```bash
ansible --version
```

看到 `ansible [core 2.1x.x]`（2.15 以上都可以）。

### 4.3 確認 WSL 連得到區網

```bash
ping -c 2 192.168.1.17      # PC 的區網 IP（步驟 2.1）
ping -c 2 192.168.1.58      # 任一台 Pi
```

都要有 `64 bytes from ...` 回應。看到 **`Network is unreachable`** 代表 WSL 的網路沒起來，
最常見的原因是 `C:\Users\<你>\.wslconfig` 設了 `networkingMode=mirrored`，而這台電腦開不起 mirrored 模式
（`wsl` 啟動時會印出 `ConfigureNetworking/0x8007054f ... falling back to networkingMode None`）。解法：

1. 用記事本打開 `C:\Users\<你>\.wslconfig`，把 `networkingMode=mirrored` 改成 `networkingMode=nat`（或整行刪掉，預設就是 nat）
2. PowerShell：`wsl --shutdown`
3. 重開 Ubuntu 視窗，再 ping 一次

> nat 模式下 WSL 連出去到 Pi、PC 都沒問題，Ansible 只需要「連出去」。

---

## 5. 設定 SSH key（免密碼登入每台 Pi）

Ansible 要能**不輸入密碼**就登入每台 Pi。做法是產生一組金鑰，把公鑰放到每台 Pi 上。

### 5.1 產生金鑰（只做一次）

WSL 裡：

```bash
ssh-keygen -t ed25519 -C "pi-deploy"
```

三個問題都直接按 Enter（存在預設位置 `~/.ssh/id_ed25519`、不設密碼）。

> 金鑰要放在 WSL 的家目錄（`~/.ssh`），**不要**放在 `/mnt/c` 或 `/mnt/d` 底下，
> 那裡的檔案權限太寬，SSH 會拒絕使用。

### 5.2 把公鑰複製到每台 Pi（燒錄時已貼公鑰的 Pi 跳過）

**用 `ssh-key.yml` 一次裝到所有 Pi**（要先做完 6.1，`inventory.yml` 已經有 IP）。
在 WSL 打一次就好，Ansible 會**同時**連到 inventory 裡的每一台，不用一台一台做：

```bash
sudo apt install -y sshpass        # 每台電腦只做一次：讓 Ansible 能用密碼登入
pideploy
ansible-playbook ssh-key.yml       # 每台 Pi 的密碼 = 它的主機名稱（pi-01 的密碼是 pi-01）
```

所有 Pi 用**同一個別的密碼**時：

```bash
ansible-playbook ssh-key.yml -e pi_password=你的密碼
```

- 不會問 `yes`（`ansible.cfg` 關掉了指紋確認）；帳號自動用主機名稱
- 還沒開機的 Pi 會 `UNREACHABLE`，等它好了再跑一次，或加 `--limit pi-03`；**重跑是安全的**（已經有就 `changed=0`，Pi 上其他電腦的 key 都會保留）
- 這台電腦還沒有 key 會停下來告訴你：先做 5.1
- 之後換一台電腦部署、新增 Pi、SD 卡重燒過，都再跑一次 `ssh-key.yml`（加 `--limit` 只處理那台）

每台 Pi 密碼都不一樣、也沒有規則時，改用 `ssh-copy-id` 一台一台（每台會問 `yes` 和那台的密碼）：

```bash
ssh-copy-id pi-01@192.168.1.58
```

✅ **確認**（不加 `-k`，**不問密碼**就全部 `SUCCESS`）：

```bash
ansible pis -m ping
```

---

## 6. 建立 inventory 與設定檔

### 6.1 讓 Ansible 找到設定檔

WSL 可以直接存取 D 槽（在 `/mnt/d`），但 Ansible 會因為「這個資料夾所有人都能寫入」而**拒絕讀取**裡面的 `ansible.cfg`
（裡面設了 inventory 位置、不問 SSH 指紋）。所以**一定要**用 `ANSIBLE_CONFIG` 告訴它設定檔在哪。
在 WSL 裡執行**一次**（寫進 `~/.bashrc`，之後每次開 WSL 都自動生效，不用再打）：

```bash
cat >> ~/.bashrc <<'EOF'

# Pi 部署
export ANSIBLE_CONFIG="/mnt/d/frank/Logitech Intern/pc-led-controller/deploy/ansible/ansible.cfg"
alias pideploy='cd "/mnt/d/frank/Logitech Intern/pc-led-controller/deploy/ansible"'
EOF
source ~/.bashrc
```

之後在 WSL 輸入 `pideploy` 就會進到 Ansible 資料夾。

✅ **確認**：`echo $ANSIBLE_CONFIG` 印出上面那個路徑。

### 6.2 建立 inventory（裝置清單）

**已經有 `inventory.yml` 就不要再 `cp`**（會把你填好的 IP 蓋掉），直接 `nano inventory.yml` 檢查。第一次才：

```bash
pideploy
cp -n inventory.example.yml inventory.yml   # -n：已經存在就不覆蓋
nano inventory.yml
```

改成你的 Pi（7 台的範例）：

```yaml
all:
  children:
    pis:
      vars:
        # 每台 Pi 的登入帳號 = 主機名稱（pi-01 用 pi-01 登入）
        ansible_user: "{{ inventory_hostname }}"
        # sudo 密碼 = 主機名稱（pi-01 的密碼是 pi-01）；裝 Docker 要用 sudo
        ansible_become_password: "{{ inventory_hostname }}"
      hosts:
        pi-01:
          alias: Camera lift cart
          cart: camera-lift
          ansible_host: 192.168.1.58
        pi-02:
          alias: Front ceiling cart
          cart: ceiling
          ansible_host: 192.168.1.33
        pi-03:
          alias: Rear ceiling cart
          cart: ceiling
          ansible_host: 192.168.1.121
        pi-04:
          alias: Dixie cart
          cart: dixie
          ansible_host: 192.168.1.212
        pi-05:
          alias: HAT cart
          cart: hat
          ansible_host: 192.168.1.185
        pi-06:
          alias: Front table cart
          cart: table
          ansible_host: 192.168.1.102
        pi-07:
          alias: Rear table cart
          cart: table
          ansible_host: 192.168.1.38
```

注意事項：

- **縮排要用空白，不能用 Tab**，而且要對齊（YAML 很在意縮排）
- **`ansible_become_password`**：playbook 要用 sudo 在 Pi 上裝 Docker、git，Pi 的帳號 sudo 要輸入密碼時就靠它。
  寫的是「密碼 = 主機名稱」這個規則，不是密碼本身。沒有這行會在第一步就停下：`Missing sudo password`。
  密碼不是主機名稱的話，這行刪掉，部署時改加 `-K`（會問一次 sudo 密碼，所有 Pi 共用）；
  sudo 不用密碼的 Pi 有這行也沒關係
- **`cart` 每台都要填**：`camera-lift` / `ceiling` / `dixie` / `hat` / `table`，照那台 Pi 控制的車填。
  每種車的韌體指令不同，它決定控制中心顯示哪些按鈕；沒填或填錯，playbook 會在那台停下來並告訴你
- **`alias`** 是控制中心顯示的名稱，統一用「位置 + 用途 + cart」的格式（例如 `Front ceiling cart`）
- **`board`**（`mega` / `uno`）記錄那台接哪種 Arduino，部署結果會印出來；不影響指令（指令由 `cart` 決定）
- **`serial_port`** 填 `""` 或不寫 = 自動偵測；兩種板子的差別只在埠名（原廠板通常 `/dev/ttyACM0`、CH340 副廠板 `/dev/ttyUSB0`），
  自動偵測兩種都找得到
- IP 還沒確定的 Pi 可以先寫 `ansible_host: ""`，部署時用 `--limit` 跳過它（例如 `--limit pi-01,pi-02`）
- 每台 Pi 只接一台 Arduino 時**不用填** `serial_port`，會自動偵測
- 某台 Pi 接了不只一個 USB 序列裝置，才需要指定，用 `/dev/serial/by-id/` 的完整路徑（步驟 3.3 看到的那個）：
  ```yaml
        pi-07:
          alias: Rear table cart
          cart: table
          ansible_host: 192.168.1.38
          serial_port: /dev/serial/by-id/usb-Arduino__www.arduino.cc__0042_xxxx-if00
  ```

nano 存檔：`Ctrl+O` → Enter；離開：`Ctrl+X`。

> `inventory.yml` 已列入 `.gitignore`，不會被 commit（裡面有 IP）。

### 6.3 設定控制中心位址

```bash
nano group_vars/all.yml
```

至少確認 `pc_urls` 裡有**步驟 2.1 查到的 PC IP**。PC 可能用不只一個 IP 時全部列出來：

```yaml
pc_urls:
  - http://192.168.1.17:5001
  - http://192.168.1.206:5001
```

部署時會依序試，用**第一個連得到的**，Pi 的監控 agent 也會連回那個位址。
所以 PC 換到另一個 IP 之後，要再跑一次 playbook，監控才會跟著換過去。
臨時指定一個位址：`ansible-playbook site.yml -e pc_url=http://192.168.1.206:5001`。

⚠ 只列**同一台 PC** 的 IP。另一台電腦（例如筆電）也開著控制中心、又排在前面的話，Pi 的監控會全部連到那台，
正式那台的 Monitoring 頁就只會顯示 "No monitoring agent yet"。

⚠ 不能寫 `localhost` 或 `127.0.0.1`：Pi 的監控 agent 要靠這個位址連回 PC。

其他設定通常不用改：

| 變數 | 預設 | 什麼時候改 |
|---|---|---|
| `pi_repo_version` | `main` | 要部署特定 branch / tag |
| `pi_image` | `""`（在 Pi 上 build） | 見步驟 10 |
| `command_timeout` | `130` | 校正 / 歸位需要更久 |
| `baud_rate` | `115200` | 韌體 `Serial.begin()` 改了 |
| `monitoring` | `true` | 不要 Beszel 健康監控就改 `false` |
| `pc_api_token` | `""` | 控制中心 `.env` 有設 `API_TOKEN` 時（建議用 `-e` 帶，不要寫進檔案） |

---

## 7. 部署前檢查

都在 WSL 的 `pideploy` 資料夾裡：

```bash
# 1. Ansible 有讀到設定和 inventory 嗎？
ansible-inventory --graph
```
應該列出 `@pis` 底下所有 Pi。看到 `[WARNING]: No inventory was parsed` → 回頭檢查 6.1 的 `ANSIBLE_CONFIG`。

```bash
# 2. 每台 Pi 都連得到嗎？
ansible all -m ping
```
每台都要是綠色的 `SUCCESS` 和 `"ping": "pong"`。
還沒插 SD 卡、沒開機的 Pi 會是 `UNREACHABLE`，正常；部署時用 `--limit` 只做開好的那幾台（例如 `--limit pi-01,pi-02`）。

```bash
# 3. WSL 連得到控制中心嗎？（IP 換成 pc_urls 裡的 PC IP）
curl http://192.168.1.17:5001/api/health
```
要看到 `"status": "success"`。

```bash
# 4. （monitoring: true 時）控制中心能給出 Beszel 設定嗎？
curl http://192.168.1.17:5001/api/beszel/agent-env
```
要看到 `key`、`token` 有值，而且 `warning` 是 `null`。

✅ **確認**：四項都通過。

---

## 8. 第一次部署

### 8.1 先部署一台試試

**一定要先 `pideploy`** 進到 Ansible 資料夾（不然會出現 `the playbook: site.yml could not be found`）：

```bash
pideploy
ansible-playbook site.yml --limit pi-01
```

第一次比較久（要在 Pi 上裝 Docker、build image），**可能要好幾分鐘**，畫面停在某一步是正常的。

開頭可能出現一段黃字 `CryptographyDeprecationWarning: DSA is deprecated ...`：只是 Ansible 用的套件在提醒，
跟部署無關，不用理它。

第一步 `Gathering Facts` 就出現 `Missing sudo password`：`inventory.yml` 少了 6.2 的 `ansible_become_password` 那一行。
補上去（只要一次，之後每次部署都會用到）：

```bash
nano inventory.yml
```

在 `ansible_user` 那行下面加一行，縮排跟它對齊：

```yaml
      vars:
        ansible_user: "{{ inventory_hostname }}"
        ansible_become_password: "{{ inventory_hostname }}"
```

`Ctrl+O` → Enter 存檔、`Ctrl+X` 離開，再跑一次 `ansible-playbook site.yml --limit pi-01`。

成功的話最後會看到：

```
TASK [Report] ****
ok: [pi-01] =>
  msg: 'pi-01: online · Camera lift cart (camera-lift) · version main@abc1234 · serial /dev/serial/by-id/usb-Arduino...'

PLAY RECAP ****
pi-01 : ok=16  changed=6  unreachable=0  failed=0  skipped=3 ...
```

- `failed=0`、`unreachable=0` 就是成功（`ok` / `changed` / `skipped` 的數字不一定跟上面一樣）
- 狀態可能是 `online`（Arduino 有回應）或 `no_arduino`（沒接或埠不對）

### 8.2 部署全部

```bash
ansible-playbook site.yml
```

所有 Pi 會**同時**部署。想一台一台來（前一台成功才換下一台）：

```bash
ansible-playbook site.yml -e pi_batch_size=1
```

### 8.3 檢查結果

- 控制中心 `http://<PC IP>:5001`：每台 Pi 都在（清單就是 inventory.yml），狀態變成 Online
- 點進一台：看得到 Controls 按鈕、App version、序列埠
- 每台 Pi 自己的頁面 `http://<Pi IP>:5000`：標題是 `pi-01` 這類名稱（不是 `pi-001`）
- 開了監控的話，Health 區塊幾十秒後會有 CPU / 記憶體 / 溫度

### 8.4 再跑一次確認

```bash
ansible-playbook site.yml
```

這次應該全部是 `changed=0`，代表沒有變更、容器也沒有重啟。**任何時候重跑都是安全的。**

---

## 9. 日常操作

每次都先在 WSL 輸入 `pideploy`。

| 想做的事 | 做法 |
|---|---|
| **更新 Pi 程式** | Pi 專案 `git push` → `ansible-playbook site.yml` |
| **新增一台 Pi** | 做步驟 3 → inventory 加一行 → `ansible-playbook ssh-key.yml --limit pi-08` → `ansible-playbook site.yml --limit pi-08`（inventory 存檔後控制中心就會列出它） |
| **換一台電腦部署** | 那台的 WSL 做步驟 4、5.1、6.1（路徑改成那台的專案位置），複製 `inventory.yml` 過去（那台的控制中心也讀這份），再 `ansible-playbook ssh-key.yml` |
| **Pi 換了 IP / 重灌 / 換 SD 卡** | 改 inventory 的 `ansible_host`（IP 沒變就不用改）→ 重灌過的先 `ssh-keygen -R <IP>` 和 `ansible-playbook ssh-key.yml --limit pi-02` → `ansible-playbook site.yml --limit pi-02`。控制中心讀的就是這份 inventory，存檔就換成新 IP；監控自動改綁到新的 agent，舊的監控紀錄是 down 的話自動刪掉 |
| **只處理某一台** | `ansible-playbook site.yml --limit pi-03` |
| **處理幾台** | `ansible-playbook site.yml --limit pi-01,pi-03` |
| **改 timeout / baud rate** | 改 `group_vars/all.yml` → `ansible-playbook site.yml`（不要直接改 Pi 上的 `.env`，下次會被覆蓋） |
| **某台用不同設定** | 在 inventory 該台底下加，例如 `command_timeout: 200` |
| **部署特定版本** | `ansible-playbook site.yml -e pi_repo_version=v1.2`（tag、branch、commit 都行） |
| **拿掉一台 Pi** | 從 inventory 刪掉，存檔後控制中心就不再列出它（網頁上的設定會留著，加回來時還在） |
| **關掉健康監控** | `ansible-playbook site.yml -e monitoring=false` |
| **控制中心有 API_TOKEN** | 指令最後加 `-e pc_api_token=你的token` |
| **看某台 Pi 的 log** | `ssh pi-03@<IP> "cd /opt/pi-arduino-controller && sudo docker compose logs --tail 50 arduino-controller"`（帳號 = 主機名稱） |
| **對所有 Pi 下同一個指令** | `ansible all -a "uptime"`、`ansible all -b -a "reboot"` |
| **先預覽會改什麼** | `ansible-playbook site.yml --check --diff`（部分步驟在 check 模式會略過，僅供參考） |

---

## 10. （選用）用 CI 建好的 image，部署更快

預設每台 Pi 都要自己 build image，慢而且每台都做一次。
Pi 專案已經有 GitHub Actions（`.github/workflows/image.yml`），push 後會自動 build 好 image 放到 GHCR：

1. push 之後到 GitHub repo 的 **Actions** 分頁，等 workflow 變綠色
2. 到 GitHub 個人頁 → **Packages** → `pi-arduino-connection-test-0717` → **Package settings** → **Change visibility** → **Public**
   （不設 public 的話，每台 Pi 都要先 `docker login ghcr.io`）
3. 改 `group_vars/all.yml`：
   ```yaml
   pi_image: ghcr.io/frank931023/pi-arduino-connection-test-0717:main
   ```
4. `ansible-playbook site.yml`

之後的更新流程：push → 等 Actions 完成 → `ansible-playbook site.yml`。

---

## 11. 疑難排解

| 症狀 | 原因與解法 |
|---|---|
| `Check that the control center reads this same inventory.yml` 失敗：`lists pi-02 at 172.18.177.104:5000, but this inventory.yml says 192.168.1.33:5000` | 找到的控制中心（`pc_urls` 第一個有回應的）讀的不是你這份 inventory，通常是另一台電腦的控制中心。把這份 `inventory.yml` 複製到那台的 `deploy/ansible/`（幾秒內生效），或加 `-e pc_url=http://<讀這份檔案的那台電腦IP>:5001`。訊息寫 `a version from before it read inventory.yml` = 那台控制中心是舊版，在那台 `docker compose up -d --build` |
| `ansible: command not found` | 步驟 4.2 的 `pipx ensurepath` 後沒重開視窗。關掉 Ubuntu 重開 |
| `[WARNING]: Ansible is being run in a world writable directory ... ignoring it as an ansible.cfg source` | 沒設 `ANSIBLE_CONFIG`，見 6.1。設了還出現就 `source ~/.bashrc` 或重開視窗 |
| `No inventory was parsed` / `no hosts matched` | 同上；或 `inventory.yml` 不存在、縮排錯了。用 `ansible-inventory --graph` 檢查 |
| `ping` / `ansible` 出現 `Network is unreachable` | WSL 本身沒網路，見 4.3（`.wslconfig` 的 `networkingMode=mirrored` 改 `nat`，`wsl --shutdown`） |
| `to use the 'ssh' connection type with passwords ... you must install the sshpass program` | `ssh-key.yml` 要用密碼登入，需要 sshpass：`sudo apt install -y sshpass` |
| `ssh-key.yml` 出現 `Permission denied` / `Invalid/incorrect password` | 那台的密碼不是主機名稱：`-e pi_password=...` 帶正確的密碼，或那台改用 `ssh-copy-id` |
| `UNREACHABLE! ... Permission denied (publickey,password)` | SSH key 沒裝到那台 Pi，重做 5.2；或燒錄時的使用者名稱不是主機名稱（inventory 用主機名稱當帳號） |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | 那個 IP 換了 Pi 或 SD 卡重燒過。`ssh-keygen -R <IP>` 後再試 |
| `UNREACHABLE! ... Connection timed out` / `No route to host` | IP 錯了、Pi 沒開機或不在同一個網路。先 `ping <IP>` |
| `the playbook: site.yml could not be found` | 不在 Ansible 資料夾裡（例如在 `/mnt/c/windows/system32`）。先打 `pideploy` 再跑 |
| 黃字 `CryptographyDeprecationWarning: DSA is deprecated` | 只是警告，不影響部署，不用理 |
| `Missing sudo password` | 那台 Pi 的帳號 sudo 需要密碼。`inventory.yml` 的 `vars` 加 `ansible_become_password: "{{ inventory_hostname }}"`（見 6.2，密碼 = 主機名稱時）；密碼不同就刪掉那行、指令加 `-K`，會問一次 sudo 密碼 |
| `Incorrect sudo password` | 那台的密碼不是主機名稱：指令加 `-K` 自己輸入，或把那台的 `ansible_become_password` 寫在它自己底下 |
| `Stop when no address answered` 失敗 | `pc_urls` 裡每個位址都連不到。確認 PC 目前的 IP（`ipconfig`）在清單裡、控制中心有在跑、Windows 防火牆允許 5001 |
| `Fail early when the control center needs a token` | 控制中心有設 `API_TOKEN`，加 `-e pc_api_token=...` |
| `Refuse a hub URL the Pis cannot reach` | `pc_urls` 寫了 localhost / 127.0.0.1，改成 PC 的區網 IP |
| 卡在 `Install Docker` 很久 | 正常，第一次要下載安裝。超過 15 分鐘才需要懷疑網路 |
| `Start the containers` 失敗，訊息有 `network` / `iptables` | playbook 已裝 iptables，但 Docker 是在那之前就裝好的。重開那台 Pi（`ansible pi-03 -b -a reboot`）再跑一次 |
| 部署成功但狀態是 `no_arduino` | Arduino 沒接、或埠不對。`ssh pi-03@<IP> ls -l /dev/serial/by-id/` 看看，必要時在 inventory 設 `serial_port`，再跑一次 |
| 狀態 `online` 但控制中心沒有 Controls 按鈕 | 那台 Pi 跑的是舊版程式：確認 Pi 專案已 push，再跑一次 `site.yml` |
| Pi 頁面標題是 `pi-001` | 那台不是用 Ansible 部署的（`.env` 沒有 `PI_ID`）。加進 inventory 再跑一次 |
| Health 一直沒資料 | PC 的 Windows 防火牆要允許 8090；PC 換了 IP 就再跑一次 playbook |
| agent log 每分鐘出現 `bad memory stats`（Containers 沒有記憶體數字） | 那台還沒打開容器記憶體統計：再跑一次 `site.yml --limit pi-0X`，它會改開機參數並重開那台（重開後所有軸要重新 Home） |
| 每次跑都 `changed` | 回報給維護者；正常重跑應該是 `changed=0` |

需要看更多細節：任何指令後面加 `-v`（或 `-vvv` 看 SSH 細節）。

---

## 12. 完成檢查清單

- [ ] Pi 專案最新的改動已 push 到 GitHub
- [ ] 控制中心 `http://<PC IP>:5001` 打得開
- [ ] 每台 Pi 已燒錄（主機名稱 = 使用者名稱）、開 SSH、固定 IP
- [ ] WSL 裡 `ansible --version` 正常，`ping` 得到 PC 和 Pi
- [ ] 跑過 `ansible-playbook ssh-key.yml`，`ansible pis -m ping` 不用密碼就 SUCCESS
- [ ] `~/.bashrc` 有 `ANSIBLE_CONFIG` 和 `pideploy`
- [ ] `inventory.yml` 列了所有 Pi，`group_vars/all.yml` 的 `pc_urls` 有 PC 的區網 IP
- [ ] `ansible all -m ping` 全部 SUCCESS
- [ ] `ansible-playbook site.yml` 全部 `failed=0`
- [ ] 控制中心看得到所有 Pi，再跑一次是 `changed=0`

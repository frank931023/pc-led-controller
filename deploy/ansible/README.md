# Ansible：一次部署所有 Pi

> **第一次用？** 照 [TUTORIAL.md](TUTORIAL.md) 從安裝 WSL / Ansible、設定 SSH key 一步步做到部署完成。
> 這份 README 是給已經會用的人查指令和變數。

`site.yml` 會對 `inventory.yml` 裡的每台 Pi 做完整部署。Motion Control Center **直接讀同一份 `inventory.yml` 當裝置清單**，所以不用註冊：

1. 確認控制中心連得到、**讀的是同一份 inventory**（每台的 IP / port 一樣，不一樣就停下來說明）；開了健康監控時，向它取得 Beszel agent 設定
2. 安裝 git、iptables（Raspberry Pi OS trixie 沒有它 Docker 容器會沒網路），沒有 Docker 就安裝（官方腳本）
3. 取得 Pi 程式碼（`pi_repo_url` 的 `pi_repo_version`）
4. 找出 Arduino：`/dev/serial/by-id` 底下只有一個裝置就用它，否則用 `serial_port` 或 `/dev/ttyUSB0`
5. 產生 Pi 的 `.env`（`PI_ID` = inventory 的主機名稱，`CART` = inventory 的 `cart`）
6. 有設 `pi_image` 就 `docker compose pull`，否則在 Pi 上 build；然後 `docker compose up -d`
7. 等 Pi 的 `/api/health` 回應
8. 開了健康監控時：開機參數（`pi_cmdline_file`）還沒有 `cgroup_enable=memory cgroup_memory=1` 就加上去並**重開那台 Pi**，Beszel 才讀得到每個容器的記憶體（否則 agent log 每分鐘印 `bad memory stats`）。改之前備份成 `cmdline.txt.bak`，改完確認仍是一行才重開；每台只會發生一次；那台有指令在跑就停下來不改。**重開後 Arduino 也重開，所有軸要重新 Home**
9. 印出控制中心看到的狀態、版本、序列埠

**可以重複執行**：沒有變更時每一步都是 `ok`、`changed=0`，不會重啟容器。
新增 Pi = 在 inventory 加一行再跑一次；更新程式 = 再跑一次。

## 需求

- **控制端**：Linux 或 macOS，裝 `ansible-core`（2.15 以上，已用 2.19 實測）。
  Windows 不能直接當 Ansible 控制端，請在 WSL 裡執行：
  ```bash
  # WSL (Ubuntu)
  sudo apt install -y pipx && pipx install ansible-core
  ```
- **每台 Pi**：Raspberry Pi OS / Debian，能用 SSH key 登入，帳號有 sudo。
  inventory 的登入帳號 = 主機名稱（`ansible_user: "{{ inventory_hostname }}"`）。key 用 `ssh-key.yml` 一次裝到所有 Pi（見下方「使用」）；
  或一台一台 `ssh-copy-id pi-01@<IP>`，或燒錄時在 Raspberry Pi Imager 直接貼公鑰。Docker、git、iptables 不用先裝，playbook 會裝。
  sudo 要密碼的 Pi：inventory 的 `vars` 加 `ansible_become_password: "{{ inventory_hostname }}"`（密碼 = 主機名稱），
  否則第一步就 `Missing sudo password`；密碼不同就刪掉那行、改用 `-K`
- 控制端連得到每台 Pi 的 SSH，也連得到 PC 控制中心的 `5001`
  （WSL 出現 `Network is unreachable`：見 TUTORIAL 4.3，`.wslconfig` 的 `networkingMode=mirrored` 改 `nat`）

## 使用

```bash
# WSL：專案在 /mnt/d 底下，Ansible 會忽略那裡的 ansible.cfg，所以一定要設（寫進 ~/.bashrc 一次就好，見 TUTORIAL 6.1）
export ANSIBLE_CONFIG="/mnt/d/frank/Logitech Intern/pc-led-controller/deploy/ansible/ansible.cfg"

cd deploy/ansible
cp -n inventory.example.yml inventory.yml  # 第一次才需要（-n 不覆蓋已有的）；填入每台 Pi 的 IP、cart
nano group_vars/all.yml                    # 至少確認 pc_urls（PC 的區網 IP，不要 localhost）

sudo apt install -y sshpass                # 每台電腦一次：ssh-key.yml 要用密碼登入
ansible-playbook ssh-key.yml               # 把這台電腦的 SSH key 裝到每台 Pi（Pi 密碼 = 主機名稱；否則 -e pi_password=…）
ansible all -m ping                        # 不用密碼就每台都 SUCCESS
ansible-playbook site.yml                  # 部署全部
```

`ssh-key.yml` 每台電腦跑一次（key 是跟著電腦的），新增 Pi 或 SD 卡重燒後再跑（`--limit pi-08`）；重跑安全，Pi 上其他 key 會保留。

常用變化：

```bash
ansible-playbook site.yml --limit pi-03            # 只部署一台
ansible-playbook site.yml -e pi_batch_size=1       # 滾動更新：一次一台，前一台成功才換下一台
ansible-playbook site.yml -e pi_repo_version=v1.2  # 部署指定版本（tag / branch / commit）
ansible-playbook site.yml -e monitoring=false      # 停用並移除所有 Pi 的健康監控 agent
ansible-playbook site.yml -e pc_api_token=xxxx     # 控制中心有設 API_TOKEN 時
```

## 設定

| 變數 | 位置 | 說明 |
|---|---|---|
| `pc_urls` | `group_vars/all.yml` | PC 可能用的控制中心網址（區網 IP，可列多個）；部署時用第一個連得到的，給 Pi 的 Beszel hub 網址也從它推出來。PC 換 IP 後要重跑。`-e pc_url=…` 直接指定一個 |
| `pc_api_token` | `-e` 或 ansible-vault | 控制中心 `.env` 的 `API_TOKEN`，沒設就留空 |
| `pi_repo_url` / `pi_repo_version` | `group_vars/all.yml` | Pi 程式碼來源與版本 |
| `pi_image` | `group_vars/all.yml` | CI 建好的 image（例如 `ghcr.io/frank931023/pi-arduino-connection-test-0717:main`）；空 = 在 Pi 上 build |
| `pi_dir` | `group_vars/all.yml` | Pi 上的安裝位置，預設 `/opt/pi-arduino-controller` |
| `monitoring` | `group_vars/all.yml` | `true` = 啟動 Beszel agent（並打開容器記憶體統計，見上方第 8 步）；`false` = 移除 |
| `pi_cmdline_file` | `group_vars/all.yml` | Pi 的開機參數檔，預設 `/boot/firmware/cmdline.txt`（Raspberry Pi OS bookworm 以後） |
| `cart` | inventory（每台，**必填**） | 那台 Pi 控制的車：`camera-lift` / `ceiling` / `dixie` / `hat` / `table`，決定控制中心顯示哪些按鈕。沒填或填錯，playbook 會停在那台 |
| `alias` | inventory（每台） | 用途名稱，控制中心顯示的名字（例如 `HAT cart`）；不填就用主機名稱 |
| `board` | inventory（每台） | 那台車接的 Arduino：`mega` 或 `uno`，只是記錄（部署結果會印出來），指令由 `cart` 決定；`""` = 還沒確認 |
| `serial_port` | inventory（每台） | Arduino 的序列埠；不填或 `""` 就自動偵測（`/dev/serial/by-id` 底下唯一的裝置） |
| `pi_port` / `register_host` | inventory（每台） | API 埠、控制中心連這台 Pi 用的位址 |
| `command_timeout` / `max_command_timeout` / `baud_rate` | `group_vars/all.yml` | 寫進每台 Pi 的 `.env` |

**inventory 是唯一的裝置清單**：控制中心直接讀它（Docker 把 `deploy/ansible` 唯讀掛進容器，存檔幾秒內網頁就更新），
沒有第二份、也沒有註冊。主機名稱同時是 Pi 的 `PI_ID`、控制中心的 Device ID、Beszel agent 的名稱，三者永遠一致。
新增 / 拿掉 / 改名 / 改 IP 都只改 inventory；網頁上沒有 + Add / Remove。

## 注意事項

- 每台 Pi 的 `.env` 由 Ansible 產生，**手動修改會在下次執行時被覆蓋**——改 inventory 或 `group_vars`
- `inventory.yml` 已列入 `.gitignore`（含 IP），`inventory.example.yml` 才進版控
- `pc_api_token`、Beszel token 都是秘密：用 `-e` 帶入或 `ansible-vault encrypt_string`，不要 commit 明碼

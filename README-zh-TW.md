# Agent Sandbox Kit

*English: [README.md](README.md)。兩份內容不一致時以英文版為準。*

這是一份 guideline 加上幾個小工具，用來在 Mac 上執行 AI coding agent（Claude Code、Codex，之後會支援 Ollama），目標有兩個：

1. agent 碰不到你的私人資料。
2. agent 不能造成無法挽回的損害，無論是在 Mac 上或在 GitHub 上。

這個 kit 靠的是能力邊界（capability boundary），而不是對 agent 下的指示。agent 在用完即丟的 Docker Sandboxes microVM 中執行，網路預設全部封鎖、只開一份簡短的允許清單，並使用一個只限單一 repo、有效期一小時的 GitHub token。即使 agent 無視它收到的所有規則，也越不過這些邊界。

## 它不是什麼

這個 kit 只認得一種單位：Mac 上、origin 在 GitHub 的一個 git repo。它不知道你的專案、你的 branch、你如何規劃工作，也不知道你如何審查。排程或協調 agent 的工具可以建在它之上；kit 本身不需要這些工具。

它也不是保證。請見下方「現況」。

## 四個指令

所有指令都經由 `agentctl` launcher 執行。

| Command | What it does |
|---|---|
| `agentctl setup` | 每台 Mac 只做一次。鎖定 Docker Sandboxes：關閉 SSH agent 轉送、關閉共用 skill、套用全部封鎖的網路 preset，以及基本允許清單。 |
| `agentctl run [claude\|codex\|ollama]` | 在 repo 內執行。為它啟動一個全新的 sandbox，並在裡面開一個 shell，由你在那裡啟動 agent。`--agent` 直接進入 agent，`--prompt TEXT` 或 `--prompt-file FILE` 無人值守執行。執行結束時，會把執行留在 `/tmp/agentctl-output/` 的檔案複製到 Mac，並移除 sandbox。 |
| `agentctl check [HARNESS] [--template IMAGE]` | 啟動一個全新的 sandbox（加上 `--template` 時從你自己的 template），從裡面執行邊界檢查，然後移除它。 |
| `agentctl github-check OWNER/REPO` | 只用於拋棄式 repo：以 agent token，實際嘗試 checklist C、D 節所說 agent 在 GitHub 上必須能做與絕不能做的事，然後移除它所建立的東西。 |
| `agentctl doctor` | 檢查這台 Mac 的衛生狀況：repo 位置、Full Disk Access、備份、是否已安裝 Docker Sandboxes、host 上的 agent CLI。 |

`agentctl run` 會拒絕以下情況：origin 不是單純的 GitHub URL、URL 內含認證資訊，以及 git config 設有 `http.*extraheader` 的 repo。Ollama 只對單一 sandbox 開放，而且只用於 `agentctl run ollama`。

`agentctl clean` 會移除目前這個 repo 的執行所遺留的 sandbox（被中止，或 Mac 重新啟動），只在沒有執行正在進行時使用。另有兩個給管理員用：`agentctl rulesets [OWNER/REPO] [--main-merge]` 套用建議的 GitHub ruleset（`--main-merge` 另外讓 agent token 無法 merge），`agentctl version` 顯示已安裝的版本。

常用的 `run` 選項：`--agent`（直接啟動 agent，而不是開 shell）、`--build-network`（同時允許套件 registry）、`--settings FILE`（Claude Code 的 deny rule）、`--label NAME`、`--prompt TEXT`、`--prompt-file FILE`、`--no-token`（sandbox 裡完全沒有 GitHub token）、`--mcp NAME`（接上用 `sbx mcp add` 登記過的 host MCP server）、`--json`（無人值守執行結束時，在 stdout 印出一行 JSON）、`--template IMAGE`（從你自己的 image 啟動，以 digest 鎖定，或是名稱不含 `/` 的本機 template）。

## 安裝

在本 repo 的 clone 內執行：

```bash
./install.sh
```

這會依 commit SHA 把一個版本以唯讀方式安裝到 `~/.local/share/agent-sandbox-kit/versions/`，並把 `agentctl` launcher 放進 `~/.local/bin`。在終端機中，它會先顯示版本與包含該版本的 branch，並在安裝前詢問（`AGENT_SANDBOX_YES=1` 可略過詢問）。接著，每台 Mac 只需執行一次：

```bash
agentctl setup
```

在這之前，你還需要 Docker Sandboxes 和你自己的 agent GitHub App。[docs/setup-zh-TW.md](docs/setup-zh-TW.md) 依序列出每個步驟。

## 接下來讀什麼

| Document | Read it to |
|---|---|
| [docs/guideline-zh-TW.md](docs/guideline-zh-TW.md) | 了解設計：原則、信任區、每項控制能擋什麼。 |
| [docs/setup-zh-TW.md](docs/setup-zh-TW.md) | 一步一步設定一台 Mac。 |
| [docs/checklist-zh-TW.md](docs/checklist-zh-TW.md) | 自己嘗試突破邊界，並記錄結果。 |
| [docs/suggestions/agents-md-zh-TW.md](docs/suggestions/agents-md-zh-TW.md) | 把規則複製到你自己專案的 `AGENTS.md`。 |
| [docs/suggestions/github-zh-TW.md](docs/suggestions/github-zh-TW.md) | 設定 agent GitHub App 的權限與 repo 的 ruleset。 |
| [docs/status-zh-TW.md](docs/status-zh-TW.md) | 查看已看到可以運作的部分、尚未驗證的部分、已知限制與預定的工作。 |

## 現況

安裝、`agentctl setup`、`agentctl run` 與 `agentctl check` 已經在一台裝有 Docker Sandboxes v0.54.1 的 Mac 上執行過（2026 年 11 月）：sandbox 的邊界、網路 allowlist 與 placeholder token 都依設計運作。token 在 GitHub 上能做與不能做什麼、ruleset（以 `agentctl github-check` 在可丟棄的 repo 上驗證）、70 分鐘後的 push、Claude Code 與 Codex、template，以及由 Mac 上的工具啟動的執行，也都看過可以運作。有些部分還沒驗證，其中包括 Mac 睡眠時 token 的更新，以及 `--build-network`。細節在 [docs/status-zh-TW.md](docs/status-zh-TW.md)。在你自己的機器上執行過 [docs/checklist-zh-TW.md](docs/checklist-zh-TW.md) 之前，請把每一項控制都視為在那台機器上未經證實。

## 語言

每份文件都有英文原文，旁邊有一份繁體中文版本，檔名為 `name-zh-TW.md`。兩者不一致時，以英文版為準。

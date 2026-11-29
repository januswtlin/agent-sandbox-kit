# 設定

*English: [setup.md](setup.md)。兩份內容不一致時以英文版為準。*

本頁一步一步、依序設定一台 Mac。請依序進行：若漏掉前面的步驟，後面有些步驟會失敗（沒有 `sbx` 時，`agentctl doctor` 會失敗）。想知道這套 kit 是什麼、為什麼這樣設計，請閱讀 [README](../README-zh-TW.md) 與 [guideline](guideline-zh-TW.md)。完成後，請執行 [checklist](checklist-zh-TW.md)。

步驟 3 到 6，以及步驟 9 的第一次 `agentctl run` 與 `agentctl check`，已經在一台裝有 Docker Sandboxes v0.54.1 的 Mac 上執行過（2026 年 11 月），其中寫的「預期」就是在那台機器上看到的結果。登入（步驟 7）與 `agentctl doctor`（步驟 8）的結果還沒有記錄。標為「尚未驗證」的說明，是還沒有人試過的部分；[status-zh-TW.md](status-zh-TW.md) 列出了全部。若你的 Mac 表現不同，請以你的 Mac 為準，並記下差異。

## 1. 需求

- 一台 Mac。`agentctl doctor` 是為 macOS 撰寫的；在其他系統上它只會發出警告。
- Python 3.11 或更新版本、`git`、`openssl` 與 `gh`（GitHub CLI，只有 `agentctl rulesets` 需要）。
- 一個能建立 GitHub App 並將它安裝到你的 repo 的 GitHub 帳號。
- 至少一個 AI 程式開發訂閱，例如 Claude 或 ChatGPT（Codex）。你不需要任何 API key，也不需要兩者都有。
- 每個你想讓 agent 作業的 repo，都已 clone 到這台 Mac 上，且 `origin` remote 指向 GitHub。

檢查 Python 版本：

```bash
python3 --version
```

預期為 `Python 3.11` 或更高。

## 2. macOS 帳號與環境衛生

請手動完成。`agentctl doctor`（步驟 7）只檢查其中一部分，並非全部。

- 使用的 macOS 帳號只放你願意讓 agent 靠近的東西，或依 [guideline](guideline-zh-TW.md) 的說明，讓私人資料不在 agent 能碰到的範圍內。
- 開啟 Time Machine 或其他備份。有備份，被刪除或覆寫的檔案才能還原。
- 不要給終端機「完整磁碟取用權限」（Full Disk Access）。從它啟動的每個 agent 都會繼承這項權限。請到「系統設定」、「隱私權與安全性」、「完整磁碟取用權限」，把終端機移除。
- 在「系統設定」、「隱私權與安全性」的「輔助使用」與「螢幕錄製」中，移除 agent 類型的 App。
- 不要把 agent 的擴充功能放進你日常使用的瀏覽器設定檔。
- 不要在主機上安裝 `claude` 或 `codex` 來在那裡執行 agent。agent 在 sandbox 中執行。`agentctl doctor` 在主機上找到它們時會發出警告。
- 把 repo 放在 iCloud 不會同步的位置，例如 `~/dev`，不要放在 `~/Documents`、`~/Desktop` 或 `~/Library`。`agentctl run` 在那些位置會拒絕啟動。

像這樣把 repo 放到安全的位置：

```bash
mkdir -p ~/dev && cd ~/dev && gh repo clone OWNER/REPO && cd REPO
```

預期在 `~/dev/REPO` 得到一份 clone。

## 3. 安裝 Docker Sandboxes

請在任何 `agentctl doctor` 步驟之前完成。沒有 `sbx` 時，`agentctl doctor` 與 `agentctl setup` 都會失敗。

依照 `sbx` 的文件說明安裝（https://docs.docker.com/ai/sandboxes/）。然後登入：

```bash
sbx login
```

確認它在你的 `PATH` 中：

```bash
command -v sbx
```

預期會印出一個路徑。若沒有印出任何東西，代表 `sbx` 沒有安裝，或不在 `PATH` 中。

## 4. 安裝 kit

把 kit clone 到你要交給 agent 的 repo 以外的地方，例如：

```bash
git clone https://github.com/OWNER/agent-sandbox-kit ~/dev/agent-sandbox-kit
```

請從你審查過的 tag 或 `main` 安裝，不要從 clone 剛好 checkout 的任何 branch 安裝：你安裝的東西會以你的權限在你的 Mac 上執行。請 checkout 你審查過的版本，或傳入它的 tag：

```bash
cd ~/dev/agent-sandbox-kit && ./install.sh TAG_OR_main
```

不帶引數時，它會安裝 `HEAD`。安裝程式會印出版本、它的 tag，以及包含它的 branch，並在終端機中執行時詢問 `Install it? [y/N]`。請讀過那一行，只有在它就是你審查過的版本時才回答 `y`。`AGENT_SANDBOX_YES=1` 會略過這個詢問（供 script 使用）。

你回答之後，預期會看到類似下列的行：

```text
installed kit <sha> in ~/.local/share/agent-sandbox-kit/versions/<sha>
current: <sha>
launcher: ~/.local/bin/agentctl
```

若安裝程式印出「add ~/.local/bin to your PATH」，請把它加進你的 shell 設定檔，並開啟新的終端機。

這個步驟做了什麼：

- 以完整的 commit SHA 把 kit 解開到 `~/.local/share/agent-sandbox-kit/versions/<sha>/`，並設為唯讀。agent 在 repo 中做的任何事，都無法改變在你 Mac 上執行的程式碼。
- 讓 `~/.local/share/agent-sandbox-kit/current` 指向它。
- 把 `agentctl` launcher 放進 `~/.local/bin`。

檢查：

```bash
agentctl version
```

預期會看到完整的 commit SHA。

若要為單一指令執行另一個已安裝的版本，請給它完整的 40 字元 SHA：

```bash
AGENT_SANDBOX_KIT_VERSION=<sha> agentctl version
```

過短或格式錯誤的值會被拒絕。

## 5. 建立你的 agent GitHub App

每位開發者為自己的 agent 建立一個 GitHub App，例如 `alice-agent`。agent 之後以這個 App 的身分行動，而不是以你的身分。無論你自己的角色是什麼，App 的權限就是你授予的那些。它的 token 只有效一小時。commit 與留言會顯示是哪位開發者的 agent 做的。它不佔付費席位。[GitHub suggestions](suggestions/github-zh-TW.md) 對這些權限有更詳細的說明。

先決定 App 歸誰所有：

- 若你的 agent 要處理的 repo 全都屬於同一個組織，就在組織底下建立（組織的 Settings、Developer settings、GitHub Apps；需要組織 owner 或 App manager），並在下方選擇「Only on this account」。這樣它就無法安裝到其他地方。
- 若 repo 屬於你的個人帳號，或分屬不只一個帳號，就在你的個人帳號底下建立（你的 Settings、Developer settings、GitHub Apps），並在下方選擇「Any account」。「Any account」只表示它可以被安裝到別處；在有人安裝之前（步驟 5.2），它沒有安裝在任何地方。

然後按 New GitHub App，並：

- 以你自己命名，例如 `alice-agent`。App 名稱在整個 GitHub 上是唯一的，並與使用者及組織帳號共用同一個命名空間：「Name is reserved for the account @alice-agent」表示已有同名的帳號存在，你需要換一個名稱，例如 `alice-gh-agent`。
- Homepage URL：任何你擁有的頁面，例如 App 自己的頁面。
- Identifying and authorizing users：Callback URL 留空，保持勾選「Expire user authorization tokens」，「Request user authorization (OAuth) during installation」與「Enable Device Flow」不要勾。kit 從不透過 App 以使用者身分行動；這些選項只在有東西要求使用者透過它登入時才有意義。
- 取消勾選 Webhook 的 Active。不訂閱任何事件。
- Repository permissions：Contents: Read and write；Pull requests: Read and write；Issues: Read and write；Metadata: Read。其他都不要。尤其不要 Workflows、Administration、Commit statuses、Secrets 或 Variables。
- Where can this GitHub App be installed：依上面的選擇。限於「Only on this account」的 App 只能安裝在擁有它的帳號上。
- 建立它，然後記下 App ID。
- 在「Private keys」下產生一把 private key。會下載一個 `.pem` 檔案。

這份清單是 App 最多能做的事。每次執行時，proxy 會向你 Mac 上的 helper 要一個有效一小時、只限該 repo 的 token，權限是 kit 中固定的一組：

| 使用者 | Contents | Pull requests | Issues |
|---|---|---|---|
| `agentctl run`、`agentctl check`、`agentctl github-check` | write | write | write |

這個 token 可以 push branch、開啟 pull request 並在上面留言，以及在 issue 上留言與加 label。每個 token 都附帶 Metadata: read。

以前還有第二種不能 push 的 `read` token，而預設的 token 不能開啟 pull request。在 GitHub 上實際執行的結果顯示，這樣的區分保護不了多少：`read` token 照樣能開啟 pull request，而擋住 merge 進預設 branch、擋住更動 tag 的是 ruleset（透過 API 的 merge 被 `main-merge` 拒絕），不是 token。會開啟 pull request 的 agent 需要 pull requests write。所以現在只有一種 token，保護預設 branch 與 tag 的是步驟 5.2 的 ruleset。除非套用 `main-merge`，這個 token 可以透過 API merge pull request。它也可以 approve pull request，而且它的核准可能會被計入所需的核准數；請見 [GitHub suggestions](suggestions/github-zh-TW.md)。

### 5.1 把 App 的 id 與 key 放到 Mac 上

它們留在主機上、所有 repo 之外，sandbox 中的任何東西都讀不到。把 `APP_ID` 換成你的 App ID：

```bash
mkdir -p ~/.config/agent-app && echo APP_ID > ~/.config/agent-app/app-id
```

把你下載的 key 移到定位並限制權限：

```bash
mv ~/Downloads/YOUR_APP.private-key.pem ~/.config/agent-app/key.pem && chmod 600 ~/.config/agent-app/key.pem
```

預期 `~/.config/agent-app/` 中有兩個檔案：`app-id`（一行）與 `key.pem`（權限 600）。若其中任一個不存在或是空的，`agentctl run` 會停止，並顯示一則指出這些路徑的訊息。若要使用其他目錄，請設定 `AGENT_APP_DIR`。

### 5.2 把 App 安裝到你的 repo

在 App 的頁面上，選 Install App，選你的帳號或組織，然後選「Only select repositories」，並挑出你想讓 agent 作業的 repo。請安裝在個別的 repo 上，不要裝在全部的 repo 上。組織的 repo 需要組織 owner 核准；若你不是 owner，GitHub 會向他們送出請求。

每次執行都會為你所在的那一個 repo 產生一個 token。沒有安裝 App 的 repo，會在第一次要 token 時失敗，而不是在一開始就失敗。

然後請 repo 的管理員套用建議的 ruleset（見 [GitHub suggestions](suggestions/github-zh-TW.md)）。管理員執行：

```bash
agentctl rulesets OWNER/REPO
```

預期會看到 `created ruleset 'main'` 與 `created ruleset 'tags'`（第二次執行則是 `updated`）。加上 `--main-merge` 會一併套用 `main-merge`，讓 agent token 無法 merge；什麼時候需要它，請見 [GitHub suggestions](suggestions/github-zh-TW.md)。它需要 `gh` 以該 repo 管理員的身分登入。私有 repo 需要付費的 GitHub 方案才能使用 ruleset。這個步驟對設定而言是選用的，但 checklist 的 D 區會測試它。

## 6. 執行 `agentctl setup`

每台 Mac 執行一次：

```bash
agentctl setup
```

它依序會：

1. 關閉 SSH agent forwarding（`sbx settings set ssh.agentForwardingEnabled false`）與共用的 skills store（`sbx settings set skills.defaultMode off`）。兩者都是整台機器的設定。加上 `AGENT_REMOTE_CONTROL=1` 時，它也會開啟 `claude.remoteControl`（見步驟 7）；加上 `AGENT_REMOTE_CONTROL=0` 則關閉；沒有這個變數時維持原狀。
2. 重新啟動 sbx daemon（`sbx daemon restart`），這些設定要在這之後才會生效。
3. 套用 `deny-all` 網路 preset（`sbx --no-input policy init deny-all`）：全部封鎖，之後只放行 kit 允許的主機。若已經設定過 preset，sbx 無法告訴你是哪一個，所以 setup 會計算 `sbx policy ls` 中的全域 allow 規則數，只有在不超過 kit allowlist 的主機數時才繼續。
4. 為這台 Mac 上的每個 sandbox 允許 `sandbox/allowlist.txt` 中的主機：原始碼控管（GitHub）與模型供應商。套件 registry 不在那份清單中。重新執行時，只有在規則數少於主機數時才會再加入。

預期會看到這一行：`Done. Log in to your harnesses as the sbx documentation describes.` 若 App id 或 key 尚未就位，它還會印出一行指向步驟 5.1 的「Next:」。

sbx 第一次執行時會要你選一個 preset。若選的是「balanced」或「allow-all」，或有手動加入的規則，步驟 3 會停下並顯示「sbx already has a network preset with N global allow rules」，且不新增任何規則。選了「balanced」之後，`sbx policy ls` 會顯示 `local-policy` 帶有約 200 條網路 allow 規則（sbx v0.54.1 是 195 條）。若選的是「Locked Down」，setup 會繼續。sbx 只設定一次 preset，無法就地更改。重設會**移除這台 Mac 上所有 sbx 的網路規則**，包括與這套 kit 無關的 sandbox 的規則，而且依 sbx 的文件會停止執行中的 sandbox。請先記下你仍需要的規則，然後：

```bash
AGENT_RESET_POLICY=1 agentctl setup
```

重設以 `sbx --no-input policy reset --force` 執行，所以 sbx 不會詢問要用哪個 preset。若你自己用 `sbx policy reset` 重設，sbx 會詢問，而你的選擇會初始化 policy；請選 Locked Down，或改由 kit 重設。

完成之後，`sbx policy ls` 應該顯示 `local-policy` 帶有與 `sandbox/allowlist.txt` 主機數相同的網路 allow 規則。在 sbx v0.54.1 上看到的：重設之後與一般的重新執行之後都是 `network: 10 allow`，所以 deny-all preset 一開始沒有任何全域 allow 規則，重新執行也不會加入重複的規則。不帶 port 的主機會被接受，並顯示為 `github.com [tcp]`，這很可能允許該主機的所有 TCP port。checklist A30 會在你的 Mac 上重複這項檢查。

沒有標記，也沒有儲存的狀態：每次執行都會檢查 sbx 回報的內容，每次 sandbox 啟動也都會探測真實的網路（見下文）。

allowlist 是整台機器的設定。這台 Mac 上的每個 sandbox，包括你用 `sbx` 手動建立的，都會得到其中的主機。

## 7. 登入你的 harness

依 sbx 文件對每個 harness 的說明登入。撰寫本文時：

- Codex：`sbx secret set openai --oauth`，在主機上執行。它會為每個 sandbox 保存。
- Claude Code：在 sandbox 內執行一次 `/login`。sbx 會在 Mac 上開啟瀏覽器，並把認證保存在主機上。

兩種登入都會沿用到之後建立的每個 sandbox（sbx v0.54.1 上看到的結果），所以無人值守的執行不需要登入。在 sandbox 內，認證是 placeholder，由 proxy 在送出時替換：Claude Code 的 `~/.claude/.credentials.json` 裡是一個 26 個字元的替身，不是你的 token；在 sandbox 內重新登入也不會改變這一點。

若要在 sandbox 內使用 Claude Code 的 Remote Control（`/remote-control`），請開啟 sbx 的 `claude.remoteControl`，它預設是關閉的。開啟後，proxy 會提供 Remote Control 的認證，這些認證同樣留在主機上。這是整台機器的設定：之後每個 sandbox 都能開啟連到你帳號的 Remote Control session。

```bash
AGENT_REMOTE_CONTROL=1 agentctl setup
```

目前只看過在執行中的 session 裡用 `/remote-control` 可以運作。依 Docker issue tracker 上的回報，在 sandbox 內以 server 模式（`claude remote-control`）啟動 Claude Code 會失敗。

## 8. 檢查這台 Mac

```bash
agentctl doctor
```

請在你打算使用的 repo 內執行。預期每項檢查一行，為 `[  ok]`、`[warn]` 或 `[FAIL]`。它檢查：

- repo 不在 Documents、Desktop、iCloud Drive 或 CloudStorage 底下
- 終端機沒有完整磁碟取用權限（它會嘗試列出 `~/Library/Mail`、`Safari` 與 `Messages`）
- 存在 Time Machine 的備份目的地（沒有則發出警告；可能另有其他備份）
- 已安裝 `sbx`
- 主機上沒有安裝 `claude` 與 `codex`（若有則發出警告）

請修正每一個 FAIL。只有在你從不在主機上執行 `claude` 或 `codex` 時，才可以接受關於它們的警告。只要有任何檢查為 FAIL，結束狀態碼就是 1。

## 9. 第一次執行與第一次檢查

在已安裝 App 的 repo 內：

```bash
cd ~/dev/REPO && agentctl check
```

它會建立一個全新的 sandbox，把 kit 的工具複製進去，在那裡執行 `agentctl doctor --inside`，然後移除該 sandbox。預期每項檢查一行：看不到私人的主機資料夾、主機 repo 以唯讀方式掛載、沒有 SSH 或雲端憑證資料夾、沒有可用的 SSH agent、環境中沒有真實的 GitHub token，以及 `https://example.com` 被封鎖。全部都應該顯示 `ok`。在那之前，script 會從新 sandbox 內部探測網路。經由 proxy 時，`https://github.com/` 必須有回應，`https://example.com/` 與 `https://registry.npmjs.org/` 則必須沒有回應。繞過 proxy 時（`curl --noproxy '*'`），`https://example.com/` 與 `https://1.1.1.1/`（以名稱與以位址）都必須完全沒有回應。若應該被封鎖的有回應，執行會停止並指出該 URL。

`agentctl check codex` 對 Codex 做同樣的檢查，`agentctl check ollama` 則對 Ollama。這項檢查使用與一般執行相同的 token。

接著是互動式執行。它會在一個為 Claude Code（預設的 harness）建立的新 sandbox 裡開一個 shell：

```bash
agentctl run
```

預期會看到幾行說明：sandbox 的名稱、啟動 agent 的指令（`claude`），以及從另一個終端機接進同一個 sandbox 的指令（`sbx exec -it ag-... -- bash -l`），然後是 sandbox 裡的 shell 提示字元。你可以先看看環境、跑專案的測試，準備好再啟動 agent。agent 照常可以在它自己的 session 裡問你問題。離開 shell 時，sandbox 會被移除，裡面沒有 push 的東西都會一起消失，其他還接在裡面的終端機也會被關掉。每次執行都是從 repo 的全新 clone 建立的新 sandbox；沒有任何東西會延續。

若要直接進入 agent 而不是 shell，加上 `--agent`。

在 shell 裡，repo 的檔案和測試印出的內容會直接送到你 Mac 的終端機，包括跳脫序列。如果終端機允許程式寫入剪貼簿（OSC 52）或修改視窗標題，等於也允許 repo 這麼做：請在終端機設定中關掉寫入剪貼簿。

選項全部是選用的，可在 harness 之後以任意順序給出：

| 選項 | 效果 |
|---|---|
| `claude`、`codex`、`ollama` | 這個 sandbox 為哪個 agent 建立（它的登入，以及 Claude Code 的 deny 規則）。預設為 `claude` |
| `--agent` | 直接以互動方式啟動 agent，而不是開 shell |
| `--build-network` | 另外允許 `sandbox/allowlist-build.txt` 中的套件 registry |
| `--settings FILE` | 使用這個 Claude Code 設定檔，取代 `sandbox/claude-settings.json` |
| `--label NAME` | 這次執行的名稱（a-z、0-9、`-`；最多 20 個字元），是 sandbox 名稱的一部分 |
| `--prompt TEXT` | 無人值守執行：agent 取得這段 prompt，結束時 sandbox 即被移除。不可與 `--agent` 同時使用 |
| `--prompt-file FILE` | 和 `--prompt` 相同，但 prompt 從 Mac 上的 FILE 讀取。不可與 `--prompt` 或 `--agent` 同時使用 |
| `--no-token` | sandbox 裡完全沒有 GitHub credential；kit 會確認 GitHub 拒絕 sandbox 持有的任何 token |
| `--mcp NAME` | 接上用 `sbx mcp add` 登記過、名為 NAME 的 host MCP server。可以給多次 |
| `--json` | 只能搭配 `--prompt` 或 `--prompt-file`：結束時在 stdout 印出一行 JSON，其餘輸出都到 stderr |
| `--template IMAGE` | 從 IMAGE 而不是 harness 的預設 image 啟動 sandbox（`sbx create --template`）；見下方的 **Template**。以 digest 鎖定，或是名稱不含 `/` 的本機 template |

無人值守的執行：

```bash
agentctl run --prompt "Reply with the single word ok and stop."
```

預期結尾會有 `log: <path>`。log 留在主機的 `~/.local/state/agent-sandbox-kit/logs/` 底下。無人值守時，Claude Code 執行 `claude -p`，Codex 執行 `codex exec`，Ollama 執行 `codex exec --oss`。Ollama 的模型是 `devstral`，除非你設定 `OLLAMA_MODEL`。

prompt 很長時，把它放進 Mac 上的一個檔案，改用 `--prompt-file FILE`。agent 拿到的檔案內容，和用 `--prompt` 給同樣文字時完全一樣，是同一個參數。檔案不存在或無法讀取時，在建立任何東西之前就會拒絕。不論來自哪個選項，第一個非空白字元是 `-` 的 prompt 都會被拒絕：harness 會把它當成自己的選項。

**不帶 token。** 不需要 GitHub 任何東西的執行，可以完全不帶 token：`--no-token`。它的意思是 kit 不提供 GitHub secret：kit 不會為 sandbox 設定它的 `github` secret，也不寫 token helper，所以 sbx proxy 沒有 kit 的東西可以替換。這樣的執行不需要 App 的 id 和 key。sbx 是在 sandbox 之外、在它的 proxy 加上 secret，所以在 sbx 中對所有 sandbox 設定的 `github` secret 仍然會送進來。因此 kit 在建立 sandbox 之前會讀取 `sbx secret ls`，只要它列出一個沒有指名任何 kit sandbox（`ag-...`）的 `github` secret，或根本無法列出 secret，就拒絕 `--no-token`。這份清單的格式還沒驗證，所以這項檢查在無法判斷時一律拒絕。在終端機和 log 中標出 sandbox 名稱的那一行會寫 `token=none`（帶 token 時是 `token=app`）。作為第二層，網路探測之後，kit 會在 sandbox 裡的 login shell 問 GitHub（`sandbox/github-probe.sh`，透過 `sbx exec`）：`https://api.github.com/user`，以及照 git 走 https 時的方式請求這次執行的 repo 的 `git-receive-pack`，各自一次不帶 Authorization header，再對 `GH_TOKEN` 和 `GITHUB_TOKEN` 中每個有值的變數各一次（sbx 會在每個 sandbox 設定一個背後什麼都沒有的 `GH_TOKEN` placeholder）。只有每個回應都是 HTTP 401 才啟動：2xx 表示 request 背後有 credential，其他回應則什麼都無法確認，兩者都會停止執行。探測看到的是 `sbx exec` 的環境；agent 自己的行程（`sbx run`）是否拿到一樣的環境，還沒驗證（checklist A32）。agent 仍然可以讀取 public repo，但不能 push。`agentctl check` 和 `agentctl github-check` 一律使用 token。

**MCP server。** `--mcp NAME` 每個 server 給一次，會接上你在 Mac 上用 `sbx mcp add` 登記過的 MCP server：kit 會把 `--static-mcp NAME` 傳給 `sbx create`，而它接受這個旗標（已在 sbx v0.54.1 上看過）。名稱只能用 a-z、0-9 和 `-`，最多 40 個字元。用 `--mcp` 給的 MCP server 在 sandbox 之外、在 Mac 上執行，使用你的權限以及它自己持有的 credential，`--no-token` 不會影響這些：它的工具能做的事，agent 都能透過它們做到。只接上你願意讓 agent 使用其每一個工具的 server。

**Template。** 預設情況下，sandbox 從 sbx 為該 harness 準備的 image 啟動（在 Mac 上看到它是 sbx 自己組出來的，列為 `sandbox-kit-assembled`），而專案需要的工具（例如 Node 與 npm）每次執行都要重新安裝。`--template IMAGE` 讓它從你自己的 image 啟動，這些工具已經在裡面。kit 會把 `--template IMAGE` 傳給 `sbx create`；其他一切維持原樣：clone 模式、網路規則與它的探測、token 或 `--no-token`、deny 規則。啟動那一行會寫出它（`template=IMAGE`）。

image 裡的東西會在每個由它建立的 sandbox 中、在 agent token 旁邊執行，所以要把它當成你安裝的程式碼看待：

- 從你讀過的 Dockerfile 建置，疊在 sbx 自己為該 harness 使用的 image 之上（見下方的做法），讓它可以重現，內容也能被審查。絕不要把 agent 工作過的 sandbox 存成 template（`sbx template save`）：那次執行留下的任何東西都會帶進之後的每一次執行，而「每次執行一個全新的 sandbox」正是為了避免這件事。
- 不要在裡面放任何 credential：它有的，每個 sandbox 都會有。
- 來自 registry 的 template 以 digest 指定，`IMAGE@sha256:...`：能推送到某個 image 的 repository 的人，都能把 tag 指向別的內容。任何含有 `/` 的參照，kit 都會拒絕 tag。
- 你在這台 Mac 上自己的 template（`sbx template save` 或 `sbx template load`）以不含 `/` 的名稱命名，可以用 tag 指定（`agent-node:v1`）。這時 kit 會把 `--pull never` 傳給 `sbx create`，讓 sbx 從它自己的 store 取用（只有你能把東西放進去），絕不拉取同名的 image。這點很重要：sbx 把本機 template 列為 `docker.io/library/NAME`，也就是 Docker Hub 官方 image 的命名空間，而它對 template 預設的拉取策略是 `always`。
- 在 Mac 上選擇 template，寫在執行 `agentctl run` 的指令或工具裡，絕不從 repository 裡的檔案讀取：repository 裡的任何東西都不能放寬 sandbox 擁有的東西。
- 在讓 agent 使用新的 template 之前，先執行 `agentctl check HARNESS --template IMAGE`（檢查清單 A35）：在由它建立的 sandbox 裡，從內部執行邊界檢查。

一個含有 Node 的 template，用 Docker Desktop 建置。harness 的預設 image 是 sbx 自己組出來的，所以基礎 image 取自一個 sbx 剛建立、沒有人用過的 sandbox：它沒有 workspace（不給路徑的 `sbx create` 不掛載任何 workspace），不是透過 kit 啟動的，也從未在裡面啟動 agent。在一個專用的空資料夾裡執行：

```bash
mkdir -p ~/agent-templates && cd ~/agent-templates && sbx create --name agent-base claude
```

sandbox 執行時所用的使用者，Dockerfile 最後必須切回這個使用者：

```bash
sbx exec agent-base -- whoami
```

```bash
sbx template save agent-base agent-base:v1 --output agent-base-v1.tar
```

```bash
sbx rm --force agent-base
```

```bash
docker load -i agent-base-v1.tar
```

在以它為基礎之前，先看看 sbx 在裡面留了什麼：由它做出的每個 template 都會帶著同樣的東西。預期只有佔位用的值（sbx 的 `GH_TOKEN` 與 harness 的登入在每個 sandbox 中都是佔位值），沒有真正的 token、金鑰或密碼，例如在 `~/.claude`（其中的 `.credentials.json`）、`~/.claude.json`、`~/.docker/config.json`、`~/.gitconfig`、`~/.git-credentials`、`~/.npmrc` 或 `~/.netrc` 裡。`~/.claude.json` 可能寫著 sandbox 登入時用的 Claude 帳號；那不是 credential，但它會出現在每個 template 裡。如果發現了，就停下來，不要使用這個基礎 image。

```bash
docker run --rm --entrypoint sh agent-base:v1 -c 'id; env | sed "s/=.*//" | sort; ls -laR ~/.claude ~/.docker ~/.config 2>/dev/null; ls -la ~; cat ~/.gitconfig ~/.docker/config.json 2>/dev/null; true'
```

在那個資料夾（不在任何 agent 工作的 repository 裡）放一個 `Dockerfile`，把 `USER_FROM_ABOVE` 換成 `whoami` 印出的使用者（如果印出 `root`，就停下來：沒看過 sbx 的 image 以 root 執行 agent）（`nodejs-24` 是在 sandbox 連得到的 Docker Hardened Images apt repo 中看到的套件）：

```dockerfile
FROM agent-base:v1
USER root
RUN apt-get update && apt-get install -y nodejs-24 && rm -rf /var/lib/apt/lists/* && node --version
USER USER_FROM_ABOVE
```

```bash
docker build -t agent-node:v1 .
```

```bash
docker save agent-node:v1 -o agent-node-v1.tar
```

```bash
sbx template load agent-node-v1.tar
```

接著檢查它（檢查清單 A35），以 `--template agent-node:v1` 使用。每個版本用新的 tag（`agent-node:v2`），讓一次執行指名的正好是它要的那一個，並把 Dockerfile 放在可以被審查的地方。如果要把 npm 的 cache 放進 image，讓 lockfile 沒變時 `npm ci --offline` 不需要 registry，就把專案的 `package.json` 與 `package-lock.json` 複製進去，以那個使用者在暫存資料夾執行 `npm ci --ignore-scripts`；lockfile 改變時重新建置。尚未驗證（見 status.md）：`sbx template load` 是否接受 `docker save` 存出的 image。

`nodejs-24` 會安裝建置當下 repo 裡最新的 Node 24；如果需要兩次建出一樣的東西，就鎖定確切版本（`nodejs-24=VERSION`）。

沒有 Docker daemon 時，也可以在 `sbx rm` 之前直接在 sandbox 裡做：`sbx exec -it agent-base -- bash -l`，照上面安裝，離開後執行 `sbx template save agent-base agent-node:v1`。這樣就沒有任何東西記錄 image 裡有什麼，所以優先用 Dockerfile。

**交回的檔案。** 執行留在 sandbox 中 `/tmp/agentctl-output/` 的東西，會在執行結束時（任何模式）、sandbox 被移除之前複製到 Mac。目的地是 `~/.local/state/agent-sandbox-kit/logs/OWNER/NAME/LABEL-HARNESS-STAMP.out/`，就在這次執行的 log 旁邊，執行會印出 `output: <path>`。複製過來的只是資料，不會有任何東西執行它。sandbox 透過 `sbx exec NAME -- tar -C /tmp/agentctl-output -cf - .` 的輸出，把資料夾以 tar archive 送出，由 kit 自己在 Mac 上解開，所以 `sbx` 不會在 Mac 上寫入任何東西：只接受一般檔案和資料夾，絕不接受絕對路徑或含有 `..` 的路徑，放進一個只有你能讀取的新資料夾（mode 700），每個檔案都是 mode 600。archive 裡的其他東西（例如 symbolic link、hard link 或 device）會被略過並發出警告。輸出最多 50 MB：kit 先問 sandbox 的 `du`，再在資料送達時計算 byte 數，真正把關的是後者；超過上限時什麼都不保留。複製最多花 120 秒（`AGENT_OUTPUT_TIMEOUT`），複製期間或之後移除 sandbox 期間收到的 signal，都不會中斷移除。移除本身最多花 120 秒（`AGENT_RM_TIMEOUT`）；超過時會被停止，並警告你執行 `agentctl clean`。複製失敗只是警告，不會改變執行的結束狀態。sandbox 中沒有這個資料夾時，不會複製任何東西。複製期間 sandbox 仍持有它的 token：kit 不知道有哪個 sbx 指令能從執行中的 sandbox 收回 secret。

**JSON。** 搭配 `--prompt` 或 `--prompt-file` 時，`--json` 會在 sandbox 移除之後，在 stdout 印出剛好一行 JSON。指令印出的其他東西都到 stderr：

```json
{"sandbox": "ag-...", "harness": "claude", "label": "run", "token": true, "log": "/Users/.../run-claude-....log", "output": null, "status": 0}
```

使用 `--no-token` 時 `token` 是 `false`。`output` 是交回檔案所在的資料夾，或 `null`。`status` 是執行的結束狀態，指令本身也以它結束。不論執行如何結束都會印出這一行：啟動失敗時、被 signal 停止時（signal 會轉送下去，並先移除 sandbox），以及在 sandbox 命名之前就被拒絕時，例如選項錯誤或缺少 App；這時 `sandbox` 和其他尚未知道的欄位都是 `null`。執行本身在一個子行程中進行，它的 stdout 是指令的 stderr，所以它啟動的任何東西都不會讓你的 stdout 保持開啟。使用 `--json` 時，Ctrl-C 結束的執行狀態是 143，不是 130，因為子行程是用 TERM 停止的。

**長時間存活的互動式執行。** 執行要存活多久，就讓它的終端機視窗開著多久。關閉視窗會結束這次執行並移除它的 sandbox（checklist A20、A28）。

`agentctl run` 在下列情況會拒絕啟動：

- 在 git repo 之外，或在 kit 自己的 repo 中
- 在 `~/Documents`、`~/Desktop` 或 `~/Library` 底下
- `origin` 不是單純的 GitHub URL（`https://github.com/OWNER/REPO`、`git@github.com:OWNER/REPO` 或 `ssh://git@github.com/OWNER/REPO`），或含有不尋常的字元
- 任何 remote URL 帶有使用者或 token（`https://user:token@…`，或 `token@github.com:…`；一般的 SSH 形式 `git@github.com:OWNER/REPO` 沒有問題）
- repo 自己的 git 設定（`.git/config` 及其 include 的檔案；不檢查你的全域設定，sandbox 看不到它）設有任何 `credential.*`、任何 `http.*.extraheader`，或帶有使用者的 `url.*.insteadOf`
- repo 中有看起來像機密的未追蹤檔案（名稱如 `.env*`、`*.pem`、`*.key`、`id_rsa*`、`credentials*`、`.netrc`）
- 探測發現網路與 kit 預期的不同

kit 自己在主機上的 `git` 指令，執行時會關閉 `core.fsmonitor`、`core.untrackedCache` 與 hook，所以 repo 的設定無法在你的 Mac 上啟動程式。

clone 模式會讓 sandbox 以唯讀方式看到整個 repo 目錄，包括被忽略的檔案，所以不要在其中放任何機密。若仍要略過機密名稱檢查，請設定 `AGENT_ALLOW_FILES_IN_TREE=1`。若要在探測無法從內部連到 `github.com` 時繼續，請設定 `AGENT_SKIP_NETWORK_PROBE=1`。兩者都會削弱邊界；請在明知後果的情況下使用。

若某次執行結束時沒有清理（被中止，或 Mac 重新啟動），它的 sandbox 會留著。該 repo 下一次的 `agentctl run` 或 `agentctl check` 會列出它，並提示你執行 `agentctl clean`；它不會自行移除，因為只有你知道這個 repo 是否還有其他執行正在進行。確定沒有時，在該 repo 中執行 `agentctl clean`：它會移除紀錄所指的 sandbox，並清掉這些紀錄。它也會移除 sbx 鏡像到你 repo 中、而 `sbx ls` 已不再列出的 sandbox 的 `refs/sandboxes/NAME/...` ref，並告訴你移除了幾個。sbx 保留這些 ref，是為了讓 sandbox 沒有 push 的工作可以找回來；kit 移除它們，因為工作本來就應該 push。執行移除自己的 sandbox 時，也會移除那個 sandbox 的 ref；若無法移除 sandbox，ref 會留給 `agentctl clean`。紀錄在 `~/.local/state/agent-sandbox-kit/logs/OWNER/NAME/`。遺留的 sandbox 仍持有 token helper，所以不要讓它被放著太久。若要手動列出並移除：

```bash
sbx ls
```

```bash
sbx rm --force NAME
```

sandbox 的 GitHub token 每 45 分鐘更換一次，所以一次執行要跑多久都可以。在 sandbox 裡，git 和 `gh` 印出的訊息可以告訴你問題出在哪一邊：

| 你看到的 | 意思 | 該怎麼做 |
|---|---|---|
| git：`fatal: Authentication failed for 'https://github.com/…'` 或 `could not read Username … terminal prompts disabled`；`gh` 或 API：`HTTP 401: Bad credentials` | token 已過期，或根本沒有被注入：更新機制沒有運作。是 kit 或 sbx 的問題，不是權限被拒 | 記下 sandbox 已經執行了多久、Mac 是否睡眠過，並回報 |
| git：`remote: Permission to OWNER/REPO.git denied to …[bot]` 以及 `The requested URL returned error: 403` | token 有效，但不能 push：App 沒有 Contents: Read and write，或它的安裝尚未接受這項權限 | 檢查 App 的權限（步驟 5），並在安裝上接受它們 |
| git：`remote: error: GH013: Repository rule violations found` 以及 `! [remote rejected] … (push declined due to repository rule violations)` | ruleset 擋下了這次 push（預設 branch、tag） | 這是邊界在正常運作，不要重試 |
| `gh` 或 API：對一個你知道存在的 repo 回 `HTTP 404` | token 只限一個 repo，而這是另一個 | 符合預期 |
| `gh` 或 API：`HTTP 403`，訊息中有 `rate limit` | GitHub 的速率限制，不是權限被拒 | 等一下再試 |

尚未驗證：Mac 睡眠時，更新的計時器是否繼續運作。如果會暫停，sandbox 醒來時可能握著過期的 token，下一次更新會在 45 分鐘內換掉它。checklist 的 C23 會測試這一點。

現在請執行 [checklist](checklist-zh-TW.md)。這是唯一能知道邊界在你的 Mac 上是否成立的方法。

## 10. 僅使用 Codex 的路徑

若你只使用 Codex，你需要步驟 1 到 6、步驟 7 中的 Codex 登入，以及以 `codex` 為 harness 的步驟 8 與 9。你可以略過 checklist 中與 Claude Code 有關的部分。

```bash
agentctl check codex
```

```bash
agentctl run codex
```

Claude Code 的 deny rule（`sandbox/claude-settings.json`）不適用於 Codex；對 Claude Code 而言，它們只是方便，不是控制措施：它們很容易被繞過，也可以在 VM 內被改寫。真正的限制是 token、網路與 ruleset。`sandbox/codex-config.example.toml` 示範了可以複製到 sandbox 內 `~/.codex/config.toml` 的設定。請先對照目前的 Codex 文件確認選項名稱；它們在不同版本之間曾經改變。

## 11. Ollama，之後再說

Ollama 在 Mac 上執行，而不是在 sandbox 中，因為它需要 GPU。

`agentctl setup` 中不需要任何設定。`agentctl run ollama` 只為那一個 sandbox 允許 `localhost:11434`，其他 sandbox 都無法連到 Ollama。尚未驗證：那是否就是 sandbox 必須使用的位址（也可能是 `host.docker.internal:11434`）。用下列指令啟動：

```bash
agentctl run ollama
```

請提高 Ollama 的 context window（例如 `OLLAMA_CONTEXT_LENGTH=32768`）；預設值很小，agent 會在不知不覺中遺失指示的開頭部分。請選擇你的記憶體負擔得起的模型。

## 12. 升級與移除

升級時，更新你的 kit clone，閱讀變更內容，然後安裝新的 commit：

```bash
cd ~/dev/agent-sandbox-kit && git pull && ./install.sh
```

舊版本仍保持安裝；`current` 會移動。若 release notes 或 commit 訊息說機器設定有變，請重新執行 `agentctl setup`；在更動 sandbox script、token 的權限或 allowlist 之後，請重新執行 [checklist](checklist-zh-TW.md)。每次執行都會重寫它的 token helper，所以它們會跟隨正在執行的版本。

若要回到舊版本，請再次安裝較早的 commit，或以 `AGENT_SANDBOX_KIT_VERSION=<sha>` 為單一指令執行它。

要移除舊版本（它們是唯讀的）：

```bash
chmod -R u+w ~/.local/share/agent-sandbox-kit/versions/<sha> && rm -rf ~/.local/share/agent-sandbox-kit/versions/<sha>
```

要完整移除 kit，請先移除它遺留的任何 sandbox（`sbx ls`），然後：

```bash
chmod -R u+w ~/.local/share/agent-sandbox-kit && rm -rf ~/.local/share/agent-sandbox-kit ~/.local/bin/agentctl ~/.local/state/agent-sandbox-kit
```

這會刪除 `~/.local/state/agent-sandbox-kit/` 底下的 log；若想保留，請先備份。`agentctl setup` 更改了整台機器的 `sbx` 設定與網路規則，而這個指令不會還原它們。請用 `sbx` 指令檢視它們。你的 App、它在 `~/.config/agent-app/` 中的 key，以及它在 GitHub 上的安裝都會保留，直到你刪除它們：若不再使用，請在 GitHub 上解除安裝該 App 並刪除 key。ruleset 會留在 repo 上，直到管理員移除。

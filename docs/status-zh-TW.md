# 現況

*English: [status.md](status.md)。兩份內容不一致時以英文版為準。*

在真正的 Mac 上已看到可以運作的部分、還沒試過的部分、kit 做不到的事，以及預定要做的工作。跑完一個 checklist 項目或解除一項限制時，請更新這一頁。

## 1. 已看到可以運作

在一台裝有 Docker Sandboxes（sbx）v0.54.1 的 Mac 上，2026 年 11 月。一台機器不能證明每台機器都一樣：請在你自己的機器上跑 [checklist](checklist-zh-TW.md)。

| 範圍 | 看到的結果 |
|---|---|
| 安裝 | `./install.sh REF` 依 commit SHA 安裝一個唯讀的版本，安裝前會詢問，並切換 `current`。 |
| `agentctl setup` | 關閉 SSH agent forwarding 與共用的 skills store，然後重新啟動 daemon。加上 `AGENT_RESET_POLICY=1` 時：重設時不會出現 sbx 選 preset 的提示，接著套用 deny-all preset 與基本 allowlist。`local-policy` 顯示 `network: 10 allow`，一般的重新執行之後也一樣。sbx 第一次執行的提示所留下的「balanced」preset（195 條 allow 規則）會被拒絕。 |
| agent GitHub App | host 會發出有效一小時的 installation token。App 沒有安裝的 repo 會得到 HTTP 404。以「Only on this account」建立的 App，只能安裝在擁有它的帳號上。 |
| `agentctl run` | 每次都是全新的 clone 模式 sandbox。host 的 repo 以唯讀方式掛在 `/run/sandbox/source`。預設開啟 shell，並印出啟動 agent 的指令與開第二個終端機的指令。啟動中途失敗不會留下 sandbox。先前執行留下的 sandbox 會在下一次執行時列出。 |
| sandbox 中的 token | sbx proxy 會執行 host 上的 helper。VM 中的 `GH_TOKEN` 是 placeholder：外觀和真的 token 一樣（`ghs_`，40 個字元），但不符合 helper 交出去的任何一個 token。 |
| `--no-token` 與 sbx 的 `GH_TOKEN` | sbx 會在每個 Claude Code sandbox 裡設定一個 40 個字元的 `GH_TOKEN` placeholder，即使根本沒有 `github` secret 也一樣（`sbx secret ls` 只列出 `anthropic` 和 `openai`，都是 global）。它背後什麼都沒有：在這樣的 sandbox 裡，`api.github.com/user` 和 `/user/repos` 對它都回應 HTTP 401。舊的檢查只要 `GH_TOKEN` 有值就拒絕 `--no-token`，所以這種執行每次都被拒絕；現在改成直接問 GitHub（第 2 節）。 |
| 網路 | github.com 透過 proxy 有回應。example.com 與 registry.npmjs.org 透過 proxy 被拒絕。繞過 proxy 直接連到 example.com 或 1.1.1.1，會在 TLS 交握時被切斷。 |
| `agentctl check` | `doctor --inside` 的每一項都通過：看不到 host 的私人資料夾、host 的 repo 是唯讀的、沒有 SSH 或雲端憑證、沒有轉送的 SSH agent、token 是 placeholder、對外連線被封鎖。 |
| GitHub 上的 token（`agentctl github-check`） | 在一個套用了三個 ruleset 的拋棄式 public repo 上。agent token 可以 push branch，所以 proxy 會把 placeholder 換成真的 token。它不能 push workflow 檔、設定 commit status、更改 repo 設定、列出 secret，也看不到其他 repo。 |
| ruleset（`agentctl github-check`） | `main` 拒絕 push 到預設 branch。`main-merge` 拒絕用 agent token 透過 API merge（HTTP 405，違反規則）：GitHub 把 App 的 token 視為非管理員。`tags` 拒絕 push tag、拒絕取名像預設 branch 的 tag、拒絕刪除 tag，而管理員可以建立 tag。 |
| harness 的登入 | 在某個 sandbox 內登入一次的 Claude Code，以及 Codex 的 `sbx secret set openai --oauth`，都會沿用到之後的每個 sandbox：`agentctl run --prompt` 用 Claude Code 和 Codex 都有回應，`--agent` 啟動的 Claude Code 也是已登入狀態。sandbox 內的 Claude 認證是 26 個字元的 placeholder，不是 token；重新登入也不會改變。Codex 執行時關閉了它自己的核准與 sandbox（`approval: never`、`danger-full-access`），所以圍住它的只有 kit 的限制。 |
| Remote Control | 在 sandbox 內執行 `/remote-control` 會失敗，顯示「Transport recovery exhausted (code 4094)」（worker 註冊時拿到的是 placeholder），直到開啟 sbx 的 `claude.remoteControl`；開啟之後可以從手機使用。 |
| sbx 的 MCP gateway | 在 Mac 上、以 `sbx mcp add` 註冊的 MCP server，可以從以 `--static-mcp` 啟動的 sandbox 呼叫：它的工具以 gateway 的名義出現；從一個 sandbox 裡呼叫，在 Mac 上執行了 `agentctl check`，啟動並移除了另一個 sandbox（約一分鐘，在一次工具呼叫之內完成）。 |
| 長時間的執行 | 等待 70 分鐘之後的 push 成功（C23）：proxy 更新了 token。這次執行期間 Mac 沒有睡眠。 |
| 結束一次執行 | 關閉互動式 `agentctl run` 的終端機視窗，會移除它的 sandbox（A20、A28）。 |
| sbx 的 git 鏡像 | sbx 移除 sandbox 時，會移除它為該 sandbox 在主機 repo 加上的 git remote（`sandbox-NAME`），但會保留該 sandbox 各 branch 的 `refs/sandboxes/NAME/...` 鏡像。現在由 kit 自己移除它們：執行在移除自己的 sandbox 之後，會移除那個 sandbox 的 ref；`agentctl clean` 則移除 sbx 已不再列出的 sandbox 的 ref。 |
| 啟動時間 | 大約 10.7 秒 sandbox 就緒，其中 `sbx create` 占 6.4 到 7.5 秒。`AGENT_TIMING=1` 會印出每一步。 |
| 由 Mac 上的工具啟動的執行 | Mac 上的一個工具（agent-conductor 的 dispatcher）以 `--prompt-file`、`--json` 與 `--mcp` 先後執行了 Claude Code 與 Codex 的 worker：`sbx create` 接受了 `--static-mcp`，兩種 harness 都從 sandbox 內呼叫了 host MCP server 的工具。一個 reviewer 以 `--no-token` 執行：檢查通過，執行繼續進行。執行留在 `/tmp/agentctl-output/` 的檔案送到了 Mac，其中包括 reviewer 的 `verdict.json`；一個二進位檔案逐 byte 相同地送達（比對過 sha256）。 |
| Template（`--template`） | 以 digest `FROM` sbx 自己的 Claude Code image 建出、用 `sbx template load` 載入的 Node template，通過了 `agentctl check`，也跑了 agent；本機名稱會帶 `--pull never` 交給 sbx，sbx 沒有的則失敗且不拉取。細節見第 2 節。 |

到目前為止跑過的 checklist 項目：A20、A28；A27（開啟 `claude.remoteControl` 時）、A29、A30、A31（github.com:22 有回應；example.com 解析不到，所以沒有測到）；A33（二進位內容；link 的處理沒有試）、A34、A35（Claude Code）；C23（沒有睡眠）；D8；以及先前的：A10 中關於 token 的那一半（透過 `agentctl check` 所做的比對；搜尋 private key 的部分還沒做）；以及由 `agentctl github-check` 跑的 C3、C5、C8（以更改設定的方式）、C9、C10、C11，和 D1、D3 到 D7。C21 的表現如已知缺口所述：agent token 可以 force-push 自己的 branch。D2 沒有測到 ruleset：GitHub 本身就拒絕刪除預設 branch。

## 2. 尚未驗證

GitHub 上的 token：

- Mac 睡眠時 proxy 的更新是否繼續運作（C23 的後半）：在 `agentctl github-check OWNER/REPO --long` 等待期間闔上螢幕。
- 以單一 token 執行現在這個版本的 C17：在 pull request 上留言。開啟 pull request 已經看過：agent-conductor 執行中的 lead 用這個 token 開了 pull request。上面那些 `github-check` 執行用的是 kit 當時的兩種 token。

GitHub ruleset（checklist D 節）：

- `main` ruleset 禁止刪除預設 branch 的規則是否有效：GitHub 在 ruleset 生效之前就自己拒絕了刪除（D2）。不更換預設 branch 就無法實際測試；D8 會確認這條規則存在。

網路：

- `--build-network`（C13）：使用它的執行中 registry 有回應，不使用時被拒絕。清單已在 kit 中；還沒有記錄過使用它的執行。

Harness：

- `sandbox/codex-config.example.toml` 中的設定。
- Ollama：sandbox 該用的位址是否為 `localhost:11434`（也可能是 `host.docker.internal:11434`），以及每個 sandbox 專用的規則是否只開那個 port。

Template（`--template`，檢查清單 A35）：2026 年 11 月在 Mac 上以 Docker Desktop 4.100.1 看到的，以及尚未執行的：

- `sbx create --help` 列出 `-t, --template` 與 `--pull`（always、missing 或 never；「default: never for saved local snapshots, missing for v3 kit compositions, otherwise always」）；`sbx template save --help` 說明以存下的 template 建立 sandbox 時要用 `--pull never`。`sbx template ls` 印出 `REPOSITORY TAG IMAGE ID FLAVOR CREATED`，本機 template 以完整名稱 `docker.io/library/NAME` 列出。
- Claude Code 的預設 image 是 `docker.io/sbx/claude`（「claude now ships as a kit」）；`sbx create` 解析 `:latest`，並在 `Kit:` 那一行寫出 digest。以那個 digest 執行 `docker pull` 成功；一個 `FROM` 它、以 root 安裝 `nodejs-24`、再切回 `USER 1000`（`agent`）的 Dockerfile 建置成功；`docker save` 與 `sbx template load` 把它載入為 `docker.io/library/agent-node:v2`。
- `agentctl check claude --template agent-node:v2`：每項檢查都是 `ok`（和不用 template 時一樣有兩個 `other ports` 警告）；啟動那一行寫著 `template=agent-node:v2`。用它執行 `agentctl run ... --prompt`：agent 回答 `v24.22.3`，sandbox 也被移除了。
- sbx 沒有的本機 template（`no-such-template:v1`，以及載入之前的 `agent-node:v2`）在 `sbx create` 失敗，訊息是「not cached locally and pull_policy=never」；沒有拉取任何東西。`docker.io/library/agent-node:v2`（有 `/`、沒有 digest）在建立 sandbox 之前就被拒絕。
- 在 clone 模式下，sbx 的啟動報告也寫著 `Workspace: <repository> (rw)`；下一行寫著 `source <repository> → /run/sandbox/source (ro)`，而 `doctor --inside` 確認 host 的 repository 是唯讀的。
- 從公開的基礎 image 建出的 image 中有 `~/.claude.json`（478 bytes，來自 image 本身），沒有 `~/.claude/.credentials.json`。改從 sandbox 存下的基礎 image，則帶有 sbx 建立 sandbox 時寫入的東西：`~/.claude/.credentials.json`（26 個字元的佔位 access token 與 refresh token）、含有 `machineID` 與 gateway 的 `Bearer proxy-managed` 佔位值的 `~/.claude.json`，以及 sbx 的 `CLAUDE.md` 與 `settings.json`。
- 不給路徑的 `sbx create --name agent-base claude` 回報 `Workspace: none · no workspace bind mount`。
- PATH 上的 `docker` 不是 Docker Desktop 附的那一份時，`docker pull` 失敗：找不到 `docker-credential-desktop`。

尚未執行：

- 以 digest 鎖定、來自 sbx 預設之外的 registry 的 image（`--template REGISTRY/NAME@sha256:...`）。
- Codex 用的 template。

`agentctl run --no-token` 已看過可以運作（第 1 節），但有些部分還沒看過：

- git 走 https 在沒有 credential 時回應 401（public repo 也一樣）：這是目前所知 GitHub 的行為，還沒有從 sandbox 裡看過。App 的 installation token 對 `/user` 預期會得到 403「Resource not accessible by integration」（憑記憶，未驗證）；這種回應檢查一樣會拒絕，因為它拒絕 401 以外的所有回應。
- 檢查是在 `sbx exec` 的 shell 中執行；sbx 對 agent 自己的行程（`sbx run`）是否用不同方式設定 placeholder，還沒驗證（A32）。`sbx secret ls` 的格式也還沒驗證；kit 讀取它，以便在有 `github` secret 對所有 sandbox 生效時拒絕 `--no-token`（A32）。
- sbx 能否從執行中的 sandbox 收回 secret，讓交回檔案的複製在沒有 token 的情況下進行，目前不知道；kit 沒有嘗試。

Mac：

- 對真正的遺留 sandbox 執行 `agentctl clean`。
- sbx 把共用的 skills store 放在哪裡，以及關閉它之後，canary 檔案是否進不了 sandbox（A13）。

## 3. 已知限制

- 網路探測無法分辨 origin 自己的 403 或 5xx 與 proxy 的拒絕。因自身原因回應 403 的主機看起來像被封鎖。
- GitHub 權限以 repo 為單位，不是以路徑為單位。能 push 的 token 可以 push 它被允許的任何 branch 中的任何檔案。
- agent token 只有一種 profile：每次執行都是 contents、pull requests 與 issues write（2026 年 11 月決定）。它取代了不能開啟 pull request 的 push token，以及不能 push 的 `read` token。在 GitHub 上實際執行的結果顯示，這樣的區分保護不了多少：`read` token 照樣開了 pull request，而擋住 merge 與 tag 更動的是 ruleset（`main-merge` 回應 HTTP 405），不是 token。會開啟 pull request 的 agent 需要 pull requests write。
- 因此這個 token 可以開啟 pull request、在上面留言、approve、關閉與編輯 pull request，以及 dismiss review，而且除非套用 `main-merge` ruleset 或同等的設定，否則可以透過 API merge pull request。套用之後，GitHub 拒絕了這樣的 merge（第 1 節）。`main-merge` 是選用的（`agentctl rulesets --main-merge`）：沒有它時，merge 仍可透過 `main` 保持可以 revert；只要預設 branch 不是正式環境、且其程式碼不在 sandbox 之外的 Mac 上執行，這樣就夠了（[suggestions/github-zh-TW.md](suggestions/github-zh-TW.md)）。即使要求了 code owner 的 review，它的核准仍可能被計入所需的核准數；請把它當成毫無價值。
- 雲端 agent session 在這些控制之外（[guideline](guideline-zh-TW.md) 第 8 節）。
- allowlist 不是網路的全部：sbx 自己的 Claude Code 與 Codex kit 會在它們的每個 sandbox 放行更多主機。在 `sbx policy log` 看到的有：platform.claude.com、claude.com、downloads.claude.ai、mcp-proxy.anthropic.com、sbx 的 MCP gateway，以及 sandbox 啟動時以明文 HTTP（port 80）連線的 deb.debian.org 與 dhi.io。Claude Code 的遙測主機（http-intake.logs.us5.datadoghq.com）被拒絕。`sbx policy log` 會列出每個 sandbox 連到了哪裡。
- 不帶 port 的主機規則會開放該主機的所有 TCP port：從 sandbox 內連 github.com:22 收到了 SSH banner（A31）。
- 開啟 `claude.remoteControl` 時，不只你想用的那個，而是每個 sandbox 都能開啟連到你 Claude 帳號的 Remote Control session。
- 每個允許的主機同時也是一條出路：github.com（帶著 agent 自己帶來的憑證）、claude.ai、chatgpt.com。探測看不到這一點。
- sbx 依連線所指名的主機名稱（TLS SNI 或 HTTP Host）比對網路規則。依它自己的文件，與允許的主機共用位址（例如同一個 CDN）的被拒主機，在某些情況下仍然連得到：proxy 不解密的連線、明文連線上的後續請求，以及沒有指名主機的連線。請把 allowlist 視為涵蓋同一組位址後面的所有主機。
- agent push 的 branch 會執行任何既有的 `on: push` workflow，並帶著 repo 的 secret 和 `GITHUB_TOKEN`。請把 secret 放在僅限預設 branch 的 environment 中，絕不要放成 push workflow 可以取用的 repo secret。
- 建議的 ruleset 只保護預設 branch 和 tag。agent 可以對其他 branch 做 force-push 或刪除，包括別人的 pull request branch。[suggestions/github-zh-TW.md](suggestions/github-zh-TW.md) 描述了一個針對這點的 ruleset；kit 不提供它。
- Claude Code 的 deny rule 只是方便用的功能，不是控制。它們很容易繞過，而且 agent 可以在 VM 內改寫設定檔。不要把它們算成一層。它們不適用於 Codex 或 Ollama。
- 整個 repo 目錄對 sandbox 都是可見的。不要在裡面放 secret。
- sandbox 的 clone 會取得 host repo 的 remote，本地路徑的除外（Docker 的文件）。SSH 的 origin 也會被複製，但在 sandbox 內無法使用，因為裡面沒有 key，也沒有轉送的 agent（已看到：worker 必須改用 https fetch）。agent 以 https fetch 與 push。
- agent 送到允許主機的資料就離開了 Mac：模型供應商看得到 agent 看到的東西。
- kit 保護一台 Mac 免於 agent 的傷害。它不保護 repo 免於一個審查草率的人。
- 每次執行都要付出一台新 VM 的成本：`sbx create` 需要 6 到 8 秒，kit 再加上約 3 秒。

## 4. 預定

- 把 allowlist 規則收窄到 port 443。需要再執行一次 `AGENT_RESET_POLICY=1 agentctl setup`。
- token helper 的錯誤訊息要清楚：404 時說「the App is not installed on OWNER/REPO」，401 時說「the App id or key is wrong」，而不是印出 traceback。`agentctl run` 在建立 sandbox 之前先在 host 上要一個 token，並對 `sbx secret set` 加上 `--show-error`。
- 給建在 kit 之上的工具：把建立並準備 sandbox 獨立成一個步驟，與在裡面執行分開，讓下一個 sandbox 可以提前準備好。已完成並已看過（第 1 節）：完全不帶 GitHub token 的執行（`--no-token`）、執行結束時把檔案交回 host（`/tmp/agentctl-output/`），以及把 host 的 MCP server 接到執行上（`--mcp`）。
- 延後：每個 GitHub 帳號各用一個 App，依 repo 的 owner 選擇（`~/.config/agent-app/OWNER/`）。目前一個安裝在多個帳號上的 public App 已經夠用。

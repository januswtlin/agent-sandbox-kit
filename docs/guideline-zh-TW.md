# Guideline

*English: [guideline.md](guideline.md)。兩份內容不一致時以英文版為準。*

這份文件說明這個 kit 為什麼這樣設計：目標、信任區、每項控制能擋什麼與擋不住什麼。它沒有設定步驟；那些在 [setup-zh-TW.md](setup-zh-TW.md)。要測試這些控制，請用 [checklist-zh-TW.md](checklist-zh-TW.md)。

## 1. 目標

1. agent 碰不到你的私人資料：檔案、瀏覽器 session、郵件、金鑰、其他 repo。
2. agent 不能造成無法挽回的損害：刪除或改寫無法還原的東西、更改守護 repo 的機制，或 merge 或 release 它自己的工作。

第三件事不是目標：讓 agent 變好。kit 限制的是一次糟糕的執行能做什麼，它不會讓一次執行變得更好。

## 2. 原則

**能力邊界，而非 agent 的自律。** agent 可能出錯、困惑，或被它讀到的文字劫持。prompt 裡的規則在被打破之前都有效。所以 kit 限制 agent 能做的事（它看得到哪些檔案、連得到哪些 host、它的 token 允許哪些 GitHub 操作），並把對 agent 的指示當成額外的輔助。

**機械式檢查。** 每項控制都應該是你能試著去突破、並看到它被拒絕的東西。[checklist-zh-TW.md](checklist-zh-TW.md) 就是這個測試。沒有人測試過的控制，視為不存在。

**全新且用完即丟。** 每次執行都啟動新的 sandbox，並在事後移除。一次執行留下的任何東西都不會影響下一次。

**最小權限，由 agent 之外設定。** token 的權限、網路允許清單和 deny rule 檔案都放在已安裝的 kit 與 host 上。agent 所處理的 repo 中沒有任何東西能放寬它們。kit 依 commit SHA、以唯讀方式安裝，並用隔離的 Python 執行，所以 branch 無法改變 Mac 上實際執行的程式。

**說明哪些沒有涵蓋。** 第 8 節和第 9 節列出尚未驗證的項目，以及 kit 做不到的事。

## 3. 信任區

| Zone | What is in it | How far it is trusted |
|---|---|---|
| 1. The Mac | 你的檔案、瀏覽器、郵件、金鑰、agent App 的私鑰、kit 的程式碼 | 受信任。agent 不在這裡執行。 |
| 2. The sandbox | 每次執行一個 Docker Sandboxes microVM，內含單一 repo 的私有 clone | 不受信任。假設在這裡執行的任何東西都是有敵意或有錯的。 |
| 3. GitHub | repo、它的 ruleset、App 的 installation | 在強制執行上受信任。它是最後一道防線：落在那裡的東西，就是別人看到的東西。 |
| 4. Production | repo 的 deploy 或 release 所碰到的一切 | 不在 kit 的範圍內。kit 的工作是防止 agent 自行到達那裡。 |

各區之間的交界，就是這些控制所守護的地方：

- Mac 到 sandbox：repo，以唯讀方式掛載並在 VM 內 clone。token，由 host 上的 proxy 提供。除此之外沒有別的。
- Sandbox 到 Mac：沒有任何東西。agent 在私有 clone 上工作，所以它無法更改 Mac 上的任何檔案，包括 `.git/hooks`。
- Sandbox 到網路：只有允許清單。
- Sandbox 到 GitHub：`git push` 和 GitHub API，使用一個有效期一小時、只限單一 repo 的 token。
- GitHub 到 production：不是 kit 管的事，但 ruleset 能防止 agent 透過 merge 或打 tag 到達那裡。

## 4. 每項控制能擋什麼

| Control | Stops | Does not stop |
|---|---|---|
| 每次執行一個 microVM（Docker Sandboxes） | 讀取 Mac 的檔案；一次執行影響下一次 | 給 agent 的 repo 內的任何東西。VM 或 `sbx` 中的 bug。 |
| Clone 模式，repo 以唯讀掛載 | 更改 Mac 上的檔案，包括 `.git/hooks` | 讀取 repo 目錄中的所有東西，包括被 ignore 的檔案。這就是為什麼當目錄中有看起來像 secret 的未追蹤檔案時，`agentctl run` 會拒絕啟動。 |
| 全部封鎖的網路 preset 加上允許清單 | 把資料送往、或從你沒有列出的 host 取得程式碼 | 送往你有列出的 host 的資料：GitHub、模型供應商。agent 送到那裡的任何東西都離開了 Mac。 |
| 每次啟動時的網路探測，經過 proxy 與繞過 proxy 各一次（`curl --noproxy`，以名稱和以 IP 位址） | 比你以為的更開放的 sandbox（缺少 preset、全機規則、離開 VM 的直接通路）：任何繞過 proxy 的回應都會讓這次執行停止 | origin 自己的 403 或 5xx，它看起來和 proxy 的拒絕一樣。經由允許的 host 送出的資料。 |
| 執行前檢查 origin 與 git config | origin 不是單純的 GitHub URL、URL 內含認證資訊，或 repo 的 git config 中有 `http.*extraheader`；上述每一種都會透過掛載的 `.git/` 把你的認證資訊交給 agent | 存放在 repo 其他地方的認證資訊。 |
| host 上的 git 在關閉 `core.fsmonitor`、untracked cache 和 hook 的情況下執行；repo 名稱以資料的形式傳給 token helper | repo 自己的設定在 Mac 上啟動程式 | |
| 回報殘留 | 被終止的執行或重新啟動的 Mac 會留下一筆記錄；該 repo 的下一次執行會列出舊的 sandbox（它仍持有一個其 helper 可以產生 token 的 secret），由 `agentctl clean` 移除 | 在你執行 `agentctl clean` 之前的殘留。沒有任何東西會自動移除它，因為只有你知道是否還有執行正在進行 |
| VM 內沒有認證資訊；由 proxy 注入 token | 竊取長期有效的認證資訊；使用 SSH 金鑰或你自己的登入 | token 在它那一小時內、在其權限範圍內被濫用。 |
| 關閉 SSH agent 轉送、關閉共用 skill | 透過 host 使用你的金鑰；從其他情境拾取 skill | |
| 一小時的 token、單一 repo、兩種 profile | 碰到其他 repo；從 `--read-only` 執行 push；從 `write` 執行開啟或 merge pull request | 以路徑為單位的限制（GitHub 沒有）。除非套用 `main-merge` ruleset，否則無法擋住透過 API merge。 |
| Ruleset | 直接 push 到預設 branch、force-push、刪除 branch、tag 手法、由 push token merge | 沒有被任何 ruleset 涵蓋的 branch 上的任何事；人核准的不良變更。 |
| Claude Code deny rule | 常見寫法下的少數指令所造成的無心之失 | 不是控制，也不是一層防線：`git push origin +main`、`--force-with-lease` 和 `gh api -X DELETE` 可以繞過它們，而且 agent 可以在 VM 內改寫設定檔。不適用於 Codex。 |
| Mac 衛生 | sandbox 周圍的路徑：同步、Full Disk Access、安裝在 host 上的 agent | 你沒有做的任何事。大部分是你要遵守的規則，而不是控制。 |

## 5. 身分與 token

**為什麼每位開發者一個 GitHub App。** 其他選擇是你自己的個人 token，或第二個 GitHub 使用者。個人 token 帶著你能做的一切，包括管理員權限，而且不會很快過期。第二個使用者要佔一個席位，還要一個長期有效的 token。App 只有你給它的權限，不論你自己的角色是什麼。它的 installation token 一小時後過期，用它們做的 commit 和留言會顯示是哪位開發者的 agent 做的。每位開發者有自己的 App（例如 `alice-agent`），所以一位開發者的 agent 絕不會持有另一位的存取權，而且私鑰只放在該開發者的 Mac 上。

**東西放在哪裡。** App 的 id 和私鑰在 host 上的 `~/.config/agent-app/`（`app-id`，以及權限模式為 600 的 `key.pem`），在所有 repo 之外。金鑰絕不進入 sandbox。對於每個 repo 和 profile，`agentctl run` 會在 `~/.local/state/agent-sandbox-kit/helpers/` 寫入一個小 helper，依 owner 和名稱分別存放；記錄也以同樣方式存放。repo 名稱以資料的形式傳給 helper，絕不是腳本文字。host 上的 `sbx` proxy 在 sandbox 需要 GitHub token 時執行 helper，並在送出時把 placeholder 換成真正的 token。sandbox 自始至終只持有 placeholder。

**兩種 profile。** 每個 token 只限一個 repo，並且是 App 權限的子集。token 快取以 repo、App 和確切的權限組合為鍵，所以 `read` token 絕不會被當成 `write` token 交出去。

| Profile | Permissions | The agent can | The agent cannot |
|---|---|---|---|
| `write`（預設） | contents write、pull requests read、issues write | push branch；對 issue 留言與加 label；讀取 pull request | 開啟、review 或 merge pull request |
| `read`（`--read-only`） | contents read、pull requests write、issues write | 讀取 repo；review pull request；對 issue 留言與加 label | push |

這些是刻意寫成已安裝 kit 中的常數。repo 無法要求更多。

`read` profile 持有 pull requests write，這也是開啟 pull request 所需要的。GitHub 是否讓這樣的 token 開啟 pull request 尚未驗證；請假設它可以。它無法透過 API merge，因為 merge 需要 contents write。

依 GitHub 目前的規則，`write` token 仍可透過 API merge pull request，即使它只持有 pull requests read。原因是 merge 會更新預設 branch，而 contents write 允許 push。`main-merge` ruleset（[suggestions/github-zh-TW.md](suggestions/github-zh-TW.md)）封住了這一點。沒有它的話，請把「不能 merge」視為未經證實。

## 6. Mac 衛生

`agentctl doctor` 檢查能檢查的部分。其餘是你要遵守的規則。

| Rule | Why |
|---|---|
| 讓 repo 放在同步資料夾之外（不要放在 `~/Documents`、`~/Desktop`、iCloud Drive、`~/Library/CloudStorage`）；使用 `~/dev`。 | 在同步資料夾中誤刪的東西會擴散到每一台裝置。`agentctl run` 會拒絕這些位置。 |
| repo 中不放任何機密：沒有 `.env`、金鑰或認證資訊，被 ignore 的檔案也包括在內。把它們放在外面，例如 `~/.config/`。 | Clone 模式會讓 sandbox 看到整個目錄。 |
| 不要把 Full Disk Access 給你用來啟動 agent 的終端機或編輯器。 | 從它們啟動的任何東西都會繼承它，包括 host 端的 agent。 |
| 不要直接在 Mac 上執行 agent CLI。當 `claude` 或 `codex` 裝在 host 上時，`doctor` 會發出警告。 | host 端的 agent 擁有你整個帳號的存取範圍。sandbox 正是這個 kit 的重點。 |
| 不要為 agent 桌面 app 開啟 computer use、螢幕錄製或輔助使用，也不要在你日常使用的瀏覽器中安裝 agent 擴充功能。不要把個人郵件、雲端硬碟或 iCloud 連接為 agent connector。 | 這些路徑會繞過 VM，直接碰到私人資料。沒有任何工具能強制執行這一點；只有靠不開啟它們才成立。 |
| 保有備份（Time Machine 或同等的方式）。 | 這是對其他控制漏掉的任何損害的最後防線。 |
| 選用：為開發使用另一個獨立的標準 macOS 帳號。 | 這樣檔案權限就能讓私人資料碰不到。代價是要切換帳號。 |

## 7. 威脅與控制

| # | Threat | Controls | Residual risk |
|---|---|---|---|
| 1 | agent 讀取你在 Mac 上的檔案（文件、金鑰、瀏覽器資料） | MicroVM；除了唯讀的 repo 之外沒有 host 掛載；`doctor --inside` 檢查沒有任何私人的 host 資料夾可見 | VM 逃逸；你放進 repo 的檔案 |
| 2 | repo 中有 secret，而 agent 讀到它 | Clone 模式會顯示整個目錄；當存在看起來像 secret 的未追蹤檔案時，`agentctl run` 拒絕啟動 | 已追蹤檔案中的 secret；名稱不尋常的 secret |
| 3 | agent 更改 Mac 上的檔案、植入 git hook 或更改 kit | 唯讀的 repo、私有 clone、kit 以唯讀方式安裝並用隔離的 Python 執行 | 你從 repo 複製到 Mac 並執行的任何東西 |
| 4 | agent 把資料送到你沒有允許的 host | 全部封鎖的 preset、基本允許清單、每次啟動的探測 | 送往允許清單上的 GitHub 或模型供應商的資料 |
| 5 | sandbox 比你以為的更開放，或有繞過 proxy 的直接通路 | 每次啟動時從內部探測，經過 proxy 與繞過 proxy 各一次；`agentctl check` | 探測無法分辨 origin 自己的 403 或 5xx 與 proxy 的拒絕 |
| 6 | agent 竊取長期有效的認證資訊 | VM 內沒有；金鑰留在 host；關閉 SSH agent 轉送 | 你放進 repo 的認證資訊 |
| 7 | agent 濫用它的 GitHub token | 一個 repo、一小時、兩種 profile；App 沒有 Workflows、Administration 或 Secrets | 單一 repo 內被允許的任何事，例如 push 一個不良的 branch |
| 8 | agent push 到預設 branch 或改寫它 | `main` ruleset | 若已套用則沒有。沒有它的話，什麼都擋不住 |
| 9 | agent 自己 merge pull request | `write` token 沒有 pull request write；`main-merge` ruleset | 除非套用 `main-merge`，否則 `write` token 可以透過 API merge |
| 10 | agent 刪除 branch 或移動 tag | 針對 tag 的 `tags` ruleset | 建議的 ruleset 只涵蓋預設 branch 和 tag：agent 可以對任何其他 branch 做 force-push 或刪除，包括別人的 pull request branch |
| 11 | agent 更改守護它的東西（workflow、設定、指示檔） | App 沒有 Workflows 或 Administration 權限 | 指示檔可以在人核准的 pull request 中被更改。Claude Code 的 deny rule 不算控制 |
| 12 | agent 讀到的文字（issue、網頁、相依套件）告訴它該做什麼 | 上述的能力限制；[suggestions/agents-md-zh-TW.md](suggestions/agents-md-zh-TW.md) 中的規則 | 沒有任何控制能偵測被注入的指示。這些限制只能限定它能做什麼 |
| 13 | agent 的執行在沒人看著的情況下持續進行 | 無人值守的執行會記錄到 host；sandbox 在結束時移除；token 一小時後過期 | 在那一小時內，token 允許的任何事 |
| 14 | host 端的 agent 或桌面 app 直接碰到 Mac | 衛生規則；`doctor` 對安裝在 host 上的 `claude` 和 `codex` 發出警告 | 只靠你的自律 |
| 15 | 雲端 agent session 使用你的個人 GitHub 帳號 | 這個 kit 中沒有 | 見第 8 節 |
| 16 | push 上去的 branch 帶著 repo 的 secret 和 `GITHUB_TOKEN` 執行既有的 `on: push` workflow | kit 中沒有：token 無法編輯 workflow，但可以 push 一個會觸發它們的 branch | 把 secret 放在僅限預設 branch 的 environment 中，絕不要放成 push workflow 可以取用的 repo secret |
| 17 | 每個允許的 host 都是一條出路：github.com（帶著 agent 自己帶的認證資訊）、claude.ai、chatgpt.com | 簡短的允許清單 | 探測看不到這一點。任何到達允許 host 的東西都離開了 Mac |
| 18 | 執行途中被終止或 Mac 重新啟動 | 在建立 sandbox 之前先寫入一筆記錄；該 repo 的下一次執行會回報殘留，由 `agentctl clean` 移除 | 殘留會存在到你清除為止 |

## 8. 雲端 session 是例外

網頁版的 Claude Code 和 Codex cloud 在供應商的伺服器上執行。它們以你連接給它們的個人 GitHub 帳號行動，不是以你的 agent App，所以 sandbox、token profile 和網路允許清單都不適用。它們的存取範圍就是該帳號能做的一切，而那常常是你的管理員權限。

如果你使用它們：

- 把它們連接到你選定的 repo，不要連接全部。
- 如果可以避免，不要連接有管理員權限的帳號；ruleset 會擋住對預設 branch 的 push，但管理員可以繞過某些規則。
- 保持 ruleset 開啟。它們是仍然適用的唯一控制。
- 把它們 push 的東西當成任何其他不受信任的變更。

checklist 有一節是談這個的。

## 9. 尚未驗證

到目前為止，只有 `agentctl setup` 在真正的 Docker Sandboxes 上執行過（Mac 上的 sbx v0.54.1，2026 年 11 月）：重設、deny-all preset、allowlist 與重新執行，都如 [setup-zh-TW.md](setup-zh-TW.md) 第 6 節所述。其他東西都還沒在真正的 Docker Sandboxes、GitHub 或 Mac 上執行過。特別是：

- `sbx` 指令與選項（`create --clone`、`secret set --command --refresh`、`exec`、`cp`、`rm`）依據 2026 年 11 月閱讀的文件撰寫。名稱和行為可能不同。`policy init deny-all`、`policy reset --force` 與全域的 `--no-input` 旗標已對照 sbx v0.54.1 的說明確認。
- token helper 是否由 proxy 執行、placeholder 是否在送出時被換掉，以及真正的 token 是否從未出現在 VM 內。
- 全部封鎖的 preset 是否擋住檢查所預期的東西，以及每個 sandbox 的 Ollama 規則（`agentctl run ollama`）是否只為該 sandbox 開啟 host 的 Ollama port。
- host 的 Ollama 是否能從 VM 連到，以及 `sandbox/codex-config.example.toml` 中的 Codex 設定是否為最新。
- 真實 repo 上的 ruleset，包括 `main-merge` 是否擋住由 push token 發出的 merge、管理員 bypass 是否有效，以及 `tags` ruleset 是否能抓到名稱像 branch 的 tag。
- GitHub 是否沒有讓 `read` token（pull requests write）有任何 merge 的方法。
- doctor 在真實 Mac 上的 macOS 檢查（Full Disk Access、Time Machine）。

請執行 [checklist-zh-TW.md](checklist-zh-TW.md) 並記錄結果。失敗的項目是 kit 或你的設定中的缺陷；在它通過之前，不要依賴該控制。

## 10. 已知限制

- 網路探測無法分辨 origin 自己的 403 或 5xx 與 proxy 的拒絕。因自身原因回應 403 的 host 看起來像被封鎖。
- GitHub 權限以 repo 為單位，不是以路徑為單位。能 push 的 token 可以 push 它被允許的任何 branch 中的任何檔案。
- 除非套用 `main-merge` ruleset 或同等的東西，否則 push token 可以透過 API merge pull request。
- 雲端 agent session 在這些控制之外（第 8 節）。
- 每個允許的 host 同時也是一條出路：github.com（帶著 agent 自己帶的認證資訊）、claude.ai、chatgpt.com。探測看不到這一點。
- sbx 依連線所指名的主機名稱（TLS SNI 或 HTTP Host）比對網路規則。依它自己的文件，與允許的主機共用位址（例如同一個 CDN）的被拒主機，在某些情況下仍然連得到：proxy 不解密的連線、明文連線上的後續請求，以及沒有指名主機的連線。請把 allowlist 視為涵蓋同一組位址後面的所有主機。
- agent push 的 branch 會執行任何既有的 `on: push` workflow，並帶著 repo 的 secret 和 `GITHUB_TOKEN`。請把 secret 放在僅限預設 branch 的 environment 中，絕不要放成 push workflow 可以取用的 repo secret。
- 建議的 ruleset 只保護預設 branch 和 tag。agent 可以對其他 branch 做 force-push 或刪除，包括別人的 pull request branch。[suggestions/github-zh-TW.md](suggestions/github-zh-TW.md) 描述了一個針對這點的 ruleset；kit 不提供它。
- Claude Code 的 deny rule 只是方便用的功能，不是控制。它們很容易繞過，而且 agent 可以在 VM 內改寫設定檔。不要把它們算成一層。它們不適用於 Codex 或 Ollama。
- 整個 repo 目錄對 sandbox 都是可見的。不要在裡面放 secret。
- agent 送到允許 host 的資料就離開了 Mac：模型供應商看得到 agent 看到的東西。
- kit 保護一台 Mac 免於 agent 的傷害。它不保護 repo 免於一個審查草率的人。

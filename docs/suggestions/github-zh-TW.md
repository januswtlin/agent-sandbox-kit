# 建議的 GitHub 設定

*English: [github.md](github.md)。兩份內容不一致時以英文版為準。*

kit 的 token 和 repo 的 ruleset 是由 GitHub 本身強制執行的，所以它們比任何寫在 prompt 裡的東西都重要。這一頁涵蓋 agent App 的權限、如何安裝它、三個 ruleset，以及幾項 repo 設定。這些都還沒有在真正的 GitHub 上執行過。

## agent App

每位開發者為自己的 agent 建立一個專屬的 GitHub App，例如 `alice-agent`。為什麼用 App 而不用個人 token，請見 [guideline-zh-TW.md](guideline-zh-TW.md)。它的 id 與私鑰留在 Mac 上的 `~/.config/agent-app/`。步驟在 [setup-zh-TW.md](setup-zh-TW.md)。

只授予這個 App 以下的 repository 權限，其他都不要：

| Permission | Level | Why |
|---|---|---|
| Contents | Read and write | 讀取程式碼；push branch。 |
| Pull requests | Read and write | 開啟 pull request 並在上面留言。 |
| Issues | Read and write | 留言與加 label。 |
| Metadata | Read | GitHub 要求。 |

每次執行的 token 只要求這些：contents write、pull requests write、issues write（附帶 metadata read）。每次執行都是同一組；為什麼沒有更窄的一組，請見 [setup-zh-TW.md](setup-zh-TW.md) 第 5 節。token 只限單一 repo，有效一小時。

不要授予：

| Permission | Why not |
|---|---|
| Workflows | 讓 push 上去的變更可以編輯 `.github/workflows/`，而 workflow 是帶著 repo 的 secret 和權限執行的。 |
| Administration | 讓 token 可以更改 ruleset、協作者和設定，包括這一頁上的控制。 |
| Secrets（以及 Actions secrets 或 variables） | 讓 token 可以讀取或替換 secret。 |
| Commit statuses（以及 Checks） | 讓 agent 把自己的工作標記為通過。 |

webhook 保持關閉，callback URL 留空。把 App 設為私有（"Only on this account"），這樣其他人就無法安裝它。

## 只安裝在個別 repo

安裝 App 時，選擇 "Only select repositories"，並逐一挑選你要讓 agent 工作的 repo。絕不要選 "All repositories"。App 沒有安裝的 repo，就是 `agentctl run` 拿不到 token 的 repo，這是安全的預設。需要時再加上 repo。

## 三個 ruleset

`agentctl rulesets [OWNER/REPO]` 依照 `github/rulesets/*.json`，在一個 repo 上建立或更新 `main` 與 `tags`；加上 `--main-merge` 時也包括 `main-merge`。由 repo 管理員（人，不是 agent）執行。它需要以該管理員身分登入的 `gh` CLI。私有 repo 需要付費的 GitHub 方案（Team 或以上）才能使用 ruleset。

| Ruleset | Applies to | What it does |
|---|---|---|
| `main` | 預設 branch | 變更只能經由 pull request；不可刪除；不可 force-push。沒有人可以繞過，管理員也一樣。所需的核准數設為 0，讓你可以 merge 自己的 pull request；如果你的團隊有做 review，請調高這個數字。 |
| `main-merge`（選用） | 預設 branch | 只有 repo 管理員可以更新它。agent token 無法透過 API merge pull request，因為 merge 就是更新該 branch。 |
| `tags` | 所有 tag | 只有管理員可以建立、移動或刪除 tag。它也能防止名稱像 branch 的 tag（例如 `origin/main`）被當成那個 branch。 |

要不要套用 `main-merge`，取決於預設 branch 是什麼。沒有它，agent token 可以 merge，而 `main` 仍會把每一次 merge 留在歷史裡，所以錯誤的 merge 可以 revert。只要預設 branch 不是正式環境，這樣就夠了：推送到它不會觸發正式環境的部署（正式環境的 secret 放在需要人核准的 environment 裡），而且它的程式碼不在 sandbox 之外的 Mac 上執行。其中任何一點不成立，或你希望每一次 merge 都由人來做時，就套用 `main-merge`。

`main-merge` 的後果：不論誰開 pull request，只有管理員能 merge。如果在你的團隊中是非管理員在 merge，請在套用前修改該 ruleset 的 bypass 清單，並接受之後擁有相同角色的 token 也能 merge。`agentctl rulesets` 不會動已經存在的 `main-merge`；要停止使用它，請在 repo 的設定（Rules、Rulesets）中停用或刪除它。

核准：持有 pull requests write 的 agent 可以 approve pull request，而且它的核准可能會被計入所需的核准數。要求 code owner 的 review 並不會改變這一點：它只是額外要求其中一個核准必須來自 code owner。在要求兩個核准並要求 code owner review 時，agent 的核准加上一位 code owner 的核准就足夠了。所以請把 agent 的核准當成毫無價值：如果你要 N 個人核准，就要求 N + 1 個核准；或者要求 code owner 的 review，並在 `CODEOWNERS` 中只列出人，這樣可以確保至少有一個人，再把 agent 的核准考慮進去來設定核准數。pull requests write 也讓 agent 可以關閉或重新開啟任何 pull request、編輯它的標題與內文，以及 dismiss review（GitHub 的 API 對 dismiss review 要求的是 pull requests write）。

## Repo 設定

- merge 後自動刪除 head branch。這能避免舊的 agent branch 堆積。
- 要用 squash、merge commit 還是 rebase，由你選擇。`main` ruleset 三種都允許。
- 讓 Actions 的預設 workflow token 保持唯讀（Settings、Actions、General）。agent 無法改變這項設定，但應該由人事先設好。
- 如果你的方案提供，請開啟 secret scanning 和 push protection。當 [agents-md-zh-TW.md](agents-md-zh-TW.md) 中的規則 4 失效時，它們是第二次機會。

## 給其他 branch 的 ruleset（kit 不提供）

kit 不提供這一個。如果 agent 與人的 branch 並存於同一個 repo，請加一個 branch ruleset，涵蓋所有 branch，但排除你的 agent 使用的前綴，例如 `agent/**`。包含 `~ALL`，排除 `agent/**`，加上 `deletion` 和 `non_fast_forward` 規則，並讓管理員成為唯一的 bypass。這樣 agent token 就無法刪除或改寫人的 branch，而 agent 的 branch 仍可自由改寫。告訴 agent 只能 push 到 `agent/...` branch（[agents-md-zh-TW.md](agents-md-zh-TW.md)）。未經測試。

## ruleset 做不到的事

- kit 附的 ruleset 只保護預設 branch 和 tag。agent 可以對任何其他 branch 做 force-push 或刪除，包括別人的 pull request branch。
- agent push 的 branch 會執行任何既有的 `on: push` workflow，並帶著 repo 的 secret 和 `GITHUB_TOKEN`。請把 secret 放在僅限預設 branch 的 environment 中，絕不要放成 push workflow 可以取用的 repo secret。
- ruleset 以 repo 為單位，不是以路徑為單位。能 push 的 token 可以 push 到任何沒有被 ruleset 涵蓋的 branch，也可以刪除或覆寫這樣的 branch。kit 不會為每一種 branch 樣式加上 ruleset；如果除了預設 branch 之外你還有長期存在的 branch，請自己加一個。
- ruleset 不會讀取變更內容。agent push 的 pull request 可以包含任何東西，只要人沒有審查到。
- 對於以你的個人帳號（也就是管理員）行動的雲端 agent session，ruleset 並不適用。請見 [guideline-zh-TW.md](guideline-zh-TW.md)。
- 對於身為管理員又選擇這麼做的人，繞過 ruleset 不費任何代價。它們擋的是失誤和被入侵的 token，不是你。
- 它們尚未驗證。套用之後，請執行 [checklist-zh-TW.md](checklist-zh-TW.md) 的 D 節。

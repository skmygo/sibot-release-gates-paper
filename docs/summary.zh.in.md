# 論文逐節重點與依據

這份由 `docs/summary.zh.in.md` 產生（`python3 experiments/report.py`），數字和論文用同一份原始結果。

## 一句話

這套系統的核心規則，第 1 條（沒驗收不算完成、不上線）在目前版本站得住；第 2 條（不上線兩次）和第 3 條（合併後一定上線或告訴使用者）還有 {{Holes}} 個洞，
而當時全部的測試都是通過的。測試最會擋「把已經想到的條件改鬆」；模擬會找到「沒人想到的情況」，但只看得到判斷式看得到的東西；
Lean 用原本固定的小抽樣沒有多抓到東西；事後讓它看模擬判過的同一批執行，多抓到 {{HistLeanAddedOnly}} 個測試和模擬都漏掉的歷史錯誤（D29）。
但抓到它的那條規則（一張工單同時只能有一個開著的工作）不用 Lean 也能檢查，在模擬裡加幾行就看得到同樣的執行。Lean 真正有用的，是逼我們把這條規則和上線的前提一條條寫出來。

## 1 前言

- 問題：會改自己的 agent，改的時候也可能把「要先驗收」這種規則改鬆，而改動正好是從那道門走過去的。
- 做法：三條規則先寫成從外面看得到的條件，再用三種方法去查：專案自己的測試、列舉加模擬、Lean。
- 要不要用 Lean 事先寫好判準，結果出來前就 commit。

## 2 系統

- 對象是一套每天在用的個人助理，{{SysCommits}} 個 commit、{{SysTests}} 個測試。依據：`results/size.json`。

## 3 方法

- 第 1 條：轉移表 {{TabCells}} 格、回報組合 {{GateCases}} 種、整個程式跑 {{ProgCases}} 種。表是呼叫程式匯出的，沒有手抄。依據：`experiments/rule1.py`、`experiments/export_table.py`。
- 第 2、3 條：驅動真的伺服器程式和真的上線程序，只有時鐘、GitHub、正式站、工作機的主迴圈是假的。單一故障 {{SimSingle}} 次、隨機 {{SimRandom}} 次。依據：`docs/simulation.md`（沒有模擬到的也列在那裡）。
- 歷史錯誤：先列出範圍內全部 {{HistUniverse}} 個 commit，收 {{HistDefects}} 個錯誤（{{HistCommits}} 個 commit），排除 {{HistExcluded}} 個，每個都有理由。依據：`data/history.json`。
- 改鬆：{{MutSites}} 個可以改鬆的地方，用固定種子抽 {{MutSample}} 個，名單在跑之前就 commit。依據：`experiments/mutants.py`、`data/mutants.json`。

## 4 歷史錯誤：{{HistDefects}} 個

| 方法 | 抓到 |
|---|---|
| 當時的測試 | {{HistTests}} |
| 列舉加模擬 | {{HistEither}}（列舉 {{HistEnum}}、模擬 {{HistSim}}） |
| Lean，原本固定的抽樣（每版 {{ConfTraces}} 次執行） | {{HistLean}} |
| Lean，事後追加：看模擬判過的同一批執行 | {{HistLeanAdded}}（其中 {{HistLeanAddedOnly}} 個是測試和模擬都沒抓到的） |

- 測試是 {{HistTests}} 個，這是選樣造成的：測試當下就抓到的錯誤不會被 commit，也就不會出現在名單裡。論文有寫明，不拿來說測試沒用。
- 使用者事先列出的五個，列舉加模擬只抓到 {{HistGivenCaught}} 個（同一則訊息收兩次）。
- 沒抓到的 {{HistMissed}} 個，原因是：沒有模擬到那個零件 {{HistMissOutside}} 個；情境清單裡沒有那種情況 {{HistMissScenario}} 個；模擬其實跑到了、但判斷式沒說話 {{HistMissJudge}} 個；
  純粹沒抽中 {{HistMissNotHit}} 個；那一版還沒有可以跑的程式 {{HistMissNoProgram}} 個。
- 依據：`results/attribution.json`（每個「抓到」都存了一次具體的執行，修正前違反、修正後不違反）、`results/own_tests.json`、`data/attribution.json`（每個沒抓到的理由）。

## 5 故意改鬆：{{MutSample}} 個

| 方法 | 擋下 |
|---|---|
| 現有測試 | {{MutTests}} |
| 列舉加模擬 | {{MutSim}} |
| 兩邊都擋 | {{MutBoth}} |
| 只有測試擋 | {{MutOnlyTests}} |
| 只有列舉加模擬擋 | {{MutOnlySim}} |
| 兩邊都沒擋 | {{MutNeither}} |
| Lean | {{MutLean}}（只有它擋的：{{MutLeanOnly}}） |

- 兩邊都沒擋的 {{MutNeither}} 個，事後也讓 Lean 看了模擬判過的同一批執行，共 {{MutAddedRuns}} 次：模型拒絕其中 {{MutAddedRefused}} 個版本的執行。

- 這一組對測試是公平的，測試贏。兩邊都沒擋的逐一讀過，大多本來就不會影響規則；有 {{MutUnsim}} 個碰到模擬沒有涵蓋的部分，不能說沒影響。依據：`results/mutants/`、`data/survivors.json`。

## 6 目前版本

- 第 1 條：{{ProgCases}} 種全部守住。存檔那一層單獨看有 {{GateBad}} 種自相矛盾的回報會放過，由上一層擋住。
- 只查不改的工單：轉移表上走得到上線，程式走不到；{{AskShapes}} 種組合裡 {{AskReached}} 種走到。
- 第 2、3 條：{{Holes}} 個洞，每個都有固定的重現步驟，都還沒修。依據：`docs/holes.md`、`results/holes.json`。

## 7 Lean

- 做了，因為判準的第三條成立：規模放大後 {{SatNew}} 的狀態是新的，超過 5%。但同規模換種子也有 {{SatFresh}} 是新的，所以這條判準訂得不好，論文照寫。依據：`criteria/lean-criterion.md`、`results/saturation.json`。
- 證了不限機器數與斷線次數的性質：不會合併兩次、一張工單不會同時有兩個在做、回報只收一次、不會被丟下、四個前提成立時同一版不會上線兩次。沒有 `sorry`，也沒有自訂公理。依據：`lean/`、`lake build`。
- 證的是模型，不是 Python 程式。目前版本 {{ConfTraces}} 次固定抽樣加上模擬判過的 {{SameTraces}} 次執行，模型全部接受，只表示這些執行沒有超出模型。
- 歷史錯誤怎麼算 Lean 抓到：轉移表讓 Lean 檔編譯失敗，或模型拒絕某次執行，**而且是這個錯誤造成的**：修正前有這種拒絕，修正後沒有。
  舊版本身上帶著後來才修的所有錯誤，所以只看「有沒有被拒絕」會多算：固定抽樣裡，{{HistDefects}} 個錯誤有 {{OldFlagged}} 個的修正前版本被拒絕，只有 {{HistLean}} 個算數。
- 其他的拒絕只來自兩個一直都在的錯誤：D11（同一台機器同時跑兩個上線程序，追加的執行裡共 {{OldAddedOverlap}} 次）和 D29（回報剛交回來還沒處理，就被當成沒人管又派一次，共 {{OldAddedSecond}} 次）。
  D11 修正之後的版本沒有第一種，D29 修正之後的版本沒有第二種。把 D29 修正的那一行單獨放進每個舊版本再跑一次，第二種全部消失。依據：`experiments/cause.py`、`results/cause.json`，逐個錯誤的次數在論文附錄 B。
  另外 {{OldAddedAbandon}} 次是重啟後有一張工單一分多鐘沒人接，之後巡查就接手了；那是記錄器的門檻，不是錯誤。
- D09 看起來像漏算：固定抽樣裡修正前 {{LostReleaseFixedBefore}} 次、修正後 {{LostReleaseFixedAfter}} 次。那 {{LostReleaseFixedBefore}} 次都是 D29；多跑一些，D09 修正後的版本一樣會被拒絕。
- 兩邊跑的次數原本不同：Lean 每版固定 {{ConfTraces}} 次；模擬對修正前的版本跑全部單一故障加 {{SimRandom}} 次隨機。D29 就是這樣漏掉的：固定抽樣剛好沒有。
  知道這件事之後追加了一組，讓 Lean 看模擬判過的同一批執行：D29 修正前的版本有 {{OrphanBefore}} 次被拒絕，修正後 {{OrphanAfter}} 次。模擬自己也跑過這些執行，只是三條規則從外面看不出問題。判準和原本的抽樣都沒有改。
  依據：`experiments/watch.py`、`results/same_runs/`。
- 「一張工單只有一個開著的工作」不用 Lean 也能查：每次寫入資料庫後數一次，標出來的執行和模型因為這條拒絕的完全相同。
- 有用的地方：四個前提有三個在真的系統不成立。其中「看一眼沒看到就是沒有」這條，模擬原本測不到；補一個故障之後，{{FlakySeeds}} 個種子裡 {{FlakyTwice}} 個會重複上線，看得到的對照組是 {{FlakyCalm}} 個。

## 8 相關研究

- 事先宣告的把關條件、跨版本不變的規則、故意弄壞模型、對照執行軌跡，Soni（arXiv 2607.13070）已經做過，論文直接寫明這個想法不是我們的。
  那篇報告的軌跡是合成的，結果是作者自己的檢查程式每一版都通過、整套測試在最新版全過，實際運作的證據列為下一階段。
- 我們多的是：真系統的歷史錯誤、對真程式抽樣改鬆、拿專案自己的測試當基準、事先寫好「不用 Lean」的條件。
- 引用的 {{RefsCited}} 篇都下載了全文，由 AI 讀過，再把論文裡提到它的每一句拿去對原文：{{RefsFull}} 篇讀全文，{{RefsPart}} 篇只讀部分，{{RefsAbstract}} 篇只讀摘要。
  只讀部分的三篇：Darwin Gödel Machine（72 頁，讀了正文與附錄 A–E、H–J，沒讀列出程式碼的附錄 F、G）；
  Lin 等人的威脅分析（60 頁，讀第 1、2、6、9、10 節與第 5、8 節的一部分，沒讀第 3、4、7 節）；
  Chen 等人的綜述（80 頁，讀第 1、2、7、9、10 節、附錄 A、B 與第 8 節大部分，第 3～6 節只讀搜尋到的段落）。這三篇在論文裡只用來講它們的範圍和它們讀過的那幾段。
  依據：`paper/refs.bib` 每一筆的 note（論文的參考文獻表會印出來）、`data/reading.json`（讀的版本、頁數、論文那句話所根據的原文一句）。讀的是 AI，還沒有人重讀過。
- 對照原文之後改掉的說法：
  - MongoDB：原本寫「拿執行軌跡對照規格已經在用」，那篇其實說對他們的伺服器不實用、做了十週就停掉。
  - Amazon 的 TLA+ 報告：只檢查設計，自己也說沒辦法確認程式照著設計寫；「拿一份小的可執行規格對照實作」是 Bornholt 等人後來的做法。
  - Darwin Gödel Machine：不是「分數高才收」，而是改完還能編譯、還能改程式的都留下，分數用來決定下一個改誰。
  - Guo 等人：實驗的是會改寫遊戲程式和自己測試的 agent，不是普遍結論；他們的稽核不讓 agent 看也不讓它改，我們的檢查做不到這點。
  - ALICE、CrashMonkey：當機點怎麼放寫清楚，不再說成和我們一樣。
  - 「同一件事只做一次」和「拿執行紀錄對照正式模型」別人也做過（L3M、LeanGuard、Khan、MongoDB、CCF），論文直接寫明這不是我們先做的。
  - Fonseca 等人也做過「隨機把程式的一段關掉，看規格會不會發現」，和我們的故意改鬆是同一個想法。
- 這一輪從讀到的文獻裡又找到四篇相關的，讀完全文後加進去：RegenHarness（機器人的自我改進要過事先定好的關卡，只有設計、沒有結果）、
  Harness Tampering（在會改自己的 agent 的真實修改裡塞進作弊的改動，看語言模型抓不抓得到）、SEVerA（用 Dafny 驗證 agent 產生的程式）、
  AID-Guard（最接近第 2 條：一次授權只能產生一次效果，用殺掉工作行程、搶單和 TLA+ 檢查）。讀過的這 {{RefsCited}} 篇裡，沒有一篇做「同一批真實錯誤和改鬆，三種檢查各抓幾個」的比較，所以新意的說法不用改。

## 9 限制

- 只有一套系統、一個使用者。
- 歷史錯誤是從同一套系統的紀錄選的，對測試不利。
- 寫模擬的人（AI）事先知道一部分答案。
- 模型和程式有差距；沒有用正式站的紀錄。
- 判斷「違反是哪個錯誤造成的」和「沒擋下的有沒有影響」是人工（AI）讀的，還沒有人複核。
- 文獻也是 AI 讀的：論文裡對別人研究的每一句說法都對過原文，但沒有人重讀過。
- Lean 看同一批執行的那組比較是事後追加的，當時已經知道小抽樣漏了 D29。
- 被研究的程式是私有的，外人沒有它就不能重跑。

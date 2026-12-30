# 論文逐節重點與依據

這份由 `docs/summary.zh.in.md` 產生（`python3 experiments/report.py`），數字和論文用同一份原始結果。

## 一句話

這套系統的核心規則，第 1 條（沒驗收不算完成、不上線）在目前版本站得住；第 2 條（不上線兩次）和第 3 條（合併後一定上線或告訴使用者）還有 {{Holes}} 個洞，
而當時全部的測試都是通過的。測試最會擋「把已經想到的條件改鬆」；模擬會找到「沒人想到的情況」，但只看得到判斷式看得到的東西；
Lean 沒有多擋下修改，有用的是它逼我們把前提一條條寫出來。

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
| Lean | {{HistLean}} |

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

- 這一組對測試是公平的，測試贏。兩邊都沒擋的逐一讀過，大多本來就不會影響規則；有 {{MutUnsim}} 個碰到模擬沒有涵蓋的部分，不能說沒影響。依據：`results/mutants/`、`data/survivors.json`。

## 6 目前版本

- 第 1 條：{{ProgCases}} 種全部守住。存檔那一層單獨看有 {{GateBad}} 種自相矛盾的回報會放過，由上一層擋住。
- 只查不改的工單：轉移表上走得到上線，程式走不到；{{AskShapes}} 種組合裡 {{AskReached}} 種走到。
- 第 2、3 條：{{Holes}} 個洞，每個都有固定的重現步驟，都還沒修。依據：`docs/holes.md`、`results/holes.json`。

## 7 Lean

- 做了，因為判準的第三條成立：規模放大後 {{SatNew}} 的狀態是新的，超過 5%。但同規模換種子也有 {{SatFresh}} 是新的，所以這條判準訂得不好，論文照寫。依據：`criteria/lean-criterion.md`、`results/saturation.json`。
- 證了不限機器數與斷線次數的性質：不會合併兩次、一張工單不會同時有兩個在做、回報只收一次、不會被丟下、四個前提成立時同一版不會上線兩次。沒有 `sorry`，也沒有自訂公理。依據：`lean/`、`lake build`。
- 證的是模型，不是 Python 程式。{{ConfTraces}} 次執行的紀錄逐步對照，模型全部接受，只表示這些執行沒有超出模型。
- 有用的地方：四個前提有三個在真的系統不成立。其中「看一眼沒看到就是沒有」這條，模擬原本測不到；補一個故障之後，{{FlakySeeds}} 個種子裡 {{FlakyTwice}} 個會重複上線，看得到的對照組是 {{FlakyCalm}} 個。

## 8 相關研究

- 事先宣告的把關條件、跨版本不變的規則、故意弄壞模型、對照執行軌跡，Soni（arXiv 2607.13070）已經做過，論文直接寫明這個想法不是我們的。
- 我們多的是：真系統的歷史錯誤、對真程式抽樣改鬆、拿專案自己的測試當基準、事先寫好「不用 Lean」的條件。
- 引用的文獻都實際打開確認過。依據：`paper/refs.bib`。

## 9 限制

- 只有一套系統、一個使用者。
- 歷史錯誤是從同一套系統的紀錄選的，對測試不利。
- 寫模擬的人（AI）事先知道一部分答案。
- 模型和程式有差距；沒有用正式站的紀錄。
- 判斷「違反是哪個錯誤造成的」和「沒擋下的有沒有影響」是人工（AI）讀的，還沒有人複核。
- 被研究的程式是私有的，外人沒有它就不能重跑。

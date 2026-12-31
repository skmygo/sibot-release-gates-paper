# sibot-release-gates-paper

一個會改自己程式的個人 agent，每次改版前怎麼確認核心規則還成立：實驗程式、原始結果、Lean 模型與論文原始檔。

三條規則：沒驗收過不能算完成也不能上線；同一個修改不會上線兩次；合併後一定會上線，或明確告訴使用者停在哪。

- 論文：[`paper/main.pdf`](paper/main.pdf)，原始檔 `paper/main.tex`
- 中文逐節重點與每個結論的依據：[`docs/summary.zh.md`](docs/summary.zh.md)
- 目前版本還有的洞與重現方法：[`docs/holes.md`](docs/holes.md)
- aiXiv 投稿規定（已確認、未確認分開）：[`docs/aixiv.md`](docs/aixiv.md)
- aiXiv 上傳時各欄可直接貼上的內容：[`docs/submission.md`](docs/submission.md)

## 重跑

```
SUT_SOURCE=<被研究系統的 git 位置> ./reproduce.sh         # 全部從頭跑，最後跟已提交的結果比對（24 個行程約 5 小時 30 分）
SUT_SOURCE=<同上> ./reproduce.sh quick                    # 固定抽樣重跑，幾分鐘
./reproduce.sh paper                                      # 只從已提交的結果重做表格與 PDF，不需要被研究的系統
```

需要 Python 3.12、[uv](https://docs.astral.sh/uv/)、[elan](https://github.com/leanprover/elan)（Lean 版本寫在 `lean-toolchain`）；
TeX 引擎會自己下載固定版本並核對雜湊。`JOBS` 控制平行度，預設 20。被研究的系統是私有的，沒有放在這裡。

## 內容

| 位置 | 是什麼 |
|---|---|
| `criteria/lean-criterion.md` | 什麼情況才做 Lean；在任何實驗之前寫好，結尾附判定結果，以及審稿後補的 T3 修正標準與結果 |
| `docs/rules.md` | 三條規則的可檢查定義 |
| `docs/simulation.md` | 模擬了什麼、沒模擬什麼、各跑多少 |
| `data/history.json` | 歷史錯誤清單：範圍、選取標準、排除的 commit 與原因 |
| `data/attribution.json` | 每個歷史錯誤抓到或沒抓到的依據，抓到的附一個可重跑的例子 |
| `data/mutants.json` | 改鬆的抽樣清單（位置與雜湊，不含原始碼） |
| `data/survivors.json` | 測試與模擬都沒擋下的改鬆，逐一分類 |
| `data/reading.json` | 每篇引用文獻讀到什麼程度（全文、部分）、讀的版本，以及論文說法所根據的原文一句 |
| `experiments/` | 列舉、模擬、重播、改鬆、軌跡匯出、Lean 拒絕的原因、報表 |
| `lean/` | 模型、證明、反例、由程式匯出的轉移表、軌跡對照程式 |
| `results/` | 原始結果；論文的表格由 `experiments/report.py` 從這裡產生 |

## 授權

- 論文（`paper/` 資料夾）以 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 授權。
- 這個授權只涵蓋論文。程式碼與資料（`paper/` 以外的檔案）的授權尚未決定。

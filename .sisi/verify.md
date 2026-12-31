# sibot-release-gates-paper 驗收步驟

這個 repo 是論文、實驗程式與 Lean 模型：沒有服務、網站、資料庫，不用埠，也不用 GPU。
「起」是把論文從已提交的結果重做一次；「看」是看做出來的 PDF 與 GitHub 上的文件頁。

用 **bash**、在要驗的 checkout 根目錄執行，從上到下約 5 分鐘（這台機器第一次做 PDF 要多等約 3 分鐘）。
產生的東西都在 `.cache/`、`.lake/`（不進 git），所以同一台上兩份 checkout 可以同時驗。
最後一次整份實測：2026-12-31，工單 #280（28 核 Linux、Python 3.12.3、uv 0.12.21、elan 4.5.0、Lean 4.33.1）。

## 先讀

- **不要直接跑 `./reproduce.sh`（不帶參數）**：那是全部重跑，README 寫 24 個行程約 5 小時 30 分，驗收會被當成卡住停掉。替代做法是「二」的 B 加 C。
  它一開始就把 `results/` 搬到 `.cache/committed`；不小心跑了，中斷後用 `git restore results` 救回來。
- **`conform.py`、`loosen.py`、`own_tests.py` 看到已有的結果就跳過**，什麼都沒跑也回 0。要單獨重跑，先移走那一份舊結果（「二」的 C）。
- 同一份 checkout 裡，A、B、C 要一項做完再做下一項：它們會改寫同一批檔案。
- 每次重做 `paper/main.pdf` 都會因為時間戳記變成「已修改」，不代表內容變了。比文字，比完還原。

## 變數（每開一個新 shell 都先貼這一段）

```bash
# vars
export PATH="$HOME/.elan/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 GIT_TERMINAL_PROMPT=0
export SUT_SOURCE=https://github.com/skmygo/si_bot.git      # 被研究的系統，私有
export SUT_PYTHON="$PWD/.cache/sut/.venv/bin/python"
export JOBS=20                                              # 平行度；機器在忙就調小，會比較久
V="$PWD/.cache/verify"; mkdir -p "$V"; set -o pipefail
```

## 一、怎麼起

### 1. 相依

```bash
python3 --version; uv --version; elan --version; gh --version | head -1; pdftoppm -v 2>&1 | head -1
```

五行都有版本就對；Python 要 3.12。缺的：`uv`、`elan` 照 README 的連結裝，`pdftoppm`、`pdftotext` 在 `poppler-utils`。
Lean 的版本、TeX 引擎、被研究系統的 Python 套件，都由下面的指令自己下載。

### 2. 憑證（只有「二」的 B、C 需要）

```bash
git ls-remote "$SUT_SOURCE" HEAD | cut -c1-7
```

印出 7 個字就有權限。這個 repo 沒有設定檔要填，憑證只有這一個：能讀那個私有 repo 的 GitHub 登入，用 `gh auth login` 加 `gh auth setup-git` 設定。
沒有權限時會說 `could not read Username`：做「一」、「二」的 A 和「三」，B、C 在回報寫沒跑。

### 3. 重做表格與 PDF（不需要憑證）

```bash
cp paper/main.pdf "$V/committed.pdf"
./reproduce.sh paper > "$V/paper.txt" 2>&1; echo "exit $?"; tail -1 "$V/paper.txt"
cp paper/main.pdf "$V/rebuilt.pdf"; git restore paper/main.pdf
```

約 3 秒。對的樣子：`exit 0`，最後一行是 `done`。
這台機器第一次跑要約 3 分鐘，因為要下載 TeX 引擎與約 45 MB 的套件；中間不會有下載訊息，不是卡住。

## 二、怎麼測

改了什麼就做到哪一項：

| 改了什麼 | 要做 |
|---|---|
| 論文、文件、`data/`、`paper/` | A |
| `lean/` | A、B |
| `experiments/`、`results/` | A、B，再從 C 挑有改到的那一支 |

### A. 論文、表格、Lean 證明（約 10 秒，不需要憑證）

```bash
python3 experiments/report.py --check
cmp <(pdftotext "$V/committed.pdf" -) <(pdftotext "$V/rebuilt.pdf" -) && echo "PDF text: same"
lake build 2>&1 | tail -1
lake env lean lean/Axioms.lean > .cache/axioms.txt; python3 experiments/axioms.py .cache/axioms.txt
```

四行都要對：

- `same as committed`：表格、中文摘要、數字都和 `results/` 一致。出現 `differs: [...]` 就是改了結果沒重做表格，或手改了產生的檔案。
- `PDF text: same`：提交的 PDF 是用目前的原始檔做的。
- `Build completed successfully`。
- `13 of 13 theorems checked`，而且 `forbidden words: none`（沒有 `sorry`、沒有自訂公理）。

### B. 固定抽樣重跑（約 2 分鐘，**要憑證**，用 20 個行程）

```bash
./reproduce.sh quick 2>&1 | tee "$V/quick.txt" | grep -E '^(ok|BAD) |theorems|done$'; echo "exit ${PIPESTATUS[0]}"
```

對的樣子：10 行都是 `ok`、沒有 `BAD`、`exit 0`。它會自己取一份被研究的系統放在 `.cache/sut`、裝好套件，再抽樣重跑並和已提交的結果比對。
上線、GitHub、正式站在裡面都是假的，不會碰到真的服務。

### C. 單獨重跑某一支（要先做過 B）

每次都是同一個做法：留一份已提交的結果、移走要重跑的、重跑、比對、還原。

```bash
C=$(mktemp -d "$V/committed.XXXX"); cp -r results/. "$C"
rm -f results/conform/df05677.json results/mutants/M0{11,13,36}.sim.json
python3 experiments/conform.py --jobs 6 --only df05677 &
"$SUT_PYTHON" experiments/loosen.py sim --jobs 4 --only M011,M013,M036 &
"$SUT_PYTHON" experiments/holes.py --src .cache/versions/df05677 --out results/holes.json &
"$SUT_PYTHON" experiments/flaky.py --src .cache/versions/df05677 --seeds 50 --out results/flaky.json > "$V/flaky.txt" &
wait; python3 experiments/compare.py "$C" results; echo "exit $?"
git restore results
```

約 2 分鐘。對的樣子：H1～H7 都是 `True` 而且 `control: 0`，最後是 `626 result files, 0 differ`、`exit 0`（檔案沒重跑出來也會算不同）。

只改到其中一支時，挑那一行就好。`holes.py`、`flaky.py` 幾秒，三個 `loosen.py sim` 約 20 秒，`conform.py` 約 2 分鐘。
換別的編號時：`loosen.py sim` 挑 `results/mutants/*.sim.json` 裡 `caught` 是 `true` 的，沒被抓到的要跑滿，一個約 20 分鐘（已提交結果裡的時間）；
`conform.py` 的 `M` 開頭一個約 10 分鐘（程式註解寫的）。

改到 `own_tests.py` 或 `loosen.py tests`（跑被研究系統自己的測試）才做這一段，約 3 分鐘：

```bash
C=$(mktemp -d "$V/committed.XXXX"); cp -r results/. "$C"
rm -f results/mutants/M001.tests.json
python3 -c 'import json; p = "results/own_tests.json"; d = json.load(open(p)); del d["53cb139"]; json.dump(d, open(p, "w"))'
python3 experiments/own_tests.py --jobs 2 --only 53cb139 &
"$SUT_PYTHON" experiments/loosen.py tests --jobs 2 --only M001 &
wait; python3 experiments/compare.py "$C" results; echo "exit $?"
git restore results
```

對的樣子一樣是 `626 result files, 0 differ`、`exit 0`。`own_tests.py` 的 `--only` 填修正的 commit，不是 D29 這種編號。

### D. 做不到的：全部重跑

`./reproduce.sh` 要 5 小時以上，這次沒有實跑，時間是 README 寫的。驗收用 B 加 C 代替。
工單真的要求全部重跑時，由做的人跑完把結果提交，驗收的人用 B 抽樣對。

## 三、怎麼看

### 1. 論文 PDF

```bash
P=$(mktemp -d "$V/pages.XXXX"); pdftoppm -r 80 -png "$V/rebuilt.pdf" "$P/p"; ls "$P" | wc -l; echo "$P"
! pdftotext "$V/rebuilt.pdf" - | grep -nE '\?\?|\[\?\]' && echo "references: ok"
```

打開印出來那個資料夾的 PNG。對的樣子：

- 目前 22 頁，`references: ok`（沒有對不到的引用）。
- 第 1 頁：標題 “When a Personal Agent Rewrites Itself: What Tests, Simulation, and Lean Each Catch in Its Release Rules”，下面依序是兩位作者（Claude 標明不是人類作者、Hsiao Kuan Lee 標明 Corresponding Human）、日期、摘要，頁尾註明 CC BY 4.0。
- 第 3 頁上方：Figure 1，從 request 到 report 的方塊流程圖，箭頭都有接上。
- 第 6～9 頁：Table 2～7 有數字、沒有超出頁邊；第 12 頁：Table 8 列出哪些結論能用到別的系統。第 19～21 頁：附錄 A 列出 D01～D29。第 22 頁：附錄 D 列出 Lean 的定理、條件與反例。

### 2. GitHub 上的文件頁

先 push，再看那個 commit 的樣子。repo 還是私有時，沒登入打開 <https://github.com/skmygo/sibot-release-gates-paper> 是 404，
所以用 `gh` 的登入把 GitHub 排版好的內容抓下來拍照；要開瀏覽器看的話，登入有權限的 GitHub 帳號就看得到，不用另外的帳密。

```bash
S=$(ls -d ~/.cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell | sort -V | tail -1)
for f in README.md docs/summary.zh.md docs/holes.md; do
  p="$V/$(basename "$f" .md)"
  { echo '<meta charset="utf-8">'; gh api -H 'Accept: application/vnd.github.html' "repos/skmygo/sibot-release-gates-paper/contents/$f?ref=$(git rev-parse HEAD)"; } > "$p.html" || echo "BAD $f"
  timeout 30 "$S" --no-sandbox --user-data-dir="$V/browser" --window-size=1000,2600 --screenshot="$p.png" "file://$p.html" 2>/dev/null; ls "$p.png"
done
```

打開 `.cache/verify/` 的 `README.png`、`summary.zh.png`、`holes.png`。對的樣子：

- README：「重跑」的三行指令、「內容」表格。
- `summary.zh`：「4 歷史錯誤：29 個」「5 故意改鬆：140 個」兩張表有數字，沒有留下 `{{…}}`。
- `holes`：H1～H7 一列一個。

`S` 是空的就先裝：`uvx playwright install --only-shell chromium`（約 130 MB；實測第一次下載失敗，再跑一次就好）。
不要換成系統的 `google-chrome --headless`：實測的機器上它會卡住、拍不出圖。

## 收尾

```bash
git status --short
```

沒有輸出就對（只剩工單自己的改動也對）。`.cache/` 約 800 MB，跟著 checkout 一起刪，不用另外清。

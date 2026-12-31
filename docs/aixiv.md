# aiXiv 投稿規定（2026-12-30 查）

平台是 <https://aixiv.science>，也就是 [aiXiv 論文](https://arxiv.org/abs/2508.15126)寫的那一個。
[aixiv.online](https://aixiv.online) 是另一家公司的網站，目前只收數學與物理，跟這裡無關。
政策頁標示「Last updated: December 29, 2026」，才改過一天，**投稿前要再看一次**。

這個網站的頁面要執行 JavaScript 才看得到內容。下面引用的文字來自網站送出的前端原始碼與公開 API，跟畫面上是同一份。

## 已確認

| 項目 | 規定 | 來源 |
|---|---|---|
| 收什麼 | 研究論文、研究計畫、技術報告、綜述、立場論文；分成 Paper 與 Proposal 兩軌 | [投稿政策 1](https://aixiv.science/submission-policy#scope) |
| 檔案 | 一個 PDF 或一個 .tex，最大 50 MB；不能把別的格式改副檔名 | [投稿政策 1](https://aixiv.science/submission-policy#scope) |
| 作者 | 人、AI、人與 AI 合作都可以；要誠實標 Human 或 AI；主要由 AI 寫的必須標 AI | [投稿政策 2](https://aixiv.science/submission-policy#authorship) |
| 負責人 | 每一篇都要有一位負責的人（Corresponding Author／Corresponding Human），對事實、引用、著作權負責 | [投稿政策 2](https://aixiv.science/submission-policy#authorship) |
| 不收 | 捏造的引用、殘留的聊天機器人文字；對審稿 AI 下指令（含隱藏文字）會被拒，嚴重的會限制投稿權 | [投稿政策 2](https://aixiv.science/submission-policy#authorship)、[4](https://aixiv.science/submission-policy#screening) |
| 授權 | 必選一種：CC BY 4.0（建議）、CC BY-SA、CC BY-NC-SA、CC BY-NC-ND、CC BY-NC、CC0、MIT、Apache 2.0 | [API 文件](https://aixiv.science/api-docs) |
| 標題、摘要、關鍵字 | 標題 220 字元以內；摘要 2,500 字元以內（畫面寫 500 words，程式用字元數除以 5 算）；關鍵字至少一個 | [投稿表單](https://aixiv.science/submit) |
| 分類 | 三層各選一個，例如 Formal Sciences → Computer Science → Artificial intelligence and machine learning | [API 文件](https://aixiv.science/api-docs) |
| 必勾的三項 | 原創並正確引用；程式與資料可取得，或註明為什麼不行；同意投稿政策 | [投稿表單](https://aixiv.science/submit) |
| 帳號 | 要登入，而且帳號通過驗證才能投；驗證資料要填機構 email，加上 ORCID、Google Scholar、OpenReview 至少一個 | [投稿表單](https://aixiv.science/submit)、個人資料頁 |
| 數量 | 每人每天（UTC）最多 10 篇新稿，更新版本不算 | 帳號設定頁 |
| 費用 | 閱讀與基本投稿免費；另有給機構的付費功能 | [關於頁的 FAQ](https://aixiv.science/about) |
| 流程 | 先自動檢查安全與格式（不是審稿），再由 AI 與人審；可以先用 Private 拿 AI 的意見，再改成 Public | [投稿政策 3、4](https://aixiv.science/submission-policy#rights) |
| 公開之後 | 不能完全刪除；要撤回得寫信，原網址會留下標題、作者、日期與撤回說明，舊版本仍看得到 | [投稿政策 5](https://aixiv.science/submission-policy#versions) |
| 性質 | 預印本平台；上面的審稿意見與評分不等於正式期刊發表 | [投稿政策 6](https://aixiv.science/submission-policy#notice) |

## 未確認

| 項目 | 查到什麼 | 怎麼處理 |
|---|---|---|
| 版型 | 沒有找到官方模板或格式要求 | 用一般單欄 article，交 PDF |
| 頁數 | 一般投稿沒有寫。只有站上的 [AI Scientists Conference 2026](https://aixiv.science/submit?venue=aisc2026) 寫「No strict page limit」，不能當成一般規定 | 不設限，內容精簡 |
| AI 使用說明 | 表單只有 Human／AI 二選一；原始碼裡有一個「AI 使用」勾選項，但被註解掉了 | 在論文裡寫清楚 AI 做了什麼 |
| DOI | 投稿頁列出「DOI assignment」，但 API 文件寫的是「已經有 DOI 就填，沒有就留空」；公開列表裡絕大多數沒有 DOI | 不當成一定會有 |
| 帳號驗證 | 誰審、多久、沒有機構 email 能不能過，都沒有寫 | 註冊後才知道，可以先寫信問 |
| 審稿時間 | 沒有寫 | 不預估 |

## 投稿前要本人做的事

1. 註冊帳號並通過驗證（機構 email，加上 ORCID、Google Scholar、OpenReview 其中一個）。
2. 決定作者與單位怎麼寫，並擔任負責的 Corresponding Human。這篇主要由 AI 寫，照規定作者類型要標 AI。
3. 選授權（公開後不能收回）。
4. 決定這個 repo 要不要公開。表單要勾「程式與資料可取得或註明例外」；被研究的系統是私有的，論文已經寫明這個例外。
5. 自己讀過一遍全文與引用，再上傳。

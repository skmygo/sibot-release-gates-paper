# aiXiv 上傳各欄內容

照 [aiXiv 投稿表單](https://aixiv.science/submit)（選 Paper）的順序排，每一欄直接複製框裡的文字。
標題與摘要取自審稿後的修訂版 [`paper/main.pdf`](../paper/main.pdf)（2027-01-01），逐字相同。規定與帳號要求見 [`aixiv.md`](aixiv.md)。

## 1. Title

103 字元，上限 220。

```text
When a Personal Agent Rewrites Itself: What Tests, Simulation, and Lean Each Catch in Its Release Rules
```

## 2. Authorship Type

選 **AI**。

## 3. AI Authors

貼上後按 Enter。

```text
Claude (Anthropic)
```

## 4. Corresponding Human

貼上後按 Enter。這一欄只填姓名；單位、email、ORCID 已經印在論文首頁。

```text
Hsiao Kuan Lee
```

## 5. Category

三層依序選：

1. **Formal Sciences**
2. **Computer Science**
3. **Software engineering**

## 6. Abstract

2,258 字元，上限 2,500。

```text
Some personal agents now change, verify, merge and release their own program. The gate that a change must pass is then part of what is being changed. We study one such system in daily use and three rules its user cares about: nothing is done or released without a verification; no change is released twice, whatever is lost or restarted; and a merged change is released or the user is told where it stopped. We compare three ways to check these rules before a release: the project’s own tests, enumeration and fault-injecting simulation of the real code, and a Lean model of the dispatching protocol. Of 29 past defects, the tests of the time caught 0 (which selection makes nearly certain) and enumeration with simulation 10. Of 140 versions with a deliberately loosened condition, drawn before any result was known, the tests stopped 72 and enumeration with simulation 33. In the newest version (30 December 2026), whose tests all pass, the first rule holds in all 784 enumerated cases, while the other two have 7 open holes, each with a fixed run that reproduces it. Whether to use Lean was decided by a criterion written down beforehand. It called for Lean, but one of its tests lacked a control. A corrected criterion, written after review and applied to 20 new batches of runs, does not: at 2,000 runs a larger scale adds 2.78 percentage points of new states on average (95% confidence interval 1.68 to 3.87), below the threshold of 5. With the model we proved, for any number of machines and losses, that the modelled protocol does not release a commit twice under four stated conditions. On a fixed sample of recorded runs the model caught 2 past defects and 4 loosened versions, all of them also caught without it. Shown afterwards the very runs that the simulation had judged, it caught 1 past defect that tests and simulation had both missed, by an invariant that a plain check inside the simulator covers equally well. The proof was of use in another way: in some configuration of the real system three of its four conditions do not hold, and one of them exposed a hole the simulator could not show. All results come from a single system, the defects were selected from its own records, and an AI system did most of the work, including this text.
```

## 7. Keywords

6 個。整行貼上，表單會用逗號拆開。

```text
self-modifying agents, release gates, deterministic simulation, fault injection, mutation testing, Lean
```

## 8. License

選 **CC BY 4.0 (Recommended)**。公開之後不能收回。

## 9. Visibility

選 **Private**。表單預設是 Public，要自己改。

## 10. 檔案

上傳 [`paper/main.pdf`](https://github.com/skmygo/sibot-release-gates-paper/raw/main/paper/main.pdf)，只傳這一個檔。

# Memory Retrieval Bench 0.53 (English)

中文原版见 `README.md`；题目、判分口径和指纹与中文版完全一致，这一页只是给英文读者的入口。题库版本 0.53（发布包 0.53）。0.53 一个字都没改题库，只把 0.52 挂账的「假题」那一维补测完。

**Online pages:** <https://masker-hash.github.io/memory-bench/> — seven single-file pages; to actually run the bench, start your memory store locally or download the package and follow `AGENT.md`.

A small, offline, rule-graded benchmark for **personal memory stores**: 118 fictional life entries, 100 real questions plus 14 questions whose answer is deliberately **not** in the store (abstention（拒答）), scored in 13 bands. Questions are Chinese by design.

## What it measures

- Retrieval: did the right memory come first / in the top three / in the top five.
- Abstention（拒答）: when the store has nothing, does it stay quiet or invent something. Reported as two separate numbers, including the cost of being strict.
- Memory-specific behaviour: updated facts (`superseded`), event ordering (`time`), expiry (`expire`), conflicting records (`conflict`), entity scope (`scope`), cross-record aggregation (`multi`).

## Quick start

1. Hand `AGENT.md` to your coding agent and say: "write the bench corpus into my memory store, run all 114 questions, give me the score sheet."
2. Or run it yourself:

```
python run_bench.py --backend http --base-url http://127.0.0.1:PORT --set 114 --k 5 --repeat 6 --absent-mode inject
python 判分.py --answers result.jsonl --set 114 --out my_score.json
```

`判分.py` uses the Python standard library only. No Python? Drag `result.jsonl` into `web/记忆库评测器.html` and the page computes it locally.

Check `/health` first: `embed_quality` must name a real embedding model. If it says `degraded-hash`, you are on a fallback and the score drops to around 40%.

## Scores on our own store (100 real questions, 2026-12-14)

| Metric | Result |
|---|---|
| First hit (@1) | **70.0%** (70 / 100) |
| Top three (@3) | **94.0%** (94 / 100) |
| Top five (@5) | **99.0%** (99 / 100) |
| Ranking quality of the top five (nDCG@5) | **0.833** — gold higher is better, wrong items pushed above gold cost you |
| MRR | 0.823 |
| Median latency | 15.9 ms |
| Abstention, hard (no entry returned) | **0 / 14** |
| Abstention, soft signal ("probably not stored") | **8 / 14**, at the price of 6 / 100 real questions flagged |

**The 70.0% needs a qualifier.** 24 questions contain a fragment (≥3 characters) that occurs in exactly one corpus entry, and 22 of those hit @1; drop that literal-unique subset and the remaining 88 questions score **65.9%**. A benchmark number that is partly won by literal overlap should say so.

**Why nDCG@5 as well.** @1/@3/@5 only ask whether a gold memory made it into the top k; they charge nothing for the wrong entries sitting above it. Recall being high and the top five being clean are two different things. nDCG@5 weights each gold by 1/log2(rank+1) and divides by the ideal ordering, so a wrong item above the gold lowers the score. `判分.py` and `mbench score` must produce the same number to the third decimal, and a unit test fails if they drift.

**It is also reported per band.** The grader emits one nDCG@5 for each of the 13 bands (`bands_ndcg` in the score sheet, printed next to the per-band table). @1 alone cannot tell "the gold was never retrieved" from "the gold came back but sat behind other entries"; the pair of numbers does — the `count` band is 0/3 at @1 yet 0.442 nDCG (gold inside the top five, just not first: a ranking problem), while `scope` is 1/5 at 0.665 (both recall and ranking are short). A band with no usable gold question reports `null` rather than a 0 that would read as "ranked terribly".

**It also names the five questions dragging the score down.** Every run prints the five worst-ranked questions (`worst5` in the score sheet: id, band, that question's nDCG, and where the gold landed). For this release they are `P08 pref 0.000` (gold outside the top five), `HO26 count 0.296` and `M09 multi 0.296` (both need three memories found, only one made the top five and at position 2), `M01 multi 0.307`, `A01 alias 0.387` (gold at position 5). If you want to move this number, start there instead of tuning blindly.

## The abstention curve (what 0.53 added)

Same empty store, same requests, 14 absent questions and 100 real questions asked side by side. Only the injection `floor` moves:

| floor | absent questions refused | real questions wrongly refused |
|---|---|---|
| 0.08 – 0.20 (default is 0.12) | 0 / 14 | 0 / 100 |
| 0.30 | 7 / 14 | 18 / 100 |
| 0.50 | 11 / 14 | 77 / 100 |

Read it in one line: **at the default setting it refuses nothing; getting it to refuse half costs you 18 real questions; and even at 0.50 three absent questions still pass** — `N02` (which Mesh node my router uses), `N04` (which router my brother's family uses), `N05` (which brand the robot vacuum is). All three share the same shape: a real entity name plus a qualifier that is simply not in the store.

Split the 14 absent questions by *why* they are absent and the curve separates itself: the 7 whose entity does not exist at all are all refused from 0.35 up, while the 6 that ask about an existing entity's missing attribute are the hard ones (3 still pass at 0.50). The whole curve reproduces floor by floor on a second, independently built empty store.

## What a comparable score requires

- An empty store holding only the 118 corpus entries, with real onnx vectors (not `degraded-hash`), no alias table, and your own tuned policy rows stated up front.
- The same question set: 100 real questions, or all 114 with abstention. Fingerprints must match (below).
- One question is worth 1.0 point; the 13 bands hold a few dozen questions each and must not be compared with each other.
- 36 questions have two or more gold memories; the top five retrieves all of them in 27 cases (75%).

Offline baselines on the same 100 questions (no server involved): keyword retrieval 54.0%, pure vector 50.0%, both fused 57.0%. These are reference floors, not other people's submissions.

Cross-store comparison lives on the comparison page. The foreign open-source store has only been run on the older 90-question batch, which is not comparable to the 100-question set — see that page before quoting any head-to-head number.

## Fingerprints

Every score is only comparable within one question set. Questions: 114 `e6df1d3377f65240`, 100 real `0320ce1e5755fe4f`; question text `060076cc38923a76`; corpus `1480203349817748`; write order `638611d6`. If `判分.py` says the fingerprint does not match, the questions or the corpus were changed. `判分.py --selftest` prints all of them.

## License

Code is MIT (`LICENSE`); questions and corpus are CC BY 4.0 (`LICENSE-CONTENT`) — quote and republish with the version and fingerprint noted. Scores and leaderboards are not licensed: always report the batch and the fingerprint together.
# Memory Retrieval Bench 0.30 (English)

中文原版见 `README.md`；题目、判分口径和指纹与中文版完全一致，这一页只是给英文读者的入口。题库版本 0.30，发布包 0.35。

A small, offline, rule-graded benchmark for **personal memory stores**: 118 fictional life entries, 82 real questions plus 14 questions whose answer is deliberately **not** in the store (abstention（拒答）), scored in 10 buckets. Questions are Chinese by design.

## What it measures

- Retrieval: did the right memory come first / in the top three / in the top five.
- Abstention（拒答）: when the store has nothing, does it stay quiet or invent something. Reported as two separate numbers, including the cost of being strict.
- Memory-specific behaviour: updated facts (`superseded`), event ordering (`time`), expiry (`expire`), conflicting records (`conflict`).

## Quick start

1. Hand `AGENT.md` to your coding agent and say: "write the bench corpus into my memory store, run all 96 questions, give me the score sheet."
2. Or run it yourself:

```
python run_bench.py --backend http --base-url http://127.0.0.1:PORT --set 82 --k 5 --absent-mode inject
python 判分.py --answers result.jsonl --set 96 --out my_score.json
```

`判分.py` uses the Python standard library only. No Python? Drag `result.jsonl` into `web/记忆库评测器.html` and the page computes it locally.

Check `/health` first: `embed_quality` must name a real embedding model. If it says `degraded-hash`, you are on a fallback and the score drops to around 40%.

## Scores on our own store (2026-12-12)

| Metric | Result |
|---|---|
| First hit (@1) | **74.4%** (61 / 82) |
| Top three (@3) | **91.5%** (75 / 82) |
| Top five (@5) | **98.8%** (81 / 82; across six clean runs it alternates 98.8% and 97.6%) |
| Abstention, hard (no entry returned) | **0 / 14** |
| Abstention, soft signal ("probably not stored") | 8 / 14, at the cost of 4 / 82 false flags |
| Median retrieval latency | 16.9 ms |
| MRR | 0.840 |

Fingerprints（指纹）must match before numbers are comparable: questions `1e396f9ed8b4aa7c`, corpus `1480203349817748`, write order `638611d6`.

**This number moves by itself.** Same setup, fresh empty store, six runs: @1 came out 72.0, 73.2, 73.2, 74.4, 74.4, 74.4; @3 was 91.5 every time; @5 alternated 97.6 and 98.8. The shift is confined to six borderline questions (A05, CF02, H04, LD02, M01, S04); the other 76 were identical every run. The table above reports the best run — read it as a range, and do not treat a two-point difference between two runs as a real difference.

**What "clean store" means here.** These numbers come from an empty store that carries 178 tuned policy rows (threshold and ranking weights) but no alias table:

| What you carry over | @1 | @3 | @5 |
|---|---|---|---|
| nothing (code defaults) | 70.7% (58/82) | 91.5% | 98.8% |
| 178 tuned policy rows | 74.4% (61/82) | 91.5% | 98.8% |
| policy + 66 alias rows | 73.2 to 74.4% | 90.2 to 91.5% | 97.6 to 98.8% |

So the tuned parameters buy about 3.7 points of first-hit accuracy and nothing at top-three or top-five — and that gap sits inside the run-to-run noise. When you submit a score, say whether you carried your own policy and alias tables.

## Submitted scores

Six rows, all on the same 118-entry corpus and the same 82 real questions. The last three are offline baselines built into the package, used as a floor reference — not other people's submissions.

| Store | @1 | @3 | @5 |
|---|---|---|---|
| Our own store (0.30 questions) | 74.4% | 91.5% | 98.8% |
| A foreign open-source store (code name A) | 70.7% | 95.1% | 98.8% |
| Another foreign open-source store (code name B) | 68.3% | 96.3% | 97.6% |
| Offline baseline: keyword (BM25) | 52.4% | 85.4% | 90.2% |
| Offline baseline: pure vector | 48.8% | 80.5% | 86.6% |
| Offline baseline: both fused | 54.9% | 82.9% | 89.0% |

## Limits, stated up front

- **96 items is too small for significance**: one item is 1.2 percentage points. We do not claim a ranking.
- **One fictional corpus, Chinese only.** Swapping in your own domain does not work.
- **Rule-based grading** (`gold` ids plus a declared `needs` set), not an LLM judge: cheap and reproducible, but it cannot reward a correct answer phrased differently.
- **Self-authored**: the same people wrote the questions and the store under test. Nothing here is a third-party blind test.

## How it relates to other memory benchmarks

We do not claim to be an academic benchmark, and we do not compete for first place. The most cited memory evaluations in this field are **English long-conversation sets, in the tens to thousands of sessions, graded by a language model**; they ask whether a fact can be pulled out of a long history. This set is far smaller, and spends its budget on three things those sets mostly skip:

1. **Abstention with the cost published**: hard refusal and soft signal counted separately, plus how many real questions got flagged by mistake.
2. **Ten buckets instead of one total**: a low score tells you *which* capability is weak (ordering, aggregation, temporal pointing), not just that you are weak.
3. **Rule grading plus fingerprints, 5 seconds on a laptop**: no model calls, no network, nothing uploaded, and the same answers always reproduce the same twelve numbers.

The trade-off is explicit: use this to check whether your own store got retrieval and memory bookkeeping right, not to publish a leaderboard position.

## Files

`AGENT.md` (instructions for your agent), `run_bench.py`, `判分.py`, `发布自检.py`, `v2/` (corpus and questions), `web/` (seven offline pages), `提交成绩.md` (how to submit your score), `CHANGELOG.md`, `LICENSE` (CC BY 4.0).

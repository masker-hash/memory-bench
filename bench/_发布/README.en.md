# Memory Retrieval Bench 0.50 (English)

中文原版见 `README.md`；题目、判分口径和指纹与中文版完全一致，这一页只是给英文读者的入口。题库版本 0.50（发布包 0.50）。0.50 只把 3 道实体范围题从 `superseded` 挪到新档 `scope`，题面与语料未动。

**Online pages:** <https://masker-hash.github.io/memory-bench/> — seven single-file pages; to actually run the bench, start your memory store locally or download the package and follow `AGENT.md`.

A small, offline, rule-graded benchmark for **personal memory stores**: 118 fictional life entries, 90 real questions plus 14 questions whose answer is deliberately **not** in the store (abstention（拒答）), scored in 10 buckets. Questions are Chinese by design.

## What it measures

- Retrieval: did the right memory come first / in the top three / in the top five.
- Abstention（拒答）: when the store has nothing, does it stay quiet or invent something. Reported as two separate numbers, including the cost of being strict.
- Memory-specific behaviour: updated facts (`superseded`), event ordering (`time`), expiry (`expire`), conflicting records (`conflict`).

## Quick start

1. Hand `AGENT.md` to your coding agent and say: "write the bench corpus into my memory store, run all 104 questions, give me the score sheet."
2. Or run it yourself:

```
python run_bench.py --backend http --base-url http://127.0.0.1:PORT --set 114 --k 5 --repeat 6 --absent-mode inject
python 判分.py --answers result.jsonl --set 114 --out my_score.json
```

`判分.py` uses the Python standard library only. No Python? Drag `result.jsonl` into `web/记忆库评测器.html` and the page computes it locally.

Check `/health` first: `embed_quality` must name a real embedding model. If it says `degraded-hash`, you are on a fallback and the score drops to around 40%.

## Scores on our own store (2026-12-12)

| Metric | Result |
|---|---|
| First hit (@1) | **70.0%** (70 / 100) |
| Top three (@3) | **92.2%** (83 / 90) |
| Top five (@5) | **98.9%** (89 / 90) |
| Abstention, hard (no entry returned) | **0 / 14** |
| Abstention, soft signal ("probably not stored") | not reported in this round (the interface exposed no signal) |
| Median retrieval latency | 19.5 ms (18.7-20.9 over ten fresh stores) |
| MRR | 0.840 |

Fingerprints（指纹）must match before numbers are comparable: questions `9fd8c72cb542dd2b` (all 104) / `f408025d51db95a3` (the 90 real ones), corpus `1480203349817748`, write order `638611d6`.

**This number now holds still.** Six consecutive runs on one store plus one run each on four freshly built empty stores: all ten came out 65 / 83 / 89 (72.2% / 92.2% / 98.9%), a spread of zero. The 2-3 point wobble reported in earlier versions came from rebuilding the store between runs and from swapping policy rows, not from query randomness.

**What "clean store" means here.** These numbers come from an empty store that carries 178 tuned policy rows (threshold and ranking weights) but no alias table:

All ten runs behind 72.2% used the same setup: 178 tuned policy rows (thresholds and ranking weights), no alias table. The three-way comparison of what you carry over was measured on the previous 82-question round and is not re-run here; when you submit a score, say whether you carried your own policy and alias tables.

## Submitted scores

Row A was re-run for 0.48 under the same write protocol (two runs, identical); the 0.45 figures 66.7% / 88.9% mis-scored the 8 newly added questions and are corrected on the comparison page. Five rows, all on the same 118-entry corpus and the same 90 real questions. The last three are offline baselines built into the package, used as a floor reference — not other people's submissions.

| Store | @1 | @3 | @5 |
|---|---|---|---|
| Our own store (0.45 questions) | 72.2% | 92.2% | 98.9% |
| A foreign open-source store (code name A) | 72.2% | 95.6% | 98.9% |
| Offline baseline: keyword (BM25) | 55.6% | 85.6% | 90.0% |
| Offline baseline: pure vector | 51.1% | 81.1% | 86.7% |
| Offline baseline: both fused | 57.8% | 83.3% | 88.9% |

## Limits, stated up front

- **90 items is too small for significance**: one item is 1.1 percentage points. We do not claim a ranking.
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
## Citation

```bibtex
@misc{memorybench2026,
  author       = {masker-hash},
  title        = {Memory Benchmark (memory-bench, Chinese)},
  year         = {2026},
  version      = {0.50},
  howpublished = {\url{https://github.com/masker-hash/memory-bench}},
  note         = {90 real + 14 fake questions, scored by 10 sub-bands}
}
```

`CITATION.cff` sits in the package root; GitHub also offers "Cite this repository". Always cite the version and fingerprint you actually used.


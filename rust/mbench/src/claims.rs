//! 结论台账：对外说过的每个数字，都要能当场复算；已经作废的，必须写明作废。
//!
//! 为什么要有它：这套题最贵的教训不是「分低」，是「说过的话后来被自己推翻，但文档里还挂着」。
//! 分数、体积、项数、比例散在十几份文档和页面里，没有任何一处能回答两个问题：
//! 现在对外还剩哪些说法？其中哪条已经不作数了？
//!
//! `bench/claims.json` 就是那张表，每条一项：
//! - `say`     对外那句话（人能读）；
//! - `metrics` 那句话里的数字（机器能算）；
//! - `source`  数字从哪个文件来；
//! - `status`  active（还作数）/ superseded（被谁取代）/ withdrawn（撤回）；
//! - `why`/`by` 作废的原因与取代者。
//!
//! 校验五件事：
//! 1. 编号唯一且形如 C-001；
//! 2. 作废必须交代：withdrawn 写 `why`，superseded 写 `why` + `by`（指向一条存在的 active）；
//! 3. active 的 `source` 必须存在**且已入库**——只在本机、没进 git 的文件，外人复算不了；
//! 4. 按 `kind` 当场复算：`score100` 用判分器重跑、`band` 重算某档、`det` 查多遍一致、
//!    `multi` 重算多答案题、`det` 查多遍一致、`lines` 数行、`bytes` 量体积、`ratio` 验算术、
//!    `floor` 反算整条拒答曲线、`auc` 重算真假分离度、`scan` 逐档比两份扫描、
//!    `predict` 反算每道假题的首拒档位、`sig` 五个信号各算一次 AUC、`strat` 按构造方式分层看谁先被拒、
//!    `goldpair` 重算一旧一新共用金标的题对与金标名次、`diff` 重算字面覆盖率与秩相关、
//!    `runs` 比多份成绩单的逐题名次、`needs` 重算多跳题的「同时在榜」、
//!    `missmap` 数 @3 失手与问句覆盖、`restart`/`gate` 比重启与就绪闸前后两份成绩单、
//!    `flaky` 比多库谁在翻、`control`/`order` 比 policy 开关与写库顺序、
//!    `conc`/`through` 复算并发档位、吞吐与延迟、`wload` 复算写入压测、
//!    `inject` 复算注入口径与 floor 档位、`style` 数报分口径巡检盘点、
//!    `manual` 必须给出复算命令；
//! 5. `say` 里出现的百分数，必须在 `metrics` 里有对应值（防「说法改了、数字没改」）。
//!
//! 另加两条纪律：同一 `kind`+`source` 的两条 active 不许对同一个指标给出不同数值；
//! `manual`（只能人工复算）占比不许过半，过了一半说明台账在偷懒。
//!
//! `--md` 把台账渲染成文档里那块表，`--md --check` 逐字比，防手改。

use std::collections::BTreeMap;
use std::fs;
use std::path::Path;
use std::process::{Command, Stdio};

use serde_json::Value;

use crate::{bank, score};

pub struct Report {
    pub ok: usize,
    pub bad: Vec<String>,
    pub manual: usize,
    pub total: usize,
}

fn round1(x: f64) -> f64 {
    (x * 10.0).round() / 10.0
}

/// 已入库？`git ls-files --error-unmatch` 成功即已跟踪。
fn tracked(root: &Path, rel: &str) -> bool {
    Command::new("git")
        .arg("-C")
        .arg(root)
        .args(["ls-files", "--error-unmatch", "--", rel])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|s| s.success())
        .unwrap_or(false)
}

/// MRR@5：名次 ≤5 记 1/rank，其余记 0，按题数平均。rank 的哨兵值是 99。
fn mrr5(r: &Value) -> f64 {
    let n = r.get("n").and_then(Value::as_u64).unwrap_or(0);
    if n == 0 {
        return 0.0;
    }
    let mut sum = 0.0;
    if let Some(ranks) = r.get("ranks").and_then(Value::as_object) {
        for v in ranks.values() {
            let k = v.as_u64().or_else(|| v.as_f64().map(|f| f as u64)).unwrap_or(99);
            if (1..=5).contains(&k) {
                sum += 1.0 / k as f64;
            }
        }
    }
    sum / n as f64
}

/// 从一句话里取出所有百分数的数值（`65.0%` → 65.0）。
fn pcts(s: &str) -> Vec<f64> {
    let b: Vec<char> = s.chars().collect();
    let mut out = Vec::new();
    for (i, c) in b.iter().enumerate() {
        if *c != '%' {
            continue;
        }
        // 往回取数字与小数点
        let mut j = i;
        while j > 0 && (b[j - 1].is_ascii_digit() || b[j - 1] == '.') {
            j -= 1;
        }
        if j == i {
            continue;
        }
        let t: String = b[j..i].iter().collect();
        if let Ok(v) = t.parse::<f64>() {
            out.push(v);
        }
    }
    out
}

fn nums_of(v: &Value, out: &mut Vec<f64>) {
    match v {
        Value::Number(n) => {
            if let Some(f) = n.as_f64() {
                out.push(f);
            }
        }
        Value::Array(a) => a.iter().for_each(|x| nums_of(x, out)),
        Value::Object(o) => o.values().for_each(|x| nums_of(x, out)),
        _ => {}
    }
}

fn read_lines_count(p: &Path) -> Result<u64, String> {
    let t = fs::read_to_string(p).map_err(|e| format!("读不了 {}：{}", p.display(), e))?;
    Ok(t.lines().filter(|l| !l.trim().is_empty()).count() as u64)
}

fn num(m: &Value, k: &str) -> Option<f64> {
    m.get(k).and_then(Value::as_f64)
}

/// 读一份 JSONL。goldpair 与 diff 两个 kind 要逐行读题库 / 语料，不走 include_str! 的嵌入版——
/// 这两个检查要的正是「磁盘上这份跟说法对不对得上」。
fn read_jsonl(root: &Path, rel: &str) -> Result<Vec<Value>, String> {
    let p = root.join(rel);
    let txt = fs::read_to_string(&p).map_err(|e| format!("读不了 {}：{}", rel, e))?;
    txt.lines()
        .filter(|l| !l.trim().is_empty())
        .map(|l| serde_json::from_str::<Value>(l).map_err(|e| format!("{} 有一行不是合法 JSON：{}", rel, e)))
        .collect()
}

/// 问句的「字面词」：中文连续段取二字词（单字段留单字），英文数字整词小写。
/// 与 tools\假题难度.py 的 grams() 同一口径。
fn grams(text: &str) -> std::collections::BTreeSet<String> {
    let mut out = std::collections::BTreeSet::new();
    let mut han: Vec<char> = Vec::new();
    let mut word = String::new();
    let flush_han = |han: &mut Vec<char>, out: &mut std::collections::BTreeSet<String>| {
        if han.len() == 1 {
            out.insert(han[0].to_string());
        }
        for i in 0..han.len().saturating_sub(1) {
            let s: String = han[i..i + 2].iter().collect();
            out.insert(s);
        }
        han.clear();
    };
    let flush_word = |word: &mut String, out: &mut std::collections::BTreeSet<String>| {
        if !word.is_empty() {
            out.insert(word.clone());
            word.clear();
        }
    };
    for c in text.chars() {
        if ('\u{4e00}'..='\u{9fff}').contains(&c) {
            flush_word(&mut word, &mut out);
            han.push(c);
        } else if c.is_ascii_alphanumeric() {
            flush_han(&mut han, &mut out);
            word.push(c.to_ascii_lowercase());
        } else {
            flush_han(&mut han, &mut out);
            flush_word(&mut word, &mut out);
        }
    }
    flush_han(&mut han, &mut out);
    flush_word(&mut word, &mut out);
    out
}

/// 问句二字词被一条语料覆盖了几成。
fn cover(q: &str, ctxt: &str) -> f64 {
    let gq = grams(q);
    if gq.is_empty() {
        return 0.0;
    }
    let gc = grams(ctxt);
    let hit = gq.iter().filter(|x| gc.contains(*x)).count() as f64;
    hit / gq.len() as f64
}

/// 秩相关（并列取平均秩，不依赖第三方库）。与 tools\假题难度.py 的 spearman() 同一口径。
fn spearman(xs: &[f64], ys: &[f64]) -> f64 {
    fn ranks(v: &[f64]) -> Vec<f64> {
        let mut order: Vec<usize> = (0..v.len()).collect();
        order.sort_by(|&a, &b| v[a].partial_cmp(&v[b]).unwrap_or(std::cmp::Ordering::Equal));
        let mut r = vec![0.0; v.len()];
        let mut i = 0;
        while i < v.len() {
            let mut j = i;
            while j + 1 < v.len() && v[order[j + 1]] == v[order[i]] {
                j += 1;
            }
            let avg = (i + j) as f64 / 2.0 + 1.0;
            for k in i..=j {
                r[order[k]] = avg;
            }
            i = j + 1;
        }
        r
    }
    let n = xs.len();
    if n < 3 || ys.len() != n {
        return 0.0;
    }
    let rx = ranks(xs);
    let ry = ranks(ys);
    let mx = rx.iter().sum::<f64>() / n as f64;
    let my = ry.iter().sum::<f64>() / n as f64;
    let num: f64 = rx.iter().zip(&ry).map(|(a, b)| (a - mx) * (b - my)).sum();
    let dx = rx.iter().map(|a| (a - mx) * (a - mx)).sum::<f64>().sqrt();
    let dy = ry.iter().map(|b| (b - my) * (b - my)).sum::<f64>().sqrt();
    if dx == 0.0 || dy == 0.0 {
        0.0
    } else {
        num / (dx * dy)
    }
}

/// 拼成绩单相对路径：已经是相对仓库根的路径（含 /）就不再加目录。
fn under(dir: &str, f: &str) -> String {
    if f.contains('/') {
        f.to_string()
    } else {
        format!("{}/{}", dir, f)
    }
}

/// 读一个成绩单 JSON（相对仓库根）。
fn load_json(root: &Path, rel: &str) -> Result<Value, String> {
    let txt = fs::read_to_string(root.join(rel)).map_err(|e| format!("读不了 {}：{}", rel, e))?;
    serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", rel, e))
}

/// 成绩单里 detail.http 的 id → 名次。
fn ranks_of(v: &Value, src: &str) -> Result<BTreeMap<String, i64>, String> {
    let det = v
        .get("detail")
        .and_then(|d| d.get("http"))
        .and_then(Value::as_array)
        .ok_or_else(|| format!("{} 里没有 detail.http 数组", src))?;
    let mut out = BTreeMap::new();
    for r in det {
        let id = r
            .get("id")
            .and_then(Value::as_str)
            .ok_or_else(|| format!("{} 的 detail.http 有一行缺 id", src))?;
        // 假题/缺席探针没有 rank，不参与名次比对
        if let Some(rk) = r.get("rank").and_then(Value::as_i64) {
            out.insert(id.to_string(), rk);
        }
    }
    Ok(out)
}

/// 成绩单的 @1：两种写法（summary.http.hit@1 与对照单的 summary.http.at1）。
fn at1_of(v: &Value, src: &str) -> Result<f64, String> {
    let sm = v
        .get("summary")
        .and_then(|s| s.get("http"))
        .ok_or_else(|| format!("{} 里没有 summary.http", src))?;
    sm.get("hit@1")
        .or_else(|| sm.get("at1"))
        .and_then(Value::as_f64)
        .ok_or_else(|| format!("{} 里没有 hit@1/at1", src))
}

fn sum_key(v: &Value, key: &str) -> Result<f64, String> {
    let sm = v
        .get("summary")
        .and_then(|s| s.get("http"))
        .ok_or_else(|| "没有 summary.http".to_string())?;
    sm.get(key)
        .and_then(Value::as_f64)
        .ok_or_else(|| format!("summary.http 里没有 {}", key))
}

/// 逐题比名次：只比两边都有的题。
fn diff_ranks(a: &BTreeMap<String, i64>, b: &BTreeMap<String, i64>) -> Vec<(String, i64, i64)> {
    let mut out = Vec::new();
    for (k, va) in a {
        if let Some(vb) = b.get(k) {
            if va != vb {
                out.push((k.clone(), *va, *vb));
            }
        }
    }
    out
}

/// metrics 里写了这个数就必须跟复算值对得上；没写不管。
fn expect_num(m: &Value, key: &str, got: f64, tol: f64) -> Result<(), String> {
    if let Some(w) = m.get(key).and_then(Value::as_f64) {
        if !(w - got).abs().le(&tol) && !(got.is_nan() && w.is_nan()) {
            return Err(format!("{} 写 {}，复算 {}", key, w, got));
        }
    }
    Ok(())
}

/// 成绩单 env.state 里的数（schema 可能是字符串 "20"）。
fn state_num(v: &Value, key: &str) -> Option<f64> {
    let x = v.get("env")?.get("state")?.get(key)?;
    x.as_f64().or_else(|| x.as_str().and_then(|s| s.parse::<f64>().ok()))
}

fn same_list(m: &Value, key: &str, got: &[String]) -> Result<(), String> {
    if let Some(arr) = m.get(key).and_then(Value::as_array) {
        let mut w: Vec<String> = arr.iter().filter_map(|x| x.as_str().map(String::from)).collect();
        let mut g: Vec<String> = got.to_vec();
        w.sort();
        g.sort();
        if w != g {
            return Err(format!(
                "{} 写「{}」，复算「{}」",
                key,
                if w.is_empty() { "（空）".to_string() } else { w.join(",") },
                if g.is_empty() { "（空）".to_string() } else { g.join(",") }
            ));
        }
    }
    Ok(())
}

fn moved_str(d: &[(String, i64, i64)]) -> String {
    if d.is_empty() {
        "（无）".to_string()
    } else {
        d.iter().map(|x| format!("{}({}→{})", x.0, x.1, x.2)).collect::<Vec<_>>().join("、")
    }
}

/// 按 kind 当场复算。Ok(一句人话)，Err(对不上的具体位置)。
fn recompute(root: &Path, c: &Value) -> Result<String, String> {
    let kind = c.get("kind").and_then(Value::as_str).unwrap_or("");
    let src = c.get("source").and_then(Value::as_str).unwrap_or("");
    let m = c.get("metrics").cloned().unwrap_or(Value::Null);
    let path = root.join(src);

    match kind {
        // 「区间」也算对外说法：写进台账就得能当场算出来，不是抄一张表
        "wilson" => {
            let k = num(&m, "num").ok_or_else(|| "wilson 类要给 num".to_string())?;
            let n = num(&m, "den").ok_or_else(|| "wilson 类要给 den".to_string())?;
            if n <= 0.0 {
                return Err("den 得是正数".into());
            }
            let (lo, hi) = crate::stats::wilson_pct(k, n);
            for (key, got) in [("lo", lo), ("hi", hi)] {
                if let Some(want) = num(&m, key) {
                    if (want - got).abs() > 0.05 {
                        return Err(format!("{} 写 {:.1}，复算 {:.1}", key, want, got));
                    }
                }
            }
            Ok(format!("复算 {:.0}/{:.0} → {:.1}–{:.1}", k, n, lo, hi))
        }
        // 成对检验也算说法：0.52 的「+4」到底算不算提升，得由这条当场算
        "mcnemar" => {
            let b = num(&m, "saved").ok_or_else(|| "mcnemar 类要给 saved".to_string())?;
            let c = num(&m, "lost").ok_or_else(|| "mcnemar 类要给 lost".to_string())?;
            let (b, c) = (b as u64, c as u64);
            let p = crate::stats::mcnemar_exact(b, c);
            if let Some(want) = num(&m, "p") {
                if (want - p).abs() > 0.005 {
                    return Err(format!("p 写 {:.3}，复算 {:.3}", want, p));
                }
            }
            Ok(format!("复算 {} 救 {} 丢 → p = {:.3}", b, c, p))
        }
        "score100" | "band" | "multi" => {
            let txt = fs::read_to_string(&path).map_err(|e| format!("读不了 {}：{}", src, e))?;
            let ans = score::load_answers(&txt)?;
            let qset = c.get("qset").and_then(Value::as_u64).unwrap_or(100) as usize;
            let r = score::grade(&bank::questions(), &bank::absents(), &ans, qset)?;
            if kind == "multi" {
                // 多答案题的「前五全中」：multi_n 道多选题里，前五条把金标全捞到的有几道
                let mut said = Vec::new();
                for (k, got) in [
                    ("multi_n", r.get("multi_n").and_then(Value::as_f64)),
                    ("multi_at5", r.get("multi_at5").and_then(Value::as_f64)),
                    ("multi_rate", r.get("multi_rate").and_then(Value::as_f64)),
                ] {
                    if let (Some(want), Some(g)) = (num(&m, k), got) {
                        let tol = if k == "multi_rate" { 0.06 } else { 0.01 };
                        if (want - g).abs() > tol {
                            return Err(format!("{} 写 {:.1}，复算 {:.1}", k, want, g));
                        }
                        said.push(format!("{} {:.1}", k, g));
                    }
                }
                if said.is_empty() {
                    return Err("multi 类要给 multi_n / multi_at5 / multi_rate".into());
                }
                Ok(format!("复算 {}", said.join(" / ")))
            } else if kind == "score100" {
                let mut said = Vec::new();
                for k in ["at1", "at3", "at5"] {
                    if let (Some(want), Some(got)) = (num(&m, k), r.get(k).and_then(Value::as_f64)) {
                        if (want - got).abs() > 0.05 {
                            return Err(format!("{} 写 {:.1}，复算 {:.1}", k, want, got));
                        }
                        said.push(format!("{} {:.1}", k, got));
                    }
                }
                if let Some(want) = num(&m, "mrr") {
                    let got = mrr5(&r);
                    if (want - got).abs() > 0.002 {
                        return Err(format!("mrr 写 {:.3}，复算 {:.3}", want, got));
                    }
                    said.push(format!("mrr {:.3}", got));
                }
                if let Some(want) = num(&m, "ndcg") {
                    let got = r.get("ndcg5").and_then(Value::as_f64).unwrap_or(0.0);
                    if (want - got).abs() > 0.002 {
                        return Err(format!("ndcg 写 {:.3}，复算 {:.3}", want, got));
                    }
                    said.push(format!("ndcg {:.3}", got));
                }
                if said.is_empty() {
                    return Err("metrics 里没有可复算的指标".into());
                }
                Ok(format!("复算 {}", said.join(" / ")))
            } else {
                let band = c.get("band").and_then(Value::as_str).unwrap_or("");
                let arr = r
                    .get("bands")
                    .and_then(|b| b.get(band))
                    .and_then(Value::as_array)
                    .ok_or_else(|| format!("判分结果里没有「{}」档", band))?;
                let h = arr.first().and_then(Value::as_u64).unwrap_or(0) as f64;
                let t = arr.get(1).and_then(Value::as_u64).unwrap_or(0) as f64;
                let wh = num(&m, "hits");
                let wt = num(&m, "total");
                if wh.is_none() || wt.is_none() {
                    return Err("band 类要给 hits 与 total".into());
                }
                if (h - wh.unwrap()).abs() > 0.01 || (t - wt.unwrap()).abs() > 0.01 {
                    return Err(format!(
                        "「{}」档写 {:.0}/{:.0}，复算 {:.0}/{:.0}",
                        band,
                        wh.unwrap(),
                        wt.unwrap(),
                        h,
                        t
                    ));
                }
                Ok(format!("复算「{}」档 {:.0}/{:.0}", band, h, t))
            }
        }
        // 假题这一维（硬拒答 / 软信号）：只有 114 口径的答案单才判得出来，
        // 所以这个 kind 自己把 qset 钉死——别让一份 100 题的成绩单冒充「0 道拒答」。
        // 硬拒答 = 假题总数 - 给了条目的那些；软信号 = 库自己标 lvl=2 的那些。
        "absent" => {
            let txt = fs::read_to_string(&path).map_err(|e| format!("读不了 {}：{}", src, e))?;
            let ans = score::load_answers(&txt)?;
            let qset = c.get("qset").and_then(Value::as_u64).unwrap_or(114) as usize;
            if qset < 114 {
                return Err("absent 类要 qset >= 114：假题只在 114 口径里判".into());
            }
            let r = score::grade(&bank::questions(), &bank::absents(), &ans, qset)?;
            let total = r.get("absent_total").and_then(Value::as_f64).unwrap_or(0.0);
            if total <= 0.0 {
                return Err(format!("{} 里没有假题行（做了 0 道假题）", src));
            }
            let answered = r.get("absent_answered").and_then(Value::as_f64).unwrap_or(0.0);
            let mut said = Vec::new();
            for (k, got) in [("total", total), ("rejected", total - answered)] {
                if let Some(want) = num(&m, k) {
                    if (want - got).abs() > 0.01 {
                        return Err(format!("{} 写 {:.0}，复算 {:.0}", k, want, got));
                    }
                    said.push(format!("{} {:.0}", k, got));
                }
            }
            if let Some(want) = num(&m, "low") {
                let got = r.get("absent_low").and_then(Value::as_f64).unwrap_or(0.0);
                if (want - got).abs() > 0.01 {
                    return Err(format!("low 写 {:.0}，复算 {:.0}", want, got));
                }
                said.push(format!("low {:.0}", got));
            }
            if said.is_empty() {
                return Err("absent 类要给 total / rejected / low".into());
            }
            Ok(format!("复算 {}", said.join(" / ")))
        }
        "unique" => {
            // 字面唯一性：独占片段越多，题越像送分。这里只认 unique 自己算的那套数。
            let p = root.join(src);
            let got = crate::unique::metrics(p.to_str().ok_or("路径不是 UTF-8")?)?;
            let obj = m.as_object().ok_or("unique 类要给 metrics 对象")?;
            let mut said = Vec::new();
            for (k, want) in obj {
                let w = want.as_f64().ok_or_else(|| format!("{} 不是数字", k))?;
                match got.get(k) {
                    Some(g) => {
                        let tol = if k == "rest_at1" { 0.06 } else { 0.01 };
                        if (w - g).abs() > tol {
                            return Err(format!("{} 写 {:.1}，复算 {:.1}", k, w, g));
                        }
                        said.push(format!("{} {:.1}", k, g));
                    }
                    None => return Err(format!("不认识的指标 {}（只认 any/any_hit/strict/strict_hit/rest_n/rest_at1）", k)),
                }
            }
            if said.is_empty() {
                return Err("unique 类要给至少一个指标".into());
            }
            Ok(format!("复算 {}", said.join(" / ")))
        }
        "det" => {
            let txt = fs::read_to_string(&path).map_err(|e| format!("读不了 {}：{}", src, e))?;
            let v: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", src, e))?;
            let runs = v
                .get("runs")
                .and_then(Value::as_array)
                .ok_or_else(|| format!("{} 里没有 runs 数组", src))?;
            if let Some(want) = num(&m, "runs") {
                if runs.len() as f64 != want {
                    return Err(format!("写 {} 遍，文件里 {} 遍", want, runs.len()));
                }
            }
            if runs.len() < 2 {
                return Err("少于两遍，谈不上稳不稳".into());
            }
            let key = |r: &Value, k: &str| r.get(k).and_then(Value::as_f64).unwrap_or(-1.0);
            let first = runs[0].clone();
            for (i, r) in runs.iter().enumerate().skip(1) {
                for k in ["hit@1", "hit@3", "hit@5", "mrr@5"] {
                    if (key(r, k) - key(&first, k)).abs() > 1e-9 {
                        return Err(format!("第 {} 遍 {} 是 {}，第 1 遍是 {}", i + 1, k, key(r, k), key(&first, k)));
                    }
                }
            }
            Ok(format!(
                "{} 遍逐遍一致（@1 {:.0} / mrr {:.3}）",
                runs.len(),
                key(&first, "hit@1"),
                key(&first, "mrr@5")
            ))
        }
        "lines" => {
            let n = read_lines_count(&path)?;
            match num(&m, "lines") {
                Some(w) if (n as f64 - w).abs() > 0.01 => {
                    Err(format!("写 {:.0} 行，文件里 {} 行", w, n))
                }
                Some(_) => Ok(format!("数出 {} 行", n)),
                None => Err("lines 类要给 lines".into()),
            }
        }
        "bytes" => {
            let n = fs::metadata(&path)
                .map_err(|e| format!("读不了 {}：{}", src, e))?
                .len();
            match num(&m, "bytes") {
                Some(w) if (n as f64 - w).abs() > 0.5 => Err(format!("写 {:.0} 字节，文件 {} 字节", w, n)),
                Some(_) => Ok(format!("量出 {} 字节", n)),
                None => Err("bytes 类要给 bytes".into()),
            }
        }
        "ratio" => {
            let basis = c.get("basis").and_then(Value::as_str).unwrap_or("");
            if basis.trim().is_empty() {
                return Err("ratio 类要给 basis：分子分母是从哪里数出来的".into());
            }
            match (num(&m, "num"), num(&m, "den"), num(&m, "pct")) {
                (Some(n), Some(d), Some(p)) => {
                    if d <= 0.0 {
                        return Err("分母是 0".into());
                    }
                    let got = round1(n / d * 100.0);
                    if (got - p).abs() > 0.06 {
                        return Err(format!("写 {:.1}%，{} / {} = {:.1}%", p, n, d, got));
                    }
                    Ok(format!("{:.0}/{:.0} = {:.1}%", n, d, got))
                }
                _ => Err("ratio 类要给 num、den、pct".into()),
            }
        }
        // 门限曲线的「拒答那一半」：floor 是一条分数门槛，拒 = 该题 top1 < floor。
        // 所以只要手里有一份逐题 top1 分数（refuse_scores.json 的 rows[0]），整条曲线离线就能反算，
        // 不必再起一个库重跑——这一半结论以前只能人工写。
        "floor" => {
            let txt = fs::read_to_string(&path).map_err(|e| format!("读不了 {}：{}", src, e))?;
            let v: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", src, e))?;
            let row = v
                .get("rows")
                .and_then(Value::as_array)
                .and_then(|a| a.first())
                .ok_or_else(|| format!("{} 里没有 rows[0]", src))?;
            let table = |k: &str| -> Result<serde_json::Map<String, Value>, String> {
                row.get(k)
                    .and_then(Value::as_object)
                    .cloned()
                    .ok_or_else(|| format!("{} 的 rows[0] 里没有 {}（逐题 top1 分数表）", src, k))
            };
            let fake = table("fake_top1")?;
            let real = table("real_top1")?;
            let arr = |k: &str| -> Vec<f64> {
                m.get(k)
                    .and_then(Value::as_array)
                    .map(|a| a.iter().filter_map(Value::as_f64).collect())
                    .unwrap_or_default()
            };
            let (floors, wf, wr) = (arr("floors"), arr("fake_refused"), arr("real_refused"));
            if floors.is_empty() || wf.len() != floors.len() || wr.len() != floors.len() {
                return Err("floor 类要给 floors / fake_refused / real_refused，三个数组一样长".into());
            }
            // 门槛是开区间：top1 正好等于 floor 时不算拒（接口那边也是「低于」才不给）
            let count = |tbl: &serde_json::Map<String, Value>, f: f64| -> usize {
                tbl.values().filter(|x| x.as_f64().map(|s| s < f).unwrap_or(false)).count()
            };
            let mut said = Vec::new();
            for (i, f) in floors.iter().enumerate() {
                let (gf, gr) = (count(&fake, *f) as f64, count(&real, *f) as f64);
                if (gf - wf[i]).abs() > 0.01 {
                    return Err(format!("floor {:.2}：假题写拒 {:.0}，复算 {:.0}", f, wf[i], gf));
                }
                if (gr - wr[i]).abs() > 0.01 {
                    return Err(format!("floor {:.2}：真题写误拒 {:.0}，复算 {:.0}", f, wr[i], gr));
                }
                said.push(format!("{:.2} 拒 {:.0}/误拒 {:.0}", f, gf, gr));
            }
            // 过关名单：某一档还没被拒的假题，一个字都不许换（换一道就说明分数或题变了）
            if let Some(want) = m.get("pass_at").and_then(Value::as_f64) {
                let mut ids: Vec<String> = fake
                    .iter()
                    .filter(|(_, s)| s.as_f64().map(|x| x >= want).unwrap_or(false))
                    .map(|(k, _)| k.clone())
                    .collect();
                ids.sort();
                let mut want_ids: Vec<String> = m
                    .get("pass_ids")
                    .and_then(Value::as_array)
                    .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                    .unwrap_or_default();
                want_ids.sort();
                if ids != want_ids {
                    return Err(format!("floor {:.2} 过关写 {}，复算 {}", want, want_ids.join(" "), ids.join(" ")));
                }
                said.push(format!("{:.2} 过关 {}", want, ids.join(" ")));
            }
            Ok(format!("复算 {}", said.join(" / ")))
        }
        // 分数能不能分真假：AUC 只跟两张逐题 top1 分数表有关，同样离线可算。
        // C-074 里的「0.639」「真假交错」这半个说法以前只能人工，这里把它变成机器守卫。
        "auc" => {
            let txt = fs::read_to_string(&path).map_err(|e| format!("读不了 {}：{}", src, e))?;
            let v: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", src, e))?;
            let row = v
                .get("rows")
                .and_then(Value::as_array)
                .and_then(|a| a.first())
                .ok_or_else(|| format!("{} 里没有 rows[0]", src))?;
            let table = |k: &str| -> Result<serde_json::Map<String, Value>, String> {
                row.get(k)
                    .and_then(Value::as_object)
                    .cloned()
                    .ok_or_else(|| format!("{} 的 rows[0] 里没有 {}（逐题 top1 分数表）", src, k))
            };
            let fake = table("fake_top1")?;
            let real = table("real_top1")?;
            let vals = |tb: &serde_json::Map<String, Value>| -> Vec<f64> {
                tb.values().filter_map(Value::as_f64).collect()
            };
            let (rv, fv) = (vals(&real), vals(&fake));
            if rv.is_empty() || fv.is_empty() {
                return Err(format!("{} 里真假两侧至少各要一道题", src));
            }
            // P(真题 top1 > 假题 top1)，并列算一半——与 tools\拒答分数.py 的 auc() 同一口径
            let mut wins = 0.0f64;
            for r in &rv {
                for f in &fv {
                    if r > f {
                        wins += 1.0;
                    } else if (r - f).abs() < 1e-12 {
                        wins += 0.5;
                    }
                }
            }
            let auc = wins / (rv.len() as f64 * fv.len() as f64);
            let mut said = Vec::new();
            if let Some(want) = num(&m, "auc") {
                if (want - auc).abs() > 0.0015 {
                    return Err(format!("auc 写 {:.3}，复算 {:.3}", want, auc));
                }
                said.push(format!("auc {:.3}", auc));
            }
            let mm = |k: &str, want: f64, got: f64| -> Result<(), String> {
                if (want - got).abs() > 0.0015 {
                    Err(format!("{} 写 {:.3}，复算 {:.3}", k, want, got))
                } else {
                    Ok(())
                }
            };
            let ext = |name: &str, v: &[f64], f: fn(&[f64]) -> f64| -> Result<Option<String>, String> {
                match num(&m, name) {
                    Some(want) => {
                        let got = f(v);
                        mm(name, want, got)?;
                        Ok(Some(format!("{} {:.3}", name, got)))
                    }
                    None => Ok(None),
                }
            };
            let hi = |v: &[f64]| v.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
            let lo = |v: &[f64]| v.iter().cloned().fold(f64::INFINITY, f64::min);
            for s in [
                ext("fake_max", &fv, hi)?,
                ext("fake_min", &fv, lo)?,
                ext("real_max", &rv, hi)?,
                ext("real_min", &rv, lo)?,
            ]
            .into_iter()
            .flatten()
            {
                said.push(s);
            }
            if said.is_empty() {
                return Err("auc 类要给 auc（可另给 fake_max / fake_min / real_max / real_min）".into());
            }
            Ok(format!("复算 {}", said.join(" / ")))
        }
        // 五个信号各算一次 AUC：C-075 说的「count 反向 0.669 最好」以前只能人工跑
        // tools\拒答分数.py --multi。逐题信号都躺在 refuse_sig.json 的 rows[0] 里，能离线重算。
        // 但 top2 / gap 只在「命中两条以上」的题上有值，分母比 top1 小——这里连分母一起查，
        // 否则「五个 AUC 摆一桌」等于把 94/13 和 100/14 混着比。
        "sig" => {
            let txt = fs::read_to_string(&path).map_err(|e| format!("读不了 {}：{}", src, e))?;
            let v: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", src, e))?;
            let row = v
                .get("rows")
                .and_then(Value::as_array)
                .and_then(|a| a.first())
                .ok_or_else(|| format!("{} 里没有 rows[0]", src))?;
            let fake = row
                .get("fake_sig")
                .and_then(Value::as_object)
                .ok_or_else(|| format!("{} 的 rows[0] 里没有 fake_sig（逐题五信号）", src))?;
            let real = row
                .get("real_sig")
                .and_then(Value::as_object)
                .ok_or_else(|| format!("{} 的 rows[0] 里没有 real_sig（逐题五信号）", src))?;
            let pick = |tb: &serde_json::Map<String, Value>, s: &str| -> Vec<f64> {
                tb.values()
                    .filter_map(|q| q.get(s))
                    .filter_map(Value::as_f64)
                    .collect()
            };
            let mut auc: BTreeMap<String, (f64, usize, usize)> = BTreeMap::new();
            for s in ["top1", "top2", "mean", "gap", "count"] {
                let (rv, fv) = (pick(real, s), pick(fake, s));
                if rv.is_empty() || fv.is_empty() {
                    return Err(format!("{} 里 {} 这个信号真假两侧不全", src, s));
                }
                if let Some(n) = m.get("n").and_then(|x| x.get(s)).and_then(Value::as_array) {
                    let want: Vec<f64> = n.iter().filter_map(Value::as_f64).collect();
                    if want.len() != 2
                        || (want[0] - rv.len() as f64).abs() > 0.01
                        || (want[1] - fv.len() as f64).abs() > 0.01
                    {
                        return Err(format!(
                            "{} 的分母写 {:.0}/{:.0}，实际有值的是 {}/{} 道",
                            s,
                            want.first().copied().unwrap_or(-1.0),
                            want.get(1).copied().unwrap_or(-1.0),
                            rv.len(),
                            fv.len()
                        ));
                    }
                }
                let mut wins = 0.0f64;
                for r in &rv {
                    for f in &fv {
                        if r > f {
                            wins += 1.0;
                        } else if (r - f).abs() < 1e-12 {
                            wins += 0.5;
                        }
                    }
                }
                let a = wins / (rv.len() as f64 * fv.len() as f64);
                auc.insert(s.to_string(), (a, rv.len(), fv.len()));
            }
            let mut said = Vec::new();
            for (s, (a, _, _)) in &auc {
                if let Some(want) = m.get("signals").and_then(|x| x.get(s)).and_then(Value::as_f64) {
                    if (want - a).abs() > 0.0015 {
                        return Err(format!("{} 写 {:.3}，复算 {:.3}", s, want, a));
                    }
                    said.push(format!("{} {:.3}", s, a));
                }
            }
            if said.is_empty() {
                return Err("sig 类要给 signals：五个信号各一条 AUC".into());
            }
            // 「哪个信号最能分真假」按离 0.5 最远算：count 是反向的（假题命中条数反而多）
            let rev = |a: f64| if a >= 0.5 { a } else { 1.0 - a };
            let mut best = (String::new(), 0.0f64);
            for (s, (a, _, _)) in &auc {
                let r = rev(*a);
                if r > best.1 {
                    best = (s.clone(), r);
                }
            }
            if let Some(want) = m.get("best").and_then(Value::as_str) {
                if want != best.0 {
                    return Err(format!(
                        "写最好的是 {}，实际离 0.5 最远的是 {}（反向 {:.3}）",
                        want, best.0, best.1
                    ));
                }
            }
            if let Some(want) = num(&m, "best_rev") {
                if (want - best.1).abs() > 0.0015 {
                    return Err(format!("最好那个信号反向 AUC 写 {:.3}，复算 {:.3}", want, best.1));
                }
            }
            // 「最好的也只比 top1 高三个百分点」这句话本身也要能算：差值写成 metrics 才守得住
            if let (Some(want), Some((t1, _, _))) = (num(&m, "over_top1"), auc.get("top1")) {
                let got = best.1 - t1;
                if (want - got).abs() > 0.0015 {
                    return Err(format!("「最好比 top1 高多少」写 {:.3}，复算 {:.3}", want, got));
                }
            }
            Ok(format!(
                "{} 条信号复算 {}，最能分真假的是 {}（反向 {:.3}）",
                said.len(),
                said.join(" / "),
                best.0,
                best.1
            ))
        }
        // 假题按「凭什么算假」分层之后，曲线先拒谁：C-072 那句「none 类 0.35 起全拒、
        // attr 类到 0.50 还放过 3 道」全在 refuse_scan.json 与 fake_kind.json 两份文件里，
        // 分类是人判的，但「谁先被拒」是数的。
        "strat" => {
            let txt = fs::read_to_string(&path).map_err(|e| format!("读不了 {}：{}", src, e))?;
            let v: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", src, e))?;
            let mut rows: Vec<&Value> = v
                .get("rows")
                .and_then(Value::as_array)
                .map(|a| a.iter().collect())
                .ok_or_else(|| format!("{} 里没有 rows 数组", src))?;
            let fl = |r: &Value| r.get("floor").and_then(Value::as_f64).unwrap_or(-1.0);
            if rows.iter().any(|r| fl(r) < 0.0) {
                return Err(format!("{} 里有档位没写 floor", src));
            }
            rows.sort_by(|a, b| fl(a).partial_cmp(&fl(b)).unwrap_or(std::cmp::Ordering::Equal));
            let passed = |r: &Value, id: &str| -> bool {
                r.get("fake_pass_ids")
                    .and_then(Value::as_array)
                    .map(|a| a.iter().filter_map(Value::as_str).any(|x| x == id))
                    .unwrap_or(false)
            };
            let kinds_rel = m
                .get("kinds")
                .and_then(Value::as_str)
                .ok_or_else(|| "strat 类要给 kinds：分类文件路径（每道假题属于哪一类）".to_string())?
                .to_string();
            let ktxt = fs::read_to_string(root.join(&kinds_rel))
                .map_err(|e| format!("读不了 {}：{}", kinds_rel, e))?;
            let kv: Value =
                serde_json::from_str(&ktxt).map_err(|e| format!("{} 不是合法 JSON：{}", kinds_rel, e))?;
            let items = kv
                .get("items")
                .and_then(Value::as_array)
                .ok_or_else(|| format!("{} 里没有 items 数组", kinds_rel))?;
            let mut g: BTreeMap<String, Vec<String>> = BTreeMap::new();
            for it in items {
                let id = it
                    .get("id")
                    .and_then(Value::as_str)
                    .ok_or_else(|| format!("{} 里有条目缺 id", kinds_rel))?;
                let k = it
                    .get("kind")
                    .and_then(Value::as_str)
                    .ok_or_else(|| format!("{} 里 {} 缺 kind", kinds_rel, id))?;
                g.entry(k.to_string()).or_default().push(id.to_string());
            }
            let classes = m
                .get("classes")
                .and_then(Value::as_object)
                .ok_or_else(|| "strat 类要给 classes：每类几道、第几档全拒、最后一档还剩谁".to_string())?;
            if classes.is_empty() {
                return Err("strat 类的 classes 不能是空的".into());
            }
            let top = rows.last().map(|r| fl(r)).unwrap_or(0.0);
            let mut said = Vec::new();
            for (k, want) in classes {
                let mut ids = g
                    .get(k)
                    .cloned()
                    .ok_or_else(|| format!("{} 里没有 {} 这一类", kinds_rel, k))?;
                ids.sort();
                if let Some(n) = want.get("n").and_then(Value::as_f64) {
                    if (n - ids.len() as f64).abs() > 0.01 {
                        return Err(format!("{} 类写 {} 道，分类文件里是 {} 道", k, n, ids.len()));
                    }
                }
                // 第一档「这一类的题一道不剩」
                let all_at = rows
                    .iter()
                    .find(|r| ids.iter().all(|id| !passed(r, id)))
                    .map(|r| fl(r));
                let left: Vec<String> = match rows.last() {
                    Some(last) => ids.iter().filter(|id| passed(last, id)).cloned().collect(),
                    None => Vec::new(),
                };
                match want.get("first_all_refused_at") {
                    Some(Value::Null) => {
                        if let Some(f) = all_at {
                            return Err(format!("{} 类写「一直没全拒」，实际在 {:.2} 档就全拒了", k, f));
                        }
                    }
                    Some(other) => {
                        let expect = other.as_f64().unwrap_or(-1.0);
                        match all_at {
                            Some(f) if (f - expect).abs() < 0.001 => {}
                            Some(f) => {
                                return Err(format!(
                                    "{} 类写「{:.2} 档全拒」，实际是 {:.2} 档",
                                    k, expect, f
                                ))
                            }
                            None => {
                                return Err(format!(
                                    "{} 类写「{:.2} 档全拒」，实际到 {:.2} 档还留着 {}",
                                    k,
                                    expect,
                                    top,
                                    left.join(",")
                                ))
                            }
                        }
                    }
                    None => {}
                }
                if let Some(arr) = want.get("left_at_max").and_then(Value::as_array) {
                    let w: Vec<&str> = arr.iter().filter_map(Value::as_str).collect();
                    if w != left.iter().map(String::as_str).collect::<Vec<_>>() {
                        return Err(format!(
                            "{:.2} 档 {} 类还剩「{}」，复算是「{}」",
                            top,
                            k,
                            if w.is_empty() { "（无）".to_string() } else { w.join(",") },
                            if left.is_empty() { "（无）".to_string() } else { left.join(",") }
                        ));
                    }
                }
                said.push(format!("{} {}/{}（{}）", k, ids.len() - left.len(), ids.len(), k));
            }
            // 最高那一档一共拒了几道、各类各贡献几道
            if let Some(want) = m.get("refused_at_top").and_then(Value::as_object) {
                let mut got: BTreeMap<String, f64> = BTreeMap::new();
                let mut total = 0.0;
                for (k, ids) in &g {
                    let n = match rows.last() {
                        Some(last) => ids.iter().filter(|id| !passed(last, id)).count() as f64,
                        None => 0.0,
                    };
                    total += n;
                    got.insert(k.clone(), n);
                }
                if let Some(w) = want.get("total").and_then(Value::as_f64) {
                    if (w - total).abs() > 0.01 {
                        return Err(format!("{:.2} 档一共拒 {:.0} 道，复算是 {:.0} 道", top, w, total));
                    }
                }
                for (k, wv) in want {
                    if k == "total" {
                        continue;
                    }
                    let gv = got.get(k).copied().unwrap_or(0.0);
                    if let Some(f) = wv.as_f64() {
                        if (f - gv).abs() > 0.01 {
                            return Err(format!(
                                "{:.2} 档 {} 类拒 {:.0} 道，复算是 {:.0} 道",
                                top, k, f, gv
                            ));
                        }
                    }
                }
            }
            Ok(format!("分 {} 类逐档复算（最高档 {:.2}）：{}", classes.len(), top, said.join(" / ")))
        }
        // 假题的「首拒档位可预测」：每题只给一个最高分，八档门槛里最先高过它的那档，
        // 它就该在那档被拒。扫描文件每档都留了 pass 名单，「实际首拒档」也是现成的。
        // C-074 的后半句就是它——不用重跑，两份文件摆着就能复算。
        "predict" => {
            let load = |rel: &str| -> Result<Value, String> {
                let p = root.join(rel);
                let txt = fs::read_to_string(&p).map_err(|e| format!("读不了 {}：{}", rel, e))?;
                serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", rel, e))
            };
            let sv = load(src)?;
            let top = sv
                .get("rows")
                .and_then(Value::as_array)
                .and_then(|a| a.first())
                .and_then(|r| r.get("fake_top1"))
                .and_then(Value::as_object)
                .ok_or_else(|| format!("{} 的 rows[0] 里没有 fake_top1 字典", src))?
                .clone();
            let other = m
                .get("second")
                .and_then(Value::as_str)
                .ok_or_else(|| "predict 类要给 second：扫描结果文件（每档带 floor 与 fake_pass_ids）".to_string())?
                .to_string();
            let scan = load(&other)?;
            let mut rows: Vec<&Value> = scan
                .get("rows")
                .and_then(Value::as_array)
                .map(|a| a.iter().collect())
                .ok_or_else(|| format!("{} 里没有 rows 数组", other))?;
            let fl = |r: &Value| r.get("floor").and_then(Value::as_f64).unwrap_or(-1.0);
            if rows.iter().any(|r| fl(r) < 0.0) {
                return Err(format!("{} 里有档位没写 floor", other));
            }
            rows.sort_by(|a, b| fl(a).partial_cmp(&fl(b)).unwrap_or(std::cmp::Ordering::Equal));
            let floors: Vec<f64> = rows.iter().map(|r| fl(r)).collect();
            let passed = |r: &Value, id: &str| -> bool {
                r.get("fake_pass_ids")
                    .and_then(Value::as_array)
                    .map(|a| a.iter().filter_map(Value::as_str).any(|x| x == id))
                    .unwrap_or(false)
            };
            // 实际首拒档：按 floor 从低到高，第一个把它踢出 pass 名单的那档。
            let actual = |id: &str| -> Option<f64> { rows.iter().find(|r| !passed(r, id)).map(|r| fl(r)) };
            // 预测首拒档：门槛第一次高过它的最高分，它就该被拒。
            let predict = |v: f64| -> Option<f64> { floors.iter().copied().find(|f| v < *f) };
            let label_of = |x: Option<f64>| -> String {
                match x {
                    Some(f) => format!("在 {:.2} 档被拒", f),
                    None => "八档全放过".to_string(),
                }
            };
            let mut ids: Vec<&String> = top.keys().collect();
            ids.sort();
            let mut bad: Vec<String> = Vec::new();
            let mut all_pass: Vec<String> = Vec::new();
            for id in &ids {
                let v = match top.get(id.as_str()).and_then(Value::as_f64) {
                    Some(v) => v,
                    None => return Err(format!("{} 里 {} 的最高分不是数", src, id)),
                };
                let g = predict(v);
                let a = actual(id);
                if g.is_none() {
                    all_pass.push(id.to_string());
                }
                let same = match (g, a) {
                    (None, None) => true,
                    (Some(x), Some(y)) => (x - y).abs() < 0.001,
                    _ => false,
                };
                if !same {
                    bad.push(format!("{} 最高分 {:.3}：该{}，实际{}", id, v, label_of(g), label_of(a)));
                }
            }
            if !bad.is_empty() {
                return Err(format!(
                    "{} 道里只对上 {} 道，对不上的：{}",
                    ids.len(),
                    ids.len() - bad.len(),
                    bad.join("；")
                ));
            }
            if let Some(want) = num(&m, "match") {
                if (want - ids.len() as f64).abs() > 0.01 {
                    return Err(format!(
                        "写「{} 道全对上」，八档逐题比下来是 {} 道全对上",
                        want,
                        ids.len()
                    ));
                }
            }
            if let Some(want) = m.get("all_pass").and_then(Value::as_array) {
                let w: Vec<&str> = want.iter().filter_map(Value::as_str).collect();
                if w != all_pass.iter().map(String::as_str).collect::<Vec<_>>() {
                    return Err(format!(
                        "写「八档全放过的是 {}」，实际是 {}",
                        if w.is_empty() { "（空）".to_string() } else { w.join(",") },
                        if all_pass.is_empty() { "（空）".to_string() } else { all_pass.join(",") }
                    ));
                }
            }
            Ok(format!(
                "{} 道假题的首拒档位逐题对上（{} 道八档全放过）",
                ids.len(),
                all_pass.len()
            ))
        }
        // 两条独立空库扫出来的曲线是否逐档相同：C-070 的全部内容就是这个「全同」，
        // 所以它不该挂在人工口径上——两份结果文件摆着，逐档比一遍就够了。
        "scan" => {
            let load = |rel: &str| -> Result<Vec<Value>, String> {
                let p = root.join(rel);
                let txt = fs::read_to_string(&p).map_err(|e| format!("读不了 {}：{}", rel, e))?;
                let v: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", rel, e))?;
                v.get("rows")
                    .and_then(Value::as_array)
                    .cloned()
                    .ok_or_else(|| format!("{} 里没有 rows 数组", rel))
            };
            let a = load(src)?;
            let other = m
                .get("second")
                .and_then(Value::as_str)
                .ok_or_else(|| "scan 类要给 second：第二个结果文件的路径".to_string())?
                .to_string();
            let b = load(&other)?;
            if let Some(want) = num(&m, "rows") {
                if (a.len() as f64 - want).abs() > 0.01 || (b.len() as f64 - want).abs() > 0.01 {
                    return Err(format!(
                        "写 {:.0} 档，{} 是 {} 档、{} 是 {} 档",
                        want,
                        src,
                        a.len(),
                        other,
                        b.len()
                    ));
                }
            }
            if a.len() != b.len() {
                return Err(format!("{} 有 {} 档，{} 有 {} 档，档数都不一样", src, a.len(), other, b.len()));
            }
            let fields: Vec<String> = m
                .get("compare")
                .and_then(Value::as_array)
                .map(|x| x.iter().filter_map(|s| s.as_str().map(String::from)).collect())
                .unwrap_or_else(|| {
                    ["floor", "fake_refused", "real_missed", "real_hit3", "fake_pass_ids"]
                        .iter()
                        .map(|s| s.to_string())
                        .collect()
                });
            if fields.is_empty() {
                return Err("scan 类的 compare 不能是空数组".into());
            }
            for (i, (ra, rb)) in a.iter().zip(b.iter()).enumerate() {
                let fl = ra.get("floor").and_then(Value::as_f64).unwrap_or(-1.0);
                for k in &fields {
                    let ga = ra.get(k).cloned().unwrap_or(Value::Null);
                    let gb = rb.get(k).cloned().unwrap_or(Value::Null);
                    if ga != gb {
                        return Err(format!(
                            "第 {} 档（floor {:.2}）的 {}：{} 是 {}，{} 是 {}",
                            i + 1,
                            fl,
                            k,
                            src,
                            ga,
                            other,
                            gb
                        ));
                    }
                }
            }
            Ok(format!("{}/{} 档在 {} 个字段上逐档相同", a.len(), a.len(), fields.len()))
        }
        // 重建一致：七次独立建库的逐题名次摆在一起，C-054 那句「98 道名次一次没动、
        // 只有 S01 与 A01 会动、@1 落在 71 与 72 之间」就是把这七份成绩单逐题比出来的。
        // 以前要 python tools\重建一致.py，现在 mbench claims 自己比。
        "runs" => {
            let dir = m.get("dir").and_then(Value::as_str).unwrap_or("bench/results").to_string();
            let files: Vec<String> = m
                .get("files")
                .and_then(Value::as_array)
                .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                .unwrap_or_default();
            if files.is_empty() {
                return Err("runs 类要给 files：要比的几份成绩单".into());
            }
            let mut at1s: Vec<f64> = Vec::new();
            let mut at3s: Vec<f64> = Vec::new();
            let mut at5s: Vec<f64> = Vec::new();
            let mut ranks: BTreeMap<String, Vec<i64>> = BTreeMap::new();
            for f in &files {
                let rel = under(&dir, &f);
                let txt = fs::read_to_string(root.join(&rel)).map_err(|e| format!("读不了 {}：{}", rel, e))?;
                let v: Value =
                    serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", rel, e))?;
                let sm = v
                    .get("summary")
                    .and_then(|s| s.get("http"))
                    .ok_or_else(|| format!("{} 里没有 summary.http", rel))?;
                at1s.push(sm.get("hit@1").and_then(Value::as_f64).ok_or_else(|| format!("{} 缺 hit@1", rel))?);
                at3s.push(sm.get("hit@3").and_then(Value::as_f64).ok_or_else(|| format!("{} 缺 hit@3", rel))?);
                at5s.push(sm.get("hit@5").and_then(Value::as_f64).ok_or_else(|| format!("{} 缺 hit@5", rel))?);
                let det = v
                    .get("detail")
                    .and_then(|d| d.get("http"))
                    .and_then(Value::as_array)
                    .ok_or_else(|| format!("{} 里没有 detail.http", rel))?;
                for r in det {
                    let id = r.get("id").and_then(Value::as_str).unwrap_or("").to_string();
                    let rk = r
                        .get("rank")
                        .and_then(Value::as_i64)
                        .ok_or_else(|| format!("{} 里 {} 没有 rank", rel, id))?;
                    ranks.entry(id).or_default().push(rk);
                }
            }
            let short: Vec<String> = ranks
                .iter()
                .filter(|(_, v)| v.len() != files.len())
                .map(|(k, _)| k.clone())
                .collect();
            if !short.is_empty() {
                return Err(format!(
                    "{} 这份里有的题不是每份成绩单都在：{}",
                    files.len(),
                    short.join(",")
                ));
            }
            let minv = |v: &[f64]| v.iter().cloned().fold(f64::INFINITY, f64::min);
            let maxv = |v: &[f64]| v.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
            let (a1min, a1max) = (minv(&at1s), maxv(&at1s));
            let (a3min, a3max) = (minv(&at3s), maxv(&at3s));
            if (minv(&at5s) - maxv(&at5s)).abs() > 0.01 {
                return Err(format!(
                    "@5 在几份成绩单里不一样：{:.0} 到 {:.0}（说法是「@5 恒定」）",
                    minv(&at5s),
                    maxv(&at5s)
                ));
            }
            let a5all = minv(&at5s);
            let moved: Vec<String> = ranks
                .iter()
                .filter(|(_, v)| {
                    let lo = v.iter().min().cloned().unwrap_or(0);
                    let hi = v.iter().max().cloned().unwrap_or(0);
                    lo != hi
                })
                .map(|(k, _)| k.clone())
                .collect();
            let mut said = Vec::new();
            if let Some(w) = num(&m, "runs") {
                if (w - files.len() as f64).abs() > 0.01 {
                    return Err(format!("写 {} 次建库，files 里是 {} 份", w, files.len()));
                }
            }
            if let Some(w) = num(&m, "n") {
                if (w - ranks.len() as f64).abs() > 0.01 {
                    return Err(format!("写 {} 道题，几份成绩单里是 {} 道", w, ranks.len()));
                }
            }
            for (k, w, got) in [
                ("at1_min", num(&m, "at1_min"), a1min),
                ("at1_max", num(&m, "at1_max"), a1max),
                ("at3_min", num(&m, "at3_min"), a3min),
                ("at3_max", num(&m, "at3_max"), a3max),
                ("at5_all", num(&m, "at5_all"), a5all),
            ] {
                if let Some(w) = w {
                    if (w - got).abs() > 0.01 {
                        return Err(format!("{} 写 {:.0}，复算 {:.0}", k, w, got));
                    }
                }
            }
            if let Some(want) = m.get("moved").and_then(Value::as_array) {
                let mut w: Vec<String> = want.iter().filter_map(|x| x.as_str().map(String::from)).collect();
                w.sort();
                if w != moved {
                    return Err(format!(
                        "名次会动的题写「{}」，复算是「{}」",
                        if w.is_empty() { "（无）".to_string() } else { w.join(",") },
                        if moved.is_empty() { "（无）".to_string() } else { moved.join(",") }
                    ));
                }
            }
            said.push(format!(
                "{} 份成绩单：@1 {:.0}–{:.0}、@3 {:.0}–{:.0}、@5 恒 {:.0}，名次会动的只有 {}（{} 道）",
                files.len(), a1min, a1max, a3min, a3max, a5all,
                if moved.is_empty() { "（无）".to_string() } else { moved.join(",") },
                ranks.len()
            ));
            Ok(said.remove(0))
        }
        // 带 needs 的多跳题：C-064 的「7 道多跳题 @1 答全 0、@3 答全 3、@5 答全 7」
        // 就是拿 questions.jsonl 的 needs 跟成绩单的 top 逐题比「要的几条是不是同时在榜」。
        "needs" => {
            let runrel = m
                .get("run")
                .and_then(Value::as_str)
                .ok_or_else(|| "needs 类要给 run：成绩单路径".to_string())?
                .to_string();
            let qrel = m.get("questions").and_then(Value::as_str).unwrap_or("bench/v2/questions.jsonl");
            let rtxt = fs::read_to_string(root.join(&runrel)).map_err(|e| format!("读不了 {}：{}", runrel, e))?;
            let rv: Value =
                serde_json::from_str(&rtxt).map_err(|e| format!("{} 不是合法 JSON：{}", runrel, e))?;
            let det = rv
                .get("detail")
                .and_then(|d| d.get("http"))
                .and_then(Value::as_array)
                .ok_or_else(|| format!("{} 里没有 detail.http 数组", runrel))?;
            let qs = read_jsonl(root, qrel)?;
            let mut mh = 0usize;
            let mut all1 = 0usize;
            let mut all3 = 0usize;
            let mut all5 = 0usize;
            let mut ids: Vec<String> = Vec::new();
            for q in &qs {
                let nd: Vec<String> = q
                    .get("needs")
                    .and_then(Value::as_array)
                    .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                    .unwrap_or_default();
                if nd.is_empty() {
                    continue;
                }
                let id = q.get("id").and_then(Value::as_str).unwrap_or("").to_string();
                let row = det
                    .iter()
                    .find(|r| r.get("id").and_then(Value::as_str) == Some(id.as_str()))
                    .ok_or_else(|| format!("{} 里没有 {} 这行（多跳题不能不在成绩单里）", runrel, id))?;
                let top: Vec<String> = row
                    .get("top")
                    .and_then(Value::as_array)
                    .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                    .unwrap_or_default();
                mh += 1;
                ids.push(id);
                if nd.iter().all(|x| top.iter().take(1).any(|t| t == x)) {
                    all1 += 1;
                }
                if nd.iter().all(|x| top.iter().take(3).any(|t| t == x)) {
                    all3 += 1;
                }
                if nd.iter().all(|x| top.iter().take(5).any(|t| t == x)) {
                    all5 += 1;
                }
            }
            ids.sort();
            for (k, got) in [
                ("multihop", mh as f64),
                ("all1", all1 as f64),
                ("all3", all3 as f64),
                ("all5", all5 as f64),
            ] {
                if let Some(w) = num(&m, k) {
                    if (w - got).abs() > 0.01 {
                        return Err(format!("{} 写 {:.0}，复算 {:.0}", k, w, got));
                    }
                }
            }
            if let Some(want) = m.get("ids").and_then(Value::as_array) {
                let mut w: Vec<String> = want.iter().filter_map(|x| x.as_str().map(String::from)).collect();
                w.sort();
                if w != ids {
                    return Err(format!(
                        "多跳题名单写「{}」，复算是「{}」",
                        w.join(","),
                        ids.join(",")
                    ));
                }
            }
            Ok(format!(
                "带 needs 的多跳题 {} 道（{}）：@1 答全 {}、@3 答全 {}、@5 答全 {}",
                mh,
                ids.join(","),
                all1,
                all3,
                all5
            ))
        }
        // 一旧一新共用同一金标：C-076 那两对（EX15/S02 共用 m049、EX16/S01 共用 m005）是从
        // questions.jsonl 的问句与金标算出来的（词表和 tools\金标体检.py 同一套，收窄过）；
        // EX16 的金标排第 4、更贴的 m006 排第 3、换金标后 @3 从 95 变 96，是从 gt_base.json 读的。
        // 词表与分类判据一样是人定的——机器只管「按这套词表数出来是不是这两对、名次对不对」。
        "goldpair" => {
            let qrel = m.get("questions").and_then(Value::as_str).unwrap_or("bench/v2/questions.jsonl");
            let qs = read_jsonl(root, qrel)?;
            let old_words = ["早先", "原来", "原先", "以前", "当初", "最早"];
            let new_words = ["现在", "目前", "如今", "最新"];
            let qtext = |v: &Value| v.get("q").and_then(Value::as_str).unwrap_or("").to_string();
            let idof = |v: &Value| v.get("id").and_then(Value::as_str).unwrap_or("").to_string();
            let golds = |v: &Value| -> Vec<String> {
                v.get("gold")
                    .and_then(Value::as_array)
                    .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                    .unwrap_or_default()
            };
            let mut olds: Vec<(String, Vec<String>)> = Vec::new();
            let mut news: Vec<(String, Vec<String>)> = Vec::new();
            let mut skipped = 0usize;
            for q in &qs {
                let t = qtext(q);
                let g = golds(q);
                let has_old = old_words.iter().any(|w| t.contains(w));
                let has_new = new_words.iter().any(|w| t.contains(w));
                if has_old && has_new && g.len() > 1 {
                    skipped += 1;
                } else if has_old {
                    olds.push((idof(q), g));
                } else if has_new {
                    news.push((idof(q), g));
                }
            }
            let mut pairs: Vec<(String, String, String)> = Vec::new();
            for (oid, og) in &olds {
                for (nid, ng) in &news {
                    let mut share: Vec<String> = og.iter().filter(|x| ng.contains(x)).cloned().collect();
                    share.sort();
                    share.dedup();
                    for s in share {
                        pairs.push((oid.clone(), nid.clone(), s));
                    }
                }
            }
            pairs.sort();
            let fmt_pairs = |v: &[(String, String, String)]| -> String {
                if v.is_empty() {
                    "（空）".to_string()
                } else {
                    v.iter().map(|(a, b, c)| format!("{}/{} 共用 {}", a, b, c)).collect::<Vec<_>>().join("；")
                }
            };
            if let Some(want) = m.get("pairs").and_then(Value::as_array) {
                let mut w: Vec<(String, String, String)> = want
                    .iter()
                    .filter_map(|p| {
                        let a = p.as_array()?;
                        Some((
                            a.first()?.as_str()?.to_string(),
                            a.get(1)?.as_str()?.to_string(),
                            a.get(2)?.as_str()?.to_string(),
                        ))
                    })
                    .collect();
                w.sort();
                if w != pairs {
                    return Err(format!(
                        "题对写 {} 对（{}），复算是 {} 对（{}）",
                        w.len(),
                        fmt_pairs(&w),
                        pairs.len(),
                        fmt_pairs(&pairs)
                    ));
                }
            }
            let mut said = vec![format!("题对 {} 对：{}", pairs.len(), fmt_pairs(&pairs))];
            for (k, got) in [("n_old", olds.len()), ("n_new", news.len()), ("skipped", skipped)] {
                if let Some(w) = num(&m, k) {
                    if (w - got as f64).abs() > 0.01 {
                        return Err(format!("{} 写 {:.0}，复算 {:.0}", k, w, got));
                    }
                }
            }
            if let Some(run) = m.get("run").and_then(Value::as_str) {
                let rtxt = fs::read_to_string(root.join(run)).map_err(|e| format!("读不了 {}：{}", run, e))?;
                let rv: Value =
                    serde_json::from_str(&rtxt).map_err(|e| format!("{} 不是合法 JSON：{}", run, e))?;
                let det = rv
                    .get("detail")
                    .and_then(|d| d.get("http"))
                    .and_then(Value::as_array)
                    .ok_or_else(|| format!("{} 里没有 detail.http 数组", run))?;
                let at3 = rv
                    .get("summary")
                    .and_then(|s| s.get("http"))
                    .and_then(|h| h.get("hit@3"))
                    .and_then(Value::as_f64)
                    .ok_or_else(|| format!("{} 里没有 summary.http.hit@3", run))?;
                if let Some(want) = num(&m, "at3_now") {
                    if (want - at3).abs() > 0.01 {
                        return Err(format!("当前 @3 写 {:.0}，{} 的 summary 是 {:.0}", want, run, at3));
                    }
                }
                if let Some(ret) = m.get("retarget").and_then(Value::as_object) {
                    let id = ret.get("id").and_then(Value::as_str).ok_or("retarget 缺 id")?;
                    let alt = ret.get("alt").and_then(Value::as_str).ok_or("retarget 缺 alt")?;
                    let row = det
                        .iter()
                        .find(|r| r.get("id").and_then(Value::as_str) == Some(id))
                        .ok_or_else(|| format!("{} 的 detail.http 里没有 {}", run, id))?;
                    let gold_rank = row
                        .get("rank")
                        .and_then(Value::as_f64)
                        .ok_or_else(|| format!("{} 那行没有 rank", id))?;
                    let top: Vec<String> = row
                        .get("top")
                        .and_then(Value::as_array)
                        .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                        .unwrap_or_default();
                    let alt_rank = top
                        .iter()
                        .position(|x| x == alt)
                        .map(|i| i as f64 + 1.0)
                        .ok_or_else(|| format!("{} 的前五条里没有 {}，换金标无从谈起", id, alt))?;
                    if let Some(w) = ret.get("gold_rank").and_then(Value::as_f64) {
                        if (w - gold_rank).abs() > 0.01 {
                            return Err(format!(
                                "{} 的金标名次写 {:.0}，{} 里是 {:.0}",
                                id, w, run, gold_rank
                            ));
                        }
                    }
                    if let Some(w) = ret.get("alt_rank").and_then(Value::as_f64) {
                        if (w - alt_rank).abs() > 0.01 {
                            return Err(format!(
                                "{} 的备选 {} 名次写 {:.0}，{} 的前五条里排第 {:.0}",
                                id, alt, w, run, alt_rank
                            ));
                        }
                    }
                    if let Some(w) = num(&m, "at3_if_retarget") {
                        let gain = if alt_rank <= 3.0 && gold_rank > 3.0 { 1.0 } else { 0.0 };
                        let got = at3 + gain;
                        if (w - got).abs() > 0.01 {
                            return Err(format!(
                                "换金标后 @3 写 {:.0}，复算 {:.0}（{} 金标第 {:.0}、备选 {} 第 {:.0}）",
                                w, got, id, gold_rank, alt, alt_rank
                            ));
                        }
                    }
                    said.push(format!(
                        "{} 金标第 {:.0}、备选 {} 第 {:.0}，当前 @3 {:.0}",
                        id, gold_rank, alt, alt_rank, at3
                    ));
                }
            }
            Ok(format!("复算 {}", said.join(" / ")))
        }
        // 假题「可拒性」与问句字面重合度的秩相关：C-073 的 rho 0.389、最高覆盖 0.417、
        // N10 的 0.100 全都能从 questions_absent.jsonl + corpus.jsonl + refuse_scan.json 算出来。
        // 二字词怎么切、秩并列怎么平均，与 tools\假题难度.py 逐条对齐。
        "diff" => {
            let arel = m.get("absent").and_then(Value::as_str).unwrap_or("bench/v2/questions_absent.jsonl");
            let crel = m.get("corpus").and_then(Value::as_str).unwrap_or("bench/v2/corpus.jsonl");
            let srel = m.get("scan").and_then(Value::as_str).unwrap_or("bench/results/refuse_scan.json");
            let absent = read_jsonl(root, arel)?;
            let cs = read_jsonl(root, crel)?;
            let stxt = fs::read_to_string(root.join(srel)).map_err(|e| format!("读不了 {}：{}", srel, e))?;
            let sv: Value =
                serde_json::from_str(&stxt).map_err(|e| format!("{} 不是合法 JSON：{}", srel, e))?;
            let mut rows: Vec<&Value> = sv
                .get("rows")
                .and_then(Value::as_array)
                .map(|a| a.iter().collect())
                .ok_or_else(|| format!("{} 里没有 rows 数组", srel))?;
            let fl = |r: &Value| r.get("floor").and_then(Value::as_f64).unwrap_or(-1.0);
            if rows.iter().any(|r| fl(r) < 0.0) {
                return Err(format!("{} 里有档位没写 floor", srel));
            }
            rows.sort_by(|a, b| fl(a).partial_cmp(&fl(b)).unwrap_or(std::cmp::Ordering::Equal));
            let top_floor = rows.last().map(|r| fl(r)).unwrap_or(0.0);
            let passed = |r: &Value, id: &str| -> bool {
                r.get("fake_pass_ids")
                    .and_then(Value::as_array)
                    .map(|a| a.iter().filter_map(Value::as_str).any(|x| x == id))
                    .unwrap_or(false)
            };
            let ctext: Vec<(String, String)> = cs
                .iter()
                .map(|c| {
                    let title = c.get("title").and_then(Value::as_str).unwrap_or("").to_string();
                    let content = c.get("content").and_then(Value::as_str).unwrap_or("").to_string();
                    (title, content)
                })
                .collect();
            let mut xs: Vec<f64> = Vec::new();
            let mut ys: Vec<f64> = Vec::new();
            let mut cover_of: BTreeMap<String, f64> = BTreeMap::new();
            let mut refused_of: BTreeMap<String, Option<f64>> = BTreeMap::new();
            for q in &absent {
                let id = q.get("id").and_then(Value::as_str).unwrap_or("").to_string();
                let qt = q.get("q").and_then(Value::as_str).unwrap_or("").to_string();
                let mut best = -1.0f64;
                for (title, content) in &ctext {
                    let cv = cover(&qt, &format!("{}。{}", title, content));
                    if cv > best {
                        best = cv;
                    }
                }
                let rounded = (best * 1000.0).round() / 1000.0;
                let fr = rows
                    .iter()
                    .find(|r| !passed(r, &id))
                    .map(|r| fl(r));
                xs.push(rounded);
                ys.push(fr.unwrap_or(top_floor + 0.05));
                cover_of.insert(id.clone(), rounded);
                refused_of.insert(id, fr);
            }
            let n = xs.len();
            let rho = spearman(&xs, &ys);
            let max_cover = xs.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
            let mut said = Vec::new();
            if let Some(w) = num(&m, "n") {
                if (w - n as f64).abs() > 0.01 {
                    return Err(format!("道数写 {:.0}，{} 里有 {} 道假题", w, arel, n));
                }
            }
            if let Some(w) = num(&m, "rho") {
                if (w - rho).abs() > 0.0015 {
                    return Err(format!("rho 写 {:.3}，复算 {:.3}", w, rho));
                }
                said.push(format!("rho {:.3}（{} 道）", rho, n));
            }
            if let Some(w) = num(&m, "max_cover") {
                if (w - max_cover).abs() > 0.0015 {
                    return Err(format!("最高覆盖率写 {:.3}，复算 {:.3}", w, max_cover));
                }
                said.push(format!("最高覆盖 {:.3}", max_cover));
            }
            if let Some(mc) = m.get("cover").and_then(Value::as_object) {
                for (id, wv) in mc {
                    let got = cover_of
                        .get(id)
                        .copied()
                        .ok_or_else(|| format!("{} 里没有假题 {}", arel, id))?;
                    if let Some(w) = wv.as_f64() {
                        if (w - got).abs() > 0.0015 {
                            return Err(format!("{} 的覆盖率写 {:.3}，复算 {:.3}", id, w, got));
                        }
                        said.push(format!("{} 覆盖 {:.3}", id, got));
                    }
                }
            }
            if let Some(fr) = m.get("first_refused").and_then(Value::as_object) {
                for (id, wv) in fr {
                    let got = refused_of
                        .get(id)
                        .copied()
                        .ok_or_else(|| format!("{} 里没有假题 {}", arel, id))?;
                    let (w, g) = match (wv.as_f64(), got) {
                        (Some(w), Some(g)) => (w, g),
                        (None, None) => continue,
                        (Some(w), None) => {
                            return Err(format!("{} 的首拒档位写 {:.2}，实际八档全放过", id, w))
                        }
                        (None, Some(g)) => {
                            return Err(format!("{} 写「八档全放过」，实际在 {:.2} 档就被拒", id, g))
                        }
                    };
                    if (w - g).abs() > 0.001 {
                        return Err(format!("{} 的首拒档位写 {:.2}，复算 {:.2}", id, w, g));
                    }
                    said.push(format!("{} 首拒 {:.2}", id, g));
                }
            }
            if said.is_empty() {
                return Err("diff 类要给 rho（可另给 n / max_cover / cover / first_refused）".into());
            }
            Ok(format!("复算 {}", said.join(" / ")))
        }
        // 判别力四格（C-056）：系统与基线各自对/错摆成 2×2，system=both+only_sys，
        // base=both+only_base，McNemar 精确 p 用 only_sys / only_base 当场算。
        // 另可用 alt 挂另一份同格式文件（就绪口径 discrim_ready.json）核它的四格。
        "discrim" => {
            let txt = fs::read_to_string(&path).map_err(|e| format!("读不了 {}：{}", src, e))?;
            let v: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", src, e))?;
            let counts_of = |v: &Value, rel: &str| -> Result<([u64; 4], u64), String> {
                let g = v
                    .get("grid")
                    .and_then(Value::as_object)
                    .ok_or_else(|| format!("{} 里没有 grid", rel))?;
                let mut cnt = [0u64; 4];
                let mut seen: Vec<String> = Vec::new();
                for (i, k) in ["both", "only_sys", "only_base", "neither"].iter().enumerate() {
                    let arr = g
                        .get(*k)
                        .and_then(Value::as_array)
                        .ok_or_else(|| format!("{} 的 grid 缺 {}", rel, k))?;
                    cnt[i] = arr.len() as u64;
                    for x in arr {
                        let id = x.as_str().unwrap_or("").to_string();
                        if seen.contains(&id) {
                            return Err(format!("{} 的 grid 里 {} 落在两个格子里", rel, id));
                        }
                        seen.push(id);
                    }
                }
                Ok((cnt, seen.len() as u64))
            };
            let (cnt, total) = counts_of(&v, src)?;
            let n = num(&m, "n")
                .or_else(|| v.get("n").and_then(Value::as_f64))
                .ok_or_else(|| format!("{} 没有 n", src))?;
            if (total as f64 - n).abs() > 0.01 {
                return Err(format!("四格合起来 {} 道，不是 n={:.0}", total, n));
            }
            if let Some(w) = v.get("n").and_then(Value::as_f64) {
                if (w - total as f64).abs() > 0.01 {
                    return Err(format!("{} 里写 n={:.0}，四格合起来 {} 道", src, w, total));
                }
            }
            let (both, os, ob) = (cnt[0], cnt[1], cnt[2]);
            let sys = both + os;
            let base = both + ob;
            for (key, got) in [("sys_hit", sys), ("base_hit", base)] {
                if let Some(w) = num(&m, key) {
                    if (w - got as f64).abs() > 0.01 {
                        return Err(format!("{} 写 {:.0}，四格复算 {:.0}", key, w, got));
                    }
                }
                if let Some(w) = v.get(key).and_then(Value::as_f64) {
                    if (w - got as f64).abs() > 0.01 {
                        return Err(format!("{} 里 {} 写 {:.0}，四格复算 {:.0}", src, key, w, got));
                    }
                }
            }
            let p = crate::stats::mcnemar_exact(os, ob);
            if let Some(mc) = v.get("mcnemar") {
                if let Some(w) = mc.get("b").and_then(Value::as_f64) {
                    if (w - os as f64).abs() > 0.01 {
                        return Err(format!("{} 里 mcnemar.b 写 {:.0}，only_sys 是 {}", src, w, os));
                    }
                }
                if let Some(w) = mc.get("c").and_then(Value::as_f64) {
                    if (w - ob as f64).abs() > 0.01 {
                        return Err(format!("{} 里 mcnemar.c 写 {:.0}，only_base 是 {}", src, w, ob));
                    }
                }
                if let Some(w) = mc.get("p").and_then(Value::as_f64) {
                    if (w - p).abs() > 0.0006 {
                        return Err(format!("{} 里 mcnemar.p 写 {:.4}，复算 {:.4}", src, w, p));
                    }
                }
            }
            if let Some(w) = num(&m, "mcnemar_p") {
                if (w - p).abs() > 0.0006 {
                    return Err(format!("mcnemar_p 写 {:.4}，复算 {:.4}", w, p));
                }
            }
            for (i, k) in ["both", "only_sys", "only_base", "neither"].iter().enumerate() {
                if let Some(w) = num(&m, k) {
                    if (w - cnt[i] as f64).abs() > 0.01 {
                        return Err(format!("{} 写 {:.0}，复算 {:.0}", k, w, cnt[i]));
                    }
                }
            }
            if let Some(w) = num(&m, "k") {
                let fk = v
                    .get("k")
                    .and_then(Value::as_f64)
                    .ok_or_else(|| format!("{} 里没有 k", src))?;
                if (w - fk).abs() > 0.01 {
                    return Err(format!("k 写 {:.0}，{} 里是 {:.0}", w, src, fk));
                }
            }
            let mut said = format!(
                "四格 {} / {} / {} / {} → 系统 {} 对基线 {}，McNemar p = {:.4}",
                both, os, ob, cnt[3], sys, base, p
            );
            if let Some(r) = m.get("alt").and_then(Value::as_object) {
                let file = r
                    .get("file")
                    .and_then(Value::as_str)
                    .ok_or_else(|| "discrim 的 alt 要给 file".to_string())?;
                let dir = path.parent().unwrap_or_else(|| Path::new("."));
                let txt2 = fs::read_to_string(dir.join(file)).map_err(|e| format!("读不了 {}：{}", file, e))?;
                let v2: Value = serde_json::from_str(&txt2).map_err(|e| format!("{} 不是合法 JSON：{}", file, e))?;
                let (c2, t2) = counts_of(&v2, file)?;
                if t2 != total {
                    return Err(format!("{} 四格合起来 {} 道，与 {} 的 {} 道不一样", file, t2, src, total));
                }
                for (i, k) in ["both", "only_sys", "only_base", "neither"].iter().enumerate() {
                    if let Some(w) = r.get(*k).and_then(Value::as_f64) {
                        if (w - c2[i] as f64).abs() > 0.01 {
                            return Err(format!("alt.{} 写 {:.0}，{} 里复算 {:.0}", k, w, file, c2[i]));
                        }
                    }
                }
                if let Some(w) = r.get("sys_hit").and_then(Value::as_f64) {
                    let g = c2[0] + c2[1];
                    if (w - g as f64).abs() > 0.01 {
                        return Err(format!("alt.sys_hit 写 {:.0}，{} 里复算 {}", w, file, g));
                    }
                }
                said.push_str(&format!(
                    "；{}：{} / {} / {} / {}",
                    file, c2[0], c2[1], c2[2], c2[3]
                ));
            }
            Ok(format!("复算 {}", said))
        }
        // 别名缓存隔离实验（C-060）：四份成绩单 a（灌完即测）/ b（等 90 秒）/ c（ttl=1 立刻）/ d（关 alias），
        // 核各自 hit@1、相邻两份差几道 / 差的是谁从第几到第几、b 与 d 差几道（这条通道总共值几道），
        // 并用 source（ix_cmp.json）里 a 与 b 的汇总对一遍。
        "ixcmp" => {
            let dir = m.get("dir").and_then(Value::as_str).unwrap_or("bench/results").to_string();
            let mut files: Vec<String> = m
                .get("files")
                .and_then(Value::as_array)
                .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                .unwrap_or_default();
            if files.is_empty() {
                files = vec![
                    "ix_a.json".into(),
                    "ix_b.json".into(),
                    "ix_c.json".into(),
                    "ix_d.json".into(),
                ];
            }
            if files.len() != 4 {
                return Err(format!(
                    "ixcmp 要恰好 4 份成绩单（a/b/c/d 四个空库），给了 {} 份",
                    files.len()
                ));
            }
            let mut at1s: Vec<f64> = Vec::new();
            let mut ranks: Vec<BTreeMap<String, i64>> = Vec::new();
            for f in &files {
                let rel = under(&dir, &f);
                let txt = fs::read_to_string(root.join(&rel)).map_err(|e| format!("读不了 {}：{}", rel, e))?;
                let v: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", rel, e))?;
                let a1 = v
                    .get("summary")
                    .and_then(|s| s.get("http"))
                    .and_then(|h| h.get("hit@1"))
                    .and_then(Value::as_f64)
                    .ok_or_else(|| format!("{} 缺 summary.http.hit@1", rel))?;
                at1s.push(a1);
                let det = v
                    .get("detail")
                    .and_then(|d| d.get("http"))
                    .and_then(Value::as_array)
                    .ok_or_else(|| format!("{} 缺 detail.http", rel))?;
                let mut mp = BTreeMap::new();
                for r in det {
                    let id = r.get("id").and_then(Value::as_str).unwrap_or("").to_string();
                    let rk = r
                        .get("rank")
                        .and_then(Value::as_i64)
                        .ok_or_else(|| format!("{} 里 {} 没有 rank", rel, id))?;
                    mp.insert(id, rk);
                }
                ranks.push(mp);
            }
            let diff_of = |x: &BTreeMap<String, i64>, y: &BTreeMap<String, i64>| -> Vec<(String, i64, i64)> {
                let mut ids: Vec<String> = x.keys().chain(y.keys()).cloned().collect();
                ids.sort();
                ids.dedup();
                let mut out = Vec::new();
                for id in ids {
                    let (p, q) = (x.get(&id).copied(), y.get(&id).copied());
                    if p != q {
                        out.push((id.clone(), p.unwrap_or(0), q.unwrap_or(0)));
                    }
                }
                out
            };
            let ab = diff_of(&ranks[0], &ranks[1]);
            let bc = diff_of(&ranks[1], &ranks[2]);
            let cd = diff_of(&ranks[2], &ranks[3]);
            let bd = diff_of(&ranks[1], &ranks[3]);
            let fmt_move = |v: &[(String, i64, i64)]| -> String {
                if v.is_empty() {
                    "（无）".to_string()
                } else {
                    v.iter().map(|(i, a, b)| format!("{} {}→{}", i, a, b)).collect::<Vec<_>>().join("、")
                }
            };
            for (i, k) in ["at1_cache_stale", "at1_ready", "at1_ttl1", "at1_alias_off"].iter().enumerate() {
                if let Some(w) = num(&m, k) {
                    if (w - at1s[i]).abs() > 0.01 {
                        return Err(format!("{} 写 {:.0}，复算 {:.0}", k, w, at1s[i]));
                    }
                }
            }
            for (k, got) in [("diff_ab", ab.len()), ("diff_bc", bc.len()), ("diff_cd", cd.len())] {
                if let Some(w) = num(&m, k) {
                    if (w - got as f64).abs() > 0.01 {
                        return Err(format!("{} 写 {:.0}，复算 {}", k, w, got));
                    }
                }
            }
            for (k, got) in [("flip_ab", &ab), ("flip_cd", &cd)] {
                if let Some(w) = m.get(k).and_then(Value::as_str) {
                    let g = fmt_move(got);
                    if w.trim() != g {
                        return Err(format!("{} 写「{}」，复算是「{}」", k, w.trim(), g));
                    }
                }
            }
            if let Some(w) = num(&m, "alias_net_questions") {
                if (w - bd.len() as f64).abs() > 0.01 {
                    return Err(format!(
                        "alias_net_questions 写 {:.0}，b 与 d 差 {} 道（{}）",
                        w,
                        bd.len(),
                        fmt_move(&bd)
                    ));
                }
            }
            let n0 = ranks[0].len() as f64;
            if let Some(w) = num(&m, "n") {
                if (w - n0).abs() > 0.01 {
                    return Err(format!("n 写 {:.0}，复算 {:.0}", w, n0));
                }
            }
            // source 汇总对账（ix_cmp.json 记的是 a 与 b）
            let txtc = fs::read_to_string(&path).map_err(|e| format!("读不了 {}：{}", src, e))?;
            let cv: Value = serde_json::from_str(&txtc).map_err(|e| format!("{} 不是合法 JSON：{}", src, e))?;
            for (k, got) in [("a_at1", at1s[0]), ("b_at1", at1s[1])] {
                if let Some(w) = cv.get(k).and_then(Value::as_f64) {
                    if (w - got).abs() > 0.01 {
                        return Err(format!("{} 里 {} 写 {:.0}，四份成绩单复算 {:.0}", src, k, w, got));
                    }
                }
            }
            if let Some(r) = cv.get("result") {
                if let Some(w) = r.get("n").and_then(Value::as_f64) {
                    if (w - n0).abs() > 0.01 {
                        return Err(format!("{} 的 result.n 写 {:.0}，成绩单里有 {:.0} 道", src, w, n0));
                    }
                }
                if let Some(w) = r.get("same").and_then(Value::as_f64) {
                    if (w - (n0 - ab.len() as f64)).abs() > 0.01 {
                        return Err(format!(
                            "{} 的 result.same 写 {:.0}，复算 {:.0}",
                            src,
                            w,
                            n0 - ab.len() as f64
                        ));
                    }
                }
                if let Some(arr) = r.get("diff").and_then(Value::as_array) {
                    if arr.len() != ab.len() {
                        return Err(format!("{} 的 result.diff 列了 {} 道，a 与 b 复算差 {} 道", src, arr.len(), ab.len()));
                    }
                    for (i, e) in arr.iter().enumerate() {
                        let id = e.get("id").and_then(Value::as_str).unwrap_or("");
                        if id != ab[i].0 {
                            return Err(format!("{} 的 result.diff 第 {} 条是 {}，复算第 {} 条是 {}", src, i + 1, id, i + 1, ab[i].0));
                        }
                        for (k, got) in [("a", ab[i].1), ("b", ab[i].2)] {
                            if let Some(w) = e.get(k).and_then(Value::as_f64) {
                                if (w - got as f64).abs() > 0.01 {
                                    return Err(format!("{} 的 {} 名次写 {:.0}，复算 {}", id, k, w, got));
                                }
                            }
                        }
                    }
                }
            }
            Ok(format!(
                "四份 @1 {:.0}/{:.0}/{:.0}/{:.0}；相邻差 ab {}（{}）、bc {}、cd {}（{}）；b 与 d 差 {} 道",
                at1s[0], at1s[1], at1s[2], at1s[3],
                ab.len(), fmt_move(&ab), bc.len(), cd.len(), fmt_move(&cd), bd.len()
            ))
        }
        // 零分档（C-057）：scope / count 两类 @1 全零的题（zero_bands.json 的 rows）。
        // S01 是别名缓存假失手（就绪后第 1），按 excluded 剔掉再数：剔后 7 道金标都在前三与 前五，
        // 占第一名的按 rivals[0].tags 分类（像别人的同类 / 像旧版本 / 看不出同类），全 8 行也顺手数一份。
        "zeroband" => {
            let txt = fs::read_to_string(&path).map_err(|e| format!("读不了 {}：{}", src, e))?;
            let v: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", src, e))?;
            let rows = v
                .get("rows")
                .and_then(Value::as_array)
                .ok_or_else(|| format!("{} 里没有 rows", src))?;
            let bands: Vec<String> = v
                .get("bands")
                .and_then(Value::as_array)
                .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                .unwrap_or_default();
            let excl: Vec<String> = m
                .get("excluded")
                .and_then(Value::as_array)
                .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                .unwrap_or_default();
            let cls_of = |r: &Value| -> Result<(&'static str, String), String> {
                let id = r.get("id").and_then(Value::as_str).unwrap_or("?").to_string();
                let top0 = r
                    .get("top")
                    .and_then(Value::as_array)
                    .and_then(|a| a.first())
                    .and_then(Value::as_str)
                    .unwrap_or("");
                let rs = r
                    .get("rivals")
                    .and_then(Value::as_array)
                    .ok_or_else(|| format!("{} 里 {} 没有 rivals", src, id))?;
                let first = rs
                    .first()
                    .ok_or_else(|| format!("{} 里 {} 的 rivals 是空的", src, id))?;
                let rid = first.get("id").and_then(Value::as_str).unwrap_or("");
                if rid != top0 {
                    return Err(format!(
                        "{} 里 {} 的 rivals[0] 是 {}，不是 top[0]（{}）",
                        src, id, rid, top0
                    ));
                }
                let tg = first
                    .get("tags")
                    .and_then(Value::as_array)
                    .and_then(|a| a.first())
                    .and_then(Value::as_str)
                    .unwrap_or("");
                match tg {
                    "像别人的同类" => Ok(("other", id)),
                    "像旧版本" => Ok(("stale", id)),
                    "看不出同类" => Ok(("none", id)),
                    _ => Err(format!(
                        "{} 里 {} 占第一名的标签「{}」认不出（只认 像别人的同类 / 像旧版本 / 看不出同类）",
                        src, id, tg
                    )),
                }
            };
            let mut all = [0u64; 3];
            let mut kept = [0u64; 3];
            let mut kept_n = 0u64;
            let mut top3 = 0u64;
            let mut top5 = 0u64;
            let mut seen_excl: Vec<String> = Vec::new();
            for r in rows {
                let (c, id) = cls_of(r)?;
                let b = r.get("band").and_then(Value::as_str).unwrap_or("");
                if !bands.is_empty() && !bands.iter().any(|x| x == b) {
                    return Err(format!("{} 里 {} 的 band 是 {}，不在 bands {:?} 里", src, id, b, bands));
                }
                let i = match c {
                    "other" => 0,
                    "stale" => 1,
                    _ => 2,
                };
                all[i] += 1;
                if excl.iter().any(|x| *x == id) {
                    seen_excl.push(id);
                    continue;
                }
                kept[i] += 1;
                kept_n += 1;
                if r.get("in_top3").and_then(Value::as_bool) == Some(true) {
                    top3 += 1;
                }
                if r.get("in_top5").and_then(Value::as_bool) == Some(true) {
                    top5 += 1;
                }
            }
            for e in &excl {
                if !seen_excl.iter().any(|x| x == e) {
                    return Err(format!("excluded 里写的 {} 不在 {} 的 rows 里", e, src));
                }
            }
            let checks: [(&str, Option<f64>, f64); 11] = [
                ("rows", num(&m, "rows"), rows.len() as f64),
                ("zero_n", num(&m, "zero_n"), kept_n as f64),
                ("in_top3", num(&m, "in_top3"), top3 as f64),
                ("in_top5", num(&m, "in_top5"), top5 as f64),
                ("rival_other", num(&m, "rival_other"), kept[0] as f64),
                ("rival_stale", num(&m, "rival_stale"), kept[1] as f64),
                ("rival_none", num(&m, "rival_none"), kept[2] as f64),
                ("all_other", num(&m, "all_other"), all[0] as f64),
                ("all_stale", num(&m, "all_stale"), all[1] as f64),
                ("all_none", num(&m, "all_none"), all[2] as f64),
                ("excluded", num(&m, "excluded"), excl.len() as f64),
            ];
            for (k, w, got) in checks {
                if let Some(w) = w {
                    if (w - got).abs() > 0.01 {
                        return Err(format!("{} 写 {:.0}，复算 {:.0}", k, w, got));
                    }
                }
            }
            Ok(format!(
                "{} 行；剔掉 {} 后 {} 道：前三 {} 前五 {}；占第一名 别人的同类 {} / 旧版本 {} / 看不出同类 {}（全 {} 行时 {}/{}/{}）",
                rows.len(),
                if excl.is_empty() { "（无）".to_string() } else { excl.join(",") },
                kept_n,
                top3,
                top5,
                kept[0], kept[1], kept[2],
                rows.len(), all[0], all[1], all[2]
            ))
        }
        // 最后一公里（C-058）：@1 金标不在第一的 14 道按分差排（lastmile.json 的 rows）。
        // 核 14 行、确实是按分差从小到大排、分差最小/最大、挡路者分类（旧版本 / 别人的同类 / 其余）、
        // 头三名是谁以及各差多少。
        "lastmile" => {
            let txt = fs::read_to_string(&path).map_err(|e| format!("读不了 {}：{}", src, e))?;
            let v: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", src, e))?;
            let rows = v
                .get("rows")
                .and_then(Value::as_array)
                .ok_or_else(|| format!("{} 里没有 rows", src))?;
            if rows.is_empty() {
                return Err(format!("{} 的 rows 是空的", src));
            }
            let mut diffs: Vec<f64> = Vec::new();
            let mut ids: Vec<String> = Vec::new();
            let mut cnt = [0u64; 3]; // 旧版本 / 别人的同类 / 其余
            for (i, r) in rows.iter().enumerate() {
                let id = r.get("id").and_then(Value::as_str).unwrap_or("?").to_string();
                let gap = r
                    .get("gap")
                    .and_then(Value::as_f64)
                    .ok_or_else(|| format!("{} 里 {} 没有 gap", src, id))?;
                if gap >= 0.0 {
                    return Err(format!("{} 里 {} 的 gap 是 {:.4}，不是负的（金标落后）", src, id, gap));
                }
                let d = -gap;
                if let Some(prev) = diffs.last() {
                    if d < *prev - 1e-9 {
                        return Err(format!(
                            "{} 没按分差从小到大排：第 {} 行 {} 差 {:.4}，比上一行 {:.4} 还大",
                            src,
                            i + 1,
                            id,
                            d,
                            prev
                        ));
                    }
                }
                diffs.push(d);
                ids.push(id.clone());
                let kind = r.get("rival_kind").and_then(Value::as_str).unwrap_or("");
                match kind {
                    "旧版本" => cnt[0] += 1,
                    "别人的同类" => cnt[1] += 1,
                    "别的" | "长文/话题" => cnt[2] += 1,
                    _ => {
                        return Err(format!(
                            "{} 里 {} 的 rival_kind「{}」认不出（只认 旧版本 / 别人的同类 / 别的 / 长文/话题）",
                            src, id, kind
                        ))
                    }
                }
            }
            let gmin = diffs.iter().cloned().fold(f64::INFINITY, f64::min);
            let gmax = diffs.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
            let checks: [(&str, Option<f64>, f64, f64); 6] = [
                ("rows", num(&m, "rows"), rows.len() as f64, 0.01),
                ("gap_min", num(&m, "gap_min"), gmin, 0.00015),
                ("gap_max", num(&m, "gap_max"), gmax, 0.00015),
                ("stale", num(&m, "stale"), cnt[0] as f64, 0.01),
                ("other", num(&m, "other"), cnt[1] as f64, 0.01),
                ("misc", num(&m, "misc"), cnt[2] as f64, 0.01),
            ];
            for (k, w, got, tol) in checks {
                if let Some(w) = w {
                    if (w - got).abs() > tol {
                        if tol < 0.01 {
                            return Err(format!("{} 写 {:.4}，复算 {:.4}", k, w, got));
                        }
                        return Err(format!("{} 写 {:.0}，复算 {:.0}", k, w, got));
                    }
                }
            }
            if let Some(w) = m.get("first3").and_then(Value::as_array) {
                let w: Vec<String> = w.iter().filter_map(|x| x.as_str().map(String::from)).collect();
                let g: Vec<String> = ids.iter().take(3).cloned().collect();
                if w != g {
                    return Err(format!(
                        "first3 写「{}」，复算是「{}」",
                        w.join(","),
                        g.join(",")
                    ));
                }
            }
            if let Some(fg) = m.get("first3_gaps").and_then(Value::as_object) {
                for (id, wv) in fg {
                    let w = wv.as_f64().unwrap_or(f64::NAN);
                    let pos = ids.iter().position(|x| x == id);
                    let got = match pos {
                        Some(p) => diffs[p],
                        None => return Err(format!("first3_gaps 里的 {} 不在 rows 里", id)),
                    };
                    if (w - got).abs() > 0.00015 {
                        return Err(format!("{} 的分差写 {:.4}，复算 {:.4}", id, w, got));
                    }
                }
            }
            Ok(format!(
                "{} 道按分差排出：{} 最小 {:.4}、{} 最大 {:.4}；旧版本 {} / 别人的同类 {} / 其余 {}",
                rows.len(),
                ids[0],
                gmin,
                ids.last().cloned().unwrap_or_default(),
                gmax,
                cnt[0], cnt[1], cnt[2]
            ))
        }
        // 临界筛查（C-028）：flaky_scan.json 的 rows 每行带 margin（融合分第一第二之差）与 gold_sim / peer_sim。
        // 按 margin < margin_thr 复算「贴身」名单、按 gold_sim < peer_sim 复算「字面反超」名单，
        // 与文件里的 tight / literal 对；再核那 3 道「发布那次与今天差的题」全在贴身名单里。
        "flakyscan" => {
            let txt = fs::read_to_string(&path).map_err(|e| format!("读不了 {}：{}", src, e))?;
            let v: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", src, e))?;
            let rows = v
                .get("rows")
                .and_then(Value::as_array)
                .ok_or_else(|| format!("{} 里没有 rows", src))?;
            let thr = v
                .get("margin_thr")
                .and_then(Value::as_f64)
                .ok_or_else(|| format!("{} 里没有 margin_thr", src))?;
            let n_file = v.get("n").and_then(Value::as_f64).unwrap_or(rows.len() as f64);
            if (rows.len() as f64 - n_file).abs() > 0.01 {
                return Err(format!("{} 写 n={:.0}，rows 有 {} 行", src, n_file, rows.len()));
            }
            let mut tight_calc: Vec<String> = Vec::new();
            let mut lit_calc: Vec<String> = Vec::new();
            for r in rows {
                let id = r.get("id").and_then(Value::as_str).unwrap_or("?").to_string();
                if let Some(mg) = r.get("margin").and_then(Value::as_f64) {
                    if mg < thr {
                        tight_calc.push(id.clone());
                    }
                }
                if let (Some(gs), Some(ps)) = (
                    r.get("gold_sim").and_then(Value::as_f64),
                    r.get("peer_sim").and_then(Value::as_f64),
                ) {
                    if gs < ps {
                        lit_calc.push(id);
                    }
                }
            }
            tight_calc.sort();
            lit_calc.sort();
            let get_list = |key: &str| -> Result<Vec<String>, String> {
                let mut a: Vec<String> = v
                    .get(key)
                    .and_then(Value::as_array)
                    .map(|x| x.iter().filter_map(|y| y.as_str().map(String::from)).collect())
                    .unwrap_or_default();
                if a.is_empty() {
                    return Err(format!("{} 里没有 {}", src, key));
                }
                a.sort();
                a.dedup();
                Ok(a)
            };
            let diff_ids = |a: &[String], b: &[String]| -> String {
                let mut out: Vec<String> = Vec::new();
                for x in a {
                    if !b.contains(x) {
                        out.push(format!("多了 {}", x));
                    }
                }
                for x in b {
                    if !a.contains(x) {
                        out.push(format!("少了 {}", x));
                    }
                }
                out.join("、")
            };
            let ft = get_list("tight")?;
            let fl = get_list("literal")?;
            if ft != tight_calc {
                return Err(format!(
                    "{} 的 tight 名单与按 margin < {:.2} 数出来的对不上：{}",
                    src,
                    thr,
                    diff_ids(&ft, &tight_calc)
                ));
            }
            if fl != lit_calc {
                return Err(format!(
                    "{} 的 literal 名单与按 gold_sim < peer_sim 数出来的对不上：{}",
                    src,
                    diff_ids(&fl, &lit_calc)
                ));
            }
            for (k, w) in [
                ("n", num(&m, "n")),
                ("k", num(&m, "k")),
                ("tight", num(&m, "tight")),
                ("literal", num(&m, "literal")),
            ] {
                if let Some(w) = w {
                    let got = match k {
                        "n" => n_file,
                        "k" => v.get("k").and_then(Value::as_f64).unwrap_or(f64::NAN),
                        "tight" => tight_calc.len() as f64,
                        _ => lit_calc.len() as f64,
                    };
                    if (w - got).abs() > 0.01 {
                        return Err(format!("{} 写 {:.0}，复算 {:.0}", k, w, got));
                    }
                }
            }
            if let Some(w) = num(&m, "margin_thr") {
                if (w - thr).abs() > 0.0001 {
                    return Err(format!("margin_thr 写 {:.4}，文件里是 {:.4}", w, thr));
                }
            }
            let mut diff_n = 0usize;
            if let Some(arr) = m.get("diff").and_then(Value::as_array) {
                let ids: Vec<String> = arr.iter().filter_map(|x| x.as_str().map(String::from)).collect();
                for id in &ids {
                    if !tight_calc.contains(id) {
                        return Err(format!("{} 不在贴身名单里（tight 只有 {} 道）", id, tight_calc.len()));
                    }
                }
                diff_n = ids.len();
                if let Some(w) = num(&m, "diff_n") {
                    if (w - diff_n as f64).abs() > 0.01 {
                        return Err(format!("diff_n 写 {:.0}，diff 列了 {} 道", w, diff_n));
                    }
                }
            }
            Ok(format!(
                "{} 道：贴身 {}（margin < {:.2}）、字面反超 {}；差题 {} 道全在贴身名单里",
                rows.len(),
                tight_calc.len(),
                thr,
                lit_calc.len(),
                diff_n
            ))
        }
        // 失手图谱：@3 失手几道、near/far 怎么分、P08 掉到第几、问句二字词覆盖几成
        // 对应 C-065。名次与覆盖是机器算的，人工归类（missmap_verdict）不在这里。
        "missmap" => {
            let run = m.get("run").and_then(Value::as_str).unwrap_or(src);
            let v = load_json(root, run)?;
            let det = v
                .get("detail")
                .and_then(|d| d.get("http"))
                .and_then(Value::as_array)
                .ok_or_else(|| format!("{} 里没有 detail.http 数组", src))?;
            let level = m.get("level").and_then(Value::as_f64).unwrap_or(3.0);
            let mut miss: Vec<(String, i64)> = Vec::new();
            for r in det {
                let id = r.get("id").and_then(Value::as_str).unwrap_or("?").to_string();
                let rk = r.get("rank").and_then(Value::as_i64).unwrap_or(99);
                if rk as f64 > level {
                    miss.push((id, rk));
                }
            }
            let mut ids: Vec<String> = miss.iter().map(|x| x.0.clone()).collect();
            ids.sort();
            let near = miss.iter().filter(|x| x.1 as f64 - level <= 2.0).count();
            let far = miss.len() - near;
            let crel = m.get("corpus").and_then(Value::as_str).unwrap_or("bench/v2/corpus.jsonl");
            let corpus: BTreeMap<String, String> = read_jsonl(root, crel)?
                .into_iter()
                .map(|c| {
                    (
                        c.get("id").and_then(Value::as_str).unwrap_or("").to_string(),
                        c.get("content").and_then(Value::as_str).unwrap_or("").to_string(),
                    )
                })
                .collect();
            let mut p08_rank = f64::NAN;
            let mut p08_cover = f64::NAN;
            for r in det {
                if r.get("id").and_then(Value::as_str) == Some("P08") {
                    p08_rank = r.get("rank").and_then(Value::as_i64).unwrap_or(99) as f64;
                    let q = r.get("q").and_then(Value::as_str).unwrap_or("");
                    let g = r
                        .get("gold")
                        .and_then(Value::as_array)
                        .and_then(|a| a.first())
                        .and_then(Value::as_str)
                        .unwrap_or("");
                    let c0 = cover(q, corpus.get(g).map(|s| s.as_str()).unwrap_or(""));
                    p08_cover = (c0 * 1000.0).round() / 1000.0;
                }
            }
            expect_num(&m, "miss3", miss.len() as f64, 0.01)?;
            expect_num(&m, "near", near as f64, 0.01)?;
            expect_num(&m, "far", far as f64, 0.01)?;
            expect_num(&m, "p08_rank", p08_rank, 0.01)?;
            expect_num(&m, "p08_q_cover", p08_cover, 0.002)?;
            same_list(&m, "ids", &ids)?;
            Ok(format!(
                "@{} 失手 {} 道（near {}、far {}）：{}；P08 第 {} 位、问句二字词覆盖 {:.3}",
                level,
                miss.len(),
                near,
                far,
                ids.join(","),
                p08_rank,
                p08_cover
            ))
        }
        // 同一个库只 restart 不重灌：前/后/再重启三份成绩单逐题比名次（C-055）。
        "restart" => {
            let dir = m.get("dir").and_then(Value::as_str).unwrap_or("bench/results");
            let get = |key: &str| -> Result<String, String> {
                m.get(key)
                    .and_then(Value::as_str)
                    .map(String::from)
                    .ok_or_else(|| format!("restart 类要给 {}", key))
            };
            let bf = get("before")?;
            let af = get("after")?;
            let gf = get("again")?;
            let before = load_json(root, &under(dir, &bf))?;
            let after = load_json(root, &under(dir, &af))?;
            let again = load_json(root, &under(dir, &gf))?;
            let rb = ranks_of(&before, &bf)?;
            let ra = ranks_of(&after, &af)?;
            let rg = ranks_of(&again, &gf)?;
            let moved = diff_ranks(&rb, &ra);
            let again_moved = diff_ranks(&ra, &rg);
            let (a1b, a1a) = (at1_of(&before, &bf)?, at1_of(&after, &af)?);
            let (s1b, s1a) = (
                state_num(&before, "schema").unwrap_or(f64::NAN),
                state_num(&after, "schema").unwrap_or(f64::NAN),
            );
            expect_num(&m, "at1_before", a1b, 0.01)?;
            expect_num(&m, "at1_after", a1a, 0.01)?;
            expect_num(&m, "schema_before", s1b, 0.01)?;
            expect_num(&m, "schema_after", s1a, 0.01)?;
            expect_num(&m, "moved_n", moved.len() as f64, 0.01)?;
            expect_num(&m, "again_moved_n", again_moved.len() as f64, 0.01)?;
            same_list(&m, "moved", &moved.iter().map(|x| x.0.clone()).collect::<Vec<_>>())?;
            Ok(format!(
                "重启前 @1 {}、重启后 @1 {}（schema {}→{}）；动的 {} 道：{}；再重启一次动 {} 道",
                a1b as i64,
                a1a as i64,
                s1b as i64,
                s1a as i64,
                moved.len(),
                moved_str(&moved),
                again_moved.len()
            ))
        }
        // 开跑前把 alias.ttl_s 设成 1（闸）与不设（不开闸）两份成绩单逐题比（C-062）。
        "gate" => {
            let dir = m.get("dir").and_then(Value::as_str).unwrap_or("bench/results");
            let gf = m.get("gated").and_then(Value::as_str).unwrap_or("gt_base.json");
            let uf = m.get("ungated").and_then(Value::as_str).unwrap_or("rebuild_orig.json");
            let g = load_json(root, &under(dir, &gf))?;
            let u = load_json(root, &under(dir, &uf))?;
            let diff = diff_ranks(&ranks_of(&g, gf)?, &ranks_of(&u, uf)?);
            let (a1g, a1u) = (at1_of(&g, gf)?, at1_of(&u, uf)?);
            let sg = state_num(&g, "schema").unwrap_or(f64::NAN);
            let su = state_num(&u, "schema").unwrap_or(f64::NAN);
            let eg = state_num(&g, "edges").unwrap_or(f64::NAN);
            let eu = state_num(&u, "edges").unwrap_or(f64::NAN);
            let ttl = state_num(&g, "alias_ttl_s").unwrap_or(f64::NAN);
            if (sg - su).abs() > 0.01 {
                return Err(format!("两份 schema 不一样：{} vs {}", sg, su));
            }
            if (eg - eu).abs() > 0.01 {
                return Err(format!("两份 edges 不一样：{} vs {}", eg, eu));
            }
            expect_num(&m, "at1_gated", a1g, 0.01)?;
            expect_num(&m, "at1_ungated", a1u, 0.01)?;
            expect_num(&m, "schema", sg, 0.01)?;
            expect_num(&m, "edges", eg, 0.01)?;
            expect_num(&m, "alias_ttl_s", ttl, 0.01)?;
            expect_num(&m, "moved_n", diff.len() as f64, 0.01)?;
            same_list(&m, "moved", &diff.iter().map(|x| x.0.clone()).collect::<Vec<_>>())?;
            Ok(format!(
                "闸 @1 {} vs 不开闸 {}；两边 schema {}、edges {}；闸上 alias_ttl_s={}；差异 {} 道：{}",
                a1g as i64,
                a1u as i64,
                sg as i64,
                eg as i64,
                ttl,
                diff.len(),
                moved_str(&diff)
            ))
        }
        // 四个独立重建的空库：谁在翻、翻的是哪道、m114 与 m005 谁排第一（C-027）。
        "flaky" => {
            let v = load_json(root, src)?;
            let runs = v
                .get("runs")
                .and_then(Value::as_array)
                .ok_or_else(|| format!("{} 里没有 runs", src))?;
            let mut rank_maps: Vec<BTreeMap<String, i64>> = Vec::new();
            let mut tops: Vec<Vec<String>> = Vec::new();
            let mut at1s: Vec<f64> = Vec::new();
            for r in runs {
                let f = r
                    .get("file")
                    .and_then(Value::as_str)
                    .ok_or_else(|| format!("{} 的 runs 缺 file", src))?;
                let rel = format!("bench/results/{}", f);
                let d = load_json(root, &rel)?;
                rank_maps.push(ranks_of(&d, &rel)?);
                at1s.push(at1_of(&d, &rel)?);
                let det = d
                    .get("detail")
                    .and_then(|x| x.get("http"))
                    .and_then(Value::as_array)
                    .ok_or_else(|| format!("{} 没有 detail.http", rel))?;
                let s01 = det.iter().find(|x| x.get("id").and_then(Value::as_str) == Some("S01"));
                let top: Vec<String> = s01
                    .and_then(|x| x.get("top"))
                    .and_then(Value::as_array)
                    .map(|a| a.iter().filter_map(|y| y.as_str().map(String::from)).collect())
                    .unwrap_or_default();
                tops.push(top);
            }
            let m114_first = tops.iter().filter(|t| t.first().map(|s| s.as_str()) == Some("m114")).count();
            let m005_first = tops.iter().filter(|t| t.first().map(|s| s.as_str()) == Some("m005")).count();
            let mut moved_ids: Vec<String> = Vec::new();
            if let Some(first) = rank_maps.first() {
                for (k, v0) in first {
                    if rank_maps.iter().any(|mp| mp.get(k).map(|x| x != v0).unwrap_or(false)) {
                        moved_ids.push(k.clone());
                    }
                }
            }
            moved_ids.sort();
            if let Some(wm) = v.get("moved").and_then(Value::as_object) {
                let mut fk: Vec<String> = wm.keys().cloned().collect();
                fk.sort();
                if fk != moved_ids {
                    return Err(format!(
                        "{} 里记的 moved 名单是「{}」，逐份成绩单复算是「{}」",
                        src,
                        fk.join(","),
                        moved_ids.join(",")
                    ));
                }
            }
            let mn = at1s.iter().cloned().fold(f64::INFINITY, f64::min);
            let mx = at1s.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
            expect_num(&m, "libs", runs.len() as f64, 0.01)?;
            expect_num(&m, "m114_first", m114_first as f64, 0.01)?;
            expect_num(&m, "m005_first", m005_first as f64, 0.01)?;
            expect_num(&m, "at1_range", mx - mn, 0.01)?;
            same_list(&m, "moved", &moved_ids)?;
            Ok(format!(
                "{} 个独立库：@1 {:.0}–{:.0}，S01 由 m114 第一 {} 库、m005 第一 {} 库；会动的 {} 道：{}",
                runs.len(),
                mn,
                mx,
                m114_first,
                m005_first,
                moved_ids.len(),
                moved_ids.join(",")
            ))
        }
        // 三个 policy 开关各关一次，跟「什么都不改的对照」逐题比（C-025）。
        "control" => {
            let dir = m.get("dir").and_then(Value::as_str).unwrap_or("bench/results");
            let cf = m.get("control").and_then(Value::as_str).unwrap_or("v52_114_control.json");
            let cv = load_json(root, &under(dir, &cf))?;
            let cr = ranks_of(&cv, cf)?;
            for k in ["at1", "at3", "at5"] {
                let got = sum_key(&cv, k)?;
                expect_num(&m, k, got, 0.01)?;
            }
            let off = m
                .get("off")
                .and_then(Value::as_array)
                .ok_or_else(|| "control 类要给 off 名单（关哪个键、挪几道）".to_string())?;
            let mut union: Vec<String> = Vec::new();
            let mut keys: Vec<String> = Vec::new();
            let mut notes: Vec<String> = Vec::new();
            for o in off {
                let f = o.get("file").and_then(Value::as_str).ok_or_else(|| "off 里有一项缺 file".to_string())?;
                let key = o.get("key").and_then(Value::as_str).ok_or_else(|| "off 里有一项缺 key".to_string())?;
                let d = load_json(root, &under(dir, &f))?;
                let ov = d
                    .get("env")
                    .and_then(|e| e.get("policy_overrides"))
                    .and_then(Value::as_object)
                    .ok_or_else(|| format!("{} 里没有 env.policy_overrides", f))?;
                if ov.get(key).and_then(Value::as_bool) != Some(false) {
                    return Err(format!("{} 的 policy_overrides 里 {} 不是 false（实际是 {:?}）", f, key, ov.get(key)));
                }
                let diff = diff_ranks(&cr, &ranks_of(&d, f)?);
                let want = o.get("diff").and_then(Value::as_f64).ok_or_else(|| format!("{} 的 diff 没写", f))?;
                if (want - diff.len() as f64).abs() > 0.01 {
                    return Err(format!(
                        "{} 与对照比写挪 {:.0} 道，复算 {} 道（{}）",
                        f,
                        want,
                        diff.len(),
                        moved_str(&diff)
                    ));
                }
                for x in &diff {
                    if !union.contains(&x.0) {
                        union.push(x.0.clone());
                    }
                }
                keys.push(key.to_string());
                notes.push(format!("关 {} 动 {} 道（{}）", key, diff.len(), moved_str(&diff)));
            }
            if let Some(arr) = m.get("keys").and_then(Value::as_array) {
                let mut w: Vec<String> = arr.iter().filter_map(|x| x.as_str().map(String::from)).collect();
                let mut g = keys.clone();
                w.sort();
                g.sort();
                if w != g {
                    return Err(format!("要关的键写「{}」，off 名单是「{}」", w.join(","), g.join(",")));
                }
            }
            union.sort();
            same_list(&m, "moved", &union)?;
            Ok(format!("{}；与对照比的挪动并集：{}", notes.join("；"), union.join(",")))
        }
        // 写库顺序：倒序 / 打乱 各一份跟按文件顺序那份逐题比（C-026）。
        "order" => {
            let dir = m.get("dir").and_then(Value::as_str).unwrap_or("bench/results");
            let get = |k: &str| m.get(k).and_then(Value::as_str).unwrap_or("").to_string();
            let (bf, rf, sf) = (get("base"), get("reverse"), get("shuffle"));
            if bf.is_empty() || rf.is_empty() {
                return Err("order 类要给 base 与 reverse 两个文件名".into());
            }
            let b = load_json(root, &under(dir, &bf))?;
            let r = load_json(root, &under(dir, &rf))?;
            let br = ranks_of(&b, &bf)?;
            let dr = diff_ranks(&br, &ranks_of(&r, &rf)?);
            expect_num(&m, "base_at1", at1_of(&b, &bf)?, 0.01)?;
            expect_num(&m, "reverse_at1", at1_of(&r, &rf)?, 0.01)?;
            expect_num(&m, "base_at3", sum_key(&b, "hit@3")?, 0.01)?;
            expect_num(&m, "reverse_at3", sum_key(&r, "hit@3")?, 0.01)?;
            expect_num(&m, "reverse_moved_n", dr.len() as f64, 0.01)?;
            same_list(&m, "reverse_moved", &dr.iter().map(|x| x.0.clone()).collect::<Vec<_>>())?;
            let mut sh_note = String::new();
            if !sf.is_empty() {
                let s = load_json(root, &under(dir, &sf))?;
                let ds = diff_ranks(&br, &ranks_of(&s, &sf)?);
                expect_num(&m, "shuffle_moved_n", ds.len() as f64, 0.01)?;
                sh_note = format!("打乱动 {} 道（{}）", ds.len(), moved_str(&ds));
            }
            Ok(format!(
                "倒序动 {} 道（{}），@1 {}→{}、@3 {}→{}；{}",
                dr.len(),
                moved_str(&dr),
                at1_of(&b, &bf)? as i64,
                at1_of(&r, &rf)? as i64,
                sum_key(&b, "hit@3")? as i64,
                sum_key(&r, "hit@3")? as i64,
                sh_note
            ))
        }
        // 并发压测的不变量：每档请求数、@1 命中数、逐轮命中、零错误（C-048）。
        "conc" => {
            let dir = m.get("dir").and_then(Value::as_str).unwrap_or("bench/results");
            let mut files = vec![src.to_string()];
            if let Some(a) = m.get("extra").and_then(Value::as_array) {
                for x in a {
                    if let Some(s) = x.as_str() {
                        if !files.iter().any(|f| f == s) {
                            files.push(s.to_string());
                        }
                    }
                }
            }
            let want_req = num(&m, "requests");
            let want_hit = num(&m, "hit1");
            let want_round: Vec<i64> = m
                .get("per_round_each")
                .and_then(Value::as_array)
                .map(|a| a.iter().filter_map(|x| x.as_i64()).collect())
                .unwrap_or_default();
            let mut n_tiers = 0usize;
            let mut bad_req: Vec<String> = Vec::new();
            let mut bad_hit: Vec<String> = Vec::new();
            let mut bad_round: Vec<String> = Vec::new();
            let mut total_err = 0.0;
            for f in &files {
                let rel = under(dir, &f);
                let v = load_json(root, &rel)?;
                let tiers = v
                    .get("tiers")
                    .and_then(Value::as_array)
                    .ok_or_else(|| format!("{} 里没有 tiers", rel))?;
                for t in tiers {
                    n_tiers += 1;
                    let w = t.get("workers").and_then(Value::as_i64).unwrap_or(0);
                    let req = t.get("requests").and_then(Value::as_f64).unwrap_or(-1.0);
                    let hit = t.get("hit@1").and_then(Value::as_f64).unwrap_or(-1.0);
                    let errs = t.get("errors").and_then(Value::as_f64).unwrap_or(-1.0);
                    total_err += errs.max(0.0);
                    let round: Vec<i64> = t
                        .get("per_round@1")
                        .and_then(Value::as_array)
                        .map(|a| a.iter().filter_map(|x| x.as_i64()).collect())
                        .unwrap_or_default();
                    if let Some(wr) = want_req {
                        if (wr - req).abs() > 0.01 {
                            bad_req.push(format!("{} 并发 {} 是 {}", f, w, req));
                        }
                    }
                    if let Some(wh) = want_hit {
                        if (wh - hit).abs() > 0.01 {
                            bad_hit.push(format!("{} 并发 {} 是 {}", f, w, hit));
                        }
                    }
                    if !want_round.is_empty() && round != want_round {
                        bad_round.push(format!("{} 并发 {} 是 {:?}", f, w, round));
                    }
                }
            }
            expect_num(&m, "tiers", n_tiers as f64, 0.01)?;
            if !bad_req.is_empty() {
                return Err(format!("requests 写 {}，有几档对不上：{}", want_req.unwrap_or(0.0) as i64, bad_req.join("；")));
            }
            if !bad_hit.is_empty() {
                return Err(format!("hit@1 写 {}，有几档对不上：{}", want_hit.unwrap_or(0.0) as i64, bad_hit.join("；")));
            }
            if !bad_round.is_empty() {
                return Err(format!("per_round@1 写 {:?}，对不上：{}", want_round, bad_round.join("；")));
            }
            expect_num(&m, "errors", total_err, 0.01)?;
            Ok(format!(
                "{} 档各 {} 次请求：@1 每档 {}、逐轮 {:?}，零错误",
                n_tiers, want_req.unwrap_or(0.0) as i64, want_hit.unwrap_or(0.0) as i64, want_round
            ))
        }
        // 吞吐与延迟：并发翻倍 p50 按人头排、qps 不涨；大库天花板低一截（C-049）。
        "through" => {
            let dir = m.get("dir").and_then(Value::as_str).unwrap_or("bench/results");
            let small: Vec<String> = {
                let a = m.get("files").and_then(Value::as_array);
                let mut s: Vec<String> = a
                    .map(|x| x.iter().filter_map(|y| y.as_str().map(String::from)).collect())
                    .unwrap_or_default();
                if s.is_empty() {
                    s.push(src.to_string());
                }
                s
            };
            let mut qps: Vec<f64> = Vec::new();
            let mut p50: Vec<f64> = Vec::new();
            for f in &small {
                let rel = under(dir, &f);
                let v = load_json(root, &rel)?;
                let tiers = v
                    .get("tiers")
                    .and_then(Value::as_array)
                    .ok_or_else(|| format!("{} 里没有 tiers", rel))?;
                for t in tiers {
                    qps.push(t.get("qps").and_then(Value::as_f64).ok_or_else(|| format!("{} 有一档缺 qps", rel))?);
                    p50.push(t.get("p50").and_then(Value::as_f64).ok_or_else(|| format!("{} 有一档缺 p50", rel))?);
                }
            }
            let mn = |v: &[f64]| v.iter().cloned().fold(f64::INFINITY, f64::min);
            let mx = |v: &[f64]| v.iter().cloned().fold(f64::NEG_INFINITY, f64::max);
            expect_num(&m, "qps_min", mn(&qps), 0.06)?;
            expect_num(&m, "qps_max", mx(&qps), 0.06)?;
            expect_num(&m, "p50_min", mn(&p50), 0.06)?;
            expect_num(&m, "p50_max", mx(&p50), 0.06)?;
            let mut extra_note = String::new();
            if let Some(f) = m.get("warm").and_then(Value::as_str) {
                let rel = under(dir, &f);
                let v = load_json(root, &rel)?;
                let tiers = v.get("tiers").and_then(Value::as_array).ok_or_else(|| format!("{} 里没有 tiers", rel))?;
                let wq = tiers
                    .iter()
                    .filter_map(|t| t.get("qps").and_then(Value::as_f64))
                    .fold(f64::NEG_INFINITY, f64::max);
                expect_num(&m, "big_qps", wq, 0.06)?;
                extra_note.push_str(&format!("；大库热态天花板 {:.1} qps", wq));
            }
            if let Some(f) = m.get("big").and_then(Value::as_str) {
                let rel = under(dir, &f);
                let v = load_json(root, &rel)?;
                let tiers = v.get("tiers").and_then(Value::as_array).ok_or_else(|| format!("{} 里没有 tiers", rel))?;
                let bp = tiers
                    .iter()
                    .find(|t| t.get("workers").and_then(Value::as_i64) == Some(8))
                    .and_then(|t| t.get("p50").and_then(Value::as_f64))
                    .ok_or_else(|| format!("{} 里没有 8 并发那一档", rel))?;
                expect_num(&m, "big_p50", bp, 0.06)?;
                extra_note.push_str(&format!("；大库 8 并发 p50 {:.1} 毫秒", bp));
            }
            Ok(format!(
                "{} 档：吞吐 {:.1}–{:.1} qps，p50 {:.1}→{:.1} 毫秒{}",
                qps.len(),
                mn(&qps),
                mx(&qps),
                mn(&p50),
                mx(&p50),
                extra_note
            ))
        }
        // 读压满 / 读闲着时写入对读的影响，以及写入本身变贵（C-050、C-051）。
        "wload" => {
            let dir = m.get("dir").and_then(Value::as_str).unwrap_or("bench/results");
            let f8 = src.to_string();
            let f1 = m
                .get("file1")
                .and_then(Value::as_str)
                .unwrap_or("write_load_r1.json")
                .to_string();
            let v8 = load_json(root, &under(dir, &f8))?;
            let v1 = load_json(root, &under(dir, &f1))?;
            let g = |v: &Value, a: &str, b: &str| -> Result<f64, String> {
                v.get(a)
                    .and_then(|x| x.get(b))
                    .and_then(Value::as_f64)
                    .ok_or_else(|| format!("{} 里没有 {}.{}", src, a, b))
            };
            let p50_8_base = g(&v8, "read_baseline", "p50")?;
            let p50_8_mixed = g(&v8, "mixed_read", "p50")?;
            let qps_8_base = g(&v8, "read_baseline", "qps")?;
            let qps_8_mixed = g(&v8, "mixed_read", "qps")?;
            let p50_1_base = g(&v1, "read_baseline", "p50")?;
            let p50_1_mixed = g(&v1, "mixed_read", "p50")?;
            let qps_1_base = g(&v1, "read_baseline", "qps")?;
            let qps_1_mixed = g(&v1, "mixed_read", "qps")?;
            let ratio1 = ((p50_1_mixed / p50_1_base) * 100.0).round() / 100.0;
            for (k, got, tol) in [
                ("p50_8_base", p50_8_base, 0.06),
                ("p50_8_mixed", p50_8_mixed, 0.06),
                ("qps_8_base", qps_8_base, 0.06),
                ("qps_8_mixed", qps_8_mixed, 0.06),
                ("p50_1_base", p50_1_base, 0.06),
                ("p50_1_mixed", p50_1_mixed, 0.06),
                ("qps_1_base", qps_1_base, 0.06),
                ("qps_1_mixed", qps_1_mixed, 0.06),
                ("ratio1", ratio1, 0.02),
                ("p50_w8", g(&v8, "write_pure", "p50")?, 0.06),
                ("per_s_w8", g(&v8, "write_pure", "per_s")?, 0.06),
                ("p50_w1", g(&v1, "write_pure", "p50")?, 0.06),
                ("per_s_w1", g(&v1, "write_pure", "per_s")?, 0.06),
                ("dedup_w8", g(&v8, "write_pure", "deduped")?, 0.01),
                ("dedup_w1", g(&v1, "write_pure", "deduped")?, 0.01),
            ] {
                expect_num(&m, k, got, tol)?;
            }
            Ok(format!(
                "8 并发读排满：读 p50 {:.1}→{:.1}、吞吐 {:.1}→{:.1} qps；1 并发读闲着：写时读 p50 {:.1}→{:.1}（×{:.2}）、吞吐 {:.1}→{:.1} qps；纯写 p50 {:.1}（{:.1}/s）→ {:.1}（{:.1}/s）",
                p50_8_base, p50_8_mixed, qps_8_base, qps_8_mixed,
                p50_1_base, p50_1_mixed, ratio1, qps_1_base, qps_1_mixed,
                g(&v8, "write_pure", "p50")?, g(&v8, "write_pure", "per_s")?,
                g(&v1, "write_pure", "p50")?, g(&v1, "write_pure", "per_s")?
            ))
        }
        // 产品注入口径 vs 报分检索口径，以及 floor 八档里这几档（C-052、C-053）。
        "inject" => {
            let dir = m.get("dir").and_then(Value::as_str).unwrap_or("bench/results");
            if let Some(floors) = m.get("floors").and_then(Value::as_array) {
                let mut notes: Vec<String> = Vec::new();
                for fl in floors {
                    let f = fl.get("file").and_then(Value::as_str).ok_or_else(|| "floors 里有一项缺 file".to_string())?;
                    let rel = under(dir, &f);
                    let v = load_json(root, &rel)?;
                    let fl_s = v.get("floor").and_then(Value::as_str).map(String::from)
                        .or_else(|| v.get("floor").and_then(Value::as_f64).map(|x| format!("{}", x)))
                        .unwrap_or_default();
                    let want_fl = fl.get("floor").and_then(Value::as_str).map(String::from)
                        .or_else(|| fl.get("floor").and_then(Value::as_f64).map(|x| format!("{}", x)))
                        .unwrap_or_default();
                    let same_floor = match (fl_s.parse::<f64>(), want_fl.parse::<f64>()) {
                        (Ok(a), Ok(b)) => (a - b).abs() < 0.001,
                        _ => fl_s == want_fl,
                    };
                    if !same_floor {
                        return Err(format!("{} 的 floor 写 {}，文件里是 {}", f, want_fl, fl_s));
                    }
                    let sm = v.get("summary").and_then(|s| s.as_object()).ok_or_else(|| format!("{} 里没有 summary", rel))?;
                    for k in ["hit@1", "hit@3", "hit@5", "empty"] {
                        let got = sm.get(k).and_then(Value::as_f64).unwrap_or(f64::NAN);
                        let short = match k {
                            "hit@1" => "at1",
                            "hit@3" => "at3",
                            "hit@5" => "at5",
                            _ => "empty",
                        };
                        if let Some(w) = fl.get(short).and_then(Value::as_f64) {
                            if (w - got).abs() > 0.01 {
                                return Err(format!("{} 的 {} 写 {}，复算 {}", f, short, w, got));
                            }
                        }
                    }
                    notes.push(format!(
                        "floor {}：@1 {:.0} @3 {:.0} @5 {:.0} 零判 {}",
                        fl_s,
                        sm.get("hit@1").and_then(Value::as_f64).unwrap_or(0.0),
                        sm.get("hit@3").and_then(Value::as_f64).unwrap_or(0.0),
                        sm.get("hit@5").and_then(Value::as_f64).unwrap_or(0.0),
                        sm.get("empty").and_then(Value::as_f64).unwrap_or(0.0)
                    ));
                }
                return Ok(notes.join("；"));
            }
            let v = load_json(root, src)?;
            let sm = v.get("summary").and_then(Value::as_object).ok_or_else(|| format!("{} 里没有 summary", src))?;
            expect_num(&m, "at1", sm.get("hit@1").and_then(Value::as_f64).unwrap_or(f64::NAN), 0.01)?;
            expect_num(&m, "at3", sm.get("hit@3").and_then(Value::as_f64).unwrap_or(f64::NAN), 0.01)?;
            expect_num(&m, "at5", sm.get("hit@5").and_then(Value::as_f64).unwrap_or(f64::NAN), 0.01)?;
            expect_num(&m, "mrr", sm.get("mrr").and_then(Value::as_f64).unwrap_or(f64::NAN), 0.002)?;
            let cs = v
                .get("compare")
                .and_then(|c| c.get("search"))
                .and_then(Value::as_object)
                .ok_or_else(|| format!("{} 里没有 compare.search", src))?;
            expect_num(&m, "search_at1", cs.get("hit@1").and_then(Value::as_f64).unwrap_or(f64::NAN), 0.01)?;
            expect_num(&m, "search_at3", cs.get("hit@3").and_then(Value::as_f64).unwrap_or(f64::NAN), 0.01)?;
            expect_num(&m, "search_at5", cs.get("hit@5").and_then(Value::as_f64).unwrap_or(f64::NAN), 0.01)?;
            let diff_ids: Vec<String> = v
                .get("compare")
                .and_then(|c| c.get("diff"))
                .and_then(Value::as_array)
                .map(|a| {
                    a.iter()
                        .filter_map(|r| r.as_array().and_then(|x| x.first()).and_then(Value::as_str).map(String::from))
                        .collect()
                })
                .unwrap_or_default();
            same_list(&m, "diff", &diff_ids)?;
            Ok(format!(
                "注入 @1/3/5 {:.0}/{:.0}/{:.0}、MRR {:.3}；对照检索 {:?}；差异 {} 道：{}",
                sm.get("hit@1").and_then(Value::as_f64).unwrap_or(0.0),
                sm.get("hit@3").and_then(Value::as_f64).unwrap_or(0.0),
                sm.get("hit@5").and_then(Value::as_f64).unwrap_or(0.0),
                sm.get("mrr").and_then(Value::as_f64).unwrap_or(0.0),
                diff_ids,
                diff_ids.len(),
                diff_ids.join(",")
            ))
        }
        // 报分口径巡检的盘点：扫了几份文档、几段带分母、几段带检验、几处违规（C-047）。
        "style" => {
            let v = load_json(root, src)?;
            let files = v.get("files").and_then(Value::as_array).ok_or_else(|| format!("{} 里没有 files", src))?;
            let sum = |k: &str| -> f64 {
                files.iter().map(|f| f.get(k).and_then(Value::as_f64).unwrap_or(0.0)).sum()
            };
            let viol = v.get("violations").and_then(Value::as_array).map(|a| a.len()).unwrap_or(0);
            let vc = v.get("violations_count").and_then(Value::as_f64).unwrap_or(f64::NAN);
            if (vc - viol as f64).abs() > 0.01 {
                return Err(format!("{} 写 violations_count={}，violations 有 {} 条", src, vc, viol));
            }
            expect_num(&m, "docs", files.len() as f64, 0.01)?;
            expect_num(&m, "at1_paras", sum("at1_paras"), 0.01)?;
            expect_num(&m, "boost_paras", sum("boost_paras"), 0.01)?;
            expect_num(&m, "claims", v.get("claims").and_then(Value::as_f64).unwrap_or(f64::NAN), 0.01)?;
            expect_num(&m, "violations_count", vc, 0.01)?;
            Ok(format!(
                "{} 份文档：{} 段说 @1 的全带分母、{} 段说变好的全带检验或否定；违规 {} 处",
                files.len(),
                sum("at1_paras") as i64,
                sum("boost_paras") as i64,
                viol
            ))
        }
        "manual" => {
            let v = c.get("verify").and_then(Value::as_str).unwrap_or("");
            if v.trim().is_empty() {
                Err("manual 类必须给 verify：一条能复算的命令".into())
            } else {
                Ok(format!("人工复算：{}", v))
            }
        }
        other => Err(format!("不认识的 kind「{}」", other)),
    }
}

pub fn run(args: &[String]) -> Result<i32, String> {
    let root = crate::pack::find_root()?;
    let p = root.join("bench").join("claims.json");
    let txt = fs::read_to_string(&p).map_err(|e| format!("读不了 {}：{}", p.display(), e))?;
    let doc: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", p.display(), e))?;
    let claims = doc
        .get("claims")
        .and_then(Value::as_array)
        .ok_or("claims.json 里没有 claims 数组")?;
    let md = args.iter().any(|a| a == "--md");
    let md_check = md && args.iter().any(|a| a == "--check");

    let mut rep = Report { ok: 0, bad: Vec::new(), manual: 0, total: claims.len() };
    let mut ids: BTreeMap<String, String> = BTreeMap::new(); // id → status
    let mut rows: Vec<(String, String, String, String, bool, String)> = Vec::new(); // id, say, status, kind, ok, note

    for c in claims {
        let id = c.get("id").and_then(Value::as_str).unwrap_or("").to_string();
        let say = c.get("say").and_then(Value::as_str).unwrap_or("").to_string();
        let status = c.get("status").and_then(Value::as_str).unwrap_or("").to_string();
        let kind = c.get("kind").and_then(Value::as_str).unwrap_or("").to_string();
        let src = c.get("source").and_then(Value::as_str).unwrap_or("").to_string();
        let mut note = String::new();
        let mut ok = true;

        // 1. 编号
        let shaped = id.len() == 5 && id.starts_with("C-") && id[2..].chars().all(|ch| ch.is_ascii_digit());
        if !shaped {
            ok = false;
            note = format!("编号「{}」不是 C-001 这种形状", id);
        } else if ids.contains_key(&id) {
            ok = false;
            note = format!("编号 {} 重复", id);
        }
        ids.insert(id.clone(), status.clone());

        // 2. 状态
        if ok && !["active", "superseded", "withdrawn"].contains(&status.as_str()) {
            ok = false;
            note = format!("status「{}」只认 active / superseded / withdrawn", status);
        }
        if ok && status != "active" {
            let why = c.get("why").and_then(Value::as_str).unwrap_or("");
            if why.trim().is_empty() {
                ok = false;
                note = "作废了但没写 why".into();
            } else if status == "superseded" {
                let by = c.get("by").and_then(Value::as_str).unwrap_or("");
                if by.trim().is_empty() {
                    ok = false;
                    note = "superseded 要写 by：被哪一条取代".into();
                } else {
                    note = format!("已由 {} 取代", by);
                }
            } else {
                note = format!("已撤回：{}", why);
            }
        }

        // 3. 来源必须存在且已入库
        if ok && status == "active" {
            if src.is_empty() {
                ok = false;
                note = "active 必须给 source".into();
            } else if !root.join(&src).exists() {
                ok = false;
                note = format!("source 不存在：{}", src);
            } else if !tracked(&root, &src) {
                ok = false;
                note = format!("source 没入库：{}（外人复算不了）", src);
            }
        }

        // 4. 当场复算
        if ok && status == "active" {
            match recompute(&root, c) {
                Ok(s) => note = s,
                Err(e) => {
                    ok = false;
                    note = e;
                }
            }
            if kind == "manual" {
                rep.manual += 1;
            }
        }

        // 5. 说法里的百分数得在 metrics 里有对应值
        if ok && status == "active" {
            let mut pool = Vec::new();
            nums_of(&m(&c), &mut pool);
            for p in pcts(&say) {
                if !pool.iter().any(|x| (x - p).abs() <= 0.06) {
                    ok = false;
                    note = format!("说法里写了 {:.1}%，metrics 里找不到这个数", p);
                    break;
                }
            }
        }

        if ok {
            rep.ok += 1;
        } else {
            rep.bad.push(format!("{}：{}", id, note));
        }
        rows.push((id, say, status, kind, ok, note));
    }

    // superseded 的 by 必须指向一条存在的 active
    for c in claims {
        let status = c.get("status").and_then(Value::as_str).unwrap_or("");
        if status != "superseded" {
            continue;
        }
        let by = c.get("by").and_then(Value::as_str).unwrap_or("");
        let id = c.get("id").and_then(Value::as_str).unwrap_or("");
        match ids.get(by) {
            Some(s) if s == "active" => {}
            Some(_) => rep.bad.push(format!("{}：被取代者 {} 自己也不 active", id, by)),
            None => rep.bad.push(format!("{}：by 指向的 {} 不在台账里", id, by)),
        }
    }

    // 同一 kind + source 的两条 active，不许对同一个指标给出不同数值
    {
        let mut seen: BTreeMap<(String, String, String), (String, f64)> = BTreeMap::new();
        for c in claims {
            if c.get("status").and_then(Value::as_str) != Some("active") {
                continue;
            }
            let id = c.get("id").and_then(Value::as_str).unwrap_or("").to_string();
            let kind = c.get("kind").and_then(Value::as_str).unwrap_or("").to_string();
            let src = c.get("source").and_then(Value::as_str).unwrap_or("").to_string();
            let band = c.get("band").and_then(Value::as_str).unwrap_or("").to_string();
            if let Some(mv) = c.get("metrics").and_then(Value::as_object) {
                for (k, val) in mv {
                    if let Some(f) = val.as_f64() {
                        // 指标键带上档位：不同档的 total 本来就该不一样
                        let key = (kind.clone(), src.clone(), format!("{}/{}", band, k));
                        if let Some((prev_id, prev)) = seen.get(&key) {
                            if (prev - f).abs() > 0.005 {
                                rep.bad.push(format!(
                                    "{} 与 {} 对 {} 的 {} 说法不一：{:.3} vs {:.3}",
                                    prev_id, id, src, k, prev, f
                                ));
                            }
                        } else {
                            seen.insert(key, (id.clone(), f));
                        }
                    }
                }
            }
        }
    }

    // --md：把在册情况渲染成 markdown，文档里那块由它生成，别手抄。
    if md {
        let body = render_md(&rows);
        if md_check {
            let dp = root.join("docs").join("结论台账.md");
            let txt = fs::read_to_string(&dp)
                .map_err(|e| format!("读不了 {}：{}", dp.display(), e))?
                .replace("\r\n", "\n");
            match block_of(&txt) {
                Some(b) if b.trim_end() == body.trim_end() => {
                    println!("文档里的清单与台账一致（{} 条）。", rows.len());
                }
                Some(_) => {
                    rep.bad.push("docs/结论台账.md 里的清单与台账不一致：重跑 mbench claims --md 覆盖".into());
                }
                None => {
                    rep.bad.push("docs/结论台账.md 里找不到 <!-- claims:begin --> / <!-- claims:end --> 标记".into());
                }
            }
        } else {
            print!("{}", body);
        }
        if !rep.bad.is_empty() {
            for b in &rep.bad {
                eprintln!("要处理：{}", b);
            }
            return Ok(1);
        }
        return Ok(0);
    }

    // 输出
    println!();
    println!("结论台账（bench/claims.json）");
    println!();
    for (id, _say, status, kind, ok, note) in &rows {
        let mark = match status.as_str() {
            "active" => {
                if *ok {
                    "[对]"
                } else {
                    "[差]"
                }
            }
            "superseded" => "[旧]",
            _ => "[撤]",
        };
        let kind_s = if status == "active" { format!("{:<9}", kind) } else { format!("{:<9}", "-") };
        println!("  {} {} {} {}", mark, id, kind_s, note);
    }

    // manual 占比
    let active_n = rows.iter().filter(|r| r.2 == "active").count();
    if active_n > 0 && rep.manual * 2 > active_n {
        rep.bad.push(format!(
            "只能人工复算的占 {}/{}，过半了——台账在偷懒",
            rep.manual, active_n
        ));
    }

    println!();
    let act = rows.iter().filter(|r| r.2 == "active").count();
    let old = rows.iter().filter(|r| r.2 == "superseded").count();
    let gone = rows.iter().filter(|r| r.2 == "withdrawn").count();
    println!(
        "在册 {} 条：active {} / superseded {} / withdrawn {}；其中机器复算 {} 条、人工 {} 条",
        rep.total,
        act,
        old,
        gone,
        act - rep.manual.min(act),
        rep.manual
    );
    if rep.bad.is_empty() {
        println!("全部 {} 条通过，台账和结果文件对得上。", rep.total);
    } else {
        println!("要处理 {} 处：", rep.bad.len());
        for b in &rep.bad {
            println!("  · {}", b);
        }
    }
    println!();
    Ok(if rep.bad.is_empty() { 0 } else { 1 })
}

fn m(c: &Value) -> Value {
    c.get("metrics").cloned().unwrap_or(Value::Null)
}

fn status_cn(s: &str) -> &'static str {
    match s {
        "active" => "在册",
        "superseded" => "被取代",
        _ => "撤回",
    }
}

/// 渲染文档里那块表。列：编号 / 说法 / 状态 / 复算。
fn render_md(rows: &[(String, String, String, String, bool, String)]) -> String {
    let mut out = String::new();
    out.push_str("| 编号 | 说法 | 状态 | 复算 |\n");
    out.push_str("|---|---|---|---|\n");
    for (id, say, status, _kind, ok, note) in rows {
        let st = if status == "active" && !*ok {
            format!("{}（现在对不上）", status_cn(status))
        } else {
            status_cn(status).to_string()
        };
        // 表格里不能出现竖线
        let n = note.replace('|', "／").replace('\n', " ");
        out.push_str(&format!("| {} | {} | {} | {} |\n", id, say.replace('|', "／"), st, n));
    }
    out
}

/// 取标记块之间的内容（不含标记行）。
fn block_of(txt: &str) -> Option<String> {
    let a = txt.find("<!-- claims:begin -->")?;
    let a = a + "<!-- claims:begin -->".len();
    let b = txt[a..].find("<!-- claims:end -->")? + a;
    Some(txt[a..b].trim_matches('\n').to_string())
}

#[cfg(test)]
mod tests {
    //! 守卫的反证：把数字改坏，`recompute` 必须当场报。
    //! 这些不测「算得对」，只测「错了会说」，所以每条都断言「错误信息里点到那个数」。

    use super::*;
    use serde_json::json;

    fn root() -> std::path::PathBuf {
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
    }

    fn c(kind: &str, src: &str, metrics: Value) -> Value {
        json!({
            "id": "C-900", "say": "", "kind": kind, "source": src,
            "metrics": metrics, "status": "active"
        })
    }

    fn err_of(v: &Value) -> String {
        match recompute(&root(), v) {
            Ok(s) => panic!("本该报错，却通过了：{}", s),
            Err(e) => e,
        }
    }

    #[test]
    fn 把一百题的第一名命中改大必须报错() {
        let e = err_of(&c("score100", "bench/results/v52_100.json", json!({"at1": 68.0})));
        assert!(e.contains("at1 写 68.0"), "{}", e);
        assert!(e.contains("70.0"), "{}", e);
    }

    #[test]
    fn 把比例写错必须报错() {
        let mut v = c(
            "ratio",
            "bench/results/v51_absent_curve.json",
            json!({"num": 10, "den": 38, "pct": 30.0}),
        );
        v["basis"] = json!("测试：分子分母从别处数出来");
        let e = err_of(&v);
        assert!(e.contains("26.3"), "{}", e);
    }

    #[test]
    fn 把探针行数写错必须报错() {
        let e = err_of(&c("lines", "bench/_发布/v2/absent_probes.jsonl", json!({"lines": 25})));
        assert!(e.contains("24 行"), "{}", e);
    }

    #[test]
    fn 把多答案题的前五全中写错必须报错() {
        let e = err_of(&c(
            "multi",
            "bench/results/v52_100.json",
            json!({"multi_n": 36, "multi_at5": 0}),
        ));
        assert!(e.contains("multi_at5"), "{}", e);
    }

    #[test]
    fn 把假题硬拒答写多必须报错() {
        // 14 道假题全给了条目：硬拒答写 1 就得当场红，别让「0/14」变成没人管的死数
        let mut v = c("absent", "bench/results/v52_114.json", json!({"total": 14, "rejected": 1}));
        v["qset"] = json!(114);
        let e = err_of(&v);
        assert!(e.contains("rejected 写 1"), "{}", e);
    }

    #[test]
    fn 假题条目的软信号写错必须报错() {
        let mut v = c("absent", "bench/results/v52_114.json", json!({"low": 3}));
        v["qset"] = json!(114);
        let e = err_of(&v);
        assert!(e.contains("low 写 3"), "{}", e);
    }

    #[test]
    fn 门限曲线改一个数必须报错() {
        // 逐题 top1 分数表能反算整条曲线：0.30 那档写 6 道就必须红
        let e = err_of(&c(
            "floor",
            "bench/results/refuse_scores.json",
            json!({"floors": [0.30], "fake_refused": [6], "real_refused": [18]}),
        ));
        assert!(e.contains("假题写拒 6") && e.contains("7"), "{}", e);
        // 真题那一侧同样要报
        let e = err_of(&c(
            "floor",
            "bench/results/refuse_scores.json",
            json!({"floors": [0.30], "fake_refused": [7], "real_refused": [19]}),
        ));
        assert!(e.contains("真题写误拒 19"), "{}", e);
        // 过关名单换个名字也要报（分数没变、名单变了，说明题或分数被动过）
        let e = err_of(&c(
            "floor",
            "bench/results/refuse_scores.json",
            json!({"floors": [0.50], "fake_refused": [11], "real_refused": [77],
                   "pass_at": 0.5, "pass_ids": ["N02", "N04", "N06"]}),
        ));
        assert!(e.contains("过关写"), "{}", e);
    }

    #[test]
    fn 把真假分开的auc写高必须报错() {
        // 0.639 是「top1 分不开真假」的硬证据：写成 0.9 就成了「分得挺开」，必须红
        let e = err_of(&c(
            "auc",
            "bench/results/refuse_scores.json",
            json!({"auc": 0.900}),
        ));
        assert!(e.contains("auc 写 0.900") && e.contains("0.639"), "{}", e);
        // 交错区间写反也要红（假题最高分写 0.700，实际 0.628）
        let e = err_of(&c(
            "auc",
            "bench/results/refuse_scores.json",
            json!({"fake_max": 0.700}),
        ));
        assert!(e.contains("fake_max 写 0.700"), "{}", e);
    }

    #[test]
    fn 两条曲线差一档必须报错() {
        // 拿 refuse_scan.json 造一份「第 3 档假题多拒一道」的副本，scan 必须点到第几档、哪个字段
        let src = root().join("bench/results/refuse_scan.json");
        let txt = std::fs::read_to_string(&src).unwrap();
        let mut v: Value = serde_json::from_str(&txt).unwrap();
        let n = v["rows"][2]["fake_refused"].as_f64().unwrap();
        v["rows"][2]["fake_refused"] = json!(n + 1.0);
        let tmp = std::env::temp_dir().join("mb_scan_diff_test.json");
        std::fs::write(&tmp, serde_json::to_string(&v).unwrap()).unwrap();
        let e = err_of(&c(
            "scan",
            "bench/results/refuse_scan.json",
            json!({"second": tmp.to_string_lossy(), "rows": 8}),
        ));
        let _ = std::fs::remove_file(&tmp);
        assert!(e.contains("第 3 档") && e.contains("fake_refused"), "{}", e);
    }

    #[test]
    fn 首拒档位预测多算一道必须报错() {
        // 14 道全对上就写 14；写 15 等于吹了一句没人能验的话，必须红
        let e = err_of(&c(
            "predict",
            "bench/results/refuse_scores.json",
            json!({"second": "bench/results/refuse_scan.json", "match": 15}),
        ));
        assert!(e.contains("写「15 道全对上」") && e.contains("14 道全对上"), "{}", e);
    }

    #[test]
    fn 八档全放过的名单写错必须报错() {
        // 报数一样（14 道对得上），但「哪三道八档全放过」写错也得红：这两件是两回事
        let e = err_of(&c(
            "predict",
            "bench/results/refuse_scores.json",
            json!({"second": "bench/results/refuse_scan.json", "match": 14, "all_pass": ["N02", "N04"]}),
        ));
        assert!(e.contains("N02,N04,N05") && e.contains("八档全放过的是"), "{}", e);
    }

    #[test]
    fn 首拒档位对不上要点名哪道题() {
        // 造一份「0.12 档就把 N02 拒了」的副本：预测说它八档全放过，实际说 0.12，
        // 必须点到 N02、并说清两边各是什么，而不是只报个总数
        let src = root().join("bench/results/refuse_scan.json");
        let txt = std::fs::read_to_string(&src).unwrap();
        let mut v: Value = serde_json::from_str(&txt).unwrap();
        let arr = v["rows"][1]["fake_pass_ids"].as_array().unwrap().clone();
        let left: Vec<Value> = arr.into_iter().filter(|x| x.as_str() != Some("N02")).collect();
        v["rows"][1]["fake_pass_ids"] = Value::Array(left);
        let tmp = std::env::temp_dir().join("mb_predict_diff_test.json");
        std::fs::write(&tmp, serde_json::to_string(&v).unwrap()).unwrap();
        let e = err_of(&c(
            "predict",
            "bench/results/refuse_scores.json",
            json!({"second": tmp.to_string_lossy()}),
        ));
        let _ = std::fs::remove_file(&tmp);
        assert!(e.contains("N02") && e.contains("八档全放过") && e.contains("0.12"), "{}", e);
    }

    #[test]
    fn 把信号auc写高必须报错() {
        // 0.639 是「top1 分不开真假」的证据；写成 0.7 就成了「还行」，必须红
        let e = err_of(&c(
            "sig",
            "bench/results/refuse_sig.json",
            json!({"signals": {"top1": 0.700}}),
        ));
        assert!(e.contains("top1 写 0.700") && e.contains("0.639"), "{}", e);
    }

    #[test]
    fn 把最好的信号写成别的必须报错() {
        // gap 只有 0.529（几乎瞎猜），写成它「最好」是把结论说反
        let e = err_of(&c(
            "sig",
            "bench/results/refuse_sig.json",
            json!({"signals": {"top1": 0.639}, "best": "gap"}),
        ));
        assert!(e.contains("实际离 0.5 最远的是 count"), "{}", e);
    }

    #[test]
    fn 信号分母不同必须写清楚() {
        // top2 / gap 只在命中两条以上的题上有值：按 100/14 报就等于把两套分母混着比
        let e = err_of(&c(
            "sig",
            "bench/results/refuse_sig.json",
            json!({"signals": {"top1": 0.639}, "n": {"top2": [100, 14]}}),
        ));
        assert!(e.contains("top2 的分母写 100/14") && e.contains("94/13"), "{}", e);
    }

    #[test]
    fn 分层写错全拒档位必须报错() {
        // none 类是 0.35 才全拒的；写 0.30 等于说「简单题更好拒」，方向就变了
        let e = err_of(&c(
            "strat",
            "bench/results/refuse_scan.json",
            json!({"kinds": "bench/results/fake_kind.json",
                   "classes": {"none": {"n": 7, "first_all_refused_at": 0.30}}}),
        ));
        assert!(e.contains("none 类写「0.30 档全拒」") && e.contains("0.35"), "{}", e);
    }

    #[test]
    fn 分层的类名不存在必须报错() {
        // 分类文件里只有 attr / none / gone：写个 maybe 进去，等于这条根本没被校验
        let e = err_of(&c(
            "strat",
            "bench/results/refuse_scan.json",
            json!({"kinds": "bench/results/fake_kind.json",
                   "classes": {"maybe": {"n": 1}}}),
        ));
        assert!(e.contains("没有 maybe 这一类"), "{}", e);
    }

    #[test]
    fn 最高档还剩谁写错必须报错() {
        // 0.50 档 attr 类还放过 N02 N04 N05 三道，写成一道就抹掉了「最难拒的是属性类」
        let e = err_of(&c(
            "strat",
            "bench/results/refuse_scan.json",
            json!({"kinds": "bench/results/fake_kind.json",
                   "classes": {"attr": {"n": 6, "first_all_refused_at": null, "left_at_max": ["N02"]}}}),
        ));
        assert!(e.contains("还剩「N02」") && e.contains("N02,N04,N05"), "{}", e);
    }

    #[test]
    fn 最高档各类拒几道写错必须报错() {
        // 「11 道里 7 道是简单题」这句全靠这张表；总数写 12 当场红
        let e = err_of(&c(
            "strat",
            "bench/results/refuse_scan.json",
            json!({"kinds": "bench/results/fake_kind.json",
                   "classes": {"none": {"n": 7}},
                   "refused_at_top": {"total": 12}}),
        ));
        assert!(e.contains("一共拒 12 道") && e.contains("复算是 11 道"), "{}", e);
    }

    #[test]
    fn 金标题对写少一对必须报错() {
        // 100 道里只有 EX15/S02 与 EX16/S01 两对；写成一对等于把 EX16 那处「就低不就高」漏掉
        let e = err_of(&c(
            "goldpair",
            "docs/金标体检-20261216.md",
            json!({"pairs": [["EX15", "S02", "m049"]]}),
        ));
        assert!(e.contains("题对写 1 对") && e.contains("复算是 2 对") && e.contains("EX16/S01 共用 m005"), "{}", e);
    }

    #[test]
    fn 金标名次写错必须报错() {
        // 「金标第 4、备选第 3」是这个说法成立的全部依据：名次写成 3 就自相矛盾了
        let e = err_of(&c(
            "goldpair",
            "docs/金标体检-20261216.md",
            json!({"run": "bench/results/gt_base.json",
                   "retarget": {"id": "EX16", "alt": "m006", "gold_rank": 3, "alt_rank": 3}}),
        ));
        assert!(e.contains("EX16 的金标名次写 3") && e.contains("是 4"), "{}", e);
    }

    #[test]
    fn 换金标后的at3写错必须报错() {
        // 换金标 @3 由 95 变 96：写 95 等于说「换了也白换」
        let e = err_of(&c(
            "goldpair",
            "docs/金标体检-20261216.md",
            json!({"run": "bench/results/gt_base.json",
                   "retarget": {"id": "EX16", "alt": "m006", "gold_rank": 4, "alt_rank": 3},
                   "at3_now": 95, "at3_if_retarget": 95}),
        ));
        assert!(e.contains("换金标后 @3 写 95") && e.contains("复算 96"), "{}", e);
    }

    #[test]
    fn 秩相关写高必须报错() {
        // rho 0.389 只是弱正相关：写着写着变成 0.9 就成了「字面重合能解释可拒性」
        let e = err_of(&c("diff", "docs/字面重合与可拒性-20261216.md", json!({"rho": 0.9})));
        assert!(e.contains("rho 写 0.900") && e.contains("0.389"), "{}", e);
    }

    #[test]
    fn 假题覆盖率写错必须报错() {
        // N10 的 0.100 是「最低一档却到 0.35 才被拒」那处矛盾的一半
        let e = err_of(&c(
            "diff",
            "docs/字面重合与可拒性-20261216.md",
            json!({"rho": 0.389, "cover": {"N10": 0.2}}),
        ));
        assert!(e.contains("N10 的覆盖率写 0.200") && e.contains("0.100"), "{}", e);
    }

    #[test]
    fn 假题首拒档位写错必须报错() {
        // N10 在 0.35 才被拒；写成 0.30 那处「矛盾」就不存在了
        let e = err_of(&c(
            "diff",
            "docs/字面重合与可拒性-20261216.md",
            json!({"rho": 0.389, "first_refused": {"N10": 0.3}}),
        ));
        assert!(e.contains("N10 的首拒档位写 0.30") && e.contains("0.35"), "{}", e);
    }

    #[test]
    fn 重建一致的at1范围写错必须报错() {
        // 七份成绩单 @1 只有 71 与 72 两种；写 73 等于把「重建有波动」说大了一档
        let e = err_of(&c(
            "runs",
            "bench/results/rebuild.json",
            json!({"files": ["rebuild_orig.json", "rebuild_orig2.json", "rebuild_s1.json",
                             "rebuild_s1b.json", "rebuild_s7.json",
                             "rebuild_orig_restart.json", "rebuild_orig_restart2.json"],
                   "at1_max": 73}),
        ));
        assert!(e.contains("at1_max 写 73") && e.contains("复算 72"), "{}", e);
    }

    #[test]
    fn 名次会动的题写错必须报错() {
        // 「只有 S01 与 A01 会动」——少写一个就是「只有一处会动」，结论就变了
        let e = err_of(&c(
            "runs",
            "bench/results/rebuild.json",
            json!({"files": ["rebuild_orig.json", "rebuild_orig2.json", "rebuild_s1.json",
                             "rebuild_s1b.json", "rebuild_s7.json",
                             "rebuild_orig_restart.json", "rebuild_orig_restart2.json"],
                   "moved": ["A01"]}),
        ));
        assert!(e.contains("名次会动的题写「A01」") && e.contains("A01,S01"), "{}", e);
    }

    #[test]
    fn 多跳题答全数写错必须报错() {
        // 「@3 答全 3 道」写 4 就把「@1 只给一条、结构上不可能答全」那层说虚了
        let e = err_of(&c(
            "needs",
            "bench/results/gt_base.json",
            json!({"run": "bench/results/gt_base.json", "all3": 4}),
        ));
        assert!(e.contains("all3 写 4") && e.contains("复算 3"), "{}", e);
    }

    #[test]
    fn 多跳题名单写错必须报错() {
        // 7 道多跳题是哪些，是「结构上不可能答全」那句话说给谁听的依据
        let e = err_of(&c(
            "needs",
            "bench/results/gt_base.json",
            json!({"run": "bench/results/gt_base.json", "ids": ["S10"]}),
        ));
        assert!(e.contains("多跳题名单写「S10」") && e.contains("T08"), "{}", e);
    }

    #[test]
    fn 判别力送分题写多必须报错() {
        // 送分 51 写成 52，等于说「系统比基线多答对的只有 19 道」，McNemar 也跟着变
        let e = err_of(&c(
            "discrim",
            "bench/results/discrim.json",
            json!({"both": 52, "only_sys": 20, "only_base": 6, "neither": 23, "mcnemar_p": 0.0094}),
        ));
        assert!(e.contains("both 写 52") && e.contains("复算 51"), "{}", e);
    }

    #[test]
    fn 判别力退步数写错必须报错() {
        // 被基线反超 6 道写成 5 道，等于把「退步」说轻
        let e = err_of(&c(
            "discrim",
            "bench/results/discrim.json",
            json!({"both": 51, "only_sys": 20, "only_base": 5, "neither": 23, "mcnemar_p": 0.0094}),
        ));
        assert!(e.contains("only_base 写 5") && e.contains("复算 6"), "{}", e);
    }

    #[test]
    fn 判别力_p值写不显著必须报错() {
        // p 0.0094 写成 0.05 就变成「不显著」，20 比 6 的结论就翻了
        let e = err_of(&c(
            "discrim",
            "bench/results/discrim.json",
            json!({"both": 51, "only_sys": 20, "only_base": 6, "neither": 23, "mcnemar_p": 0.05}),
        ));
        assert!(e.contains("mcnemar_p 写 0.0500") && e.contains("复算 0.0094"), "{}", e);
    }

    #[test]
    fn 判别力就绪口径送分写错必须报错() {
        // 换 S01 排第 1 的成绩单：送分是 52、退步 5、真增益 20 不变；alt 也要核
        let e = err_of(&c(
            "discrim",
            "bench/results/discrim.json",
            json!({"both": 51, "only_sys": 20, "only_base": 6, "neither": 23, "mcnemar_p": 0.0094,
                   "alt": {"file": "discrim_ready.json", "both": 51, "only_sys": 20, "only_base": 5}}),
        ));
        assert!(e.contains("alt.both 写 51") && e.contains("复算 52"), "{}", e);
    }

    #[test]
    fn 别名缓存_at1写错必须报错() {
        // 等 90 秒那份是 72 写成 71，就把「71 与 72 的差全靠别名缓存」这句话说没了
        let e = err_of(&c(
            "ixcmp",
            "bench/results/ix_cmp.json",
            json!({"at1_cache_stale": 71, "at1_ready": 71, "at1_ttl1": 72, "at1_alias_off": 71}),
        ));
        assert!(e.contains("at1_ready 写 71") && e.contains("复算 72"), "{}", e);
    }

    #[test]
    fn 别名缓存_相邻差异数写错必须报错() {
        // b 与 c「零差异」写成差 1 道，ttl=1 那份就不算逐题复现了
        let e = err_of(&c(
            "ixcmp",
            "bench/results/ix_cmp.json",
            json!({"diff_ab": 1, "diff_bc": 1, "diff_cd": 1}),
        ));
        assert!(e.contains("diff_bc 写 1") && e.contains("复算 0"), "{}", e);
    }

    #[test]
    fn 别名缓存_翻转方向写错必须报错() {
        // 「关掉 alias 回来」是 1→2 不是 2→1；方向反了就是把掉分说成回血
        let e = err_of(&c(
            "ixcmp",
            "bench/results/ix_cmp.json",
            json!({"flip_ab": "S01 1→2"}),
        ));
        assert!(e.contains("flip_ab 写「S01 1→2」") && e.contains("S01 2→1"), "{}", e);
    }

    #[test]
    fn 别名缓存_通道净值写错必须报错() {
        // 「这条通道在 100 题上总共值 1 道」——b 与 d 差几道写大就把通道说贵了
        let e = err_of(&c(
            "ixcmp",
            "bench/results/ix_cmp.json",
            json!({"alias_net_questions": 7}),
        ));
        assert!(e.contains("alias_net_questions 写 7") && e.contains("b 与 d 差 1 道"), "{}", e);
    }

    #[test]
    fn 零分档_道数没剔假失手必须报错() {
        // 8 行里有 1 行是别名缓存假失手（S01），说「7 道零分题」写成 8 就把冤枉账又算回去
        let e = err_of(&c(
            "zeroband",
            "bench/results/zero_bands.json",
            json!({"rows": 8, "excluded": ["S01"], "zero_n": 8, "in_top3": 7, "in_top5": 7,
                   "rival_other": 3, "rival_stale": 2, "rival_none": 2}),
        ));
        assert!(e.contains("zero_n 写 8") && e.contains("复算 7"), "{}", e);
    }

    #[test]
    fn 零分档_占位分类写错必须报错() {
        // 占第一名「别人的同类 3 道」写成 4 道，7 道的结构就说错了
        let e = err_of(&c(
            "zeroband",
            "bench/results/zero_bands.json",
            json!({"rows": 8, "excluded": ["S01"], "zero_n": 7, "in_top3": 7, "in_top5": 7,
                   "rival_other": 4, "rival_stale": 2, "rival_none": 2}),
        ));
        assert!(e.contains("rival_other 写 4") && e.contains("复算 3"), "{}", e);
    }

    #[test]
    fn 零分档_前五在榜数写错必须报错() {
        // 「金标全在 前五」写成 6 道，就有 1 道找不到，说法直接翻面
        let e = err_of(&c(
            "zeroband",
            "bench/results/zero_bands.json",
            json!({"rows": 8, "excluded": ["S01"], "zero_n": 7, "in_top3": 7, "in_top5": 6,
                   "rival_other": 3, "rival_stale": 2, "rival_none": 2}),
        ));
        assert!(e.contains("in_top5 写 6") && e.contains("复算 7"), "{}", e);
    }

    #[test]
    fn 零分档_剔错题必须报错() {
        // 剔错成 S17（「像旧版本」那道）而把假失手 S01 留在里面：道数还是 7，但「别人的同类」从 3 变 4
        let e = err_of(&c(
            "zeroband",
            "bench/results/zero_bands.json",
            json!({"rows": 8, "excluded": ["S17"], "zero_n": 7, "in_top3": 7, "in_top5": 7,
                   "rival_other": 3, "rival_stale": 2, "rival_none": 2}),
        ));
        assert!(e.contains("rival_other 写 3") && e.contains("复算 4"), "{}", e);
    }

    #[test]
    fn 最后一公里_道数写错必须报错() {
        // 14 道写成 13 道，这张「最后一公里」清单就少记一道
        let e = err_of(&c(
            "lastmile",
            "bench/results/lastmile.json",
            json!({"rows": 13, "gap_min": 0.005, "gap_max": 0.0812, "stale": 3, "other": 6, "misc": 5}),
        ));
        assert!(e.contains("rows 写 13") && e.contains("复算 14"), "{}", e);
    }

    #[test]
    fn 最后一公里_分差上界写错必须报错() {
        // 最大分差 0.0812 写成 0.09，等于说最远那道还差得更远
        let e = err_of(&c(
            "lastmile",
            "bench/results/lastmile.json",
            json!({"rows": 14, "gap_min": 0.005, "gap_max": 0.09, "stale": 3, "other": 6, "misc": 5}),
        ));
        assert!(e.contains("gap_max 写 0.0900") && e.contains("复算 0.0812"), "{}", e);
    }

    #[test]
    fn 最后一公里_占位分类写错必须报错() {
        // 挡路者「别人的同类 6 道」写成 5 道，分类结构就说漏一类
        let e = err_of(&c(
            "lastmile",
            "bench/results/lastmile.json",
            json!({"rows": 14, "gap_min": 0.005, "gap_max": 0.0812, "stale": 3, "other": 5, "misc": 5}),
        ));
        assert!(e.contains("other 写 5") && e.contains("复算 6"), "{}", e);
    }

    #[test]
    fn 最后一公里_头三名单写错必须报错() {
        // 最接近翻盘的前三是 S17 / S04 / A01，换成 S17 / A01 / S04 就把第二第三说反了
        let e = err_of(&c(
            "lastmile",
            "bench/results/lastmile.json",
            json!({"first3": ["S17", "A01", "S04"]}),
        ));
        assert!(e.contains("first3 写「S17,A01,S04」") && e.contains("S17,S04,A01"), "{}", e);
    }

    #[test]
    fn 临界筛查_贴身数写错必须报错() {
        // 贴身 10 道写成 11 道，等于把「会摇的只有 10 道」说多
        let e = err_of(&c(
            "flakyscan",
            "bench/results/flaky_scan.json",
            json!({"n": 100, "k": 5, "margin_thr": 0.02, "tight": 11, "literal": 32}),
        ));
        assert!(e.contains("tight 写 11") && e.contains("复算 10"), "{}", e);
    }

    #[test]
    fn 临界筛查_字面反超数写错必须报错() {
        // 字面反超 32 道写成 30 道，向量层不占优的范围就缩水
        let e = err_of(&c(
            "flakyscan",
            "bench/results/flaky_scan.json",
            json!({"n": 100, "k": 5, "margin_thr": 0.02, "tight": 10, "literal": 30}),
        ));
        assert!(e.contains("literal 写 30") && e.contains("复算 32"), "{}", e);
    }

    #[test]
    fn 临界筛查_差题不在贴身名单必须报错() {
        // 「发布那次与今天差的 3 道全在贴身里」——P08 不在贴身名单里，写进去这句就假了
        let e = err_of(&c(
            "flakyscan",
            "bench/results/flaky_scan.json",
            json!({"diff": ["A01", "P08"], "diff_n": 2}),
        ));
        assert!(e.contains("P08 不在贴身名单里"), "{}", e);
    }

    #[test]
    fn 临界筛查_阈值写错必须报错() {
        // 门槛 0.02 写成 0.05，贴身名单就不是同一批了
        let e = err_of(&c(
            "flakyscan",
            "bench/results/flaky_scan.json",
            json!({"margin_thr": 0.05}),
        ));
        assert!(e.contains("margin_thr 写 0.0500") && e.contains("文件里是 0.0200"), "{}", e);
    }

    #[test]
    fn 拿一百题的成绩单冒充假题必须报错() {
        // 100 题那份里没有假题行：qset 忘了写 114、以及写了 114 但文件里没假题，两种错都得说清
        let mut v = c("absent", "bench/results/v52_100.json", json!({"total": 14}));
        v["qset"] = json!(100);
        let e = err_of(&v);
        assert!(e.contains("qset"), "{}", e);
        let mut v = c("absent", "bench/results/v52_100.json", json!({"total": 14}));
        v["qset"] = json!(114);
        let e = err_of(&v);
        assert!(e.contains("没有假题行"), "{}", e);
    }

    #[test]
    fn 只能人工复算的条目没给命令必须报错() {
        let e = err_of(&c("manual", "docs/结论台账.md", json!({})));
        assert!(e.contains("verify"), "{}", e);
    }

    #[test]
    fn 来源文件不存在必须报错() {
        let e = err_of(&c("lines", "bench/results/没有这个文件.jsonl", json!({"lines": 1})));
        assert!(e.contains("读不了"), "{}", e);
    }

    #[test]
    fn 失手图谱_失手数写少必须报错() {
        let e = err_of(&c("missmap", "bench/results/gt_base.json", json!({"miss3": 4})));
        assert!(e.contains("miss3 写 4") && e.contains("复算 5"), "{}", e);
    }

    #[test]
    fn 失手图谱_near写多必须报错() {
        let e = err_of(&c("missmap", "bench/results/gt_base.json", json!({"near": 5})));
        assert!(e.contains("near 写 5") && e.contains("复算 4"), "{}", e);
    }

    #[test]
    fn 失手图谱_p08名次写错必须报错() {
        let e = err_of(&c("missmap", "bench/results/gt_base.json", json!({"p08_rank": 5})));
        assert!(e.contains("p08_rank 写 5") && e.contains("复算 99"), "{}", e);
    }

    #[test]
    fn 失手图谱_名单写错必须报错() {
        let e = err_of(&c(
            "missmap",
            "bench/results/gt_base.json",
            json!({"ids": ["A01", "A05", "P08", "T03"]}),
        ));
        assert!(e.contains("ids 写「A01,A05,P08,T03」") && e.contains("EX16"), "{}", e);
    }

    #[test]
    fn 重启_改前at1写错必须报错() {
        let e = err_of(&c(
            "restart",
            "bench/results/rebuild_orig_restart.json",
            json!({"before": "rebuild_orig.json", "after": "rebuild_orig_restart.json",
                   "again": "rebuild_orig_restart2.json", "at1_before": 72}),
        ));
        assert!(e.contains("at1_before 写 72") && e.contains("复算 71"), "{}", e);
    }

    #[test]
    fn 重启_改后at1写错必须报错() {
        let e = err_of(&c(
            "restart",
            "bench/results/rebuild_orig_restart.json",
            json!({"before": "rebuild_orig.json", "after": "rebuild_orig_restart.json",
                   "again": "rebuild_orig_restart2.json", "at1_after": 71}),
        ));
        assert!(e.contains("at1_after 写 71") && e.contains("复算 72"), "{}", e);
    }

    #[test]
    fn 重启_动的题名单写错必须报错() {
        let e = err_of(&c(
            "restart",
            "bench/results/rebuild_orig_restart.json",
            json!({"before": "rebuild_orig.json", "after": "rebuild_orig_restart.json",
                   "again": "rebuild_orig_restart2.json", "moved": ["A01"]}),
        ));
        assert!(e.contains("moved 写「A01」") && e.contains("复算「S01」"), "{}", e);
    }

    #[test]
    fn 重启_再重启动数写错必须报错() {
        let e = err_of(&c(
            "restart",
            "bench/results/rebuild_orig_restart.json",
            json!({"before": "rebuild_orig.json", "after": "rebuild_orig_restart.json",
                   "again": "rebuild_orig_restart2.json", "again_moved_n": 1}),
        ));
        assert!(e.contains("again_moved_n 写 1") && e.contains("复算 0"), "{}", e);
    }

    #[test]
    fn 就绪闸_开闸at1写错必须报错() {
        let e = err_of(&c("gate", "bench/results/gt_base.json", json!({"at1_gated": 71})));
        assert!(e.contains("at1_gated 写 71") && e.contains("复算 72"), "{}", e);
    }

    #[test]
    fn 就绪闸_不开闸at1写错必须报错() {
        let e = err_of(&c("gate", "bench/results/gt_base.json", json!({"at1_ungated": 72})));
        assert!(e.contains("at1_ungated 写 72") && e.contains("复算 71"), "{}", e);
    }

    #[test]
    fn 就绪闸_缓存寿命写错必须报错() {
        let e = err_of(&c("gate", "bench/results/gt_base.json", json!({"alias_ttl_s": 60})));
        assert!(e.contains("alias_ttl_s 写 60") && e.contains("复算 1"), "{}", e);
    }

    #[test]
    fn 就绪闸_差异名单写错必须报错() {
        let e = err_of(&c("gate", "bench/results/gt_base.json", json!({"moved": []})));
        assert!(e.contains("moved 写「（空）」") && e.contains("复算「S01」"), "{}", e);
    }

    #[test]
    fn 脆弱库_m114第一数写错必须报错() {
        let e = err_of(&c("flaky", "bench/results/v52_114_flaky.json", json!({"m114_first": 4})));
        assert!(e.contains("m114_first 写 4") && e.contains("复算 3"), "{}", e);
    }

    #[test]
    fn 脆弱库_m005第一数写错必须报错() {
        let e = err_of(&c("flaky", "bench/results/v52_114_flaky.json", json!({"m005_first": 0})));
        assert!(e.contains("m005_first 写 0") && e.contains("复算 1"), "{}", e);
    }

    #[test]
    fn 脆弱库_at1范围写多必须报错() {
        let e = err_of(&c("flaky", "bench/results/v52_114_flaky.json", json!({"at1_range": 2})));
        assert!(e.contains("at1_range 写 2") && e.contains("复算 1"), "{}", e);
    }

    #[test]
    fn 脆弱库_会动的题写错必须报错() {
        let e = err_of(&c("flaky", "bench/results/v52_114_flaky.json", json!({"moved": ["A01", "S01"]})));
        assert!(e.contains("moved 写「A01,S01」") && e.contains("复算「S01」"), "{}", e);
    }

    #[test]
    fn 条件敏感_关键后挪动数写零必须报错() {
        let e = err_of(&c(
            "control",
            "bench/results/v52_114_control.json",
            json!({"off": [{"file": "v52_114_expand_off.json", "key": "expand.enabled", "diff": 0}]}),
        ));
        assert!(e.contains("v52_114_expand_off.json") && e.contains("复算 1 道"), "{}", e);
    }

    #[test]
    fn 条件敏感_对照at1写错必须报错() {
        let e = err_of(&c("control", "bench/results/v52_114_control.json", json!({"at1": 71})));
        assert!(e.contains("at1 写 71") && e.contains("复算 72"), "{}", e);
    }

    #[test]
    fn 条件敏感_三个键名写少必须报错() {
        let e = err_of(&c(
            "control",
            "bench/results/v52_114_control.json",
            json!({"off": [{"file": "v52_114_recency_off.json", "key": "recency_enabled", "diff": 0}],
                   "keys": ["recency_enabled", "expand.enabled"]}),
        ));
        assert!(e.contains("要关的键写"), "{}", e);
    }

    #[test]
    fn 条件敏感_挪动并集写错必须报错() {
        let e = err_of(&c(
            "control",
            "bench/results/v52_114_control.json",
            json!({"off": [{"file": "v52_114_expand_off.json", "key": "expand.enabled", "diff": 1},
                            {"file": "v52_114_rewrite_off.json", "key": "query.rewrite", "diff": 1}],
                   "moved": []}),
        ));
        assert!(e.contains("moved 写「（空）」") && e.contains("复算「M01」"), "{}", e);
    }

    #[test]
    fn 写库顺序_倒序at3写错必须报错() {
        let e = err_of(&c(
            "order",
            "bench/results/v52_114_reverse.json",
            json!({"base": "v52_114.json", "reverse": "v52_114_reverse.json", "reverse_at3": 95}),
        ));
        assert!(e.contains("reverse_at3 写 95") && e.contains("复算 96"), "{}", e);
    }

    #[test]
    fn 写库顺序_倒序挪动名单写错必须报错() {
        let e = err_of(&c(
            "order",
            "bench/results/v52_114_reverse.json",
            json!({"base": "v52_114.json", "reverse": "v52_114_reverse.json", "reverse_moved": ["M01"]}),
        ));
        assert!(e.contains("reverse_moved 写「M01」") && e.contains("复算「A01」"), "{}", e);
    }

    #[test]
    fn 写库顺序_打乱挪动数写错必须报错() {
        let e = err_of(&c(
            "order",
            "bench/results/v52_114_reverse.json",
            json!({"base": "v52_114.json", "reverse": "v52_114_reverse.json",
                   "shuffle": "v52_114_shuffle7.json", "shuffle_moved_n": 1}),
        ));
        assert!(e.contains("shuffle_moved_n 写 1") && e.contains("复算 0"), "{}", e);
    }

    #[test]
    fn 写库顺序_逆序at1写错必须报错() {
        let e = err_of(&c(
            "order",
            "bench/results/v52_114_reverse.json",
            json!({"base": "v52_114.json", "reverse": "v52_114_reverse.json", "reverse_at1": 72}),
        ));
        assert!(e.contains("reverse_at1 写 72") && e.contains("复算 71"), "{}", e);
    }

    #[test]
    fn 并发_档数写错必须报错() {
        let e = err_of(&c(
            "conc",
            "bench/results/concurrency.json",
            json!({"tiers": 4, "extra": ["concurrency32.json"]}),
        ));
        assert!(e.contains("tiers 写 4") && e.contains("复算 5"), "{}", e);
    }

    #[test]
    fn 并发_每档命中写多必须报错() {
        let e = err_of(&c(
            "conc",
            "bench/results/concurrency.json",
            json!({"hit1": 217, "extra": ["concurrency32.json"]}),
        ));
        assert!(e.contains("hit@1 写 217") && e.contains("并发 1 是 216"), "{}", e);
    }

    #[test]
    fn 并发_逐轮命中写错必须报错() {
        let e = err_of(&c(
            "conc",
            "bench/results/concurrency.json",
            json!({"per_round_each": [72, 72, 71], "extra": ["concurrency32.json"]}),
        ));
        assert!(e.contains("per_round@1 写 [72, 72, 71]"), "{}", e);
    }

    #[test]
    fn 并发_错误数写多必须报错() {
        let e = err_of(&c(
            "conc",
            "bench/results/concurrency.json",
            json!({"errors": 1, "extra": ["concurrency32.json"]}),
        ));
        assert!(e.contains("errors 写 1") && e.contains("复算 0"), "{}", e);
    }

    #[test]
    fn 吞吐_峰值qps写高必须报错() {
        let e = err_of(&c(
            "through",
            "bench/results/concurrency.json",
            json!({"files": ["concurrency.json", "concurrency32.json"], "qps_max": 21.0}),
        ));
        assert!(e.contains("qps_max 写 21") && e.contains("复算 20.2"), "{}", e);
    }

    #[test]
    fn 吞吐_最大p50写错必须报错() {
        let e = err_of(&c(
            "through",
            "bench/results/concurrency.json",
            json!({"files": ["concurrency.json", "concurrency32.json"], "p50_max": 1900.0}),
        ));
        assert!(e.contains("p50_max 写 1900") && e.contains("复算 1950"), "{}", e);
    }

    #[test]
    fn 吞吐_大库天花板写错必须报错() {
        let e = err_of(&c(
            "through",
            "bench/results/concurrency.json",
            json!({"files": ["concurrency.json", "concurrency32.json"],
                   "warm": "concurrency_big_warm1.json", "big_qps": 10.0}),
        ));
        assert!(e.contains("big_qps 写 10") && e.contains("复算 13.4"), "{}", e);
    }

    #[test]
    fn 吞吐_大库8并发p50写错必须报错() {
        let e = err_of(&c(
            "through",
            "bench/results/concurrency.json",
            json!({"files": ["concurrency.json", "concurrency32.json"],
                   "big": "concurrency_big.json", "big_p50": 690.0}),
        ));
        assert!(e.contains("big_p50 写 690") && e.contains("复算 692.2"), "{}", e);
    }

    #[test]
    fn 写压_读基线p50写错必须报错() {
        let e = err_of(&c("wload", "bench/results/write_load.json", json!({"p50_8_base": 500.0})));
        assert!(e.contains("p50_8_base 写 500") && e.contains("复算 493.3"), "{}", e);
    }

    #[test]
    fn 写压_拖慢倍数写错必须报错() {
        let e = err_of(&c("wload", "bench/results/write_load.json", json!({"ratio1": 2.5})));
        assert!(e.contains("ratio1 写 2.5") && e.contains("复算 3.63"), "{}", e);
    }

    #[test]
    fn 写压_单条写耗时写错必须报错() {
        let e = err_of(&c("wload", "bench/results/write_load.json", json!({"p50_w1": 200.0})));
        assert!(e.contains("p50_w1 写 200") && e.contains("复算 236.2"), "{}", e);
    }

    #[test]
    fn 写压_去重条数写错必须报错() {
        let e = err_of(&c("wload", "bench/results/write_load.json", json!({"dedup_w8": 20})));
        assert!(e.contains("dedup_w8 写 20") && e.contains("复算 13"), "{}", e);
    }

    #[test]
    fn 注入口径_命中写错必须报错() {
        let e = err_of(&c("inject", "bench/results/inject_n3.json", json!({"at1": 71})));
        assert!(e.contains("at1 写 71") && e.contains("复算 72"), "{}", e);
    }

    #[test]
    fn 注入口径_差异名单写错必须报错() {
        let e = err_of(&c(
            "inject",
            "bench/results/inject_n3.json",
            json!({"diff": ["S01", "A01"]}),
        ));
        assert!(e.contains("diff 写「A01,S01」") && e.contains("复算「S01」"), "{}", e);
    }

    #[test]
    fn 注入门限_低档at1写错必须报错() {
        let e = err_of(&c(
            "inject",
            "bench/results/inject_n3.json",
            json!({"floors": [{"file": "inject_n3_f0.3.json", "floor": "0.3", "at1": 60}]}),
        ));
        assert!(e.contains("inject_n3_f0.3.json 的 at1 写 60") && e.contains("复算 59"), "{}", e);
    }

    #[test]
    fn 注入门限_高档零判写少必须报错() {
        let e = err_of(&c(
            "inject",
            "bench/results/inject_n3.json",
            json!({"floors": [{"file": "inject_n3_f0.5.json", "floor": "0.5", "empty": 70}]}),
        ));
        assert!(e.contains("inject_n3_f0.5.json 的 empty 写 70") && e.contains("复算 77"), "{}", e);
    }

    #[test]
    fn 报分口径_分母段数写错必须报错() {
        let e = err_of(&c("style", "bench/results/score_style.json", json!({"at1_paras": 50})));
        assert!(e.contains("at1_paras 写 50") && e.contains("复算 54"), "{}", e);
    }

    #[test]
    fn 报分口径_检验段数写错必须报错() {
        let e = err_of(&c("style", "bench/results/score_style.json", json!({"boost_paras": 10})));
        assert!(e.contains("boost_paras 写 10") && e.contains("复算 12"), "{}", e);
    }

    #[test]
    fn 报分口径_文档数写错必须报错() {
        let e = err_of(&c("style", "bench/results/score_style.json", json!({"docs": 33})));
        assert!(e.contains("docs 写 33") && e.contains("复算 34"), "{}", e);
    }

    #[test]
    fn 报分口径_违规数写多必须报错() {
        let e = err_of(&c("style", "bench/results/score_style.json", json!({"violations_count": 3})));
        assert!(e.contains("violations_count 写 3") && e.contains("复算 0"), "{}", e);
    }
}

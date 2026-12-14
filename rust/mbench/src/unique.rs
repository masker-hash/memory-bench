//! 字面唯一性体检：问句里有没有「全库只在一个条目里出现」的片段。
//!
//! 为什么要它：上一轮证明关键词规则一换题面就失效，这一轮把同一件事量到题上——
//! **如果一道题的问句里有 4–6 个字只在那一条语料里出现过，那它赢的是字面，不是理解。**
//! 这种题单独看是「送分」，堆在一起就会把总分抬到不该有的高度，而且换个说法就掉。
//!
//! 判据（都可机器算，不需要起服务）：
//! - 问句洗净（只留中英文数字），切 `--min`–`--max` 字的连续片段；
//! - 一个片段「独占」= 在语料里出现的条目集合非空，且全部落在该题金标里；
//! - 每题记最长独占长度与独占片段数；再按档、按命中/失手分开看。
//!
//! 它不说「题错了」，只说「这题有多依赖字面唯一」。真正要担心的是：
//! **命中题比失手题更依赖字面**——那就说明分数里有一部分是搜索引擎在背答案。

use std::collections::{BTreeMap, BTreeSet};
use std::fs;

use serde_json::Value;

use crate::{bank, score};

pub struct Doc {
    pub id: String,
    pub text: String,
}

pub struct Stat {
    pub id: String,
    pub band: String,
    pub maxlen: usize,
    pub n: usize,
    pub sample: String,
}

pub fn docs() -> Vec<Doc> {
    let mut v = Vec::new();
    for l in bank::CORPUS_RAW.lines() {
        let l = l.trim();
        if l.is_empty() {
            continue;
        }
        if let Ok(j) = serde_json::from_str::<Value>(l) {
            let id = j.get("id").and_then(Value::as_str).unwrap_or("").to_string();
            let text = format!(
                "{} {}",
                j.get("title").and_then(Value::as_str).unwrap_or(""),
                j.get("content").and_then(Value::as_str).unwrap_or("")
            );
            v.push(Doc { id, text });
        }
    }
    v
}

/// 只留中英文与数字：标点、空白都去掉，免得片段被标点切断
pub fn clean(q: &str) -> Vec<char> {
    q.chars().filter(|c| c.is_alphanumeric()).collect()
}

pub fn frags(s: &[char], min: usize, max: usize) -> Vec<String> {
    let mut out = Vec::new();
    for n in min..=max {
        if s.len() < n {
            break;
        }
        for i in 0..=(s.len() - n) {
            out.push(s[i..i + n].iter().collect());
        }
    }
    out
}

pub fn median(v: &mut Vec<usize>) -> f64 {    if v.is_empty() {
        return 0.0;
    }
    v.sort_unstable();
    let n = v.len();
    if n % 2 == 1 {
        v[n / 2] as f64
    } else {
        (v[n / 2 - 1] + v[n / 2]) as f64 / 2.0
    }
}

/// 严口径的拆数结果：剔掉「靠字面就能中」的题，剩下多少道、@1 是多少。
///
/// 存在的理由：对外那句「65.0% 要拆开说」以前只能手算，同一个人隔一轮就复算不出来。
/// 这里把它固定成一条线——独占 ≥ `minlen` 字且命中的题算「字面送的」，剔掉后重算分母。
pub struct Drop {
    pub n: usize,
    pub hit: usize,
    pub kept: usize,
    pub kept_hit: usize,
}

impl Drop {
    pub fn rate(&self) -> f64 {
        if self.kept == 0 {
            0.0
        } else {
            (1000.0 * self.kept_hit as f64 / self.kept as f64).round() / 10.0
        }
    }
}

pub fn split_drop(rows: &[Stat], hit: &BTreeSet<String>, minlen: usize) -> Drop {
    let dropped: Vec<&Stat> = rows.iter().filter(|r| r.n > 0 && r.maxlen >= minlen).collect();
    let n = dropped.len();
    let dhit = dropped.iter().filter(|r| hit.contains(&r.id)).count();
    let kept = rows.len() - n;
    let kept_hit = hit.len().saturating_sub(dhit);
    Drop { n, hit: dhit, kept, kept_hit }
}

/// 逐题算独占片段；`hit` 是 @1 命中的题号集合（为空则只算字面、不算命中）。
pub fn analyse(min: usize, max: usize, hit: &BTreeSet<String>) -> Vec<Stat> {
    let d = docs();
    let idx: Vec<&str> = d.iter().map(|x| x.id.as_str()).collect();
    let mut rows = Vec::new();
    for q in &bank::questions() {
        let gold: BTreeSet<usize> = q
            .gold
            .iter()
            .filter_map(|g| idx.iter().position(|x| x == g))
            .collect();
        let chars = clean(&q.q);
        let mut best = 0usize;
        let mut cnt = 0usize;
        let mut best_frag = String::new();
        for f in frags(&chars, min, max) {
            let hitdoc: Vec<usize> = d
                .iter()
                .enumerate()
                .filter(|(_, doc)| doc.text.contains(&f))
                .map(|(i, _)| i)
                .collect();
            if hitdoc.is_empty() {
                continue;
            }
            if hitdoc.iter().all(|i| gold.contains(i)) {
                cnt += 1;
                let n = f.chars().count();
                if n > best {
                    best = n;
                    best_frag = f;
                }
            }
        }
        rows.push(Stat {
            id: q.id.clone(),
            band: q.band.clone(),
            maxlen: best,
            n: cnt,
            sample: best_frag,
        });
    }
    let _ = hit;
    rows
}

/// 从答案文件算 @1 命中的题号
pub fn hit_ids(answers: &str) -> Result<BTreeSet<String>, String> {
    let txt = fs::read_to_string(answers).map_err(|e| format!("读不了 {}：{}", answers, e))?;
    let ans = score::load_answers(&txt)?;
    let r = score::grade(&bank::questions(), &bank::absents(), &ans, 100)?;
    let mut out = BTreeSet::new();
    if let Some(m) = r.get("ranks").and_then(Value::as_object) {
        for (k, v) in m {
            let rk = v.as_u64().or_else(|| v.as_f64().map(|f| f as u64)).unwrap_or(99);
            if rk <= 1 {
                out.insert(k.clone());
            }
        }
    }
    Ok(out)
}

/// 给台账用的几个数（都会在 `mbench unique` 里原样打印，别处不另算一套）
pub fn metrics(answers: &str) -> Result<BTreeMap<String, f64>, String> {
    let rows = analyse(3, 6, &BTreeSet::new());
    let strict_rows = analyse(4, 6, &BTreeSet::new());
    let hit = hit_ids(answers)?;
    let total = rows.len() as f64;
    let any: Vec<&Stat> = rows.iter().filter(|r| r.n > 0).collect();
    let strict: Vec<&Stat> = strict_rows.iter().filter(|r| r.n > 0).collect();
    let any_hit = any.iter().filter(|r| hit.contains(&r.id)).count() as f64;
    let strict_hit = strict.iter().filter(|r| hit.contains(&r.id)).count() as f64;
    let rest_n = total - strict.len() as f64;
    let rest_hit = hit.len() as f64 - strict_hit;
    let mut m = BTreeMap::new();
    m.insert("any".to_string(), any.len() as f64);
    m.insert("any_hit".to_string(), any_hit);
    m.insert(
        "any_rate".to_string(),
        if any.is_empty() { 0.0 } else { (100.0 * any_hit / any.len() as f64 * 10.0).round() / 10.0 },
    );
    m.insert("strict".to_string(), strict.len() as f64);
    m.insert("strict_hit".to_string(), strict_hit);
    m.insert("rest_n".to_string(), rest_n);
    let rest3_n = total - any.len() as f64;
    let rest3_hit = hit.len() as f64 - any_hit;
    m.insert("rest3_n".to_string(), rest3_n);
    m.insert(
        "rest3_at1".to_string(),
        if rest3_n <= 0.0 { 0.0 } else { (100.0 * rest3_hit / rest3_n * 10.0).round() / 10.0 },
    );
    m.insert("rest_at1".to_string(), (100.0 * rest_hit / rest_n * 10.0).round() / 10.0);
    Ok(m)
}

fn main_run(args: &[String], min: usize, max: usize) -> Result<i32, String> {
    if docs().is_empty() {
        return Err("语料是空的，读不到 bank::CORPUS_RAW".into());
    }
    let rows = analyse(min, max, &BTreeSet::new());

    let apath = args
        .iter()
        .position(|a| a == "--answers")
        .and_then(|i| args.get(i + 1))
        .cloned();
    let hit = match &apath {
        Some(p) => Some(hit_ids(p)?),
        None => None,
    };

    println!();
    println!("字面唯一性体检：问句里有多少「全库只在一个条目出现」的片段");
    println!("（片段 {}-{} 字；出现在语料里的条目全部落在金标里，才算独占）", min, max);
    println!();

    let with_any = rows.iter().filter(|r| r.n > 0).count();
    let mut lens: Vec<usize> = rows.iter().map(|r| r.maxlen).collect();
    let med = median(&mut lens);
    let long6 = rows.iter().filter(|r| r.maxlen >= 6).count();
    let long8 = rows.iter().filter(|r| r.maxlen >= 8).count();
    println!("一、全卷");
    println!(
        "  {} 道题里 {} 道（{:.0}%）有独占片段；最长独占长度中位 {:.0} 字",
        rows.len(),
        with_any,
        100.0 * with_any as f64 / rows.len() as f64,
        med
    );
    println!("  最长独占 ≥6 字：{} 道；≥8 字：{} 道", long6, long8);
    println!();

    println!("二、按档（题数 / 有独占 / 最长中位）");
    let mut by: BTreeMap<String, Vec<&Stat>> = BTreeMap::new();
    for r in &rows {
        by.entry(r.band.clone()).or_default().push(r);
    }
    for (b, v) in &by {
        let a = v.iter().filter(|r| r.n > 0).count();
        let mut ls: Vec<usize> = v.iter().map(|r| r.maxlen).collect();
        println!("  {:<10} {:>3} / {:>3} / {:.0} 字", b, v.len(), a, median(&mut ls));
    }
    println!();

    if let Some(hit) = &hit {
        let h: Vec<&Stat> = rows.iter().filter(|r| hit.contains(&r.id)).collect();
        let m: Vec<&Stat> = rows.iter().filter(|r| !hit.contains(&r.id)).collect();
        let hh = h.iter().filter(|r| r.n > 0).count();
        let mm = m.iter().filter(|r| r.n > 0).count();
        let mut hl: Vec<usize> = h.iter().map(|r| r.maxlen).collect();
        let mut ml: Vec<usize> = m.iter().map(|r| r.maxlen).collect();
        println!("三、命中 vs 失手（@1）");
        println!(
            "  命中的 {} 道：有独占 {} 道（{:.0}%），最长中位 {:.0} 字",
            h.len(),
            hh,
            100.0 * hh as f64 / h.len() as f64,
            median(&mut hl)
        );
        println!(
            "  失手的 {} 道：有独占 {} 道（{:.0}%），最长中位 {:.0} 字",
            m.len(),
            mm,
            100.0 * mm as f64 / m.len() as f64,
            median(&mut ml)
        );
        println!();
        let dh = 100.0 * hh as f64 / h.len() as f64 - 100.0 * mm as f64 / m.len() as f64;
        if dh > 15.0 {
            println!("  结论：命中题更依赖字面唯一（差 {:+.0} 个百分点）——分数里有一部分是「问句里的词只在那一条里出现过」。", dh);
        } else if dh < -15.0 {
            println!("  结论：反倒是失手题更依赖字面唯一（差 {:+.0} 个百分点）——命中不是靠背字面。", dh);
        } else {
            println!("  结论：两边差不多（差 {:+.0} 个百分点）——字面唯一不是命中与失手的分界线。", dh);
        }
        println!();

        // 五、严口径：对外报数必须拆开的那一段，这轮开始由这里算，不再手算。
        // 三档一起打（≥3 / ≥4 / ≥5），因为 `docs/字面唯一.md` 那张表就是这三行——
        // 文档上的每个数都得能从一条命令里复算出来。
        println!("五、严口径（独占 ≥N 字，命中的算「字面送的」）");
        for minlen in [3usize, 4, 5] {
            let d = split_drop(&rows, hit, minlen);
            println!(
                "  ≥{} 字：{:>2} 道有独占，其中命中 {:>2} 道；剔掉后剩 {:>3} 道，@1 = {:.1}%",
                minlen,
                d.n,
                d.hit,
                d.kept,
                d.rate()
            );
        }
        println!(
            "  全卷 @1 = {:.1}%——对外报这个数时必须带「剔掉后」那一行",
            if rows.is_empty() { 0.0 } else { 100.0 * hit.len() as f64 / rows.len() as f64 }
        );
        println!();
    }

    let mut top: Vec<&Stat> = rows.iter().filter(|r| r.n > 0).collect();
    top.sort_by(|a, b| b.maxlen.cmp(&a.maxlen).then(b.n.cmp(&a.n)));
    println!("四、字面最独的几道（最长独占 / 片段 / 题号 / 档）");
    for r in top.iter().take(8) {
        println!("  {} 字  「{}」  {}  {}", r.maxlen, r.sample, r.id, r.band);
    }
    println!();
    println!("注意：这个数只说「多依赖字面」，不说「题错了」——语料里本来就有专有名词（NAS 型号、人名），");
    println!("那些字眼只该出现一次，出现多次反而是重复录入。真要看的是「命中 vs 失手」那一节的差。");
    println!();
    Ok(0)
}

pub fn run(args: &[String]) -> Result<i32, String> {
    let min = args
        .iter()
        .position(|a| a == "--min")
        .and_then(|i| args.get(i + 1))
        .and_then(|s| s.parse::<usize>().ok())
        .unwrap_or(3);
    let max = args
        .iter()
        .position(|a| a == "--max")
        .and_then(|i| args.get(i + 1))
        .and_then(|s| s.parse::<usize>().ok())
        .unwrap_or(6);
    main_run(args, min, max)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn st(id: &str, maxlen: usize, n: usize) -> Stat {
        Stat {
            id: id.to_string(),
            band: "fact".to_string(),
            maxlen,
            n,
            sample: String::new(),
        }
    }

    #[test]
    fn 拆分_三字独占不许算进严口径() {
        let rows = vec![st("A01", 3, 4), st("A02", 6, 1), st("A03", 0, 0)];
        let hit: BTreeSet<String> = ["A01", "A02"].iter().map(|s| s.to_string()).collect();
        let d = split_drop(&rows, &hit, 4);
        assert_eq!(d.n, 1, "只有 ≥4 字的那道算字面送的");
        assert_eq!(d.hit, 1);
        assert_eq!(d.kept, 2);
        assert_eq!(d.rate(), 50.0);
    }

    #[test]
    fn 拆分_剔掉后分子分母都要缩() {
        let rows = vec![st("A01", 5, 2), st("A02", 0, 0), st("A03", 0, 0)];
        // 命中的只有 A01：剔掉它，剩下 2 道一道都没中
        let hit: BTreeSet<String> = ["A01".to_string()].into_iter().collect();
        let d = split_drop(&rows, &hit, 4);
        assert_eq!((d.n, d.hit, d.kept, d.kept_hit), (1, 1, 2, 0));
        assert_eq!(d.rate(), 0.0);
    }
}

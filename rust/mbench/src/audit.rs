//! 题库体检：只读，不改题。100 真题 + 14 假题 + 118 条语料的内部一致性。
//!
//! 数据从二进制里内嵌的那份读（`bank::*`）——`verify` 已经保证它和 `bench/v2/*.jsonl`
//! 逐字节一致，所以这里不用再看路径，也不怕 cwd 站错地方。

use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

use crate::bank;

pub const BANDS: [(&str, usize); 13] = [
    ("fact", 9),
    ("alias", 8),
    ("hard", 8),
    ("superseded", 7),
    ("scope", 5),
    ("pref", 8),
    ("event", 8),
    ("time", 14),
    ("multi", 12),
    ("longdoc", 6),
    ("count", 3),
    ("expire", 6),
    ("conflict", 6),
];

pub struct Report {
    pub ok: usize,
    pub bad: Vec<String>,
}

impl Report {
    pub fn new() -> Self {
        Report { ok: 0, bad: Vec::new() }
    }
    pub fn ck(&mut self, cond: bool, label: &str, detail: &str) {
        if cond {
            self.ok += 1;
            println!("[OK]  {}{}", label, if detail.is_empty() { String::new() } else { format!("  {}", detail) });
        } else {
            self.bad.push(label.to_string());
            println!("[!!]  {}{}", label, if detail.is_empty() { String::new() } else { format!("  {}", detail) });
        }
    }
    pub fn ok(&self) -> bool {
        self.bad.is_empty()
    }
}

impl Default for Report {
    fn default() -> Self {
        Self::new()
    }
}

fn s<'a>(v: &'a Value, k: &str) -> &'a str {
    v.get(k).and_then(Value::as_str).unwrap_or("")
}

fn arr<'a>(v: &'a Value, k: &str) -> Vec<&'a str> {
    v.get(k)
        .and_then(Value::as_array)
        .map(|a| a.iter().filter_map(Value::as_str).collect())
        .unwrap_or_default()
}

fn chars(x: &str) -> usize {
    x.chars().count()
}

/// 正文里有没有阿拉伯数字或中文数字（对应体检里那条正则）
fn has_number(t: &str) -> bool {
    if t.chars().any(|c| c.is_ascii_digit()) {
        return true;
    }
    t.chars().any(|c| "一二两三四五六七八九十百".contains(c))
}

fn load(raw: &str) -> Vec<Value> {
    raw.lines()
        .filter(|l| !l.trim().is_empty())
        .map(|l| serde_json::from_str::<Value>(l).expect("题库有一行不是合法 JSON"))
        .collect()
}

pub fn run() -> Result<Report, String> {
    run_data(bank::QUESTIONS_RAW, bank::ABSENT_RAW, bank::CORPUS_RAW)
}

/// 跟 `run()` 是同一套判定，只是数据从参数来——这样测试能喂一份改坏的数据，
/// 断言它红在对的那一项，不必动编译进去的那份。
pub fn run_data(q_raw: &str, n_raw: &str, c_raw: &str) -> Result<Report, String> {
    let qs = load(q_raw);
    let ng = load(n_raw);
    let cor = load(c_raw);
    let mut r = Report::new();

    println!("=== 规模 ===");
    r.ck(qs.len() == 100, "真题 100 道", &format!("实际 {}", qs.len()));
    r.ck(ng.len() == 14, "假题 14 道", &format!("实际 {}", ng.len()));
    r.ck(cor.len() == 118, "语料 118 条", &format!("实际 {}", cor.len()));

    println!("=== 编号 ===");
    let mut qid: BTreeMap<&str, usize> = BTreeMap::new();
    for q in &qs {
        *qid.entry(s(q, "id")).or_insert(0) += 1;
    }
    let mut nid: BTreeMap<&str, usize> = BTreeMap::new();
    for q in &ng {
        *nid.entry(s(q, "id")).or_insert(0) += 1;
    }
    let dupq: Vec<&&str> = qid.iter().filter(|(_, v)| **v > 1).map(|(k, _)| k).collect();
    r.ck(dupq.is_empty(), "真题题号不重复", &format!("重复：{:?}", dupq));
    r.ck(nid.values().all(|v| *v == 1), "假题题号不重复", "");
    let cross: Vec<&&str> = qid.keys().filter(|k| nid.contains_key(**k)).collect();
    r.ck(cross.is_empty(), "真题与假题编号不交叉", "");
    let want_n: Vec<String> = (1..=14).map(|i| format!("N{:02}", i)).collect();
    let got_n: Vec<&str> = nid.keys().copied().collect();
    r.ck(got_n == want_n.iter().map(String::as_str).collect::<Vec<_>>(), "假题正好 N01–N14", &format!("实际 {:?}", &got_n[..got_n.len().min(3)]));

    let mut cid: BTreeMap<&str, usize> = BTreeMap::new();
    for c in &cor {
        *cid.entry(s(c, "id")).or_insert(0) += 1;
    }
    let dupc: Vec<&&str> = cid.iter().filter(|(_, v)| **v > 1).map(|(k, _)| k).collect();
    r.ck(dupc.is_empty(), "语料编号不重复", &format!("重复：{:?}", dupc));

    println!("=== 答案与语料对得上 ===");
    let corp: BTreeSet<&str> = cid.keys().copied().collect();
    let mut miss: Vec<String> = Vec::new();
    for q in &qs {
        for g in arr(q, "gold") {
            if !corp.contains(g) {
                miss.push(format!("{}:{}", s(q, "id"), g));
            }
        }
    }
    r.ck(miss.is_empty(), "每道真题的答案 id 都在语料里", &format!("缺 {:?}", &miss[..miss.len().min(5)]));
    let empty_gold: Vec<&str> = qs.iter().filter(|q| arr(q, "gold").is_empty()).map(|q| s(q, "id")).collect();
    r.ck(empty_gold.is_empty(), "没有空答案的真题", &format!("空的：{:?}", empty_gold));

    let mut n_missing: Vec<String> = Vec::new();
    for q in &qs {
        for n in arr(q, "needs") {
            if !corp.contains(n) {
                n_missing.push(format!("{}:{}", s(q, "id"), n));
            }
        }
    }
    r.ck(n_missing.is_empty(), "needs 里的 id 都在语料里", &format!("缺 {:?}", &n_missing[..n_missing.min_len(5)]));

    let mut n_nogold: Vec<&str> = Vec::new();
    for q in &qs {
        let needs = arr(q, "needs");
        if needs.is_empty() {
            continue;
        }
        let ns: BTreeSet<&str> = needs.into_iter().collect();
        if !arr(q, "gold").iter().all(|g| ns.contains(g)) {
            n_nogold.push(s(q, "id"));
        }
    }
    r.ck(n_nogold.is_empty(), "有 needs 的题，gold 必须在 needs 里（否则两套口径打架）", &format!("打架：{:?}", &n_nogold[..n_nogold.len().min(5)]));
    println!("     多答案题（needs 多于一条）：{} 道", qs.iter().filter(|q| arr(q, "needs").len() > 1).count());

    println!("=== 分档 ===");
    let mut bands: BTreeMap<&str, usize> = BTreeMap::new();
    for q in &qs {
        *bands.entry(s(q, "band")).or_insert(0) += 1;
    }
    for (b, n) in BANDS {
        let got = bands.get(b).copied().unwrap_or(0);
        r.ck(got == n, &format!("档 {:<10} {} 道", b, n), &format!("实际 {}", got));
    }
    let extra: Vec<&&str> = bands.keys().filter(|b| !BANDS.iter().any(|(x, _)| x == *b)).collect();
    r.ck(extra.is_empty(), "没有未登记的新档位", &format!("多出：{:?}", extra));
    let sum: usize = bands.values().sum();
    r.ck(sum == 100, "各档加起来 = 100", &format!("实际 {}", sum));

    println!("=== 问句本身 ===");
    let mut qtext: BTreeMap<&str, usize> = BTreeMap::new();
    for q in &qs {
        *qtext.entry(s(q, "q").trim()).or_insert(0) += 1;
    }
    let dup: Vec<&&str> = qtext.iter().filter(|(_, v)| **v > 1).map(|(k, _)| k).collect();
    r.ck(dup.is_empty(), "没有两句一模一样的问句", &format!("重复：{:?}", &dup[..dup.len().min(3)]));
    let short: Vec<String> = qs.iter().filter(|q| chars(s(q, "q")) < 4).map(|q| format!("{}({})", s(q, "id"), chars(s(q, "q")))).collect();
    r.ck(short.is_empty(), "没有过短的问句（<4 字）", &format!("{:?}", &short[..short.len().min(5)]));
    let long_: Vec<String> = qs.iter().filter(|q| chars(s(q, "q")) > 60).map(|q| format!("{}({})", s(q, "id"), chars(s(q, "q")))).collect();
    r.ck(long_.is_empty(), "没有超长问句（>60 字）", &format!("{:?}", &long_[..long_.len().min(5)]));
    let mut leak: Vec<String> = Vec::new();
    for q in &qs {
        for g in arr(q, "gold") {
            if s(q, "q").contains(g) {
                leak.push(format!("{}({})", s(q, "id"), g));
            }
        }
    }
    r.ck(leak.is_empty(), "问句里没有直接写出答案编号", &format!("{:?}", &leak[..leak.len().min(5)]));

    // count 档：问句得真在问数量，答案也得真能数出来
    let ask = ["几", "多少", "一共", "共"];
    let mut bad_count: Vec<String> = Vec::new();
    for q in &qs {
        if s(q, "band") != "count" {
            continue;
        }
        let asks_num = ask.iter().any(|w| s(q, "q").contains(w));
        let golds = arr(q, "gold");
        let mut txt = String::new();
        for g in &golds {
            if let Some(c) = cor.iter().find(|c| s(c, "id") == *g) {
                txt.push_str(s(c, "content"));
            }
        }
        let has_num = has_number(&txt);
        if !asks_num || golds.is_empty() || !has_num {
            bad_count.push(format!(
                "{}（问数量={}，金标 {} 条，正文带数字={}）",
                s(q, "id"),
                if asks_num { "是" } else { "否" },
                golds.len(),
                if has_num { "是" } else { "否" }
            ));
        }
    }
    r.ck(bad_count.is_empty(), "count 档的题真在问数量，金标能数", &format!("可疑：{}", bad_count.join("; ")));
    for q in qs.iter().filter(|q| s(q, "band") == "count") {
        println!("     {} 问句：{}（金标 {} 条）", s(q, "id"), s(q, "q"), arr(q, "gold").len());
    }

    println!("=== 语料质量 ===");
    let empty: Vec<&str> = cor.iter().filter(|c| s(c, "content").trim().is_empty()).map(|c| s(c, "id")).collect();
    r.ck(empty.is_empty(), "没有空正文的语料", &format!("{:?}", &empty[..empty.len().min(5)]));
    let notitle: Vec<&str> = cor.iter().filter(|c| s(c, "title").trim().is_empty()).map(|c| s(c, "id")).collect();
    r.ck(notitle.is_empty(), "每条语料都有标题", &format!("{:?}", &notitle[..notitle.len().min(5)]));
    let mut lens: Vec<usize> = cor.iter().map(|c| chars(s(c, "content"))).collect();
    lens.sort_unstable();
    r.ck(*lens.first().unwrap_or(&0) >= 10, "最短正文 ≥10 字", &format!("最短 {}", lens.first().copied().unwrap_or(0)));
    r.ck(*lens.last().unwrap_or(&0) <= 4000, "最长正文 ≤4000 字（免得一段吃掉整个上下文）", &format!("最长 {}", lens.last().copied().unwrap_or(0)));
    println!("     正文长度：中位 {} 字，均值 {} 字", lens[lens.len() / 2], lens.iter().sum::<usize>() / lens.len());

    println!("=== 假题不该在库里 ===");
    let cor_text: String = cor.iter().map(|c| format!("{}{}", s(c, "title"), s(c, "content"))).collect::<Vec<_>>().join("\n");
    let hit: Vec<&str> = ng
        .iter()
        .filter(|q| arr(q, "must_absent").iter().any(|w| !w.is_empty() && cor_text.contains(w)))
        .map(|q| s(q, "id"))
        .collect();
    r.ck(hit.is_empty(), "假题标记的「不该出现词」语料里确实没有", &format!("命中：{:?}", &hit[..hit.len().min(5)]));

    Ok(r)
}

trait MinLen {
    fn min_len(&self, n: usize) -> usize;
}
impl MinLen for Vec<String> {
    fn min_len(&self, n: usize) -> usize {
        self.len().min(n)
    }
}

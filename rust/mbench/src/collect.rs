//! 收分：把别人交上来的一份成绩核完，再排成一张能比的表。
//!
//! 用法：
//!   mbench collect 验 提交目录/           逐份核，打印「上表 / 退回 + 原因」
//!   mbench collect 表 提交目录/ [--写]     打印 markdown 表；--写 直接写进 README 的标记块
//!
//! 一份提交要包含 `我的成绩.json`（`mbench score --out` 生成）与 `result.jsonl`。
//! 核六件：口径（qset=100 / n=100 / absent_total 0 或 14）、指纹（100 或 114）、
//! 环境（嵌入非退化、写入顺序 638611d6）、重判一致（at1/at3/hit/假题/分档/逐题排名）、
//! 抽 5 道排名对得上、排第 1 那条确实在标准答案里。
//!
//! 跟旧 `收分.py` 的两处差别，写在这儿免得下次困惑：
//! - 旧版两份副本的指纹常量还停在 0.50（`f408025d…` / `9fd8c72c…`），口径却已经改成 100 题，
//!   等于「按 100 题收、拿 0.50 的指纹卡」，谁都交不上来。这里改成现役 `08848daf…` / `f432fa08…`。
//! - 抽样从 Python `random.sample(seed=0)` 改成「按题号排序后等距取 5 道」：只要确定性，不必复刻 MT19937。

use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

use serde_json::{json, Value};

use crate::{bank, pack, score};

pub const MARK_S: &str = "<!-- 榜单:开始 -->";
pub const MARK_E: &str = "<!-- 榜单:结束 -->";
const NOTE: &str = "第一名／前三条／前五条的分母都是 100 道真题（0.51 起）；92 / 106 / 62 / 12 是老口径，只在命令行复测，不上表；「假题给了条目」只有 114 行才有数。标着「离线基线」的三行是包内自带的参照尺（关键词／纯向量／两路融合，不调模型、不联网），用来看分数的下限，不是别人的提交。";

fn strip_bom(s: &str) -> &str {
    s.trim_start_matches('\u{feff}')
}

fn read_json(p: &Path) -> Result<Value, String> {
    let t = fs::read_to_string(p).map_err(|e| format!("读不了 {}：{}", p.display(), e))?;
    serde_json::from_str(strip_bom(&t)).map_err(|e| format!("{} 不是合法 JSON：{}", p.display(), e))
}

fn f1(v: &Value, k: &str) -> f64 {
    v.get(k).and_then(Value::as_f64).unwrap_or(0.0)
}

struct Verdict {
    ok: bool,
    band: String,
    bad: Vec<String>,
    warn: Vec<String>,
}

/// 核一份成绩单
fn verdict(path: &Path) -> Result<Verdict, String> {
    let mut bad: Vec<String> = Vec::new();
    let mut warn: Vec<String> = Vec::new();
    let mut band = String::new();
    let d = match read_json(path) {
        Ok(d) => d,
        Err(e) => {
            return Ok(Verdict { ok: false, band, bad: vec![e], warn })
        }
    };

    for k in ["bench", "fingerprint", "qset", "at1", "at3", "hit", "n", "bands", "ranks", "rows"] {
        if d.get(k).is_none() {
            bad.push(format!("缺字段 {}", k));
        }
    }
    if !bad.is_empty() {
        return Ok(Verdict { ok: false, band, bad, warn });
    }

    let bench = d.get("bench").map(|v| v.to_string()).unwrap_or_default();
    if !bench.contains(bank::BUILD) {
        bad.push(format!("版本是 {}，只收 {} 这一批", bench.trim_matches('"'), bank::BUILD));
    }

    let qs = bank::questions();
    let ng = bank::absents();
    let fp = d["fingerprint"].as_str().unwrap_or("");
    let fp100 = bank::fingerprint(&qs, &[]);
    let fp114 = bank::fingerprint(&qs, &ng);
    if fp != bank::FP_100 && fp != bank::FP_114 {
        bad.push(format!(
            "指纹 {} 不是现役两个之一（100 的 {}、114 的 {}），八成是旧口径",
            fp,
            bank::FP_100,
            bank::FP_114
        ));
    } else {
        let now = if fp == bank::FP_114 { &fp114 } else { &fp100 };
        if fp != now {
            bad.push(format!("指纹 {} 与现算的 {} 对不上——要么题被改过，要么成绩单被手改", fp, now));
        }
    }

    let absent_total = d.get("absent_total").and_then(Value::as_u64).unwrap_or(0);
    let qset = d.get("qset").and_then(Value::as_u64).unwrap_or(0);
    if qset != 100 {
        bad.push(format!("qset 是 {}，只收 100（114 口径也是 100 道真题）", qset));
    }
    if absent_total != 0 && absent_total != 14 {
        bad.push(format!("absent_total 是 {}，既不是 0 也不是 14，口径不明", absent_total));
    }
    band = if absent_total == 14 { "114 道（真题 100 + 假题 14）".into() } else { "100 道（只真题）".into() };
    let n = d.get("n").and_then(Value::as_u64).unwrap_or(0);
    if n != 100 {
        bad.push(format!("n 是 {}，100 道口径必须是 100", n));
    }

    let env = d.get("env").cloned().unwrap_or(json!({}));
    let q = env.get("embed_quality").and_then(Value::as_str).unwrap_or("").to_lowercase();
    if q.contains("degraded") {
        bad.push(format!(
            "嵌入是退化档（{}），这份分数不成立",
            env.get("embed_quality").unwrap_or(&Value::Null)
        ));
    } else if q.is_empty() {
        warn.push("结果里没有 embed_quality，核不了是真向量还是退化哈希".into());
    }
    match env.get("corpus_fp").and_then(Value::as_str) {
        Some(c) if c != bank::FP_SEQ => {
            bad.push(format!("写入顺序指纹是 {}，不是本批的 {}", c, bank::FP_SEQ))
        }
        None => warn.push("没带写入顺序指纹（env.corpus_fp），查不了顺序对分数的影响".into()),
        _ => {}
    }
    if d.get("policy").and_then(Value::as_str).unwrap_or("").is_empty() {
        warn.push("没写策略口径（默认策略／调过策略），表里会显示「未写」".into());
    }
    if d.get("backend").and_then(Value::as_str).unwrap_or("").is_empty() {
        warn.push("没写 backend 代号，表里会用文件名顶上".into());
    }

    // 重判：拿 result.jsonl 逐题再算一遍
    let rj = path.with_file_name("result.jsonl");
    if !rj.is_file() {
        bad.push("没有 result.jsonl —— 字段核得再对，也没有逐题证据，退回".into());
        return Ok(Verdict { ok: bad.is_empty(), band, bad, warn });
    }
    let txt = match fs::read_to_string(&rj) {
        Ok(t) => t,
        Err(e) => {
            bad.push(format!("result.jsonl 读不了：{}", e));
            return Ok(Verdict { ok: false, band, bad, warn });
        }
    };
    let ans = match score::load_answers(&txt) {
        Ok(a) => a,
        Err(e) => {
            bad.push(format!("result.jsonl 读不了：{}", e));
            return Ok(Verdict { ok: false, band, bad, warn });
        }
    };
    let r = score::grade(&qs, &ng, &ans, if absent_total == 14 { 114 } else { 100 })?;
    for k in ["at1", "at3", "hit", "n", "absent_answered", "absent_total"] {
        let a = (f1(&d, k) * 10.0).round() / 10.0;
        let b = (f1(&r, k) * 10.0).round() / 10.0;
        if a != b {
            bad.push(format!(
                "重判不一致：{} 报 {}，重判 {}",
                k,
                d.get(k).unwrap_or(&Value::Null),
                r.get(k).unwrap_or(&Value::Null)
            ));
        }
    }
    if d.get("bands") != r.get("bands") {
        bad.push("分档成绩与重判不一致（可能只报了总分，或分档被手改）".into());
    }
    if d.get("ranks") != r.get("ranks") {
        bad.push("逐题排名与重判不一致（ranks 对不上）".into());
    }

    // 抽 5 道：排名对得上，且第一名那条确实在标准答案里
    let mut rows_sub: Vec<&Value> = d
        .get("rows")
        .and_then(Value::as_array)
        .map(|a| a.iter().collect())
        .unwrap_or_default();
    let now_rows: BTreeMap<String, &Value> = r
        .get("rows")
        .and_then(Value::as_array)
        .map(|a| {
            a.iter()
                .filter_map(|x| x.get("id").and_then(Value::as_str).map(|i| (i.to_string(), x)))
                .collect()
        })
        .unwrap_or_default();
    rows_sub.retain(|x| {
        x.get("id")
            .and_then(Value::as_str)
            .map(|i| now_rows.contains_key(i))
            .unwrap_or(false)
    });
    rows_sub.sort_by_key(|x| x.get("id").and_then(Value::as_str).unwrap_or("").to_string());
    let picks: Vec<&Value> = if rows_sub.len() <= 5 {
        rows_sub.clone()
    } else {
        let step = rows_sub.len() / 5;
        (0..5).map(|i| rows_sub[i * step]).collect()
    };
    let gold_of = |id: &str| -> Vec<String> {
        qs.iter().chain(ng.iter()).find(|q| q.id == id).map(|q| q.gold.clone()).unwrap_or_default()
    };
    for x in picks {
        let id = x.get("id").and_then(Value::as_str).unwrap_or("");
        let mine = now_rows.get(id).copied().unwrap_or(&Value::Null);
        let sub_rank = x.get("rank").cloned().unwrap_or(Value::Null);
        let now_rank = mine.get("rank").cloned().unwrap_or(Value::Null);
        if sub_rank != now_rank {
            bad.push(format!("抽题 {}：报第 {} 名，重判第 {} 名", id, sub_rank, now_rank));
            continue;
        }
        if sub_rank == json!(1) {
            let gold = gold_of(id);
            let top0 = mine.get("top").and_then(Value::as_array).and_then(|a| a.first()).and_then(Value::as_str);
            if !gold.is_empty() && top0.map(|t| !gold.iter().any(|g| g == t)).unwrap_or(true) {
                bad.push(format!("抽题 {}：排第 1 的那条不在标准答案里", id));
            }
        }
    }

    Ok(Verdict { ok: bad.is_empty(), band, bad, warn })
}

struct Row {
    lib: String,
    band: String,
    policy: String,
    at1: f64,
    at3: f64,
    at5: Option<f64>,
    absent: String,
    date: String,
    bands: BTreeMap<String, (u64, u64)>,
}

fn at5_of(d: &Value, real: &std::collections::BTreeSet<String>) -> Option<(usize, usize)> {
    let ranks = d.get("ranks")?.as_object()?;
    if ranks.is_empty() || real.is_empty() {
        return None;
    }
    let hit = real
        .iter()
        .filter(|i| ranks.get(*i).and_then(Value::as_u64).map(|v| v <= 5).unwrap_or(false))
        .count();
    Some((hit, real.len()))
}

pub fn run(cmd: &str, dir: &str, write: bool) -> Result<i32, String> {
    let root = pack::find_root()?;
    let pub_dir = root.join("bench").join("_发布");
    let qs = bank::questions();
    let real: std::collections::BTreeSet<String> = qs.iter().map(|q| q.id.clone()).collect();

    let mut cands: Vec<PathBuf> = Vec::new();
    for pat in ["*.json"] {
        if let Ok(rd) = glob_dir(Path::new(dir), pat) {
            cands.extend(rd);
        }
    }
    if let Ok(rd) = glob_dir(Path::new(dir), "*/*.json") {
        cands.extend(rd);
    }
    cands.retain(|p| !p.file_name().unwrap_or_default().to_string_lossy().starts_with("result"));
    cands.sort();

    let mut rows: Vec<Row> = Vec::new();
    let mut rejected = 0usize;
    for p in &cands {
        let v = verdict(p)?;
        let stem = p.file_stem().unwrap_or_default().to_string_lossy().to_string();
        let d = read_json(p).unwrap_or(json!({}));
        let label = d.get("backend").and_then(Value::as_str).filter(|s| !s.is_empty()).map(String::from).unwrap_or(stem.clone());
        if !v.ok {
            rejected += 1;
            println!();
            println!("[X] {} —— 退回", stem);
            for b in &v.bad {
                println!("    · {}", b);
            }
            for w in &v.warn {
                println!("    ! {}", w);
            }
            continue;
        }
        let a5 = at5_of(&d, &real);
        println!();
        println!("[OK] {} —— 上表", stem);
        let mut filled: Vec<String> = Vec::new();
        if d.get("corpus_fingerprint").is_none() {
            filled.push(format!("语料指纹用包内算的 {}", bank::corpus_fingerprint()));
        }
        if d.get("order_fingerprint").is_none() {
            let rj = p.with_file_name("result.jsonl");
            let meta = fs::read_to_string(&rj).ok().and_then(|t| score::peek_meta(&t));
            match meta.as_ref().and_then(|m| m.get("env")).and_then(|e| e.get("corpus_fp")).and_then(Value::as_str) {
                Some(c) => filled.push(format!("顺序指纹取 result.jsonl 的 env（{}）", c)),
                None => filled.push("顺序指纹没处取，这一项空缺".into()),
            }
        }
        for f in &filled {
            println!("    + {}", f);
        }
        for w in &v.warn {
            println!("    ! {}", w);
        }
        let mut bands = BTreeMap::new();
        if let Some(o) = d.get("bands").and_then(Value::as_object) {
            for (k, val) in o {
                if let Some(a) = val.as_array() {
                    if a.len() == 2 {
                        bands.insert(
                            k.clone(),
                            (a[0].as_u64().unwrap_or(0), a[1].as_u64().unwrap_or(0)),
                        );
                    }
                }
            }
        }
        rows.push(Row {
            lib: label,
            band: v.band,
            policy: d.get("policy").and_then(Value::as_str).filter(|s| !s.is_empty()).map(String::from).unwrap_or("未写".into()),
            at1: f1(&d, "at1"),
            at3: f1(&d, "at3"),
            at5: a5.map(|(h, t)| (h as f64 * 1000.0 / t as f64).round() / 10.0),
            absent: format!(
                "{} / {}",
                d.get("absent_answered").and_then(Value::as_u64).unwrap_or(0),
                d.get("absent_total").and_then(Value::as_u64).unwrap_or(0)
            ),
            date: d.get("submit_time").and_then(Value::as_str).unwrap_or("").chars().take(10).collect(),
            bands,
        });
    }

    // 同家同口径同策略只留最新
    let mut newest: BTreeMap<(String, String, String), usize> = BTreeMap::new();
    for (i, r) in rows.iter().enumerate() {
        let k = (r.lib.clone(), r.band.clone(), r.policy.clone());
        match newest.get(&k) {
            Some(&j) if rows[j].date >= r.date => {}
            _ => {
                newest.insert(k, i);
            }
        }
    }
    let mut kept: Vec<&Row> = newest.values().map(|i| &rows[*i]).collect();
    kept.sort_by(|a, b| {
        b.at1.partial_cmp(&a.at1).unwrap_or(std::cmp::Ordering::Equal).then(a.lib.cmp(&b.lib))
    });

    let mut tbl = String::from("| 库 | 口径 | 策略 | 第一名 @1 | 前三条 @3 | 前五条 @5 | 假题给了条目 | 交的日期 |\n|---|---|---|---|---|---|---|---|\n");
    for r in &kept {
        let at5 = match r.at5 {
            Some(v) => format!("{:.1}%", v),
            None => "-".to_string(),
        };
        tbl.push_str(&format!(
            "| {} | {} | {} | {:.1}% | {:.1}% | {} | {} | {} |\n",
            r.lib, r.band, r.policy, r.at1, r.at3, at5, r.absent, r.date
        ));
    }
    println!();
    print!("{}", tbl);
    println!();
    println!("上了 {} 行（同家同口径只留最新），退回 {} 份。", kept.len(), rejected);

    if cmd == "表" && !kept.is_empty() {
        let mut order: Vec<String> = bank::BAND_ALL.iter().map(|s| s.to_string()).collect();
        for r in &kept {
            for b in r.bands.keys() {
                if !order.contains(b) {
                    order.push(b.clone());
                }
            }
        }
        let mut bt = String::from("| 档 | ");
        bt.push_str(&kept.iter().map(|r| r.lib.clone()).collect::<Vec<_>>().join(" | "));
        bt.push_str(" |\n|---|");
        bt.push_str(&vec!["---"; kept.len()].join("|"));
        bt.push_str("|\n");
        for b in &order {
            let cells: Vec<String> = kept
                .iter()
                .map(|r| match r.bands.get(b) {
                    // 题数不足 6 道的档打一个星号：3 道错 2 道的「33%」和 14 道错 2 道的「86%」
                    // 不是一回事，别让人拿小样本的百分比当结论
                    Some((h, t)) if *t < 6 => format!("{}/{}*", h, t),
                    Some((h, t)) => format!("{}/{}", h, t),
                    None => "-".to_string(),
                })
                .collect();
            bt.push_str(&format!("| {} | {} |\n", b, cells.join(" | ")));
        }
        println!();
        println!("十三档（分子=第一名命中，分母=该档题数）：");
        println!();
        print!("{}", bt);
        println!("（带 * 的档不足 6 道题，比例只作参考，别拿它下结论）");
        for r in &kept {
            let mut can: Vec<(&String, u64, u64)> = r
                .bands
                .iter()
                .filter(|(_, v)| v.1 > 0)
                .map(|(k, v)| (k, v.0, v.1))
                .collect();
            if can.is_empty() {
                continue;
            }
            can.sort_by(|a, b| {
                (a.1 as f64 / a.2 as f64)
                    .partial_cmp(&(b.1 as f64 / b.2 as f64))
                    .unwrap_or(std::cmp::Ordering::Equal)
                    .then(a.0.cmp(b.0))
            });
            let weak: Vec<String> = can
                .iter()
                .take(3)
                .map(|(b, h, t)| format!("{} {}/{}{}", b, h, t, if *t < 6 { "*" } else { "" }))
                .collect();
            println!("- **{}** 最弱三档：{}", r.lib, weak.join("、"));
        }
    }

    if rejected > 0 {
        return Ok(1);
    }

    if cmd == "表" && write {
        let readme = pub_dir.join("README.md");
        let txt = fs::read_to_string(&readme).map_err(|e| e.to_string())?;
        let (Some(si), Some(ei)) = (txt.find(MARK_S), txt.find(MARK_E)) else {
            println!("README 里没有 {} / {} 标记，先加标记再写。", MARK_S, MARK_E);
            return Ok(2);
        };
        if ei < si {
            println!("README 里的标记顺序反了。");
            return Ok(2);
        }
        let block = format!(
            "{}\n\n{}\n共 {} 行（自家与外部一起算，同家同口径只留最新）。{}\n\n{}",
            MARK_S,
            tbl.trim_end(),
            kept.len(),
            NOTE,
            MARK_E
        );
        let new = format!("{}{}{}", &txt[..si], block, &txt[ei + MARK_E.len()..]);
        fs::write(&readme, new).map_err(|e| e.to_string())?;
        println!("已写进 {}", readme.display());
    }

    Ok(0)
}

/// 只支持一层通配：`*.json` 与 `*/*.json`
fn glob_dir(dir: &Path, pat: &str) -> Result<Vec<PathBuf>, String> {
    let mut out = Vec::new();
    if pat.contains('/') {
        if let Ok(rd) = fs::read_dir(dir) {
            for e in rd.flatten() {
                let p = e.path();
                if p.is_dir() {
                    if let Ok(rd2) = fs::read_dir(&p) {
                        for e2 in rd2.flatten() {
                            let q = e2.path();
                            if q.extension().map(|x| x == "json").unwrap_or(false) {
                                out.push(q);
                            }
                        }
                    }
                }
            }
        }
    } else if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            let p = e.path();
            if p.extension().map(|x| x == "json").unwrap_or(false) {
                out.push(p);
            }
        }
    }
    Ok(out)
}

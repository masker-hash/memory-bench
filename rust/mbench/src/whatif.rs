//! 改题预演：拿着一份跑分结果，离线算「把 gold 改成这样，@1 / @3 / @5 会变成多少」。
//!
//! 为什么要有这个命令：改一道题的金标，全卷 @1 会动几个点，以前只能靠手算或等下一次真跑。
//! 结果文件里每条明细已经有 `rank`、`top`（前 k 条）、`gold`，所以只要**不动题面**，
//! 金标的改动完全可以在纸上重判——同一份结果文件跑一百遍，预演结果一个字都不变。
//!
//! 但有三件事这里故意做不到，别拿它当「真跑」：
//!   1. **改题面**（哪怕只加几个限定字）会换掉题向量，排名全变，离线预演不了，必须重跑；
//!   2. **MRR** 要全量名次，结果文件只留前 k 条，算不出；
//!   3. **耗时**同理。
//! 所以这个命令的产出只配用来「拍板前看一眼」，对外数字仍要六次真跑取中位。
//!
//! 用法：
//!   mbench whatif --answers bench/results/v51_100.json --edits 改动.json
//!
//! 改动.json 两种写法都认：
//!   [ {"id": "H04", "add": ["m044"], "why": "..."} ]
//!   {"note": "...", "edits": [ ... ]}
//! 每条只许 `add`（加进金标）或 `set`（整体替换），出现 `q` 字段直接拒绝。

use std::collections::HashSet;

use serde_json::Value;

use crate::bank;

pub struct RowIn {
    pub id: String,
    pub band: String,
    pub rank: i64,
    pub top: Vec<String>,
    pub gold: Vec<String>,
}

#[derive(Clone, Debug)]
#[allow(dead_code)]
pub struct Edit {
    pub id: String,
    pub add: Vec<String>,
    pub set: Vec<String>,
    pub why: String,
}

#[derive(Debug)]
pub struct Line {
    pub id: String,
    pub band: String,
    pub old_rank: i64,
    pub new_rank: i64,
    pub gold_before: Vec<String>,
    pub gold_after: Vec<String>,
}

#[derive(Debug)]
pub struct Report {
    pub lines: Vec<Line>,
    pub old_at1: usize,
    pub old_at3: usize,
    pub old_at5: usize,
    pub new_at1: usize,
    pub new_at3: usize,
    pub new_at5: usize,
}

/// 一条题的新名次：金标里哪条最先出现就是它；一条都没进前 k 就给 99（与 score 的哨兵一致）。
pub fn rank_in(top: &[String], gold: &[String]) -> i64 {
    top.iter()
        .position(|t| gold.iter().any(|g| g == t))
        .map(|p| p as i64 + 1)
        .unwrap_or(99)
}

/// 纯函数：不读文件、不连库，测试直接喂行与改动。所有「能不能这么改」的判断都在这里。
pub fn simulate(
    rows: &[RowIn],
    edits: &[Edit],
    corpus_ids: &HashSet<String>,
) -> Result<Report, String> {
    if edits.is_empty() {
        return Err("改动清单是空的：什么都没改，不用预演".into());
    }
    let mut plan: Vec<Edit> = Vec::new();
    for e in edits {
        if !rows.iter().any(|r| r.id == e.id) {
            return Err(format!("{} 不在这份结果里（题目 id 写错了？）", e.id));
        }
        if e.add.is_empty() && e.set.is_empty() {
            return Err(format!("{} 既没有 add 也没有 set，等于没改", e.id));
        }        for m in e.add.iter().chain(e.set.iter()) {
            if !corpus_ids.contains(m) {
                return Err(format!("{} 里的 {} 在语料里不存在（id 写错了？）", e.id, m));
            }
        }
        if !e.set.is_empty() {
            // set 直接换整份金标，不必和旧的重叠；谁想「一条都不给」在下面统一挡住
        } else {
            let before = &rows.iter().find(|r| r.id == e.id).unwrap().gold;
            if e.add.iter().all(|m| before.contains(m)) && !e.add.is_empty() {
                return Err(format!("{:?} 本来就在 {} 的金标里，加了等于没改", e.add, e.id));
            }
        }
        plan.push(e.clone());
    }

    let mut lines = Vec::new();
    let (mut o1, mut o3, mut o5, mut n1, mut n3, mut n5) = (0, 0, 0, 0, 0, 0);
    for r in rows {
        let new_gold: Vec<String> = match plan.iter().find(|e| e.id == r.id) {
            Some(e) if !e.set.is_empty() => e.set.clone(),
            Some(e) => {
                let mut g = r.gold.clone();
                for m in &e.add {
                    if !g.contains(m) {
                        g.push(m.clone());
                    }
                }
                g
            }
            None => r.gold.clone(),
        };
        let os = r.rank;
        let ns = rank_in(&r.top, &new_gold);
        if os == 1 {
            o1 += 1;
        }
        if os >= 1 && os <= 3 {
            o3 += 1;
        }
        if os >= 1 && os <= 5 {
            o5 += 1;
        }
        if ns == 1 {
            n1 += 1;
        }
        if ns >= 1 && ns <= 3 {
            n3 += 1;
        }
        if ns >= 1 && ns <= 5 {
            n5 += 1;
        }
        if plan.iter().any(|e| e.id == r.id) {
            lines.push(Line {
                id: r.id.clone(),
                band: r.band.clone(),
                old_rank: os,
                new_rank: ns,
                gold_before: r.gold.clone(),
                gold_after: new_gold,
            });
        }
    }

    Ok(Report {
        lines,
        old_at1: o1,
        old_at3: o3,
        old_at5: o5,
        new_at1: n1,
        new_at3: n3,
        new_at5: n5,
    })
}

fn strs(e: &Value, k: &str) -> Vec<String> {
    e.get(k)
        .and_then(|x| x.as_array())
        .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
        .unwrap_or_default()
}

fn load_rows(txt: &str, path: &str) -> Result<Vec<RowIn>, String> {
    let v: Value = serde_json::from_str(txt).map_err(|e| format!("{} 不是合法 JSON：{}", path, e))?;
    let detail = v
        .get("detail")
        .and_then(|d| d.as_object())
        .and_then(|o| o.values().find(|x| x.is_array()))
        .and_then(|x| x.as_array())
        .ok_or_else(|| {
            "这份结果里没有 detail（要 run_bench.py --out 打出来的那份，不是成绩单）".to_string()
            })?;
    Ok(detail
        .iter()
        .map(|e| RowIn {
            id: e.get("id").and_then(|x| x.as_str()).unwrap_or("?").to_string(),
            band: e.get("band").and_then(|x| x.as_str()).unwrap_or("?").to_string(),
            rank: e.get("rank").and_then(|x| x.as_i64()).unwrap_or(99),
            top: strs(e, "top"),
            gold: strs(e, "gold"),
        })
        .collect())
}

fn load_edits(txt: &str, path: &str) -> Result<Vec<Edit>, String> {
    let v: Value = serde_json::from_str(txt).map_err(|e| format!("{} 不是合法 JSON：{}", path, e))?;
    let arr = if v.is_array() {
        v.as_array().cloned().unwrap_or_default()
    } else {
        v.get("edits")
            .and_then(|x| x.as_array())
            .cloned()
            .ok_or_else(|| format!("{} 里既不是数组，也没有 edits 数组", path))?
    };
    let mut out = Vec::new();
    for e in &arr {
        if e.get("q").is_some() {
            return Err(format!(
                "{} 里带着 q（题面）：改题面会换掉题向量，排名全变，离线预演不了——这种改动必须真跑",
                e.get("id").and_then(|x| x.as_str()).unwrap_or("?")
            ));
        }
        out.push(Edit {
            id: e.get("id").and_then(|x| x.as_str()).unwrap_or("").to_string(),
            add: strs(e, "add"),
            set: strs(e, "set"),
            why: e.get("why").and_then(|x| x.as_str()).unwrap_or("").to_string(),
        });
    }
    Ok(out)
}

fn shown(r: i64) -> String {
    if r <= 0 || r >= 90 {
        "没进前 5".to_string()
    } else {
        format!("第 {} 名", r)
    }
}

pub fn run(args: &[String]) -> Result<i32, String> {
    let flag = |name: &str| -> Option<String> {
        args.iter()
            .position(|a| a == name)
            .and_then(|i| args.get(i + 1))
            .cloned()
    };
    let answers = flag("--answers").ok_or_else(|| {
        "用法：mbench whatif --answers <跑分结果.json> --edits <改动.json>".to_string()
    })?;
    let edits_path = flag("--edits")
        .ok_or_else(|| "缺少 --edits <改动.json>（要预演哪些改动，写在那个文件里）".to_string())?;

    let rows = load_rows(
        &std::fs::read_to_string(&answers).map_err(|e| format!("读不到 {}：{}", answers, e))?,
        &answers,
    )?;
    let edits = load_edits(
        &std::fs::read_to_string(&edits_path).map_err(|e| format!("读不到 {}：{}", edits_path, e))?,
        &edits_path,
    )?;
    let corpus_ids: HashSet<String> = bank::corpus().into_iter().map(|e| e.id).collect();
    let rep = simulate(&rows, &edits, &corpus_ids)?;

    let n = rows.len();
    println!("改题预演（离线，只动金标、不重跑）");
    println!("{}", "=".repeat(70));
    println!("这份结果 {} 题；原样 @1 {}、@3 {}、@5 {}", n, rep.old_at1, rep.old_at3, rep.old_at5);
    println!(
        "改完 @1 {}、@3 {}、@5 {}（{} {} / {} {} / {} {}）",
        rep.new_at1,
        rep.new_at3,
        rep.new_at5,
        if rep.new_at1 as i64 - rep.old_at1 as i64 >= 0 { "+" } else { "" },
        rep.new_at1 as i64 - rep.old_at1 as i64,
        if rep.new_at3 as i64 - rep.old_at3 as i64 >= 0 { "+" } else { "" },
        rep.new_at3 as i64 - rep.old_at3 as i64,
        if rep.new_at5 as i64 - rep.old_at5 as i64 >= 0 { "+" } else { "" },
        rep.new_at5 as i64 - rep.old_at5 as i64
    );
    println!();
    for l in &rep.lines {
        println!(
            "  {:<5} {:<10} {} → {}",
            l.id,
            l.band,
            shown(l.old_rank),
            shown(l.new_rank)
        );
        println!(
            "        金标 {} → {}",
            l.gold_before.join(","),
            l.gold_after.join(",")
        );
        if let Some(e) = edits.iter().find(|e| e.id == l.id) {
            if !e.why.is_empty() {
                println!("        理由：{}", e.why);
            }
        }
    }
    println!();
    // 成对看：同一批题、只有金标变了，能翻的只有这几道。这才是可检验的量。
    let (mut saved, mut lost) = (0u64, 0u64);
    for l in &rep.lines {
        let was = l.old_rank == 1;
        let now = l.new_rank == 1;
        if !was && now {
            saved += 1;
        } else if was && !now {
            lost += 1;
        }
    }
    let p = crate::stats::mcnemar_exact(saved, lost);
    println!("成对看（同一批题，只有金标变了）：救回 {} 道、丢掉 {} 道", saved, lost);
    println!("  McNemar 精确检验：{}", crate::stats::verdict(p, saved, lost));
    println!();
    println!("这还只是「口径修订」，不是性能提升：指纹会全变，旧结果作废。");
    println!("MRR 与耗时离线算不出来（结果文件只留前 k 条），对外数字仍要六次真跑取中位。");
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn corpus() -> HashSet<String> {
        ["m019", "m044", "m070", "m102", "m112", "m115", "m111", "m113"]
            .iter()
            .map(|s| s.to_string())
            .collect()
    }

    fn row(id: &str, rank: i64, top: &[&str], gold: &[&str]) -> RowIn {
        RowIn {
            id: id.to_string(),
            band: "fact".to_string(),
            rank,
            top: top.iter().map(|s| s.to_string()).collect(),
            gold: gold.iter().map(|s| s.to_string()).collect(),
        }
    }

    #[test]
    fn 预演_加一条金标能把第一名抢回来() {
        let rows = vec![
            row("H04", 4, &["m044", "m103", "m128", "m019"], &["m019"]),
            row("A01", 1, &["m019"], &["m019"]),
        ];
        let edits = vec![Edit {
            id: "H04".into(),
            add: vec!["m044".into()],
            set: vec![],
            why: "旧条抢新条".into(),
        }];
        let r = simulate(&rows, &edits, &corpus()).unwrap();
        assert_eq!(r.old_at1, 1);
        assert_eq!(r.new_at1, 2);
        assert_eq!(r.lines[0].new_rank, 1);
    }

    #[test]
    fn 预演_语料里没有的id必须报出来() {
        let rows = vec![row("H04", 4, &["m044"], &["m019"])];
        let edits = vec![Edit {
            id: "H04".into(),
            add: vec!["m999".into()],
            set: vec![],
            why: String::new(),
        }];
        let e = simulate(&rows, &edits, &corpus()).unwrap_err();
        assert!(e.contains("m999") && e.contains("语料里不存在"), "{}", e);
    }

    #[test]
    fn 预演_改题面必须拒绝() {
        let e = load_edits(r#"[{"id":"HO26","q":"限定一下","add":["m115"]}]"#, "x").unwrap_err();
        assert!(e.contains("q") && e.contains("必须真跑"), "{}", e);
    }

    #[test]
    fn 预演_动了不在卷里的题必须报出来() {
        let rows = vec![row("H04", 4, &["m044"], &["m019"])];
        let edits = vec![Edit {
            id: "Q99".into(),
            add: vec!["m044".into()],
            set: vec![],
            why: String::new(),
        }];
        let e = simulate(&rows, &edits, &corpus()).unwrap_err();
        assert!(e.contains("Q99") && e.contains("不在这份结果里"), "{}", e);
    }
}

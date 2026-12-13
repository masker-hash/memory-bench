//! 施工单对账：`docs/失手规格.md` 那张 33 行表，逐列跟实测比。
//!
//! 为什么需要：这张表是给人看的施工单（改检索时照着它一条条改），列里全是手抄的数——
//! 题号、金标排第几、差多少、题面、第一名错给谁、金标标题。手抄的东西不会自己报错：
//! 产品侧改了一轮、重跑后某题从第 2 名变成第 3 名，表还停在 2，谁都不会发现，
//! 施工单就慢慢变成「历史材料」而不是「当前任务」。
//!
//! 这里把三份东西对上：表（人写的）、跑分结果（`v51_100.json` 的 rank/q）、
//! 分差实测（`v51_100_gaps.json` 的 rel/top1_title/gold_title）。对不上就逐条报，
//! 让人去改表或者去查到底哪边变了。
//!
//! 为什么不进 `selfcheck`：`docs/` 不进发布包（包里只有 7 页 + 3 份 v2 + adapters + 说明），
//! 拿它当发版门槛会让包内自检永远缺一项。它守的是**仓库里的文档**，不是发给别人的包；
//! 所以它挂在 CI 的一步上（`mbench spec`），不挂在包自检里。
//!
//! 用法：
//!   mbench spec [--doc docs/失手规格.md] [--results bench/results/v51_100.json]
//!               [--gaps bench/results/v51_100_gaps.json]

use crate::bank;
use serde_json::Value;
use std::path::{Path, PathBuf};

/// 13 档的中文名，跟体检页 `BANDNAME`、横评页表格同一套说法。
const BANDNAME: [(&str, &str); 13] = [
    ("fact", "直接事实"),
    ("alias", "换个说法"),
    ("hard", "要推理"),
    ("superseded", "已被更新"),
    ("scope", "要认准归属"),
    ("pref", "个人偏好"),
    ("event", "过往事件"),
    ("time", "时间指认"),
    ("multi", "跨条聚合"),
    ("longdoc", "长文取细节"),
    ("count", "计数与排除"),
    ("expire", "过期与时效"),
    ("conflict", "冲突并存"),
];

fn cn_of(band: &str) -> Option<&'static str> {
    BANDNAME.iter().find(|(b, _)| *b == band).map(|(_, c)| *c)
}

fn flag(args: &[String], name: &str) -> Option<String> {
    args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).cloned()
}

/// 一行施工单
struct Row {
    no: usize,
    id: String,
    band_cn: String,
    rank: String,
    pct: String,
    q: String,
    top1: String,
    gold: String,
    what: String,
}

pub struct Report {
    pub rows: usize,
    pub gaps: usize,
    pub no_rel: Vec<String>,
    pub bad: Vec<String>,
    /// 按档统计（中文档名 → 行数），只在全对时打印
    pub by_cn: Vec<(String, usize)>,
}

/// 仓库根往上找：CI 的工作目录是 `rust/mbench`，本地跑是仓库根。
fn resolve(rel: &str) -> Option<PathBuf> {
    for up in ["", "../", "../../", "../../../"] {
        let p = PathBuf::from(format!("{}{}", up, rel));
        if p.exists() {
            return Some(p);
        }
    }
    None
}

fn cells(line: &str) -> Vec<String> {
    // `| a | b |` → ["a","b"]：去掉首尾竖线后按竖线切
    let t = line.trim();
    let t = t.strip_prefix('|').unwrap_or(t);
    let t = t.strip_suffix('|').unwrap_or(t);
    t.split('|').map(|s| s.trim().to_string()).collect()
}

fn parse_table(txt: &str) -> Vec<Row> {
    let mut out = Vec::new();
    let mut no = 0usize;
    for line in txt.lines() {
        let c = cells(line);
        if c.len() != 8 {
            continue;
        }
        // 表头与分隔行
        if c[0] == "题" || c[0].starts_with("---") || c[0].chars().all(|ch| ch == '-' || ch == ':') {
            continue;
        }
        no += 1;
        out.push(Row {
            no,
            id: c[0].clone(),
            band_cn: c[1].clone(),
            rank: c[2].clone(),
            pct: c[3].clone(),
            q: c[4].clone(),
            top1: c[5].clone(),
            gold: c[6].clone(),
            what: c[7].clone(),
        });
    }
    out
}

pub fn check(doc: &Path, res_p: &Path, gap_p: &Path) -> Result<Report, String> {
    let doc_txt = std::fs::read_to_string(doc).map_err(|e| format!("读不到 {}：{}", doc.display(), e))?;
    let rows = parse_table(&doc_txt);
    if rows.is_empty() {
        return Err(format!("{} 里没找到 8 列的施工单表格", doc.display()));
    }

    // 跑分结果：每题的 rank / q / band
    let res_txt =
        std::fs::read_to_string(res_p).map_err(|e| format!("读不到 {}：{}", res_p.display(), e))?;
    let rv: Value =
        serde_json::from_str(&res_txt).map_err(|e| format!("{} 不是合法 JSON：{}", res_p.display(), e))?;
    let detail = rv
        .get("detail")
        .and_then(|d| d.as_object())
        .and_then(|o| o.values().find(|x| x.is_array()))
        .and_then(|x| x.as_array())
        .ok_or_else(|| format!("{} 里没有 detail 数组", res_p.display()))?;
    let mut rank_of = std::collections::BTreeMap::new();
    let mut q_of = std::collections::BTreeMap::new();
    for e in detail {
        let id = e.get("id").and_then(|x| x.as_str()).unwrap_or("").to_string();
        if id.is_empty() {
            continue;
        }
        rank_of.insert(id.clone(), e.get("rank").and_then(|x| x.as_i64()).unwrap_or(-1));
        q_of.insert(id, e.get("q").and_then(|x| x.as_str()).unwrap_or("").to_string());
    }

    // 分差实测：rel / top1_title / gold_title
    let gap_txt =
        std::fs::read_to_string(gap_p).map_err(|e| format!("读不到 {}：{}", gap_p.display(), e))?;
    let gv: Value =
        serde_json::from_str(&gap_txt).map_err(|e| format!("{} 不是合法 JSON：{}", gap_p.display(), e))?;
    let cases = gv
        .get("cases")
        .and_then(|x| x.as_array())
        .ok_or_else(|| format!("{} 里没有 cases 数组", gap_p.display()))?;
    let mut rel_of = std::collections::BTreeMap::new();
    let mut top1_of = std::collections::BTreeMap::new();
    let mut goldt_of = std::collections::BTreeMap::new();
    // 有近失、但回库重查时金标压根不在返回里，就没有 rel——这类不算「漏写」，单独报出来
    let mut no_rel: Vec<String> = Vec::new();
    for c in cases {
        let id = c.get("id").and_then(|x| x.as_str()).unwrap_or("").to_string();
        if id.is_empty() {
            continue;
        }
        match c.get("rel").and_then(|x| x.as_f64()) {
            Some(rel) => {
                rel_of.insert(id.clone(), rel);
            }
            None => {
                no_rel.push(id);
                continue;
            }
        }
        top1_of.insert(
            id.clone(),
            c.get("top1_title").and_then(|x| x.as_str()).unwrap_or("").to_string(),
        );
        goldt_of.insert(id, c.get("gold_title").and_then(|x| x.as_str()).unwrap_or("").to_string());
    }

    let qs = bank::questions();
    let mut bad: Vec<String> = Vec::new();
    let mut seen = std::collections::BTreeSet::new();

    for r in &rows {
        if !seen.insert(r.id.clone()) {
            bad.push(format!("第 {} 行：题号 {} 重复出现", r.no, r.id));
            continue;
        }
        let q = match qs.iter().find(|q| q.id == r.id) {
            Some(q) => q,
            None => {
                bad.push(format!("第 {} 行：题库里没有 {} 这道题", r.no, r.id));
                continue;
            }
        };
        if r.band_cn != cn_of(&q.band).unwrap_or("") {
            bad.push(format!(
                "{}：档位写「{}」，题库里是 {}（{}）",
                r.id,
                r.band_cn,
                q.band,
                cn_of(&q.band).unwrap_or("?")
            ));
        }
        // 名次：以跑分结果为准
        match rank_of.get(&r.id) {
            Some(&rk) => {
                let shown: i64 = r.rank.trim_end_matches('名').parse().unwrap_or(-1);
                if shown != rk {
                    bad.push(format!("{}：表里写第 {} 名，跑分结果里是第 {} 名", r.id, shown, rk));
                }
            }
            None => bad.push(format!("{}：跑分结果里没有这道题", r.id)),
        }
        // 题面
        if let Some(t) = q_of.get(&r.id) {
            if t != &r.q {
                bad.push(format!("{}：表里题面「{}」，题库里是「{}」", r.id, r.q, t));
            }
        }
        // 最后一列是人写的判断，机器不核对内容，但空着就等于这行没写完
        if r.what.trim().is_empty() {
            bad.push(format!("{}：最后一列「要答对必须区分什么」空着", r.id));
        }
        // 差多少（容差 0.15，够吸收一位小数的四舍五入）
        match rel_of.get(&r.id) {
            Some(&rel) => {
                let shown: f64 = r.pct.trim_end_matches('%').parse().unwrap_or(f64::NAN);
                if (shown - rel).abs() > 0.15 {
                    bad.push(format!("{}：表里差 {:.1}%，实测 {:.1}%", r.id, shown, rel));
                }
            }
            None => bad.push(format!("{}：分差实测里没有这道题（表比实测多）", r.id)),
        }
        // 第一名错给 / 金标标题
        if let Some(t) = top1_of.get(&r.id) {
            if t != &r.top1 {
                bad.push(format!("{}：表里第一名写「{}」，实测是「{}」", r.id, r.top1, t));
            }
        }
        if let Some(t) = goldt_of.get(&r.id) {
            if t != &r.gold {
                bad.push(format!("{}：表里金标写「{}」，实测是「{}」", r.id, r.gold, t));
            }
        }
    }

    // 反向：实测里有、表里没写（表漏了）
    for id in rel_of.keys() {
        if !seen.contains(id) {
            bad.push(format!("{}：分差实测里有这道题，施工单里漏了", id));
        }
    }

    let mut by_cn: std::collections::BTreeMap<String, usize> = Default::default();
    for r in &rows {
        *by_cn.entry(r.band_cn.clone()).or_insert(0) += 1;
    }
    let mut pairs: Vec<(String, usize)> = by_cn.into_iter().collect();
    pairs.sort_by(|a, b| b.1.cmp(&a.1).then(a.0.cmp(&b.0)));

    Ok(Report {
        rows: rows.len(),
        gaps: rel_of.len(),
        no_rel,
        bad,
        by_cn: pairs,
    })
}

pub fn run(args: &[String]) -> Result<i32, String> {
    let doc = match flag(args, "--doc") {
        Some(p) => PathBuf::from(p),
        None => resolve("docs/失手规格.md")
            .ok_or_else(|| "找不到 docs/失手规格.md（在仓库根或 rust/mbench 下跑都行，别的地方请用 --doc）".to_string())?,
    };
    let res_p = match flag(args, "--results") {
        Some(p) => PathBuf::from(p),
        None => resolve("bench/results/v51_100.json")
            .ok_or_else(|| "找不到 bench/results/v51_100.json".to_string())?,
    };
    let gap_p = match flag(args, "--gaps") {
        Some(p) => PathBuf::from(p),
        None => resolve("bench/results/v51_100_gaps.json")
            .ok_or_else(|| "找不到 bench/results/v51_100_gaps.json".to_string())?,
    };

    let r = check(&doc, &res_p, &gap_p)?;
    println!("{}", "=".repeat(70));
    if r.no_rel.is_empty() {
        println!("施工单对账：{} 行 · 实测分差 {} 道 · 题库 {} 题", r.rows, r.gaps, bank::questions().len());
    } else {
        println!(
            "施工单对账：{} 行 · 实测分差 {} 道 · 题库 {} 题（另有 {} 道取不到分数：{}）",
            r.rows,
            r.gaps,
            bank::questions().len(),
            r.no_rel.len(),
            r.no_rel.join(" ")
        );
    }
    println!("{}", "=".repeat(70));
    if r.bad.is_empty() {
        println!("全部对上：题号、档位、名次、题面、分差、第一名、金标标题逐列一致。");
        println!("（最后一列「必须区分什么」是人读标题的判断，机器不核对——那列改了不算错）");
        let txt: Vec<String> = r.by_cn.iter().map(|(k, v)| format!("{} {}", k, v)).collect();
        println!("按档：{}", txt.join(" · "));
        Ok(0)
    } else {
        println!("对不上 {} 处：", r.bad.len());
        for b in &r.bad {
            println!("  - {}", b);
        }
        println!();
        println!("改法：表错了改表；表没错就是重跑过、数变了——那得连页面和交接一起更新。");
        Ok(1)
    }
}

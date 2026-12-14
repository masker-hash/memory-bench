//! 把「修订候选」套到题库上，但**一个字节都不落进仓库**。
//!
//! 为什么要有它：0.52 这类版本，改的是金标（gold）。真落地那天要做四件容易出错的事——
//! 改 `questions.jsonl` 的那几行、把七条指纹常量贴回 `bank.rs`、重新生成页面两处副本、
//! 重跑结果文件。手做的时候，改错一个 id、抄错一位十六进制，都不会当场报错，
//! 只会让「改了却没生效」或者「分数变了但说不清为什么」。
//!
//! 所以这里只做「套上、算好、写出去给人看」，输出到 `--out` 指定的目录：
//!
//! ```text
//! <out>/questions.jsonl   套过改动的题库（没改的行一个字节都没动）
//! <out>/变更单.md          每题 gold 旧→新、七条新指纹、落地要跟着改哪些地方
//! ```
//!
//! 铁律：**不许改题面（`q`）**。题面变了向量就变，离线预演不出来，只能真跑。
//! 这条跟 `whatif` 同一条：能离线算的只有「金标多了/少了哪条」。

use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;

use crate::bank;

pub struct Edit {
    pub id: String,
    pub add: Vec<String>,
    pub set: Vec<String>,
}

#[derive(Debug)]
pub struct Change {
    pub id: String,
    pub before: Vec<String>,
    pub after: Vec<String>,
}

pub fn load_edits(txt: &str, path: &str) -> Result<Vec<Edit>, String> {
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
        let id = e.get("id").and_then(|x| x.as_str()).unwrap_or("").to_string();
        if e.get("q").is_some() {
            return Err(format!(
                "{} 想改题面：题面一变向量就变，排名全变，离线套不出来——这种改动只能真跑",
                id
            ));
        }
        let strs = |k: &str| -> Vec<String> {
            e.get(k)
                .and_then(|x| x.as_array())
                .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                .unwrap_or_default()
        };
        out.push(Edit { id, add: strs("add"), set: strs("set") });
    }
    Ok(out)
}

fn gold_of(v: &Value) -> Vec<String> {
    v.get("gold")
        .and_then(|x| x.as_array())
        .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
        .unwrap_or_default()
}

/// 把一行里的 `"gold": [...]` 换成新的，别的字符一个不动。
///
/// 为什么不整行重新序列化：重新序列化会顺手改掉空格、键序、以及我们不认识的字段——
/// 那样 diff 会变成一整篇，人就再也看不出「这版到底动了什么」。只换那一小段，
/// 没被改的行逐字节保持原样（这条有测试盯着）。
fn replace_gold(line: &str, new_gold: &[String]) -> Result<String, String> {
    let key = "\"gold\"";
    let at = line.find(key).ok_or_else(|| "这行里没有 gold 字段".to_string())?;
    let rest = &line[at + key.len()..];
    let lb = rest.find('[').ok_or_else(|| "gold 后面不是数组".to_string())?;
    let rb = rest.find(']').ok_or_else(|| "gold 数组没闭合".to_string())?;
    // head 不含那个 `[`，tail 不含那个 `]`——两边都不带，才不会出现 `[[...]]`
    let head = &line[..at + key.len() + lb];
    let tail = &rest[rb + 1..];
    let body = new_gold
        .iter()
        .map(|s| format!("\"{}\"", s))
        .collect::<Vec<_>>()
        .join(", ");
    Ok(format!("{}[{}]{}", head, body, tail))
}

/// 套改动：只改 gold，行序、行数、其它字段全不动。
pub fn apply_lines(raw: &str, edits: &[Edit], corpus: &BTreeSet<String>) -> Result<(String, Vec<Change>), String> {
    let mut by_id: BTreeMap<String, usize> = BTreeMap::new();
    let mut lines: Vec<String> = Vec::new();
    for l in raw.lines() {
        if l.trim().is_empty() {
            continue;
        }
        let v: Value = serde_json::from_str(l).map_err(|e| format!("题库里有一行不是合法 JSON：{}", e))?;
        let id = v.get("id").and_then(|x| x.as_str()).unwrap_or("").to_string();
        by_id.insert(id, lines.len());
        lines.push(l.to_string());
    }

    let mut changes: Vec<Change> = Vec::new();
    for e in edits {
        if e.id.is_empty() {
            return Err("候选里有一条没写 id".to_string());
        }
        let idx = *by_id
            .get(&e.id)
            .ok_or_else(|| format!("题库里没有 {} 这道题", e.id))?;
        let v: Value = serde_json::from_str(&lines[idx]).expect("已经解析过一次");
        let before = gold_of(&v);

        let mut after = if e.set.is_empty() {
            before.clone()
        } else {
            Vec::new()
        };
        for id in e.set.iter().chain(e.add.iter()) {
            if !corpus.contains(id) {
                return Err(format!("{} 要加的 {} 在语料里不存在（打错字了？）", e.id, id));
            }
            if !after.contains(id) {
                after.push(id.clone());
            }
        }
        if after.is_empty() {
            return Err(format!("{} 改完 gold 是空的——空金标等于这道题永远不命中", e.id));
        }
        if after == before {
            // 不必报错：候选里写了一条本来就在的，说明它过时了，提醒一句就够
            println!("  [注意] {} 的 gold 没变化，这条候选可以删了", e.id);
            continue;
        }
        lines[idx] = replace_gold(&lines[idx], &after)?;
        changes.push(Change { id: e.id.clone(), before, after });
    }

    let mut out = lines.join("\n");
    out.push('\n');
    Ok((out, changes))
}

/// 从套过的题库文本里算七条指纹（算法跟 `bank` 同一份，不许另写一套）。
pub fn fp_of(raw: &str) -> Result<Vec<(&'static str, String)>, String> {
    let qs = bank::parse_jsonl(raw, None);
    if qs.is_empty() {
        return Err("套改动之后的题库是空的".to_string());
    }
    let ng = bank::absents();
    let q92 = bank::pick_qset(&qs, 92)?;
    let q62 = bank::pick_qset(&qs, 62)?;
    Ok(vec![
        ("CONTENT_FP", bank::content_fingerprint(&qs, &ng)),
        ("FP_114", bank::fingerprint(&qs, &ng)),
        ("FP_100", bank::fingerprint(&qs, &[])),
        ("FP_92", bank::fingerprint(&q92, &[])),
        ("FP_106", bank::fingerprint(&q92, &ng)),
        ("FP_62", bank::fingerprint(&q62, &[])),
        ("FP_CORPUS", bank::corpus_fingerprint()),
    ])
}

fn sheet(changes: &[Change], fps: &[(&str, String)], out: &Path) -> String {
    let mut s = String::new();
    s.push_str("# 修订候选的套用结果\n\n");
    s.push_str("这份是 `mbench apply` 算出来的草稿，**仓库里一个字节都没动**。\n\n");
    s.push_str("## 一、金标怎么变\n\n");
    s.push_str("| 题号 | 旧 gold | 新 gold | 多出来的 |\n|---|---|---|---|\n");
    for c in changes {
        let added: Vec<&str> = c.after.iter().filter(|x| !c.before.contains(x)).map(|x| x.as_str()).collect();
        s.push_str(&format!(
            "| {} | {} | {} | {} |\n",
            c.id,
            c.before.join(" "),
            c.after.join(" "),
            if added.is_empty() { "（只减不加）".to_string() } else { added.join(" ") }
        ));
    }
    s.push_str("\n## 二、落地要跟着变的指纹\n\n跑了就得换这七个数，`bank.rs` 常量区整块替换：\n\n```rust\n");
    for (n, v) in fps {
        s.push_str(&format!("pub const {}: &str = \"{}\";\n", n, v));
    }
    s.push_str("```\n\n");
    s.push_str("## 三、落地顺序（别跳步）\n\n");
    s.push_str("1. 把本目录的 `questions.jsonl` 盖到 `bench/v2/questions.jsonl`；\n");
    s.push_str("2. `mbench fp --rust` 复核一遍指纹，贴回 `bank.rs` 常量区（**别手抄本文件里的**，以命令输出为准）；\n");
    s.push_str("3. `mbench emit-web` / `mbench emit-list` 重生成页面，两处副本一起换；\n");
    s.push_str("4. `cargo test --release`（金标准会拦指纹与文档对不上）；\n");
    s.push_str("5. 真跑一次结果文件——**题面指纹变了，旧结果文件不能挪用了**；\n");
    s.push_str("6. `mbench nums` / `preflight` / `selfcheck` 三件过一遍，再谈发版。\n\n");
    s.push_str("## 四、这次套用的范围\n\n");
    s.push_str(&format!("- 改了 {} 道题的 gold，题库行数与顺序未动；\n", changes.len()));
    s.push_str("- 题面（`q`）一条都没动——改题面离线套不出来，只能真跑；\n");
    s.push_str(&format!("- 输出目录：`{}`。\n", out.display()));
    s
}

pub fn run(args: &[String]) -> Result<i32, String> {
    let flag = |name: &str| -> Option<String> {
        args.iter()
            .position(|a| a == name)
            .and_then(|i| args.get(i + 1))
            .cloned()
    };
    let cand = flag("--cand")
        .ok_or_else(|| "用法：mbench apply --cand <候选.json> --out <目录>".to_string())?;
    let out = flag("--out")
        .ok_or_else(|| "缺少 --out <目录>（套完的题库和变更单写哪儿）".to_string())?;

    let root = crate::pack::find_root()?;
    let raw = std::fs::read_to_string(root.join("bench").join("v2").join("questions.jsonl"))
        .map_err(|e| format!("读不到 bench/v2/questions.jsonl：{}", e))?;
    let txt = std::fs::read_to_string(&cand).map_err(|e| format!("读不到 {}：{}", cand, e))?;
    let edits = load_edits(&txt, &cand)?;

    let corpus: BTreeSet<String> = bank::corpus().iter().map(|e| e.id.clone()).collect();
    let (new_raw, changes) = apply_lines(&raw, &edits, &corpus)?;
    if changes.is_empty() {
        println!("这套候选一条有效的改动都没有，什么也没套。");
        return Ok(0);
    }
    let fps = fp_of(&new_raw)?;
    let old_fps = fp_of(&raw)?;

    let dir = Path::new(&out);
    std::fs::create_dir_all(dir).map_err(|e| format!("建不了目录 {}：{}", out, e))?;
    std::fs::write(dir.join("questions.jsonl"), &new_raw)
        .map_err(|e| format!("写 questions.jsonl 失败：{}", e))?;
    std::fs::write(dir.join("变更单.md"), sheet(&changes, &fps, dir))
        .map_err(|e| format!("写变更单失败：{}", e))?;

    println!("{}", "=".repeat(70));
    println!("套用修订候选（仓库未改动）");
    println!("{}", "=".repeat(70));
    for c in &changes {
        let added: Vec<&str> = c.after.iter().filter(|x| !c.before.contains(x)).map(|x| x.as_str()).collect();
        println!(
            "  {}  gold {} → {}{}",
            c.id,
            c.before.join(","),
            c.after.join(","),
            if added.is_empty() { String::new() } else { format!("（+{}）", added.join(",")) }
        );
    }
    println!();
    println!("指纹变化（旧 → 新）：");
    for ((n, a), (_, b)) in old_fps.iter().zip(fps.iter()) {
        if a != b {
            println!("  {}  {} → {}", n, a, b);
        } else {
            println!("  {}  {} 没变", n, a);
        }
    }
    println!();
    println!("写到：{}", dir.display());
    println!("  questions.jsonl  套过的题库（只有上面那几行变了）");
    println!("  变更单.md         gold 旧→新、七条新指纹、落地顺序");
    println!();
    println!("提醒：贴回 bank.rs 的指纹以 `mbench fp --rust` 的输出为准，别手抄变更单。");
    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn corpus_set() -> BTreeSet<String> {
        ["m001", "m019", "m044", "m102"]
            .iter()
            .map(|s| s.to_string())
            .collect()
    }

    const RAW: &str = "{\"id\": \"A01\", \"band\": \"alias\", \"q\": \"问一句\", \"gold\": [\"m001\"]}\n\
{\"id\": \"H04\", \"band\": \"fact\", \"q\": \"再问一句\", \"gold\": [\"m019\"]}\n";

    #[test]
    fn 套用_没有改动就一个字节都不动() {
        let (out, ch) = apply_lines(RAW, &[], &corpus_set()).unwrap();
        assert!(ch.is_empty());
        assert_eq!(out, RAW, "没改动却改了文本，说明在重新序列化整行");
    }

    #[test]
    fn 套用_只动那一行的gold() {
        let e = Edit { id: "H04".into(), add: vec!["m044".into()], set: vec![] };
        let (out, ch) = apply_lines(RAW, &[e], &corpus_set()).unwrap();
        assert_eq!(ch.len(), 1);
        assert_eq!(ch[0].before, vec!["m019".to_string()]);
        assert_eq!(ch[0].after, vec!["m019".to_string(), "m044".to_string()]);
        // 第一行逐字节不动，第二行只有 gold 变宽
        let a: Vec<&str> = RAW.lines().collect();
        let b: Vec<&str> = out.lines().collect();
        assert_eq!(a[0], b[0], "没被改的题不许动");
        assert_eq!(b[1], "{\"id\": \"H04\", \"band\": \"fact\", \"q\": \"再问一句\", \"gold\": [\"m019\", \"m044\"]}");
        assert!(fp_of(&out).unwrap() != fp_of(RAW).unwrap(), "改了 gold 指纹必须变");
    }

    #[test]
    fn 套用_语料里没有的id要当场报错() {
        // 打错一位，preview 会老老实实说没多出东西——这种错最难发现，必须在套用时就拦
        let e = Edit { id: "H04".into(), add: vec!["m0444".into()], set: vec![] };
        let err = apply_lines(RAW, &[e], &corpus_set()).unwrap_err();
        assert!(err.contains("m0444"), "{}", err);
        assert!(err.contains("语料里不存在"), "{}", err);
    }
}
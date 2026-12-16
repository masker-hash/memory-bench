//! 题库本体：编译期嵌进二进制。
//!
//! 为什么嵌进来：这套题库以前在仓库里有三份 JSONL（`bench/v2`、`bench/_发布/v2`、
//! 产品仓 `bench_site/v2`），靠脚本比对保证一致——忘了同步就是静默不一致，
//! 页面、判分、打包各拿一份，谁都不报错。现在题库只有一份「活」的（二进制里这份），
//! 磁盘上的副本由 `mbench verify` 逐字节核对，`mbench dump` 是唯一的重建出口。

use serde_json::Value;
use sha2::{Digest, Sha256};

pub const QUESTIONS_RAW: &str = include_str!("../../../bench/v2/questions.jsonl");
pub const ABSENT_RAW: &str = include_str!("../../../bench/v2/questions_absent.jsonl");
pub const CORPUS_RAW: &str = include_str!("../../../bench/v2/corpus.jsonl");

pub const BUILD: &str = "0.54";
/// 这一版打出来的日期，只给成绩单的「这份成绩是哪版判的」标签用。
/// 以前这个地方是硬编码的「2026-12-14 0.51」，发版时没人记得改，导出成绩单会一路带着旧版本号。
pub const RELEASED: &str = "2026-12-16";
/// 题面指纹（id|gold|q，不掺档位）：题面一动就必须重跑
pub const CONTENT_FP: &str = "060076cc38923a76";
/// 114 题（100 真题 + 14 假题）
pub const FP_114: &str = "e6df1d3377f65240";
pub const FP_100: &str = "0320ce1e5755fe4f";
pub const FP_92: &str = "0d614e81b42dc83f";
pub const FP_106: &str = "c3c68305a8ee60b2";
pub const FP_62: &str = "43b0e532e0c1f3e7";
pub const FP_CORPUS: &str = "1480203349817748";
pub const FP_SEQ: &str = "638611d6";

/// 打印用的 13 档顺序
pub const BAND_ALL: [&str; 13] = [
    "fact", "alias", "hard", "superseded", "scope", "pref", "event", "time", "multi", "longdoc",
    "count", "expire", "conflict",
];

/// 0.45 补的 8 道（跨条聚合 4 + 时间指认 4）：92 = 100 摘掉这 8 道，106 = 92 + 14 假题
pub const NEW90_IDS: [&str; 8] = ["M09", "M10", "M11", "M12", "T11", "T12", "T13", "T14"];

/// 62 内部集要摘掉的 30 道（0.30 补的 4 道 + 轮换 16 道 + 上面 8 道 + 2 道）
pub const NEW_IDS: [&str; 30] = [
    "S16", "S17", "C06", "C13", "EX12", "EX14", "EX15", "EX16", "CF06", "CF09", "LD05", "LD06",
    "CF03", "CF04", "HO03", "HO04", "HO06", "HO07", "HO08", "HO10", "HO11", "HO12", "HO14", "HO15",
    "HO17", "HO18", "HO19", "HO23", "HO24", "HO26",
];

#[derive(Clone, Debug)]
pub struct Question {
    pub id: String,
    pub band: String,
    pub q: String,
    pub gold: Vec<String>,
    pub needs: Vec<String>,
}

pub(crate) fn parse_jsonl(raw: &str, with_default_band: Option<&str>) -> Vec<Question> {
    raw.lines()
        .filter(|l| !l.trim().is_empty())
        .map(|l| {
            let v: Value = serde_json::from_str(l).expect("题库有一行不是合法 JSON");
            let gold = v["gold"]
                .as_array()
                .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                .unwrap_or_default();
            let needs = v["needs"]
                .as_array()
                .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                .unwrap_or_default();
            Question {
                id: v["id"].as_str().expect("题号").to_string(),
                band: v["band"]
                    .as_str()
                    .map(String::from)
                    .or_else(|| with_default_band.map(String::from))
                    .unwrap_or_else(|| "?".to_string()),
                q: v["q"].as_str().expect("题面").to_string(),
                gold,
                needs,
            }
        })
        .collect()
}

pub fn questions() -> Vec<Question> {
    parse_jsonl(QUESTIONS_RAW, None)
}
pub fn absents() -> Vec<Question> {
    parse_jsonl(ABSENT_RAW, Some("absent"))
}
pub fn corpus_n() -> usize {
    CORPUS_RAW.lines().filter(|l| !l.trim().is_empty()).count()
}

/// 语料的一条。失手台账要拿它把「金标里写了什么、抢走第一条的那条写了什么」摊开给人看，
/// 所以除了 id 还要 kind / 标题 / 正文 / 时间——判「旧条抢新条」「过程条抢位」全靠这几样。
#[derive(Clone, Debug)]
pub struct Entry {
    pub id: String,
    pub kind: String,
    pub title: String,
    pub content: String,
    pub t: String,
}

pub fn corpus() -> Vec<Entry> {
    CORPUS_RAW
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(|l| {
            let v: Value = serde_json::from_str(l).expect("语料有一行不是合法 JSON");
            Entry {
                id: v["id"].as_str().unwrap_or("").to_string(),
                kind: v["kind"].as_str().unwrap_or("").to_string(),
                title: v["title"].as_str().unwrap_or("").to_string(),
                content: v["content"].as_str().unwrap_or("").to_string(),
                t: v["t"].as_str().unwrap_or("").to_string(),
            }
        })
        .collect()
}

fn sha16(lines: &[String]) -> String {
    let mut h = Sha256::new();
    h.update(lines.join("\n").as_bytes());
    format!("{:x}", h.finalize())[..16].to_string()
}

/// 题库指纹：id|band|gold|q 逐行，sha256 前 16 位（和旧脚本、页面同一算法）
pub fn fingerprint(qs: &[Question], ng: &[Question]) -> String {
    let mut lines = Vec::new();
    for q in qs {
        lines.push(format!("{}|{}|{}|{}", q.id, q.band, q.gold.join(","), q.q));
    }
    for q in ng {
        lines.push(format!("{}|{}|{}|{}", q.id, q.band, q.gold.join(","), q.q));
    }
    sha16(&lines)
}

/// 题面指纹：id|gold|q，不掺 band。变了就必须重跑。
pub fn content_fingerprint(qs: &[Question], ng: &[Question]) -> String {
    let mut lines = Vec::new();
    for q in qs.iter().chain(ng.iter()) {
        lines.push(format!("{}|{}|{}", q.id, q.gold.join(","), q.q));
    }
    sha16(&lines)
}

/// 语料指纹：id|t|content 逐行
/// 七条指纹的 Rust 常量块，直接从当前题库算出来。
///
/// 为什么要有它：0.52 那种「改 gold / 改题面」的版本，一落地指纹全变，`CONTENT_FP` 这些
/// 常量得手抄回 `bank.rs`——七个十六进制串手抄就是七个出错点。这里打印成能直接贴回源码的块。
pub fn fp_block() -> String {
    let qs = questions();
    let ng = absents();
    let q92 = pick_qset(&qs, 92).expect("92 题集挑不出来");
    let q62 = pick_qset(&qs, 62).expect("62 题集挑不出来");
    let items: [(&str, String); 7] = [
        ("CONTENT_FP", content_fingerprint(&qs, &ng)),
        ("FP_114", fingerprint(&qs, &ng)),
        ("FP_100", fingerprint(&qs, &[])),
        ("FP_92", fingerprint(&q92, &[])),
        ("FP_106", fingerprint(&q92, &ng)),
        ("FP_62", fingerprint(&q62, &[])),
        ("FP_CORPUS", corpus_fingerprint()),
    ];
    let mut out = String::new();
    out.push_str("// 由 `mbench fp --rust` 生成，原样贴回 bank.rs 的常量区\n");
    for (name, v) in items {
        out.push_str(&format!("pub const {}: &str = \"{}\";\n", name, v));
    }
    out
}

pub fn corpus_fingerprint() -> String {
    let mut lines = Vec::new();
    for l in CORPUS_RAW.lines().filter(|l| !l.trim().is_empty()) {
        let v: Value = serde_json::from_str(l).expect("语料有一行不是合法 JSON");
        let t = v["t"].as_str().unwrap_or("");
        let id = v["id"].as_str().unwrap_or("");
        let c = v["content"].as_str().unwrap_or("");
        lines.push(format!("{}|{}|{}", id, t, c));
    }
    sha16(&lines)
}

/// 按题量挑这一轮判哪几道，规则跟旧脚本、页面完全一致
pub fn pick_qset(qs: &[Question], qset: usize) -> Result<Vec<Question>, String> {
    let all = qs.len();
    if qset == all || qset == 100 || qset == 114 {
        return Ok(qs.to_vec());
    }
    if qset == 92 || qset == 106 {
        return Ok(qs
            .iter()
            .filter(|q| !NEW90_IDS.contains(&q.id.as_str()))
            .cloned()
            .collect());
    }
    if qset == 62 {
        return Ok(qs
            .iter()
            .filter(|q| {
                !NEW_IDS.contains(&q.id.as_str()) && !NEW90_IDS.contains(&q.id.as_str())
            })
            .cloned()
            .collect());
    }
    if qset != 12 {
        return Err(format!(
            "--set {} 不认识：可选 12 / 62 / 92 / 100 / 106 / 114，或正好等于题库题数（当前 {} 道）",
            qset, all
        ));
    }
    let mut order: Vec<String> = Vec::new();
    for b in BAND_ALL {
        if qs.iter().any(|q| q.band == b) {
            order.push(b.to_string());
        }
    }
    let mut ids: Vec<String> = order
        .iter()
        .map(|b| {
            qs.iter()
                .find(|q| &q.band == b)
                .expect("档里有题")
                .id
                .clone()
        })
        .collect();
    for i in 1..6 {
        if ids.len() >= 12 {
            break;
        }
        for b in &order {
            if ids.len() >= 12 {
                break;
            }
            let in_band: Vec<&Question> = qs.iter().filter(|q| &q.band == b).collect();
            if i < in_band.len() {
                ids.push(in_band[i].id.clone());
            }
        }
    }
    let keep = &ids[..ids.len().min(12)];
    Ok(qs.iter()
        .filter(|q| keep.contains(&q.id))
        .cloned()
        .collect())
}



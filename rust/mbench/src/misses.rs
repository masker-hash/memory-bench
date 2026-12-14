//! 失手台账：把「第一名没中」的题一条条列出来，说清第一条被谁抢走了。
//!
//! 为什么单开一个子命令：@1 只有一个百分数，看不出「错在哪」。真正给库提改进线索的
//! 是三种错法——第一条是**已被替换的旧条目**、第一条**长得像但不是答案**、第一条对
//! 但**条件不全**。这三种的修法完全不同：第一种要认时效/退役，第二种要收紧语义，第三种
//! 要做多条件聚合。分不清就只能瞎调参。
//!
//! 数据全部来自跑分结果文件（`run_bench.py --out` 那份），不重跑、不连库：
//! 每条明细里已经有 `rank`（第一条命中在第几位）、`top`（返回的前 k 条）、`gold`。
//! 所以这个命令的结果是可复算的——同一份结果文件跑一百遍，清单一个字都不变。
//!
//! `--gold` 再加一层：把第一条与金标的**正文摊开**，并打四种机械标签（都只看档位、kind、
//! 时间、金标条数，不做语义打分）：
//!   - `旧条抢新条`：superseded / expire 档，或题面问「现在/还…」而第一条比金标早；
//!   - `归属抢位`：scope 档，或第一条标题是「爸妈/公司/爱人/同事」那边的东西；
//!   - `过程条抢位`：第一条是 doc（叙述/汇总），金标不是；
//!   - `多答案题`：金标不止一条，而第一条一条都不占；
//!   - `比较题`：题面问「谁 / 哪个 / 哪件事」这种要两边对照的，金标却只给一条。
//! 标签只是把「值得人看一遍」的题挑出来，判定仍然是人来做。
//!
//! 用法：
//!   mbench misses --answers bench/results/v51_100.json [--band count] [--k 5] [--top 10] [--gold]

use std::collections::HashMap;

use serde_json::Value;

use crate::bank;

struct Row {
    id: String,
    band: String,
    rank: i64,
    top: Vec<String>,
    gold: Vec<String>,
    q: String,
}

fn snippet(s: &str, n: usize) -> String {
    let one: String = s.chars().map(|c| if c == '\n' { ' ' } else { c }).collect();
    one.chars().take(n).collect()
}

/// 四种机械标签。只看档位 / kind / 时间 / 金标条数，宁可漏标也不瞎猜。
fn tags_of(
    band: &str,
    q: &str,
    gold: &[String],
    top1: Option<&bank::Entry>,
    gold_e: Option<&bank::Entry>,
) -> Vec<&'static str> {
    let mut out: Vec<&'static str> = Vec::new();
    if band == "superseded" || band == "expire" {
        out.push("旧条抢新条");
    } else if let (Some(t), Some(g)) = (top1, gold_e) {
        let asks_now = ["现在", "如今", "还能", "还作数", "还挂"]
            .iter()
            .any(|w| q.contains(w));
        if asks_now && !t.t.is_empty() && !g.t.is_empty() && t.t < g.t {
            out.push("旧条抢新条（按时间）");
        }
    }
    if band == "scope" {
        out.push("归属抢位");
    } else if let Some(t) = top1 {
        let other_place = ["爸妈", "父母", "公司", "爱人", "同事", "弟弟"]
            .iter()
            .any(|w| t.title.contains(w));
        let mine = ["我家", "自己", "我自己的"].iter().any(|w| q.contains(w));
        if other_place && mine {
            out.push("归属抢位（按标题）");
        }
    }
    if let (Some(t), Some(g)) = (top1, gold_e) {
        if t.kind == "doc" && g.kind != "doc" {
            out.push("过程条抢位");
        }
    }
    if gold.len() > 1 && !top1.map(|t| gold.contains(&t.id)).unwrap_or(false) {
        out.push("多答案题（第一条一条不占）");
    }
    // 比较题：题面问「谁 / 哪个 / 哪件事」这种要两边对照的，金标只给一条就是漏条。
    // 这条是量出来的：第一版四种标签把 CF09（谁更用得上驾照）漏了——它不属「多答案」形态
    // （gold 只有一条），也不属旧条/归属/过程条，只有题面能说明它要两个答案。
    if gold.len() == 1 {
        let asks_both = ["谁", "哪个", "哪件事", "哪件", "哪边", "还是"]
            .iter()
            .any(|w| q.contains(w));
        let top1_hit = top1.map(|t| gold.contains(&t.id)).unwrap_or(false);
        if asks_both && !top1_hit {
            out.push("比较题（要两边，金标只给一条）");
        }
    }
    out
}

pub fn run(args: &[String]) -> Result<i32, String> {
    let path = args
        .iter()
        .position(|a| a == "--answers")
        .and_then(|i| args.get(i + 1))
        .cloned()
        .ok_or_else(|| "用法：mbench misses --answers <跑分结果.json> [--band 档位] [--top N] [--gold]".to_string())?;
    let band = args
        .iter()
        .position(|a| a == "--band")
        .and_then(|i| args.get(i + 1))
        .cloned();
    let show: usize = args
        .iter()
        .position(|a| a == "--top")
        .and_then(|i| args.get(i + 1))
        .and_then(|s| s.parse().ok())
        .unwrap_or(40);
    let with_gold = args.iter().any(|a| a == "--gold");

    let txt = std::fs::read_to_string(&path).map_err(|e| format!("读不到 {}：{}", path, e))?;
    let v: Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", path, e))?;

    // 结果文件里 detail 的键随后端变（http / lex / vec / hybrid），取第一个能用的。
    let detail = v
        .get("detail")
        .and_then(|d| d.as_object())
        .and_then(|o| o.values().find(|x| x.is_array()))
        .and_then(|x| x.as_array())
        .ok_or_else(|| "这份结果里没有 detail（要 run_bench.py --out 打出来的那份，不是成绩单）".to_string())?;

    let mut n_total = 0usize;
    let mut rows: Vec<Row> = Vec::new();
    for e in detail {
        let id = e.get("id").and_then(|x| x.as_str()).unwrap_or("?").to_string();
        let b = e.get("band").and_then(|x| x.as_str()).unwrap_or("?").to_string();
        if let Some(w) = &band {
            if &b != w {
                continue;
            }
        }
        n_total += 1;
        let rank = e.get("rank").and_then(|x| x.as_i64()).unwrap_or(-1);
        if rank == 1 {
            continue;
        }
        let strs = |k: &str| -> Vec<String> {
            e.get(k)
                .and_then(|x| x.as_array())
                .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                .unwrap_or_default()
        };
        let q = e.get("q").and_then(|x| x.as_str()).unwrap_or("").to_string();
        rows.push(Row { id, band: b, rank, top: strs("top"), gold: strs("gold"), q });
    }

    let n_miss = rows.len();
    println!("{}", "=".repeat(70));
    println!("失手台账：{} 题里 {} 题第一名没中（{:.1}%）", n_total, n_miss, if n_total == 0 { 0.0 } else { n_miss as f64 * 100.0 / n_total as f64 });
    if let Some(b) = &band {
        println!("只看 {} 档", b);
    }
    println!("{}", "=".repeat(70));

    // 三种错法分开数：rank<0 说明前 k 条一条都没中（真找不到）；
    // rank==2/3 说明金标在第 2、3 位被一条别的东西抢了第一名（最值得看）。
    let mut gone = 0usize;
    let mut near = 0usize;
    for r in &rows {
        if r.rank < 0 || r.rank >= 90 {
            gone += 1;
        } else {
            near += 1;
        }
    }
    println!("  前 k 条都没中（真找不到）：{} 题", gone);
    println!("  进了前 k 条、但不是第一条：{} 题（这类最值得看，改对了 @1 直接涨）", near);
    println!();

    // 名次分层：一条线看出短板在「召回」还是在「排序」。
    // 结果文件只有前 k 条明细（rank 是「第几位」或「没进前 k」哨兵），所以只分到第 k 名为止，
    // 23 名、200 名那些层这里看不到——那是跑分端没留，不是这里算不出。
    let k = v
        .get("env")
        .and_then(|e| e.get("k"))
        .and_then(|x| x.as_i64())
        .filter(|x| *x >= 2)
        .unwrap_or(5);
    let mut at = vec![0usize; (k + 1) as usize]; // 下标 1..=k
    for r in &rows {
        if r.rank >= 1 && r.rank <= k {
            at[r.rank as usize] += 1;
        }
    }
    let first = n_total.saturating_sub(n_miss);
    print!("  名次分层：第 1 名 {}", first);
    for p in 2..=k as usize {
        print!("；第 {} 名 {}", p, at[p]);
    }
    println!("；前 {} 条没进 {}", k, gone);
    println!();

    // 摊开模式：把每条失手的第一名与金标正文摆出来，并打机械标签。
    let corpus: Option<HashMap<String, bank::Entry>> = if with_gold {
        Some(bank::corpus().into_iter().map(|e| (e.id.clone(), e)).collect())
    } else {
        None
    };

    let mut tagged_counts: Vec<(&'static str, usize)> = vec![
        ("旧条抢新条", 0),
        ("旧条抢新条（按时间）", 0),
        ("归属抢位", 0),
        ("归属抢位（按标题）", 0),
        ("过程条抢位", 0),
        ("多答案题（第一条一条不占）", 0),
        ("比较题（要两边，金标只给一条）", 0),
    ];
    let mut tagged_rows: Vec<(usize, Vec<&'static str>)> = Vec::new();
    if let Some(map) = &corpus {
        for (i, r) in rows.iter().enumerate() {
            let top1 = r.top.first().and_then(|t| map.get(t));
            let gold_e = r.gold.first().and_then(|g| map.get(g));
            let tags = tags_of(&r.band, &r.q, &r.gold, top1, gold_e);
            for t in &tags {
                if let Some(slot) = tagged_counts.iter_mut().find(|(n, _)| n == t) {
                    slot.1 += 1;
                }
            }
            if !tags.is_empty() {
                tagged_rows.push((i, tags));
            }
        }
        let n_tagged = tagged_rows.len();
        println!("  值得人看一遍的：{} 题（{}）", n_tagged, if n_tagged == 0 { "没有".to_string() } else { tagged_counts.iter().filter(|(_, c)| *c > 0).map(|(n, c)| format!("{} {}", n, c)).collect::<Vec<_>>().join("、") });
        println!();
    }

    // 有标签的排前面，其余按原顺序；--gold 只影响展示，不改判定。
    let mut order: Vec<usize> = (0..rows.len()).collect();
    if with_gold {
        order.sort_by_key(|i| {
            let tagged = tagged_rows.iter().any(|(j, _)| *j == *i);
            (!tagged, *i)
        });
    }

    for (shown, idx) in order.iter().take(show).enumerate() {
        let r = &rows[*idx];
        let first = r.top.first().map(String::as_str).unwrap_or("（没返回）");
        let golds: Vec<&str> = r.gold.iter().map(String::as_str).collect();
        let where_gold = r
            .gold
            .iter()
            .filter_map(|g| r.top.iter().position(|t| t == g).map(|p| p + 1))
            .min();
        println!("{:>2}. [{}] {}  {}", shown + 1, r.id, r.band, r.q);
        println!(
            "    第一条返回 {}（{}），金标在 {}，排名 {}",
            first,
            if golds.contains(&first) { "对" } else { "不是金标" },
            match where_gold {
                Some(p) => format!("第 {} 位", p),
                None => "前 k 条里没有".to_string(),
            },
            if r.rank < 0 || r.rank >= 90 { "没进前 k".to_string() } else { format!("第 {}", r.rank) }
        );
        println!("    返回：{}", r.top.join(" "));
        println!("    金标：{}", r.gold.join(" "));

        if let Some(map) = &corpus {
            let top1 = r.top.first().and_then(|t| map.get(t));
            let gold_e = r.gold.first().and_then(|g| map.get(g));
            let tags = tags_of(&r.band, &r.q, &r.gold, top1, gold_e);
            if tags.is_empty() {
                println!("    标签：无（按档/kind/时间都不像尺子的问题，多半是真 miss）");
            } else {
                println!("    标签：{}", tags.join("、"));
            }
            if let Some(t) = top1 {
                println!("    第一条：{}｜{}｜{}｜{}", t.id, t.kind, t.t, t.title);
                println!("            {}", snippet(&t.content, 150));
            } else if let Some(id) = r.top.first() {
                println!("    第一条：{}（不在语料里）", id);
            }
            for g in &r.gold {
                match map.get(g) {
                    Some(e) => {
                        println!("    金标条：{}｜{}｜{}｜{}", e.id, e.kind, e.t, e.title);
                        println!("            {}", snippet(&e.content, 150));
                    }
                    None => println!("    金标条：{}（不在语料里）", g),
                }
            }
        }
        println!();
    }
    if n_miss > show {
        println!("（还有 {} 题没列，--top 调大点）", n_miss - show);
    }

    // 跟 score 的 @1 对一下，防止「台账」和「成绩」说的是两件事。
    if let Some(s) = v.get("summary").and_then(|x| x.as_object()).and_then(|o| o.values().next()) {
        if let (Some(hit1), Some(n)) = (s.get("hit@1").and_then(|x| x.as_i64()), s.get("n").and_then(|x| x.as_i64())) {
            if band.is_none() {
                let expect = n - hit1;
                let mark = if expect as usize == n_miss { "对得上" } else { "对不上，成绩和台账不是同一份" };
                println!("成绩里 @1 命中 {} / {}，所以该有 {} 题没中；本清单 {} 题 —— {}", hit1, n, expect, n_miss, mark);
            }
        }
    }
    Ok(0)
}

#[cfg(test)]
mod tests {
    //! 标签的反证：给一组造好的输入，该打的打上、不该打的别乱打。
    //! 这些不测「判得准不准」（判定仍然是人做），只测「规则跑在该跑的地方」。

    use super::tags_of;
    use crate::bank::Entry;

    fn e(id: &str, kind: &str, t: &str, title: &str) -> Entry {
        Entry {
            id: id.to_string(),
            kind: kind.to_string(),
            title: title.to_string(),
            content: String::new(),
            t: t.to_string(),
        }
    }

    fn gold(ids: &[&str]) -> Vec<String> {
        ids.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn 标签_旧档与归属档各打一条() {
        let t = tags_of("superseded", "我的仓库盘现在多大", &gold(&["m055"]), Some(&e("m031", "fact", "2026-05-10", "旧仓库盘")), Some(&e("m055", "fact", "2026-08-01", "新仓库盘")));
        assert_eq!(t, vec!["旧条抢新条"]);

        let t = tags_of("scope", "我家现在的路由器是什么型号", &gold(&["m005"]), Some(&e("m114", "fact", "2026-03-02", "爸妈家的路由器")), Some(&e("m005", "fact", "2026-06-01", "路由器型号")));
        // 这一条同时满足「归属」与「按时间」两条规则，都打上是对的（多标签不算错）
        assert!(t.contains(&"归属抢位"), "{:?}", t);
    }

    #[test]
    fn 标签_时间与标题两条辅助规则也能打上() {
        // 不靠档位，靠题面问「现在」+ 第一条更早
        let t = tags_of("fact", "这台路由器现在是什么型号", &gold(&["m005"]), Some(&e("m029", "fact", "2026-01-01", "路由器中间那代")), Some(&e("m005", "fact", "2026-06-01", "路由器型号")));
        assert!(t.contains(&"旧条抢新条（按时间）"), "{:?}", t);

        // 不靠档位，靠标题里是「爸妈那边」
        let t = tags_of("fact", "我家扫地机几点开始扫", &gold(&["m049"]), Some(&e("m128", "fact", "2026-04-01", "爸妈家的扫地机")), Some(&e("m049", "fact", "2026-06-01", "扫地机新时间")));
        assert!(t.contains(&"归属抢位（按标题）"), "{:?}", t);
    }

    #[test]
    fn 标签_过程条与多答案() {
        let t = tags_of("conflict", "同样一个温度，谁家设得更省电", &gold(&["m121"]), Some(&e("m042", "doc", "2026-07-06", "空调这事讨论过好几轮")), Some(&e("m121", "fact", "2026-07-07", "爸妈家空调")));
        assert!(t.contains(&"过程条抢位"), "{:?}", t);

        let t = tags_of("count", "公司那头我自己会用到几台设备", &gold(&["m112", "m115", "m111"]), Some(&e("m113", "fact", "2026-09-22", "公司会议室的旧笔记本")), None);
        assert!(t.contains(&"多答案题（第一条一条不占）"), "{:?}", t);
    }

    #[test]
    fn 标签_比较题金标只给一条要打上() {
        // CF09：问「谁更用得上」，金标只有自己那条——第一版四种标签漏的就是它
        let t = tags_of(
            "conflict",
            "同样一件事，我和爱人谁更用得上驾照",
            &gold(&["m070"]),
            Some(&e("m102", "fact", "2026-04-09", "爱人的驾照")),
            Some(&e("m070", "fact", "2026-04-08", "驾照")),
        );
        assert!(t.contains(&"比较题（要两边，金标只给一条）"), "{:?}", t);

        // 不是比较题就不许打
        let t = tags_of(
            "fact",
            "我桌上那块屏是几寸的",
            &gold(&["m057"]),
            Some(&e("m081", "fact", "2026-09-18", "书房布局")),
            Some(&e("m057", "fact", "2026-09-16", "显示器")),
        );
        assert!(!t.iter().any(|x| x.contains("比较题")), "真 miss 被打上了比较题：{:?}", t);
    }

    #[test]
    fn 标签_真失手不该乱打() {
        // A01：存文件那台机器内存多大，第一条是会议室旧笔记本，档位是 alias，金标一条，第一条是 fact
        let t = tags_of("alias", "存文件那台机器内存多大", &gold(&["m001"]), Some(&e("m113", "fact", "2026-09-22", "公司会议室的旧笔记本")), Some(&e("m001", "fact", "2026-11-20", "NAS 硬件规格")));
        assert!(t.is_empty(), "真失手被打上了标签：{:?}", t);
    }
}

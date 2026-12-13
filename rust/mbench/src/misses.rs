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
//! 用法：
//!   mbench misses --answers bench/results/v51_100.json [--band count] [--k 5] [--top 10]

pub fn run(args: &[String]) -> Result<i32, String> {
    let path = args
        .iter()
        .position(|a| a == "--answers")
        .and_then(|i| args.get(i + 1))
        .cloned()
        .ok_or_else(|| "用法：mbench misses --answers <跑分结果.json> [--band 档位] [--top N]".to_string())?;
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

    let txt = std::fs::read_to_string(&path).map_err(|e| format!("读不到 {}：{}", path, e))?;
    let v: serde_json::Value = serde_json::from_str(&txt).map_err(|e| format!("{} 不是合法 JSON：{}", path, e))?;

    // 结果文件里 detail 的键随后端变（http / lex / vec / hybrid），取第一个能用的。
    let detail = v
        .get("detail")
        .and_then(|d| d.as_object())
        .and_then(|o| o.values().find(|x| x.is_array()))
        .and_then(|x| x.as_array())
        .ok_or_else(|| "这份结果里没有 detail（要 run_bench.py --out 打出来的那份，不是成绩单）".to_string())?;

    let mut n_total = 0usize;
    let mut rows: Vec<(String, String, i64, Vec<String>, Vec<String>, String)> = Vec::new();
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
        rows.push((id, b, rank, strs("top"), strs("gold"), q));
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
    for (_, _, rank, _, _, _) in &rows {
        if *rank < 0 || *rank >= 90 {
            gone += 1;
        } else {
            near += 1;
        }
    }
    println!("  前 k 条都没中（真找不到）：{} 题", gone);
    println!("  进了前 k 条、但不是第一条：{} 题（这类最值得看，改对了 @1 直接涨）", near);
    println!();

    for (i, (id, b, rank, top, gold, q)) in rows.iter().take(show).enumerate() {
        let first = top.first().map(String::as_str).unwrap_or("（没返回）");
        let golds: Vec<&str> = gold.iter().map(String::as_str).collect();
        let where_gold = gold
            .iter()
            .filter_map(|g| top.iter().position(|t| t == g).map(|p| p + 1))
            .min();
        println!("{:>2}. [{}] {}  {}", i + 1, id, b, q);
        println!(
            "    第一条返回 {}（{}），金标在 {}，排名 {}",
            first,
            if golds.contains(&first) { "对" } else { "不是金标" },
            match where_gold {
                Some(p) => format!("第 {} 位", p),
                None => "前 k 条里没有".to_string(),
            },
            if *rank < 0 || *rank >= 90 { "没进前 k".to_string() } else { format!("第 {}", rank) }
        );
        println!("    返回：{}", top.join(" "));
        println!("    金标：{}", gold.join(" "));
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

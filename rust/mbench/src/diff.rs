//! 两次跑分对比：改完检索，到底救了几道、伤了几道、净赚多少。
//!
//! 为什么需要：改检索有副作用。调一条降权规则，救回「旧仓库盘抢新仓库盘」的同时，
//! 很可能把三道本来对的打下去。只看总分 65→66 看不出这件事，得逐题看名次怎么动。
//! 以前是人工对着两份 json 数，容易漏、也容易只报好的那半。
//!
//! 口径：两份结果必须**同一批题**（按 id 对）。只在一边出现的题不参与对比，但会单独报出来——
//! 那通常意味着题量/口径变了，这时候两个总分根本不能直接比。
//!
//! 名次按跑分结果里的 `rank` 读：1 是第一名；`<0` 或 `>=90` 是「前 k 条没进」（哨兵值 99）。
//!
//! 用法：
//!   mbench diff --a 旧结果.json --b 新结果.json [--show 20]

use serde_json::Value;

fn flag(args: &[String], name: &str) -> Option<String> {
    args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).cloned()
}

fn detail_of(txt: &str, p: &str) -> Result<Vec<(String, i64)>, String> {
    let v: Value = serde_json::from_str(txt).map_err(|e| format!("{} 不是合法 JSON：{}", p, e))?;
    let d = v
        .get("detail")
        .and_then(|x| x.as_object())
        .and_then(|o| o.values().find(|x| x.is_array()))
        .and_then(|x| x.as_array())
        .ok_or_else(|| format!("{} 里没有 detail 数组（要 run_bench.py --out 打出来的那份）", p))?;
    Ok(d.iter()
        .filter_map(|e| {
            let id = e.get("id").and_then(|x| x.as_str())?.to_string();
            let r = e.get("rank").and_then(|x| x.as_i64()).unwrap_or(-1);
            Some((id, r))
        })
        .collect())
}

fn miss(r: i64) -> bool {
    r < 0 || r >= 90
}

/// 名次归一成「第几」：没进前 k 的统一当 99
fn norm(r: i64) -> i64 {
    if miss(r) {
        99
    } else {
        r
    }
}

/// 一次对比的全部结果（run 只负责打印，测试直接查这些字段）
pub struct Cmp {
    pub sa: Stat,
    pub sb: Stat,
    pub saved: Vec<String>,
    pub lost: Vec<String>,
    pub moved: Vec<(String, i64, i64)>,
    pub gained5: i64,
    pub lost5: i64,
    pub only_a: Vec<String>,
    pub only_b: Vec<String>,
}

pub struct Stat {
    pub n: usize,
    pub h1: usize,
    pub h3: usize,
    pub h5: usize,
    pub mrr: f64,
}

fn stat(rs: &[(String, i64)]) -> Stat {
    let mut s = Stat { n: rs.len(), h1: 0, h3: 0, h5: 0, mrr: 0.0 };
    for (_, r) in rs {
        if miss(*r) {
            continue;
        }
        if *r == 1 {
            s.h1 += 1;
        }
        if *r <= 3 {
            s.h3 += 1;
        }
        if *r <= 5 {
            s.h5 += 1;
        }
        s.mrr += 1.0 / *r as f64;
    }
    if s.n > 0 {
        s.mrr /= s.n as f64;
    }
    s
}

pub fn compare(ra: &[(String, i64)], rb: &[(String, i64)]) -> Cmp {
    let map_a: std::collections::BTreeMap<String, i64> = ra.iter().cloned().collect();
    let map_b: std::collections::BTreeMap<String, i64> = rb.iter().cloned().collect();
    let mut saved = Vec::new();
    let mut lost = Vec::new();
    let mut moved: Vec<(String, i64, i64)> = Vec::new();
    let mut gained5 = 0i64;
    let mut lost5 = 0i64;
    for (id, a) in &map_a {
        let Some(&b) = map_b.get(id) else { continue };
        let (na, nb) = (norm(*a), norm(b));
        if na != 1 && nb == 1 {
            saved.push(id.clone());
        }
        if na == 1 && nb != 1 {
            lost.push(id.clone());
        }
        if na != 1 && nb != 1 && na != nb {
            moved.push((id.clone(), na, nb));
        }
        if na > 5 && nb <= 5 {
            gained5 += 1;
        }
        if na <= 5 && nb > 5 {
            lost5 += 1;
        }
    }
    Cmp {
        sa: stat(ra),
        sb: stat(rb),
        saved,
        lost,
        moved,
        gained5,
        lost5,
        only_a: map_a.keys().filter(|k| !map_b.contains_key(*k)).cloned().collect(),
        only_b: map_b.keys().filter(|k| !map_a.contains_key(*k)).cloned().collect(),
    }
}

fn pct(a: usize, n: usize) -> f64 {
    if n == 0 {
        0.0
    } else {
        a as f64 * 100.0 / n as f64
    }
}

pub fn run(args: &[String]) -> Result<i32, String> {
    let pa = flag(args, "--a")
        .ok_or_else(|| "用法：mbench diff --a <旧结果.json> --b <新结果.json> [--show N]".to_string())?;
    let pb = flag(args, "--b")
        .ok_or_else(|| "用法：mbench diff --a <旧结果.json> --b <新结果.json> [--show N]".to_string())?;
    let show: usize = flag(args, "--show").and_then(|s| s.parse().ok()).unwrap_or(20);

    let ta = std::fs::read_to_string(&pa).map_err(|e| format!("读不到 {}：{}", pa, e))?;
    let tb = std::fs::read_to_string(&pb).map_err(|e| format!("读不到 {}：{}", pb, e))?;
    let ra = detail_of(&ta, &pa)?;
    let rb = detail_of(&tb, &pb)?;

    let c = compare(&ra, &rb);
    let (sa, sb) = (&c.sa, &c.sb);
    let (saved, lost, moved) = (&c.saved, &c.lost, &c.moved);
    let (gained5, lost5) = (c.gained5, c.lost5);
    let (only_a, only_b) = (&c.only_a, &c.only_b);
    println!("{}", "=".repeat(70));
    println!("两次跑分对比");
    println!("  A（旧）：{}", pa);
    println!("  B（新）：{}", pb);
    println!("{}", "=".repeat(70));
    println!(
        "{:<8}{:>10}{:>10}{:>10}",
        "", "A", "B", "差"
    );
    println!(
        "{:<8}{:>9.1}%{:>9.1}%{:>+9.1}分",
        "第一名",
        pct(sa.h1, sa.n),
        pct(sb.h1, sb.n),
        pct(sb.h1, sb.n) - pct(sa.h1, sa.n)
    );
    println!(
        "{:<8}{:>9.1}%{:>9.1}%{:>+9.1}分",
        "前三条",
        pct(sa.h3, sa.n),
        pct(sb.h3, sb.n),
        pct(sb.h3, sb.n) - pct(sa.h3, sa.n)
    );
    println!(
        "{:<8}{:>9.1}%{:>9.1}%{:>+9.1}分",
        "前五条",
        pct(sa.h5, sa.n),
        pct(sb.h5, sb.n),
        pct(sb.h5, sb.n) - pct(sa.h5, sa.n)
    );
    println!("{:<8}{:>10.3}{:>10.3}{:>+10.3}", "MRR", sa.mrr, sb.mrr, sb.mrr - sa.mrr);
    println!(
        "题数    {:>10}{:>10}",
        sa.n, sb.n
    );

    // 逐题结论已在 compare 里算好，这里只打印
    println!();
    println!("{}", "-".repeat(70));
    println!(
        "第一名：救回 {} 道，丢掉 {} 道，净 {:+} 道",
        saved.len(),
        lost.len(),
        saved.len() as i64 - lost.len() as i64
    );
    println!("前五条：从「前五外」挤进来 {} 道，掉出去 {} 道", gained5, lost5);
    println!("名次挪动（两次都没进第一的）：{} 道", moved.len());
    if !only_a.is_empty() || !only_b.is_empty() {
        println!();
        println!(
            "⚠ 题集不一样：只在 A 里有 {} 道（{}），只在 B 里有 {} 道（{}）",
            only_a.len(),
            only_a.iter().take(8).map(|s| s.as_str()).collect::<Vec<_>>().join(" "),
            only_b.len(),
            only_b.iter().take(8).map(|s| s.as_str()).collect::<Vec<_>>().join(" ")
        );
        println!("  口径变了的话，上面三个总分不能直接比——先确认题量一致。");
    }

    if !saved.is_empty() {
        println!();
        println!("救回来的（A 没中第一、B 中了）：");
        for id in saved.iter().take(show) {
            println!("  + {}", id);
        }
    }
    if !lost.is_empty() {
        println!();
        println!("打下去的（A 中了第一、B 没中）：");
        for id in lost.iter().take(show) {
            println!("  - {}", id);
        }
    }
    if !moved.is_empty() {
        println!();
        println!("名次挪动（前 {} 道，按挪动幅度）：", show.min(moved.len()));
        let mut mv = moved.clone();
        mv.sort_by_key(|(_, a, b)| -((a - b).abs()));
        for (id, a, b) in mv.iter().take(show) {
            let arrow = if b < a { "↑" } else { "↓" };
            let sa = if *a >= 99 { "前五外".to_string() } else { format!("第 {}", a) };
            let sb2 = if *b >= 99 { "前五外".to_string() } else { format!("第 {}", b) };
            println!("  {} {} {} → {}", arrow, id, sa, sb2);
        }
    } else if saved.is_empty() && lost.is_empty() {
        println!();
        println!("两次逐题名次一模一样——改动没有落到这份题集上，或者压根没生效。");
    }

    Ok(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn rs(v: &[(&str, i64)]) -> Vec<(String, i64)> {
        v.iter().map(|(a, b)| (a.to_string(), *b)).collect()
    }

    #[test]
    fn 对比_救回与丢掉要分开数() {
        let a = rs(&[("A01", 3), ("A02", 1)]);
        let b = rs(&[("A01", 1), ("A02", 3)]);
        let c = compare(&a, &b);
        assert_eq!(c.saved, vec!["A01".to_string()], "救回要单独列");
        assert_eq!(c.lost, vec!["A02".to_string()], "丢掉要单独列");
        assert_eq!(c.sa.h1, 1);
        assert_eq!(c.sb.h1, 1, "一救一丢，净变化是 0，不许只报救回的那半");
    }

    #[test]
    fn 对比_题集不一样必须报出来() {
        let a = rs(&[("A01", 1), ("A02", 2)]);
        let b = rs(&[("A01", 1)]);
        let c = compare(&a, &b);
        assert_eq!(c.only_a, vec!["A02".to_string()]);
        assert!(c.only_b.is_empty());
        assert_ne!(c.sa.n, c.sb.n, "题数不同时两个总分不能直接比");
    }

    #[test]
    fn 对比_哨兵值不许当成名次() {
        // -1 与 99 都是「前 k 条没进」，不许算成「从 -1 名挪到 99 名」
        let a = rs(&[("A01", -1)]);
        let b = rs(&[("A01", 99)]);
        let c = compare(&a, &b);
        assert!(c.moved.is_empty(), "{:?}", c.moved);
        assert_eq!(c.sa.h1, 0);
        // 从「没进」到第一名，仍要算救回
        let c2 = compare(&rs(&[("A01", -1)]), &rs(&[("A01", 1)]));
        assert_eq!(c2.saved, vec!["A01".to_string()]);
    }

    #[test]
    fn 对比_MRR要按全题数除() {
        // 两题：一题第一名、一题第 3 名 → (1 + 1/3) / 2
        let c = compare(&rs(&[("A01", 1), ("A02", 3)]), &rs(&[("A01", 1), ("A02", 3)]));
        assert!((c.sa.mrr - 2.0 / 3.0).abs() < 1e-9, "{}", c.sa.mrr);
    }
}

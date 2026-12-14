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

/// 两份结果文件里记的「库状态指纹」对照。
///
/// 为什么要有：2026-12-14 拿同一份 100 题、同一份语料在另一份库上复跑，得 61.0% 而不是
/// 仓里记的 65.0%，24 道题名次变了。检索代码一个字没改——变的是库自己的派生状态
/// （联想图 edge 数、recency 衰减、expand 扩展）。那时候结果文件里根本没记这些，
/// 只能靠人一条条翻库。现在指纹记上了，diff 顺手对一下，别再把人看歪。
pub struct StateCmp {
    /// 两边各自有没有状态指纹（false = 早于 2026-12-14 的结果文件，读不出来）
    pub known: (bool, bool),
    /// 逐项差异，形如 "expand.enabled：开 → 关"
    pub diffs: Vec<String>,
}

/// 只比会真的改写名次的那几项；policy_fp 是兜底，其余键值由它一并代表。
///
/// `version` 排第一：2026-12-14 实测同一份语料、同样全新的库，0.6.71 出 61.0%、
/// 0.6.72 出 66.0%、0.6.86 出 65.0%——**服务版本比库状态更主导**。之前只记库状态，
/// 于是把「用旧包跑」误判成「库状态漂了」，多花了一天去查联想图。
const STATE_KEYS: [&str; 7] = [
    "version",
    "expand.enabled",
    "recency_enabled",
    "query.rewrite",
    "edges",
    "active",
    "schema",
];

fn show(v: &Value) -> String {
    match v {
        Value::Bool(true) => "开".to_string(),
        Value::Bool(false) => "关".to_string(),
        Value::String(s) => s.clone(),
        other => other.to_string(),
    }
}

pub fn cmp_state(a: Option<&Value>, b: Option<&Value>) -> StateCmp {
    let mut c = StateCmp { known: (a.is_some(), b.is_some()), diffs: Vec::new() };
    let (Some(a), Some(b)) = (a, b) else { return c };
    for k in STATE_KEYS {
        let (va, vb) = (a.get(k), b.get(k));
        if let (Some(va), Some(vb)) = (va, vb) {
            if va != vb {
                c.diffs.push(format!("{}：{} → {}", k, show(va), show(vb)));
            }
        }
    }
    // policy 全量哈希不同、但上面六项一样，说明差在别的键上，也要说一声
    if let (Some(pa), Some(pb)) = (a.get("policy_fp"), b.get("policy_fp")) {
        if pa != pb && c.diffs.is_empty() {
            c.diffs.push(format!("policy_fp：{} → {}", show(pa), show(pb)));
        }
    }
    c
}

/// `--strict` 要不要拦：能自动跑的场合（脚本、CI、发版前）不能只靠人眼看一行感叹号。
///
/// 规则：两边都得有指纹，且六项 + policy_fp 全同，才放行。理由很直白——
/// 库状态不一样时，「救回 4 道」可能纯属库自己挪了位置，把它当成检索改动的功劳，
/// 就是拿一个假结论去改检索。宁可拦下来让人确认一句。
pub fn strict_verdict(c: &StateCmp) -> Option<String> {
    match c.known {
        (false, false) => Some("两份结果都没有库状态指纹".to_string()),
        (false, _) => Some("A 没有库状态指纹".to_string()),
        (_, false) => Some("B 没有库状态指纹".to_string()),
        _ => {
            if c.diffs.is_empty() {
                None
            } else {
                Some(format!("库状态不同：{}", c.diffs.join("；")))
            }
        }
    }
}

fn state_of(txt: &str) -> Option<Value> {
    let v: Value = serde_json::from_str(txt).ok()?;
    v.get("env")?.get("state")?.as_object().map(|o| Value::Object(o.clone()))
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
    let strict = args.iter().any(|a| a == "--strict");

    let ta = std::fs::read_to_string(&pa).map_err(|e| format!("读不到 {}：{}", pa, e))?;
    let tb = std::fs::read_to_string(&pb).map_err(|e| format!("读不到 {}：{}", pb, e))?;
    let ra = detail_of(&ta, &pa)?;
    let rb = detail_of(&tb, &pb)?;
    let (st_a, st_b) = (state_of(&ta), state_of(&tb));
    let sc = cmp_state(st_a.as_ref(), st_b.as_ref());

    let c = compare(&ra, &rb);
    let (sa, sb) = (&c.sa, &c.sb);
    let (saved, lost, moved) = (&c.saved, &c.lost, &c.moved);
    let (gained5, lost5) = (c.gained5, c.lost5);
    let (only_a, only_b) = (&c.only_a, &c.only_b);
    println!("{}", "=".repeat(70));
    println!("两次跑分对比");
    println!("  A（旧）：{}", pa);
    println!("  B（新）：{}", pb);
    match sc.known {
        (true, true) => {}
        (false, false) => {
            println!("库状态：两边都没记指纹（早于 2026-12-14 的结果文件），分不清差异来自检索改动还是库状态漂移。");
        }
        (true, false) => println!("库状态：B 没记指纹，A 的指纹无从对照。"),
        (false, true) => println!("库状态：A 没记指纹，B 的指纹无从对照。"),
    }
    if !sc.diffs.is_empty() {
        println!("⚠ 两边库状态不同：{}", sc.diffs.join("；"));
        println!("  名次变化可能只是库不一样（联想图/衰减/扩展），别急着记成检索改动的功劳。");
    }
    println!();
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

    if strict {
        if let Some(why) = strict_verdict(&sc) {
            println!();
            println!("[strict] 不肯就这么算：{}。", why);
            println!("  先确认两份跑在同一份库状态上，再来谈这几道题的进出。");
            return Ok(1);
        }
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

    #[test]
    fn 状态_两边都没指纹就直说分不清() {
        let c = cmp_state(None, None);
        assert_eq!(c.known, (false, false));
        assert!(c.diffs.is_empty());
    }

    #[test]
    fn 状态_一边有一边没有也要说话() {
        let a: Value = serde_json::json!({"expand.enabled": true});
        let c = cmp_state(Some(&a), None);
        assert_eq!(c.known, (true, false), "一边缺指纹不能当成「状态一致」");
        assert!(c.diffs.is_empty());
    }

    #[test]
    fn 状态_开关反了必须点名是哪一项() {
        let a: Value = serde_json::json!({"expand.enabled": true, "edges": 376});
        let b: Value = serde_json::json!({"expand.enabled": false, "edges": 376});
        let c = cmp_state(Some(&a), Some(&b));
        assert_eq!(c.diffs.len(), 1, "{:?}", c.diffs);
        assert!(c.diffs[0].contains("expand.enabled"), "{}", c.diffs[0]);
        assert!(c.diffs[0].contains("开") && c.diffs[0].contains("关"), "{}", c.diffs[0]);
    }

    #[test]
    fn 状态_六项都一样就算一致() {
        let a: Value = serde_json::json!({
            "policy_fp": "76f7", "expand.enabled": true, "recency_enabled": true,
            "query.rewrite": true, "edges": 376, "active": 118, "schema": "15"});
        let c = cmp_state(Some(&a), Some(&a.clone()));
        assert!(c.diffs.is_empty(), "{:?}", c.diffs);
    }

    #[test]
    fn 状态_六项一样但policy整体不同也得报() {
        let a: Value = serde_json::json!({"policy_fp": "aaaa", "edges": 376});
        let b: Value = serde_json::json!({"policy_fp": "bbbb", "edges": 376});
        let c = cmp_state(Some(&a), Some(&b));
        assert_eq!(c.diffs.len(), 1, "{:?}", c.diffs);
        assert!(c.diffs[0].contains("policy_fp"), "{}", c.diffs[0]);
    }

    #[test]
    fn 严格模式_没指纹就拦() {
        let c = cmp_state(None, None);
        assert!(strict_verdict(&c).is_some(), "两边都没指纹还放行，等于默许拿旧数字比");
    }

    #[test]
    fn 严格模式_状态一致才放行() {
        let a: Value = serde_json::json!({
            "policy_fp": "76f7", "expand.enabled": true, "recency_enabled": true,
            "query.rewrite": true, "edges": 376, "active": 118, "schema": "15"});
        assert!(strict_verdict(&cmp_state(Some(&a), Some(&a.clone()))).is_none());
        // 只差一项就该拦，而且拦的理由里点出是哪一项
        let b: Value = serde_json::json!({
            "policy_fp": "76f7", "expand.enabled": true, "recency_enabled": true,
            "query.rewrite": true, "edges": 0, "active": 118, "schema": "15"});
        let why = strict_verdict(&cmp_state(Some(&a), Some(&b))).expect("状态不同必须拦");
        assert!(why.contains("edges"), "{}", why);
    }

    #[test]
    fn 状态_版本不同必须点名() {
        // 这一条是拿真事写的：同一份语料、两个同样全新的库，只因为服务版本差 15 个提交，
        // 分数就从 65 掉到 61。那时候两份结果只记了库状态，于是被当成「库漂了」。
        let a: Value = serde_json::json!({"version": "0.6.86", "edges": 376});
        let b: Value = serde_json::json!({"version": "0.6.71", "edges": 376});
        let c = cmp_state(Some(&a), Some(&b));
        assert_eq!(c.diffs.len(), 1, "{:?}", c.diffs);
        assert!(c.diffs[0].contains("version"), "{}", c.diffs[0]);
        assert!(c.diffs[0].contains("0.6.86") && c.diffs[0].contains("0.6.71"), "{}", c.diffs[0]);
    }
}

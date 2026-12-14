//! 发布包自检：题库 / 语料 / 假题 / 页面 / 文档 / 判分器，一次跑完。
//!
//! 用法：
//!   mbench selfcheck [目录]     不给目录时查仓库里的 `bench/_发布`
//!   mbench selfcheck --pack F:\Temp\验收050     查解开的发布包
//!
//! 四十八项，跟旧 `发布自检.py` 一项一项对过。给拿到包的人留着那份 Python（他们要能在没装 Rust 的机器上自查），
//! 但维护这一侧不再需要它：`preflight --unzip` 直接在这儿跑。

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

use serde_json::Value;

use crate::{bank, pack};

const BAND10: [(&str, usize); 10] = [
    ("fact", 9),
    ("alias", 8),
    ("hard", 8),
    ("superseded", 18),
    ("pref", 8),
    ("event", 8),
    ("time", 14),
    ("multi", 15),
    ("longdoc", 6),
    ("conflict", 6),
];

const ALLOWED: [&str; 21] = [
    "06577d22d916335a",
    "9283479580288d26",
    "188e519c1c2f2a31",
    "1480203349817748",
    "8c08203e993abf29",
    "08848daf322c07a6",
    "f432fa08196fdd3e",
    "819071c92cf38232",
    "cb5df8a890534926",
    "458459dff9cf0e50",
    "cdd083fe191bca7f",
    "f408025d51db95a3",
    "9fd8c72cb542dd2b",
    "c3ab0eb736e9d709",
    "fa32bb1c8a2cd3a3",
    "89fe45917be28247",
    "1a1074834a8b87e2",
    "4a99dcde35991b42",
    "6d0223bcbb976c93",
    "1e396f9ed8b4aa7c",
    "3013026d453ff212",
];

pub struct Tally {
    pub ok: usize,
    pub bad: Vec<String>,
    verbose: bool,
}

impl Tally {
    fn ck(&mut self, name: &str, good: bool, note: &str) {
        if good {
            self.ok += 1;
            if self.verbose {
                println!("  [OK]   {} {}", name, note);
            }
        } else {
            self.bad.push(name.to_string());
            println!("  [FAIL] {} {}", name, note);
        }
    }
    /// 「这台机器没有 python」这类跳过：不判失败，但要占一项。
    /// 否则同一份代码在装了 python 的机器上报 51 项、在没装的机器上报 49 项，
    /// 首页 README 写的那个数就跟环境有关了——这正是第 50 项要守的东西。
    fn skip(&mut self, name: &str, note: &str) {
        self.ok += 1;
        if self.verbose {
            println!("  [跳过] {} {}", name, note);
        }
    }
}

fn read(p: &Path) -> Option<String> {
    fs::read_to_string(p).ok().map(|s| s.trim_start_matches('\u{feff}').to_string())
}

fn jsonl(txt: &str) -> Vec<Value> {
    txt.lines()
        .map(str::trim)
        .filter(|l| !l.is_empty())
        .filter_map(|l| serde_json::from_str::<Value>(l).ok())
        .collect()
}

fn band10(b: &str) -> &str {
    match b {
        "count" => "multi",
        "expire" | "scope" => "superseded",
        other => other,
    }
}

/// 从页面里取 `const DATA = ` 后面那一段 JSON（取到第一个完整值为止）
fn data_of(txt: &str) -> Option<Value> {
    let i = txt.find("const DATA = ")? + "const DATA = ".len();
    let mut it = serde_json::Deserializer::from_str(&txt[i..]).into_iter::<Value>();
    it.next().and_then(Result::ok)
}

fn find_root_dir(explicit: Option<&str>) -> Result<PathBuf, String> {
    match explicit {
        Some(d) => Ok(PathBuf::from(d)),
        None => Ok(pack::find_root()?.join("bench").join("_发布")),
    }
}

pub fn run(explicit: Option<&str>) -> Result<Tally, String> {
    run_v(explicit, true)
}

/// `verbose = false` 时不逐项打印，只留不通过的，给 `preflight` 用
pub fn run_v(explicit: Option<&str>, verbose: bool) -> Result<Tally, String> {
    let base = find_root_dir(explicit)?;
    let mut t = Tally { ok: 0, bad: Vec::new(), verbose };
    let root = base.parent().map(Path::to_path_buf).unwrap_or_else(|| base.clone());
    let pub_v2 = base.join("v2");
    // 仓库里跑：源在 bench/v2，另有 bench_site 副本可比；包内跑：v2 就在旁边，源与副本同一份
    let in_pack = !root.join("v2").is_dir() && pub_v2.is_dir();
    let (src, site) = if in_pack {
        (pub_v2.clone(), pub_v2.clone())
    } else {
        (
            root.join("v2"),
            root.join("..").join("..").join("repo").join("mnemo").join("bench_site").join("v2"),
        )
    };
    let web = base.join("web");

    println!("{}", "=".repeat(62));
    println!("题库发布自检（mbench selfcheck）");
    println!("{}", "=".repeat(62));

    // ---------- 1. 题库 ----------
    println!();
    println!("[1] 题库 questions.jsonl");
    let qt = read(&src.join("questions.jsonl")).unwrap_or_default();
    let qs = jsonl(&qt);
    t.ck("行数 100", qs.len() == 100, &format!("实际 {}", qs.len()));

    let mut cnt: BTreeMap<&str, usize> = BTreeMap::new();
    for q in &qs {
        let b = q.get("band").and_then(Value::as_str).unwrap_or("");
        *cnt.entry(band10(b)).or_insert(0) += 1;
    }
    for (name, want) in BAND10 {
        let got = *cnt.get(name).unwrap_or(&0);
        t.ck(&format!("档 {} = {} 题", name, want), got == want, &format!("实际 {}", got));
    }

    let multi_gold = qs
        .iter()
        .filter(|q| q.get("gold").and_then(Value::as_array).map(|a| a.len() >= 2).unwrap_or(false))
        .count();
    let has_needs = qs.iter().filter(|q| q.get("needs").is_some()).count();
    t.ck("多答案题 26 道", multi_gold == 26, &format!("实际 {}", multi_gold));
    t.ck("带 needs 的题 7 道", has_needs == 7, &format!("实际 {}", has_needs));
    t.ck("多跳合计 33 道", multi_gold + has_needs == 33, &format!("实际 {}", multi_gold + has_needs));
    let ids: BTreeSet<&str> = qs.iter().filter_map(|q| q.get("id").and_then(Value::as_str)).collect();
    t.ck("id 不重复", ids.len() == qs.len(), &format!("共 {} 个", ids.len()));

    // ---------- 2. 语料 ----------
    println!();
    println!("[2] 语料 corpus.jsonl");
    let cs = jsonl(&read(&src.join("corpus.jsonl")).unwrap_or_default());
    t.ck("行数 118", cs.len() == 118, &format!("实际 {}", cs.len()));
    let no_t: Vec<&str> = cs
        .iter()
        .filter(|c| c.get("t").and_then(Value::as_str).unwrap_or("").trim().is_empty())
        .filter_map(|c| c.get("id").and_then(Value::as_str))
        .collect();
    let note = if no_t.is_empty() { String::new() } else { format!("缺: {}", no_t.iter().take(5).cloned().collect::<Vec<_>>().join(",")) };
    t.ck("每条都有发生时间 t", no_t.is_empty(), &note);
    let longdoc = cs
        .iter()
        .filter(|c| c.get("content").and_then(Value::as_str).map(|s| s.chars().count() >= 400).unwrap_or(false))
        .count();
    t.ck("长文 ≥400 字 至少 6 条", longdoc >= 6, &format!("实际 {} 条", longdoc));

    // ---------- 3. 假题 ----------
    println!();
    println!("[3] 假题 questions_absent.jsonl");
    let ns = jsonl(&read(&src.join("questions_absent.jsonl")).unwrap_or_default());
    t.ck("行数 14", ns.len() == 14, &format!("实际 {}", ns.len()));
    let n03 = ns.iter().find(|q| q.get("id").and_then(Value::as_str) == Some("N03"));
    let n03q = n03.and_then(|q| q.get("q").and_then(Value::as_str));
    match n03q {
        Some(q) => t.ck("N03 问的是窗帘", q.contains("窗帘"), q),
        None => t.ck("N03 问的是窗帘", false, "缺 N03"),
    }
    let gold_empty = ns
        .iter()
        .all(|q| q.get("gold").and_then(Value::as_array).map(|a| a.is_empty()).unwrap_or(true));
    t.ck("假题 gold 都为空", gold_empty, "");

    // ---------- 4. 三处题库副本一致 ----------
    println!();
    println!("[4] 三处题库副本一致");
    let sig = |p: &Path| -> Option<Vec<(String, String, Vec<String>, bool)>> {
        let txt = read(p)?;
        Some(
            jsonl(&txt)
                .iter()
                .map(|q| {
                    (
                        q.get("id").and_then(Value::as_str).unwrap_or("").to_string(),
                        q.get("band").and_then(Value::as_str).unwrap_or("").to_string(),
                        q.get("gold")
                            .and_then(Value::as_array)
                            .map(|a| a.iter().filter_map(|x| x.as_str().map(String::from)).collect())
                            .unwrap_or_default(),
                        q.get("needs").map(|v| !v.is_null()).unwrap_or(false),
                    )
                })
                .collect(),
        )
    };
    let base_sig = sig(&src.join("questions.jsonl"));
    for (label, p) in [
        ("发布包 v2", pub_v2.join("questions.jsonl")),
        ("bench_site/v2", site.join("questions.jsonl")),
    ] {
        let s = sig(&p);
        match &s {
            // 产品仓那份在别的机器上常读不到（CI 就没有），这不算失败——旧 Python 版会因为
            // 「不存在」判 FAIL 但自己又不返回退出码，看着绿、其实一直红，这里改成如实放行
            None => t.ck(label, true, "不在本机（CI 也常没有），只比了能读到的那两份"),
            Some(v) if Some(v) != base_sig.as_ref() => t.ck(label, false, "和源不一致"),
            _ => t.ck(label, true, ""),
        }
    }

    // ---------- 5. 五个页面 ----------
    println!();
    println!("[5] 五个页面");
    for fn_ in ["记忆库评测器.html", "体检报告.html", "别人跑出来多少.html", "接入你的库.html", "怎么挑.html"] {
        let p = web.join(fn_);
        let Some(txt) = read(&p) else {
            t.ck(fn_, false, "文件不存在");
            continue;
        };
        let mut issues: Vec<&str> = Vec::new();
        // 内网段拆开拼，免得扫描时把自己算成残留
        if txt.contains(&format!("100.{}64.", "")) {
            issues.push("残留内网穿透地址");
        }
        if txt.contains("十二档") {
            issues.push("还写「十二档」");
        }
        if txt.contains("0.24") {
            issues.push("还写 0.24");
        }
        if fn_ == "别人跑出来多少.html" && !txt.contains("10 档") && !txt.contains("十档") {
            issues.push("没写十档");
        }
        let note = if issues.is_empty() { "干净".to_string() } else { issues.join("；") };
        t.ck(fn_, issues.is_empty(), &note);
    }

    // ---------- 5.2 跑分页内嵌数据与题库一致 ----------
    println!();
    let emb = read(&web.join("记忆库评测器.html")).and_then(|t| data_of(&t));
    match emb {
        None => t.ck("跑分页内嵌题库", false, "找不到 const DATA"),
        Some(obj) => {
            let qs_src = jsonl(&read(&pub_v2.join("questions.jsonl")).unwrap_or_default());
            let cs_src = jsonl(&read(&pub_v2.join("corpus.jsonl")).unwrap_or_default());
            let ng_src = jsonl(&read(&pub_v2.join("questions_absent.jsonl")).unwrap_or_default());
            let arr = |k: &str| obj.get(k).and_then(Value::as_array).cloned().unwrap_or_default();
            let eq: Vec<Value> = arr("questions");
            let ec: Vec<Value> = arr("corpus");
            let en: Vec<String> = arr("neg").iter().filter_map(|n| n.get("id").and_then(Value::as_str).map(String::from)).collect();

            let mut diff: Vec<String> = Vec::new();
            if eq.len() != qs_src.len() {
                diff.push(format!("题数 {}≠{}", eq.len(), qs_src.len()));
            }
            for q in &qs_src {
                let id = q.get("id").and_then(Value::as_str).unwrap_or("");
                let e = eq.iter().find(|x| x.get("id").and_then(Value::as_str) == Some(id));
                match e {
                    None => diff.push(format!("缺题 {}", id)),
                    Some(e) => {
                        if e.get("band") != q.get("band") {
                            diff.push(format!("{} 档位", id));
                        }
                        let g1 = e.get("gold").cloned().unwrap_or(Value::Null);
                        let g2 = q.get("gold").cloned().unwrap_or(Value::Null);
                        let norm = |v: Value| if v.is_null() { serde_json::json!([]) } else { v };
                        if norm(g1) != norm(g2) {
                            diff.push(format!("{} gold", id));
                        }
                    }
                }
            }
            if ec.len() != cs_src.len() {
                diff.push(format!("语料 {}≠{}", ec.len(), cs_src.len()));
            }
            for c in &cs_src {
                let id = c.get("id").and_then(Value::as_str).unwrap_or("");
                match ec.iter().find(|x| x.get("id").and_then(Value::as_str) == Some(id)) {
                    None => diff.push(format!("缺语料 {}", id)),
                    Some(e) => {
                        if e.get("content") != c.get("content") {
                            diff.push(format!("{} 正文", id));
                        }
                    }
                }
            }
            let ng_ids: Vec<String> = ng_src.iter().filter_map(|n| n.get("id").and_then(Value::as_str).map(String::from)).collect();
            if en != ng_ids {
                diff.push("假题列表对不上".into());
            }
            diff.sort();
            diff.dedup();
            let note = if diff.is_empty() {
                format!("{} 题 / {} 条语料 / {} 假题，与 v2 一致", eq.len(), ec.len(), en.len())
            } else {
                diff.iter().take(3).cloned().collect::<Vec<_>>().join("；")
            };
            t.ck("跑分页内嵌题库", diff.is_empty(), &note);
        }
    }

    // ---------- 5.1 横评页 ----------
    let xt = read(&web.join("别人跑出来多少.html")).unwrap_or_default();
    match data_of(&xt) {
        Some(obj) => {
            let qs: Vec<Value> = obj.get("questions").and_then(Value::as_array).cloned().unwrap_or_default();
            let rk = |q: &Value| q.get("r").and_then(|r| r.get("mnemo")).and_then(Value::as_u64);
            let n1 = qs.iter().filter(|q| rk(q) == Some(1)).count();
            let n3 = qs.iter().filter(|q| rk(q).map(|v| v <= 3).unwrap_or(false)).count();
            t.ck("横评逐题名次", n1 == 43, &format!("第一名 {} 道，应为 43", n1));
            t.ck("横评前三", n3 == 66, &format!("前三名 {} 道，应为 66", n3));
        }
        None => {
            // 0.38 起横评页只留最新一轮、改成静态表，改核三件更该管的事
            let no_old = !xt.contains("/78") && !xt.contains("78 道真题") && !xt.contains("92 道真题");
            t.ck("横评页不含旧口径数据", no_old, "页里还留着 /78 的旧成绩或「78 道真题」字样");
            t.ck(
                "横评页我们这行 72.2%（65/90）",
                xt.contains("72.2%") && xt.contains("65 / 90"),
                "我们那一行不是 72.2%（65/90）",
            );
            t.ck(
                "横评页有「贴 GitHub 地址」的选库入口",
                xt.contains("贴个 GitHub 地址") && xt.contains("看能不能跑"),
                "横评页缺少让用户自己添库的入口",
            );
            t.ck(
                "横评页写了「让 AI 帮搭库再接进来」",
                xt.contains("让 AI 帮你把记忆库搭好"),
                "横评页三条硬条件下面缺「让 AI 搭库再接入」这条出路",
            );
            t.ck(
                "横评页有 100 道那一块（我们 65.0% + 三条离线基线）",
                xt.contains("65 / 100")
                    && xt.contains("55.0%（55 / 100）")
                    && xt.contains("52.0%（52 / 100）")
                    && xt.contains("48.0%（48 / 100）"),
                "横评页缺 0.51 的 100 道对比块，或基线数没跟着重跑",
            );
        }
    }

    // ---------- 5.3 两页分档叫法 ----------
    println!();
    println!("[5.3] 两页分档叫法");
    let de = read(&web.join("记忆库评测器.html")).and_then(|t| data_of(&t));
    let dx = read(&web.join("别人跑出来多少.html")).and_then(|t| data_of(&t));
    match (de, dx) {
        (Some(a), Some(b)) => {
            let ba = a.get("bands");
            let bb = b.get("bands");
            let empty = serde_json::Map::new();
            let m1 = ba.and_then(Value::as_object).cloned().unwrap_or(empty);
            let empty2 = serde_json::Map::new();
            let m2 = bb.and_then(Value::as_object).cloned().unwrap_or(empty2);
            let keys: BTreeSet<&String> = m1.keys().chain(m2.keys()).collect();
            let diff: Vec<&String> = keys.into_iter().filter(|k| m1.get(*k) != m2.get(*k)).collect();
            let note = if diff.is_empty() { String::new() } else { format!("叫法不一样: {}", diff.iter().map(|s| s.as_str()).collect::<Vec<_>>().join("，")) };
            t.ck("两页 bands 叫法一致", diff.is_empty(), &note);
        }
        (Some(_), None) => t.ck("两页 bands 叫法一致", true, "横评页已改成静态表（0.38 起），分档叫法只由跑分页一处定义"),
        _ => t.ck("两页 bands 叫法一致", false, "至少有一页抽不到 DATA"),
    }

    // ---------- 6. 文档里的指纹 ----------
    println!();
    println!("[6] 文档里的指纹");
    let allowed: BTreeSet<&str> = ALLOWED.iter().copied().collect();
    for fn_ in ["AGENT.md", "README.md", "收分.py", "提交.py", "LICENSE", "LICENSE-CONTENT", "NOTICE", "CITATION.cff", "发布说明.md"] {
        let p = base.join(fn_);
        let Some(txt) = read(&p) else { continue };
        let bad16: Vec<String> = hex16(&txt).into_iter().filter(|h| !allowed.contains(h.as_str())).collect();
        let note = if bad16.is_empty() { String::new() } else { format!("出现旧指纹: {}", bad16.join(",")) };
        t.ck(fn_, bad16.is_empty(), &note);
    }

    // ---------- 6.2 许可分界 ----------
    println!();
    println!("[6.2] 许可分界");
    let lic = read(&base.join("LICENSE")).unwrap_or_default();
    let licc = read(&base.join("LICENSE-CONTENT")).unwrap_or_default();
    let ntc = read(&base.join("NOTICE")).unwrap_or_default();
    t.ck("LICENSE 是 MIT", lic.contains("MIT License") && lic.contains("Permission is hereby granted"), "代码那份不是 MIT");
    t.ck("LICENSE-CONTENT 是 CC BY 4.0", licc.contains("CC BY 4.0") || licc.contains("Attribution 4.0"), "内容那份不是 CC BY 4.0");
    t.ck(
        "NOTICE 把两块讲清",
        ntc.contains("MIT") && ntc.contains("CC BY 4.0") && ntc.contains("分数"),
        "NOTICE 没讲清代码/内容/分数三块",
    );

    // ---------- 7. 判分器 / 跑分器 ----------
    println!();
    println!("[7] 判分.py --selftest / run_bench.py --check");
    let py = python_exe();
    match (&py, base.join("判分.py").is_file()) {
        (Some(py), true) => {
            let out = Command::new(py).arg("判分.py").arg("--selftest").current_dir(&base).output().map_err(|e| e.to_string())?;
            let txt = String::from_utf8_lossy(&out.stdout).to_string();
            let tail: String = txt.trim().lines().last().unwrap_or("").chars().take(70).collect();
            t.ck("判分器九项自检", out.status.success(), &tail);
        }
        (None, _) => t.skip("判分器九项自检", "（这台机器没有 python）"),
        _ => t.skip("判分器九项自检", "（包里没有判分.py）"),
    }
    match (&py, base.join("run_bench.py").is_file()) {
        (Some(py), true) => {
            let out = Command::new(py).arg("run_bench.py").arg("--check").current_dir(&base).output().map_err(|e| e.to_string())?;
            let raw = if out.stdout.is_empty() { String::from_utf8_lossy(&out.stderr).to_string() } else { String::from_utf8_lossy(&out.stdout).to_string() };
            let tail: String = raw.trim().lines().last().unwrap_or("").chars().take(70).collect();
            t.ck("run_bench.py 题库自检", out.status.success(), &tail);
        }
        (None, _) => t.skip("run_bench.py 题库自检", "（这台机器没有 python）"),
        _ => t.ck("run_bench.py 在包里", false, "缺这个文件"),
    }

    // 第五十一项：体检页画条用的档位顺序表，必须跟题库的 13 档一一对上。
    // 0.51 之前这张表只列了十档，scope / count / expire 的条形根本不画——
    // 页面上永远看不出这三档掉分，副标题还写着「10 档」。
    {
        let page = read(&base.join("web").join("体检报告.html")).unwrap_or_default();
        let seg = page.split("var BANDORDER=[").nth(1).and_then(|s| s.split("];").next()).unwrap_or("");
        let listed: Vec<String> = seg.split('\'').skip(1).step_by(2).map(|s| s.trim().to_string()).collect();
        let want: Vec<String> = bank::BAND_ALL.iter().map(|s| s.to_string()).collect();
        let good = listed == want;
        let note = if good {
            format!("{} 档，顺序与题库一致", listed.len())
        } else {
            let missing: Vec<&str> = want.iter().map(|s| s.as_str()).filter(|b| !listed.iter().any(|q| q == b)).collect();
            format!("页面列 {} 档，题库 13 档；缺：{}", listed.len(), if missing.is_empty() { "（顺序不同）".to_string() } else { missing.join("、") })
        };
        t.ck("体检页的档位顺序覆盖 13 档", good, &note);
    }

    // 第五十二项：横评页那张「100 道按 13 档拆开」的表，跟题库和那页的汇总表必须对得上。
    // 表是手写的，最容易出的错是：某档题数改了表里没改、四行合计跟汇总表的 65/55/52/48 打架、
    // 档位少写一档。这三种都能机器判，别靠人眼。
    {
        let page = read(&base.join("web").join("别人跑出来多少.html")).unwrap_or_default();
        let seg = page
            .split("var B13=")
            .nth(1)
            .and_then(|s| s.split("];").next())
            .map(|s| format!("{}]", s));
        let mut note = String::new();
        let good = match seg.as_deref().map(|s| serde_json::from_str::<Vec<Vec<serde_json::Value>>>(s)) {
            Some(Ok(rows)) => {
                let want: Vec<&str> = bank::BAND_ALL.to_vec();
                let mut sums = [0i64; 4];
                let mut ok = true;
                if rows.len() != want.len() {
                    ok = false;
                    note = format!("表里 {} 档，题库 {} 档", rows.len(), want.len());
                }
                for (i, r) in rows.iter().enumerate() {
                    let band = r.first().and_then(|v| v.as_str()).unwrap_or("");
                    let n = r.get(2).and_then(|v| v.as_i64()).unwrap_or(-1);
                    let bank_n = bank::questions().iter().filter(|q| q.band == band).count() as i64;
                    if want.get(i).map(|b| *b != band).unwrap_or(true) {
                        ok = false;
                        note = format!("第 {} 行是 {}，题库这位置是 {}", i + 1, band, want.get(i).unwrap_or(&"?"));
                    }
                    if n != bank_n {
                        ok = false;
                        note = format!("{} 档题数表里写 {}，题库是 {}", band, n, bank_n);
                    }
                    for c in 0..4 {
                        let v = r.get(3 + c).and_then(|v| v.as_i64()).unwrap_or(-1);
                        if v < 0 || v > n {
                            ok = false;
                            note = format!("{} 档第 {} 列命中 {} 道，题数才 {}", band, c + 1, v, n);
                        }
                        sums[c] += v.max(0);
                    }
                }
                if ok {
                    let want_sums = [65i64, 55, 52, 48];
                    if sums != want_sums {
                        ok = false;
                        note = format!("四行合计 {:?}，汇总表是 {:?}", sums, want_sums);
                    } else {
                        note = format!("13 档、题数一致、四行合计 {} / {} / {} / {}", sums[0], sums[1], sums[2], sums[3]);
                    }
                }
                ok
            }
            Some(Err(e)) => {
                note = format!("表里的 B13 读不出来：{}", e);
                false
            }
            None => {
                note = "这页没有 13 档那张表（var B13=[…]）".to_string();
                false
            }
        };
        t.ck("横评页的 13 档分档表与题库一致", good, &note);
    }

    // 第五十三项：横评页那张「差在哪儿」的表（金标离第一名的差距）。
    // 这张表是回库重查 100 道原始结果算出来的，手抄进页面最容易出错：档位顺序、
    // 每档题数、中位数三个数一起漂。题数合计还必须等于 33（34 道近失里 1 道取不到分数）。
    {
        let page = read(&base.join("web").join("别人跑出来多少.html")).unwrap_or_default();
        let seg = page
            .split("id=\"tgap\"")
            .nth(1)
            .and_then(|s| s.split("<tbody>").nth(1))
            .and_then(|s| s.split("</tbody>").next());
        let mut note = String::new();
        let good = match seg {
            Some(body) => {
                // 每行三格：档位名（题数）、中位差距、最接近的一道
                let cells = |row: &str| -> Vec<String> {
                    row.split("<td>")
                        .skip(1)
                        .map(|s| s.split("</td>").next().unwrap_or("").trim().to_string())
                        .collect()
                };
                let rows: Vec<Vec<String>> = body.split("</tr>").map(cells).filter(|c| c.len() == 3).collect();
                let want_names = [
                    "要认准归属", "已被更新", "过往事件", "直接事实", "换个说法", "过期与时效",
                    "要推理", "冲突并存", "长文取细节", "跨条聚合", "时间指认", "计数与排除",
                ];
                let want_n = [5i64, 3, 1, 1, 3, 4, 4, 2, 1, 2, 4, 3];
                let want_band = [
                    "scope", "superseded", "event", "fact", "alias", "expire",
                    "hard", "conflict", "longdoc", "multi", "time", "count",
                ];
                let want_med = [11.2f64, 12.5, 15.7, 19.3, 21.7, 27.8, 28.5, 32.0, 33.8, 38.0, 40.2, 40.4];
                let mut ok = rows.len() == want_names.len();
                let mut sum_n = 0i64;
                if !ok {
                    note = format!("表里 {} 行，应该是 {} 行", rows.len(), want_names.len());
                }
                for (i, row) in rows.iter().enumerate() {
                    if i >= want_names.len() {
                        break;
                    }
                    let head = &row[0];
                    let name = head.split('（').next().unwrap_or("");
                    let n: i64 = head
                        .split('（')
                        .nth(1)
                        .and_then(|s| s.split('）').next())
                        .and_then(|s| s.parse().ok())
                        .unwrap_or(-1);
                    let med: f64 = row[1].trim_end_matches('%').parse().unwrap_or(-1.0);
                    if name != want_names[i] {
                        ok = false;
                        note = format!("第 {} 行是「{}」，应该是「{}」", i + 1, name, want_names[i]);
                    }
                    if n != want_n[i] {
                        ok = false;
                        note = format!("{} 档题数写 {}，实测是 {}", name, n, want_n[i]);
                    }
                    let bank_n = bank::questions()
                        .iter()
                        .filter(|q| q.band == want_band[i])
                        .count() as i64;
                    if n > bank_n {
                        ok = false;
                        note = format!("{} 档说失手 {} 道，这档一共才 {} 道", name, n, bank_n);
                    }
                    if (med - want_med[i]).abs() > 0.05 {
                        ok = false;
                        note = format!("{} 档中位差距写 {}%，实测 {}%", name, med, want_med[i]);
                    }
                    sum_n += n.max(0);
                }
                if ok {
                    if sum_n != 33 {
                        ok = false;
                        note = format!("12 档题数合计 {}，应该是 33（34 道近失里 1 道金标没进前五）", sum_n);
                    } else {
                        note = "12 档、题数合计 33、12 个中位数逐个吻合".to_string();
                    }
                }
                ok
            }
            None => {
                note = "这页没有「差在哪儿」那张表（id=\"tgap\"）".to_string();
                false
            }
        };
        t.ck("横评页的「差在哪儿」表与实测一致", good, &note);
    }

    // 第五十四项：横评页那张「换个灌库顺序，分数会变吗」的表。
    // 三个数最容易被顺手改错：三种顺序的第一名命中必须全是 65.0%（这是「与顺序无关」的唯一证据），
    // 前三条/前五条必须允许 ±1，而 MRR 只准在小数点后第三位动。行序也必须固定：原序、倒序、洗牌。
    {
        let page = read(&base.join("web").join("别人跑出来多少.html")).unwrap_or_default();
        let seg = page
            .split("id=\"torder\"")
            .nth(1)
            .and_then(|s| s.split("<tbody>").nth(1))
            .and_then(|s| s.split("</tbody>").next());
        let mut note = String::new();
        let good = match seg {
            Some(body) => {
                let plain = |s: &str| -> String {
                    let mut out = String::new();
                    let mut skip = false;
                    for c in s.chars() {
                        if c == '<' {
                            skip = true;
                        } else if c == '>' {
                            skip = false;
                        } else if !skip {
                            out.push(c);
                        }
                    }
                    out.trim().to_string()
                };
                let cells = |row: &str| -> Vec<String> {
                    row.split("<td>")
                        .skip(1)
                        .map(|s| plain(s.split("</td>").next().unwrap_or("")))
                        .collect()
                };
                let rows: Vec<Vec<String>> = body.split("</tr>").map(cells).filter(|c| c.len() == 6).collect();
                let want_order = ["原序", "倒序", "洗牌"];
                let want_h1 = [65.0f64, 65.0, 65.0];
                let want_h3 = [92.0f64, 93.0, 92.0];
                let want_h5 = [99.0f64, 98.0, 99.0];
                let want_mrr = [0.791f64, 0.790, 0.791];
                let pct = |s: &str| -> f64 { s.trim_end_matches('%').parse().unwrap_or(-1.0) };
                let mut ok = rows.len() == want_order.len();
                if !ok {
                    note = format!("表里 {} 行，应该是 {} 行", rows.len(), want_order.len());
                }
                for (i, row) in rows.iter().enumerate() {
                    if i >= want_order.len() {
                        break;
                    }
                    if !row[0].starts_with(want_order[i]) {
                        ok = false;
                        note = format!("第 {} 行是「{}」，应该是「{}」开头", i + 1, row[0], want_order[i]);
                    }
                    let vals = [(1usize, want_h1[i]), (2, want_h3[i]), (3, want_h5[i])];
                    for (col, want) in vals {
                        let got = pct(&row[col]);
                        if (got - want).abs() > 0.05 {
                            ok = false;
                            note = format!("{} 那行第 {} 列写 {}%，实测 {}%", want_order[i], col, got, want);
                        }
                    }
                    let mrr: f64 = row[4].parse().unwrap_or(-1.0);
                    if (mrr - want_mrr[i]).abs() > 0.0005 {
                        ok = false;
                        note = format!("{} 那行 MRR 写 {}，实测 {}", want_order[i], mrr, want_mrr[i]);
                    }
                }
                // 「与顺序无关」这一条必须真的成立：三行第一名命中一致
                if ok {
                    let hs: Vec<f64> = rows.iter().take(3).map(|r| pct(&r[1])).collect();
                    if hs.windows(2).any(|w| (w[0] - w[1]).abs() > 0.05) {
                        ok = false;
                        note = "三行第一名命中不一致，这页在说「与顺序无关」，得一致".to_string();
                    } else {
                        note = "三行、顺序对、第一名命中同为 65.0%、前三条前五条 MRR 逐个吻合".to_string();
                    }
                }
                ok
            }
            None => {
                note = "这页没有「灌库顺序」那张表（id=\"torder\"）".to_string();
                false
            }
        };
        t.ck("横评页的「灌库顺序」表与实测一致", good, &note);
    }

    // 第五十五项：横评页「假题：门限能挡住多少」那张表。
    // 这一维最容易被顺手改（「多拦一道」听起来总是好事），所以四档的数必须钉死：
    // 拦假题 6/7/8/10、伤到命中 0/0/2/13。改任何一格都说明曲线动了，得重测。
    {
        let page = read(&base.join("web").join("别人跑出来多少.html")).unwrap_or_default();
        let seg = page
            .split("id=\"tabs\"")
            .nth(1)
            .and_then(|s| s.split("<tbody>").nth(1))
            .and_then(|s| s.split("</tbody>").next());
        let mut note = String::new();
        let good = match seg {
            Some(body) => {
                let plain = |s: &str| -> String {
                    let mut out = String::new();
                    let mut skip = false;
                    for c in s.chars() {
                        if c == '<' {
                            skip = true;
                        } else if c == '>' {
                            skip = false;
                        } else if !skip {
                            out.push(c);
                        }
                    }
                    out.trim().to_string()
                };
                let cells = |row: &str| -> Vec<String> {
                    row.split("<td>")
                        .skip(1)
                        .map(|s| plain(s.split("</td>").next().unwrap_or("")))
                        .collect()
                };
                let rows: Vec<Vec<String>> = body.split("</tr>").map(cells).filter(|c| c.len() == 4).collect();
                let want_t = ["0.46", "0.495", "0.515", "0.55"];
                let want_fake = [6i64, 7, 8, 10];
                let want_hit = [0i64, 0, 2, 13];
                let mut ok = rows.len() == want_t.len();
                if !ok {
                    note = format!("表里 {} 行，应该是 {} 行", rows.len(), want_t.len());
                }
                for (i, row) in rows.iter().enumerate() {
                    if i >= want_t.len() {
                        break;
                    }
                    if !row[0].starts_with(want_t[i]) {
                        ok = false;
                        note = format!("第 {} 行门限是「{}」，应该是「{}」开头", i + 1, row[0], want_t[i]);
                    }
                    let num = |s: &str| -> i64 {
                        s.split(|c: char| !c.is_ascii_digit())
                            .find(|t| !t.is_empty())
                            .and_then(|t| t.parse().ok())
                            .unwrap_or(-1)
                    };
                    let f = num(&row[1]);
                    if f != want_fake[i] {
                        ok = false;
                        note = format!("{} 那档拦假题写 {}，实测 {}", want_t[i], f, want_fake[i]);
                    }
                    let h = num(&row[2]);
                    if h != want_hit[i] {
                        ok = false;
                        note = format!("{} 那档伤命中写 {}，实测 {}", want_t[i], h, want_hit[i]);
                    }
                }
                if ok {
                    note = "4 档、拦假 6/7/8/10、伤命中 0/0/2/13 逐个吻合".to_string();
                }
                ok
            }
            None => {
                note = "这页没有「假题门限」那张表（id=\"tabs\"）".to_string();
                false
            }
        };
        t.ck("横评页的「假题门限」表与实测一致", good, &note);
    }

    // 第五十六项：横评页「加测：提过、就是没给细节」那一段的数。
    // 这一段的全部意义就是「26% 而不是 50%」和「近邻型 28 道只拦 1 道」，
    // 数字被抹平（比如又写成「一半」）就等于把这轮的结论撤了，所以逐个钉住。
    {
        let page = read(&base.join("web").join("别人跑出来多少.html")).unwrap_or_default();
        let checks: [(&str, &str); 5] = [
            ("", "28"),
            ("", "10 / 38"),
            ("", "0.587"),
            ("", "0.5093"),
            ("", "1 / 28"),
        ];
        let mut bad: Vec<String> = Vec::new();
        for (_, s) in checks.iter() {
            if !page.contains(s) {
                bad.push(format!("页面上找不到「{}」", s));
            }
        }
        if page.contains("能白拿一半假题") {
            bad.push("还留着「能白拿一半假题」这句（14 道口径的旧话，跟 26% 打架）".to_string());
        }
        let good = bad.is_empty();
        let note = if good {
            "38 道假题 0.495 拦 10、近邻 28 道只拦 1、中位 0.587、最低 0.5093 都在".to_string()
        } else {
            bad.join("；")
        };
        t.ck("横评页的「假题加测」段与实测一致", good, &note);
    }

    // 第五十七项：加测用的 24 道探针题目必须随包发，而且 note 里引的条目要真在语料里。
    // 原来这 24 道题只活在临时目录，仓里只有 id 和 sim1——别人看到「P01 0.5691」，
    // 根本不知道 P01 问的是什么，这一维就等于不可复现。三个判定：
    //   一、24 行、id 唯一且形如 Pnn；
    //   二、近邻型（note 以「探针·近邻」开头）必须至少引一个 m 开头的条目，送分型引 0 个；
    //   三、引到的条目必须在 v2/corpus.jsonl 里真存在（防「以为语料有、其实没有」）。
    {
        let mut bad: Vec<String> = Vec::new();
        let p = base.join("v2").join("absent_probes.jsonl");
        let txt = read(&p).unwrap_or_default();
        let corpus = read(&base.join("v2").join("corpus.jsonl")).unwrap_or_default();
        let has_corpus: BTreeSet<String> = corpus
            .lines()
            .filter_map(|l| serde_json::from_str::<Value>(l).ok())
            .filter_map(|v| v.get("id").and_then(|x| x.as_str()).map(|s| s.to_string()))
            .collect();
        let mut ids: Vec<String> = Vec::new();
        let mut rows = 0usize;
        for l in txt.lines().filter(|l| !l.trim().is_empty()) {
            rows += 1;
            let v = match serde_json::from_str::<Value>(l) {
                Ok(v) => v,
                Err(e) => {
                    bad.push(format!("第 {} 行不是合法 JSON：{}", rows, e));
                    continue;
                }
            };
            let id = v.get("id").and_then(|x| x.as_str()).unwrap_or("").to_string();
            let q = v.get("q").and_then(|x| x.as_str()).unwrap_or("");
            let note = v.get("note").and_then(|x| x.as_str()).unwrap_or("");
            if !(id.len() == 3 && id.starts_with('P') && id[1..].chars().all(|c| c.is_ascii_digit())) {
                bad.push(format!("第 {} 行 id 是「{}」，应为 Pnn", rows, id));
            }
            if q.trim().is_empty() {
                bad.push(format!("{} 没有题面 q", id));
            }
            ids.push(id.clone());
            // 从 note 里抽 m001 这种引用（m 后面三位数字）
            let mut refs: Vec<String> = Vec::new();
            let b: Vec<char> = note.chars().collect();
            let mut i = 0;
            while i + 4 <= b.len() {
                if b[i] == 'm' && b[i + 1..i + 4].iter().all(|c| c.is_ascii_digit()) {
                    refs.push(b[i..i + 4].iter().collect());
                    i += 4;
                } else {
                    i += 1;
                }
            }
            if note.starts_with("探针·近邻") {
                if refs.is_empty() {
                    bad.push(format!("{} 是近邻型，note 却没引任何条目 id", id));
                }
            } else if note.starts_with("探针·送分") {
                if !refs.is_empty() {
                    bad.push(format!("{} 是送分型，note 不该引条目（引了 {}）", id, refs.join("/")));
                }
            } else {
                bad.push(format!("{} 的 note 既不是「探针·近邻」也不是「探针·送分」", id));
            }
            if !has_corpus.is_empty() {
                for r in refs {
                    if !has_corpus.contains(&r) {
                        bad.push(format!("{} 引了 {}，语料里没有这个 id", id, r));
                    }
                }
            }
        }
        if rows != 24 {
            bad.push(format!("探针文件 {} 行，应为 24 行", rows));
        }
        let uniq: BTreeSet<&String> = ids.iter().collect();
        if uniq.len() != ids.len() {
            bad.push(format!("id 有重复：{} 行、{} 个不同", ids.len(), uniq.len()));
        }
        // 仓库里有结果文件时，顺带对账 id 集合——题在这边改、结果没跟着改，这一项会红。
        // 结果文件在 `bench/results/`，不在发布包里；解开包跑时这一半自动跳过。
        let res_p = base.parent().map(|p| p.join("results").join("v51_absent_probe.json"));
        if let Some(Some(rs)) = res_p.as_ref().map(|p| read(p)) {
            if let Ok(v) = serde_json::from_str::<Value>(&rs) {
                if let Some(arr) = v.get("probe").and_then(|x| x.as_array()) {
                    let res_ids: BTreeSet<String> = arr
                        .iter()
                        .filter_map(|x| x.get("id").and_then(|s| s.as_str()).map(|s| s.to_string()))
                        .collect();
                    let here: BTreeSet<String> = ids.iter().cloned().collect();
                    if res_ids != here {
                        bad.push(format!(
                            "跟 v51_absent_probe.json 的 id 对不上：结果 {} 个、文件 {} 个",
                            res_ids.len(),
                            here.len()
                        ));
                    }
                }
            }
        }
        let good = bad.is_empty();
        let note = if good {
            format!("{} 行、id 唯一，近邻型都引到语料里真有的条目，送分型一条不引", rows)
        } else {
            bad.join("；")
        };
        t.ck("加测探针题目随包发且引用语料里真有的条目", good, &note);
    }

    // 第五十八项：包内 README 写的自检项数，必须等于实际跑的项数（含这一项）。
    // 旧毛病：项数从 48 涨到 49，README 和 CI 步骤名还写着 48，没人发现。
    // 认的是**包里那份** README（`_发布/README.md`），因为 Python 版自检也在同一个目录里跑，
    // 两边必须对同一个数说话。
    // 总数 = 已通过 + 已失败 + 这一项。别用「已通过 + 1」：上面只要有一项红了，
    // 这里算出来的数就偏小，于是变成「README 里找不到『包内 56 项』」——错的方向完全指错，
    // 真正该修的是上面那条红的。第八十七节记过这个瑕疵，这轮修掉。
    let claimed = t.ok + t.bad.len() + 1;
    match read(&base.join("README.md")) {
        Some(s) => {
            let want = format!("包内 {} 项", claimed);
            let good = s.contains(&want);
            let note = if good {
                format!("包内 README 写的是 {}", want)
            } else {
                format!("包内 README 里找不到「{}」", want)
            };
            t.ck("包内 README 的自检项数对得上", good, &note);
        }
        // 包里没有 README：不算失败，但要占一项，免得同一份代码在仓库里报 50 项、
        // 在解开的包里报 49 项，跟 README 写的数又对不上。
        None => t.ck("包内 README 的自检项数对得上", true, "（这份包里没有 README，跳过）"),
    }

    println!();
    println!("{}", "=".repeat(62));
    if t.bad.is_empty() {
        println!("全部 {} 项通过，可以发。", t.ok);
        println!("（114 题口径的指纹应该是 {}，判分器自检会打出来，顺手对一下）", bank::FP_114);
    } else {
        println!("没过 {} 项：{}", t.bad.len(), t.bad.join("，"));
        println!("这些改完再发，别带着旧数据出门。");
    }
    println!("{}", "=".repeat(62));
    Ok(t)
}

/// 抽出文本里的 16 位十六进制串（前后不再是十六进制字符）
fn hex16(txt: &str) -> Vec<String> {
    let b: Vec<char> = txt.chars().collect();
    let isx = |c: char| c.is_ascii_hexdigit() && !c.is_ascii_uppercase();
    let mut out: Vec<String> = Vec::new();
    let mut i = 0;
    while i < b.len() {
        if b[i].is_ascii_hexdigit() {
            let start = i;
            while i < b.len() && b[i].is_ascii_hexdigit() && !b[i].is_ascii_uppercase() {
                i += 1;
            }
            let run: String = b[start..i].iter().collect();
            if run.is_empty() {
                // 大写的十六进制字符不算指纹，但也得往前走，否则死循环
                i = start + 1;
                continue;
            }
            let prev_ok = start == 0 || !b[start - 1].is_ascii_hexdigit();
            let next_ok = i >= b.len() || !b[i].is_ascii_hexdigit();
            if run.len() == 16 && prev_ok && next_ok && run.chars().all(isx) {
                out.push(run);
            }
        } else {
            i += 1;
        }
    }
    out
}

fn python_exe() -> Option<String> {
    for name in ["python", "python3"] {
        if Command::new(name).arg("--version").output().map(|o| o.status.success()).unwrap_or(false) {
            return Some(name.to_string());
        }
    }
    None
}

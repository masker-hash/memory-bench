//! 数字核对：文档里写的数字，和实测结果是不是一回事。
//!
//! 查六类：
//! 1. 指纹——文档与页面里出现的 16 位十六进制串必须在册（现役 + 历史）；
//! 2. 成绩——README 成绩块里的 @1/@3/@5/中位延迟必须与 `tools/基准数字.json` 对得上；
//! 3. 文本卫生——控制字符、LICENSE-CONTENT 的题库版本行、包版本三处一致；
//! 4. 旧口径残留——提旧数可以，但同段必须交代"那是旧的"；
//! 5. 单测条数——README / 交接 / 台账 / 工作流里写的「cargo test N 项」必须是同一个 N；
//! 6. 单测条数（源码实有）——`#[test]` 的条数必须等于那个 N。第五类只保证「四处写的一样」，
//!    四处一起漂（加了测试没人改文档）它看不出来；这一类才盯住「真跑出来是几条」。
//!
//! 为什么要有它：这套题出过两次"文档里的数和实测不一致"，都是靠人眼发现的。

use std::fs;
use std::path::{Path, PathBuf};

use serde_json::Value;

use crate::{bank, score};

pub const ALLOWED_FP: [&str; 31] = [
    // 0.52 现役
    "060076cc38923a76",
    "0320ce1e5755fe4f",
    "e6df1d3377f65240",
    "0d614e81b42dc83f",
    "c3c68305a8ee60b2",
    "43b0e532e0c1f3e7",
    // 0.51 及更早（CHANGELOG 是历史，得留档）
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
    "4a99dcde35991b42",
    "1a1074834a8b87e2",
    "6d0223bcbb976c93",
    "1e396f9ed8b4aa7c",
    "3013026d453ff212",
    "1480203349817748",
    "638611d6",
    "06577d22d916335a",
    "9283479580288d26",
    "188e519c1c2f2a31",
    "a51331be105089a6",
    "80a16ddce7aa4b3a",
    "0000000000000000",
];

fn read(p: &Path) -> String {
    fs::read_to_string(p).unwrap_or_default()
}

/// 现役的五把（114 / 100 / 题面 / 语料 / 写入顺序）。92、106、62 那三把是老口径，算历史。
const CURRENT_SET: [&str; 5] = [
    bank::FP_114,
    bank::FP_100,
    bank::CONTENT_FP,
    bank::FP_CORPUS,
    bank::FP_SEQ,
];

/// 「这是历史指纹」的交代词。历史指纹可以写，但同一行或上一行必须有个交代。
const FP_HINT: [&str; 8] = ["备查", "老口径", "历史", "以前", "旧", "当年", "早先", "已撤"];

/// 把历史指纹当现役写的地方。`hex16` 只认 16 位，写入顺序那把 8 位的不在此列。
/// 为什么要它：0.50 那版把 104 题的存档指纹写进了 LICENSE-CONTENT 的署名区，
/// 「在册」这一层看不出来（它确实在册，只是不该出现在那儿），一路躺到 0.53 才被人眼撞见。
fn stale_fp_lines(text: &str, build: &str) -> Vec<(usize, String)> {
    let lines: Vec<&str> = text.lines().collect();
    let mut out = Vec::new();
    for (no, line) in lines.iter().enumerate() {
        for v in hex16(line) {
            if v == "0000000000000000" || !ALLOWED_FP.contains(&v.as_str()) {
                continue;
            }
            if CURRENT_SET.contains(&v.as_str()) {
                continue;
            }
            let prev = if no > 0 { lines[no - 1] } else { "" };
            if FP_HINT.iter().any(|h| line.contains(h) || prev.contains(h)) {
                continue;
            }
            // 行里点了别的版本号（0.4x / 0.5x，且不是当前版本），等于自己交代了「这是那一版的事」
            if has_old_ver(line, build) || has_old_ver(prev, build) {
                continue;
            }
            out.push((no + 1, v));
        }
    }
    out
}

/// 行里有没有写着一个「不是当前版本」的 0.4x / 0.5x。
fn has_old_ver(line: &str, build: &str) -> bool {
    let cs: Vec<char> = line.chars().collect();
    if cs.len() < 4 {
        return false;
    }
    for i in 0..cs.len() - 3 {
        if cs[i].is_ascii_digit()
            && cs[i + 1] == '.'
            && cs[i + 2].is_ascii_digit()
            && cs[i + 3].is_ascii_digit()
            && (i == 0 || !cs[i - 1].is_ascii_digit())
        {
            let v: String = cs[i..i + 4].iter().collect();
            if v != build && (v.starts_with("0.4") || v.starts_with("0.5")) {
                return true;
            }
        }
    }
    false
}

/// LICENSE-CONTENT 署名区那三行必须写现役三把（114 / 100 / 题面），一行都不许漏。
fn current_fp_bad(text: &str) -> Vec<String> {
    let mut bad = Vec::new();
    if text.trim().is_empty() {
        bad.push("LICENSE-CONTENT 读不到，现役三把没处核".into());
        return bad;
    }
    let want: [(&str, &str); 3] = [
        ("114 题全集", bank::FP_114),
        ("100 题真题", bank::FP_100),
        ("题面", bank::CONTENT_FP),
    ];
    for (label, fp) in want {
        let line = text
            .lines()
            .find(|l| l.contains(label) && !hex16(l).is_empty());
        match line {
            None => bad.push(format!(
                "LICENSE-CONTENT 里找不到「{}」那一行指纹（现役 {}）",
                label, fp
            )),
            Some(l) => {
                let hs = hex16(l);
                if !hs.iter().any(|h| h == fp) {
                    bad.push(format!(
                        "LICENSE-CONTENT 的「{}」写的是 {}，现役是 {}",
                        label,
                        hs.join("/"),
                        fp
                    ));
                }
            }
        }
    }
    bad
}

/// 页脚与清单页 stat 行里的版本字样。只查这两处：正文提到历史版本是正常的（「0.50 那轮 90 道」）。
/// 为什么要它：页脚那句「题库 0.4x」不在 `emit-web` 的校验范围里，一直只能手改——
/// 0.53 打包时横评页页脚就还挂着「题库 0.45」，`pages`、`selfcheck` 全绿也照旧。
fn page_version_bad(file: &str, text: &str, build: &str) -> Vec<String> {
    let mut bad = Vec::new();
    for (no, line) in text.lines().enumerate() {
        let footer = line.contains("全部在本机运行");
        let stat = line.contains("class=\"stat\"");
        if !footer && !stat {
            continue;
        }
        let mut toks: Vec<String> = Vec::new();
        if let Some(v) = ver_after(line, "题库") {
            toks.push(v);
        }
        let cs: Vec<char> = line.chars().collect();
        if cs.len() > 1 {
            for i in 1..cs.len() - 1 {
                if cs[i] == 'v' && cs[i + 1].is_ascii_digit() && !cs[i - 1].is_ascii_alphanumeric() {
                    let tail: String = cs[i..].iter().collect();
                    if let Some(v) = ver_after(&tail, "v") {
                        toks.push(v);
                    }
                }
            }
        }
        for t in toks {
            if t != build {
                bad.push(format!(
                    "{} 第 {} 行版本字样 {}，BUILD 是 {}",
                    file,
                    no + 1,
                    t,
                    build
                ));
            }
        }
    }
    bad
}

/// 「题库 0.5x」「v0.5x」里那个版本号：锚点词后面第一位数字起，读到「.」再读到不止一位数字。
fn ver_after(line: &str, anchor: &str) -> Option<String> {
    let i = line.find(anchor)?;
    let rest: Vec<char> = line[i + anchor.len()..].chars().collect();
    let mut j = 0;
    while j < rest.len() && (rest[j] == ' ' || rest[j] == '　') {
        j += 1;
    }
    let s = j;
    while j < rest.len() && rest[j].is_ascii_digit() {
        j += 1;
    }
    if j == s || j >= rest.len() || rest[j] != '.' {
        return None;
    }
    j += 1;
    let d = j;
    while j < rest.len() && rest[j].is_ascii_digit() {
        j += 1;
    }
    if j == d {
        return None;
    }
    Some(rest[s..j].iter().collect())
}

fn hex16(text: &str) -> Vec<String> {
    let b: Vec<char> = text.chars().collect();
    let mut out = Vec::new();
    let mut i = 0;
    while i < b.len() {
        if b[i].is_ascii_hexdigit() {
            let s = i;
            while i < b.len() && b[i].is_ascii_hexdigit() {
                i += 1;
            }
            if i - s == 16 {
                out.push(b[s..i].iter().collect::<String>().to_lowercase());
            }
        } else {
            i += 1;
        }
    }
    out
}

fn docs_of(pub_dir: &Path) -> Vec<PathBuf> {
    let mut v = Vec::new();
    for e in fs::read_dir(pub_dir).into_iter().flatten().flatten() {
        let p = e.path();
        if p.extension().map(|x| x == "md").unwrap_or(false) {
            v.push(p);
        }
    }
    for e in fs::read_dir(pub_dir.join("web")).into_iter().flatten().flatten() {
        let p = e.path();
        if p.extension().map(|x| x == "html").unwrap_or(false) {
            v.push(p);
        }
    }
    v.sort();
    v
}

fn name(p: &Path) -> String {
    p.file_name().unwrap_or_default().to_string_lossy().to_string()
}

pub struct Report {
    pub ok: Vec<String>,
    pub bad: Vec<String>,
}

/// 取一行里 label 之后第一个 `数字%`
fn grab_pct(line: &str, label: &str) -> Option<f64> {
    let i = line.find(label)?;
    let rest = &line[i + label.len()..];
    let bytes: Vec<char> = rest.chars().collect();
    let mut j = 0;
    while j + 1 < bytes.len() {
        if bytes[j].is_ascii_digit() {
            let s = j;
            let mut k = j;
            let mut dot = false;
            while k < bytes.len() && (bytes[k].is_ascii_digit() || (bytes[k] == '.' && !dot)) {
                if bytes[k] == '.' {
                    dot = true;
                }
                k += 1;
            }
            if dot && k < bytes.len() && bytes[k] == '%' {
                return bytes[s..k].iter().collect::<String>().parse::<f64>().ok();
            }
            j = k.max(j + 1);
        } else {
            j += 1;
        }
    }
    None
}

/// 取 label 后面 `| **<数字> 毫秒`
fn grab_ms(line: &str, label: &str) -> Option<f64> {
    let i = line.find(label)?;
    let rest = &line[i + label.len()..];
    let bytes: Vec<char> = rest.chars().collect();
    let mut j = 0;
    while j + 1 < bytes.len() {
        if bytes[j].is_ascii_digit() {
            let s = j;
            let mut k = j;
            let mut dot = false;
            while k < bytes.len() && (bytes[k].is_ascii_digit() || (bytes[k] == '.' && !dot)) {
                if bytes[k] == '.' {
                    dot = true;
                }
                k += 1;
            }
            let tail: String = bytes[k..bytes.len().min(k + 6)].iter().collect();
            if dot && tail.contains("毫秒") {
                return bytes[s..k].iter().collect::<String>().parse::<f64>().ok();
            }
            j = k.max(j + 1);
        } else {
            j += 1;
        }
    }
    None
}

pub fn run(results: Option<&str>) -> Result<Report, String> {
    let root = crate::pack::find_root()?;
    run_at(&root, results)
}

/// 真正的核对，仓根由调用方给：命令行传 `find_root()`，测试传一份造好的临时仓。
/// 返回的 `bad` 逐条点出「哪份文档的哪个数不对」，测试靠它断言红在对的那一项。
pub fn run_at(root: &Path, results: Option<&str>) -> Result<Report, String> {
    let pub_dir = root.join("bench").join("_发布");
    let mut rep = Report { ok: Vec::new(), bad: Vec::new() };

    println!();
    println!("一、指纹");
    let docs = docs_of(&pub_dir);
    let mut targets = docs.clone();
    targets.push(pub_dir.join("LICENSE-CONTENT"));
    let mut unknown: Vec<String> = Vec::new();
    let mut stale_fp: Vec<String> = Vec::new();
    for p in &targets {
        if !p.is_file() {
            continue;
        }
        let t = read(p);
        for v in hex16(&t) {
            if !ALLOWED_FP.contains(&v.as_str()) && v != "0000000000000000" {
                unknown.push(format!("{} 里有个不在册的指纹 {}", name(p), v));
            }
        }
        for (no, v) in stale_fp_lines(&t, bank::BUILD) {
            // CHANGELOG 的整篇就是版本史，每行都写着那版自己的指纹，不该拿现役尺子量
            if name(p) == "CHANGELOG.md" {
                continue;
            }
            stale_fp.push(format!(
                "{} 第 {} 行把历史指纹 {} 当现役写，同一行和上一行都没交代（现役：{} / {} / {}）",
                name(p),
                no,
                v,
                bank::FP_114,
                bank::FP_100,
                bank::CONTENT_FP
            ));
        }
    }
    let cur_bad = current_fp_bad(&read(&pub_dir.join("LICENSE-CONTENT")));
    if !unknown.is_empty() || !stale_fp.is_empty() || !cur_bad.is_empty() {
        for u in unknown.iter().chain(stale_fp.iter()).chain(cur_bad.iter()) {
            rep.bad.push(u.clone());
        }
        println!(
            "  [差] 指纹：{} 处不在册、{} 处把旧指纹当现役、{} 处 LICENSE 现役三把不对",
            unknown.len(),
            stale_fp.len(),
            cur_bad.len()
        );
    } else {
        println!(
            "  [OK]   指纹：{} 份文档全在册，历史指纹都交代了是旧的，LICENSE-CONTENT 现役三把对得上",
            targets.len()
        );
        rep.ok.push("指纹".into());
    }

    println!();
    println!("二、成绩");
    check_scores(&root, &pub_dir, results, &mut rep);

    println!();
    println!("三、文本卫生（控制字符 / LICENSE 版本行 / 包版本）");
    check_hygiene(&root, &pub_dir, &mut rep);

    println!();
    println!("四、旧口径残留");
    check_stale(&pub_dir, &mut rep);

    println!();
    println!("五、单测条数（README / 交接 / 台账 / 工作流 与 claims 的 C-010 对得上）");
    check_tests(root, &mut rep);

    println!();
    println!("六、单测条数（源码里 #[test] 的条数，与 C-010 对得上）");
    if let Some(truth) = claims_tests(root) {
        check_test_source(root, truth, &mut rep);
    }

    println!();
    println!("结果：{} 类通过，{} 处要处理", rep.ok.len(), rep.bad.len());
    if !rep.bad.is_empty() {
        println!("要处理的：");
        for b in &rep.bad {
            println!("  · {}", b);
        }
    }
    println!();
    Ok(rep)
}

/// 源码里 `#[test]` 的条数。用静态数而不是去跑 `cargo test --list`：这条检查本身
/// 会在 `cargo test` 里被调用，再套一层 cargo 会抢同一把 target 锁。
fn test_attrs(root: &Path) -> Option<usize> {
    let base = root.join("rust").join("mbench");
    if !base.join("src").is_dir() {
        return None;
    }
    let mut n = 0usize;
    for dir in [base.join("src"), base.join("tests")] {
        let Ok(rd) = fs::read_dir(&dir) else { continue };
        for e in rd.flatten() {
            let p = e.path();
            if p.extension().map(|x| x != "rs").unwrap_or(true) {
                continue;
            }
            for line in read(&p).lines() {
                if line.trim().starts_with("#[test]") {
                    n += 1;
                }
            }
        }
    }
    Some(n)
}

fn check_test_source(root: &Path, truth: u64, rep: &mut Report) {
    match test_attrs(root) {
        None => println!("  [--]   源码实有条数：假仓里没有 rust/mbench/src，跳过"),
        Some(n) if n as u64 == truth => {
            println!("  [OK]   源码实有条数：{} 条 #[test]，与 C-010 的 {} 项一致", n, truth);
            rep.ok.push("单测条数（源码）".into());
        }
        Some(n) => {
            println!("  [差] 源码实有条数：{} 条 #[test]，C-010 写 {} 项", n, truth);
            rep.bad.push(format!(
                "源码里 {} 条 #[test]，C-010 写 {} 项：加了测试没改 claims，或 claims 改早了",
                n, truth
            ));
        }
    }
}

fn check_scores(root: &Path, pub_dir: &Path, results: Option<&str>, rep: &mut Report) {
    let base_p = root.join("tools").join("基准数字.json");
    let mut real: (f64, f64, f64) = (0.0, 0.0, 0.0);
    let mut p50: Option<f64> = None;
    let mut src = String::new();
    if let Ok(t) = fs::read_to_string(&base_p) {
        if let Ok(v) = serde_json::from_str::<Value>(&t) {
            if v.get("basis").and_then(Value::as_str) == Some("median6") {
                let g = |k: &str| v.get(k).and_then(Value::as_f64).unwrap_or(0.0);
                real = (g("at1"), g("at3"), g("at5"));
                p50 = v.get("p50_ms").and_then(Value::as_f64);
                src = "六次中位（基准数字.json）".into();
            }
            if src.is_empty() {
                let g = |k: &str| v.get(k).and_then(Value::as_f64).unwrap_or(0.0);
                real = (g("at1"), g("at3"), g("at5"));
                p50 = v.get("p50_ms").and_then(Value::as_f64);
                src = format!(
                    "仓库基准数字（{}，{}）",
                    v.get("bench").and_then(Value::as_str).unwrap_or("?"),
                    v.get("date").and_then(Value::as_str).unwrap_or("?")
                );
            }
        }
    }
    // 真跑结果：仓库里留了 0.52 那轮 100 题的原始结果。拿它当场复算一遍——
    // 文档里的 70.0/94.0/99.0 得是从真结果里出来的，不是人手抄进去的。
    // v51_100.json 留着当历史：0.52 指纹全变、四条 gold 改过，拿旧结果复算只会得 69，别再指它。
    let rpath = match results {
        Some(p) => Some(PathBuf::from(p)),
        None => Some(root.join("bench").join("results").join("v52_100.json")),
    };
    match rpath {
        Some(p) if p.is_file() => {
            let txt = fs::read_to_string(&p).unwrap_or_default();
            match score::load_answers(&txt)
                .and_then(|a| score::grade(&bank::questions(), &bank::absents(), &a, 100))
            {
                Ok(r) => {
                    let g = |k: &str| r.get(k).and_then(Value::as_f64).unwrap_or(0.0);
                    let (a1, a3, a5) = (g("at1"), g("at3"), g("at5"));
                    let off = (a1 - real.0).abs() > 0.05
                        || (a3 - real.1).abs() > 0.05
                        || (a5 - real.2).abs() > 0.05;
                    let name = p.file_name().unwrap_or_default().to_string_lossy().to_string();
                    if off {
                        rep.bad.push(format!(
                            "真跑结果复算 {:.1}/{:.1}/{:.1}，文档写 {:.1}/{:.1}/{:.1}",
                            a1, a3, a5, real.0, real.1, real.2
                        ));
                        println!("  [差] 真跑结果复算与文档不一致（{}）", name);
                    } else {
                        println!("  [对] 真跑结果复算 {:.1}/{:.1}/{:.1}，与文档一致（{}）", a1, a3, a5, name);
                    }
                }
                Err(e) => {
                    rep.bad.push(format!("真跑结果读不了：{}", e));
                    println!("  [差] 真跑结果读不了：{}", e);
                }
            }
        }
        _ => println!("  [跳过] 没有真跑结果文件（chain 里没给 --results，仓库里也没有 v52_100.json）"),
    }

    let txt = read(&pub_dir.join("README.md"));
    let line_of = |label: &str| -> Option<String> {
        txt.lines().find(|l| l.contains(label)).map(|l| l.to_string())
    };
    let said1 = line_of("第一名命中（@1）").and_then(|l| grab_pct(&l, "第一名命中（@1）"));
    let said3 = line_of("前三条（@3）").and_then(|l| grab_pct(&l, "前三条（@3）"));
    let said5 = line_of("前五条（@5）").and_then(|l| grab_pct(&l, "前五条（@5）"));
    let mut drift: Vec<String> = Vec::new();
    for (k, said, realv) in [
        ("@1", said1, real.0),
        ("@3", said3, real.1),
        ("@5", said5, real.2),
    ] {
        match said {
            None => drift.push(format!("{} 在 README 里没找到", k)),
            Some(v) if (v - realv).abs() > 0.05 => {
                drift.push(format!("{} 写 {}%，实测 {:.1}%", k, v, realv))
            }
            _ => {}
        }
    }
    if let Some(p50) = p50 {
        match line_of("单题检索中位数").and_then(|l| grab_ms(&l, "单题检索中位数")) {
            None => drift.push("README 里没找到中位延迟那一格".into()),
            Some(v) if (v - p50).abs() > 1.5 => drift.push(format!(
                "中位延迟写 {:.1} 毫秒，这次实测 {:.1}，差超过 1.5 毫秒",
                v, p50
            )),
            _ => {}
        }
    }
    if !drift.is_empty() {
        for d in &drift {
            rep.bad.push(format!("README 成绩块漂移：{}", d));
        }
        println!("  [差] 成绩：{} 处对不上", drift.len());
    } else {
        let tail = match p50 {
            Some(p) => format!("，中位 {:.1} 毫秒", p),
            None => String::new(),
        };
        println!(
            "  [OK]   成绩：@1 {:.1}% / @3 {:.1}% / @5 {:.1}%{} 与{}一致",
            real.0, real.1, real.2, tail, src
        );
        rep.ok.push("成绩".into());
    }
}

fn check_hygiene(root: &Path, pub_dir: &Path, rep: &mut Report) {
    let mut ctl: Vec<String> = Vec::new();
    let mut targets: Vec<PathBuf> = docs_of(pub_dir);
    for extra in [
        pub_dir.join("LICENSE"),
        pub_dir.join("判分.py"),
        pub_dir.join("run_bench.py"),
        pub_dir.join("发布自检.py"),
        root.join("交接.md"),
    ] {
        targets.push(extra);
    }
    for e in fs::read_dir(root.join("tools")).into_iter().flatten().flatten() {
        let p = e.path();
        if p.extension().map(|x| x == "md").unwrap_or(false) {
            targets.push(p);
        }
    }
    for p in &targets {
        if !p.is_file() {
            continue;
        }
        let t = read(p);
        for (i, ch) in t.chars().enumerate() {
            if (ch as u32) < 32 && ch != '\n' && ch != '\r' && ch != '\t' {
                ctl.push(format!("{} 第 {} 个字符是控制字符 {:?}", name(p), i, ch));
            }
        }
    }
    if !ctl.is_empty() {
        println!("  [差] 控制字符：{} 处（{}）", ctl.len(), ctl[0]);
        for c in ctl.iter().take(5) {
            rep.bad.push(c.clone());
        }
    } else {
        println!("  [OK]   控制字符：文本里没有不可见的控制字符");
        rep.ok.push("控制字符".into());
    }

    let mut pkg: Option<String> = None;
    let mut zips: Vec<PathBuf> = Vec::new();
    if let Ok(rd) = fs::read_dir(root.join("发布")) {
        for e in rd.flatten() {
            let p = e.path();
            if p.extension().map(|x| x == "zip").unwrap_or(false) {
                zips.push(p);
            }
        }
    }
    zips.sort();
    if let Some(last) = zips.last() {
        let n = name(last);
        if let Some(i) = n.rfind('-') {
            let v = n[i + 1..].trim_end_matches(".zip");
            if v.split('.').count() == 2 {
                pkg = Some(v.to_string());
            }
        }
    }

    let lic = read(&pub_dir.join("LICENSE-CONTENT"));
    let qver = lic
        .lines()
        .find_map(|l| {
            let i = l.find("题库版本")?;
            let rest: String = l[i..].chars().filter(|c| c.is_ascii_digit() || *c == '.').collect();
            if rest.len() >= 4 {
                Some(rest[..4].to_string())
            } else {
                None
            }
        });
    if qver.is_none() {
        rep.bad.push("LICENSE-CONTENT 里没有「题库版本 0.xx」这一行".into());
    }
    let mut ver_bad: Vec<String> = Vec::new();
    for l in lic.lines() {
        if let Some(i) = l.find("评测题") {
            let seg: String = l[i..].chars().take(12).collect();
            let num: String = seg.chars().filter(|c| c.is_ascii_digit() || *c == '.').collect();
            if num.len() >= 4 {
                let v = &num[..4];
                if qver.as_deref() != Some(v) {
                    ver_bad.push(format!("评测题库 {}", v));
                }
            }
        }
    }
    if !ver_bad.is_empty() {
        rep.bad.push(format!("LICENSE 版本行里有对不上的版本：{:?}", ver_bad));
    }
    if let Some(pkg) = &pkg {
        let readme_head = read(&pub_dir.join("README.md")).lines().next().unwrap_or("").to_string();
        let shift = read(&pub_dir.join("发布说明.md"));
        if !readme_head.contains(pkg.as_str()) {
            rep.bad.push(format!("README.md 里没写包版本 {}", pkg));
        }
        if !shift.contains(pkg.as_str()) {
            rep.bad.push(format!("发布说明.md 里没写包版本 {}", pkg));
        }
        if !lic.contains(pkg.as_str()) {
            rep.bad.push(format!("LICENSE-CONTENT 里没写包版本 {}", pkg));
        }
    }
    // 页脚 / 清单页 stat 的版本字样必须跟着 BUILD 走
    let mut pv_bad: Vec<String> = Vec::new();
    if let Ok(rd) = fs::read_dir(pub_dir.join("web")) {
        for e in rd.flatten() {
            let p = e.path();
            if p.extension().map(|x| x == "html").unwrap_or(false) {
                pv_bad.extend(page_version_bad(&name(&p), &read(&p), bank::BUILD));
            }
        }
    }
    for b in pv_bad.iter().take(4) {
        rep.bad.push(b.clone());
    }
    if !rep
        .bad
        .iter()
        .any(|b| b.contains("LICENSE") || b.contains("包版本") || b.contains("版本字样"))
    {
        println!(
            "  [OK]   版本行：LICENSE-CONTENT 写题库 {}{}，页脚与清单页版本字样跟着 BUILD {}",
            qver.unwrap_or_else(|| "?".into()),
            match &pkg {
                Some(p) => format!("，包 {} 三处一致", p),
                None => String::new(),
            },
            bank::BUILD
        );
        rep.ok.push("版本行".into());
    }
}

/// 旧口径的"信号词"：同一段里出现这些，就算交代过
const OLD_HINT: [&str; 13] = [
    "旧",
    "历史",
    "那时",
    "早先",
    "当年",
    "老尺",
    "另一版",
    "原写",
    "改成",
    "0.25",
    "0.23",
    "复测修正",
    "老口径",
];

fn stale_hits(line: &str) -> Vec<String> {
    let mut out = Vec::new();
    for pat in ["78", "92"] {
        for unit in ["道", "题"] {
            // "78 道" / "78 题"（允许中间有空格）
            let mut from = 0;
            while let Some(i) = line[from..].find(pat) {
                let s = from + i;
                let after: String = line[s + pat.len()..].chars().take(4).collect();
                let before_ok = line[..s]
                    .chars()
                    .next_back()
                    .map(|c| !c.is_ascii_digit())
                    .unwrap_or(true);
                if before_ok && after.trim_start().starts_with(unit) {
                    out.push(format!("{}{}", pat, unit));
                }
                from = s + pat.len();
            }
        }
    }
    for pct in ["64.6%", "64.1%", "55.1%"] {
        if line.contains(pct) {
            out.push(pct.to_string());
        }
    }
    out
}

fn check_stale(pub_dir: &Path, rep: &mut Report) {
    let mut targets: Vec<PathBuf> = Vec::new();
    for n in ["README.md", "README.en.md", "发布说明.md", "AGENT.md", "LICENSE", "提交成绩.md"] {
        targets.push(pub_dir.join(n));
    }
    if let Ok(rd) = fs::read_dir(pub_dir.join("web")) {
        for e in rd.flatten() {
            let p = e.path();
            if p.extension().map(|x| x == "html").unwrap_or(false) {
                targets.push(p);
            }
        }
    }
    let mut stale: Vec<String> = Vec::new();
    for p in &targets {
        if !p.is_file() {
            continue;
        }
        let t = read(p);
        let lines: Vec<&str> = t.lines().collect();
        for (no, line) in lines.iter().enumerate() {
            for hit in stale_hits(line) {
                let from = no.saturating_sub(9);
                let ctx = lines[from..=no].join("\n");
                if OLD_HINT.iter().any(|h| ctx.contains(h)) {
                    continue;
                }
                let shown: String = line.trim().chars().take(60).collect();
                stale.push(format!(
                    "{} 第 {} 行提到旧口径 {} 却没交代它是旧的：{}",
                    name(p),
                    no + 1,
                    hit,
                    shown
                ));
            }
        }
    }
    if !stale.is_empty() {
        println!("  [差] 旧口径残留：{} 处没交代", stale.len());
        for s in stale.iter().take(4) {
            rep.bad.push(s.clone());
        }
    } else {
        println!("  [OK]   旧口径：提到旧数的地方都当场交代了是旧的");
        rep.ok.push("旧口径".into());
    }
}

/// 一行里「cargo test」之后第一个「N 项」的 N。
/// 只认词后面那个数：台账那行还有「自检 57 项、总检 22 项」，取前面那个就全错了。
fn test_count(line: &str) -> Option<u64> {
    let i = line.find("cargo test")?;
    let tail: Vec<char> = line[i + "cargo test".len()..].chars().collect();
    let mut j = 0;
    while j < tail.len() {
        if tail[j].is_ascii_digit() {
            let s = j;
            while j < tail.len() && tail[j].is_ascii_digit() {
                j += 1;
            }
            let mut k = j;
            while k < tail.len() && (tail[k] == ' ' || tail[k] == '　') {
                k += 1;
            }
            if k < tail.len() && tail[k] == '项' {
                let n: String = tail[s..j].iter().collect();
                return n.parse::<u64>().ok();
            }
            j = k.max(j + 1);
        } else {
            j += 1;
        }
    }
    None
}

/// 单测条数是「人写的数」里最容易漂的一个：README、交接、结论台账、工作流各写一份，
/// 改一处忘三处没人抓（2026-12-14 就真漂过：代码已经 38 项，工作流的步骤名还写着 34）。
/// 真源取 claims.json 的 C-010.tests，四处必须都等于它；缺文件、缺这句话也算红。
/// C-010 里那个「cargo test N 项」的 N。五、六两类共用一个真源，别各读一遍。
fn claims_tests(root: &Path) -> Option<u64> {
    let claims = read(&root.join("bench").join("claims.json"));
    serde_json::from_str::<Value>(&claims)
        .ok()
        .and_then(|v| v.get("claims").and_then(|c| c.as_array()).cloned())
        .and_then(|a| {
            a.into_iter()
                .find(|c| c.get("id").and_then(|x| x.as_str()) == Some("C-010"))
        })
        .and_then(|c| {
            c.get("metrics")
                .and_then(|m| m.get("tests"))
                .and_then(|x| x.as_u64())
        })
}

fn check_tests(root: &Path, rep: &mut Report) {
    let truth = match claims_tests(root) {
        Some(t) => t,
        None => {
            rep.bad.push("claims.json 里找不到 C-010.tests，单测条数没有真源".into());
            println!("  [差] 单测条数：claims.json 里没有 C-010.tests");
            return;
        }
    };
    let files = [
        ("rust/mbench/README.md", root.join("rust").join("mbench").join("README.md")),
        ("交接.md", root.join("交接.md")),
        ("docs/结论台账.md", root.join("docs").join("结论台账.md")),
        (
            ".github/workflows/selftest.yml",
            root.join(".github").join("workflows").join("selftest.yml"),
        ),
    ];
    let mut bad: Vec<String> = Vec::new();
    let mut seen = 0usize;
    for (label, p) in &files {
        if !p.is_file() {
            bad.push(format!("{} 不存在，单测条数没处可查", label));
            continue;
        }
        let t = read(p);
        // 交接.md 里「cargo test N 项」出现几十处，绝大多数是历史台账（当年的 6 项、11 项都是真的）：
        // 只认一～六节里那两处「现在是多少」——单测那一行和「检查器自己要有反证」那一条。
        let lines: Vec<&str> = if *label == "交接.md" {
            t.lines()
                .filter(|l| l.starts_with("# 7. 单测（") || l.contains("检查器自己要有反证"))
                .collect()
        } else {
            t.lines().collect()
        };
        let mut got = 0usize;
        for line in lines {
            if let Some(n) = test_count(line) {
                got += 1;
                if n != truth {
                    bad.push(format!("{} 写 {} 项，C-010 是 {} 项", label, n, truth));
                }
            }
        }
        if got == 0 {
            bad.push(format!("{} 里没有「cargo test … N 项」这句话", label));
        }
        seen += got;
    }
    if !bad.is_empty() {
        println!("  [差] 单测条数：{} 处对不上（真源 C-010 = {} 项）", bad.len(), truth);
        for b in bad.iter().take(4) {
            rep.bad.push(b.clone());
        }
    } else {
        println!("  [OK]   单测条数：{} 处都写 {} 项，与 C-010 一致", seen, truth);
        rep.ok.push("单测条数".into());
    }
}

#[cfg(test)]
mod fp_and_ver {
    use super::*;

    /// 反证：签名区写成旧指纹、正文点历史指纹不交代、页脚版本不跟 BUILD，三种都得红。
    #[test]
    fn 现役与历史指纹分得开_页脚版本跟着_BUILD() {
        // 一、署名区那三行：写成 0.50 的存档指纹必须当场红，且要指到「题面」那行
        let bad_lic = "题库版本 0.53\n  114 题全集（100 真题 + 14 假题）= e6df1d3377f65240\n  100 题真题 = 0320ce1e5755fe4f\n  题面（id | gold | 问句）= 9fd8c72cb542dd2b\n";
        let b1 = current_fp_bad(bad_lic);
        assert_eq!(b1.len(), 1, "署名区写成旧指纹必须抓到：{:?}", b1);
        assert!(b1[0].contains("题面"), "要指到那一行：{:?}", b1);
        // 三把写对就不报
        let good_lic = "题库版本 0.53\n  114 题全集（100 真题 + 14 假题）= e6df1d3377f65240\n  100 题真题 = 0320ce1e5755fe4f\n  题面（id | gold | 问句）= 060076cc38923a76\n";
        assert!(current_fp_bad(good_lic).is_empty(), "写对了还报就是误伤");

        // 二、历史指纹可以写，但同一行或上一行要有交代
        assert!(
            stale_fp_lines("  0.52 以前的老口径（只备查）：104 题 = 9fd8c72cb542dd2b\n", "0.53").is_empty(),
            "交代过是备查的，不该红"
        );
        let b2 = stale_fp_lines("署名：记忆库检索评测题 0.53，指纹 9fd8c72cb542dd2b\n", "0.53");
        assert_eq!(b2.len(), 1, "没交代就是红：{:?}", b2);
        assert_eq!(b2[0].0, 1, "行号要对");
        // 行里点了别的版本号，就算交代过（「0.45 加题了……指纹换成 1a1074…」这种是历史段落）
        assert!(
            stale_fp_lines("**0.45 加题了**：指纹换成 `1a1074834a8b87e2`（104）\n", "0.53").is_empty(),
            "自己写了别的版本号的段落不该红"
        );

        // 三、页脚 / stat 行版本字样必须等于 BUILD
        let pv = page_version_bad("别人跑出来多少.html", "题库 0.45 ｜ 语料 118 条 ｜ 全部在本机运行，不联网\n", "0.53");
        assert_eq!(pv.len(), 1, "页脚写 0.45 必须抓到：{:?}", pv);
        assert!(page_version_bad("x.html", "题库 0.53 ｜ 全部在本机运行，不联网\n", "0.53").is_empty());
        let st = page_version_bad("题库清单.html", "<div class=\"stat\">118 条语料 · v0.52</div>\n", "0.53");
        assert_eq!(st.len(), 1, "清单页 stat 写 v0.52 必须抓到：{:?}", st);
        // 正文提到历史版本不算：只查页脚与 stat 行
        assert!(
            page_version_bad("x.html", "<p>这一页并排的是 0.50 那轮 90 道：题库 0.45、90 道真题</p>\n", "0.53").is_empty(),
            "正文讲历史批次的版本不该红"
        );
    }
}

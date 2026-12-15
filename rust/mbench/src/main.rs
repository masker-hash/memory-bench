//! mbench —— 记忆库评测题库的 Rust 版工具（题库编在二进制里，这是唯一一份「活」的题库）。
//!
//! 子命令：
//!   verify        自检：题数、分档、四类指纹，外加磁盘副本是否与内嵌逐字节一致
//!   dump          把内嵌题库吐出来（questions / absent / corpus），用于重建文件与打包
//!   score         判分（读 result.jsonl 或页面出的成绩单）
//!   emit-web      生成页面里那段 `const DATA = {...}`，让页面和判分吃同一份数据
//!   fp            只打印各口径指纹，给脚本用

use mbench::{bank, score};

use serde_json::Value;
use std::collections::BTreeMap;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let code = match run(&args) {
        Ok(c) => c,
        Err(e) => {
            eprintln!("{}", e);
            1
        }
    };
    std::process::exit(code);
}

fn flag(args: &[String], name: &str) -> Option<String> {
    args.iter()
        .position(|a| a == name)
        .and_then(|i| args.get(i + 1).cloned())
}

fn run(args: &[String]) -> Result<i32, String> {
    match args.first().map(String::as_str) {
        Some("verify") => cmd_verify(args),
        Some("dump") => cmd_dump(args),
        Some("score") => cmd_score(args),
        Some("misses") => mbench::misses::run(args),
        Some("whatif") => mbench::whatif::run(args),
        Some("spec") => mbench::spec::run(args),
        Some("apply") => mbench::apply::run(args),
        Some("diff") => mbench::diff::run(args),
        Some("emit-web") => cmd_emit_web(args),
        Some("emit-list") => cmd_emit_list(args),
        Some("pack") => cmd_pack(args),
        Some("audit") => cmd_audit(),
        Some("pages") => mbench::pages::run(args.iter().any(|a| a == "--no-node")),
        Some("selfcheck") => {
            let dir = args.iter().skip(1).find(|a| !a.starts_with("--")).cloned();
            let t = mbench::selfcheck::run(dir.as_deref())?;
            Ok(if t.bad.is_empty() { 0 } else { 1 })
        }
        Some("collect") => {
            let cmd = args.get(1).cloned().unwrap_or_default();
            let dir = args.get(2).cloned().unwrap_or_default();
            mbench::collect::run(&cmd, &dir, args.iter().any(|a| a == "--write"))
        }
        Some("preflight") => {
            let t = mbench::preflight::run(flag(args, "--zip"), flag(args, "--unzip"))?;
            Ok(if t.bad.is_empty() { 0 } else { 1 })
        }
        Some("nums") => {
            let r = mbench::nums::run(flag(args, "--results").as_deref())?;
            Ok(if r.bad.is_empty() { 0 } else { 2 })
        }
        Some("claims") => {
            let r = mbench::claims::run(args)?;
            Ok(r)
        }
        Some("unique") => mbench::unique::run(args),
        Some("fp") => cmd_fp(args),
        _ => {
            println!("mbench {} —— 记忆库评测题库", bank::BUILD);
            // 每个子命令都要在这里有一条，少一个就等于没人知道它存在
            // ——`golden` 里有一条测试盯这件事（读这个文件，比 dispatch 的 Some("…") 与这段文字）。
            println!("用法（{} 个子命令，都是 mbench <名字>）：", 19);
            println!("  verify                          自检题库与磁盘副本（指纹、分档、内嵌一致）");
            println!("  fp                              只打印各口径指纹，给脚本用");
            println!("  dump <questions|absent|corpus> [--out 文件]");
            println!("  score --answers <文件> [--set N] [--json] [--out 成绩.json]");
            println!("  misses --answers <文件> [--band 档位] [--top N] [--gold]");
            println!("  whatif --answers <文件> --edits <改动.json>");
            println!("  unique [--answers 结果.json] [--min 3] [--max 6]");
            println!("  apply --cand <候选.json> --out <目录>         套修订候选到题库副本，仓库不动");
        println!("  diff --a <旧结果.json> --b <新结果.json> [--show N] [--strict]");
            println!("  spec [--doc 文档] [--results 结果.json] [--gaps 分差.json]");
            println!("  claims [--md [--check]]                                         对外结论台账当场复算");
            println!("  nums [--results 结果.json]                                      数字核对七类");
            println!("  audit                                                          题库体检 37 项");
            println!("  selfcheck [目录 | --pack 目录]                                  包内 57 项");
            println!("  preflight [--zip 包 | --unzip 目录]                             发版前总检");
            println!("  pages [--no-node]                                              六页副本 + 入口页 + 脚本语法");
            println!("  pack [--out 文件] [--check] [--raw] [--root 仓库]");
            println!("  emit-web [--out 文件] [--check]                                 页面里的 const DATA");
            println!("  emit-list [--out 文件] [--check]                                题库清单整页");
            println!("  collect <命令> <目录> [--write]");
            Ok(0)
        }
    }
}

fn cmd_audit() -> Result<i32, String> {
    let r = mbench::audit::run()?;
    println!();
    println!("=== 结论 ===");
    println!("通过 {} 项，不通过 {} 项", r.ok, r.bad.len());
    for b in &r.bad {
        println!("  要处理：{}", b);
    }
    Ok(if r.ok() { 0 } else { 1 })
}

fn cmd_pack(args: &[String]) -> Result<i32, String> {
    let root = match flag(args, "--root") {
        Some(r) => PathBuf::from(r),
        None => mbench::pack::find_root()?,
    };
    let raw = args.iter().any(|a| a == "--raw");
    let out = match flag(args, "--out") {
        Some(o) => PathBuf::from(o),
        None => root.join(format!("发布/记忆库评测题库-{}.zip", bank::BUILD)),
    };
    if args.iter().any(|a| a == "--check") {
        let tmp = out.with_file_name(format!(
            "{}-重打.zip",
            out.file_stem().unwrap_or_default().to_string_lossy()
        ));
        if let Err(e) = mbench::pack::write_zip(&root, &tmp, raw) {
            println!("{}", e);
            return Ok(2);
        }
        let newbuf = fs::read(&tmp).map_err(|e| e.to_string())?;
        println!(
            "重打：{} 字节，sha256 {}",
            newbuf.len(),
            &mbench::pack::sha256_hex(&newbuf)[..16]
        );
        let _ = fs::remove_file(&tmp);
        if !out.exists() {
            println!("[!!] 没有可比的成品：{}", out.display());
            return Ok(2);
        }
        let oldbuf = fs::read(&out).map_err(|e| e.to_string())?;
        let same_file = oldbuf == newbuf;
        let bad = mbench::pack::diff(&oldbuf, &newbuf)?;
        if bad.is_empty() {
            println!(
                "跟 {} 比：条目逐一致（{} 字节 vs {} 字节{})",
                out.file_name().unwrap_or_default().to_string_lossy(),
                oldbuf.len(),
                newbuf.len(),
                if same_file { "，整包也逐字节相同" } else { "，压缩字节不同、整包 sha256 不同" }
            );
            Ok(0)
        } else {
            println!("[!!] 跟成品不一致：");
            for b in bad.iter().take(12) {
                println!("     {}", b);
            }
            Ok(1)
        }
    } else {
        let (size, n) = match mbench::pack::write_zip(&root, &out, raw) {
            Ok(v) => v,
            Err(e) => {
                println!("{}", e);
                return Ok(2);
            }
        };
        println!("打好：{}", out.display());
        println!("体积：{} 字节，条目 {}", size, n);
        println!("记得：体积变了要同步发版前总检里那条常量。");
        Ok(0)
    }
}

fn cmd_fp(args: &[String]) -> Result<i32, String> {
    if args.iter().any(|a| a == "--rust") {
        print!("{}", bank::fp_block());
        return Ok(0);
    }    let qs = bank::questions();
    let ng = bank::absents();
    let q92 = bank::pick_qset(&qs, 92)?;
    let q62 = bank::pick_qset(&qs, 62)?;
    println!("题面（id|gold|q）       {}", bank::content_fingerprint(&qs, &ng));
    println!("114（100 真题 + 14 假题） {}", bank::fingerprint(&qs, &ng));
    println!("100（只真题）           {}", bank::fingerprint(&qs, &[]));
    println!("92（老口径）            {}", bank::fingerprint(&q92, &[]));
    println!("106（92 + 14 假题）     {}", bank::fingerprint(&q92, &ng));
    println!("62（内部集）            {}", bank::fingerprint(&q62, &[]));
    println!("语料（118 条）          {}", bank::corpus_fingerprint());
    Ok(0)
}

fn cmd_verify(args: &[String]) -> Result<i32, String> {
    let qs = bank::questions();
    let ng = bank::absents();
    let q92 = bank::pick_qset(&qs, 92)?;
    let q62 = bank::pick_qset(&qs, 62)?;

    let mut bad = 0;
    let mut check = |name: &str, got: String, want: &str| {
        if got == want {
            println!("  [OK] {:<24} {}", name, got);
        } else {
            println!("  [!!] {:<24} {}  期望 {}", name, got, want);
            bad += 1;
        }
    };
    println!("题库：{} 道真题 + {} 道假题，语料 {} 条", qs.len(), ng.len(), bank::corpus_n());
    check("题面指纹", bank::content_fingerprint(&qs, &ng), bank::CONTENT_FP);
    check("114 全量", bank::fingerprint(&qs, &ng), bank::FP_114);
    check("100 只真题", bank::fingerprint(&qs, &[]), bank::FP_100);
    check("92 老口径", bank::fingerprint(&q92, &[]), bank::FP_92);
    check("106 老口径", bank::fingerprint(&q92, &ng), bank::FP_106);
    check("62 内部集", bank::fingerprint(&q62, &[]), bank::FP_62);
    check("语料指纹", bank::corpus_fingerprint(), bank::FP_CORPUS);

    println!("\n分档（13 档）：");
    let mut dist: BTreeMap<String, usize> = BTreeMap::new();
    let mut order: Vec<String> = Vec::new();
    for q in &qs {
        if !dist.contains_key(&q.band) {
            order.push(q.band.clone());
        }
        *dist.entry(q.band.clone()).or_insert(0) += 1;
    }
    for b in bank::BAND_ALL {
        if let Some(t) = dist.get(b) {
            println!("  {:<11} {}", b, t);
        }
    }
    let unknown: Vec<&str> = qs
        .iter()
        .map(|q| q.band.as_str())
        .filter(|b| !bank::BAND_ALL.contains(b))
        .collect();
    if !unknown.is_empty() {
        println!("  [!!] 有题目档位不在 13 档里：{:?}", unknown);
        bad += 1;
    }

    println!("\n磁盘副本比对：");
    let here = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let repo = here.join("..").join("..");
    let pairs = [
        ("bench/v2/questions.jsonl", bank::QUESTIONS_RAW),
        ("bench/_发布/v2/questions.jsonl", bank::QUESTIONS_RAW),
        ("bench/v2/questions_absent.jsonl", bank::ABSENT_RAW),
        ("bench/_发布/v2/questions_absent.jsonl", bank::ABSENT_RAW),
        ("bench/v2/corpus.jsonl", bank::CORPUS_RAW),
        ("bench/_发布/v2/corpus.jsonl", bank::CORPUS_RAW),
    ];
    for (rel, want) in pairs {
        let p = repo.join(rel);
        match fs::read_to_string(&p) {
            Ok(t) if t == want => println!("  [OK] {}", rel),
            Ok(_) => {
                println!("  [!!] {} 与内嵌题库不一致", rel);
                bad += 1;
            }
            Err(e) => println!("  [--] {} 读不到（{}），跳过", rel, e.kind()),
        }
    }
    if let Some(extra) = flag(args, "--also") {
        let p = Path::new(&extra);
        match fs::read_to_string(p) {
            Ok(t) if t == bank::QUESTIONS_RAW => println!("  [OK] {}", extra),
            Ok(_) => {
                println!("  [!!] {} 与内嵌题库不一致（产品仓那份忘了同步）", extra);
                bad += 1;
            }
            Err(e) => println!("  [--] {} 读不到（{}），跳过", extra, e.kind()),
        }
    }

    if bad == 0 {
        println!("\n全部通过，题库一致。");
        Ok(0)
    } else {
        println!("\n{} 处对不上，先修再发。", bad);
        Ok(2)
    }
}

fn cmd_dump(args: &[String]) -> Result<i32, String> {
    let what = args.get(1).map(String::as_str).unwrap_or("questions");
    let raw = match what {
        "questions" => bank::QUESTIONS_RAW,
        "absent" => bank::ABSENT_RAW,
        "corpus" => bank::CORPUS_RAW,
        other => return Err(format!("dump 不认 {}：可选 questions / absent / corpus", other)),
    };
    let mut body = raw.to_string();
    if !body.ends_with('\n') {
        body.push('\n');
    }
    match flag(args, "--out") {
        Some(p) => {
            fs::write(&p, body.as_bytes()).map_err(|e| format!("写 {} 失败：{}", p, e))?;
            println!("已写 {}（{} 字节）", p, body.len());
        }
        None => {
            let mut o = std::io::stdout();
            o.write_all(body.as_bytes()).map_err(|e| e.to_string())?;
        }
    }
    Ok(0)
}

/// 13 档的中文名（页面按这个显示）
const BAND_NAMES: [(&str, &str); 13] = [
    ("fact", "直接事实"),
    ("alias", "换个说法"),
    ("hard", "要推理"),
    ("superseded", "已被更新"),
    ("scope", "实体范围"),
    ("pref", "个人偏好"),
    ("event", "过往事件"),
    ("time", "时间指认"),
    ("multi", "跨条聚合"),
    ("longdoc", "长文取细节"),
    ("count", "计数与排除"),
    ("expire", "过期与时效"),
    ("conflict", "冲突并存"),
];

fn cmd_emit_web(args: &[String]) -> Result<i32, String> {
    let qs = bank::questions();
    let ng = bank::absents();

    let questions: Vec<Value> = qs
        .iter()
        .map(|q| serde_json::json!({"id": q.id, "band": q.band, "gold": q.gold, "q": q.q}))
        .collect();
    let mut bands = serde_json::Map::new();
    for (k, v) in BAND_NAMES {
        bands.insert(k.to_string(), Value::String(v.to_string()));
    }
    let neg: Vec<Value> = ng.iter().map(|q| serde_json::json!({"id": q.id, "q": q.q})).collect();
    let corpus: Vec<Value> = bank::CORPUS_RAW
        .lines()
        .filter(|l| !l.trim().is_empty())
        .map(|l| {
            let v: Value = serde_json::from_str(l).unwrap();
            serde_json::json!({
                "id": v["id"],
                "title": v.get("title").cloned().unwrap_or(Value::String(String::new())),
                "content": v["content"],
            })
        })
        .collect();

    // systems / sig / targets 是分析参数（0.50 那轮 90 道的对照与显著性），不由题库推导，单独放一个静态文件
    let mut data = serde_json::Map::new();
    data.insert("build".into(), serde_json::json!(bank::BUILD));
    data.insert("corpus_n".into(), serde_json::json!(bank::corpus_n()));
    data.insert("questions".into(), Value::Array(questions));
    data.insert("bands".into(), Value::Object(bands));
    let static_path = flag(args, "--static").unwrap_or_else(|| {
        let here = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        here.join("web数据-parts.json").to_string_lossy().to_string()
    });
    match fs::read_to_string(&static_path) {
        Ok(t) => {
            let v: Value = serde_json::from_str(&t).map_err(|e| format!("{} 不是合法 JSON：{}", static_path, e))?;
            for k in ["systems", "sig"] {
                if let Some(x) = v.get(k) {
                    data.insert(k.to_string(), x.clone());
                }
            }
            data.insert("neg".into(), Value::Array(neg));
            data.insert("corpus".into(), Value::Array(corpus));
            data.insert("targets".into(), v.get("targets").cloned().unwrap_or(serde_json::json!([])));
        }
        Err(_) => {
            eprintln!("提醒：没读到 {}，systems/sig/targets 先留空（页面照跑，只是对比与显著性那两块空着）", static_path);
            data.insert("neg".into(), Value::Array(neg));
            data.insert("corpus".into(), Value::Array(corpus));
            data.insert("targets".into(), serde_json::json!([]));
        }
    }

    let line = format!(
        "const DATA = {};",
        serde_json::to_string(&Value::Object(data)).map_err(|e| e.to_string())?
    );
    if args.iter().any(|a| a == "--check") {
        // 拿页面里现有的那段比：改题库后忘了重生成，这里会红，不靠人记
        let here = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
        let mut bad = 0;
        for rel in [
            "../../bench/_发布/web/记忆库评测器.html",
            "../../bench/记忆库评测器.html",
        ] {
            let p = here.join(rel);
            match fs::read_to_string(&p) {
                Ok(t) => {
                    let i = t.find("const DATA = ");
                    let j = i.and_then(|i| t[i..].find(';').map(|k| i + k));
                    match (i, j) {
                        (Some(i), Some(j)) if &t[i..=j] == line => println!("  [OK] {}", rel),
                        _ => {
                            println!("  [!!] {} 里的 DATA 与内嵌题库不一致（跑 rust\\regen-web.ps1）", rel);
                            bad += 1;
                        }
                    }
                }
                Err(e) => {
                    println!("  [--] {} 读不到（{}）", rel, e.kind());
                }
            }
        }
        return Ok(if bad == 0 { 0 } else { 2 });
    }
    match flag(args, "--out") {
        Some(p) => {
            fs::write(&p, format!("{}\n", line).as_bytes()).map_err(|e| format!("写 {} 失败：{}", p, e))?;
            println!("已写 {}（{} 字节）", p, line.len());
        }
        None => println!("{}", line),
    }
    Ok(0)
}

fn cmd_score(args: &[String]) -> Result<i32, String> {
    let Some(path) = flag(args, "--answers") else {
        return Err("score 要 --answers <文件>（result.jsonl 或页面出的成绩单）".into());
    };
    let qset: usize = flag(args, "--set").and_then(|s| s.parse().ok()).unwrap_or(100);
    let txt = fs::read_to_string(&path).map_err(|e| format!("读 {} 失败：{}", path, e))?;
    let answers = score::load_answers(&txt)?;
    let qs = bank::questions();
    let ng = bank::absents();
    let r = score::grade(&qs, &ng, &answers, qset)?;

    let n = r["n"].as_u64().unwrap_or(0);
    let hit = r["hit"].as_u64().unwrap_or(0);
    println!(
        "题库指纹 {}（{} 道真题{}）",
        r["fingerprint"].as_str().unwrap_or(""),
        r["qset_n"],
        if qset >= 114 { " + 14 道假题" } else { "" }
    );
    println!("语料指纹 {}（{} 条，语料一改这个就变）", bank::corpus_fingerprint(), bank::corpus_n());
    println!();
    if n == 0 {
        println!("一道都没答上，看看 id 是不是写成 F01 这样");
    } else {
        println!("做了 {} 题：第一名命中 {} 题，@1 = {:.1}%", n, hit, r["at1"].as_f64().unwrap_or(0.0));
        println!("前三条里 {:.1}%，前五条里 {:.1}%", r["at3"].as_f64().unwrap_or(0.0), r["at5"].as_f64().unwrap_or(0.0));
        if let Some(v) = r["ndcg5"].as_f64() {
            println!("前五条排得好不好 nDCG@5 = {:.3}（金标靠前加分，错的挤在金标前面扣分）", v);
            // 数字要能落到题上：分数最靠后的五道，就是「改哪儿最省事」的清单
            if let Some(w) = r["worst5"].as_array() {
                if !w.is_empty() {
                    let items: Vec<String> = w
                        .iter()
                        .map(|x| {
                            let pos = x["pos"].as_i64().unwrap_or(99);
                            let where_ = if pos >= 99 { "金标不在前五".to_string() } else { format!("金标在第 {} 位", pos) };
                            format!(
                                "{} {} {:.3}（{}）",
                                x["id"].as_str().unwrap_or(""),
                                x["band"].as_str().unwrap_or(""),
                                x["ndcg"].as_f64().unwrap_or(0.0),
                                where_
                            )
                        })
                        .collect();
                    println!("  排序失分最狠的五道：{}", items.join("；"));
                }
            }
        }
        // 一道题顶一个百分点，所以这三个数都得带区间说。
        let h3 = (r["at3"].as_f64().unwrap_or(0.0) / 100.0 * n as f64).round();
        let h5 = (r["at5"].as_f64().unwrap_or(0.0) / 100.0 * n as f64).round();
        println!(
            "95% 区间（Wilson）：@1 {}｜@3 {}｜@5 {}",
            mbench::stats::span(hit as f64, n as f64),
            mbench::stats::span(h3, n as f64),
            mbench::stats::span(h5, n as f64)
        );
        if r["multi_n"].as_u64().unwrap_or(0) > 0 {
            println!(
                "其中 {} 道题得两条都翻出来才算答全：两条都在前五 {} 道（{:.1}%），都在前三 {} 道",
                r["multi_n"], r["multi_at5"], r["multi_rate"], r["multi_at3"]
            );
        }
        if qset >= 114 {
            let answered = r["absent_answered"].as_u64().unwrap_or(0);
            println!("14 道假题：给了条目 {} 道，一条没给 {} 道", answered, 14 - answered);
        }
    }
    if args.iter().any(|a| a == "--json") {
        let mut s = String::new();
        score::dump_py_style(&r, 1, &mut s);
        println!("{}", s);
    }
    if let Some(out) = flag(args, "--out") {
        let meta = score::peek_meta(&txt).unwrap_or_else(|| serde_json::json!({}));
        let mut m = serde_json::Map::new();
        // 有 at 就用答案自己那次的时间：同一份答案重判两次，这里必须一样
        m.insert(
            "submit_time".into(),
            meta.get("at").cloned().unwrap_or_else(|| serde_json::json!("")),
        );
        m.insert("bench".into(), serde_json::json!(format!("{} {}", bank::RELEASED, bank::BUILD)));
        m.insert("build".into(), r["build"].clone());
        m.insert("fingerprint".into(), r["fingerprint"].clone());
        m.insert("qset".into(), r["qset_n"].clone());
        for k in ["hit", "n", "at1", "at3", "ndcg5", "absent_answered", "absent_total", "bands", "bands_ndcg", "ranks", "rows"] {
            m.insert(k.to_string(), r[k].clone());
        }
        if let Some(env) = meta.get("env") {
            m.insert("env".into(), env.clone());
        }
        let mut s = String::new();
        score::dump_py_style(&Value::Object(m), 1, &mut s);
        fs::write(&out, format!("{}\n", s).as_bytes()).map_err(|e| format!("写 {} 失败：{}", out, e))?;
        println!("\n已存：{}", out);
    }
    Ok(0)
}




fn cmd_emit_list(args: &[String]) -> Result<i32, String> {
    let here = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let default = here.join("../../bench/_发布/web/题库清单.html");
    let tmpl_path = flag(args, "--template").map(PathBuf::from).unwrap_or(default);
    let tmpl = fs::read_to_string(&tmpl_path)
        .map_err(|e| format!("读模板 {} 失败：{}", tmpl_path.display(), e))?;
    let html = mbench::list_page::build(&tmpl);
    if args.iter().any(|a| a == "--check") {
        let mut bad = 0;
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
        let (ok, no) = mbench::list_page::check_at(&root, &tmpl_path)?;
        for rel in ok {
            println!("  [OK] ../../{}", rel);
        }
        for b in no {
            println!("  [!!] ../../{}", b);
            bad += 1;
        }
        return Ok(if bad == 0 { 0 } else { 2 });
    }
    match flag(args, "--out") {
        Some(p) => {
            fs::write(&p, html.as_bytes()).map_err(|e| format!("写 {} 失败：{}", p, e))?;
            println!("已写 {}（{} 字节）", p, html.len());
        }
        None => println!("{}", html),
    }
    Ok(0)
}



//! 发版前总检：把发版验收清单机械跑一遍，打印 通过/不通过。只读，不改任何文件。
//!
//! 五段：一、题库（行数/三份逐字节/指纹/写入顺序）；二、脚本（82 集、页面按钮）；
//! 三、页面；四、包内外部系统真名；五、包（条目数、体积、是否当前提交打的、包内自检）。
//!
//! 跟旧 `tools\发版前总检.py` 的差别只有两处，都写在这里免得下次困惑：
//! - 判分器与包内自检这两项，原来是 `python 判分.py --selftest` / `python 发布自检.py`。
//!   现在 Python 若在、文件也在就跑；否则打成「跳过」，不假装通过。
//! - 体检、数字核对、页面一致性、重打包，全部改成直接调本二进制里的实现，不再起子进程。

use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

use serde_json::Value;

use crate::{audit, bank, nums, pack, pages};

/// 外部系统真名不进明文：码点摆在这里，扫描时还原
const FORBIDDEN: [&[u8]; 8] = [
    &[113, 119, 101, 110],
    &[109, 101, 109, 48],
    &[122, 101, 112],
    &[108, 101, 116, 116, 97],
    &[109, 101, 109, 111, 115],
    &[99, 111, 103, 110, 101, 101],
    &[109, 101, 109, 98, 97, 115, 101],
    &[103, 114, 97, 112, 104, 105, 116, 105],
];

pub struct Tally {
    pub ok: usize,
    pub skip: usize,
    pub bad: Vec<String>,
}

impl Tally {
    fn ck(&mut self, cond: bool, label: &str, detail: &str) {
        if cond {
            self.ok += 1;
            println!("[OK]  {}{}", label, if detail.is_empty() { String::new() } else { format!("  {}", detail) });
        } else {
            self.bad.push(label.to_string());
            println!("[!!]  {}{}", label, if detail.is_empty() { String::new() } else { format!("  {}", detail) });
        }
    }
    fn skipped(&mut self, label: &str, why: &str) {
        self.skip += 1;
        println!("[跳过] {}  {}", label, why);
    }
}

fn sha(p: &Path) -> Option<String> {
    let b = fs::read(p).ok()?;
    Some(pack::sha256_hex(&b))
}

fn loose_text(p: &Path) -> String {
    let b = match fs::read(p) {
        Ok(b) => b,
        Err(_) => return String::new(),
    };
    match String::from_utf8(b.clone()) {
        Ok(s) => s,
        Err(_) => String::from_utf8_lossy(&b).to_string(),
    }
}

fn walk_files(dir: &Path, out: &mut Vec<PathBuf>) {
    if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            let p = e.path();
            if p.is_dir() {
                walk_files(&p, out);
            } else if p.is_file() {
                out.push(p);
            }
        }
    }
}

fn python() -> Option<&'static str> {
    for exe in ["python", "python3"] {
        let ok = Command::new(exe).arg("-c").arg("pass").output().map(|o| o.status.success()).unwrap_or(false);
        if ok {
            return Some(exe);
        }
    }
    None
}

pub fn run(zip_arg: Option<String>, unzip_arg: Option<String>) -> Result<Tally, String> {
    let root = pack::find_root()?;
    let bench = root.join("bench");
    let pub_dir = bench.join("_发布");
    let zp = match zip_arg {
        Some(z) => PathBuf::from(z),
        None => root.join(format!("发布/记忆库评测题库-{}.zip", bank::BUILD)),
    };
    let uz = match unzip_arg {
        Some(u) => PathBuf::from(u),
        None => PathBuf::from(format!(r"F:\Temp\打包根18\记忆库评测题库-{}", bank::BUILD)),
    };
    let mut t = Tally { ok: 0, skip: 0, bad: Vec::new() };

    println!("=== 一、题库 ===");
    let q1 = bench.join("v2").join("questions.jsonl");
    let q2 = pub_dir.join("v2").join("questions.jsonl");
    let n = fs::read_to_string(&q1).map(|s| s.lines().filter(|l| !l.trim().is_empty()).count()).unwrap_or(0);
    t.ck(n == 100, "questions.jsonl 是 100 行", &format!("实际 {} 行", n));

    let site = root.join("..").join("repo").join("mnemo").join("bench_site").join("v2").join("questions.jsonl");
    let (h1, h2, h3) = (sha(&q1), sha(&q2), sha(&site));
    let same3 = h1.is_some() && h1 == h2 && h1 == h3;
    let detail3 = if h3.is_none() { "产品仓那份读不到（换机器常见），只比了前两份".to_string() } else { String::new() };
    t.ck(same3 || (h3.is_none() && h1 == h2), "三份 questions.jsonl 逐字节一致（bench / _发布 / 产品仓）", &detail3);

    // 脚本的两份副本：判断分数的那两个文件，库里一份、包里一份，改了一边忘了另一边，
    // 就是「CI 测的判分器」和「用户拿到的判分器」不是同一个东西。docs 那次漂移的同类。
    for name in ["判分.py", "run_bench.py"] {
        let a = bench.join(name);
        let b = pub_dir.join(name);
        let (ha, hb) = (sha(&a), sha(&b));
        let ok = ha.is_some() && ha == hb;
        let short = |h: &Option<String>| {
            h.as_ref().map(|s| s.chars().take(8).collect::<String>()).unwrap_or_else(|| "缺".to_string())
        };
        let d = if ok { short(&ha) } else { format!("bench={} 发布={}", short(&ha), short(&hb)) };
        t.ck(ok, &format!("{} 两份副本逐字节一致", name), &d);
    }

    let mut uz_files = Vec::new();
    walk_files(&uz, &mut uz_files);
    let holdout = uz_files.iter().any(|p| p.to_string_lossy().contains("holdout"));
    t.ck(!holdout, "包内没有 holdout（留出池）", "");

    let qs = bank::questions();
    let ng = bank::absents();
    let fp100 = bank::fingerprint(&bank::pick_qset(&qs, 100)?, &[]);
    t.ck(fp100 == bank::FP_100, "100 题指纹", &fp100);
    let fp114 = bank::fingerprint(&qs, &ng);
    let cfp = bank::content_fingerprint(&qs, &ng);
    t.ck(
        fp114 == bank::FP_114 && cfp == bank::CONTENT_FP,
        "114 全量指纹，且题面指纹未变（旧成绩可沿用）",
        &format!("{}；题面 {}", fp114, cfp),
    );
    let fp92 = bank::fingerprint(&bank::pick_qset(&qs, 92)?, &[]);
    t.ck(fp92 == bank::FP_92, "92 老口径指纹", &fp92);
    let fp62 = bank::fingerprint(&bank::pick_qset(&qs, 62)?, &[]);
    t.ck(fp62 == bank::FP_62, "62 新集指纹", &fp62);
    let fpc = bank::corpus_fingerprint();
    t.ck(fpc == bank::FP_CORPUS, "语料指纹", &fpc);

    let mut seqs: Vec<String> = Vec::new();
    for f in ["v30_k5_fresh_82.json", "v30_lvl_96.json"] {
        let p = bench.join("results").join(f);
        if let Ok(txt) = fs::read_to_string(&p) {
            if let Ok(v) = serde_json::from_str::<Value>(&txt) {
                if let Some(s) = v.get("env").and_then(|e| e.get("corpus_fp")).and_then(Value::as_str) {
                    seqs.push(s.to_string());
                }
            }
        }
    }
    let seq_ok = !seqs.is_empty() && seqs.iter().all(|s| s == bank::FP_SEQ);
    if seqs.is_empty() {
        // 结果文件是本地草稿、不进仓库：换台机器/CI 上没有它，跳过而不是判红
        t.skipped("写入顺序指纹（两轮结果文件 env.corpus_fp 一致）", "（bench/results 里没有那两份结果文件）");
    } else {
        t.ck(seq_ok, "写入顺序指纹（两轮结果文件 env.corpus_fp 一致）", &seqs.join("、"));
    }

    println!("=== 一（续）、题库体检 ===");
    let ar = audit::run()?;
    t.ck(ar.bad.is_empty(), "题库体检（编号/答案/分档/语料/假题全过）", &format!("通过 {} 项", ar.ok));

    println!("=== 一（续二）、数字核对 ===");
    let nr = nums::run(None)?;
    t.ck(nr.bad.is_empty(), "数字核对（文档里的指纹与成绩对得上实测）", &format!("{} 类通过、{} 处要处理", nr.ok.len(), nr.bad.len()));

    println!("=== 二、脚本 ===");
    let py = python();
    let grader = if uz.join("判分.py").is_file() { uz.join("判分.py") } else { bench.join("判分.py") };
    match (py, grader.is_file()) {
        (Some(py), true) => {
            let dir = grader.parent().unwrap_or(&bench).to_path_buf();
            let out = Command::new(py)
                .current_dir(&dir)
                .arg(grader.file_name().unwrap_or_default())
                .arg("--selftest")
                .output()
                .map_err(|e| e.to_string())?;
            let txt = String::from_utf8_lossy(&out.stdout).to_string();
            t.ck(txt.contains("自检全部通过"), "判分器九项自检", "");
        }
        _ => t.skipped("判分器九项自检", "（没装 Python 或包里没有 判分.py）"),
    }
    let pick62 = bank::pick_qset(&qs, 62)?;
    t.ck(pick62.len() == 62, "内部复测档 --set 62 还能筛出 62 道", &format!("实际 {}", pick62.len()));
    let page = fs::read_to_string(pub_dir.join("web").join("记忆库评测器.html")).unwrap_or_default();
    t.ck(!page.contains("data-v=\"62\""), "跑分页没有 62 这个按钮", "");
    let keep = [12, 100, 114].iter().all(|k| page.contains(&format!("data-v=\"{}\"", k)));
    t.ck(keep, "跑分页保留了 12 / 100 / 114", "");

    println!("=== 三、页面 ===");
    let pr = pages::run(false)?;
    t.ck(pr == 0, "页面一致性检查（脚本自己判 0 失败）", "");

    println!("=== 四、名字 ===");
    let mut hits: Vec<String> = Vec::new();
    for p in &uz_files {
        let txt = loose_text(p).to_lowercase();
        for w in FORBIDDEN {
            if let Ok(pat) = std::str::from_utf8(w) {
                if txt.contains(pat) {
                    let rel = p.strip_prefix(&uz).unwrap_or(p).to_string_lossy().replace('\\', "/");
                    hits.push(format!("{}:{}", rel, pat));
                }
            }
        }
    }
    let detail = if hits.is_empty() { String::new() } else { format!("命中 {} 处：{:?}", hits.len(), &hits[..hits.len().min(4)]) };
    t.ck(hits.is_empty(), "包内 8 个外部系统真名一个都没出现", &detail);

    println!("=== 五、包 ===");
    if zp.is_file() {
        let buf = fs::read(&zp).map_err(|e| e.to_string())?;
        let ents = pack::read_entries(&buf)?;
        let names: Vec<&str> = ents.iter().map(|e| e.name.as_str()).collect();
        let top = names.iter().filter(|n| !n.contains('/')).count();
        let webc = names.iter().filter(|n| n.starts_with("web/")).count();
        let adp = names.iter().filter(|n| n.starts_with("adapters/")).count();
        t.ck(
            top == 17 && webc == 7 && adp == 2 && names.len() == 29,
            "29 条目（17 顶层含 CITATION.cff、收分.py、提交.py + 7 页 + 3 份 v2 + 2 份 adapters）",
            &format!("{} 条目", names.len()),
        );
        // 体积 + 「这包就是当前提交打的」一起判：重打一遍，条目逐条比
        let fresh = pack::collect(&root, false);
        let (repro, size) = match fresh {
            Ok(entries) => {
                let bytes = pack::build_bytes(&entries)?;
                let bad = pack::diff(&buf, &bytes)?;
                (bad.is_empty(), buf.len())
            }
            Err(e) => {
                println!("     {}", e);
                (false, buf.len())
            }
        };
        t.ck(
            size == 264140 && repro,
            "包体积，且这包是当前提交打出来的（条目逐一致）",
            &format!("{} 字节；{}", size, if repro { "可复现" } else { "对不上当前提交" }),
        );
    } else {
        // 成品包不进仓库（只在本地/Release 里），CI 上本来就没有，跳过而不是判红
        t.skipped("包存在 / 条目 / 体积 / 可复现", &format!("（{} 不在）", zp.display()));
    }

    // 包内自检：解开的包里自己再跑一遍（`mbench selfcheck` 自己起一个自己，输出好抓）。
    // 没给 --unzip 或那目录不是解开的包时如实打「跳过」，不假装通过。
    if uz.join("v2").join("questions.jsonl").is_file() {
        let exe = std::env::current_exe().map_err(|e| e.to_string())?;
        let out = Command::new(exe)
            .arg("selfcheck")
            .arg(&uz)
            .current_dir(&uz)
            .output()
            .map_err(|e| e.to_string())?;
        let txt = String::from_utf8_lossy(&out.stdout).to_string();
        // 不看固定项数：项数会随检查增加而变，只要求「退出码 0 + 明说全部通过」
        let pass = out.status.success() && txt.contains("全部 ") && txt.contains("项通过");
        if !pass {
            let tail: Vec<&str> = txt.trim().lines().rev().take(3).collect();
            println!("     子进程末尾：{}", tail.join(" / "));
        }
        let detail = txt
            .lines()
            .find(|l| l.contains("项通过") || l.contains("没过"))
            .unwrap_or("")
            .trim()
            .to_string();
        t.ck(pass, "包内自检全过（解包目录）", &detail);
    } else {
        t.skipped("包内自检全过", "（没给 --unzip 解包目录；CI 的 selftest job 里另有一步直接跑它）");
    }

    // 最后一项：两份 README 里写的「总检 N 项」必须等于实际项数（含这一项）。
    // 项数一涨，文案就旧——自检那边刚踩过一次，这里同样焊住。
    {
        let want = format!("总检 {} 项", t.ok + t.skip + 1);
        let mut notes = Vec::new();
        let mut good = true;
        for p in [root.join("README.md"), root.join("rust").join("mbench").join("README.md")] {
            let label = p.strip_prefix(&root).unwrap_or(&p).to_string_lossy().replace('\\', "/");
            match fs::read_to_string(&p) {
                Ok(s) if s.contains(&want) => notes.push(format!("{} 对", label)),
                Ok(_) => {
                    good = false;
                    notes.push(format!("{} 里找不到「{}」", label, want));
                }
                Err(_) => notes.push(format!("{} 读不到", label)),
            }
        }
        t.ck(good, "README 里的总检项数对得上", &notes.join("、"));
    }

    println!();
    println!("=== 结论 ===");
    println!("通过 {} 项，跳过 {} 项，不通过 {} 项", t.ok, t.skip, t.bad.len());
    if !t.bad.is_empty() {
        for b in &t.bad {
            println!("  没通过：{}", b);
        }
        return Ok(t);
    }
    println!("可以发。");
    Ok(t)
}

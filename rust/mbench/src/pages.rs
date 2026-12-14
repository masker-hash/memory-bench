//! 发布前把页面过一遍：两处副本是不是同一份、入口页在不在、每页脚本语法对不对。
//!
//! 三件事对应三段输出：一、`bench/` 与 `bench/_发布/web/` 六页逐份比哈希；二、发布包有没有
//! `index.html`；三、把每页的 `<script>` 段抽出来交给 `node --check`（没有 node 就跳过并明说）。
//!
//! 哈希用 sha256 前 8 位（原来是 MD5，只是为了"两份一样不一样"，不承担加密职责）。

use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

use sha2::{Digest, Sha256};

pub const PAGES: [&str; 6] = [
    "记忆库评测器.html",
    "体检报告.html",
    "别人跑出来多少.html",
    "接入你的库.html",
    "题库清单.html",
    "怎么挑.html",
];

fn hash8(p: &Path) -> Result<String, String> {
    let b = fs::read(p).map_err(|e| format!("{}：{}", p.display(), e))?;
    let mut h = Sha256::new();
    h.update(&b);
    Ok(format!("{:x}", h.finalize())[..8].to_uppercase())
}

/// 抽 `<script>...</script>` 里真正的 JS：跳过 `src=` 与外链/文本类型的段
fn scripts_of(html: &str) -> Vec<String> {
    let lower = html.to_lowercase();
    let mut out = Vec::new();
    let mut i = 0usize;
    while let Some(rel) = lower[i..].find("<script") {
        let s = i + rel;
        let Some(gt_rel) = lower[s..].find('>') else { break };
        let body_start = s + gt_rel + 1;
        let attr = &lower[s + 7..s + gt_rel];
        let Some(end_rel) = lower[body_start..].find("</script>") else { break };
        let body = &html[body_start..body_start + end_rel];
        let skip = attr.contains("text/plain") || attr.contains("src=");
        if !skip && !body.trim().is_empty() {
            out.push(body.to_string());
        }
        i = body_start + end_rel + "</script>".len();
    }
    out
}

fn node_path() -> Option<PathBuf> {
    let exe = if cfg!(windows) { "node.exe" } else { "node" };
    let path = std::env::var_os("PATH")?;
    for d in std::env::split_paths(&path) {
        let c = d.join(exe);
        if c.is_file() {
            return Some(c);
        }
    }
    None
}

static TMP_SEQ: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);

pub fn run(skip_node: bool) -> Result<i32, String> {
    let root = crate::pack::find_root()?;
    let fails = run_at(&root, skip_node)?;
    println!();
    println!("{}", "=".repeat(46));
    if !fails.is_empty() {
        println!("有 {} 处要处理：", fails.len());
        for f in &fails {
            println!("  - {}", f);
        }
        return Ok(1);
    }
    println!("全过：bench / 发布包 / 线上站点 / 产品仓 bench_site 四处同源、入口页在、脚本语法没问题。");
    Ok(0)
}

/// 真正的检查，仓根由调用方给：命令行传 `find_root()`，测试传一份造好的临时仓。
/// 返回「要处理的事」清单，空表示全过——测试靠这个清单断言红在哪一项，不靠 stdout。
pub fn run_at(root: &Path, skip_node: bool) -> Result<Vec<String>, String> {
    let bench = root.join("bench");
    let release = bench.join("_发布").join("web");
    let mut fails: Vec<String> = Vec::new();

    println!("一、两处副本是否同一份");
    for name in PAGES {
        let a = bench.join(name);
        let b = release.join(name);
        if !a.is_file() {
            fails.push(format!("bench 里缺 {}", name));
            println!("  [缺失] {}（bench 里没有）", name);
            continue;
        }
        if !b.is_file() {
            fails.push(format!("_发布/web 里缺 {}", name));
            println!("  [缺失] {}（发布包里没有）", name);
            continue;
        }
        let (ha, hb) = (hash8(&a)?, hash8(&b)?);
        if ha == hb {
            println!("  [一致] {:<20} {}", name, ha);
        } else {
            fails.push(format!("不一致 {}", name));
            println!("  [不一致] {:<18} bench={}  发布={}", name, ha, hb);
        }
    }

    println!();
    println!("二、线上站点（docs/）是不是同一份");
    // GitHub Pages 的源目录是 main:/docs —— 那是第三份副本。以前只比 bench 与 _发布/web 两份，
    // 两份一起旧也绿，而真正对外的是 docs：体检页的十三档就是先在 docs 上缺了半个月没人发现。
    let docs = root.join("docs");
    if docs.is_dir() {
        for name in PAGES.iter().copied().chain(["index.html"].into_iter()) {
            let d = docs.join(name);
            if !d.is_file() {
                fails.push(format!("docs 里缺 {}", name));
                println!("  [缺失] {}（线上站点没有这一页）", name);
                continue;
            }
            let (hd, hb) = match (hash8(&d), hash8(&release.join(name))) {
                (Ok(hd), Ok(hb)) => (hd, hb),
                (Err(e), _) => {
                    fails.push(format!("docs 里 {} 读不了：{}", name, e));
                    println!("  [差] {} 读不了：{}", name, e);
                    continue;
                }
                // 发布包那边缺了这一页时不要说「不一致」，也不许直接崩：缺页单独报出来，
                // 第四节还会再报一次入口页，两处合起来能看清是哪一边缺。
                (_, Err(_)) => {
                    fails.push(format!("发布包里缺 {}", name));
                    println!("  [缺失] {}（发布包里没有，没法跟 docs 比）", name);
                    continue;
                }
            };
            if hd == hb {
                println!("  [一致] {:<20} {}", name, hd);
            } else {
                fails.push(format!("docs 与发布包不一致 {}", name));
                println!("  [不一致] {:<18} docs={}  发布={}", name, hd, hb);
            }
        }
    } else {
        println!("  没有 docs/ 目录（这个仓不靠它发站），跳过");
    }

    println!();
    println!("三、产品仓里的 bench_site 是不是同一份");
    // 第四份副本：记忆库产品把这几页放在 mnemo/bench_site，随产品分发。
    // 它一直是 0.30 时代（82 道 / 十档 / 74.4%），跟 docs 那次一样没人看。
    // 产品侧约定 index.html 就是评测器页（开始评测.ps1 打开的是评测器.html），所以 index 对评测器算对。
    let prod = root.parent().map(|p| p.join("repo").join("mnemo").join("bench_site"));
    match prod.filter(|p| p.is_dir()) {
        Some(dir) => {
            for name in PAGES {
                let d = dir.join(name);
                if !d.is_file() {
                    fails.push(format!("bench_site 里缺 {}", name));
                    println!("  [缺失] {}（产品仓没有这一页）", name);
                    continue;
                }
                let (hd, hb) = (hash8(&d)?, hash8(&release.join(name))?);
                if hd == hb {
                    println!("  [一致] {:<20} {}", name, hd);
                } else {
                    fails.push(format!("bench_site 与发布包不一致 {}", name));
                    println!("  [不一致] {:<18} bench_site={}  发布={}", name, hd, hb);
                }
            }
            let idx = dir.join("index.html");
            match (idx.is_file(), release.join("记忆库评测器.html").is_file()) {
                (true, true) => {
                    let (hi, hp) = (hash8(&idx)?, hash8(&release.join("记忆库评测器.html"))?);
                    if hi == hp {
                        println!("  [一致] {:<20} {}（产品侧 index 就是评测器）", "index.html", hi);
                    } else {
                        fails.push("bench_site 的 index.html 不是评测器那份".into());
                        println!("  [不一致] index.html = {}（该等于评测器 {}）", hi, hp);
                    }
                }
                (false, _) => {
                    fails.push("bench_site 里缺 index.html".into());
                    println!("  [缺失] index.html（产品仓没有）");
                }
                _ => {}
            }
        }
        None => println!("  没找到 repo/mnemo/bench_site（换机器常见），跳过"),
    }

    println!();
    println!("四、发布包有没有入口页");
    let entry = release.join("index.html");
    if entry.is_file() {
        println!("  [有] index.html {}", hash8(&entry)?);
    } else {
        fails.push("发布包没有 index.html".into());
        println!("  [缺] 没有 index.html");
    }

    println!();
    println!("五、脚本语法");
    match (skip_node, node_path()) {
        (false, Some(node)) => {
            println!("  用 {} 检查", node.file_name().unwrap_or_default().to_string_lossy());
            // 目录名带序号：同一个进程里两个 `pages` 并行跑（比如 cargo test 的多个测试）
            // 时，共用 `benchjs_<pid>` 会互相 remove_dir_all，对方正要写的 sN.js 就没了。
            let seq = TMP_SEQ.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
            let tmp = std::env::temp_dir().join(format!("benchjs_{}_{}", std::process::id(), seq));
            fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;
            let mut total = 0usize;
            let mut bad = 0usize;
            for name in PAGES {
                let p = release.join(name);
                if !p.is_file() {
                    continue;
                }
                let html = fs::read_to_string(&p).map_err(|e| format!("{}：{}", p.display(), e))?;
                let parts = scripts_of(&html);
                println!("  {} → {} 段脚本", name, parts.len());
                for (i, body) in parts.iter().enumerate() {
                    total += 1;
                    let js = tmp.join(format!("s{}.js", i));
                    fs::write(&js, body).map_err(|e| e.to_string())?;
                    let out = Command::new(&node)
                        .arg("--check")
                        .arg(&js)
                        .output()
                        .map_err(|e| format!("跑不了 node：{}", e))?;
                    if !out.status.success() {
                        bad += 1;
                        println!("    第 {} 段语法错：", i);
                        let msg = String::from_utf8_lossy(&out.stderr);
                        let msg = if msg.trim().is_empty() { String::from_utf8_lossy(&out.stdout).to_string() } else { msg.to_string() };
                        println!("{}", msg.trim().chars().take(600).collect::<String>());
                    }
                }
            }
            let _ = fs::remove_dir_all(&tmp);
            if bad > 0 {
                fails.push(format!("{} 段脚本语法错", bad));
            }
            println!("  共 {} 段，失败 {} 段", total, bad);
        }
        _ => {
            println!("  这台机器没有 node（或要求跳过），语法检查跳过——页面本身不受影响，只是没验过");
        }
    }

    println!();
    println!("{}", "=".repeat(46));
    Ok(fails)
}

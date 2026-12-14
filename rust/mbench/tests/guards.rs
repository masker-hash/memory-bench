//! 守卫的反证：把包里的东西改坏，`selfcheck` 必须当场报出来。
//!
//! 为什么要有它：`selfcheck` 57 项、`preflight` 22 项这些检查器，过去只有「我手工改坏一次、看一眼」
//! 的验证，不可复现。这里把 `bench/_发布` 整份复制到临时目录，改坏一处，断言它红——
//! 而且断言错误信息点到那件事，不是「碰巧别的地方也红」。
//!
//! 只做能在临时目录里独立跑通的检查（`selfcheck` 支持指定目录，这正是它好测的原因）。

use std::path::{Path, PathBuf};

fn repo() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

fn copy_dir(src: &Path, dst: &Path) {
    std::fs::create_dir_all(dst).unwrap();
    for e in std::fs::read_dir(src).unwrap() {
        let e = e.unwrap();
        let to = dst.join(e.file_name());
        if e.file_type().unwrap().is_dir() {
            copy_dir(&e.path(), &to);
        } else {
            std::fs::copy(e.path(), &to).unwrap();
        }
    }
}

fn staged(tag: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("mb_guard_{}_{}", tag, std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    copy_dir(&repo().join("bench").join("_发布"), &d);
    d
}

#[test]
fn 包里少一行探针自检必须报出来() {
    let d = staged("probe");
    let p = d.join("v2").join("absent_probes.jsonl");
    let t = std::fs::read_to_string(&p).unwrap();
    let mut lines: Vec<&str> = t.lines().collect();
    assert!(lines.len() >= 2, "探针文件本来就没几行");
    lines.pop();
    std::fs::write(&p, lines.join("\n") + "\n").unwrap();

    let r = mbench::selfcheck::run(Some(d.to_str().unwrap())).expect("selfcheck 跑不起来");
    let all = r.bad.join(" | ");
    assert!(!r.bad.is_empty(), "少了一行居然全过");
    // bad 里只存项名，具体说明（「探针文件 23 行，应为 24 行」）打在 stdout 上，这里就对项名
    assert!(
        all.contains("加测探针题目随包发"),
        "报错没点到探针那一项：{}",
        all
    );
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn 包内清单的项数被改小必须报出来() {
    let d = staged("count");
    let p = d.join("README.md");
    let t = std::fs::read_to_string(&p).unwrap();

    // 从 README 里读出「包内 N 项」，再把这个数改小一位——不写死 57，项数变了测试也跟得上
    let key = "包内 ";
    let i = t.find(key).expect("README 里没有「包内 N 项」");
    let rest = &t[i + key.len()..];
    let num: String = rest.chars().take_while(|c| c.is_ascii_digit()).collect();
    let n: u32 = num.parse().expect("「包内」后面不是数字");
    let from = format!("包内 {} 项", n);
    let to = format!("包内 {} 项", n - 1);
    assert!(t.contains(&from), "找不着「{}」", from);
    std::fs::write(&p, t.replace(&from, &to)).unwrap();

    let r = mbench::selfcheck::run(Some(d.to_str().unwrap())).expect("selfcheck 跑不起来");
    let all = r.bad.join(" | ");
    assert!(!r.bad.is_empty(), "项数改小了居然全过");
    assert!(
        all.contains("README 的自检项数"),
        "报错没点到「README 的自检项数」：{}",
        all
    );
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn 干净副本必须全过() {
    // 对照：如果不复制、不改坏就已经红了，上面两项的「红」就说明不了任何事
    let d = staged("clean");
    let r = mbench::selfcheck::run(Some(d.to_str().unwrap())).expect("selfcheck 跑不起来");
    assert!(
        r.bad.is_empty(),
        "干净副本自己就红了，反证失去意义：{}",
        r.bad.join(" | ")
    );
    let _ = std::fs::remove_dir_all(&d);
}

// ────────── audit（37 项）的反证 ──────────
// audit 的数据是编译进二进制的，但 `run_data` 收参数，所以这里能喂一份改坏的数据，
// 断言它红在对的那一项——不必造目录树，也不必改源码。

fn bank_file(name: &str) -> String {
    std::fs::read_to_string(repo().join("bench").join("v2").join(name)).unwrap()
}

fn audit(q: &str, n: &str, c: &str) -> Vec<String> {
    mbench::audit::run_data(q, n, c)
        .expect("audit 跑不起来")
        .bad
}

fn audit_bad(q: &str) -> Vec<String> {
    audit(q, &bank_file("questions_absent.jsonl"), &bank_file("corpus.jsonl"))
}

#[test]
fn 体检_原样数据必须全过() {
    let bad = audit_bad(&bank_file("questions.jsonl"));
    assert!(bad.is_empty(), "原样数据就红了，后面几项反证失去意义：{}", bad.join(" | "));
}

#[test]
fn 体检_多一道题必须报出来() {
    let q = bank_file("questions.jsonl");
    let first = q.lines().next().expect("题库是空的");
    let bad_q = format!("{}\n{}", first, q); // 把第一行复制到最前面
    let bad = audit_bad(&bad_q);
    assert!(bad.iter().any(|x| x == "真题 100 道"), "多了一道题没报：{:?}", bad);
}

#[test]
fn 体检_答案指向不存在的语料必须报出来() {
    let q = bank_file("questions.jsonl");
    let key = "\"gold\": [\"";
    let i = q.find(key).expect("题库里找不到 gold") + key.len();
    let id: String = q[i..].chars().take_while(|c| *c != '"').collect();
    assert!(!id.is_empty(), "gold 第一项是空的");
    let from = format!("{}{}\"", key, id);
    let to = format!("{}m9999\"", key);
    let bad_q = q.replacen(&from, &to, 1);
    assert_ne!(bad_q, q, "没改成");
    let bad = audit_bad(&bad_q);
    assert!(
        bad.iter().any(|x| x == "每道真题的答案 id 都在语料里"),
        "答案指向不存在的语料没报：{:?}",
        bad
    );
}

#[test]
fn 体检_两句一样的问句必须报出来() {
    let q = bank_file("questions.jsonl");
    let key = "\"q\": \"";
    let mut it = q.match_indices(key);
    let (p1, _) = it.next().expect("题库里找不到 q");
    let (p2, _) = it.next().expect("只有一处 q");
    let get = |p: usize| -> String { q[p + key.len()..].chars().take_while(|c| *c != '"').collect() };
    let q1 = get(p1);
    let q2 = get(p2);
    assert_ne!(q1, q2, "前两道题的问句本来就一样");
    let bad_q = q.replacen(&format!("{}{}\"", key, q2), &format!("{}{}\"", key, q1), 1);
    assert_ne!(bad_q, q, "没改成");
    let bad = audit_bad(&bad_q);
    assert!(
        bad.iter().any(|x| x == "没有两句一模一样的问句"),
        "重复问句没报：{:?}",
        bad
    );
}

// ────────── preflight（22 项）的反证 ──────────
// preflight 读整个仓（find_root）外加一个「解包目录」。这里把 `_发布` 复制一份当解包目录，
// 只断言「包侧」两项会红：
//   - 包内塞一个带 holdout 字样的文件；
//   - 包内塞一个外部系统真名。
// 不拿「干净副本 bad 必须为空」做对照——preflight 有一项要靠 current_exe 起 selfcheck，
// 在 cargo test 里 current_exe 是测试二进制，那一项本来就红。所以对照只对目标项做。

fn 含真名文本() -> String {
    // 跟 preflight 的 FORBIDDEN 一样不把真名写进源码
    let w = String::from_utf8(vec![113u8, 119, 101, 110]).expect("字节不是 UTF-8");
    format!("看过 {} 的评测", w)
}

#[test]
fn 总检_包内塞了_holdout_必须报出来() {
    let clean = staged("pf_clean");
    let dirty = staged("pf_holdout");
    std::fs::write(dirty.join("holdout_extra.jsonl"), "{\"id\":\"H01\"}\n").unwrap();

    let c = mbench::preflight::run(None, Some(clean.to_str().unwrap().to_string()))
        .expect("preflight 跑不起来");
    assert!(
        !c.bad.iter().any(|x| x.contains("holdout")),
        "干净副本就报了 holdout，这条反证失去意义：{:?}",
        c.bad
    );

    let d = mbench::preflight::run(None, Some(dirty.to_str().unwrap().to_string()))
        .expect("preflight 跑不起来");
    assert!(
        d.bad.iter().any(|x| x.contains("holdout")),
        "塞了 holdout 没报：{:?}",
        d.bad
    );
    let _ = std::fs::remove_dir_all(&clean);
    let _ = std::fs::remove_dir_all(&dirty);
}

#[test]
fn 总检_包内出现外部系统真名必须报出来() {
    let dirty = staged("pf_name");
    std::fs::write(dirty.join("notes.txt"), 含真名文本()).unwrap();

    let d = mbench::preflight::run(None, Some(dirty.to_str().unwrap().to_string()))
        .expect("preflight 跑不起来");
    assert!(
        d.bad.iter().any(|x| x.contains("真名")),
        "包里的真名没报：{:?}",
        d.bad
    );
    let _ = std::fs::remove_dir_all(&dirty);
}

// ────────── pages（四处同源 + 入口页）的反证 ──────────
// `pages` 读仓里四份副本，所以这里造一份「假仓」：只放它真正看的那几样
// （bench 六页、bench/_发布/web 一整套、docs 一份）。产品仓那条路径在临时目录里
// 天然不存在，会自动跳过，不影响断言。

fn tmp_root(tag: &str) -> PathBuf {
    let d = std::env::temp_dir().join(format!("mb_guard_{}_{}", tag, std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    std::fs::create_dir_all(&d).unwrap();
    d
}

fn pages_root(tag: &str) -> PathBuf {
    let d = tmp_root(tag);
    let r = repo();
    let bench = r.join("bench");
    let web = bench.join("_发布").join("web");
    std::fs::create_dir_all(d.join("bench")).unwrap();
    for n in mbench::pages::PAGES {
        std::fs::copy(bench.join(n), d.join("bench").join(n)).unwrap();
    }
    copy_dir(&web, &d.join("bench").join("_发布").join("web"));
    copy_dir(&web, &d.join("docs"));
    d
}

#[test]
fn 页面_干净假仓必须全过() {
    let d = pages_root("pg_clean");
    let fails = mbench::pages::run_at(&d, true).expect("pages 跑不起来");
    assert!(fails.is_empty(), "干净假仓就红了，后面几项反证失去意义：{:?}", fails);
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn 页面_两份副本不一致必须报出来() {
    let d = pages_root("pg_hash");
    let p = d.join("bench").join("记忆库评测器.html");
    let mut t = std::fs::read_to_string(&p).unwrap();
    t.push_str("\n<!-- 只改 bench 这一份 -->\n");
    std::fs::write(&p, t).unwrap();

    let fails = mbench::pages::run_at(&d, true).expect("pages 跑不起来");
    assert!(
        fails.iter().any(|x| x == "不一致 记忆库评测器.html"),
        "两份副本不一致没报，或没点到那一页：{:?}",
        fails
    );
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn 页面_线上站点缺一页必须报出来() {
    let d = pages_root("pg_docs");
    std::fs::remove_file(d.join("docs").join("体检报告.html")).unwrap();

    let fails = mbench::pages::run_at(&d, true).expect("pages 跑不起来");
    assert!(
        fails.iter().any(|x| x == "docs 里缺 体检报告.html"),
        "docs 缺页没报，或没点到那一页：{:?}",
        fails
    );
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn 页面_发布包缺入口页必须报出来() {
    let d = pages_root("pg_entry");
    std::fs::remove_file(d.join("bench").join("_发布").join("web").join("index.html")).unwrap();

    let fails = mbench::pages::run_at(&d, true).expect("pages 跑不起来");
    assert!(
        fails.iter().any(|x| x == "发布包没有 index.html"),
        "缺入口页没报：{:?}",
        fails
    );
    let _ = std::fs::remove_dir_all(&d);
}

// ────────── nums（数字核对 5 类）的反证 ──────────
// `nums` 读发布包的文档/页面、`tools/基准数字.json`、`bench/results` 的真跑结果、
// 根 `交接.md` 与 `发布/` 里最新那个 zip 的文件名。假仓把这五样都复制一份即可，
// 断言只对目标那一类做——不要求「别处也不红」之外的东西。

fn nums_root(tag: &str) -> PathBuf {
    let d = tmp_root(tag);
    let r = repo();
    copy_dir(&r.join("bench").join("_发布"), &d.join("bench").join("_发布"));
    copy_dir(&r.join("bench").join("results"), &d.join("bench").join("results"));
    copy_dir(&r.join("tools"), &d.join("tools"));
    std::fs::copy(r.join("交接.md"), d.join("交接.md")).unwrap();
    // 第五类（单测条数）要四处交叉比：claims.json 当真源，另外三处是文档与工作流
    std::fs::copy(r.join("bench").join("claims.json"), d.join("bench").join("claims.json")).unwrap();
    copy_dir(&r.join("docs"), &d.join("docs"));
    copy_dir(&r.join(".github").join("workflows"), &d.join(".github").join("workflows"));
    std::fs::create_dir_all(d.join("rust").join("mbench")).unwrap();
    std::fs::copy(
        r.join("rust").join("mbench").join("README.md"),
        d.join("rust").join("mbench").join("README.md"),
    )
    .unwrap();
    // 第六类要数源码里的 #[test]，假仓也得有一份 src
    copy_dir(&r.join("rust").join("mbench").join("src"), &d.join("rust").join("mbench").join("src"));
    copy_dir(&r.join("rust").join("mbench").join("tests"), &d.join("rust").join("mbench").join("tests"));
    // 发布/ 整目录在 .gitignore 里（zip 与本机解压副本都不入库），CI 上根本没有。
    // 所以这里按「有就复制、没有就跳过」来办：nums 只在有包时才核包版本，缺包不影响其余四类。
    let mut zips: Vec<PathBuf> = std::fs::read_dir(r.join("发布"))
        .map(|rd| {
            rd.flatten()
                .map(|e| e.path())
                .filter(|p| p.extension().map(|x| x == "zip").unwrap_or(false))
                .collect()
        })
        .unwrap_or_default();
    zips.sort();
    if let Some(last) = zips.pop() {
        std::fs::create_dir_all(d.join("发布")).unwrap();
        std::fs::copy(&last, d.join("发布").join(last.file_name().unwrap())).unwrap();
    }
    d
}

/// 把一行里第一个百分数换成 `to`（「65.0%」→「60.0%」这种），只动数字不动格式
fn 改百分数(line: &str, to: &str) -> String {
    let p = line.find('%').expect("这一行里没有 %");
    let b = line.as_bytes();
    let mut s = p;
    while s > 0 && (b[s - 1].is_ascii_digit() || b[s - 1] == b'.') {
        s -= 1;
    }
    format!("{}{}%{}", &line[..s], to, &line[p + 1..])
}

#[test]
fn 数字核对_干净假仓必须七类全过() {
    let d = nums_root("nums_clean");
    let rep = mbench::nums::run_at(&d, None).expect("nums 跑不起来");
    assert!(
        rep.bad.is_empty(),
        "干净假仓就红了，后面几项反证失去意义：{}",
        rep.bad.join(" | ")
    );
    assert_eq!(rep.ok.len(), 7, "通过类别数不对：{:?}", rep.ok);
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn 数字核对_源码里多一条测试而台账没改必须报出来() {
    let d = nums_root("nums_src");
    // 往 src 里塞一个只有 #[test] 的空文件：源码 55 条，C-010 还是 54
    std::fs::write(
        d.join("rust").join("mbench").join("src").join("多出来一条.rs"),
        "#[test]
fn 多出来的一条() {}
",
    )
    .unwrap();

    let rep = mbench::nums::run_at(&d, None).expect("nums 跑不起来");
    let all = rep.bad.join(" | ");
    // 数字不写死：真源是多少就报多少（第八十三节那条教训）
    assert!(
        all.contains("条 #[test]") && all.contains("C-010"),
        "源码条数与台账不齐没报，或没说清差在哪：{:?}",
        rep.bad
    );
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn 数字核对_README_成绩被改写必须报出来() {
    let d = nums_root("nums_score");
    let p = d.join("bench").join("_发布").join("README.md");
    let t = std::fs::read_to_string(&p).unwrap();
    let line = t
        .lines()
        .find(|l| l.contains("第一名命中（@1）"))
        .expect("README 里没有 @1 那一行")
        .to_string();
    let bad_line = 改百分数(&line, "60.0");
    assert_ne!(bad_line, line, "没改成");
    std::fs::write(&p, t.replace(&line, &bad_line)).unwrap();

    let rep = mbench::nums::run_at(&d, None).expect("nums 跑不起来");
    let all = rep.bad.join(" | ");
    assert!(
        all.contains("README 成绩块漂移") && all.contains("@1"),
        "成绩被改写没报，或没点到 @1：{:?}",
        rep.bad
    );
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn 数字核对_文档里冒出一个不在册的指纹必须报出来() {
    let d = nums_root("nums_fp");
    let p = d.join("bench").join("_发布").join("发布说明.md");
    let mut t = std::fs::read_to_string(&p).unwrap();
    t.push_str("\n指纹 0123456789abcdef 是随手写的\n");
    std::fs::write(&p, t).unwrap();

    let rep = mbench::nums::run_at(&d, None).expect("nums 跑不起来");
    let all = rep.bad.join(" | ");
    assert!(all.contains("不在册的指纹"), "不在册的指纹没报：{:?}", rep.bad);
    assert!(
        all.contains("0123456789abcdef"),
        "报错没点出那个指纹：{:?}",
        rep.bad
    );
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn 数字核对_单测条数与台账不齐必须报出来() {
    let d = nums_root("nums_tests");
    let p = d.join("rust").join("mbench").join("README.md");
    let t = std::fs::read_to_string(&p).unwrap();
    // 条数从 README 自己那行读出来，不写死在测试里：写死过一次，加单测就跟着红
    let line = t
        .lines()
        .find(|l| l.contains("cargo test --release"))
        .expect("README 里没有 cargo test 那行");
    let n: u32 = line
        .split("# ")
        .nth(1)
        .and_then(|s| s.split(" 项").next())
        .and_then(|x| x.trim().parse().ok())
        .expect("那行里没解析出「# N 项」");
    let wrong = n.saturating_sub(3);
    let bad = t.replacen(
        &format!("# {} 项", n),
        &format!("# {} 项", wrong),
        1,
    );
    assert_ne!(bad, t, "README 里没找到那处条数，没改成");
    std::fs::write(&p, bad).unwrap();

    let rep = mbench::nums::run_at(&d, None).expect("nums 跑不起来");
    let all = rep.bad.join(" | ");
    assert!(
        all.contains(&format!("写 {} 项", wrong)) && all.contains("C-010"),
        "单测条数与台账不齐没报，或没点出 {}：{:?}",
        wrong,
        rep.bad
    );
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn 数字核对_旧数没交代是旧的必须报出来() {
    let d = nums_root("nums_stale");
    let p = d.join("bench").join("_发布").join("提交成绩.md");
    std::fs::write(&p, "78 道真题全部通过\n").unwrap();

    let rep = mbench::nums::run_at(&d, None).expect("nums 跑不起来");
    let all = rep.bad.join(" | ");
    assert!(
        all.contains("提到旧口径") && all.contains("78道"),
        "旧数没交代是旧的，没报，或没点出 78道：{:?}",
        rep.bad
    );
    let _ = std::fs::remove_dir_all(&d);
}

// ---- 清单页（emit-list --check）----
// 这条以前只活在 main.rs 里，测不到；清单页落后两个版本就是这个后果（0.45 那版）。

fn emit_root(tag: &str) -> (PathBuf, PathBuf) {
    let d = std::env::temp_dir().join(format!("mb_emit_{}_{}", tag, std::process::id()));
    let _ = std::fs::remove_dir_all(&d);
    let web = d.join("bench").join("_发布").join("web");
    std::fs::create_dir_all(&web).unwrap();
    std::fs::create_dir_all(d.join("bench")).unwrap();
    let tmpl = repo().join("bench").join("_发布").join("web").join("题库清单.html");
    let html = mbench::list_page::build(&std::fs::read_to_string(&tmpl).unwrap());
    std::fs::write(web.join("题库清单.html"), &html).unwrap();
    std::fs::write(d.join("bench").join("题库清单.html"), &html).unwrap();
    (d, tmpl)
}

#[test]
fn 清单页_干净副本必须全过() {
    let (d, tmpl) = emit_root("clean");
    let (ok, bad) = mbench::list_page::check_at(&d, &tmpl).expect("清单页比对跑不起来");
    assert!(bad.is_empty(), "{:?}", bad);
    assert_eq!(ok.len(), 2, "两处副本都该通过：{:?}", ok);
    let _ = std::fs::remove_dir_all(&d);
}

#[test]
fn 清单页_两份副本不一致必须报出来() {
    let (d, tmpl) = emit_root("bad");
    let p = d.join("bench").join("题库清单.html");
    let mut t = std::fs::read_to_string(&p).unwrap();
    t.push_str("<!-- 落后两个版本 -->");
    std::fs::write(&p, t).unwrap();

    let (_, bad) = mbench::list_page::check_at(&d, &tmpl).expect("清单页比对跑不起来");
    assert_eq!(bad.len(), 1, "{:?}", bad);
    assert!(bad[0].contains("bench/题库清单.html"), "没点出是哪一处：{}", bad[0]);
    let _ = std::fs::remove_dir_all(&d);
}

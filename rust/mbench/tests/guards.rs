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

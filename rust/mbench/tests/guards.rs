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

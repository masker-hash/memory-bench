//! 页面那一层没有对拍手段，只能自己给自己一条守卫：把评测器页里「排序质量」那块抽出来，
//! 用 node 喂假数据跑三例（缺字段要说缺、带齐要照抄、只带一个不许补算），顺带查它有没有真的接进卡片。
//!
//! 这条测试会起 `node` 子进程——`mbench pages` 本来就靠 node 做脚本语法检查，
//! 所以「跑单测的机器上有 node」不是新增前提。

use std::path::{Path, PathBuf};
use std::process::Command;

fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
}

#[test]
fn 页面的排序质量块必须照抄且缺字段要说缺() {
    let page = root().join("bench/_发布/web/记忆库评测器.html");
    let harness = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/page_ndcg.js");
    assert!(page.exists(), "找不到评测器页：{}", page.display());

    let out = Command::new("node")
        .arg(&harness)
        .arg(&page)
        .output()
        .expect("起不来 node——页面这块的守卫要它；`mbench pages` 也要 node，请先装上");
    let stdout = String::from_utf8_lossy(&out.stdout);
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(
        out.status.success(),
        "页面排序质量块的自检没过：{}\n{}",
        stdout.trim(),
        stderr.trim()
    );
    assert!(
        stdout.contains("ok"),
        "自检应该以 ok 收尾，实得：{}",
        stdout.trim()
    );
}
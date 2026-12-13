//! 金标准：指纹必须对得上公认值；判分必须和旧 Python 脚本给出同一组数字。
//! 这两条是「Rust 版能不能替代 Python 版」的唯一凭据——跑 `cargo test` 就知道。

use serde_json::Value;
use std::process::Command;

fn exe() -> std::path::PathBuf {
    // 测试里直接调同一份库函数，不依赖外部二进制；需要端到端时再用 env!("CARGO_BIN_EXE")
    std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"))
}

#[test]
fn 指纹对得上公认值() {
    use mbench::bank;
    let qs = bank::questions();
    let ng = bank::absents();
    assert_eq!(qs.len(), 100, "真题应是 100 道");
    assert_eq!(ng.len(), 14, "假题应是 14 道");
    assert_eq!(bank::corpus_n(), 118, "语料应是 118 条");
    assert_eq!(bank::content_fingerprint(&qs, &ng), bank::CONTENT_FP);
    assert_eq!(bank::fingerprint(&qs, &ng), bank::FP_114);
    assert_eq!(bank::fingerprint(&qs, &[]), bank::FP_100);
    assert_eq!(bank::fingerprint(&bank::pick_qset(&qs, 92).unwrap(), &[]), bank::FP_92);
    assert_eq!(bank::fingerprint(&bank::pick_qset(&qs, 92).unwrap(), &ng), bank::FP_106);
    assert_eq!(bank::fingerprint(&bank::pick_qset(&qs, 62).unwrap(), &[]), bank::FP_62);
    assert_eq!(bank::corpus_fingerprint(), bank::FP_CORPUS);
}

#[test]
fn 分档分布就是文档里那组数() {
    use mbench::bank;
    let qs = bank::questions();
    let want = [
        ("fact", 9),
        ("alias", 8),
        ("hard", 8),
        ("superseded", 7),
        ("scope", 5),
        ("pref", 8),
        ("event", 8),
        ("time", 14),
        ("multi", 12),
        ("longdoc", 6),
        ("count", 3),
        ("expire", 6),
        ("conflict", 6),
    ];
    for (b, n) in want {
        let got = qs.iter().filter(|q| q.band == b).count();
        assert_eq!(got, n, "{} 档题数不对", b);
    }
    assert_eq!(qs.len(), want.iter().map(|(_, n)| n).sum::<usize>());
}

#[test]
fn 一百题真跑的成绩能复现() {
    use mbench::bank;
    use mbench::score;
    // 0.51 定稿那次 100 题真跑的结果（bench/results/v51_draft_100.json）
    let p = exe().join("../../bench/results/v51_draft_100.json");
    let Ok(txt) = std::fs::read_to_string(&p) else {
        eprintln!("跳过：本机没有 {}（结果文件不进包，属正常）", p.display());
        return;
    };
    let answers = score::load_answers(&txt).unwrap();
    let qs = bank::questions();
    let ng = bank::absents();
    let r = score::grade(&qs, &ng, &answers, 100).unwrap();
    assert_eq!(r["n"].as_u64(), Some(100));
    assert_eq!(r["hit"].as_u64(), Some(65), "@1 应命中 65 道");
    assert_eq!(r["at1"].as_f64(), Some(65.0));
    assert_eq!(r["at3"].as_f64(), Some(92.0));
    assert_eq!(r["at5"].as_f64(), Some(99.0));
    assert_eq!(r["multi_n"].as_u64(), Some(33));
    assert_eq!(r["multi_rate"].as_f64(), Some(72.7));
}

#[test]
fn 挑题规则跟老脚本一致() {
    use mbench::bank;
    let qs = bank::questions();
    assert_eq!(bank::pick_qset(&qs, 100).unwrap().len(), 100);
    assert_eq!(bank::pick_qset(&qs, 92).unwrap().len(), 92);
    assert_eq!(bank::pick_qset(&qs, 62).unwrap().len(), 62);
    assert_eq!(bank::pick_qset(&qs, 12).unwrap().len(), 12);
    assert!(bank::pick_qset(&qs, 99).is_err(), "不认识的题量必须报错，不能静默当全量");
}

#[test]
fn 成绩单结构与旧脚本一致() {
    use mbench::bank;
    use mbench::score;
    let qs = bank::questions();
    // 拿头两道真题现造答案：第一道把答案放第 1 位（该中），第二道放第 2 位（该算名次 2、@1 不中）
    let a = &qs[0];
    let b = &qs[1];
    let txt = format!(
        r#"[{{"id":"{}","top":["{}","zzz"]}},{{"id":"{}","top":["zzz","{}"]}}]"#,
        a.id, a.gold[0], b.id, b.gold[0]
    );
    let answers = score::load_answers(&txt).unwrap();
    let r = score::grade(&qs, &bank::absents(), &answers, 100).unwrap();
    assert_eq!(r["n"].as_u64(), Some(2));
    assert_eq!(r["hit"].as_u64(), Some(1));
    assert_eq!(r["at3"].as_f64(), Some(100.0), "两道都在前三条里");
    assert_eq!(r["ranks"][&a.id], Value::from(1));
    assert_eq!(r["ranks"][&b.id], Value::from(2));
}

#[test]
fn 页面数据就是内嵌那百道() {
    use mbench::bank;
    let qs = bank::questions();
    assert!(qs.iter().all(|q| !q.q.is_empty() && !q.id.is_empty()));
    assert!(qs.iter().any(|q| q.id == "C02" && q.band == "fact"), "C02 应已归回 fact");
}


//! 金标准：指纹必须对得上公认值；判分必须和旧 Python 脚本给出同一组数字。
//! 这两条是「Rust 版能不能替代 Python 版」的唯一凭据——跑 `cargo test` 就知道。

use serde_json::Value;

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
    // 0.52 那版 100 题真跑的结果（bench/results/v51_draft_100.json）
    let p = exe().join("../../bench/results/v52_100.json");
    let Ok(txt) = std::fs::read_to_string(&p) else {
        eprintln!("跳过：本机没有 {}（结果文件不进包，属正常）", p.display());
        return;
    };
    let answers = score::load_answers(&txt).unwrap();
    let qs = bank::questions();
    let ng = bank::absents();
    let r = score::grade(&qs, &ng, &answers, 100).unwrap();
    assert_eq!(r["n"].as_u64(), Some(100));
    assert_eq!(r["hit"].as_u64(), Some(70), "@1 应命中 70 道");
    assert_eq!(r["at1"].as_f64(), Some(70.0));
    assert_eq!(r["at3"].as_f64(), Some(94.0));
    assert_eq!(r["at5"].as_f64(), Some(99.0));
    assert_eq!(r["multi_n"].as_u64(), Some(36));
    assert_eq!(r["multi_rate"].as_f64(), Some(75.0));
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

#[test]
fn 施工单与实测逐列对得上() {
    // 表是人手抄的，跑分和分差是机器出的；这条守的是「手抄的数不许悄悄漂掉」。
    // 仓库里没有 docs 或 results（比如拿包里那份跑测试）就跳过，不算失败。
    let root = exe().join("../..");
    let doc = root.join("docs/失手规格.md");
    let res = root.join("bench/results/v51_100.json");
    let gaps = root.join("bench/results/v51_100_gaps.json");
    for p in [&doc, &res, &gaps] {
        if !p.exists() {
            eprintln!("跳过：本机没有 {}", p.display());
            return;
        }
    }
    let r = mbench::spec::check(&doc, &res, &gaps).expect("对账本身没跑起来");
    assert!(r.bad.is_empty(), "施工单对不上：{:#?}", r.bad);
    assert_eq!(r.rows, 33, "施工单应是 33 行");
    assert_eq!(r.gaps, 33, "能取到分差的应是 33 道");
    assert_eq!(r.no_rel.len(), 1, "另有 1 道（CF02）金标不在返回里、取不到分数");
    // 12 档（pref 档没有近失），按档合计 33
    assert_eq!(r.by_cn.iter().map(|(_, n)| n).sum::<usize>(), 33);
    assert_eq!(r.by_cn.len(), 12, "施工单只覆盖 12 档，pref 档没有近失");
}

#[test]
fn 施工单被改坏时必须报出来() {
    // 反向验证：把一行「差多少」从 5.3% 改成 6.3%，对账必须红。
    let root = exe().join("../..");
    let res = root.join("bench/results/v51_100.json");
    let gaps = root.join("bench/results/v51_100_gaps.json");
    if !res.exists() || !gaps.exists() {
        eprintln!("跳过：本机没有 results");
        return;
    }
    let txt = std::fs::read_to_string(root.join("docs/失手规格.md")).unwrap();
    let broken = txt.replace("| 2 | 5.3% |", "| 2 | 6.3% |");
    assert_ne!(txt, broken, "样例行没找到，测试得跟着表改");
    let tmp = std::env::temp_dir().join("mbench_spec_broken.md");
    std::fs::write(&tmp, broken).unwrap();
    let r = mbench::spec::check(&tmp, &res, &gaps).unwrap();
    let _ = std::fs::remove_file(&tmp);
    assert_eq!(r.bad.len(), 1, "应该正好一处对不上：{:#?}", r.bad);
    assert!(r.bad[0].contains("S04"), "报的应该是 S04：{}", r.bad[0]);
}


#[test]
fn 两次结果对比的账能对上() {
    // 拿真实两份：离线混合基线（55.0%）与我们真跑（65.0%）。救 17 丢 7 净 +10 必须自洽。
    let root = exe().join("../..");
    let a = root.join("bench/results/v51_hybrid_100.json");
    let b = root.join("bench/results/v51_100.json");
    for p in [&a, &b] {
        if !p.exists() {
            eprintln!("跳过：本机没有 {}", p.display());
            return;
        }
    }
    let read = |p: &std::path::Path| -> Vec<(String, i64)> {
        let txt = std::fs::read_to_string(p).unwrap();
        let v: Value = serde_json::from_str(&txt).unwrap();
        let d = v["detail"].as_object().unwrap().values().find(|x| x.is_array()).unwrap();
        d.as_array()
            .unwrap()
            .iter()
            .map(|e| {
                (
                    e["id"].as_str().unwrap().to_string(),
                    e["rank"].as_i64().unwrap_or(-1),
                )
            })
            .collect()
    };
    let c = mbench::diff::compare(&read(&a), &read(&b));
    assert_eq!(c.sa.n, 100);
    assert_eq!(c.sb.n, 100);
    assert_eq!(c.sa.h1, 55, "离线混合基线第一名应是 55");
    assert_eq!(c.sb.h1, 65, "我们真跑第一名应是 65");
    assert_eq!(c.saved.len(), 17, "救回 17 道");
    assert_eq!(c.lost.len(), 7, "丢掉 7 道");
    // 净变化必须正好等于两个第一名命中数之差，否则就是算错了
    assert_eq!(c.sb.h1 as i64 - c.sa.h1 as i64, c.saved.len() as i64 - c.lost.len() as i64);
    assert!(c.only_a.is_empty() && c.only_b.is_empty(), "两份应是同一批 100 题");
}

#[test]
fn 同一份结果自比自必须全是零() {
    let root = exe().join("../..");
    let p = root.join("bench/results/v51_100.json");
    if !p.exists() {
        eprintln!("跳过：本机没有 {}", p.display());
        return;
    }
    let txt = std::fs::read_to_string(&p).unwrap();
    let v: Value = serde_json::from_str(&txt).unwrap();
    let d = v["detail"].as_object().unwrap().values().find(|x| x.is_array()).unwrap();
    let rs: Vec<(String, i64)> = d
        .as_array()
        .unwrap()
        .iter()
        .map(|e| (e["id"].as_str().unwrap().to_string(), e["rank"].as_i64().unwrap_or(-1)))
        .collect();
    let c = mbench::diff::compare(&rs, &rs);
    assert!(c.saved.is_empty() && c.lost.is_empty() && c.moved.is_empty());
    assert_eq!(c.sa.h1, c.sb.h1);
    assert!((c.sa.mrr - c.sb.mrr).abs() < 1e-12);
    // 哨兵值不算命中：rank 99 不许被当成「第 99 名」混进 MRR
    assert!(c.sa.mrr <= 1.0);
}

#[test]
fn 结论台账能对上结果文件() {
    // 台账（bench/claims.json）里每一条 active 都要当场复算：分数从原始结果重跑、
    // 行数量真文件、比例验算术、作废的写明原因。这里不重复那些判定，只把它接进
    // `cargo test`——改错一个数，这条先红。
    let code = mbench::claims::run(&[]).expect("台账跑不起来");
    assert_eq!(code, 0, "台账里有对外说法与结果文件不一致，跑 mbench claims 看明细");
}

// ---- 用法行 ----
// 新加一个子命令，dispatch 里加了、用法行忘了写，等于没人知道它存在。
// 这条直接读 `src/main.rs`：把 `Some("x") =>` 的名单和用法行里逐个列的名字比。

#[test]
fn 用法行要把每个子命令都列上() {
    let src = std::fs::read_to_string(exe().join("src").join("main.rs")).unwrap();
    let mut dispatched: Vec<String> = Vec::new();
    for line in src.lines() {
        let t = line.trim();
        if let Some(rest) = t.strip_prefix("Some(\"") {
            if let Some(i) = rest.find("\")") {
                dispatched.push(rest[..i].to_string());
            }
        }
    }
    assert!(dispatched.len() >= 15, "子命令数不对：{}", dispatched.len());

    let from = src.find("用法（").expect("main.rs 里没有用法行");
    let mut listed: Vec<String> = Vec::new();
    let mut started = false;
    for line in src[from..].lines() {
        let t = line.trim();
        if !started {
            if t.starts_with("println!(\"  ") {
                started = true;
            } else {
                continue;
            }
        }
        if !t.starts_with("println!(\"  ") {
            break;
        }
        let s = &t["println!(\"  ".len()..];
        listed.push(s.split_whitespace().next().unwrap_or("").to_string());
    }

    for c in &dispatched {
        assert!(
            listed.iter().any(|x| x == c),
            "子命令 {} 在 dispatch 里有、用法行里没列",
            c
        );
    }
    assert_eq!(
        listed.len(),
        dispatched.len(),
        "用法行列了 {} 个、dispatch 有 {} 个：{:?}",
        listed.len(),
        dispatched.len(),
        listed
    );
}

/// docs/字面唯一.md 那张三档表是对外说法的一部分（70% 要拆成 63.2/65.9/68.8 说）。
/// 以前那三行只能靠「当时手跑过」撑着；这条把它们钉在 0.52 那份结果文件上。
#[test]
fn 严口径三档就是文档里那三个数() {
    use mbench::unique;
    let root = exe().join("../..");
    let res = root.join("bench/results/v52_100.json");
    if !res.exists() {
        eprintln!("跳过：本机没有 {}", res.display());
        return;
    }
    let path = res.to_str().unwrap();
    let hit = unique::hit_ids(path).expect("结果文件里读不出命中题号");
    let rows = unique::analyse(3, 6, &hit);
    // (剔题线, 有独占的题数, 其中命中, 剔掉后剩几道, 剔掉后的 @1)
    let want = [(3usize, 24, 22, 76, 63.2f64), (4, 12, 12, 88, 65.9), (5, 4, 4, 96, 68.8)];
    for (min, n, nhit, kept, rate) in want {
        let d = unique::split_drop(&rows, &hit, min);
        assert_eq!((d.n, d.hit, d.kept), (n, nhit, kept), "≥{} 字那档的道数对不上", min);
        assert_eq!(n + kept, 100, "≥{} 字那档剔掉前后应正好 100 道", min);
        assert!(
            (d.rate() - rate).abs() < 0.05,
            "≥{} 字那档剔掉后应是 {:.1}%，实得 {:.1}%",
            min, rate, d.rate()
        );
    }
}

/// `fp --rust` 打印的块必须能原样贴回 bank.rs：每行都要在源码里找得到。
/// 反过来也说明「源码里的常量就是现算出来的」，手抄抄错的串会在这里暴露。
#[test]
fn 指纹块打印出来能原样贴回源码() {
    use mbench::bank;
    let src = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/src/bank.rs")).unwrap();
    let block = bank::fp_block();
    let mut n = 0;
    for line in block.lines() {
        if !line.starts_with("pub const") {
            continue;
        }
        n += 1;
        assert!(src.contains(line), "源码里找不到这行，说明常量与题库不一致：{}", line);
    }
    assert_eq!(n, 7, "七条指纹一条都不能少");
}

/// 反证：成绩单是「程序写出去、别人拿去核」的文件，它带头的那行版本标签必须跟着常量走。
/// 写死过一次：0.52、0.53 两版都发着「2026-12-14 0.51」，而包内 收分.py 正拿这行卡版本——
/// 等于用 0.53 判分器导出的成绩单会被自己的收分脚本按旧版本退件。这条测试就是那个缺的守门人。
#[test]
fn 成绩单带着版本标签和排序质量() {
    use std::process::Command;
    let bin = env!("CARGO_BIN_EXE_mbench");
    let dir = std::env::temp_dir().join(format!("mb_sheet_{}", std::process::id()));
    let _ = std::fs::remove_dir_all(&dir);
    std::fs::create_dir_all(&dir).unwrap();
    let ans = dir.join("answers.jsonl");
    let out = dir.join("sheet.json");
    let qs = mbench::bank::questions();
    let mut txt = String::new();
    for q in qs.iter().take(2) {
        txt.push_str(&format!("{{\"id\":\"{}\",\"top\":[\"{}\",\"zzz\"]}}\n", q.id, q.gold[0]));
    }
    std::fs::write(&ans, &txt).unwrap();
    let o = Command::new(bin)
        .arg("score")
        .arg("--answers")
        .arg(&ans)
        .arg("--set")
        .arg("100")
        .arg("--out")
        .arg(&out)
        .output()
        .unwrap();
    assert!(o.status.success(), "score --out 该成功：{}", String::from_utf8_lossy(&o.stderr));
    let v: Value = serde_json::from_str(&std::fs::read_to_string(&out).unwrap()).unwrap();
    assert_eq!(
        v["bench"].as_str().unwrap(),
        format!("{} {}", mbench::bank::RELEASED, mbench::bank::BUILD),
        "成绩单的版本标签必须由 RELEASED + BUILD 拼出来，不能写死"
    );
    let nd = v["ndcg5"].as_f64().expect("成绩单要带 ndcg5，不然页面和收分表都看不到这个数");
    assert!(nd > 0.0 && nd <= 1.0, "ndcg5 该在 0~1，实得 {}", nd);
    assert!(
        v["bands_ndcg"].as_object().map(|m| !m.is_empty()).unwrap_or(false),
        "成绩单要带分档 nDCG（bands_ndcg）"
    );
    let _ = std::fs::remove_dir_all(&dir);
}
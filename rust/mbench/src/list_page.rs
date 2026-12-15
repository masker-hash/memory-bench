//! 生成「题库清单」页：每一道题下面跟着它该命中的那条语料原文。
//!
//! 这页以前是手写的静态 HTML，0.45 之后就没跟上（缺了 21 道，档位也还是 10 档）。
//! 现在从内嵌题库直接生成，题库一改、页面就跟着重出，不会再出现"页面落后两个版本"。

use crate::bank;
use serde_json::Value;
use std::collections::BTreeMap;

/// 每档一句人话：这档在考什么
fn band_lead(b: &str) -> &'static str {
    match b {
        "fact" => "你原样说过的一句话，一句就能找回来。这是地基：这一档不中，说明检索根本没通。",
        "alias" => "同一个东西换个叫法再问一遍。考的是说法不同、意思相同。",
        "hard" => "答案在库里，但得推一步：算个总和、认个代词、绕个弯。",
        "superseded" => "这条被后来的事改写过。答旧的算错，得答现在这条。",
        "scope" => "问的是一个圈子（家里/公司/别人家），答案得是同圈那条，别串户。",
        "pref" => "我自己的偏好和习惯。答案往往不是数字，而是「我更喜欢哪个」。",
        "event" => "过去发生的一件事。时间、地点、先后顺序不能混。",
        "time" => "「上个月」「上周」这类说法，得按题库固定的今天换算成具体日子。",
        "multi" => "答案散在两条以上，得加起来或者拼起来才完整。",
        "longdoc" => "答案埋在一段四五百字的长文里，只有一两句有用。",
        "count" => "「一共几个」这种数数的题，最容易被「看起来像」的条目带偏。",
        "expire" => "这条有过有效期，过期了就该说不清了，别拿旧的当现在的。",
        "conflict" => "两三条说法打架，得看哪条最新、哪条才是真的。",
        _ => "",
    }
}

pub fn build(template: &str) -> String {    let qs = bank::questions();
    let ng = bank::absents();

    // 语料：id -> (title, t, content)
    let mut corpus: BTreeMap<String, (String, String, String)> = BTreeMap::new();
    for l in bank::CORPUS_RAW.lines().filter(|l| !l.trim().is_empty()) {
        let v: Value = serde_json::from_str(l).unwrap();
        corpus.insert(
            v["id"].as_str().unwrap_or("").to_string(),
            (
                v["title"].as_str().unwrap_or("").to_string(),
                v.get("t").and_then(|x| x.as_str()).unwrap_or("").to_string(),
                v["content"].as_str().unwrap_or("").to_string(),
            ),
        );
    }

    // 每档的题
    let mut by_band: BTreeMap<String, Vec<&bank::Question>> = BTreeMap::new();
    for q in &qs {
        by_band.entry(q.band.clone()).or_default().push(q);
    }

    let names: BTreeMap<&str, &str> = [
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
    ]
    .into_iter()
    .collect();

    let esc = |s: &str| s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;");

    let mut nav = String::new();
    for b in bank::BAND_ALL {
        if let Some(list) = by_band.get(b) {
            nav.push_str(&format!(
                "<a href=\"#s-{b}\">{n} <b>{c}</b></a> · ",
                b = b,
                n = names[b],
                c = list.len()
            ));
        }
    }
    nav.push_str(&format!("<a href=\"#s-absent\">14 道假题 <b>{}</b></a>", ng.len()));

    let mut body = String::new();
    for b in bank::BAND_ALL {
        let Some(list) = by_band.get(b) else { continue };
        body.push_str(&format!(
            "<section class=\"sec\" id=\"s-{b}\">\n<div class=\"sech\"><h2>{n}</h2><span class=\"cnt\">{c} 题</span></div>\n<p class=\"secp\">{lead}</p>\n",
            b = b, n = names[b], c = list.len(), lead = band_lead(b)
        ));
        for q in list {
            let mut ans = String::new();
            for g in &q.gold {
                if let Some((title, t, content)) = corpus.get(g) {
                    ans.push_str(&format!(
                        "<div class=\"ans\"><div class=\"at\">库里的这一条 · <b>{}</b>{}</div><div class=\"ac\">{}</div></div>",
                        esc(title),
                        if t.is_empty() { String::new() } else { format!(" · {}", t) },
                        esc(content)
                    ));
                } else {
                    ans.push_str(&format!("<div class=\"ans\"><div class=\"at\">缺语料 {}</div></div>", g));
                }
            }
            body.push_str(&format!(
                "<article class=\"q\" id=\"q-{}\">\n<div class=\"qh\"><span class=\"qid\">{}</span><div class=\"qt\">{}</div></div>\n{}</article>\n",
                q.id, q.id, esc(&q.q), ans
            ));
        }
        body.push_str("</section>\n");
    }

    // 假题只列题面，不给"为什么"
    body.push_str(&format!(
        "<section class=\"sec\" id=\"s-absent\">\n<div class=\"sech\"><h2>库里答不出来的题</h2><span class=\"cnt\">{} 题</span></div>\n<p class=\"secp\">这 {} 道问的事，118 条语料里根本没有。它们不算 @1，只看库会不会硬给条目——给了就算「硬答」。</p>\n",
        ng.len(), ng.len()
    ));
    for q in &ng {
        body.push_str(&format!(
            "<article class=\"q\" id=\"q-{}\">\n<div class=\"qh\"><span class=\"qid\">{}</span><div class=\"qt\">{}</div></div>\n</article>\n",
            q.id, q.id, esc(&q.q)
        ));
    }
    body.push_str("</section>\n");

    let fp100 = bank::fingerprint(&qs, &[]);
    let head = format!(
        "<div class=\"wrap\">\n<p style=\"margin:8px 0 0\"><a href=\"记忆库评测器.html\" style=\"color:inherit;text-decoration:underline;text-underline-offset:3px;font-size:14px\">← 回评测首页（跑分 / 报告 / 横评）</a></p>\n<h1>{n} 道题，按 {b} 档排好</h1>\n<p class=\"lead\">每一道题下面直接跟着它该命中的那条语料原文——照着录进库就行，不用再翻文件。这一页由内嵌题库直接生成（`mbench emit-list`），改题后重跑一次就同步。</p>\n<p class=\"lead\" style=\"margin-top:10px\"><b>这页不是「防作弊」手段。</b>包里 <code>v2/questions.jsonl</code> 每道题都写着该命中的语料 id（<code>gold</code>），<code>corpus.jsonl</code> 就是那 {c} 条原文——记事本一开就能对上。真正防刷分靠的是公开榜要求跑三次取中位、把配置一起报出来。</p>\n<div class=\"how\"><ol>\n<li>先把 <b>{c} 条语料</b>原样写进库，正文和日期都写上，别改写措辞。</li>\n<li>再按这 {b} 档的顺序跑题，一档一档来，别混着跑。</li>\n<li>答对的标准：库里返回的那一条能支撑答案。返回了别的条、或者给了答案但出处不对，都算不中。</li>\n</ol></div>\n<div class=\"tb\"><b>时间基准</b>：题库固定把 <b>2026-11-30</b> 当作「今天」，不用谁去声明。只有 E01、T06、T01、T08 四道用到日历，照「上个月 = 2026 年 10 月、上上周 = 11 月 16–22 日、今年国庆 = 10 月 1–7 日、今年 = 2026 年」读就行。</div>\n<p class=\"nav\">{nav}</p>\n",
        n = qs.len(),
        b = by_band.len(),
        c = bank::corpus_n(),
        nav = nav
    );
    let tail = format!(
        "<p class=\"note\" style=\"margin-top:30px\">题库 {v} · {n} 道真题 + {a} 道假题 · {c} 条语料 · 100 题指纹 <code>{fp}</code> · 本页由 <code>mbench emit-list</code> 生成<br>全部在本机跑，不联网、不上传任何数据。</p>\n</div>\n</body></html>\n",
        v = bank::BUILD,
        n = qs.len(),
        a = ng.len(),
        c = bank::corpus_n(),
        fp = fp100
    );

    // 保留原页的 <head> 与样式，只换 body 内容；顺带把标题栏里的旧口径改掉
    let cut = template.find("<div class=\"wrap\">").unwrap_or_else(|| template.find("</head>").unwrap() + 7);
    let mut out = template[..cut].to_string();
    out = out.replace(
        "<title>题库清单 · 10 档</title>",
        &format!("<title>题库清单 · {} 档</title>", by_band.len()),
    );
    out = out.replace(
        "<div class=\"stat\">90 道真题 · <b>10 档</b> · 118 条语料 · <b>0.45 那版</b></div>",
        &format!(
            "<div class=\"stat\">{} 道真题 · {} 道假题 · <b>{} 档</b> · {} 条语料 · v{}</div>",
            qs.len(),
            ng.len(),
            by_band.len(),
            bank::corpus_n(),
            bank::BUILD
        ),
    );
    // 兜底：模板里的 stat 行早被改成上一版（「… · v0.52」），上面那条按 0.45 原文匹配的替换就不再命中，
    // 结果页脚一路挂着旧版本号没人发现。这里改成「按 <div class="stat"> 到 </div> 整段换」，不再依赖原文逐字一致。
    if let Some(a) = out.find("<div class=\"stat\">") {
        if let Some(b) = out[a..].find("</div>") {
            let end = a + b + "</div>".len();
            out.replace_range(
                a..end,
                &format!(
                    "<div class=\"stat\">{} 道真题 · {} 道假题 · <b>{} 档</b> · {} 条语料 · v{}</div>",
                    qs.len(),
                    ng.len(),
                    by_band.len(),
                    bank::corpus_n(),
                    bank::BUILD
                ),
            );
        }
    }
    out.push_str(&head);
    out.push_str(&body);
    out.push_str(&tail);
    out
}

/// `emit-list --check` 的那份比对，拆出来给测试喂假仓。
///
/// 为什么要有它：这条比对以前只活在 `main.rs` 里，测不到——而它一旦「永远通过」，
/// 清单页落后两个版本也没人发现（0.45 那版就是这么烂掉的）。返回 (通过的相对路径, 不通过的说明)。
pub fn check_at(
    root: &std::path::Path,
    template: &std::path::Path,
) -> Result<(Vec<String>, Vec<String>), String> {
    let tmpl = std::fs::read_to_string(template)
        .map_err(|e| format!("读模板 {} 失败：{}", template.display(), e))?;
    let html = build(&tmpl);
    let mut ok = Vec::new();
    let mut bad = Vec::new();
    for rel in ["bench/_发布/web/题库清单.html", "bench/题库清单.html"] {
        let p = root.join(rel);
        match std::fs::read_to_string(&p) {
            Ok(t) if t == html => ok.push(rel.to_string()),
            Ok(_) => bad.push(format!("{} 与内嵌题库生成的结果不一致（重跑 emit-list）", rel)),
            Err(e) => bad.push(format!("{} 读不到（{}）", rel, e.kind())),
        }
    }
    Ok((ok, bad))
}




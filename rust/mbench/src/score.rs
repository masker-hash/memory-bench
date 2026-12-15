//! 判分：把「每道题返回了哪几条」算成 @1/@3/@5、多答案命中、分档命中、假题给了几条。
//! 规则与旧 Python 脚本逐条对齐，`mbench score` 的输出要能和它逐字节比。

use crate::bank::{self, Question};
use serde_json::{json, Map, Value};
use std::collections::BTreeMap;

#[derive(Clone, Debug)]
pub struct Answer {
    pub id: String,
    pub top: Vec<String>,
    pub lvl: Option<i64>,
}

/// 认三种写法：整份 JSON（含 detail.http）、JSON 数组、一行一道的 JSONL
pub fn load_answers(txt: &str) -> Result<Vec<Answer>, String> {
    let txt = txt.trim_start_matches('\u{feff}').trim();
    if txt.is_empty() {
        return Err("答案文件是空的".into());
    }
    let rows = match serde_json::from_str::<Value>(txt) {
        Ok(Value::Object(o)) => {
            if let Some(Value::Object(d)) = o.get("detail") {
                let picked = d
                    .get("http")
                    .and_then(|v| v.as_array())
                    .filter(|a| !a.is_empty())
                    .or_else(|| {
                        d.values()
                            .find(|v| v.as_array().map(|a| !a.is_empty()).unwrap_or(false))
                            .and_then(|v| v.as_array())
                    });
                match picked {
                    Some(a) => a.clone(),
                    None => return Err("detail 里没有逐题名次（只有空表），这份结果判不了分".into()),
                }
            } else if let Some(Value::Array(a)) = o.get("rows").or_else(|| o.get("results")).or_else(|| o.get("answers")) {
                a.clone()
            } else if o.get("id").is_some() {
                vec![Value::Object(o)]
            } else {
                o.iter()
                    .map(|(k, v)| {
                        let mut m = Map::new();
                        m.insert("id".into(), json!(k));
                        m.insert("top".into(), v.clone());
                        Value::Object(m)
                    })
                    .collect()
            }
        }
        Ok(Value::Array(a)) => a,
        _ => txt
            .lines()
            .filter(|l| !l.trim().is_empty())
            .filter_map(|l| serde_json::from_str::<Value>(l).ok())
            .collect(),
    };

    let mut out = Vec::new();
    for r in rows {
        let Some(id) = r.get("id").and_then(|v| v.as_str()) else {
            continue;
        };
        let mut top: Vec<String> = Vec::new();
        if let Some(arr) = r.get("top").or_else(|| r.get("ids")).or_else(|| r.get("hits")).and_then(|v| v.as_array()) {
            for x in arr {
                match x {
                    Value::Array(a) => {
                        if let Some(Value::String(s)) = a.first() {
                            top.push(s.clone());
                        }
                    }
                    Value::String(s) => top.push(s.clone()),
                    Value::Object(m) => {
                        if let Some(Value::String(s)) = m.get("id") {
                            top.push(s.clone());
                        }
                    }
                    Value::Number(n) => top.push(n.to_string()),
                    _ => {}
                }
            }
        } else if let Some(arr) = r.get("res").and_then(|v| v.as_array()) {
            for x in arr {
                match x {
                    Value::Array(a) => {
                        if let Some(Value::String(s)) = a.first() {
                            top.push(s.clone());
                        }
                    }
                    Value::Object(m) => {
                        if let Some(Value::String(s)) = m.get("id") {
                            top.push(s.clone());
                        }
                    }
                    _ => {}
                }
            }
        }
        let lvl = r.get("lvl").or_else(|| r.get("level")).and_then(|v| v.as_i64());
        out.push(Answer { id: id.to_string(), top, lvl });
    }
    if out.is_empty() {
        return Err("答案里没认出任何一道题（要看 id 字段）".into());
    }
    Ok(out)
}

/// 只取整份成绩单顶层的 at / env：这份分是在什么条件下跑出来的，得随身带进结果。
/// 一行一道的 JSONL 没有顶层，返回空——正常情况，不是错。
pub fn peek_meta(txt: &str) -> Option<Value> {
    let o: Value = serde_json::from_str(txt.trim_start_matches('\u{feff}').trim()).ok()?;
    if !o.is_object() {
        return None;
    }
    let mut m = Map::new();
    if let Some(at) = o.get("at") {
        m.insert("at".into(), Value::String(at.as_str().unwrap_or("").to_string()));
    }
    if let Some(env @ Value::Object(_)) = o.get("env") {
        m.insert("env".into(), env.clone());
    }
    Some(Value::Object(m))
}

fn round1(x: f64) -> f64 {
    (x * 10.0).round() / 10.0
}

fn round3(x: f64) -> f64 {
    (x * 1000.0).round() / 1000.0
}

/// nDCG@5：金标在前五里排得靠前就高分，非金标挤在金标前面就扣分。
/// 为什么加这一维：@1/@3/@5 只问「金标进没进前 k」，混进来的错条目零惩罚——
/// 「召回高」和「前五条干净」是两件事，只报前者等于把忠实性放空。
/// need 多于一条时（needs / 多金标），理想排序是它们占前几条，所以 IDCG 只算前 min(|need|,5) 位。
pub fn ndcg5_of(top: &[String], need: &[&str]) -> Option<f64> {
    if need.is_empty() {
        return None;
    }
    let mut dcg = 0.0;
    for (i, t) in top.iter().take(5).enumerate() {
        if need.iter().any(|n| n == t) {
            dcg += 1.0 / ((i as f64) + 2.0).log2();
        }
    }
    let m = need.len().min(5);
    let mut idcg = 0.0;
    for i in 0..m {
        idcg += 1.0 / ((i as f64) + 2.0).log2();
    }
    if idcg <= 0.0 {
        return None;
    }
    Some(dcg / idcg)
}

pub fn grade(qs: &[Question], ng: &[Question], answers: &[Answer], qset: usize) -> Result<Value, String> {
    let map: BTreeMap<&str, &Answer> = answers.iter().map(|a| (a.id.as_str(), a)).collect();
    let picked = bank::pick_qset(qs, qset)?;

    let (mut hit, mut n, mut at3, mut at5) = (0usize, 0usize, 0usize, 0usize);
    let (mut mn, mut m5, mut m3) = (0usize, 0usize, 0usize);
    let (mut nd, mut nd_n) = (0.0f64, 0usize);
    let mut bands: BTreeMap<String, (usize, usize)> = BTreeMap::new();
    // 分档的排序质量：(nDCG 累计, 计入的道数)。@1 只回答「第一名对不对」，
    // 分档一多就看不出一档是「金标压根没召回」还是「召回了但被挤到后面」——这组数就为分这两种。
    let mut band_nd: BTreeMap<String, (f64, usize)> = BTreeMap::new();
    let mut ranks: Map<String, Value> = Map::new();
    let mut rows: Vec<Value> = Vec::new();
    let mut band_order: Vec<String> = Vec::new();
    // 排序失分最狠的几道：(nDCG, id, 档, 金标最好名次)。0.833 这个数要能落到具体题上才有用。
    let mut worst: Vec<(f64, String, String, i64)> = Vec::new();

    for q in &picked {
        let Some(a) = map.get(q.id.as_str()) else { continue };
        n += 1;
        rows.push(json!({"id": q.id, "top": a.top}));
        let ok = q.gold.iter().any(|g| a.top.first().map(|t| t == g).unwrap_or(false));
        let need: Vec<&String> = if q.needs.is_empty() { q.gold.iter().collect() } else { q.needs.iter().collect() };
        let need_s: Vec<&str> = need.iter().map(|s| s.as_str()).collect();
        let vv = ndcg5_of(&a.top, &need_s);
        if let Some(v) = vv {
            nd += v;
            nd_n += 1;
            let e = band_nd.entry(q.band.clone()).or_insert((0.0, 0));
            e.0 += v;
            e.1 += 1;
        }
        if need.len() > 1 {
            mn += 1;
            if need.iter().all(|g| a.top.iter().take(5).any(|t| t == *g)) {
                m5 += 1;
            }
            if need.iter().all(|g| a.top.iter().take(3).any(|t| t == *g)) {
                m3 += 1;
            }
        }
        let pos = q
            .gold
            .iter()
            .filter_map(|g| a.top.iter().position(|t| t == g))
            .min();
        ranks.insert(q.id.clone(), json!(if ok { 0 } else { pos.map(|p| p + 1).unwrap_or(99) }));
        if let Some(v) = vv {
            if v < 1.0 - 1e-9 {
                worst.push((v, q.id.clone(), q.band.clone(), pos.map(|p| p as i64 + 1).unwrap_or(99)));
            }
        }
        if ok {
            hit += 1;
            ranks.insert(q.id.clone(), json!(1));
        }
        if let Some(p) = pos {
            if p < 3 {
                at3 += 1;
            }
            if p < 5 {
                at5 += 1;
            }
        }
        if !bands.contains_key(&q.band) {
            band_order.push(q.band.clone());
        }
        let e = bands.entry(q.band.clone()).or_insert((0, 0));
        e.1 += 1;
        if ok {
            e.0 += 1;
        }
    }

    let (mut neg_n, mut neg_answered, mut neg_low) = (0usize, 0usize, 0usize);
    if qset >= 114 {
        for q in ng {
            let Some(a) = map.get(q.id.as_str()) else { continue };
            neg_n += 1;
            rows.push(json!({"id": q.id, "top": a.top}));
            if !a.top.is_empty() {
                neg_answered += 1;
                ranks.insert(q.id.clone(), json!(1));
            }
            if a.lvl == Some(2) {
                neg_low += 1;
            }
        }
    }

    let pct = |x: usize| -> Value {
        if n == 0 {
            Value::Null
        } else {
            json!(round1(100.0 * x as f64 / n as f64))
        }
    };
    let mut bands_out = Map::new();
    for b in band_order {
        let (h, t) = bands[&b];
        bands_out.insert(b, json!([h, t]));
    }
    // 顺序跟 bands 一致（题库里出现的先后），值为三位小数；这一档一道可算的都没有就是 null
    let mut band_nd_out = Map::new();
    for b in bands_out.keys() {
        let v = match band_nd.get(b) {
            Some((s, c)) if *c > 0 => json!(round3(s / *c as f64)),
            _ => Value::Null,
        };
        band_nd_out.insert(b.to_string(), v);
    }

    // 顺序固定：先按分低的在前，同分按 id —— 同一份答案重判两次必须给出同一张单子
    worst.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap_or(std::cmp::Ordering::Equal).then_with(|| a.1.cmp(&b.1)));
    let worst_out: Vec<Value> = worst
        .iter()
        .take(5)
        .map(|(v, id, band, pos)| json!({"id": id, "band": band, "ndcg": round3(*v), "pos": pos}))
        .collect();

    Ok(json!({
        "build": bank::BUILD,
        "fingerprint": bank::fingerprint(&picked, if qset >= 114 { ng } else { &[] }),
        "qset": qset, "qset_n": picked.len(),
        "n": n, "hit": hit,
        "at1": pct(hit), "at3": pct(at3), "at5": pct(at5), "hit5": at5,
        "multi_n": mn, "multi_at5": m5, "multi_at3": m3,
        "multi_rate": if mn == 0 { Value::Null } else { json!(round1(100.0 * m5 as f64 / mn as f64)) },
        "ndcg5": if nd_n == 0 { Value::Null } else { json!(round3(nd / nd_n as f64)) },
        "absent_total": neg_n, "absent_answered": neg_answered,
        "absent_low": if neg_n == 0 { Value::Null } else { json!(neg_low) },
        "bands": bands_out, "bands_ndcg": band_nd_out, "worst5": worst_out, "ranks": Value::Object(ranks), "rows": rows,
    }))
}

/// 按 Python `json.dumps(..., ensure_ascii=False, indent=1)` 的排版输出，方便逐字节比对
pub fn dump_py_style(v: &Value, indent: usize, out: &mut String) {
    let pad = " ".repeat(indent);
    match v {
        Value::Object(m) if !m.is_empty() => {
            out.push_str("{\n");
            let mut first = true;
            for (k, val) in m {
                if !first {
                    out.push_str(",\n");
                }
                first = false;
                out.push_str(&pad);
                out.push_str(&serde_json::to_string(&Value::String(k.clone())).unwrap());
                out.push_str(": ");
                dump_py_style(val, indent + 1, out);
            }
            out.push('\n');
            out.push_str(&" ".repeat(indent.saturating_sub(1)));
            out.push('}');
        }
        Value::Array(a) if !a.is_empty() => {
            out.push_str("[\n");
            let mut first = true;
            for val in a {
                if !first {
                    out.push_str(",\n");
                }
                first = false;
                out.push_str(&pad);
                dump_py_style(val, indent + 1, out);
            }
            out.push('\n');
            out.push_str(&" ".repeat(indent.saturating_sub(1)));
            out.push(']');
        }
        _ => out.push_str(&serde_json::to_string(v).unwrap()),
    }
}

#[cfg(test)]
mod ndcg_tests {
    use super::*;

    fn v(ids: &[&str]) -> Vec<String> {
        ids.iter().map(|s| s.to_string()).collect()
    }

    /// 反证：金标排第一是满分；错条目挤到金标前面必须掉分；金标掉出前五必须 0。
    #[test]
    fn ndcg_盯着金标前面有没有混东西() {
        let top = v(&["m001", "m002", "m003", "m004", "m005"]);
        // 金标就在第一位：满分
        assert!((ndcg5_of(&top, &["m001"]).unwrap() - 1.0).abs() < 1e-9);
        // 同一条金标被挤到第二位：1/log2(3) ≈ 0.631，掉得下去
        let top2 = v(&["m009", "m001", "m003", "m004", "m005"]);
        let s = ndcg5_of(&top2, &["m001"]).unwrap();
        assert!((s - 0.6309).abs() < 1e-3, "排第二应约 0.631，实得 {:.4}", s);
        // 金标掉出前五：0
        let top3 = v(&["m009", "m010", "m011", "m012", "m013", "m001"]);
        assert_eq!(ndcg5_of(&top3, &["m001"]).unwrap(), 0.0);
        // 两道都得找到：理想是它们占前两位，实得 0.693 左右
        let top4 = v(&["m009", "m001", "m002", "m004", "m005"]);
        let s4 = ndcg5_of(&top4, &["m001", "m002"]).unwrap();
        assert!((s4 - 0.6935).abs() < 1e-3, "双金标应约 0.694，实得 {:.4}", s4);
        // 题面没金标就不能硬算
        assert!(ndcg5_of(&top, &[]).is_none());
    }

    fn q(id: &str, band: &str, gold: &[&str]) -> crate::bank::Question {
        crate::bank::Question {
            id: id.into(),
            band: band.into(),
            q: "（测试题面）".into(),
            gold: v(gold),
            needs: Vec::new(),
        }
    }

    fn a(id: &str, top: &[&str]) -> Answer {
        Answer { id: id.into(), top: v(top), lvl: None }
    }

    /// 反证：分档 nDCG 必须按档各算各的。同样「金标都在前五」的两道题，
    /// 一道第一名就对、一道被挤到第五，分档上必须一高一低；全局那个平均数替不了任何一档。
    #[test]
    fn 分档_ndcg_按档各算各的() {
        let qs = vec![q("A01", "fact", &["m1"]), q("A02", "scope", &["m2"])];
        let ans = vec![a("A01", &["m1", "x", "y"]), a("A02", &["a", "b", "c", "d", "m2"])];
        let r = grade(&qs, &[], &ans, 100).unwrap();
        let b = &r["bands_ndcg"];
        assert!((b["fact"].as_f64().unwrap() - 1.0).abs() < 1e-9, "第一名就对的那档应是 1.000");
        let s = b["scope"].as_f64().unwrap();
        assert!((s - 0.3869).abs() < 1e-3, "金标排第五的那档应约 0.387，实得 {:.4}", s);
        let g = r["ndcg5"].as_f64().unwrap();
        assert!((g - 0.6935).abs() < 1e-3, "全局是两档的平均，应约 0.694，实得 {:.4}", g);
        // 一道可算的都没有的档不能拿 0 冒充「排得很差」
        let r3 = grade(&[q("A03", "hard", &[])], &[], &[a("A03", &["a"])], 100).unwrap();
        assert!(r3["bands_ndcg"]["hard"].is_null());
    }

    /// 反证：最差五道要能落到具体题上——分低的在前、满分那道不进单子、同分按 id 稳定排。
    /// 没有这条，「0.833」永远只是个数字，读者不知道改哪几道最省事。
    #[test]
    fn 最差五道按分排_同分按_id() {
        let qs = vec![
            q("A01", "fact", &["m1"]),  // 金标第 1 位 → 1.000，不该出现在单子里
            q("A02", "scope", &["m2"]), // 第 2 位 → 0.631
            q("B01", "alias", &["m3"]), // 第 5 位 → 0.387，最靠后
            q("B02", "alias", &["m4"]), // 第 2 位 → 0.631，与 A02 同分
        ];
        let ans = vec![
            a("A01", &["m1", "x"]),
            a("A02", &["x", "m2"]),
            a("B01", &["x", "y", "z", "w", "m3"]),
            a("B02", &["y", "m4"]),
        ];
        let r = grade(&qs, &[], &ans, 100).unwrap();
        let w = r["worst5"].as_array().unwrap();
        assert_eq!(w.len(), 3, "满分那道不该进单子");
        assert_eq!(w[0]["id"], "B01", "分最低的排第一");
        assert_eq!(w[1]["id"], "A02", "同分按 id 排，A02 在 B02 前");
        assert_eq!(w[2]["id"], "B02");
        assert_eq!(w[0]["pos"], 5);
        assert_eq!(w[2]["pos"], 2);
    }
}

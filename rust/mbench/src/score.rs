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

pub fn grade(qs: &[Question], ng: &[Question], answers: &[Answer], qset: usize) -> Result<Value, String> {
    let map: BTreeMap<&str, &Answer> = answers.iter().map(|a| (a.id.as_str(), a)).collect();
    let picked = bank::pick_qset(qs, qset)?;

    let (mut hit, mut n, mut at3, mut at5) = (0usize, 0usize, 0usize, 0usize);
    let (mut mn, mut m5, mut m3) = (0usize, 0usize, 0usize);
    let mut bands: BTreeMap<String, (usize, usize)> = BTreeMap::new();
    let mut ranks: Map<String, Value> = Map::new();
    let mut rows: Vec<Value> = Vec::new();
    let mut band_order: Vec<String> = Vec::new();

    for q in &picked {
        let Some(a) = map.get(q.id.as_str()) else { continue };
        n += 1;
        rows.push(json!({"id": q.id, "top": a.top}));
        let ok = q.gold.iter().any(|g| a.top.first().map(|t| t == g).unwrap_or(false));
        let need: Vec<&String> = if q.needs.is_empty() { q.gold.iter().collect() } else { q.needs.iter().collect() };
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

    Ok(json!({
        "build": bank::BUILD,
        "fingerprint": bank::fingerprint(&picked, if qset >= 114 { ng } else { &[] }),
        "qset": qset, "qset_n": picked.len(),
        "n": n, "hit": hit,
        "at1": pct(hit), "at3": pct(at3), "at5": pct(at5), "hit5": at5,
        "multi_n": mn, "multi_at5": m5, "multi_at3": m3,
        "multi_rate": if mn == 0 { Value::Null } else { json!(round1(100.0 * m5 as f64 / mn as f64)) },
        "absent_total": neg_n, "absent_answered": neg_answered,
        "absent_low": if neg_n == 0 { Value::Null } else { json!(neg_low) },
        "bands": bands_out, "ranks": Value::Object(ranks), "rows": rows,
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

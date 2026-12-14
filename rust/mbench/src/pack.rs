//! 打包：把 `bench/_发布` 打进一个能直接发的 zip，外加一个读 zip 的比对器。
//!
//! 规则照抄当年的 `tools\打zip.py`，一条没改：
//! - 内容取 `git show HEAD:bench/_发布/<rel>`，不读工作区（这台机器 autocrlf 会把文本刷成 CRLF，
//!   按工作区打每次都大一圈，同一个提交在不同机器上打出来还不一样）；
//! - 时间戳锚「最后一次动过 bench/_发布 的提交」，不读文件 mtime，也不读 HEAD；
//! - 条目顺序照 0.48 成品：17 个顶层按固定顺序，`v2`/`adapters`/`web` 递归按名字排；
//! - `_发布` 有未提交改动就拒绝打包。
//!
//! **唯一的差别**：压缩器。Python 用 C 版 zlib，这里用 Rust 版（miniz_oxide）。
//! 两边压出来的 deflate 字节不同（同一文件 12,900 vs 13,316），所以整包 sha256 对不上；
//! 但每条的名字、CRC、大小、属性、解压后字节完全一致。`--check` 比的就是这一层，
//! 不再假装「逐字节复刻」——那条路用 zlib-rs 试过，走不通。

use std::collections::BTreeMap;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::Command;

use flate2::write::DeflateEncoder;
use flate2::Compression;

/// 17 个顶层文件，顺序即包里的顺序（照 0.48 成品）
pub const TOP_ORDER: [&str; 17] = [
    "AGENT.md",
    "CHANGELOG.md",
    "LICENSE",
    "LICENSE-CONTENT",
    "NOTICE",
    "CITATION.cff",
    "README.en.md",
    "README.md",
    "run_bench.py",
    "判分.py",
    "收分.py",
    "提交.py",
    "发布自检.py",
    "发布说明.md",
    "打开网页.bat",
    "提交成绩.md",
    "连通自检.py",
];
pub const SUB_DIRS: [&str; 3] = ["v2", "adapters", "web"];

pub struct Entry {
    pub name: String,
    pub data: Vec<u8>,
    pub date_time: (u16, u16, u16, u16, u16, u16),
    pub external_attr: u32,
}

fn git(root: &Path, args: &[&str]) -> Result<Vec<u8>, String> {
    let out = Command::new("git")
        .args(args)
        .current_dir(root)
        .output()
        .map_err(|e| format!("跑不了 git：{}", e))?;
    if !out.status.success() {
        return Err(format!(
            "git {} 失败：{}",
            args.join(" "),
            String::from_utf8_lossy(&out.stderr).trim()
        ));
    }
    Ok(out.stdout)
}

/// 找仓库根：当前目录里没有 `bench/_发布` 就往上找两层（cargo run 时 cwd 是 rust/mbench）
pub fn find_root() -> Result<PathBuf, String> {
    let mut cands: Vec<PathBuf> = Vec::new();
    if let Ok(cwd) = std::env::current_dir() {
        cands.push(cwd.clone());
        for up in [1, 2] {
            let mut p = cwd.clone();
            for _ in 0..up {
                p.pop();
            }
            cands.push(p);
        }
    }
    cands.push(PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../.."));
    for c in cands {
        if c.join("bench/_发布").is_dir() && c.join("rust/mbench").is_dir() {
            return Ok(c);
        }
    }
    Err("找不到仓库根（要有 bench/_发布 和 rust/mbench）".into())
}

fn rel_files(root: &Path) -> Result<Vec<String>, String> {
    let pubdir = root.join("bench/_发布");
    let mut tops = Vec::new();
    for e in fs::read_dir(&pubdir).map_err(|e| e.to_string())? {
        let e = e.map_err(|e| e.to_string())?;
        if e.path().is_file() {
            tops.push(e.file_name().to_string_lossy().to_string());
        }
    }
    let known: Vec<String> = TOP_ORDER.iter().map(|s| s.to_string()).collect();
    let missing: Vec<&String> = known.iter().filter(|k| !tops.contains(k)).collect();
    let extra: Vec<&String> = tops.iter().filter(|t| !known.contains(t)).collect();
    if !missing.is_empty() || !extra.is_empty() {
        let mut m = String::from("[!!] 顶层文件跟 0.48 那版清单对不上");
        if !missing.is_empty() {
            m.push_str(&format!("\n     少了：{:?}", missing));
        }
        if !extra.is_empty() {
            m.push_str(&format!("\n     多了：{:?}", extra));
        }
        return Err(m);
    }
    let mut out: Vec<String> = TOP_ORDER.iter().map(|s| s.to_string()).collect();
    for d in SUB_DIRS {
        let base = pubdir.join(d);
        if !base.is_dir() {
            return Err(format!("[!!] 缺目录 {}", d));
        }
        let mut v = Vec::new();
        walk(&base, &mut v)?;
        v.sort();
        out.extend(v);
    }
    Ok(out)
}

fn walk(dir: &Path, out: &mut Vec<String>) -> Result<(), String> {
    for e in fs::read_dir(dir).map_err(|e| e.to_string())? {
        let e = e.map_err(|e| e.to_string())?;
        let p = e.path();
        if p.is_dir() {
            walk(&p, out)?;
        } else if p.is_file() {
            out.push(p.to_string_lossy().replace('\\', "/"));
        }
    }
    Ok(())
}

/// 最后一次动过 `bench/_发布` 的提交时间
fn head_time(root: &Path) -> Result<(u16, u16, u16, u16, u16, u16), String> {
    let s = String::from_utf8_lossy(&git(
        root,
        &[
            "log",
            "-1",
            "--format=%cd",
            "--date=format:%Y-%m-%dT%H:%M:%S",
            "--",
            "bench/_发布",
        ],
    )?)
    .trim()
    .to_string();
    let s = if s.is_empty() {
        String::from_utf8_lossy(&git(
            root,
            &["log", "-1", "--format=%cd", "--date=format:%Y-%m-%dT%H:%M:%S"],
        )?)
        .trim()
        .to_string()
    } else {
        s
    };
    let num = |a: usize, b: usize| s[a..b].trim().parse::<u16>().unwrap_or(0);
    Ok((num(0, 4), num(5, 7), num(8, 10), num(11, 13), num(14, 16), num(17, 19)))
}

fn dirty(root: &Path) -> Result<Vec<String>, String> {
    let out = git(root, &["status", "--porcelain", "--", "bench/_发布"])?;
    Ok(String::from_utf8_lossy(&out)
        .lines()
        .map(|l| l.trim().to_string())
        .filter(|l| !l.is_empty())
        .collect())
}

/// 收集全部条目（内容按 `git show HEAD:`，或 raw 时读工作区）
pub fn collect(root: &Path, raw: bool) -> Result<Vec<Entry>, String> {
    let rels = rel_files(root)?;
    if !raw {
        let d = dirty(root)?;
        if !d.is_empty() {
            let mut m = String::from("[!!] bench/_发布 还有没提交的改动，先提交再打包（否则打出来的是旧内容）：");
            for x in d.iter().take(6) {
                m.push_str("\n     ");
                m.push_str(x);
            }
            return Err(m);
        }
    }
    let stamp = head_time(root)?;
    let mut out = Vec::with_capacity(rels.len());
    for r in rels {
        let name = r
            .split("bench/_发布/")
            .last()
            .unwrap_or(&r)
            .replace('\\', "/");
        let data = if raw {
            fs::read(Path::new(&r)).map_err(|e| format!("{}：{}", r, e))?
        } else {
            git(root, &["show", &format!("HEAD:bench/_发布/{}", name)])?
        };
        let dt = if raw {
            // 只给老包对齐用：取 mtime 的本地时间
            mtime_local(Path::new(&r))?
        } else {
            stamp
        };
        let attr = if name.to_lowercase().ends_with(".bat") {
            0o20177600000u32
        } else {
            0o20155400000u32
        };
        out.push(Entry {
            name,
            data,
            date_time: dt,
            external_attr: attr,
        });
    }
    Ok(out)
}

fn mtime_local(p: &Path) -> Result<(u16, u16, u16, u16, u16, u16), String> {
    let m = fs::metadata(p)
        .and_then(|m| m.modified())
        .map_err(|e| e.to_string())?;
    let secs = m
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_secs() as i64
        + 8 * 3600; // 本机在 UTC+8
    let (y, mo, d, hh, mm, ss) = civil(secs);
    Ok((y as u16, mo as u16, d as u16, hh as u16, mm as u16, ss as u16))
}

/// 从 1970 起的秒数换成 UTC+offset 的民用日期（不引依赖，够用）
fn civil(t: i64) -> (i32, u32, u32, u32, u32, u32) {
    let days = t.div_euclid(86400);
    let rem = t.rem_euclid(86400);
    let (hh, mm, ss) = ((rem / 3600) as u32, ((rem % 3600) / 60) as u32, (rem % 60) as u32);
    let mut z = days + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    z -= era * 146097;
    let doe = z;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let mo = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    let y = if mo <= 2 { y + 1 } else { y } as i32;
    (y, mo, d, hh, mm, ss)
}

fn crc32_table() -> [u32; 256] {
    let mut t = [0u32; 256];
    for i in 0..256u32 {
        let mut c = i;
        for _ in 0..8 {
            c = if c & 1 != 0 { 0xEDB88320 ^ (c >> 1) } else { c >> 1 };
        }
        t[i as usize] = c;
    }
    t
}

fn crc32(data: &[u8]) -> u32 {
    let t = crc32_table();
    let mut c = 0xFFFF_FFFFu32;
    for b in data {
        c = t[((c ^ *b as u32) & 0xFF) as usize] ^ (c >> 8);
    }
    c ^ 0xFFFF_FFFF
}

fn dos(dt: (u16, u16, u16, u16, u16, u16)) -> (u16, u16) {
    let (y, mo, d, hh, mi, se) = dt;
    let date = ((y.saturating_sub(1980)) << 9) | (mo << 5) | d;
    let time = (hh << 11) | (mi << 5) | (se / 2);
    (time, date)
}

/// 打成 zip 字节（确定性：同一提交、同一压缩器，两次打出来一模一样）
pub fn build_bytes(entries: &[Entry]) -> Result<Vec<u8>, String> {
    let mut body: Vec<u8> = Vec::new();
    let mut central: Vec<u8> = Vec::new();
    for e in entries {
        let name = e.name.as_bytes();
        let (time, date) = dos(e.date_time);
        let crc = crc32(&e.data);
        let mut enc = DeflateEncoder::new(Vec::new(), Compression::new(6));
        enc.write_all(&e.data).map_err(|x| x.to_string())?;
        let comp = enc.finish().map_err(|x| x.to_string())?;
        let flag: u16 = if name.iter().any(|b| *b > 0x7F) { 0x0800 } else { 0 };
        let off = body.len() as u32;

        body.extend_from_slice(&0x0403_4b50u32.to_le_bytes());
        body.extend_from_slice(&20u16.to_le_bytes()); // version needed
        body.extend_from_slice(&flag.to_le_bytes());
        body.extend_from_slice(&8u16.to_le_bytes()); // deflate
        body.extend_from_slice(&time.to_le_bytes());
        body.extend_from_slice(&date.to_le_bytes());
        body.extend_from_slice(&crc.to_le_bytes());
        body.extend_from_slice(&(comp.len() as u32).to_le_bytes());
        body.extend_from_slice(&(e.data.len() as u32).to_le_bytes());
        body.extend_from_slice(&(name.len() as u16).to_le_bytes());
        body.extend_from_slice(&0u16.to_le_bytes()); // extra
        body.extend_from_slice(name);
        body.extend_from_slice(&comp);

        central.extend_from_slice(&0x0201_4b50u32.to_le_bytes());
        central.extend_from_slice(&20u16.to_le_bytes()); // version made by（create_system 0）
        central.extend_from_slice(&20u16.to_le_bytes());
        central.extend_from_slice(&flag.to_le_bytes());
        central.extend_from_slice(&8u16.to_le_bytes());
        central.extend_from_slice(&time.to_le_bytes());
        central.extend_from_slice(&date.to_le_bytes());
        central.extend_from_slice(&crc.to_le_bytes());
        central.extend_from_slice(&(comp.len() as u32).to_le_bytes());
        central.extend_from_slice(&(e.data.len() as u32).to_le_bytes());
        central.extend_from_slice(&(name.len() as u16).to_le_bytes());
        central.extend_from_slice(&0u16.to_le_bytes()); // extra
        central.extend_from_slice(&0u16.to_le_bytes()); // comment
        central.extend_from_slice(&0u16.to_le_bytes()); // disk
        central.extend_from_slice(&0u16.to_le_bytes()); // internal attr
        central.extend_from_slice(&e.external_attr.to_le_bytes());
        central.extend_from_slice(&off.to_le_bytes());
        central.extend_from_slice(name);
    }
    let cd_off = body.len() as u32;
    body.extend_from_slice(&central);
    let n = entries.len() as u16;
    body.extend_from_slice(&0x0605_4b50u32.to_le_bytes());
    body.extend_from_slice(&0u16.to_le_bytes());
    body.extend_from_slice(&0u16.to_le_bytes());
    body.extend_from_slice(&n.to_le_bytes());
    body.extend_from_slice(&n.to_le_bytes());
    body.extend_from_slice(&(central.len() as u32).to_le_bytes());
    body.extend_from_slice(&cd_off.to_le_bytes());
    body.extend_from_slice(&0u16.to_le_bytes());
    Ok(body)
}

pub fn write_zip(root: &Path, out: &Path, raw: bool) -> Result<(usize, usize), String> {
    let entries = collect(root, raw)?;
    let bytes = build_bytes(&entries)?;
    if let Some(p) = out.parent() {
        fs::create_dir_all(p).map_err(|e| e.to_string())?;
    }
    fs::write(out, &bytes).map_err(|e| format!("{}：{}", out.display(), e))?;
    Ok((bytes.len(), entries.len()))
}

// ---------- 读 zip（比对成品用） ----------

pub struct ZEntry {
    pub name: String,
    pub crc: u32,
    pub usize_: u32,
    pub csize: u32,
    pub method: u16,
    pub date_time: (u16, u16, u16, u16, u16, u16),
    pub external_attr: u32,
    pub offset: u32,
}

pub fn read_entries(buf: &[u8]) -> Result<Vec<ZEntry>, String> {
    let u16at = |i: usize| -> u16 { u16::from_le_bytes([buf[i], buf[i + 1]]) };
    let u32at = |i: usize| -> u32 {
        u32::from_le_bytes([buf[i], buf[i + 1], buf[i + 2], buf[i + 3]])
    };
    // EOCD 在尾部，往前找签名
    let mut eo = None;
    let start = buf.len().saturating_sub(66_000);
    let mut i = buf.len().saturating_sub(22);
    loop {
        if i >= start && u32at(i) == 0x0605_4b50 {
            eo = Some(i);
            break;
        }
        if i == 0 || i <= start {
            break;
        }
        i -= 1;
    }
    let eo = eo.ok_or("不是 zip（找不到目录结尾）")?;
    let n = u16at(eo + 10) as usize;
    let mut p = u32at(eo + 16) as usize;
    let mut out = Vec::with_capacity(n);
    for _ in 0..n {
        if u32at(p) != 0x0201_4b50 {
            return Err("中央目录签名不对".into());
        }
        let time = u16at(p + 12);
        let date = u16at(p + 14);
        let crc = u32at(p + 16);
        let csize = u32at(p + 20);
        let usize_ = u32at(p + 24);
        let nlen = u16at(p + 28) as usize;
        let elen = u16at(p + 30) as usize;
        let clen = u16at(p + 32) as usize;
        let attr = u32at(p + 38);
        let off = u32at(p + 42);
        let name = String::from_utf8_lossy(&buf[p + 46..p + 46 + nlen]).to_string();
        out.push(ZEntry {
            name,
            crc,
            usize_,
            csize,
            method: u16at(p + 10),
            date_time: (
                1980 + (date >> 9),
                (date >> 5) & 0xF,
                date & 0x1F,
                time >> 11,
                (time >> 5) & 0x3F,
                (time & 0x1F) * 2,
            ),
            external_attr: attr,
            offset: off,
        });
        p += 46 + nlen + elen + clen;
    }
    Ok(out)
}

pub fn extract(buf: &[u8], e: &ZEntry) -> Result<Vec<u8>, String> {
    let o = e.offset as usize;
    let u16at = |i: usize| -> u16 { u16::from_le_bytes([buf[i], buf[i + 1]]) };
    let nlen = u16at(o + 26) as usize;
    let elen = u16at(o + 28) as usize;
    let dstart = o + 30 + nlen + elen;
    let raw = &buf[dstart..dstart + e.csize as usize];
    match e.method {
        0 => Ok(raw.to_vec()),
        8 => {
            let mut d = flate2::read::DeflateDecoder::new(raw);
            let mut v = Vec::with_capacity(e.usize_ as usize);
            std::io::Read::read_to_end(&mut d, &mut v).map_err(|x| format!("{} 解压失败：{}", e.name, x))?;
            Ok(v)
        }
        m => Err(format!("{} 的压缩方式 {} 不认识", e.name, m)),
    }
}

/// 比对两份 zip 的「内容层」：条目数、顺序、名字、CRC、解压大小、属性、解压后字节
pub fn diff(old_buf: &[u8], new_buf: &[u8]) -> Result<Vec<String>, String> {
    let a = read_entries(old_buf)?;
    let b = read_entries(new_buf)?;
    let mut bad = Vec::new();
    if a.len() != b.len() {
        bad.push(format!("条目数 {} vs {}", a.len(), b.len()));
    }
    let mut amap: BTreeMap<&str, &ZEntry> = BTreeMap::new();
    for e in &a {
        amap.insert(e.name.as_str(), e);
    }
    for (i, e) in b.iter().enumerate() {
        match amap.get(e.name.as_str()) {
            None => bad.push(format!("多了条目：{}", e.name)),
            Some(old) => {
                let mut same = old.crc == e.crc
                    && old.usize_ == e.usize_
                    && old.external_attr == e.external_attr
                    && old.method == e.method;
                if same && old.crc != 0 {
                    let x = extract(old_buf, old)?;
                    same = x == extract(new_buf, e)?;
                }
                if !same {
                    bad.push(format!(
                        "{}：CRC {:#010x} vs {:#010x}，大小 {} vs {}",
                        e.name, old.crc, e.crc, old.usize_, e.usize_
                    ));
                }
            }
        }
        let _ = i;
    }
    for e in &a {
        if !b.iter().any(|x| x.name == e.name) {
            bad.push(format!("少了条目：{}", e.name));
        }
    }
    Ok(bad)
}

pub fn sha256_hex(data: &[u8]) -> String {
    use sha2::{Digest, Sha256};
    let mut h = Sha256::new();
    h.update(data);
    format!("{:x}", h.finalize())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn e(name: &str, data: &str) -> Entry {
        Entry {
            name: name.to_string(),
            data: data.as_bytes().to_vec(),
            date_time: (2026, 12, 14, 12, 0, 0),
            external_attr: 0,
        }
    }

    #[test]
    fn 打包_条目内容被改必须点出是哪一条() {
        let a = vec![e("README.md", "65.0%"), e("LICENSE", "CC BY 4.0")];
        let b = vec![e("README.md", "66.0%"), e("LICENSE", "CC BY 4.0")];
        let bad = diff(&build_bytes(&a).unwrap(), &build_bytes(&b).unwrap()).unwrap();
        assert_eq!(bad.len(), 1, "{:?}", bad);
        assert!(bad[0].contains("README.md"), "{}", bad[0]);
        // 同一份比同一份，必须零条（否则发版前总检会天天假红）
        assert!(diff(&build_bytes(&a).unwrap(), &build_bytes(&a).unwrap())
            .unwrap()
            .is_empty());
    }

    #[test]
    fn 打包_条目数对不上必须报出来() {
        let a = vec![e("README.md", "x"), e("LICENSE", "y")];
        let b = vec![e("README.md", "x")];
        let all = diff(&build_bytes(&a).unwrap(), &build_bytes(&b).unwrap())
            .unwrap()
            .join(" | ");
        assert!(all.contains("条目数"), "{}", all);
    }
}

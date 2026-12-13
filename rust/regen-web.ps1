# 用内嵌题库重新生成页面数据，换进两份页面副本
$ErrorActionPreference = "Stop"
$env:CARGO_TARGET_DIR = "F:\Temp\mb-target"
$mbench = "$env:CARGO_TARGET_DIR\release\mbench.exe"
$repo = Split-Path $PSScriptRoot -Parent
$tmp = Join-Path $env:TEMP "mb_data_new.txt"
& $mbench emit-web --out $tmp
$new = (Get-Content $tmp -Raw -Encoding UTF8).Trim()

foreach ($p in @("$repo\bench\_发布\web\记忆库评测器.html", "$repo\bench\记忆库评测器.html")) {
    $t = Get-Content $p -Raw -Encoding UTF8
    $i = $t.IndexOf("const DATA = ")
    if ($i -lt 0) { throw "$p 里找不到 const DATA" }
    $j = $t.IndexOf(";", $i)
    $old = $t.Substring($i, $j - $i + 1)
    $t = $t.Substring(0, $i) + $new + $t.Substring($j + 1)
    [IO.File]::WriteAllText($p, $t, (New-Object Text.UTF8Encoding $false))
    Write-Host "换了 $p（原 $(($old.Length)) 字符 → 新 $($new.Length) 字符）"
}
Write-Host "跑 python tools\页面一致性检查.py 验两份 MD5 一致。"

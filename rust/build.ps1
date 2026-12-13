# 构建 + 跑测试（Windows：中文路径下必须把 target 放到 ASCII 目录，否则 mingw 链接器报错）
$ErrorActionPreference = "Stop"
$env:CARGO_TARGET_DIR = "F:\Temp\mb-target"
Push-Location $PSScriptRoot\mbench
try {
    cargo build --release
    cargo test --release
    Write-Host ""
    Write-Host "mbench.exe 在 $env:CARGO_TARGET_DIR\release\mbench.exe"
} finally {
    Pop-Location
}

param($port = 7859, $dir = 'F:\Temp\holdA')
$root = 'F:\AI-WORK\记忆库\repo'
Remove-Item $dir -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory $dir | Out-Null
$env:MNEMO_TOKEN = 'bench-local-2026'
$p = Start-Process -FilePath "F:\Temp\mb_svc\runtime\python.exe" `
    -ArgumentList @('scripts\run_local.py', '--host', '127.0.0.1', '--port', "$port",
                    '--data', $dir, '--models', 'F:\Temp\mb_svc\models') `
    -WorkingDirectory $root -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput "$dir.out" -RedirectStandardError "$dir.err"
Start-Sleep -Seconds 26
try {
    $h = Invoke-RestMethod -Uri "http://127.0.0.1:$port/health" -Headers @{Authorization = 'Bearer bench-local-2026'}
    Write-Output "health ok $($h.version) embed=$($h.embed_quality)"
} catch {
    Write-Output ("health 失败：" + $_.Exception.Message)
    Get-Content "$dir.err" -Tail 8
    Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
    return
}
& "F:\Temp\mb_svc\runtime\python.exe" F:\Temp\fill.py $port 2>&1 | ForEach-Object { $_ }
& "F:\Temp\mb_svc\runtime\python.exe" F:\Temp\exp_hold.py $port 2>&1 | ForEach-Object { $_ }
Stop-Process -Id $p.Id -Force
Write-Output "已停 $port"

# 🔥 M3 15분 골든크로스 Freqtrade OKX 모의 봇(ETH-USDT-SWAP · MU-USDT-SWAP)을 Windows 작업 스케줄러에 등록 — PC 가 켜져 있는 동안 계속 돎
#   등록:  powershell -ExecutionPolicy Bypass -File scripts\register_freqtrade_okx_task.ps1
#   해제:  powershell -ExecutionPolicy Bypass -File scripts\register_freqtrade_okx_task.ps1 -Unregister
#          (해제해도 돌고 있는 봇은 그대로 → .env.local FREQTRADE_OKX_ON=0 으로 1분 안에 멈춤)
#   수동 실행: Start-ScheduledTask -TaskName "EllieTrading_FreqtradeOkx_ETH"
# 종목마다 작업 하나 (EllieTrading_FreqtradeOkx_ETH · _MU). 로그온할 때 + 5분마다 시작을 시도함.
# 이미 돌고 있으면 새로 안 띄움(IgnoreNew + run.py 잠금 파일), 죽었으면 5분 안에 다시 뜸, 재부팅 뒤 로그온하면 다시 뜸.
# 켜고 끄기: .env.local FREQTRADE_OKX_ON=1 (다른 값이면 시작 안 함, 돌던 봇도 1분 안에 멈춤). 종목만 빼려면 FREQTRADE_OKX_INST.
# 가상환경: 저장소 .ftvenv (Python 3.13 + freqtrade==2026.11 + python-dotenv), 만드는 법은 docs/wiki/bulljang/freqtrade.md
param(
    [string]$DataRoot = "",
    [switch]$Unregister
)

$ProjectRoot = Split-Path -Parent $PSScriptRoot
if (-not $DataRoot) { $DataRoot = $ProjectRoot }
$Insts = @{ "ETH" = "ETH-USDT-SWAP"; "MU" = "MU-USDT-SWAP" }

if ($Unregister) {
    foreach ($k in $Insts.Keys) {
        Unregister-ScheduledTask -TaskName "EllieTrading_FreqtradeOkx_$k" -Confirm:$false -ErrorAction SilentlyContinue
    }
    "해제함 (돌고 있는 봇은 FREQTRADE_OKX_ON=0 으로 멈춤)"
    return
}

$Python = Join-Path $DataRoot ".ftvenv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    throw "Freqtrade 가상환경 python을 찾을 수 없습니다: $Python"
}
$Runner = Join-Path $ProjectRoot "freqtrade_strategies\okx_demo\run.py"
New-Item -ItemType Directory -Force (Join-Path $DataRoot "data\logs") | Out-Null

foreach ($k in $Insts.Keys) {
    $inst = $Insts[$k]
    $TaskName = "EllieTrading_FreqtradeOkx_$k"
    $log = Join-Path $DataRoot "data\logs\freqtrade_okx_$k.log"
    # 창 없이 (conhost --headless), -X utf8 은 로그에 한글·이모지 쓰기용
    $action = New-ScheduledTaskAction `
        -Execute "$env:WINDIR\System32\conhost.exe" `
        -Argument "--headless cmd.exe /c `"`"$Python`" -X utf8 `"$Runner`" --inst $inst --root `"$DataRoot`" >> `"$log`" 2>&1`"" `
        -WorkingDirectory $DataRoot

    $logon = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
    $every = New-ScheduledTaskTrigger -Once -At (Get-Date).Date `
        -RepetitionInterval (New-TimeSpan -Minutes 5) `
        -RepetitionDuration (New-TimeSpan -Days 3650)

    $settings = New-ScheduledTaskSettingsSet `
        -StartWhenAvailable `
        -DontStopIfGoingOnBatteries `
        -AllowStartIfOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -MultipleInstances IgnoreNew

    Register-ScheduledTask `
        -TaskName $TaskName `
        -Description "Ellie trading: 🔥 M3 15분 골든크로스 Freqtrade OKX 모의 봇 $inst (freqtrade_strategies/okx_demo/run.py, 스위치 FREQTRADE_OKX_ON)" `
        -Action $action `
        -Trigger @($logon, $every) `
        -Settings $settings `
        -Force | Out-Null
}

Get-ScheduledTask -TaskName "EllieTrading_FreqtradeOkx_*" | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime

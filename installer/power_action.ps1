# Запускается задачей «CarWashCRM Night»: предупреждает, делает копию базы и выключает компьютер.
param([ValidateSet('hibernate', 'shutdown')][string]$Mode = 'hibernate', [int]$DelayMinutes = 5)
$ErrorActionPreference = 'Continue'
$Root = 'C:\CarWashCRM'
$log = Join-Path $Root 'logs\power.log'

function Write-Log([string]$Text) {
    Add-Content -Path $log -Encoding UTF8 -Value ('{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $Text)
}

$what = if ($Mode -eq 'shutdown') { 'выключится' } else { 'уйдёт в гибернацию до утра' }
Write-Log "Выключение по расписанию ($Mode) через $DelayMinutes мин."
# msg.exe есть не во всех выпусках Windows; без него предупреждения на экране не будет.
$msg = Join-Path $env:SystemRoot 'System32\msg.exe'
if (Test-Path $msg) {
    & $msg * "/TIME:$($DelayMinutes * 60)" "Через $DelayMinutes мин. компьютер $what. Сохраните работу. Отменить: ярлык «Настройка компьютера мойки», пункт 5."
}
Start-Sleep -Seconds ($DelayMinutes * 60)

$env:PYTHONUTF8 = '1'
$python = Join-Path $Root 'python\python.exe'
$tools = Join-Path $Root 'app\installer\crm_tools.py'
$result = & $python -X utf8 -B $tools backup 2>&1 | Out-String
Write-Log ('Копия базы: ' + $result.Trim())

if ($Mode -eq 'shutdown') { & shutdown.exe /s /f /t 0 } else { & shutdown.exe /h }
Write-Log "Команда выключения отдана, код $LASTEXITCODE."

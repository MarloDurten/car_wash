# Останавливает CRM и убирает её из системы. Данные в C:\CarWashCRM остаются.
. (Join-Path $PSScriptRoot 'common.ps1')
Write-Step 'Удаление программы'
$python = Join-Path $Root 'python\python.exe'
if (Get-Service $PgService -ErrorAction SilentlyContinue) {
    Start-Service $PgService
    Invoke-Tool $python @((Join-Path $Root 'app\installer\crm_tools.py'), 'backup')
}
foreach ($task in $WebTask, $BackupTask, $OffTask, $WakeTask) {
    Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $task -Confirm:$false -ErrorAction SilentlyContinue
}
if (Get-Service $PgService -ErrorAction SilentlyContinue) {
    Stop-Service $PgService
    Invoke-Tool (Join-Path $Root 'pgsql\bin\pg_ctl.exe') @('unregister', '-N', $PgService)
}
Remove-NetFirewallRule -DisplayName $FirewallRule -ErrorAction SilentlyContinue
# Сон и пробуждение возвращаются такими, какими были до программы.
try {
    if ((Read-Settings).SleepBefore) { Disable-KeepAwake }
    Remove-PowerSchedule
} catch {
    Write-Host "Настройки сна не вернулись: $($_.Exception.Message)" -ForegroundColor Yellow
}
$desktop = [Environment]::GetFolderPath('CommonDesktopDirectory')
foreach ($name in 'Автомойка.url', 'Инструкции для автомойки.lnk', $SettingsLink, 'CRM автомойки.url', 'Инструкции CRM.lnk') {
    Remove-Item (Join-Path $desktop $name) -ErrorAction SilentlyContinue
}
Remove-Item (Join-Path $Root 'installed.txt') -ErrorAction SilentlyContinue
Write-Host "`nПрограмма отключена. База, фото и копии остались в $Root." -ForegroundColor Green
Write-Host 'Если они больше не нужны, удалите эту папку вручную.'

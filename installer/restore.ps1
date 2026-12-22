# Возвращает базу CRM к сохранённой копии.
. (Join-Path $PSScriptRoot 'common.ps1')
$env:PYTHONUTF8 = '1'
$python = Join-Path $Root 'python\python.exe'
$tools = Join-Path $Root 'app\installer\crm_tools.py'
$copies = @(Get-ChildItem (Join-Path $Root 'backups') -Filter 'crm_*.dump' | Sort-Object Name -Descending)
if ($copies.Count -eq 0) { throw 'Копий базы нет.' }
Write-Step 'Копии базы, новые сверху'
for ($i = 0; $i -lt $copies.Count; $i++) {
    # Дата берётся из имени файла: после копирования с флешки дата самого файла бывает другой.
    $when = $copies[$i].BaseName.Substring(4)
    $taken = [datetime]::MinValue
    if ([datetime]::TryParseExact($when, 'yyyy-MM-dd_HHmmss', [Globalization.CultureInfo]::InvariantCulture, 'None', [ref]$taken)) {
        $when = $taken.ToString('dd.MM.yyyy HH:mm')
    }
    Write-Host ('{0,3}. {1}' -f ($i + 1), $when)
}
$number = 0
if (-not [int]::TryParse((Read-Host 'Номер копии'), [ref]$number) -or $number -lt 1 -or $number -gt $copies.Count) {
    throw 'Такой копии нет.'
}
Stop-ScheduledTask -TaskName $WebTask -ErrorAction SilentlyContinue
try {
    Invoke-Tool $python @($tools, 'restore', $copies[$number - 1].FullName)
} finally {
    Start-ScheduledTask -TaskName $WebTask
}
Write-Host 'Готово, программа снова работает.' -ForegroundColor Green

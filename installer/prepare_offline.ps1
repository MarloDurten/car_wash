# Запускается на компьютере с интернетом. Собирает installer\packages,
# после чего папку проекта можно перенести на точку и установить без интернета.
. (Join-Path $PSScriptRoot 'common.ps1')
Assert-Windows
Write-Step 'Собираю комплект для установки без интернета'
Get-AllPackages
$total = Get-ChildItem $Packages -Recurse -File | Measure-Object -Property Length -Sum
$size = [math]::Round($total.Sum / 1048576)
Write-Host ("`nГотово: {0} ({1} МБ)" -f $Packages, $size) -ForegroundColor Green
Write-Host 'Скопируйте всю папку проекта на флешку и на точке запустите installer\install.bat.'

# Настройка компьютера мойки: запуск программы вместе с Windows, сон, выключение на ночь и включение утром.
. (Join-Path $PSScriptRoot 'common.ps1')
$App = Join-Path $Root 'app'
$PowerScript = Join-Path $App 'installer\power_action.ps1'
$DayNames = @('пн', 'вт', 'ср', 'чт', 'пт', 'сб', 'вс')
$DayEnum = @('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')

$identity = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Запустите ярлык «Настройка компьютера мойки» или installer\settings.bat: он попросит права администратора.'
}
if (-not (Test-Path (Join-Path $Root 'installed.txt'))) {
    throw 'Программа ещё не установлена. Сначала запустите installer\install.bat.'
}

function Get-WebPort {
    $line = Select-String -Path (Join-Path $App '.env') -Pattern '^CRM_PORT=(\d+)' | Select-Object -First 1
    if ($line) { return [int]$line.Matches[0].Groups[1].Value }
    return 8000
}

function Test-Web {
    try {
        return (Invoke-WebRequest "http://localhost:$(Get-WebPort)/login/" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200
    } catch { return $false }
}

function Get-Autostart {
    $task = Get-ScheduledTask -TaskName $WebTask -ErrorAction SilentlyContinue
    if (-not $task) { return $null }
    return $task.State -ne 'Disabled'
}

function Read-Choice([string]$Prompt) {
    $text = Read-Host $Prompt
    if ($null -eq $text) { return '' }
    return $text.Trim()
}

function Read-Yes([string]$Prompt) {
    return (Read-Choice "$Prompt 1 — да, Enter — нет") -eq '1'
}

function Read-Time([string]$Prompt) {
    while ($true) {
        $text = Read-Choice "$Prompt (например 22:00; Enter — отмена)"
        if (-not $text) { return $null }
        $text = $text -replace '[.,\-\s]', ':'
        if ($text -match '^([01]?\d|2[0-3]):([0-5]\d)$') { return '{0:00}:{1}' -f [int]$Matches[1], $Matches[2] }
        Write-Host '  Не понял время. Пример: 07:30' -ForegroundColor Yellow
    }
}

# Дни вводятся цифрами: русские буквы в консоли PowerShell читаются ненадёжно.
function Read-Days {
    Write-Host 'Рабочие дни: 1 — пн, 2 — вт, 3 — ср, 4 — чт, 5 — пт, 6 — сб, 7 — вс.'
    Write-Host 'Например 1-6 или 1,2,3,4,5. Enter — каждый день.'
    while ($true) {
        $text = Read-Choice 'Дни'
        if (-not $text) { return @() }
        $days = New-Object 'System.Collections.Generic.List[int]'
        $ok = $true
        foreach ($part in ($text -split '[,;\s]+' | Where-Object { $_ })) {
            if ($part -match '^([1-7])-([1-7])$' -and [int]$Matches[1] -le [int]$Matches[2]) {
                foreach ($d in [int]$Matches[1]..[int]$Matches[2]) { $days.Add($d) }
            } elseif ($part -match '^[1-7]$') {
                $days.Add([int]$part)
            } else {
                $ok = $false
            }
        }
        if ($ok -and $days.Count -gt 0) {
            $unique = @($days | Sort-Object -Unique)
            if ($unique.Count -eq 7) { return @() }
            return $unique
        }
        Write-Host '  Не понял. Пример: 1-6' -ForegroundColor Yellow
    }
}

function Format-Days($Days) {
    $list = @($Days | Where-Object { $_ })
    if ($list.Count -eq 0) { return 'каждый день' }
    return ($list | ForEach-Object { $DayNames[[int]$_ - 1] }) -join ', '
}

function New-DayTrigger([string]$Time, $Days) {
    $at = [datetime]::ParseExact($Time, 'HH:mm', [Globalization.CultureInfo]::InvariantCulture)
    $list = @($Days | Where-Object { $_ })
    if ($list.Count -eq 0) { return New-ScheduledTaskTrigger -Daily -At $at }
    $names = $list | ForEach-Object { $DayEnum[[int]$_ - 1] }
    return New-ScheduledTaskTrigger -Weekly -WeeksInterval 1 -DaysOfWeek $names -At $at
}

function Enable-Hibernation {
    $ErrorActionPreference = 'Continue'
    & powercfg.exe /hibernate on 2>$null | Out-Null
    $code = $LASTEXITCODE
    $flag = (Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\Power' -Name HibernateEnabled -ErrorAction SilentlyContinue).HibernateEnabled
    return ($code -eq 0 -and $flag -eq 1)
}

function Get-ScheduleState {
    $schedule = (Read-Settings).Schedule
    if (-not $schedule) { return $null }
    if (-not (Get-ScheduledTask -TaskName $OffTask -ErrorAction SilentlyContinue)) { return $null }
    return $schedule
}

function Show-Status {
    Write-Step 'Сейчас'
    $port = Get-WebPort
    if (Test-Web) { Write-Host "  Программа работает: http://localhost:$port/" -ForegroundColor Green }
    else { Write-Host '  Программа не отвечает.' -ForegroundColor Yellow }

    $auto = Get-Autostart
    if ($null -eq $auto) { Write-Host '  Запуск вместе с Windows: не настроен. Запустите install.bat ещё раз.' -ForegroundColor Yellow }
    elseif ($auto) { Write-Host '  Запуск вместе с Windows: включён.' }
    else { Write-Host '  Запуск вместе с Windows: выключен. После перезагрузки программу придётся запускать вручную.' -ForegroundColor Yellow }

    $standby = Get-SleepSetting 'STANDBYIDLE'
    if (Test-KeepAwake) { Write-Host '  Сон и гибернация без дела: запрещены.' }
    elseif ($standby -and $standby.AC -gt 0) { Write-Host ('  Компьютер засыпает, если им не пользоваться {0} мин. Программа в это время недоступна.' -f [math]::Round($standby.AC / 60)) -ForegroundColor Yellow }
    else { Write-Host '  Компьютер может уходить в гибернацию без дела.' -ForegroundColor Yellow }

    $schedule = Get-ScheduleState
    if (-not $schedule) { Write-Host '  Выключение на ночь: не настроено.' }
    elseif ($schedule.Mode -eq 'hibernate') {
        Write-Host ('  Расписание ({0}): в {1} гибернация, в {2} компьютер включается сам.' -f (Format-Days $schedule.Days), $schedule.Off, $schedule.Wake)
    } else {
        Write-Host ('  Расписание ({0}): в {1} полное выключение.' -f (Format-Days $schedule.Days), $schedule.Off)
    }

    $source = $DefaultUpdateRepo
    if (Test-Path $UpdateConfigFile) {
        try { $source = (Get-Content $UpdateConfigFile -Raw -Encoding UTF8 | ConvertFrom-Json).Repo } catch { }
    }
    Write-Host ('  Версия программы: {0}. Обновления с GitHub: {1}.' -f (Get-InstalledVersion), $source)
}

function Invoke-Update([switch]$Configure) {
    $script = Join-Path $PSScriptRoot 'update.ps1'
    if ($Configure) { & $script -Configure } else { & $script }
}

function Switch-Autostart {
    $auto = Get-Autostart
    if ($null -eq $auto) { throw 'Задача запуска программы не найдена. Запустите install.bat ещё раз.' }
    if ($auto) {
        Disable-ScheduledTask -TaskName $WebTask | Out-Null
        Write-Host 'Готово: после перезагрузки программа сама не запустится. Сейчас она продолжает работать.' -ForegroundColor Green
    } else {
        Enable-ScheduledTask -TaskName $WebTask | Out-Null
        Write-Host 'Готово: программа будет запускаться вместе с Windows, вход в систему не нужен.' -ForegroundColor Green
    }
}

function Switch-KeepAwake {
    if (Test-KeepAwake) {
        if ((Get-ScheduleState) -and (Get-ScheduleState).Mode -eq 'hibernate') {
            Write-Host 'Включено расписание: после утреннего включения компьютер может сразу уснуть снова.' -ForegroundColor Yellow
            if (-not (Read-Yes 'Всё равно разрешить сон?')) { Write-Host 'Оставил как было.'; return }
        }
        Disable-KeepAwake
        Write-Host 'Готово: компьютер снова засыпает по настройкам Windows. Пока он спит, программа недоступна.' -ForegroundColor Green
    } else {
        Enable-KeepAwake
        Write-Host 'Готово: компьютер не будет засыпать и уходить в гибернацию сам. Экран гаснуть может, это не мешает.' -ForegroundColor Green
    }
}

function Set-Schedule {
    Write-Host "`nКак выключать компьютер на ночь:"
    Write-Host '  1 — гибернация: открытые окна сохраняются, утром компьютер включится сам (рекомендуется)'
    Write-Host '  2 — полное выключение: утром компьютер включит человек или настройка BIOS'
    $choice = Read-Choice 'Выбор'
    $mode = $null
    if ($choice -eq '1') { $mode = 'hibernate' } elseif ($choice -eq '2') { $mode = 'shutdown' }
    if (-not $mode) { Write-Host 'Отменено.'; return }
    if ($mode -eq 'hibernate' -and -not (Enable-Hibernation)) {
        Write-Host 'На этом компьютере гибернация недоступна. Выберите полное выключение.' -ForegroundColor Yellow
        return
    }

    $off = Read-Time 'Во сколько выключать'
    if (-not $off) { Write-Host 'Отменено.'; return }
    $wake = $null
    if ($mode -eq 'hibernate') {
        $wake = Read-Time 'Во сколько включать'
        if (-not $wake) { Write-Host 'Отменено.'; return }
        if ($wake -eq $off) { Write-Host 'Время включения и выключения совпадает. Отменено.' -ForegroundColor Yellow; return }
    }
    $days = Read-Days

    $system = New-ScheduledTaskPrincipal -UserId 'S-1-5-18' -LogonType ServiceAccount -RunLevel Highest
    # Без StartWhenAvailable: пропущенное выключение не должно срабатывать при следующем включении.
    $offSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew
    $offAction = New-ScheduledTaskAction -Execute 'powershell.exe' `
        -Argument ('-NoProfile -ExecutionPolicy Bypass -File "{0}" -Mode {1}' -f $PowerScript, $mode)
    Register-ScheduledTask -TaskName $OffTask -Force -Action $offAction -Settings $offSettings `
        -Trigger (New-DayTrigger $off $days) -Principal $system | Out-Null

    if ($mode -eq 'hibernate') {
        $wakeSettings = New-ScheduledTaskSettingsSet -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
        $wakeAction = New-ScheduledTaskAction -Execute 'schtasks.exe' -Argument ('/Run /TN "{0}"' -f $WebTask)
        Register-ScheduledTask -TaskName $WakeTask -Force -Action $wakeAction -Settings $wakeSettings `
            -Trigger (New-DayTrigger $wake $days) -Principal $system | Out-Null
        # Разрешить таймеры пробуждения и не давать компьютеру снова уснуть после утреннего включения.
        try { Set-SleepSetting 'RTCWAKE' 1 1 }
        catch { Write-Host 'Не удалось включить таймеры пробуждения в настройках питания.' -ForegroundColor Yellow }
        $unattended = Get-SleepSetting 'UNATTENDSLEEP'
        if ($unattended -and -not (Read-Settings).UnattendBefore) { Set-Setting 'UnattendBefore' $unattended }
        if ($unattended) { Set-SleepSetting 'UNATTENDSLEEP' 0 0 }
        if (-not (Test-KeepAwake)) { Enable-KeepAwake; Write-Host 'Заодно запретил сон днём, иначе после включения компьютер уснёт снова.' }
    } else {
        Unregister-ScheduledTask -TaskName $WakeTask -Confirm:$false -ErrorAction SilentlyContinue
    }

    Set-Setting 'Schedule' ([pscustomobject]@{ Mode = $mode; Off = $off; Wake = $wake; Days = @($days | Where-Object { $_ }) })
    Write-Host ''
    Write-Host ('Готово ({0}).' -f (Format-Days $days)) -ForegroundColor Green
    Write-Host "За 5 минут до выключения на экране появится предупреждение, затем программа сделает копию базы."
    if ($mode -eq 'hibernate') {
        Write-Host "Проверьте один раз: компьютер должен проснуться в $wake. Если не проснулся, в BIOS запрещены таймеры пробуждения."
    } else {
        Write-Host 'Windows не умеет включать выключенный компьютер. Чтобы он включался сам, в BIOS включите' -ForegroundColor Yellow
        Write-Host '«Power On By RTC» (иногда «RTC Alarm» или «Resume By Alarm») и задайте там время включения.' -ForegroundColor Yellow
        Write-Host 'Там же полезно «Restore on AC Power Loss: Power On»: компьютер включится сам после отключения света.' -ForegroundColor Yellow
    }
}

function Remove-Schedule {
    if (-not (Get-ScheduleState)) { Write-Host 'Расписания нет.'; return }
    Remove-PowerSchedule
    Write-Host 'Готово: компьютер больше не выключается и не включается по расписанию.' -ForegroundColor Green
}

function Stop-PlannedShutdown {
    $ErrorActionPreference = 'Continue'
    Stop-ScheduledTask -TaskName $OffTask -ErrorAction SilentlyContinue
    & shutdown.exe /a 2>$null | Out-Null
    Write-Host 'Выключение отменено. Завтра расписание сработает как обычно.' -ForegroundColor Green
}

function Start-Web {
    if (Test-Web) { Write-Host 'Программа уже работает.'; return }
    $auto = Get-Autostart
    if ($null -eq $auto) { throw 'Задача запуска программы не найдена. Запустите install.bat ещё раз.' }
    # Выключенную задачу Windows не запускает: включаем на время запуска.
    if (-not $auto) { Enable-ScheduledTask -TaskName $WebTask | Out-Null }
    Start-ScheduledTask -TaskName $WebTask
    if (-not $auto) { Disable-ScheduledTask -TaskName $WebTask | Out-Null }
    Write-Host 'Запускаю...'
    foreach ($i in 1..30) {
        if (Test-Web) { Write-Host 'Программа работает.' -ForegroundColor Green; return }
        Start-Sleep -Seconds 2
    }
    Write-Host "Программа не ответила. Журнал: $Root\logs\crm.log" -ForegroundColor Yellow
}

function Stop-Web {
    if (-not (Read-Yes 'Сотрудники не смогут работать, пока программа выключена. Остановить?')) { Write-Host 'Отменено.'; return }
    Stop-ScheduledTask -TaskName $WebTask -ErrorAction SilentlyContinue
    $python = Join-Path $Root 'python\python.exe'
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.ExecutablePath -eq $python -and $_.CommandLine -match 'serve' } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Write-Host 'Программа остановлена.' -ForegroundColor Green
}

$running = $true
while ($running) {
    Show-Status
    $auto = Get-Autostart
    Write-Host "`nЧто сделать:"
    if ($auto) { Write-Host '  1 — выключить запуск программы вместе с Windows' } else { Write-Host '  1 — включить запуск программы вместе с Windows' }
    if (Test-KeepAwake) { Write-Host '  2 — разрешить компьютеру засыпать' } else { Write-Host '  2 — запретить сон и гибернацию' }
    Write-Host '  3 — настроить выключение на ночь и включение утром'
    Write-Host '  4 — убрать расписание'
    Write-Host '  5 — отменить выключение, которое уже началось'
    Write-Host '  6 — запустить программу сейчас'
    Write-Host '  7 — остановить программу сейчас'
    Write-Host '  8 — обновить программу через интернет'
    Write-Host '  9 — настроить, откуда брать обновления'
    Write-Host '  0 — выйти'
    try {
        switch (Read-Choice 'Номер') {
            '1' { Switch-Autostart }
            '2' { Switch-KeepAwake }
            '3' { Set-Schedule }
            '4' { Remove-Schedule }
            '5' { Stop-PlannedShutdown }
            '6' { Start-Web }
            '7' { Stop-Web }
            '8' { Invoke-Update }
            '9' { Invoke-Update -Configure }
            '0' { $running = $false }
            ''  { $running = $false }
            default { Write-Host 'Нет такого пункта.' -ForegroundColor Yellow }
        }
    } catch {
        Write-Host "Не получилось: $($_.Exception.Message)" -ForegroundColor Red
    }
}

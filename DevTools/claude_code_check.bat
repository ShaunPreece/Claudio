@echo off
rem Claude Code check, for a Claudio tester whose sign-in or sessions fail.
rem Runs each command Claudio runs to find and ask Claude Code, the way
rem Claudio runs it (through cmd.exe, its input left open and never written
rem to), times it, and ends any that does not finish. Writes "Claude Code
rem check.txt" to the desktop, with the email address and organisation taken
rem out. Takes up to five minutes when something hangs.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$t = Get-Content -Raw -LiteralPath '%~f0'; Invoke-Expression ($t.Substring($t.IndexOf('#' + 'POWERSHELL' + '#') + 12))"
echo.
pause
exit /b
#POWERSHELL#
$report = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Claude Code check.txt'
$lines = New-Object System.Collections.Generic.List[string]

function Say($text) {
    $lines.Add($text)
    Write-Host $text
}

function Clean($text) {
    if (-not $text) { return '' }
    $text = $text -replace "$([char]27)\[[0-9;?]*[A-Za-z]", ''
    $text = $text -replace '("(email|emailAddress|orgId|orgName|organizationName|accountUuid|storedLoginOrganizationUuid|organizationUuid)"\s*:\s*)"[^"]*"', '$1"(removed)"'
    $text = $text -replace '[\w.+-]+@[\w-]+\.[\w.-]+', '(email removed)'
    $kept = $text -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -First 60
    return ($kept -join "`r`n")
}

# One command, through cmd /c as Claudio runs it. $closeInput gives the
# program end of input at once, which Claudio never does.
function Run($label, $command, $seconds, [switch]$closeInput) {
    Say ''
    Say "== $label"
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = 'cmd.exe'
    $info.Arguments = "/c $command"
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $process = [Diagnostics.Process]::Start($info)
    if ($closeInput) { $process.StandardInput.Close() }
    $out = $process.StandardOutput.ReadToEndAsync()
    $err = $process.StandardError.ReadToEndAsync()
    $finished = $process.WaitForExit($seconds * 1000)
    if ($finished) {
        $process.WaitForExit()
        Say ('Finished in {0:N1} seconds, exit code {1}.' -f $clock.Elapsed.TotalSeconds, $process.ExitCode)
    } else {
        Say "DID NOT FINISH within $seconds seconds, so it was ended."
        & taskkill.exe /F /T /PID $process.Id 2>&1 | Out-Null
    }
    [void]$out.Wait(3000)
    [void]$err.Wait(3000)
    if ($out.IsCompleted -and $out.Result.Trim()) { Say 'Output:'; Say (Clean $out.Result) }
    if ($err.IsCompleted -and $err.Result.Trim()) { Say 'Errors:'; Say (Clean $err.Result) }
    return $finished
}

Say "Claude Code check, $(Get-Date -Format 'd MMMM yyyy HH:mm')"
Say "Windows: $([Environment]::OSVersion.VersionString), $env:PROCESSOR_ARCHITECTURE"
Say "PATHEXT: $env:PATHEXT"
Say 'PATH:'
$env:PATH -split ';' | Where-Object { $_ } | ForEach-Object { Say "  $_" }

[void](Run 'Where claude is on the path' 'where claude' 15)
[void](Run 'Node version' 'node --version' 15)
[void](Run 'npm version' 'npm --version' 30)
[void](Run 'Claude Code version' 'claude --version' 20)
$answered = Run 'claude doctor, as Claudio runs it' 'claude doctor' 90
if (-not $answered) {
    [void](Run 'claude doctor again, with its input closed' 'claude doctor' 90 -closeInput)
}
[void](Run 'npm global folder' 'npm root -g' 45)

Say ''
Say '== Claude Code packages in npm folders'
$roots = @("$env:APPDATA\npm\node_modules")
try { $roots += (& cmd.exe /c 'npm root -g' 2>$null | Select-Object -Last 1) } catch {}
foreach ($root in ($roots | Where-Object { $_ } | Select-Object -Unique)) {
    $scope = Join-Path $root '@anthropic-ai'
    if (-not (Test-Path $scope)) { Say "$scope does not exist."; continue }
    Get-ChildItem $scope -Directory | ForEach-Object {
        $exe = Get-ChildItem $_.FullName -Recurse -Filter 'claude.exe' -ErrorAction SilentlyContinue | Select-Object -First 3
        if ($exe) {
            $exe | ForEach-Object { Say ("  {0} ({1:N0} bytes)" -f $_.FullName, $_.Length) }
        } else {
            Say "  $($_.FullName) (no claude.exe)"
        }
    }
}

[void](Run 'Who is signed in to Claude Code' 'claude auth status --json' 30)

Set-Content -LiteralPath $report -Value $lines -Encoding UTF8
Write-Host ''
Write-Host "Done. The report is on your desktop, called Claude Code check.txt. Please send it back."

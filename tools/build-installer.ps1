param([string]$Python = '', [string]$Payload = '', [string]$Output = '', [string]$Compiler = '', [switch]$EmployeeBuild)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path $PSScriptRoot -Parent
if (!$Python) { $Python = Join-Path $taskRoot '.venv\Scripts\python.exe' }
if (!$Payload) { $Payload = Join-Path $taskRoot 'dist\ShokoAnalytics' }
if (!$Output) { $Output = Join-Path $taskRoot 'build\installer' }
if (!$Compiler) {
    $taskTools = Join-Path $taskRoot 'runtime\installer-tools'
    $Compiler = Join-Path $taskTools 'inno\ISCC.exe'
    if (!(Test-Path -LiteralPath $Compiler)) {
        New-Item -ItemType Directory -Path $taskTools -Force | Out-Null
        $taskSetup = Join-Path $taskTools 'innosetup-6.7.3.exe'
        if (!(Test-Path -LiteralPath $taskSetup)) {
            Invoke-WebRequest -Uri 'https://github.com/jrsoftware/issrc/releases/download/is-6_7_3/innosetup-6.7.3.exe' -OutFile $taskSetup
        }
        if ((Get-FileHash -LiteralPath $taskSetup -Algorithm SHA256).Hash -ne '9C73C3BAE7ED48D44112A0F48E66742C00090BDB5BEF71D9D3C056C66E97B732') { throw 'Inno Setup compiler checksum mismatch' }
        $taskSignature = Get-AuthenticodeSignature -LiteralPath $taskSetup
        if ($taskSignature.Status -ne 'Valid' -or $taskSignature.SignerCertificate.Subject -notmatch 'Pyrsys') { throw 'Inno Setup compiler signature mismatch' }
        $taskArguments = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOICONS /SP- /CURRENTUSER /DIR="' + $taskTools + '\inno" /LOG="' + $taskTools + '\compiler-install.log"'
        $taskProcess = Start-Process -FilePath $taskSetup -ArgumentList $taskArguments -WindowStyle Hidden -PassThru
        if (!$taskProcess.WaitForExit(60000)) { throw 'Compiler setup did not finish in time' }
        if ($taskProcess.ExitCode -ne 0) { throw 'Compiler setup failed; see compiler-install.log' }
    }
}
[string[]]$taskMode = @(); if ($EmployeeBuild) { $taskMode += '--employee-build' }
& $Python -B "$PSScriptRoot\build_installer.py" --payload $Payload --output $Output --compiler $Compiler @taskMode
if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed' }

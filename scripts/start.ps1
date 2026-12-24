$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$action = [IO.Path]::GetFileNameWithoutExtension($MyInvocation.MyCommand.Name)
$runner = $env:ECO_PYTHON
if (-not $runner) {
    $runner = Join-Path $root '.venv/Scripts/python.exe'
    if (-not (Test-Path $runner)) { $runner = 'python' }
}
& $runner (Join-Path $PSScriptRoot 'ops.py') $action @args
exit $LASTEXITCODE

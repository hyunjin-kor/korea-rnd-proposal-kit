#requires -Version 5.1
<#
.SYNOPSIS
저장소 안의 가상환경에 국책 R&D 계획서 작성 키트 MCP 서버를 설치합니다.
.DESCRIPTION
Windows는 스크립트 실행을 기본으로 막습니다. -ExecutionPolicy Bypass는 이번 실행에만 적용되고 PC 설정은 바꾸지 않습니다.
.EXAMPLE
powershell -ExecutionPolicy Bypass -File .\scripts\setup-mcp.ps1 -WithHancom
.EXAMPLE
powershell -ExecutionPolicy Bypass -File .\scripts\setup-mcp.ps1 -Python 'C:\Python314\python.exe' -Workspace 'C:\내 과제\작업'
#>
[CmdletBinding()]
param(
    [string]$Python = 'python',
    [string]$Workspace,
    [switch]$WithHancom
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Quote-PowerShellArgument([string]$Value) {
    # PowerShell reads the typographic marks U+2018 to U+201B as single quotes too.
    return "'" + ($Value -replace "(['\u2018\u2019\u201A\u201B])", '$1$1') + "'"
}

function Test-Python([string]$Executable, [string[]]$Arguments, [string]$Modules) {
    $ErrorActionPreference = 'Continue'
    if (-not $Executable) { return $false }
    & $Executable @Arguments -c "import $Modules; sys.exit(0 if sys.version_info >= (3, 11) else 1)" 2>$null | Out-Null
    return ($LASTEXITCODE -eq 0)
}

function Find-Application([string]$Name) {
    $Found = Get-Command -Name $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $Found) { return $Found.Source }
}

try {
    if ($env:OS -ne 'Windows_NT') {
        throw '이 스크립트는 Windows용입니다. docs/MCP.md의 수동 명령을 쓰세요.'
    }

    $RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
    if (-not (Test-Path -LiteralPath (Join-Path $RepoRoot 'pyproject.toml') -PathType Leaf)) {
        throw 'pyproject.toml이 없습니다. 저장소 전체를 받아 압축을 푼 폴더에서 실행하세요.'
    }
    if ([string]::IsNullOrWhiteSpace($Workspace)) {
        $WorkspacePath = Join-Path $RepoRoot 'local\proposals'
    }
    else {
        # Windows PowerShell passes 'C:\my folder\' on with its closing quote and everything after it; folder completion adds that backslash.
        if ($Workspace.Contains('"')) { throw '-Workspace 경로 끝의 \를 지우고 다시 실행하세요.' }
        $WorkspacePath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Workspace)
        if ($WorkspacePath.Length -gt 3) { $WorkspacePath = $WorkspacePath.TrimEnd('\') }
    }
    if (Test-Path -LiteralPath $WorkspacePath) {
        if (-not (Test-Path -LiteralPath $WorkspacePath -PathType Container)) {
            throw '-Workspace에 파일 경로가 들어갔습니다. 폴더 경로를 지정하세요.'
        }
    }
    else {
        New-Item -ItemType Directory -Path $WorkspacePath -Force | Out-Null
    }

    # The python.org installer leaves PATH alone unless its box is ticked, but it installs the py launcher by default.
    $PythonExecutable = Find-Application $Python
    $PythonArguments = @()
    if ($Python -eq 'python' -and -not (Test-Python $PythonExecutable $PythonArguments 'sys')) {
        $PythonExecutable = Find-Application 'py'
        $PythonArguments = @('-3')
    }
    if (-not (Test-Python $PythonExecutable $PythonArguments 'sys')) {
        throw 'Python 3.11 이상을 찾지 못했습니다. https://www.python.org/downloads/windows/ 에서 설치하거나 -Python에 python.exe의 전체 경로를 지정하세요.'
    }

    $VenvDirectory = Join-Path $RepoRoot '.venv-mcp'
    $VenvPython = Join-Path $VenvDirectory 'Scripts\python.exe'
    $VenvAdvice = '.venv-mcp 폴더를 지우고 같은 명령을 다시 실행하세요. 이 폴더에는 설치한 프로그램만 있고 과제 자료는 없습니다.'
    if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
        if (Test-Path -LiteralPath $VenvDirectory) {
            throw ('.venv-mcp에 Python이 없습니다. ' + $VenvAdvice)
        }
        & $PythonExecutable @PythonArguments -m venv $VenvDirectory
        if ($LASTEXITCODE -ne 0) {
            throw '.venv-mcp를 만들지 못했습니다. 저장소 폴더에 쓸 수 있는지, 폴더 경로가 140자를 넘지 않는지 확인하세요.'
        }
    }
    if (-not (Test-Python $VenvPython @() 'sys, pip')) {
        throw ('기존 .venv-mcp의 Python이나 pip가 동작하지 않습니다. ' + $VenvAdvice)
    }

    $InstallTarget = '.'
    if ($WithHancom) {
        $InstallTarget = '.[hancom]'
    }
    Push-Location -LiteralPath $RepoRoot
    try {
        # pip writes notices to stderr. Under 'Stop', Windows PowerShell 5.1 turns that text into a terminating
        # error as soon as the caller captures the output (2>&1, *> log.txt).
        $ErrorActionPreference = 'Continue'
        & $VenvPython -m pip install --disable-pip-version-check $InstallTarget
        $InstallStatus = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($InstallStatus -ne 0) {
            throw '패키지 설치에 실패했습니다. 위의 pip 오류와 네트워크, Python 버전을 확인하세요. 저장소 폴더의 경로가 140자를 넘으면 짧은 곳으로 옮겨 다시 실행하세요.'
        }
    }
    finally {
        Pop-Location
    }

    $QuotedPython = Quote-PowerShellArgument $VenvPython
    $QuotedWorkspace = Quote-PowerShellArgument $WorkspacePath
    Write-Host ''
    Write-Host '설치했습니다. Codex와 Claude 설정은 바꾸지 않았습니다.'
    Write-Host ('작업 폴더: {0}' -f $WorkspacePath)
    Write-Host '설치 확인(한글을 실행하지 않습니다):'
    Write-Host ("& {0} -P -m korea_rnd_mcp doctor" -f $QuotedPython)
    Write-Host ''
    Write-Host '쓰는 프로그램 하나를 골라 아래 연결 명령을 직접 실행한 뒤 새 세션을 여세요.'
    Write-Host ''
    Write-Host 'Codex:'
    & $VenvPython -P -m korea_rnd_mcp config --workspace $WorkspacePath --client codex
    if ($LASTEXITCODE -ne 0) { throw 'Codex 연결 명령을 만들지 못했습니다.' }
    Write-Host ''
    Write-Host 'Claude Code(명령을 실행한 폴더에만 연결됩니다):'
    & $VenvPython -P -m korea_rnd_mcp config --workspace $WorkspacePath --client claude-code
    if ($LASTEXITCODE -ne 0) { throw 'Claude Code 연결 명령을 만들지 못했습니다.' }
    Write-Host ''
    Write-Host 'Claude Desktop: 아래 명령으로 출력한 JSON을 기존 설정의 mcpServers에 합치세요.'
    Write-Host ("& {0} -P -m korea_rnd_mcp config --workspace {1} --client claude-desktop" -f $QuotedPython, $QuotedWorkspace)
    Write-Host ''
    Write-Host '연결 범위, 첫 요청, 문제 해결은 docs/MCP.md에 있습니다.'
}
catch {
    [Console]::Error.WriteLine('setup-mcp: ' + $_.Exception.Message)
    exit 1
}

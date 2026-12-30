param(
    [ValidateSet("Copy", "Junction")]
    [string]$Mode = "Copy",

    [switch]$KeepConfig,

    [switch]$Force,

    [bool]$LinkAgents = $true
)

$ErrorActionPreference = "Stop"

$SkillDir = Split-Path -Parent $PSScriptRoot
$GlobalRoot = Join-Path $HOME ".agents\skills"
$TargetDir = Join-Path $GlobalRoot "meme-voice-dub"

function Sync-AgentLinks {
    param([string]$CanonicalDir)
    if (-not $LinkAgents) { return }
    # Antigravity natively discovers ~/.agents/skills; link sibling agent skill roots when present.
    $AgentRoots = @(
        (Join-Path $HOME ".claude\skills"),
        (Join-Path $HOME ".codex\skills")
    )
    foreach ($root in $AgentRoots) {
        if (-not (Test-Path $root)) { continue }
        $linkPath = Join-Path $root "meme-voice-dub"
        if (Test-Path $linkPath) {
            $existing = Get-Item $linkPath -Force
            if ($existing.LinkType -eq "Junction" -or $existing.LinkType -eq "SymbolicLink") {
                cmd /c rmdir "$linkPath"
                if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            } else {
                Remove-Item -Recurse -Force "$linkPath"
            }
        }
        New-Item -ItemType Junction -Path $linkPath -Target $CanonicalDir | Out-Null
        Write-Host "已联接 Agent 目录: $linkPath -> $CanonicalDir" -ForegroundColor Green
    }
}

Write-Host "=== 将 meme-voice-dub 同步到跨 Agent 全局目录 ===" -ForegroundColor Cyan
Write-Host "源目录: $SkillDir"
Write-Host "目标:   $TargetDir"
Write-Host "模式:   $Mode"

New-Item -ItemType Directory -Force -Path $GlobalRoot | Out-Null

if (Test-Path $TargetDir) {
    if (-not $Force) {
        Write-Warning "目标目录已存在: $TargetDir"
        Write-Host "如需覆盖更新，请追加 -Force（配合 -KeepConfig 可保留已有 .env 和 voices.yaml）。"
        exit 1
    }
}

if ($Mode -eq "Junction") {
    if (Test-Path $TargetDir) {
        $item = Get-Item $TargetDir -Force
        if ($item.LinkType -eq "Junction" -or $item.LinkType -eq "SymbolicLink") {
            cmd /c rmdir "$TargetDir"
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } else {
            Remove-Item -Recurse -Force "$TargetDir"
        }
    }
    New-Item -ItemType Junction -Path $TargetDir -Target $SkillDir | Out-Null
    Write-Host "已创建目录联接 (Junction): $TargetDir -> $SkillDir" -ForegroundColor Green
    Sync-AgentLinks -CanonicalDir $TargetDir
    Write-Host "现在所有项目及支持 .agents/skills 的 Agent 都可以直接调用本技能并共享模型与配置。"
    exit 0
}

# Copy mode: exclude large venvs, models, and caches
$BackupDir = $null
if ($KeepConfig -and (Test-Path $TargetDir)) {
    $BackupDir = Join-Path $env:TEMP ("meme_voice_dub_backup_" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
    foreach ($cfgName in @(".env", "voices.yaml")) {
        $srcCfg = Join-Path $TargetDir "config\$cfgName"
        if (Test-Path $srcCfg) {
            Copy-Item -Path $srcCfg -Destination (Join-Path $BackupDir $cfgName) -Force
        }
    }
}

if (Test-Path $TargetDir) {
    $item = Get-Item $TargetDir -Force
    if ($item.LinkType -eq "Junction" -or $item.LinkType -eq "SymbolicLink") {
        cmd /c rmdir "$TargetDir"
    } else {
        Remove-Item -Recurse -Force "$TargetDir"
    }
}

New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
$ExcludeDirs = @(".venv", ".venv-local", "models", "__pycache__", ".pytest_cache")

Get-ChildItem -Path $SkillDir -Recurse -Force | ForEach-Object {
    $rel = $_.FullName.Substring($SkillDir.Length).TrimStart('\', '/')
    $parts = $rel -split '[\\/]'
    foreach ($ex in $ExcludeDirs) {
        if ($parts -contains $ex) { return }
    }
    $dest = Join-Path $TargetDir $rel
    if ($_.PSIsContainer) {
        New-Item -ItemType Directory -Force -Path $dest | Out-Null
    } else {
        $destParent = Split-Path -Parent $dest
        if (-not (Test-Path $destParent)) {
            New-Item -ItemType Directory -Force -Path $destParent | Out-Null
        }
        Copy-Item -Path $_.FullName -Destination $dest -Force
    }
}

if ($BackupDir -and (Test-Path $BackupDir)) {
    foreach ($cfgName in @(".env", "voices.yaml")) {
        $bakCfg = Join-Path $BackupDir $cfgName
        if (Test-Path $bakCfg) {
            Copy-Item -Path $bakCfg -Destination (Join-Path $TargetDir "config\$cfgName") -Force
        }
    }
    Remove-Item -Recurse -Force $BackupDir
    Write-Host "已保留原有 config/.env 与 config/voices.yaml。" -ForegroundColor Green
}

Sync-AgentLinks -CanonicalDir $TargetDir

Write-Host "全局安装完成: $TargetDir" -ForegroundColor Green
Write-Host "首次在全局目录调用时运行一次 ``uv sync --directory `"$TargetDir\scripts`"`` 安装轻量依赖即可。"

param(
    [ValidateSet("0.6B", "1.7B")]
    [string]$ModelSize = "0.6B",

    [ValidateSet("modelscope", "huggingface")]
    [string]$Source = "modelscope",

    [string]$CudaIndex = "cu128"
)

$ErrorActionPreference = "Stop"

$ScriptsDir = $PSScriptRoot
$SkillDir = Split-Path -Parent $ScriptsDir
$VenvDir = Join-Path $ScriptsDir ".venv-local"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$ModelsDir = Join-Path $ScriptsDir "models"
$ModelRepo = "Qwen/Qwen3-TTS-12Hz-$ModelSize-Base"
$ModelTargetDir = Join-Path $ModelsDir "Qwen3-TTS-12Hz-$ModelSize-Base"
$ConfigPath = Join-Path $SkillDir "config\voices.yaml"

Write-Host "=== 安装本地离线语音克隆引擎 (Qwen3-TTS-$ModelSize-Base) ===" -ForegroundColor Cyan
Write-Host "目标虚拟环境: $VenvDir"
Write-Host "模型下载源:   $Source ($ModelRepo)"
Write-Host "PyTorch CUDA: $CudaIndex"

if (-not (Get-Command "uv" -ErrorAction SilentlyContinue)) {
    Write-Error "未找到 uv 命令，请先安装 uv (https://docs.astral.sh/uv/)。"
    exit 1
}

if (-not (Test-Path $VenvPython)) {
    Write-Host "`n[1/4] 创建独立 Python 3.12 虚拟环境..." -ForegroundColor Yellow
    uv venv --python 3.12 "$VenvDir"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    Write-Host "`n[1/4] 复用已有虚拟环境: $VenvDir" -ForegroundColor Green
}

Write-Host "`n[2/4] 安装 PyTorch CUDA ($CudaIndex)..." -ForegroundColor Yellow
$TorchUrl = "https://download.pytorch.org/whl/$CudaIndex"
uv pip install --python "$VenvPython" torch torchvision torchaudio --index-url "$TorchUrl"
if ($LASTEXITCODE -ne 0) {
    Write-Warning "PyTorch $CudaIndex 安装失败，可尝试指定 -CudaIndex cu124 或 -CudaIndex cu121 重试。"
    exit $LASTEXITCODE
}

Write-Host "`n[3/4] 安装 qwen-tts、soundfile 与下载工具..." -ForegroundColor Yellow
if ($Source -eq "modelscope") {
    uv pip install --python "$VenvPython" -U qwen-tts soundfile modelscope
} else {
    uv pip install --python "$VenvPython" -U qwen-tts soundfile "huggingface_hub[cli]"
}
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "`n[4/4] 下载模型权重到 $ModelTargetDir ..." -ForegroundColor Yellow
New-Item -ItemType Directory -Force -Path $ModelsDir | Out-Null

if ($Source -eq "modelscope") {
    & "$VenvPython" -c "from modelscope import snapshot_download; snapshot_download('$ModelRepo', local_dir=r'$ModelTargetDir')"
} else {
    & "$VenvPython" -c "from huggingface_hub import snapshot_download; snapshot_download(repo_id='$ModelRepo', local_dir=r'$ModelTargetDir')"
}
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# 将下载好的本地模型目录写入 config/voices.yaml
if (Test-Path $ConfigPath) {
    $NormalizedModelDir = $ModelTargetDir.Replace('\', '/')
    $UpdateScript = @"
from pathlib import Path
import yaml
p = Path(r'$ConfigPath')
data = yaml.safe_load(p.read_text(encoding='utf-8')) or {}
data.setdefault('defaults', {})['local_model_dir'] = r'$NormalizedModelDir'
data['defaults']['local_model_id'] = '$ModelRepo'
p.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding='utf-8')
print('已更新 voices.yaml -> local_model_dir =', r'$NormalizedModelDir')
"@
    $CorePython = Join-Path $ScriptsDir ".venv\Scripts\python.exe"
    if (Test-Path $CorePython) {
        & "$CorePython" -c $UpdateScript
    }
}

Write-Host "`n=== 安装完成！===" -ForegroundColor Green
Write-Host "运行以下命令验证环境："
Write-Host "  uv run --project `"$ScriptsDir`" python `"$ScriptsDir\dub.py`" doctor"

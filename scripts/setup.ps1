<#
  Setup + health check for the transcription pipeline.

      powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

  Safe to re-run: every step checks before acting. Re-run any time to see what
  is still broken.

      -VerifyOnly     check everything, install nothing
      -Force          recreate the venv from scratch

  Does NOT touch your HF_TOKEN — tokens are yours to set. Step 6 tells you how.
#>
[CmdletBinding()]
param([switch]$VerifyOnly, [switch]$Force)

$ErrorActionPreference = 'Continue'

# cu124 tops out at torch 2.6.0 - current torch (2.14) is served by cu126.
# If this ever 404s or resolves nothing, check which index carries your torch:
#   https://download.pytorch.org/whl/cu126/torch/
# sm_75 (Turing) is supported here; the sm_75 warnings you find online are
# about ARM/aarch64 builds, not Windows x86_64.
$CudaIndex = 'https://download.pytorch.org/whl/cu126'

$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root '.venv'
$py   = Join-Path $venv 'Scripts\python.exe'
$script:problems = @()

function Step($n, $msg) { Write-Host "`n[$n] $msg" -ForegroundColor Cyan }
function Ok($msg)       { Write-Host "    OK   $msg" -ForegroundColor Green }
function Warn($msg)     { Write-Host "    ..   $msg" -ForegroundColor Yellow }
function Bad($msg)      { Write-Host "    FAIL $msg" -ForegroundColor Red
                          $script:problems += $msg }

Write-Host "Transcription pipeline setup" -ForegroundColor White
Write-Host "  project: $root"

# --------------------------------------------------------------------------
Step 1 'Python 3.10-3.12'
# --------------------------------------------------------------------------
$base = $null
foreach ($v in '3.11', '3.12', '3.10') {
    if ((& py "-$v" -c 'print(1)' 2>$null) -eq '1') {
        $base = @('py', "-$v"); Ok "found python $v"; break
    }
}
if (-not $base) {
    $ver = (& python -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>$null)
    if ($ver -match '^3\.(1[012])$') { $base = @('python'); Ok "found python $ver" }
    else { Bad "no Python 3.10-3.12 (found: '$ver'). NeMo needs one. Install 3.11 from python.org." }
}

# --------------------------------------------------------------------------
Step 2 'virtual environment'
# --------------------------------------------------------------------------
if ($Force -and (Test-Path $venv) -and -not $VerifyOnly) {
    Warn 'removing existing .venv (-Force)'; Remove-Item -Recurse -Force $venv
}
if (Test-Path $py) {
    Ok '.venv exists'
} elseif ($VerifyOnly) {
    Bad '.venv missing (re-run without -VerifyOnly)'
} elseif ($base) {
    Warn 'creating .venv ...'
    # Two explicit cases: PowerShell's 1..0 counts DOWN, so $base[1..($n-1)] on a
    # one-element array yields $null,'python' rather than nothing.
    if ($base.Count -eq 1) { & $base[0] -m venv $venv }
    else                   { & $base[0] $base[1] -m venv $venv }
    if (Test-Path $py) { Ok 'created' } else { Bad 'venv creation failed' }
}

if (-not (Test-Path $py)) {
    Write-Host "`nCannot continue without a venv." -ForegroundColor Red; exit 1
}

# --------------------------------------------------------------------------
Step 3 'PyTorch with CUDA (must be installed BEFORE NeMo)'
# --------------------------------------------------------------------------
# pip only checks that "torch" is PRESENT, not which build it is. A CPU-only
# wheel already in the venv turns "pip install torch --index-url <cuda>" into a
# silent no-op: "Requirement already satisfied", nothing replaced, and every
# later step runs on the CPU ~50x slower. So read the build tag and force a
# replacement when it is wrong, rather than trusting pip to notice.
$t = & $py -c @"
try:
    import torch
    print(torch.__version__ + '|' + (torch.version.cuda or 'NONE'))
except ImportError:
    print('MISSING')
"@ 2>$null

$ver = ($t -split '\|')[0]
if ($t -eq 'MISSING' -or $t -like '*|NONE') {
    if ($VerifyOnly) {
        Bad "torch is $ver (CPU-only build) - re-run without -VerifyOnly to replace it"
    } else {
        if ($t -ne 'MISSING') {
            Warn "found CPU-only torch ($ver) - uninstalling before replacing it"
            & $py -m pip uninstall -y torch torchaudio
        }
        Warn "installing torch + torchaudio from $CudaIndex (~2.5 GB) ..."
        & $py -m pip install --quiet --upgrade pip
        & $py -m pip install --force-reinstall torch torchaudio --index-url $CudaIndex
        if ($LASTEXITCODE -ne 0) { Bad 'torch install failed' }
    }
} else {
    Ok "torch $ver, CUDA $(($t -split '\|')[1])"
}

# --------------------------------------------------------------------------
Step 4 'GPU visible to torch'
# --------------------------------------------------------------------------
$gpu = & $py -c @"
try:
    import torch
    if torch.cuda.is_available():
        p = torch.cuda.get_device_properties(0)
        print(f'{p.name}|{p.total_memory/1024**3:.1f}|{p.major}.{p.minor}')
    else:
        print('NOCUDA')
except Exception as e:
    print('ERR:' + e.__class__.__name__)
"@ 2>$null

if ($gpu -like 'ERR:*' -or -not $gpu) {
    Bad "could not query the GPU ($gpu)"
} elseif ($gpu -eq 'NOCUDA') {
    Bad 'torch cannot see CUDA. Check the NVIDIA driver, then re-run with -Force.'
} else {
    $name, $vram, $cc = $gpu -split '\|'
    Ok "$name, $vram GB, compute $cc"
    if ([double]$vram -lt 5.0) { Bad "only $vram GB VRAM - Parakeet needs ~2.4 GB free" }
    if ($cc -eq '7.5') { Ok 'Turing (sm_75) as expected - fp32 only, see decisions.md D-01' }
}

# --------------------------------------------------------------------------
Step 5 'project dependencies'
# --------------------------------------------------------------------------
$need = @{ 'yaml' = 'pyyaml'; 'pytest' = 'pytest'; 'nemo' = 'nemo_toolkit'; 'pyannote.audio' = 'pyannote.audio' }
$missing = @()
foreach ($mod in $need.Keys) {
    # importlib.util explicitly - "import importlib" does not guarantee the submodule.
    & $py -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('$mod') else 1)" 2>$null
    if ($LASTEXITCODE -ne 0) { $missing += $need[$mod] }
}
if (-not $missing) {
    Ok 'all present'
} elseif ($VerifyOnly) {
    Bad "missing: $($missing -join ', ')"
} else {
    Warn "installing: $($missing -join ', ') ... (NeMo is large, expect several minutes)"
    & $py -m pip install -r (Join-Path $root 'requirements.txt')
    if ($LASTEXITCODE -ne 0) {
        Bad 'dependency install failed - see PLAN/CLAUDE notes on NeMo-on-Windows; WSL2 is the usual fix'
    } else { Ok 'installed' }
}

# --------------------------------------------------------------------------
Step 6 'ffmpeg + ffprobe'
# --------------------------------------------------------------------------
# Not auto-installed: winget needs you to accept its package agreements, which
# is your call to make, not mine.
$haveFf = (Get-Command ffmpeg  -ErrorAction SilentlyContinue) -and
          (Get-Command ffprobe -ErrorAction SilentlyContinue)
if ($haveFf) {
    Ok ((& ffmpeg -version 2>$null | Select-Object -First 1) -replace ' Copyright.*', '')
} else {
    Bad 'ffmpeg/ffprobe not on PATH. Run:  winget install Gyan.FFmpeg   then open a NEW terminal.'
}

# --------------------------------------------------------------------------
Step 7 'HF_TOKEN for pyannote'
# --------------------------------------------------------------------------
if ($env:HF_TOKEN) {
    Ok "set (starts $($env:HF_TOKEN.Substring(0, [Math]::Min(5, $env:HF_TOKEN.Length)))...)"
    Warn 'a token alone is not enough - you must also accept the terms on BOTH model pages'
} else {
    Bad @'
HF_TOKEN not set. Do this yourself (tokens should not be typed for you):
           1. huggingface.co/pyannote/speaker-diarization-3.1  - accept terms
           2. huggingface.co/pyannote/segmentation-3.0         - accept terms
           3. setx HF_TOKEN "hf_yourtoken"   then open a NEW terminal
'@
}

# --------------------------------------------------------------------------
Step 8 'rule engine tests (no GPU, no models)'
# --------------------------------------------------------------------------
Push-Location $root
& $py -m pytest tests/ -q 2>&1 | Select-Object -Last 3 | ForEach-Object { Write-Host "    $_" }
if ($LASTEXITCODE -eq 0) { Ok 'tests pass' } else { Bad 'tests failing' }
Pop-Location

# --------------------------------------------------------------------------
Write-Host ''
if ($problems) {
    Write-Host "$($problems.Count) thing(s) still to fix:" -ForegroundColor Red
    $problems | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
    Write-Host "`nFix those, then re-run this script." -ForegroundColor Yellow
} else {
    Write-Host 'Ready.' -ForegroundColor Green
    Write-Host '  Put an audio file in data\samples\ then run:'
    Write-Host '    .venv\Scripts\activate'
    Write-Host '    python src\pipeline.py --input data\samples\yourfile.mp3'
    Write-Host '  First run downloads ~2.4 GB of model weights. Once only.'
}

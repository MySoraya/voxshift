# Installation de VoxShift sous Windows 10/11 (utilisateur courant, sans droits administrateur).
#   Clic droit > « Exécuter avec PowerShell », ou :  powershell -ExecutionPolicy Bypass -File scripts\install.ps1
# Le câble audio virtuel VB-CABLE (pilote, droits administrateur) s'installe séparément : https://vb-audio.com/Cable/
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
function Step($t) { Write-Host "`n== $t" -ForegroundColor Cyan }
function Retry([scriptblock]$cmd) { for ($i = 1; $i -le 6; $i++) { try { & $cmd; if ($LASTEXITCODE -eq 0) { return } } catch {} ; Write-Host "  nouvel essai ($i/6)…"; Start-Sleep 5 }; throw "échec après 6 essais" }

Step "1/6 Python"
$py = $null
if (Get-Command py -ErrorAction SilentlyContinue) { foreach ($v in "3.12","3.11","3.10") { try { & py -$v -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $py = @("py","-$v"); break } } catch {} } }
if (-not $py -and (Get-Command python -ErrorAction SilentlyContinue)) { $py = @("python") }
if (-not $py) { throw "Python 3.10-3.12 introuvable : installez-le depuis https://www.python.org/downloads/ (cochez « Add to PATH »)" }
& $py[0] $py[1..9] --version

Step "2/6 Environnement .venv"
if (-not (Test-Path ".venv")) { & $py[0] $py[1..9] -m venv .venv }
$pip = ".\.venv\Scripts\python.exe"
& $pip -m pip install -q --upgrade pip wheel setuptools

Step "3/6 PyTorch (CPU, ou CUDA si une carte NVIDIA est présente)"
$index = "https://download.pytorch.org/whl/cpu"
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) { $index = "https://download.pytorch.org/whl/cu124"; Write-Host "  GPU NVIDIA détecté : PyTorch CUDA" }
Retry { & $pip -m pip install --retries 20 --timeout 60 torch --index-url $index }

Step "4/6 Dépendances"
Retry { & $pip -m pip install --retries 20 --timeout 60 numpy scipy pyyaml psutil PySide6-Essentials sounddevice onnxruntime audioseal omegaconf einops }
& $pip -m pip install -q --no-deps -e .

Step "5/6 Modèles IA (~900 Mo, licences MIT, vérifiés SHA-256)"
$ans = Read-Host "  Télécharger les modèles maintenant ? [O/n]"
if ($ans -notmatch '^[nN]') { Retry { & .\.venv\Scripts\voxshift-cli.exe models download } }
New-Item -ItemType Directory -Force assets\samples | Out-Null
$sb = "https://download.pytorch.org/torchaudio/tutorial-assets"
if (-not (Test-Path assets\samples\demo_librispeech_1688.wav)) { try { Invoke-WebRequest "$sb/ctc-decoding/1688-142285-0007.wav" -OutFile assets\samples\demo_librispeech_1688.wav } catch {} }
if (-not (Test-Path assets\samples\demo_voices_sp0307.wav)) { try { Invoke-WebRequest "$sb/Lab41-SRI-VOiCES-src-sp0307-ch127535-sg0042.wav" -OutFile assets\samples\demo_voices_sp0307.wav } catch {} }

Step "6/6 Raccourci et vérifications"
$lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "VoxShift.lnk"
$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut($lnk)
$s.TargetPath = Join-Path $Root ".venv\Scripts\voxshift.exe"; $s.WorkingDirectory = $Root; $s.Save()
& .\.venv\Scripts\voxshift-cli.exe diagnostics
$cable = & $pip -c "import sounddevice as sd; print(any('CABLE' in d['name'].upper() for d in sd.query_devices()))"
if ($cable -ne "True") { Write-Host "`n⚠ VB-CABLE n'est pas installé : téléchargez-le sur https://vb-audio.com/Cable/ (installation en administrateur, puis redémarrage)." -ForegroundColor Yellow }
Write-Host "`nInstallation terminée. Lancez VoxShift depuis le raccourci du Bureau ou scripts\start.bat" -ForegroundColor Green

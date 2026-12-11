# Deploy the replay site to Cloudflare (Workers static assets + worker.js, which adds the Range support the
# videos need for seeking). Stages only the page files into public/ so nothing else in site/ is served.
# usage (PowerShell): powershell -File site\cloudflare\deploy.ps1 [-Wrangler <path to wrangler.cmd>]
param([string]$Wrangler = 'npx wrangler')
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$site = Split-Path -Parent $here
$pub = Join-Path $here 'public'
if (Test-Path $pub) { Remove-Item -Recurse -Force $pub }
New-Item -ItemType Directory -Force (Join-Path $pub 'runs') | Out-Null
Copy-Item (Join-Path $site 'index.html'), (Join-Path $site 'data.json') $pub
Copy-Item (Join-Path $site 'runs\*.mp4') (Join-Path $pub 'runs')
Push-Location $here
try { Invoke-Expression "& $Wrangler deploy" } finally { Pop-Location }

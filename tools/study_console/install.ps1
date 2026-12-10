
$ErrorActionPreference = 'Stop'
$workspace = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$runtime = Join-Path $workspace '.runtime\harness'
$version = '0.2.2-rc.5'
$nodeVersion = [version]((& node --version).TrimStart('v'))
if ($nodeVersion -lt [version]'24.9.0') { throw 'DeepSeek Harness requires Node.js 24.9 or later.' }
New-Item -ItemType Directory -Path $runtime -Force | Out-Null
& npm.cmd install --prefix $runtime --save-exact --ignore-scripts --no-audit --no-fund --registry https://registry.npmjs.org "@deepseek-ai/dsh@$version" "@deepseek-ai/dsh-sdk-client@$version" "@deepseek-ai/dsh-sdk-minimal@$version"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& node (Join-Path $runtime 'node_modules\@deepseek-ai\dsh\lib\bin.js') --version
exit $LASTEXITCODE

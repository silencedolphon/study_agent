
$ErrorActionPreference = 'Stop'
$workspace = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$runtime = Join-Path $workspace '_work\dsh-runtime'
$nodeVersion = [version]((& node --version).TrimStart('v'))
if ($nodeVersion -lt [version]'24.9.0') { throw 'DeepSeek Harness requires Node.js 24.9 or later.' }
New-Item -ItemType Directory -Path $runtime -Force | Out-Null
foreach ($manifest in @('package.json', 'package-lock.json')) {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $manifest) -Destination $runtime -Force
}
& npm.cmd ci --prefix $runtime --ignore-scripts --no-audit --no-fund --registry https://registry.npmjs.org
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& node (Join-Path $runtime 'node_modules\@deepseek-ai\dsh\lib\bin.js') --version
exit $LASTEXITCODE

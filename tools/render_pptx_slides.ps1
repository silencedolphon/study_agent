# Render pptx slides to PNG using PowerPoint COM.
#
# Why COM instead of rebuilding pages by hand:
# COM goes through PowerPoint's own rendering engine, so the output is exactly
# what a student sees - fonts, layers, SmartArt, embedded objects. Rebuilding
# with python-pptx would drop SmartArt and charts, and those often carry
# information.
#
# NOTE: keep this file ASCII-only. Windows PowerShell 5.1 reads .ps1 using the
# system ANSI code page (GBK on Chinese Windows), so UTF-8 Chinese comments get
# mis-decoded byte-by-byte and can break the param block. Already hit once.
#
# Usage:
#   powershell -NoProfile -File render_pptx_slides.ps1 -Pptx <path> -Out <dir> [-Width 1600]
#
# Output: one PNG per slide, named slide_01.png, slide_02.png ...
param(
    [Parameter(Mandatory=$true)][string]$Pptx,
    [Parameter(Mandatory=$true)][string]$Out,
    [int]$Width = 1600,
    [string]$Pages = ""
)

$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $Pptx)) {
    Write-Output ("FAIL not found: " + $Pptx)
    exit 2
}
if (-not (Test-Path -LiteralPath $Out)) {
    New-Item -ItemType Directory -Force -Path $Out | Out-Null
}

$app = $null
$pres = $null
try {
    $app = New-Object -ComObject PowerPoint.Application
    # Open ReadOnly so the source file is not modified or locked.
    $pres = $app.Presentations.Open($Pptx, -1, 0, 0)
    $n = $pres.Slides.Count
    $wanted = [System.Collections.Generic.List[int]]::new()
    if (-not [string]::IsNullOrWhiteSpace($Pages)) {
        foreach ($part in $Pages.Split(',')) {
            $num = 0
            if ([int]::TryParse($part.Trim(), [ref]$num) -and $num -ge 1 -and $num -le $n -and -not $wanted.Contains($num)) {
                $wanted.Add($num)
            }
        }
    } else {
        for ($i = 1; $i -le $n; $i++) { $wanted.Add($i) }
    }
    foreach ($i in $wanted) {
        $name = 'slide_{0:d2}.png' -f $i
        $dest = Join-Path $Out $name
        $pending = Join-Path $Out ('.{0}.{1}.png' -f $name, [Guid]::NewGuid().ToString('N'))
        try {
            $pres.Slides.Item($i).Export($pending, 'PNG', $Width, 0)
            Move-Item -LiteralPath $pending -Destination $dest -Force
        } finally {
            if (Test-Path -LiteralPath $pending) { Remove-Item -LiteralPath $pending -ErrorAction SilentlyContinue }
        }
    }
    Write-Output ("OK " + $n)
}
catch {
    Write-Output ("FAIL " + $_.Exception.Message)
    exit 1
}
finally {
    if ($pres) { try { $pres.Close() } catch { } }
    if ($app) {
        try { $app.Quit() } catch { }
        try { [System.Runtime.InteropServices.Marshal]::ReleaseComObject($app) | Out-Null } catch { }
    }
}

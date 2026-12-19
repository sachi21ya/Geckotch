# Geckotch in one line (ADR-0091, ADR-0145). After unzipping, in PowerShell:
#   powershell -ExecutionPolicy Bypass -File $HOME\geckotch\install.ps1 [<your game folder>]
# Claude Code must be there first (Geckotch's AI is its claude -p). uv is installed with its own
# official installer when it is missing (for this user, no administrator). Then the packages
# (without the development group), the MCP server `geckotch` in Claude Code (user scope, for this
# game; removed first, so a second run replaces it), then `nightplay setup --install`: it finds
# Godot (the second word first; none: it says to give it so), writes nightplay\ beside
# project.godot and ends, so PowerShell comes back. The page is `nightplay ui`. A Unity project
# (ProjectVersion.txt, no project.godot) gets engine: unity and its Unity Hub Editor checked.
# Its words come from core\i18n (English on an English Windows, as nightplay says
# it); a uv this window cannot find by name (just installed, or put in before) is used by its
# full path, said at the end; where nobody can answer the question, it stops with code 2.
param([string]$Game = '', [string]$Godot = '')
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$lang = if ($env:NIGHTPLAY_LANG -match '^\s*(en|ja)') { $Matches[1].ToLower() } elseif ((Get-UICulture).Name -like 'en*') { 'en' } else { 'ja' }
$words = @{}
foreach ($code in @('ja', $lang)) {  # what English lacks is said in Japanese, as core\i18n does
    $part = ''
    foreach ($line in Get-Content -LiteralPath (Join-Path $here "core\i18n\$code.toml") -Encoding UTF8) {
        if ($line -match '^\[(.+)\]$') { $part = $Matches[1] }
        elseif ($part -eq 'install' -and $line -match '^(\w+) = "(.*)"$') { $words[$Matches[1]] = $Matches[2] }
    }
}
function Show-Line([string]$key, [hashtable]$with = @{}) {
    $said = $words[$key]
    foreach ($name in $with.Keys) { $said = $said.Replace('{' + $name + '}', [string]$with[$name]) }
    Write-Host $said
}
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) { Show-Line 'no_claude'; exit 1 }
# where uv's installer puts it (UV_INSTALL_DIR, XDG_BIN_HOME, else ~\.local\bin); on the PATH of
# new windows only, so this one may not find it by name
$uvHome = if ($env:UV_INSTALL_DIR) { $env:UV_INSTALL_DIR } elseif ($env:XDG_BIN_HOME) { $env:XDG_BIN_HOME } else { Join-Path $HOME '.local\bin' }
$uv = Get-Command uv -ErrorAction SilentlyContinue
$byName = [bool]$uv
if (-not $uv) { $uv = Get-Command (Join-Path $uvHome 'uv') -ErrorAction SilentlyContinue }
if (-not $uv) {
    try { $yes = Read-Host $words['uv_ask'] } catch { $yes = $null }  # -NonInteractive throws
    if ($null -eq $yes) { Show-Line 'uv_no_input'; exit 2 }  # no input at all (Claude Code)
    if ($yes -notmatch '^(y|yes)$') { Show-Line 'uv_declined'; exit 1 }
    powershell -NoProfile -ExecutionPolicy ByPass -Command 'irm https://astral.sh/uv/install.ps1 | iex'
    $uv = Get-Command (Join-Path $uvHome 'uv') -ErrorAction Stop
}
$uv = $uv.Source
& $uv sync --no-dev --project $here
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$game = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($(if ($Game) { $Game } else { '.' }))
cmd /c 'claude mcp remove -s user geckotch >nul 2>&1'
claude mcp add -s user geckotch -e "NIGHTPLAY_PROJECT=$game" -- $uv run --no-dev --directory $here geckotch-mcp
if ($LASTEXITCODE -ne 0) { $code = $LASTEXITCODE; Show-Line 'mcp_failed' @{ code = $code }; exit $code }
Show-Line 'mcp_added' @{ game = $game }
$setup = @('run', '--no-dev', '--project', $here, 'nightplay', 'setup', $game, '--install')
if ($Godot) { $setup += @('--godot', $Godot) }
& $uv @setup
$code = $LASTEXITCODE
if ($code -ne 0) {
    # setup says why on the line above; it also keeps it, so `nightplay ui` repeats it later
    Show-Line 'setup_stopped' @{ code = $code; path = (Join-Path $here 'setup-last.txt') }
}
if (-not $byName) { Show-Line 'uv_where' @{ uv = $uv } }  # the README's next line types uv
exit $code

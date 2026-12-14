# Geckotch, the first of two steps (ADR-0091). After unzipping, in PowerShell:
#   powershell -ExecutionPolicy Bypass -File $HOME\geckotch\install.ps1 [<your game folder>]
# uv is installed with its own official installer when it is missing (for this user, no
# administrator). Then the packages (without the development group), then `nightplay setup`:
# it finds the game and Godot (asking once if it must), writes nightplay\ beside project.godot
# (the only thing added to the game) and opens the page. The second step is its button.
param([string]$Game = '')
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    $yes = Read-Host 'uv（Python と部品を入れる道具）が無い。astral.sh の公式の入れ方で、この人の分だけ入れてよいか (y/N)'
    if ($yes -notmatch '^(y|yes)$') { Write-Host '入れずに止めた。uv を自分で入れてから、もう一度回して'; exit 1 }
    powershell -NoProfile -ExecutionPolicy ByPass -Command 'irm https://astral.sh/uv/install.ps1 | iex'
    $env:Path = (Join-Path $HOME '.local\bin') + ';' + $env:Path
}
uv sync --no-dev --project $here
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$setup = @('run', '--no-dev', '--project', $here, 'nightplay', 'setup')
if ($Game) { $setup += $Game }
uv @setup
$code = $LASTEXITCODE
if ($code -ne 0) {
    # setup says why on the line above; it also keeps it, so `nightplay ui` repeats it later
    Write-Host ('setup が止まった（終了コード {0}）。理由はすぐ上の行。ゲームの nightplay\setup-last.txt にも残した（ゲームが見つからなかったときは {1}）' -f $code, (Join-Path $here 'setup-last.txt'))
}
exit $code

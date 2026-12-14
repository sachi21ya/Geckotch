"""The processes a writer left (ADR-0088).

``SystemSweeper.kill_matching`` stops the Godot processes whose command line holds a text (a
writer's own folder: no other process names it), each with everything it started (the console
Godot starts the engine as a child). Only those are roots, so the command that runs the writer
is never stopped, nor the sweep and what started it.
"""

from __future__ import annotations

import subprocess

_SWEEP_S = 60.0


# The roots: a Godot that names the folder.
# Each root goes with everything it started (a child is younger than its parent: a reused pid
# is not followed). Never this sweep nor what started it (their command lines may name both).
_SWEEP = """
$all = @(Get-CimInstance Win32_Process)
$byId = @{}; $kids = @{}
foreach ($p in $all) {
  $byId[[int]$p.ProcessId] = $p
  $k = [int]$p.ParentProcessId
  if (-not $kids.ContainsKey($k)) { $kids[$k] = [System.Collections.ArrayList]::new() }
  [void]$kids[$k].Add($p)
}
$mine = @{}; $x = [int]$PID
while ($byId.ContainsKey($x) -and -not $mine.ContainsKey($x)) {
  $mine[$x] = 1; $x = [int]$byId[$x].ParentProcessId
}
$queue = [System.Collections.Queue]::new()
foreach ($p in $all) {
  if ($mine.ContainsKey([int]$p.ProcessId)) { continue }
  $root = $p.Name -like 'Godot*' -or $p.Name -like 'gdw*'
  if ($root -and (@TEST@)) { $queue.Enqueue($p) }
}
$stop = @{}
while ($queue.Count -gt 0) {
  $p = $queue.Dequeue(); $id = [int]$p.ProcessId
  if ($stop.ContainsKey($id) -or $mine.ContainsKey($id)) { continue }
  $stop[$id] = 1
  if ($kids.ContainsKey($id)) {
    foreach ($c in $kids[$id]) { if ($c.CreationDate -ge $p.CreationDate) { $queue.Enqueue($c) } }
  }
}
foreach ($id in $stop.Keys) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }
$stop.Count
"""


class SystemSweeper:
    def kill_matching(self, text: str) -> int:
        forms = sorted({text, text.replace("/", "\\"), text.replace("\\", "/")})
        test = " -or ".join(f"$p.CommandLine -like '*{form.replace(chr(39), chr(39) * 2)}*'"
                            for form in forms)  # fmt: skip
        script = _SWEEP.replace("@TEST@", test)
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, check=False, timeout=_SWEEP_S,
        )  # fmt: skip
        try:
            return int(done.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return 0

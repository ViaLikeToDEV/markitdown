# Creates "MarkItDown Repo" shortcuts on the Desktop and in the Start Menu.
# Re-run after moving this folder (shortcuts hold absolute paths).
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonw = Join-Path $here ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) { throw "Not installed yet: $pythonw is missing. See README.md." }

$shell = New-Object -ComObject WScript.Shell
$places = @(
    [Environment]::GetFolderPath("Desktop"),
    [Environment]::GetFolderPath("Programs")  # Start Menu > Programs
)
foreach ($dir in $places) {
    $lnk = $shell.CreateShortcut((Join-Path $dir "MarkItDown Repo.lnk"))
    $lnk.TargetPath = $pythonw  # pythonw: no console window
    $lnk.Arguments = '"' + (Join-Path $here "app.py") + '"'
    $lnk.WorkingDirectory = $here
    $lnk.IconLocation = "$env:SystemRoot\System32\shell32.dll,1"
    $lnk.Description = "MarkItDown Repo GUI"
    $lnk.Save()
    Write-Output "Created $($lnk.FullName)"
}

# Install weave on Windows. Mac and Linux: install.sh. Keep this file ASCII: Windows PowerShell 5.1 reads it as such.
#   from a release: irm https://github.com/karthik-somu/weave/releases/latest/download/install.ps1 | iex
#                   downloads only the files for Windows and keeps one copy, in ~\.weave\app
#   with options:   & ([scriptblock]::Create((irm https://github.com/karthik-somu/weave/releases/latest/download/install.ps1))) --only unravel
#   from a clone:   powershell -ExecutionPolicy Bypass -File install.ps1 [--only unravel] [SKILLS-FOLDER...]
#                   links the skills to the clone, to work on weave itself
#   --from FILE     a release that is already here, as the first option
# Either way it adds the commands weave and loom, in ~\.local\bin.
# It says what is missing, such as Python or Git, and installs neither. The rest is skills/weave/scripts/install.py.
& {
  $rest = @($args)
  $repo = 'karthik-somu/weave'; $name = 'weave-windows.zip'
  $python = $null
  foreach ($try in @(@('python'), @('py', '-3'), @('python3'))) {
    if (-not (Get-Command $try[0] -CommandType Application -ErrorAction SilentlyContinue)) { continue }
    $more = @($try | Select-Object -Skip 1)
    # the Microsoft Store puts a `python` there that only opens the Store, so ask it for its path
    $exe = $null
    try { $exe = & $try[0] @more -c "import sys; print(sys.executable if sys.version_info >= (3, 11) else '')" 2>$null } catch { }
    if ($LASTEXITCODE -eq 0 -and $exe) { $python = "$exe".Trim(); break }
  }
  if (-not $python) { Write-Output 'weave needs Python 3.11 or later and finds none here. Get it from https://www.python.org/downloads/, open a new PowerShell window, then run this again. Nothing was installed.'; return }

  if ($PSScriptRoot -and (Test-Path "$PSScriptRoot\skills\weave\scripts\install.py")) {
    & $python -B "$PSScriptRoot\skills\weave\scripts\install.py" --clone @rest
    return
  }
  $file = $null
  if ($rest.Count -ge 1 -and $rest[0] -eq '--from') {
    if ($rest.Count -lt 2 -or -not (Test-Path $rest[1])) { Write-Output "no file $($rest[1]) (--from takes a release's .zip)"; return }
    $file = (Resolve-Path $rest[1]).Path
    $rest = @($rest | Select-Object -Skip 2)
  }
  $tmp = Join-Path ([IO.Path]::GetTempPath()) ('weave-' + [guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory $tmp | Out-Null
  try {
    if (-not $file) {
      $file = Join-Path $tmp $name
      # Your own GitHub sign-in when gh has one; without it the plain download works too, so what gh says of that isn't shown
      if (Get-Command gh -ErrorAction SilentlyContinue) { try { gh release download --repo $repo --pattern $name --output $file 2>$null } catch { } }
      if (-not (Test-Path $file)) {
        try {
          [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
          Invoke-WebRequest -UseBasicParsing "https://github.com/$repo/releases/latest/download/$name" -OutFile $file
        } catch { Write-Output "$name can't be downloaded: $($_.Exception.Message) Look at your internet connection, then run this again. Nothing was installed."; return }
      }
    }
    & $python -c "import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" $file "$tmp\new"
    if ($LASTEXITCODE -eq 0) { & $python -B "$tmp\new\skills\weave\scripts\install.py" @rest }
  } finally { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }
} @args

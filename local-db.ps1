$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$bin = "C:\Program Files\PostgreSQL\18\bin"
$dir = Join-Path $PSScriptRoot ".local/postgres"
New-Item -Type Directory -Force -Path $dir | Out-Null
if (!(Test-Path "$dir/db/PG_VERSION")) {
    $password = python -c "import secrets; print(secrets.token_hex(24))"
    Set-Content "$dir/pw" $password -Encoding ascii
    & "$bin/initdb.exe" -D "$dir/db" -U desk -A scram-sha-256 --pwfile="$dir/pw" --encoding=UTF8 --locale=C
    if ($LASTEXITCODE) { throw "initdb failed" }
    Set-Content "$dir/url" "postgresql://desk:${password}@127.0.0.1:55438/postgres" -Encoding ascii
    Remove-Item -LiteralPath "$dir/pw"
}
& "$bin/pg_ctl.exe" status -D "$dir/db"
if ($LASTEXITCODE) {
    & "$bin/pg_ctl.exe" start -D "$dir/db" -l "$dir/db.log" -o "-p 55438 -h 127.0.0.1" -w
    if ($LASTEXITCODE) { throw "Check .local/db.log" }
}

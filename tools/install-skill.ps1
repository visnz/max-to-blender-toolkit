param([string]$SkillRoot = (Join-Path $env:USERPROFILE '.codex\skills'))
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$source = Join-Path $projectRoot 'skills\max-to-blender'
$destination = Join-Path $SkillRoot 'max-to-blender'
if (Test-Path -LiteralPath $destination) {
    $resolvedDestination = (Resolve-Path -LiteralPath $destination).Path
    $expectedDestination = [System.IO.Path]::GetFullPath((Join-Path $SkillRoot 'max-to-blender'))
    if ($resolvedDestination -ne $expectedDestination) { throw 'Unexpected installed skill path' }
    $backupRoot = [System.IO.Path]::GetFullPath((Join-Path (Split-Path -Parent $SkillRoot) 'skill-backups'))
    New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
    $backup = [System.IO.Path]::GetFullPath((Join-Path $backupRoot ('max-to-blender-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))))
    if (-not $backup.StartsWith($backupRoot + [System.IO.Path]::DirectorySeparatorChar) -or (Test-Path -LiteralPath $backup)) { throw 'Unexpected backup path' }
    Move-Item -LiteralPath $resolvedDestination -Destination $backup
}
New-Item -ItemType Directory -Path $destination -Force | Out-Null
Copy-Item -Path (Join-Path $source '*') -Destination $destination -Recurse -Force
Write-Host "Installed skill: $destination"
Write-Host 'The skill points to this maintenance project. Application scripts are not duplicated into it.'

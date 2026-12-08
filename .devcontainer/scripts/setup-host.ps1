# setup-host.ps1 — Windows host configuration for Docker Buildx Bake
# Workaround for Docker Buildx Bake filesystem entitlement check in Dev Containers (Issue #11896)

$VarName = "BUILDX_BAKE_ENTITLEMENTS_FS"
$VarValue = "0"

$CurrentVal = [Environment]::GetEnvironmentVariable($VarName, "User")
if ($CurrentVal -ne $VarValue) {
    [Environment]::SetEnvironmentVariable($VarName, $VarValue, "User")
    Write-Host "[setup-host] Configured $VarName=$VarValue in Windows User Environment."
    Write-Host "[setup-host] If Dev Container build fails on the first run, restart VS Code to reload your environment."
} else {
    Write-Host "[setup-host] $VarName is already configured in Windows User Environment."
}


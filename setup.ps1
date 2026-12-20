<#
.SYNOPSIS
    Универсальный мастер установки и обновления OWRT Hub (VPS и OpenWrt).
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\setup.ps1
#>
& "$PSScriptRoot\scripts\install-from-local.ps1" @args

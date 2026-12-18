<#
  把虚拟机里的 HTTPS 控制台推到局域网（Windows 宿主，需管理员 PowerShell）

     .\windows-portproxy.ps1                          # 自动识别出口网卡
     .\windows-portproxy.ps1 -VmAddress 192.168.19.134
     .\windows-portproxy.ps1 -ListenAddress 192.168.101.6 -Port 443

  只做三件事：netsh portproxy 转发、放行入站端口、重启 IP Helper。
  可重复执行；重复运行会先删同名转发再重建。
#>
param(
    [string]$ListenAddress,
    [string]$VmAddress = '192.168.19.134',
    [int]$Port = 443
)

$ErrorActionPreference = 'Stop'

$id = [Security.Principal.WindowsIdentity]::GetCurrent()
$pr = New-Object Security.Principal.WindowsPrincipal($id)
if (-not $pr.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw '请用管理员权限的 PowerShell 运行本脚本'
}

if (-not $ListenAddress) {
    $route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' |
        Sort-Object RouteMetric | Select-Object -First 1
    $ListenAddress = (Get-NetIPAddress -AddressFamily IPv4 -InterfaceIndex $route.InterfaceIndex |
        Where-Object { $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1).IPAddress
}
if (-not $ListenAddress) { throw '没找到可用的宿主 IPv4 地址，请用 -ListenAddress 指定' }

Write-Host "宿主机入口 : https://$ListenAddress/"
Write-Host "转发目标   : ${VmAddress}:$Port"

# 1) 转发（先删再建，避免残留旧绑定的地址）
netsh interface portproxy delete v4tov4 listenaddress=$ListenAddress listenport=$Port 2>$null | Out-Null
netsh interface portproxy add v4tov4 listenaddress=$ListenAddress listenport=$Port connectaddress=$VmAddress connectport=$Port | Out-Null

# 2) 入站放行（已存在就启用，不重复创建）
$ruleName = "VM-HTTPS-$Port"
if (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue) {
    Enable-NetFirewallRule -DisplayName $ruleName
} else {
    New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow `
        -Protocol TCP -LocalPort $Port -Profile Any | Out-Null
}

# 3) IP Helper 承载 portproxy，改完规则重启一次
Restart-Service iphlpsvc -Force
Start-Sleep -Seconds 2

netsh interface portproxy show all

Write-Host -NoNewline '本机自测 : '
try {
    $code = (Invoke-WebRequest "https://$ListenAddress/" -SkipCertificateCheck -TimeoutSec 8 -UseBasicParsing).StatusCode
    Write-Host "HTTP $code"
} catch {
    Write-Host "失败 -> $($_.Exception.Message)"
}

Write-Host ''
Write-Host '局域网其他设备访问上面那个 https 地址即可（自签名证书需手动信任一次）。'
Write-Host '不通时先看：netsh interface portproxy show all / netstat -ano | findstr ":' $Port '"'

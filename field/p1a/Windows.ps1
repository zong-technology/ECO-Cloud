#Requires -Version 5.1
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$kit=$PSScriptRoot
$meta=Get-Content -Raw -LiteralPath "$kit\field.json" | ConvertFrom-Json
$ip=[ipaddress]::Parse($meta.ip)
if ($meta.lab -cnotmatch '^p1a-[0-9a-f]{12}$' -or $ip.ToString() -notmatch '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)'){throw '只接受飞牛向导生成的局域网配置'}
$origin="https://$($ip.ToString()):28843"
$root=Join-Path $env:LOCALAPPDATA "Field-$($meta.lab)"
$cer=Join-Path $kit 'field.cer'
$zip=Join-Path $kit 'ECO-Cloud-P1A-Auto-full.zip'
$proof=Join-Path $root 'evidence'
$src=Join-Path $root 'source'
$dest=Join-Path $root 'restore'
$apps=@{
 'DeskBox-P1A-Auto-win-x64-Setup.exe'='6d506c5efc9b6a2f72d10c0c4888736af3f422a1e882448fa641bfcc733bcc2e'
 'ECO-P1A-win-x64-Setup.exe'='a9abf16ee586c46b5122bc7321755114d932b390e4a7fc96468a9f335c3cd890'
}
function Safe-FieldPath($path) {
    $p=[IO.Path]::GetFullPath($path)
    if (-not ($p+'\').StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)) {throw '路径越界'}
    while($p){
        if ((Test-Path -LiteralPath $p) -and ((Get-Item -LiteralPath $p -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw '拒绝重解析点'}
        $p=[IO.Path]::GetDirectoryName($p)
    }
}
function Field-Hash($file){(Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()}
function Record-Field($action,$data) {
    $entry=[ordered]@{utc=[datetime]::UtcNow.ToString('o');action=$action;data=$data}
    $out=Join-Path $proof 'Windows.jsonl'
    Safe-FieldPath $out
    $entry | ConvertTo-Json -Compress -Depth 6 | Add-Content -LiteralPath $out -Encoding UTF8
}
foreach($p in @($root,$proof,$src,"$src\A","$src\B",$dest,"$root\install","$root\screens-local")){
    Safe-FieldPath $p
    [void][IO.Directory]::CreateDirectory($p)
}
$os=Get-CimInstance Win32_OperatingSystem
Record-Field 'system' @{os=$os.Caption;version=$os.Version;build=$os.BuildNumber;boot=$os.LastBootUpTime.ToUniversalTime().ToString('o');arch=$os.OSArchitecture}
if ((Field-Hash $cer) -ne $meta.cert){throw '证书文件与配置不符'}
$cert=New-Object System.Security.Cryptography.X509Certificates.X509Certificate2($cer)
if ($cert.Subject -notmatch '^CN=DeskBox field [0-9a-f]{12}$'){throw '测试证书名称异常'}
$store="Cert:\CurrentUser\Root\$($cert.Thumbprint)"
$owned="$root\imported-thumbprint"
[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
function Check-FieldTLS {
    if ($cert.NotAfter -lt (Get-Date)){throw '证书过期，请重新创建隔离测试环境'}
    if (-not (Test-Path $store)) {
        Write-Host '请对照 NAS 终端独立显示的证书 SHA256。确认后将只导入当前测试用户，测试结束用菜单 R 移除。'
        if ((Read-Host '请输入 NAS 显示的完整 64 位指纹') -ne (Field-Hash $cer)){throw '指纹不匹配'}
        Safe-FieldPath $owned
        Import-Certificate -FilePath $cer -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
        Set-Content -LiteralPath $owned -Value $cert.Thumbprint
    }
    $timer=[Diagnostics.Stopwatch]::StartNew()
    $h=Invoke-RestMethod -Uri "$origin/api/v1/health" -MaximumRedirection 0 -TimeoutSec 10
    if($h.status -ne 'ok' -or $h.version -ne '1.0.0-rc.2'){throw '健康或版本不符'}
    Record-Field 'health' @{milliseconds=$timer.ElapsedMilliseconds;version=$h.version}
    Write-Host "HTTPS 健康响应 $($h.version)"
    $req=[Net.HttpWebRequest]::Create("https://$($ip.ToString()):28844/api/v1/deskbox/vault/transfer")
    $req.Method='POST';$req.ContentType='application/json';$req.ContentLength=2
    $req.Timeout=10000;$req.AllowAutoRedirect=$false
    $stream=$req.GetRequestStream()
    try{$stream.Write([Text.Encoding]::ASCII.GetBytes('{}'),0,2)}finally{$stream.Dispose()}
    try{$response=$req.GetResponse()}catch [Net.WebException]{$response=$_.Exception.Response}
    if (-not $response){throw 'NAS HTTPS 证书或连通性失败'}
    $code=[int]$response.StatusCode
    $response.Dispose()
    Record-Field 'nas_no_ticket' @{status=$code}
    if($code -notin @(401,403,422)){throw '无票据访问 NAS 应被拒绝'}
}
function Install-Field {
    if (-not [Environment]::Is64BitOperatingSystem -or (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full').Release -lt 528040){throw '需 Windows x64 及 .NET Framework 4.8'}
    if ((Field-Hash $zip) -ne '663913077f86f8c13f1516550998463a87150af7de79ab69737dfa94dff59584'){throw '冻结版完整包不符'}
    $archive=[IO.Compression.ZipFile]::OpenRead($zip)
    try{
        foreach($name in $apps.Keys){
            $target="$root\install\$name"; Safe-FieldPath $target
            if (-not (Test-Path -LiteralPath $target)){[IO.Compression.ZipFileExtensions]::ExtractToFile($archive.GetEntry($name),$target)}
            if ((Field-Hash $target) -ne $apps[$name]){throw '安装器哈希不符'}
            Record-Field 'installer' @{name=$name;sha256=$apps[$name]}
        }
    } finally {$archive.Dispose()}
    Check-FieldTLS
    if ((Read-Host '仅在专用 Windows 测试账户安装两个候选，输入 INSTALL') -ne 'INSTALL'){return}
    foreach($name in ($apps.Keys | Sort-Object)){
        $product=$name.Split('-')[0]
        if(Test-Path "$env:LOCALAPPDATA\Programs\$product-P1A"){Write-Host "已有 $product 候选目录，跳过，需人工核对。";continue}
        $target="$root\install\$name"
        if ((Field-Hash $target) -ne $apps[$name]){throw '安装器变更'}
        $timer=[Diagnostics.Stopwatch]::StartNew()
        $p=Start-Process -FilePath $target -Wait -PassThru
        $installed=Test-Path "$env:LOCALAPPDATA\Programs\$product-P1A\Uninstall.exe"
        Record-Field 'install' @{product=$product;exit=$p.ExitCode;ms=$timer.ElapsedMilliseconds;uninstaller=$installed}
        if ($p.ExitCode -ne 0 -or -not $installed){throw '安装未确认'}
    }
}
function New-FieldBytes($path,$value){
    Safe-FieldPath $path
    $stream=[IO.File]::Open($path,[IO.FileMode]::CreateNew)
    try {
        if ($value -is [int]){
            $rng=[Security.Cryptography.RandomNumberGenerator]::Create()
            $buf=New-Object byte[] 1048576
            try{for($i=0;$i -lt $value;$i++){$rng.GetBytes($buf);$stream.Write($buf,0,$buf.Length)}}finally{$rng.Dispose()}
        }else{$b=[Text.Encoding]::ASCII.GetBytes($value);$stream.Write($b,0,$b.Length)}
    }finally{$stream.Dispose()}
}
function Source-Inventory {
    $manifest="$root\expected.json"
    Safe-FieldPath $manifest
    $baseline=@{}
    if(Test-Path -LiteralPath $manifest){
        (Get-Content -LiteralPath $manifest -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object {$baseline[$_.Name]=$_.Value}
    }
    foreach($key in @('A\project.txt','A\pc-only.txt','B\nas-only.txt','B\transfer.bin','B\restart.bin','B\offline.bin')){
        $file="$src\$key";Safe-FieldPath $file
        if(Test-Path -LiteralPath $file){
            $v=@{fixture=$key;bytes=(Get-Item -LiteralPath $file).Length;sha256=Field-Hash $file}
            $baseline[[IO.Path]::GetFileName($key)]=$v.sha256
            Record-Field 'source' $v
            Write-Host "$key $($v.bytes) $($v.sha256)"
        }else{Record-Field 'absent' @{fixture=$key}}
    }
    $baseline | ConvertTo-Json | Set-Content -LiteralPath $manifest -Encoding UTF8
}
function Make-Fixtures {
    if(Test-Path "$src\A\project.txt"){throw '合成目录已初始化，保留原件'}
    New-FieldBytes "$src\A\project.txt" 'P1A-project-version-1'
    New-FieldBytes "$src\A\pc-only.txt" 'P1A-ONLY-PC-22c46f4'
    New-FieldBytes "$src\B\nas-only.txt" 'P1A-ONLY-NAS-22c46f4'
    New-FieldBytes "$src\B\transfer.bin" 128
    Source-Inventory
    Start-Process explorer.exe -ArgumentList ('"'+$src+'"')
}
function Update-Fixture {
    $p="$src\A\project.txt";Safe-FieldPath $p
    if([IO.File]::ReadAllText($p) -cne 'P1A-project-version-1'){throw '只允许更新一次合成版本'}
    [IO.File]::AppendAllText($p,'-V2',[Text.Encoding]::ASCII)
    Source-Inventory
}
function Delete-PCFixture {
    $p="$src\A\pc-only.txt";Safe-FieldPath $p
    if ([IO.File]::ReadAllText($p) -cne 'P1A-ONLY-PC-22c46f4' -or (Get-Item -LiteralPath $p).Length -ne 19){throw '删除标记不匹配'}
    if ((Read-Host '已确认 NAS 收到该文件？输入 PC-ONLY 仅删除本机合成标记') -eq 'PC-ONLY'){
        Remove-Item -LiteralPath $p
        Record-Field 'pc_fixture_deleted' @{absent=(-not (Test-Path -LiteralPath $p))}
    }
}
function Observe-Field {
    $dir="$env:LOCALAPPDATA\DeskBox-P1A\Vault"
    $folders=@(Get-ChildItem -LiteralPath $dir -Directory | Where-Object {$_.Name -cmatch '^[a-f0-9]{64}$'})
    if ($folders.Count -ne 1){throw '需要独立账户和唯一候选计划'}
    $dir=$folders[0].FullName
    $plan=Get-Content -LiteralPath "$dir\plan.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    $paths=@($plan.Roots.PSObject.Properties | ForEach-Object {$_.Value})
    if ($paths.Count -ne 2 -or "$src\A" -notin $paths -or "$src\B" -notin $paths){throw '计划范围不是两个合成目录，拒绝采集'}
    $id=(Get-Content -LiteralPath "$dir\worker.id" -Raw).Trim()
    if ($id -cnotmatch '^[a-f0-9]{32}$'){throw '任务 ID 异常'}
    $task=Get-ScheduledTask -TaskName "DeskBox-P1A-$id" -TaskPath '\' -ErrorAction SilentlyContinue
    $info=if($task){Get-ScheduledTaskInfo -InputObject $task}
    $s=Get-Content -LiteralPath "$dir\worker.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    $state=[ordered]@{task=[bool]$task;login=[string]$task.Principal.LogonType;level=[string]$task.Principal.RunLevel;
        lastResult=$info.LastTaskResult;state=$s.State;paused=$s.Paused;alert=[bool]$s.Alert;blocked=$s.Blocked;
        attemptBytes=$s.Bytes;done=$s.Done;total=$s.Total;files=$s.Files;slot=$s.Last;attempts=$s.Attempts}
    Record-Field 'worker' $state
    $state | Format-List | Out-Host
}
function Check-Restore {
    $hits=0
    $expected="$root\expected.json"
    if(-not (Test-Path -LiteralPath $expected)){$expected="$kit\expected.json"}
    $known=Get-Content -LiteralPath $expected -Raw | ConvertFrom-Json
    $found=@()
    foreach($sub in @(Get-ChildItem -LiteralPath $dest -Directory)){
        if($sub.Name -cnotmatch '^[AB]-[a-f0-9]{8}$'){continue}
        Safe-FieldPath $sub.FullName
        foreach($f in Get-ChildItem -LiteralPath $sub.FullName -File){
            if ($f.Name -notin @('project.txt','pc-only.txt','nas-only.txt','transfer.bin','restart.bin','offline.bin')){continue}
            Safe-FieldPath $f.FullName
            $sum=Field-Hash $f.FullName
            $hits++
            $match=$known.($f.Name) -eq $sum
            $found+=$f.Name
            Record-Field 'restore' @{sha256=$sum;bytes=$f.Length;name=$f.Name;matchesLatest=$match}
            Write-Host "匹配源摘要 $match"
            Write-Host "$($f.Name) $sum"
        }
    }
    $missing=@($known.PSObject.Properties.Name | Where-Object {$_ -notin $found})
    Record-Field 'restore_inventory' @{count=$hits;missingCount=$missing.Count}
    Write-Host "未还原数量 $($missing.Count)（请核对筛选范围）"
    if(-not $hits){throw '还原目录没有匹配文件'}
}
function Manual-Field {
    $list=@('登录和地址','只读授权和撤销','本地测试对话','文件上传下载','界面可用性','手动备份和暂停','定时和补跑','关闭界面','重启续跑','断网续传','节点离线','增量和版本筛选','本机删后NAS仍在','NAS删后本机仍在','冲突不覆盖','换机还原','卸载回滚')
    for($i=0;$i -lt $list.Count;$i++){Write-Host ($i+1) $list[$i]}
    $n=[int](Read-Host '选择现场项目序号')
    if($n -lt 1 -or $n -gt $list.Count){throw '项目不存在'}
    $result=Read-Host '实际结果 START / PASS / FAIL / BLOCKED'
    if($result -notin @('START','PASS','FAIL','BLOCKED')){throw '结果不识别'}
    Record-Field 'manual' @{case=$list[$n-1];outcome=$result}
}
function Remove-FieldCA {
    Safe-FieldPath $owned
    if ((Get-Content -LiteralPath $owned -Raw).Trim() -ne $cert.Thumbprint){throw '不属于本次导入'}
    if ((Read-Host '仅移除本次测试根证书，输入 REMOVE') -eq 'REMOVE'){
        Remove-Item -LiteralPath $store
        Record-Field 'trust_removed' @{removed=(-not (Test-Path $store))}
    }
}
while($true){
    Write-Host "测试地址 $origin   账号 fieldtest   目录 $root" -ForegroundColor Cyan
    Write-Host '1 验包/信任/安装   2 生成合成目录   3 记录任务状态   4 建立 V2   5 记录源摘要'
    Write-Host '6 重启专用新文件   7 断网专用新文件   8 删除本机合成标记   9 记录还原摘要'
    Write-Host 'M 现场计时和人工结果   E 导出日志   R 移除测试证书   0 退出'
    $cmd=Read-Host '选择'
    try{
        switch($cmd){
            '1'{Install-Field}
            '2'{Make-Fixtures}
            '3'{Observe-Field}
            '4'{Update-Fixture}
            '5'{Source-Inventory}
            '6'{New-FieldBytes "$src\B\restart.bin" 256;Source-Inventory}
            '7'{New-FieldBytes "$src\B\offline.bin" 256;Source-Inventory}
            '8'{Delete-PCFixture}
            '9'{Check-Restore}
            'M'{Manual-Field}
            'E'{
                $out="$root\Windows-$(Get-Date -Format yyyyMMdd-HHmmss).zip"
                Safe-FieldPath "$proof\Windows.jsonl"
                Compress-Archive -LiteralPath "$proof\Windows.jsonl" -DestinationPath $out
                Write-Host "仅含现场日志，截图需另行脱敏。$out"
                Start-Process explorer.exe -ArgumentList ('"'+$root+'"')
            }
            'R'{Remove-FieldCA}
            '0'{return}
            default{Write-Host '请选择列出的功能'}
        }
    }catch{
        $kind=$_.Exception.GetType().Name
        Record-Field 'error' @{class=$kind;line=$_.InvocationInfo.ScriptLineNumber}
        Write-Host "未完成 $kind  $($_.Exception.Message)" -ForegroundColor Yellow
    }
}

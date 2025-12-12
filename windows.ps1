param(
    [int] $HoursBack = 24,
    [string] $OutputDir = "$env:TEMP\forensic_package_$(Get-Date -Format yyyyMMddHHmmss)",
    [string] $EncryptPassword = '',
    [string] $CollectorUrl = '',            # HTTPS endpoint to POST the encrypted bundle
    [string] $CollectorToken = '',          # Optional bearer token for CollectorUrl
    [string] $SftpHost = '',                # Optional SFTP host (host:port)
    [string] $SftpUser = '',
    [string] $SftpKeyFile = '',             # optional private key (or leave empty to use password)
    [string] $SftpPassword = '',
    [switch] $StartForegroundLogger,
    [int] $ForegroundLogIntervalSeconds = 5
)

function Write-Log {
    param($Message)
    $ts = (Get-Date).ToString('s')
    "$ts`t$Message"
}

function Ensure-Dir {
    param($d)
    if (-not (Test-Path $d)) { New-Item -Path $d -ItemType Directory | Out-Null }
}

function Collect-HostInfo {
    param($outdir)
    Write-Output (Write-Log "Collecting host metadata...")
    $os = Get-CimInstance -ClassName Win32_OperatingSystem -ErrorAction SilentlyContinue
    $meta = @{
        HostName   = $env:COMPUTERNAME
        UserName   = $env:USERNAME
        OS         = ($os | Select-Object -ExpandProperty Caption) -as [string]
        OSVersion  = ($os | Select-Object -ExpandProperty Version) -as [string]
        Build      = ($os | Select-Object -ExpandProperty BuildNumber) -as [string]
        Uptime     = ($os | Select-Object -ExpandProperty LastBootUpTime).ToString()
        Timestamp  = (Get-Date).ToString('o')
    }
    $meta | ConvertTo-Json -Depth 5 | Out-File -FilePath (Join-Path $outdir 'host_metadata.json') -Encoding UTF8
}

function Export-Events {
    param($outdir, $starttime, $endtime)

    Write-Output (Write-Log "Exporting Event Logs from $starttime to $endtime ...")

    $logs = @('Security','System','Application','Microsoft-Windows-Sysmon/Operational')
    foreach ($log in $logs) {
        try {
            $safeName = ($log -replace '[\\/:]','_')
            $out = Join-Path $outdir "$safeName.json"
            $filter = @{LogName=$log; StartTime=$starttime; EndTime=$endtime}
            $events = Get-WinEvent -FilterHashtable $filter -ErrorAction SilentlyContinue | Select-Object TimeCreated,Id,LevelDisplayName,ProviderName,Message
            if ($events) {
                $events | ConvertTo-Json -Depth 4 | Out-File -FilePath $out -Encoding UTF8
                Write-Output (Write-Log "Saved $log -> $out ($($events.Count) events)")
            } else {
                Write-Output (Write-Log "No events found for $log or log unavailable.")
            }
        } catch {
            Write-Output (Write-Log "Failed to export $log: $_")
        }
    }
}

function Collect-ProcessAndUsb {
    param($outdir, $starttime, $endtime)
    Write-Output (Write-Log "Collecting process creation and USB attach events (best-effort)...")
    try {
        $sysmonEvents = Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-Sysmon/Operational'; StartTime=$starttime; EndTime=$endtime} -ErrorAction SilentlyContinue
        if ($sysmonEvents) {
            # Save Sysmon minimal fields to JSON (avoid brittle property index access)
            $sysmonEvents | Select-Object TimeCreated,Id,ProviderName,Message |
                ConvertTo-Json -Depth 3 | Out-File (Join-Path $outdir 'sysmon_events.json') -Encoding UTF8
            Write-Output (Write-Log "Saved sysmon events.")
        }
    } catch {
        Write-Output (Write-Log "Sysmon parse failed: $_")
    }

    try {
        $usbLogs = Get-WinEvent -FilterHashtable @{LogName='Microsoft-Windows-DriverFrameworks-UserMode/Operational'; StartTime=$starttime; EndTime=$endtime} -ErrorAction SilentlyContinue
        if ($usbLogs) {
            $usbLogs | Select-Object TimeCreated,Id,Message | ConvertTo-Json -Depth 3 | Out-File (Join-Path $outdir 'usb_events.json') -Encoding UTF8
            Write-Output (Write-Log "Saved USB-related events (if any).")
        } else {
            Write-Output (Write-Log "No USB events found or log unavailable.")
        }
    } catch {
        Write-Output (Write-Log "USB event collection failed: $_")
    }
}

function Copy-CommonAppLogs {
    param($outdir)
    Write-Output (Write-Log "Copying common application logs (Teams, browsers, editor telemetry)...")
    # Teams logs
    $teamsLog = Join-Path $env:APPDATA "Microsoft\Teams"
    if (Test-Path $teamsLog) {
        $dest = Join-Path $outdir 'Teams'
        Ensure-Dir $dest
        Get-ChildItem -Path $teamsLog -Recurse -ErrorAction SilentlyContinue | Where-Object { -not $_.PSIsContainer } | ForEach-Object {
            try { Copy-Item -Path $_.FullName -Destination $dest -Force -ErrorAction SilentlyContinue } catch {}
        }
        Write-Output (Write-Log "Copied Teams files (best-effort).")
    } else {
        Write-Output (Write-Log "Teams folder not found.")
    }

    # Chrome/Edge common files (best-effort)
    $profiles = @(
        Join-Path $env:LOCALAPPDATA "Google\Chrome\User Data\Default",
        Join-Path $env:LOCALAPPDATA "Microsoft\Edge\User Data\Default"
    )
    foreach ($p in $profiles) {
        if (Test-Path $p) {
            $dest = Join-Path $outdir (Split-Path $p -Leaf)
            Ensure-Dir $dest
            foreach ($name in @('History','Cookies','Login Data')) {
                $src = Join-Path $p $name
                if (Test-Path $src) {
                    try { Copy-Item -Path $src -Destination $dest -Force -ErrorAction SilentlyContinue } catch {}
                }
            }
        }
    }

    # WakaTime & CodeTime (typical locations)
    $wakatimeDir = Join-Path $env:USERPROFILE ".wakatime"
    if (Test-Path $wakatimeDir) { Copy-Item -Path $wakatimeDir -Destination (Join-Path $outdir 'wakatime') -Recurse -Force -ErrorAction SilentlyContinue }

    $codetime = Join-Path $env:USERPROFILE ".codetime"
    if (Test-Path $codetime) { Copy-Item -Path $codetime -Destination (Join-Path $outdir 'codetime') -Recurse -Force -ErrorAction SilentlyContinue }
}

function Compress-And-Hash {
    param($outdir)
    $zip = "$outdir.zip"
    Write-Output (Write-Log "Compressing $outdir -> $zip")
    try {
        if (Test-Path $zip) { Remove-Item $zip -Force }
        Compress-Archive -Path "$outdir\*" -DestinationPath $zip -Force
        $hash = Get-FileHash -Algorithm SHA256 -Path $zip
        $hash.Hash | Out-File -FilePath "$outdir.sha256" -Encoding ASCII
        Write-Output (Write-Log "Compressed and hashed. SHA256: $($hash.Hash)")
        return $zip
    } catch {
        Write-Output (Write-Log "Compression failed: $_")
        throw
    }
}

function Encrypt-File {
    param($InFile, $OutFile, $Password)
    Write-Output (Write-Log "Encrypting $InFile -> $OutFile (AES256 PBKDF2)")
    $salt = New-Object byte[] 16
    [System.Security.Cryptography.RNGCryptoServiceProvider]::Create().GetBytes($salt)
    $iv = New-Object byte[] 16
    [System.Security.Cryptography.RNGCryptoServiceProvider]::Create().GetBytes($iv)

    # Use string password overload for Rfc2898DeriveBytes for compatibility
    $derive = New-Object System.Security.Cryptography.Rfc2898DeriveBytes($Password, $salt, 100000)
    $key = $derive.GetBytes(32)

    $aes = [System.Security.Cryptography.Aes]::Create()
    $aes.KeySize = 256
    $aes.Mode = [System.Security.Cryptography.CipherMode]::CBC
    $aes.Padding = [System.Security.Cryptography.PaddingMode]::PKCS7
    $aes.Key = $key
    $aes.IV = $iv

    $outFs = [System.IO.File]::OpenWrite($OutFile)
    try {
        # Write header: magic + salt + iv
        $magic = [System.Text.Encoding]::ASCII.GetBytes("FNPKG1")  # identifier
        $outFs.Write($magic,0,$magic.Length)
        $outFs.Write($salt,0,$salt.Length)
        $outFs.Write($iv,0,$iv.Length)

        $crypto = $aes.CreateEncryptor()
        $cs = New-Object System.Security.Cryptography.CryptoStream($outFs, $crypto, [System.Security.Cryptography.CryptoStreamMode]::Write)
        $inFs = [System.IO.File]::OpenRead($InFile)
        try {
            $buffer = New-Object byte[] 4096
            while (($read = $inFs.Read($buffer,0,$buffer.Length)) -gt 0) {
                $cs.Write($buffer,0,$read)
            }
            $cs.FlushFinalBlock()
        } finally {
            $inFs.Close()
            $cs.Close()
        }
    } finally {
        $outFs.Close()
    }
    Write-Output (Write-Log "Encryption complete.")
}

function Upload-HTTPS {
    param($File, $Url, $Token)
    Write-Output (Write-Log "Uploading $File -> $Url")
    $headers = @{}
    if ($Token) { $headers['Authorization'] = "Bearer $Token" }
    try {
        $body = [System.IO.File]::ReadAllBytes($File)
        Invoke-RestMethod -Uri $Url -Method Post -Body $body -Headers $headers -ContentType 'application/octet-stream' -ErrorAction Stop
        Write-Output (Write-Log "Upload completed.")
    } catch {
        Write-Output (Write-Log "Upload failed: $_")
    }
}

function Upload-SFTP-WinSCP {
    param($File, $Host, $User, $Password, $Key)
    Write-Output (Write-Log "Attempting SFTP upload via WinSCP .NET (requires WinSCP installed)...")
    $winscpPath = "$env:ProgramFiles\WinSCP\WinSCPnet.dll"
    if (-not (Test-Path $winscpPath)) {
        Write-Output (Write-Log "WinSCP .NET assembly not found at $winscpPath. Skipping SFTP.")
        return
    }
    Add-Type -Path $winscpPath
    $sessionOptions = New-Object WinSCP.SessionOptions
    $sessionOptions.Protocol = [WinSCP.Protocol]::Sftp
    $sessionOptions.HostName = $Host.Split(':')[0]
    if ($Host -match ':') { $sessionOptions.PortNumber = [int]($Host.Split(':')[1]) }
    if ($Key) {
        $sessionOptions.SshPrivateKeyPath = $Key
        $sessionOptions.UserName = $User
    } else {
        $sessionOptions.UserName = $User
        $sessionOptions.Password = $Password
    }
    $session = New-Object WinSCP.Session
    try {
        $session.Open($sessionOptions)
        $remotePath = "/incoming/$(Split-Path $File -Leaf)"
        $transferOptions = New-Object WinSCP.TransferOptions
        $transferResult = $session.PutFiles($File, $remotePath, $False, $transferOptions)
        $transferResult.Check()
        Write-Output (Write-Log "SFTP upload successful: $remotePath")
    } catch {
        Write-Output (Write-Log "SFTP upload failed: $_")
    } finally {
        $session.Dispose()
    }
}

function Start-ForegroundLogger {
    param($OutFile, $Interval = 5)
    Write-Output (Write-Log "Starting foreground-window logger -> $OutFile (interval ${Interval}s). Ctrl-C to stop.")
    try {
        Add-Type @"
using System;
using System.Text;
using System.Runtime.InteropServices;
public class Win {
    [DllImport("user32.dll")]
    public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", CharSet=CharSet.Auto, SetLastError=true)]
    public static extern int GetWindowText(IntPtr hWnd, System.Text.StringBuilder lpString, int nMaxCount);
}
"@ -ErrorAction Stop
    } catch { }

    while ($true) {
        try {
            $h = [Win]::GetForegroundWindow()
            $hInt = 0
            if ($h -ne [IntPtr]::Zero) { $hInt = $h.ToInt64() }
            $sb = New-Object System.Text.StringBuilder 1024
            [void][Win]::GetWindowText($h,$sb,$sb.Capacity)
            $title = $sb.ToString()
            $procObj = Get-Process -ErrorAction SilentlyContinue | Where-Object { ($_.MainWindowHandle -ne 0) -and ($_.MainWindowHandle -eq $hInt) } | Select-Object -First 1
            $proc = if ($procObj) { $procObj.ProcessName } else { '' }
            $line = "{0},{1},{2}" -f (Get-Date).ToString('o'),($proc -or ''),($title -replace ',',' ')
            $line | Out-File -FilePath $OutFile -Append -Encoding UTF8
        } catch { }
        Start-Sleep -Seconds $Interval
    }
}

# Main flow
try {
    Ensure-Dir $OutputDir
    $start = (Get-Date).AddHours(-$HoursBack)
    $end = Get-Date

    Collect-HostInfo -outdir $OutputDir
    Export-Events -outdir $OutputDir -starttime $start -endtime $end
    Collect-ProcessAndUsb -outdir $OutputDir -starttime $start -endtime $end
    Copy-CommonAppLogs -outdir $OutputDir

    if ($StartForegroundLogger) {
        $fgfile = Join-Path $OutputDir 'foreground_log.csv'
        Start-ForegroundLogger -OutFile $fgfile -Interval $ForegroundLogIntervalSeconds
        return
    }

    $zip = Compress-And-Hash -outdir $OutputDir

    if (-not $EncryptPassword) {
        Write-Output (Write-Log "No encryption password provided; skipping encryption. Consider providing -EncryptPassword.")
        $finalFile = $zip
    } else {
        $enc = "$zip.enc"
        Encrypt-File -InFile $zip -OutFile $enc -Password $EncryptPassword
        $finalFile = $enc
    }

    if ($CollectorUrl) {
        Upload-HTTPS -File $finalFile -Url $CollectorUrl -Token $CollectorToken
    } elseif ($SftpHost) {
        Upload-SFTP-WinSCP -File $finalFile -Host $SftpHost -User $SftpUser -Password $SftpPassword -Key $SftpKeyFile
    } else {
        Write-Output (Write-Log "No upload target configured. Final package at: $finalFile")
    }

    Write-Output (Write-Log "Done.")
} catch {
    Write-Output (Write-Log "Fatal error: $_")
    exit 1
}
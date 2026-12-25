# Cloud machine helper. Usage: .\cloud.ps1 start | stop | status | connect | password
param([Parameter(Mandatory)][ValidateSet('start', 'stop', 'status', 'connect', 'password')][string]$Do)
$env:AWS_PAGER = ''
$region = 'us-east-1'
$id = aws ec2 describe-instances --region $region --filters 'Name=tag:Name,Values=faultcell' `
    'Name=instance-state-name,Values=pending,running,stopping,stopped' `
    --query 'Reservations[].Instances[].InstanceId' --output text
if (-not $id) { throw 'No faultcell server found.' }

function Get-Server([string]$Field) {
    aws ec2 describe-instances --region $region --instance-ids $id --query "Reservations[0].Instances[0].$Field" --output text
}

switch ($Do) {
    'start' {
        aws ec2 start-instances --region $region --instance-ids $id --output text | Out-Null
        aws ec2 wait instance-running --region $region --instance-ids $id
        Get-Server 'State.Name'
    }
    'stop' {
        aws ec2 stop-instances --region $region --instance-ids $id --output text | Out-Null
        aws ec2 wait instance-stopped --region $region --instance-ids $id
        Get-Server 'State.Name'
    }
    'status' { Get-Server 'State.Name' }
    'connect' {
        # The address changes after every stop, so look it up each time
        $ip = Get-Server 'PublicIpAddress'
        if ($ip -eq 'None') { throw 'The server is off. Run: .\cloud.ps1 start' }
        mstsc /v:$ip
    }
    'password' {
        # Goes to the clipboard, not the screen
        $p = aws ec2 get-password-data --region $region --instance-id $id --query PasswordData --output text `
            --priv-launch-key "$env:USERPROFILE\.ssh\faultcell.pem"
        if (-not $p) { throw 'Password not ready yet. Try again in a few minutes.' }
        Set-Clipboard -Value $p.Trim()
        'Password copied. User name: Administrator'
    }
}

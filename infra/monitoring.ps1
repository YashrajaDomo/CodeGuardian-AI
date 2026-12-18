# Guide Phase 13 (PowerShell variant of monitoring.sh for Windows without Bash/WSL): workbook, alerts, budget.
#   powershell -File infra\monitoring.ps1 [-BudgetUsd 50] [-AlertEmail you@example.com]
# Every az call is checked: a failed step stops the script (or, for the budget, is reported as failed), never as success.
# Resource names carry OWNER from infra/.env.azure (e.g. "yashraj" -> yashraj-cg-failed-scans); without OWNER: cg-*.
param(
    [double]$BudgetUsd = 50,
    [string]$AlertEmail = ""
)

$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$envFile = Join-Path $here ".env.azure"

function Invoke-Az {
    # Run az with the given arguments; throw with its stderr when the exit code is non-zero.
    # Plain $args (no param block): PowerShell must not bind az flags such as -o as its own common parameters.
    $AzArgs = [string[]]$args
    $errFile = [System.IO.Path]::GetTempFileName()
    try {
        $out = & az @AzArgs 2> $errFile
        if ($LASTEXITCODE -ne 0) {
            $msg = (Get-Content $errFile -Raw)
            if (-not $msg) { $msg = "exit code $LASTEXITCODE" }
            throw "az $($AzArgs[0..1] -join ' ') failed: $($msg.Trim())"
        }
        return $out
    } finally {
        Remove-Item $errFile -Force -ErrorAction SilentlyContinue
    }
}

function Write-JsonFile {
    # UTF-8 without BOM (Windows PowerShell 5.1 Set-Content -Encoding utf8 adds a BOM).
    param($Object, [string]$Prefix)
    $path = Join-Path ([System.IO.Path]::GetTempPath()) "$Prefix-$([guid]::NewGuid()).json"
    [System.IO.File]::WriteAllText($path, ($Object | ConvertTo-Json -Depth 20), (New-Object System.Text.UTF8Encoding $false))
    return $path
}

function Invoke-ArmPut {
    param([string]$Url, $Body, [string]$Prefix)
    $file = Write-JsonFile $Body $Prefix
    try { Invoke-Az rest --method put --url $Url --body "@$file" -o none | Out-Null }
    finally { Remove-Item $file -Force -ErrorAction SilentlyContinue }
}

foreach ($line in Get-Content $envFile) {
    if ($line -match "^([A-Za-z_][A-Za-z0-9_]*)=(.*)$") {
        [Environment]::SetEnvironmentVariable($matches[1], $matches[2], "Process")
    }
}
foreach ($required in "RG", "LOC", "APPI_NAME") {
    if (-not [Environment]::GetEnvironmentVariable($required)) { throw "$required is missing in $envFile" }
}
$rg = $env:RG
$loc = $env:LOC
$prefix = if ($env:OWNER) { "$($env:OWNER)-cg" } else { "cg" }
$subscription = (Invoke-Az account show --query id -o tsv).Trim()
$appiId = (Invoke-Az resource show -g $rg -n $env:APPI_NAME --resource-type microsoft.insights/components --api-version 2020-02-02 --query id -o tsv).Trim()
$arm = "https://management.azure.com/subscriptions/$subscription/resourceGroups/$rg/providers"

# ------------------------------------------------------------------ workbook
if (-not $env:WORKBOOK_ID) {
    $env:WORKBOOK_ID = [guid]::NewGuid().ToString()
    Add-Content -Path $envFile -Value "WORKBOOK_ID=$($env:WORKBOOK_ID)"
}
$owner = if ($env:OWNER) { " ($($env:OWNER))" } else { "" }
$workbookJson = (Get-Content (Join-Path $here "workbook.json") -Raw).Replace("__APPI_ID__", $appiId)
Invoke-ArmPut "$arm/Microsoft.Insights/workbooks/$($env:WORKBOOK_ID)?api-version=2023-06-01" @{
    location = $loc
    kind = "shared"
    properties = @{
        displayName = "CodeGuardian AI$owner`: operations and cost"
        category = "workbook"
        sourceId = $appiId.ToLowerInvariant()
        serializedData = $workbookJson
        version = "Notebook/1.0"
    }
} "workbook"
Write-Host "workbook: https://portal.azure.com/#@/resource$($appiId.Substring(0, $appiId.IndexOf('/providers')))/providers/Microsoft.Insights/workbooks/$($env:WORKBOOK_ID)"

# ------------------------------------------------------------------ alerts
$actionGroupId = ""
if ($AlertEmail) {
    Invoke-Az monitor action-group create -g $rg -n "ag-$prefix" --short-name cgalerts --action email oncall $AlertEmail -o none | Out-Null
    $actionGroupId = (Invoke-Az monitor action-group show -g $rg -n "ag-$prefix" --query id -o tsv).Trim()
}
$alerts = @(
    @{ Name = "$prefix-failed-scans"; Severity = 2; Description = "A CodeGuardian scan failed closed (PR blocked by failure)"
       Query = 'customMetrics | where name == "codeguardian.scans" and tostring(customDimensions.status) == "failed" | where valueSum > 0' },
    @{ Name = "$prefix-a2a-failures"; Severity = 2; Description = "A2A calls between agents are failing"
       Query = 'customMetrics | where name == "codeguardian.a2a.calls" and tostring(customDimensions.status) == "failed" | summarize n = sum(valueSum) | where n >= 3' },
    @{ Name = "$prefix-pr-latency"; Severity = 3; Description = "PR gate slower than the 5-minute target"
       Query = 'customMetrics | where name == "codeguardian.scan.duration" and tostring(customDimensions.mode) == "pr" | where valueMax > 300' }
)
foreach ($alert in $alerts) {
    $groups = @()
    if ($actionGroupId) { $groups = @($actionGroupId) }
    Invoke-ArmPut "$arm/Microsoft.Insights/scheduledQueryRules/$($alert.Name)?api-version=2023-03-15-preview" @{
        location = $loc
        properties = @{
            displayName = $alert.Name; description = $alert.Description; severity = $alert.Severity; enabled = $true
            scopes = @($appiId); evaluationFrequency = "PT15M"; windowSize = "PT15M"; autoMitigate = $true
            criteria = @{ allOf = @(@{ query = $alert.Query; timeAggregation = "Count"; operator = "GreaterThan"; threshold = 0
                                       failingPeriods = @{ numberOfEvaluationPeriods = 1; minFailingPeriodsToAlert = 1 } }) }
            actions = @{ actionGroups = $groups }
        }
    } "alert"
    Write-Host "alert: $($alert.Name)"
}

# ------------------------------------------------------------------ budget (needs Cost Management write permission)
$budgetName = "$prefix-budget"
$contact = @{ contactRoles = @("Owner", "Contributor"); contactEmails = @() }
if ($AlertEmail) { $contact.contactEmails = @($AlertEmail) }
$notification = { param($threshold, $type) @{ enabled = $true; operator = "GreaterThanOrEqualTo"; threshold = $threshold
                                               thresholdType = $type } + $contact }
$budgetBody = @{ properties = @{
    category = "Cost"; amount = $BudgetUsd; timeGrain = "Monthly"
    timePeriod = @{ startDate = (Get-Date).ToUniversalTime().ToString("yyyy-MM-01T00:00:00Z")
                    endDate = (Get-Date).ToUniversalTime().AddYears(1).ToString("yyyy-MM-01T00:00:00Z") }
    notifications = @{ actual80 = (& $notification 80 "Actual"); forecast100 = (& $notification 100 "Forecasted") }
} }
$budgetUrl = "$arm/Microsoft.Consumption/budgets/$budgetName`?api-version=2023-05-01"
try {
    Invoke-ArmPut $budgetUrl $budgetBody "budget"
    Write-Host "budget: $budgetName, $BudgetUsd USD/month on $rg (80% actual, 100% forecast)"
} catch {
    $existing = $null
    try { $existing = Invoke-Az rest --method get --url $budgetUrl --query "properties.amount" -o tsv } catch { }
    if ($existing) {
        Write-Warning "budget $budgetName exists ($($existing.Trim()) USD/month) but could not be updated: $($_.Exception.Message)"
    } else {
        Write-Error "budget NOT created: $($_.Exception.Message). Needs Cost Management Contributor (or Contributor) on $rg." -ErrorAction Continue
        exit 1
    }
}

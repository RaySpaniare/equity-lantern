# 从公共历史行情接口收集股票日线，生成本机缓存。
param([datetime]$End = [datetime]'2026-12-22')
$ErrorActionPreference = 'Stop'
$StartEpoch = [DateTimeOffset]::Parse('2023-12-20T00:00:00Z').ToUnixTimeSeconds()
$EndEpoch = ([DateTimeOffset]::Parse($End.ToString('yyyy-MM-dd') + 'T00:00:00Z')).AddDays(1).ToUnixTimeSeconds()
$Symbols = @('SPY','AAPL','MSFT','NVDA','JPM','KO','XOM','PG')
$Path = Join-Path $PSScriptRoot 'history.csv'
$Temp = "$Path.tmp"

$Rows = $Symbols | ForEach-Object -Parallel {
    $Symbol = $_
    $Query = "period1=$using:StartEpoch&period2=$using:EndEpoch&interval=1d"
    try {
        $Payload = Invoke-RestMethod -TimeoutSec 20 ('https://query1.finance.yahoo.com/v8/finance/chart/' + $Symbol + '?' + $Query)
    } catch {
        $Payload = Invoke-RestMethod -TimeoutSec 20 ('https://query2.finance.yahoo.com/v8/finance/chart/' + $Symbol + '?' + $Query)
    }
    if (-not $Payload.chart.result) { throw "No prices for $Symbol" }
    $Result = $Payload.chart.result[0]
    $Quote = $Result.indicators.quote[0]
    for ($Index = 0; $Index -lt $Result.timestamp.Count; $Index++) {
        $Open = $Quote.open[$Index]
        $Close = $Quote.close[$Index]
        if ($Open -gt 0 -and $Close -gt 0) {
            [pscustomobject]@{
                date = [DateTimeOffset]::FromUnixTimeSeconds($Result.timestamp[$Index]).ToString('yyyy-MM-dd')
                symbol = $Symbol
                open = $Open
                close = $Close
            }
        }
    }
} -ThrottleLimit 4

foreach ($Symbol in $Symbols) {
    $Dates = $Rows | Where-Object symbol -EQ $Symbol | Select-Object -ExpandProperty date | Sort-Object
    if (-not $Dates -or ($End - [datetime]$Dates[-1]).Days -gt 4) {
        throw "Incomplete prices for $Symbol"
    }
}

try {
    $Rows | Sort-Object date,symbol | Export-Csv -Encoding utf8 -LiteralPath $Temp
    Move-Item -LiteralPath $Temp -Destination $Path -Force
} finally {
    if (Test-Path -LiteralPath $Temp) { Remove-Item -LiteralPath $Temp }
}
Write-Output "Saved $($Rows.Count) bars to $Path"

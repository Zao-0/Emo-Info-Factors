param([Parameter(Mandatory=$true)][string]$QueuePath)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.IRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]
$engine=[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]::TryCreateFromLanguage(
    [Windows.Globalization.Language]::new('zh-Hans-CN'))
$awaitMethod=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Read-AsyncResult($Operation,[Type]$ResultType) {
    $task=$awaitMethod.MakeGenericMethod($ResultType).Invoke($null,@($Operation))
    $task.Wait()
    return $task.Result
}
$utf8=New-Object System.Text.UTF8Encoding($false)
$jobs=Get-Content -Encoding UTF8 -LiteralPath $QueuePath -Raw | ConvertFrom-Json
foreach($job in $jobs) {
    if(Test-Path -LiteralPath $job.output) {continue}
    $stream=$null
    $bitmap=$null
    try {
        $file=Read-AsyncResult ([Windows.Storage.StorageFile]::GetFileFromPathAsync($job.input)) ([Windows.Storage.StorageFile])
        $stream=Read-AsyncResult ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder=Read-AsyncResult ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap=Read-AsyncResult ($decoder.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,[Windows.Graphics.Imaging.BitmapAlphaMode]::Ignore)) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result=Read-AsyncResult ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $lines=@(foreach($line in $result.Lines){
            $words=@(foreach($word in $line.Words){$b=$word.BoundingRect;[ordered]@{text=$word.Text;x=$b.X;y=$b.Y;width=$b.Width;height=$b.Height}})
            [ordered]@{text=$line.Text;words=$words}
        })
        $obj=[ordered]@{image_sha256=$job.sha256;source_path=$job.source_path;engine='Windows.Media.Ocr.OcrEngine';language='zh-Hans-CN';width=$bitmap.PixelWidth;height=$bitmap.PixelHeight;lines=$lines}
        $record=ConvertTo-Json -InputObject $obj -Depth 6 -Compress
        $null=[IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($job.output))
        $temp=$job.output+'.tmp'
        [IO.File]::WriteAllText($temp,$record,$utf8)
        [IO.File]::Move($temp,$job.output)
    } catch { Write-Output ("OCR deferred "+$job.sha256+" "+$_.Exception.Message) }
    finally { if($bitmap){$bitmap.Dispose()};if($stream){$stream.Dispose()} }
}

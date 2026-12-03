# Local Windows OCR fallback for a bounded list of scanned pages. No network calls.
param(
    [Parameter(Mandatory=$true)][string]$Source,
    [Parameter(Mandatory=$true)][string]$Pages,
    [Parameter(Mandatory=$true)][string]$Destination
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument,Windows.Data.Pdf,ContentType=WindowsRuntime]
$null = [Windows.Data.Pdf.PdfPageRenderOptions,Windows.Data.Pdf,ContentType=WindowsRuntime]
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$methods = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 }
$op = $methods | Where-Object { $_.IsGenericMethod -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$action = $methods | Where-Object { -not $_.IsGenericMethod } | Select-Object -First 1
function Resolve-Async($operation, [type]$type) {
    $task = $op.MakeGenericMethod($type).Invoke($null,@($operation))
    $task.Wait()
    return $task.Result
}
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { throw 'Windows OCR language is unavailable.' }
$file = Resolve-Async ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Source)) ([Windows.Storage.StorageFile])
$pdf = Resolve-Async ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($file)) ([Windows.Data.Pdf.PdfDocument])
foreach ($number in $Pages.Split(',')) {
    $page = $pdf.GetPage([uint32]([int]$number - 1))
    $stream = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
    try {
        $opts = [Windows.Data.Pdf.PdfPageRenderOptions]::new()
        $opts.DestinationWidth = [uint32]1800
        $a = $page.RenderToStreamAsync($stream,$opts)
        $action.Invoke($null,@($a)).Wait()
        $stream.Seek(0)
        $decoder = Resolve-Async ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $bitmap = Resolve-Async ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
        try {
            $result = Resolve-Async ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            $lines = @()
            foreach ($line in $result.Lines) {
                $words = @(foreach($word in $line.Words) {
                    $box = $word.BoundingRect
                    [ordered]@{text=$word.Text;x=[int]$box.X;y=[int]$box.Y;w=[int]$box.Width;h=[int]$box.Height}
                })
                $lines += [ordered]@{text=$line.Text;words=$words}
            }
            $data = [ordered]@{page=[int]$number; width=$bitmap.PixelWidth; height=$bitmap.PixelHeight; engine='Windows.Media.Ocr'; language=$engine.RecognizerLanguage.LanguageTag; lines=$lines}
            $path = Join-Path $Destination ($number+'.json')
            [IO.File]::WriteAllText($path,($data | ConvertTo-Json -Compress -Depth 8),[Text.UTF8Encoding]::new($false))
        } finally {$bitmap.Dispose()}
    } finally {$stream.Dispose();$page.Dispose()}
}

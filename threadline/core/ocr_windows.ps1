# Threadline: text recognition with the OCR built into Windows (Windows.Media.Ocr), no extra program needed.
# Called by core/ocr.py. ASCII only on purpose: Windows PowerShell 5.1 reads a script without a BOM in the ANSI code page.
#   -List                      prints the installed recognizer languages as JSON
#   -InFile a.json -OutFile b.jsonl -Language hu-HU
#                              a.json: [{"key": "...", "path": "..."}]; writes one JSON line per image:
#                              {"key", "text", "lines", "width", "height", "error"}
param([switch]$List, [string]$InFile, [string]$OutFile, [string]$Language = '')
$ErrorActionPreference = 'Stop'
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Foundation, ContentType = WindowsRuntime]
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false

if ($List) {
    $langs = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag })
    ConvertTo-Json -Compress -InputObject @{ languages = $langs; max = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension }
    exit 0
}

$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-Op($op, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
    $task.Wait(-1) | Out-Null
    $task.Result
}

if ($Language) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language $Language))
} else {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}
if ($null -eq $engine) { [Console]::Error.WriteLine("no OCR engine for language '$Language'"); exit 2 }
$maxDim = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension

$items = Get-Content -Raw -Encoding UTF8 $InFile | ConvertFrom-Json
$writer = New-Object System.IO.StreamWriter($OutFile, $false, (New-Object System.Text.UTF8Encoding $false))
foreach ($item in $items) {
    $row = @{ key = $item.key; text = ''; lines = 0; width = 0; height = 0; error = '' }
    $stream = $null
    try {
        $file = Wait-Op ([Windows.Storage.StorageFile]::GetFileFromPathAsync($item.path)) ([Windows.Storage.StorageFile])
        $stream = Wait-Op ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
        $decoder = Wait-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $w = [double]$decoder.OrientedPixelWidth; $h = [double]$decoder.OrientedPixelHeight
        $row.width = [int]$w; $row.height = [int]$h
        # small pictures (screenshots sent shrunk) read better enlarged; the engine refuses anything over its maximum
        $scale = 1.0
        $longest = [Math]::Max($w, $h)
        if ($longest -gt $maxDim) { $scale = $maxDim / $longest }
        elseif ($longest -lt 1600) { $scale = [Math]::Min(3.0, 1600 / $longest) }
        $transform = New-Object Windows.Graphics.Imaging.BitmapTransform
        $transform.ScaledWidth = [uint32][Math]::Max(1, [Math]::Floor($w * $scale))
        $transform.ScaledHeight = [uint32][Math]::Max(1, [Math]::Floor($h * $scale))
        $transform.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode]::Fant
        $bitmap = Wait-Op ($decoder.GetSoftwareBitmapAsync(
            [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied, $transform,
            [Windows.Graphics.Imaging.ExifOrientationMode]::RespectExifOrientation,
            [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage)) ([Windows.Graphics.Imaging.SoftwareBitmap])
        $result = Wait-Op ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        $texts = @($result.Lines | ForEach-Object { $_.Text })
        $row.text = ($texts -join "`n")
        $row.lines = $texts.Count
        $bitmap.Dispose()
    } catch {
        # the async calls wrap the real reason (unknown format, no access...) in "one or more errors occurred"
        $ex = $_.Exception
        while ($null -ne $ex.InnerException) { $ex = $ex.InnerException }
        $row.error = $ex.Message.Split("`n")[0].Trim()
    } finally {
        if ($null -ne $stream) { $stream.Dispose() }
    }
    $writer.WriteLine((ConvertTo-Json -Compress -InputObject $row))
    $writer.Flush()
}
$writer.Close()

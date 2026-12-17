"""Windows OCR prin WinRT. PDF pe stdin, liniile recunoscute pe stdout."""
import json
import os
from pathlib import Path
import subprocess


class OcrError(Exception):
    pass


# Comandă fixă: conținutul și numele fișierului nu ajung în codul PowerShell.
COMMAND = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$async = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Length -eq 1
}
$resultMethod = $async | Where-Object {
    $_.IsGenericMethod -and $_.GetGenericArguments().Length -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
}
function Read-Operation($operation, [Type]$type) {
    $task = $resultMethod.MakeGenericMethod($type).Invoke($null, @($operation))
    if (!$task.Wait(60000)) { throw 'Timeout' }
    return ,$task.Result
}
$engineType = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$engines = [ordered]@{}
foreach ($tag in 'en','ru') {
    $lang = $engineType::AvailableRecognizerLanguages | Where-Object {
        $_.LanguageTag.Split('-')[0] -eq $tag
    } | Select-Object -First 1
    if ($lang) { $engines[$tag] = $engineType::TryCreateFromLanguage($lang) }
}
if (!$engines.Count) { exit 4 }
$stream = [System.IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($stream)
$stream.Position = 0
$inputStream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($stream)
$pdfType = [Windows.Data.Pdf.PdfDocument,Windows.Data.Pdf,ContentType=WindowsRuntime]
$pdf = Read-Operation ($pdfType::LoadFromStreamAsync($inputStream)) $pdfType
if ($pdf.PageCount -lt 1 -or $pdf.PageCount -gt 100) { exit 5 }
$decoderType = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$bitmapType = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrLine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrWord,Windows.Foundation,ContentType=WindowsRuntime]
$resultType = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
for ($i=0; $i -lt $pdf.PageCount; $i++) {
    $page = $mem = $bitmap = $null
    $row = @{page=$i+1; status='failed'; lines=@(); russian=@(); languages=@()}
    try {
        $page = $pdf.GetPage($i)
        $mem = [Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]::new()
        $opt = [Windows.Data.Pdf.PdfPageRenderOptions,Windows.Data.Pdf,ContentType=WindowsRuntime]::new()
        $opt.DestinationWidth = [Math]::Floor([Math]::Min(1600.0,2400.0*$page.Size.Width/$page.Size.Height))
        if (!$opt.DestinationWidth) { throw 'Invalid dimensions' }
        $render = ($async | Where-Object { !$_.IsGenericMethod -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' }).Invoke($null, @($page.RenderToStreamAsync($mem,$opt)))
        if (!$render.Wait(60000)) { throw 'Timeout' }
        $mem.Seek(0)
        $decoder = Read-Operation ($decoderType::CreateAsync($mem)) $decoderType
        $bitmap = Read-Operation ($decoder.GetSoftwareBitmapAsync()) $bitmapType
        foreach ($tag in $engines.Keys) {
            $result = Read-Operation ($engines[$tag].RecognizeAsync($bitmap)) $resultType
            $lines = @(foreach ($line in $result.Lines) {
                if ($line.Words.Count) {
                    $pos = ($line.Words | Select-Object -First 1).BoundingRect
                    @{text=$line.Text; x=[Math]::Round($pos.X/$bitmap.PixelWidth,4);
                      y=[Math]::Round($pos.Y/$bitmap.PixelHeight,4)}
                }
            })
            if ($tag -eq 'en' -or !$engines.Contains('en')) { $row.lines = $lines }
            else { $row.russian = $lines }
            $row.languages += $tag
            $row.status = 'review'
        }
    } catch { # Pagina rămâne în index, inclusiv la eroare.
    }
    finally {
        foreach ($resource in $bitmap,$mem,$page) {
            if ($resource) { $resource.Dispose() }
        }
    }
    [Console]::WriteLine(($row | ConvertTo-Json -Compress -Depth 5))
}
"""


def scan(pdf, count):
    if os.name != 'nt':
        raise OcrError('OCR_WINDOWS_REQUIRED')
    shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        proc = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-Command', COMMAND],
                              input=pdf, capture_output=True, timeout=30 + 15 * count,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        if proc.returncode == 4:
            raise OcrError('OCR_LANGUAGE')
        if proc.returncode:
            raise OcrError('OCR_ENGINE')
        pages = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
        if [p['page'] for p in pages] != list(range(1, count+1)):
            raise OcrError('OCR_PAGE_COUNT')
        return pages
    except subprocess.TimeoutExpired:
        raise OcrError('OCR_TIMEOUT') from None
    except (OSError, ValueError, KeyError):
        raise OcrError('OCR_ENGINE') from None

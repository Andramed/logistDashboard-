"""Citire izolată. Nu transmite nume, chei sau text din PDF în argumente ori loguri."""
import io
import json
import os
import subprocess
import sys

from windows_ocr import OcrError, scan


def _limit_memory():
    # Windows 10+ permite joburi imbricate. Limita se aplică inclusiv procesului WinRT.
    if os.name == 'nt':
        import ctypes as c
        from ctypes import wintypes as w

        class Limits(c.Structure):
            _fields_ = [('process_time', c.c_int64), ('job_time', c.c_int64),
                        ('flags', w.DWORD), ('minimum', c.c_size_t), ('maximum', c.c_size_t),
                        ('active', w.DWORD), ('affinity', c.c_size_t),
                        ('priority', w.DWORD), ('scheduling', w.DWORD)]

        class Extended(c.Structure):
            _fields_ = [('basic', Limits), ('io', c.c_uint64 * 6),
                        ('process_limit', c.c_size_t), ('job_limit', c.c_size_t),
                        ('peak_process', c.c_size_t), ('peak_job', c.c_size_t)]

        kernel = c.WinDLL('kernel32', use_last_error=True)
        kernel.CreateJobObjectW.restype = w.HANDLE
        job = w.HANDLE(kernel.CreateJobObjectW(None, None))
        info = Extended()
        info.basic.flags = 0x2000 | 0x200  # KILL_ON_JOB_CLOSE | JOB_MEMORY
        info.job_limit = 768 * 1024**2
        if not (job and kernel.SetInformationJobObject(job, 9, c.byref(info), c.sizeof(info))
                and kernel.AssignProcessToJobObject(job, w.HANDLE(-1))):
            raise OcrError('PDF_ISOLATION')
        # Handle păstrat până la terminarea procesului.
    elif sys.platform == 'linux':
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (768 * 1024**2,) * 2)


def _read(pdf, recognize):
    from pypdf import PdfReader
    if not pdf.startswith(b'%PDF-'):
        raise OcrError('NOT_PDF')
    reader = PdfReader(io.BytesIO(pdf), strict=True)
    if reader.is_encrypted:
        raise OcrError('LOCKED_PDF')
    count = len(reader.pages)
    if not 1 <= count <= 100:
        raise OcrError('PAGE_LIMIT')
    if not recognize:
        return count
    layers = []
    for page in reader.pages:
        try:
            layers.append(page.extract_text()[:16000])
        except Exception:
            layers.append('')
    rows = scan(pdf, count)
    for row, page, layer in zip(rows, reader.pages, layers):
        row.update(rotation=page.rotation, layer=layer)
    return rows


def _render(pdf, pages):
    """Doar pixelii paginilor alese, fără metadate, text ascuns sau atașamente."""
    import base64
    import math
    import pypdfium2 as pdfium

    images = []
    with pdfium.PdfDocument(pdf) as doc:
        doc.init_forms()  # Include valorile vizibile din formularele PDF completate.
        if not 1 <= len(doc) <= 100:
            raise OcrError('PAGE_LIMIT')
        for n in pages:
            if not 1 <= n <= len(doc):
                raise OcrError('INVALID_PAGES')
            page = doc[n - 1]
            try:
                width, height = page.get_size()
                if not all(math.isfinite(v) and v > 0 for v in (width, height)):
                    raise OcrError('INVALID_PDF')
                bitmap = page.render(scale=min(1600 / width, 2400 / height), draw_annots=True)
                try:
                    output = io.BytesIO()
                    bitmap.to_pil().convert('RGB').save(output, format='JPEG', quality=93)
                    images.append(base64.b64encode(output.getvalue()).decode('ascii'))
                finally:
                    bitmap.close()
            finally:
                page.close()
    return images


def process_pdf(pdf, page_count=None, *, render=None):
    if len(pdf) > 10 * 1024**2:
        raise OcrError('FILE_TOO_LARGE')
    env = {k: v for k, v in os.environ.items()
           if k.upper() in {'SYSTEMROOT','WINDIR','TEMP','TMP','USERPROFILE','LOCALAPPDATA',
                            'APPDATA','PROGRAMFILES','PROGRAMDATA','PATH','SYSTEMDRIVE'}}
    args = ['scan' if page_count else 'check']
    if render is not None:
        args = ['render', *map(str, render)]
        page_count = len(render)
    try:
        proc = subprocess.run([sys.executable, '-B', __file__, *args],
                              input=pdf, capture_output=True, env=env,
                              timeout=60 + 15 * page_count if page_count else 15,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        result = json.loads(proc.stdout)
        if 'error' in result:
            raise OcrError(result['error'])
        return result['data']
    except subprocess.TimeoutExpired:
        raise OcrError('OCR_TIMEOUT') from None
    except (OSError, ValueError, KeyError):
        raise OcrError('PDF_WORKER') from None


if __name__ == '__main__':
    try:
        _limit_memory()
        pdf = sys.stdin.buffer.read()
        if sys.argv[1] == 'render':
            data = _render(pdf, [int(n) for n in sys.argv[2:]])
        else:
            data = _read(pdf, sys.argv[1] == 'scan')
        print(json.dumps({'data': data}))
    except OcrError as error:
        print(json.dumps({'error': str(error)}))
    except Exception:
        print('{"error":"INVALID_PDF"}')

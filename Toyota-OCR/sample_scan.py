"""Generează în Windows o probă fictivă fără strat de text, cu o pagină neatribuită."""
from io import BytesIO
from pathlib import Path
import subprocess
import sys

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

DRAW = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Drawing
$img=[Drawing.Bitmap]::new(1200,1700)
$g=[Drawing.Graphics]::FromImage($img)
$g.Clear([Drawing.Color]::White)
$g.TextRenderingHint=[Drawing.Text.TextRenderingHint]::AntiAliasGridFit
$f=[Drawing.Font]::new('Arial', 34)
$b=[Drawing.Brushes]::Black
$g.DrawString('LTM 112', $f, $b, 70, 60)
$g.DrawString('Check', $f, $b, 910, 60)
$g.DrawString('DKV509', $f, $b, 70, 145)
$g.DrawString('GEF 0071', $f, $b, 70, 230)
$g.DrawString('TOYOTA   /   KOITO', $f, $b, 70, 430)
$g.DrawString('Order TEST-108', $f, $b, 70, 540)
$g.DrawString('Loading: Test Depot', $f, $b, 70, 690)
$g.DrawString('Zagruzka 06:00', $f, $b, 70, 920)
$img.Save([Console]::OpenStandardOutput(),[Drawing.Imaging.ImageFormat]::Jpeg)
"""


def example(blank=False):
    writer = PdfWriter()
    page = writer.add_blank_page(600, 850)
    if not blank:
        jpeg = subprocess.check_output(['powershell.exe', '-NoProfile', '-NonInteractive',
                                        '-Command', DRAW], timeout=20)
        image = DecodedStreamObject()
        image.set_data(jpeg)
        image.update({NameObject('/'+k): NameObject('/'+v) for k, v in
                      dict(Type='XObject', Subtype='Image', ColorSpace='DeviceRGB', Filter='DCTDecode').items()})
        image.update({NameObject('/'+k): NumberObject(v) for k, v in
                      dict(Width=1200, Height=1700, BitsPerComponent=8).items()})
        page['/Resources'][NameObject('/XObject')] = DictionaryObject({NameObject('/Scan'): writer._add_object(image)})
        contents = DecodedStreamObject()
        contents.set_data(b'q 600 0 0 850 0 0 cm /Scan Do Q')
        page[NameObject('/Contents')] = writer._add_object(contents)
        writer.add_blank_page(600, 850)
    data = BytesIO()
    writer.write(data)
    return data.getvalue()


if __name__ == '__main__':
    data = example('--blank' in sys.argv)
    if '--stdout' in sys.argv:
        sys.stdout.buffer.write(data)
    else:
        directory = Path(__file__).parent / 'work'
        directory.mkdir(exist_ok=True)
        path = directory / 'Toyota-T06.pdf'
        with path.open('xb') as f:
            f.write(data)
        print(path)

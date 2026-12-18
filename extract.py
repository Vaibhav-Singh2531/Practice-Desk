"""Page transcription, OCR and source-linked invoice parsing."""
import io
import os
import re
import subprocess
from decimal import Decimal

import pymupdf
from PIL import Image, ImageChops, ImageOps

TESSERACT = os.getenv('TESSERACT', 'tesseract')
Image.MAX_IMAGE_PIXELS = 30_000_000
NUMBER = r'-?[\d,]+(?:\.\d+)?'
DETAILED = re.compile(
    rf'^(\S+)\s+(.+?)\s+(\d\w{{3,7}})\s+(\d+(?:\.\d+)?|[?S]|[A-Z]\d+|)\s*([A-Za-z]+)\s+'
    rf'({NUMBER})\s+(\d+(?:\.\d+)?%)\s+({NUMBER})$')
SIMPLE = re.compile(rf'^(.+?)\s+({NUMBER})\s+({NUMBER})\s+({NUMBER})$')


def render(page, width=1500):
    scale = min(width / page.rect.width, 2600 / page.rect.height)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB)
    return Image.frombytes('RGB', (pix.width, pix.height), pix.samples)


def open_image(data):
    image = Image.open(io.BytesIO(data), formats=['PNG', 'JPEG'])
    if image.width * image.height > Image.MAX_IMAGE_PIXELS:
        raise ValueError('Image exceeds 30 megapixels.')
    return ImageOps.exif_transpose(image).convert('RGB')


def recognize(image, mode=6, options=()):
    buf = io.BytesIO()
    image.save(buf, format='PNG')
    command = [TESSERACT, 'stdin', 'stdout', '--psm', str(mode), *options]
    out = subprocess.run(command, input=buf.getvalue(), capture_output=True, check=True,
                         timeout=40, env={**os.environ, 'OMP_THREAD_LIMIT': '1'})
    return out.stdout.decode('utf8').strip()


def ocr(image):
    image.thumbnail((2400, 2400))
    rotations = [0, 90, 270, 180]
    # Check orientation on a reduced copy before reading the full table.
    preview = image.copy()
    preview.thumbnail((950, 950))
    scores = {}
    for angle in rotations:
        sample = recognize(preview.rotate(angle, expand=True))
        scores[angle] = len(re.findall(r'\b[A-Za-z]{3,}\b', sample))
        if angle == 0 and scores[angle] >= 18 and image.height >= image.width:
            break
    angle = max(scores, key=scores.get)
    image = image.rotate(angle, expand=True)
    raw = recognize(image, options=['tsv'])
    groups = {}
    for record in raw.splitlines()[1:]:
        parts = record.split('\t')
        if len(parts) != 12 or not parts[-1].strip():
            continue
        x, y, w, h = map(int, parts[6:10])
        word = parts[-1].strip()
        if re.match(r'^[O0-9][S0-9][A-Z]{5}', word) and len(word) == 15:
            # Re-read the numeric prefix independently of the surrounding letters.
            cut = image.crop((x, y-2, x+round(w * 2 / len(word)), y+h+2))
            prefix = recognize(ImageOps.expand(cut.resize((cut.width*4, cut.height*4)), 16, 'white'),
                               7, ['-c', 'tessedit_char_whitelist=0123456789'])
            if re.fullmatch(r'\d{2}', prefix):
                word = prefix + word[2:]
        groups.setdefault(tuple(parts[1:5]), []).append((x, w, word, float(parts[10])))
    lines, uncertain = [], []
    for words in groups.values():
        line = ''
        end = 0
        for x, width, word, confidence in words:
            if line:
                line += '    ' if x-end > image.width * .045 else ' '
            line += word
            end = x+width
        lines.append(line)
        if any(w[3] < 55 for w in words) or '?' in line or 'GSTIN' in line:
            uncertain.append(line)
    # Large display headings can disappear in single-block mode.
    header = recognize(image.crop((0, 0, image.width, round(image.height*.14))), 3)
    for line in header.splitlines():
        if re.match(r'^(tax invoice|invoice\s+|credit note)', line, re.I) and line not in lines:
            lines.insert(0, line)
    red, green, blue = image.split()
    ink = ImageChops.subtract(blue, red).point(lambda v: 255 if v > 72 else 0)
    box = ink.getbbox()
    if box and box[2]-box[0] > 40 and box[3]-box[1] < image.height*.25:
        note = ImageOps.expand(ImageOps.invert(ink.crop(box)), 15, 255)
        candidates = [recognize(note.rotate(deg, fillcolor=255, expand=True), 7)
                      for deg in (0, -5)]
        note_text = max(candidates, key=lambda s: len(re.findall(r'\b[A-Za-z]{4,}\b', s)))
        if note_text:
            lines.append('Ink annotation (review) ' + note_text)
            uncertain.append(lines[-1])
    return lines, uncertain, angle


def source(doc, page, line):
    return dict(document_id=doc, page=page, anchor=line)


def transcribe(doc, data, mime):
    pages, warnings = [], []
    pdf = None
    if mime == 'application/pdf':
        if b'%%EOF' not in data[-8192:]:
            raise ValueError('Damaged PDF. Upload a complete copy.')
        try:
            pdf = pymupdf.open(stream=data, filetype='pdf')
        except Exception:
            raise ValueError('Unable to read PDF.') from None
        if pdf.needs_pass or not 1 <= len(pdf) <= 60:
            raise ValueError('Use an unlocked PDF with 1–60 pages.')
    for number in range(1, len(pdf)+1 if pdf else 2):
        page = pdf[number-1] if pdf else None
        lines, angle, method = [], 0, 'text'
        if page is not None:
            lines = [s.strip() for s in page.get_text(sort=True).splitlines() if s.strip()]
        # Render pages containing substantial images, even with a text layer.
        has_scan = page is not None and any(
            abs(pymupdf.Rect(i['bbox'])) > abs(page.rect)*.08 for i in page.get_image_info())
        if not lines or has_scan:
            method = 'OCR' if not lines else 'text + OCR'
            image = render(page) if page is not None else open_image(data)
            if page is not None and not lines and len(page.get_images()) == 1:
                original = pdf.extract_image(page.get_images()[0][0])
                if original and original['ext'] == 'png' and original['width'] < 2000:
                    image = open_image(original['image'])
            scanned, uncertain, angle = ocr(image)
            known = {' '.join(line.split()) for line in lines}
            lines.extend(s for s in scanned if ' '.join(s.split()) not in known)
            for line in uncertain:
                warnings.append(dict(message='Verify OCR against original', **source(doc, number, line)))
        if not lines:
            warnings.append(dict(message='No readable text', document_id=doc, page=number, box=[0,0,1,1]))
        pages.append(dict(number=number, method=method, rotation=angle, text='\n'.join(lines)))
    if not any(p['text'] for p in pages):
        raise ValueError('No readable text found.')
    return pages, warnings


def money(value):
    return Decimal(value.replace(',', ''))


def extract(doc, data, mime):
    pages, warnings = transcribe(doc, data, mime)
    fields, items, register = {}, [], []
    first = pages[0]['text']
    kind = 'Document'
    if re.search('registrant profile|registration certificate', first, re.I):
        kind = 'Registration'
    elif re.search('invoice register', first, re.I):
        kind = 'Register'
    elif re.search('credit note', first[:100], re.I):
        kind = 'Credit note'
    elif re.search(r'^\s*(?:tax\s+)?invoice\b|qty.*(?:rate|unit price)|^document no\.', first, re.I|re.M):
        kind = 'Invoice'

    patterns = {
        'vendor': r'^(?:legal name|vendor|supplier|seller)\s*:\s*(.+?)(?=\s{3,}|\s+Document no|$)',
        'manufacturer': r'manufacturer\s*:\s*(.+)$',
        'buyer': r'^(?:Name|Bill to):\s*(.+?)(?=\s{3,}|\s+Name:|$)',
        'gstin': r'GSTIN(?: sample)?\s*:\s*([A-Z0-9]{12,18})\b',
        'invoice_number': r'^(?:tax )?invoice(?: number| no\.?)?\s*[:#]?\s+([A-Z0-9][\w/-]*\d[\w/-]*)',
        'date': r'\b(\d{1,2}[ /.-](?:[a-z]{3,9}|\d{1,2})[ /.-]\d{2,4}|\d{4}-\d\d-\d\d)\b',
        'currency': r'\b(INR|USD|EUR|GBP|AUD|CAD)\b',
        'subtotal': rf'^(?:net taxable value|subtotal)\s*:?\s*(?:[A-Z]{{3}})?\s*({NUMBER})$',
        'tax': rf'^(?:IGST on taxable rows|GST|tax|VAT)\s*:?\s*(?:[A-Z]{{3}})?\s*({NUMBER})$',
        'handling': rf'^(?:handling|shipping|freight)\s*:?\s*(?:[A-Z]{{3}})?\s*({NUMBER})$',
        'total': rf'^(?:amount due(?: as printed)?|printed total|grand total|total(?: due)?)\s*:?\s*(?:[A-Z]{{3}})?\s*({NUMBER})$',
    }
    if kind == 'Registration':
        patterns['registrant'] = patterns.pop('vendor')
        patterns = {k:patterns[k] for k in ('registrant','gstin')}
    if kind == 'Credit note':
        patterns['original_invoice'] = r'original invoice\s*:\s*(\S+)'
    if kind == 'Document' or kind == 'Register':
        patterns = {}
    header = None
    columns = []
    for page in pages:
        previous = ''
        for raw in page['text'].splitlines():
            ref = source(doc, page['number'], raw)
            line = ' '.join(raw.split())
            if not line:
                continue
            if kind == 'Register':
                if line.startswith('#'):
                    header = line
                    columns = re.split(r'\s{2,}',raw.strip())
                elif re.match(r'^\d+\s+', line):
                    values = re.split(r'\s{2,}',raw.strip())
                    cells = dict(zip(columns,values)) if len(columns)==len(values) else {}
                    if not cells:
                        warnings.append(dict(message='Verify column alignment', **ref))
                    register.append(dict(header=header, cells=cells, **ref))
                continue
            for key, pattern in patterns.items():
                match = re.search(pattern, raw, re.I)
                if match and key not in fields:
                    if key == 'gstin' and page['method'] != 'text' and not re.fullmatch(
                            r'\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]{3}', match[1]):
                        warnings.append(dict(message='Uncertain scanned identifier. Read the original.', **ref))
                        continue
                    fields[key] = dict(value=match[1].strip(), **ref)
            if kind not in ('Invoice','Credit note'):
                continue
            number = re.search(r'Document no\.?:\s*(\S+)', line, re.I)
            if number:
                fields.setdefault('invoice_number', dict(value=number[1], **ref))
            if previous.upper().startswith('SUPPLIER BILL TO'):
                columns = re.split(r'\s{3,}', raw)
                fields.setdefault('vendor', dict(value=columns[0], **ref))
                if len(columns)>1:
                    fields.setdefault('buyer', dict(value=columns[1], **ref))
            previous = line
            detail = DETAILED.match(line)
            basic = SIMPLE.match(line)
            if detail:
                sku, desc, hsn, qty, unit, price, tax, amount = detail.groups()
                if not re.fullmatch(r'\d+(?:\.\d+)?',qty):
                    qty = None
                    warnings.append(dict(message='Quantity unclear', **ref))
                if not hsn.isdigit():
                    hsn = None
                    warnings.append(dict(message='Verify product code', **ref))
                items.append(dict(sku=sku, description=desc, hsn=hsn, quantity=qty, unit=unit,
                                  unit_price=price, tax_rate=tax, amount=amount, **ref))
            elif basic and not re.search('total|amount|tax', line, re.I):
                desc, qty, price, amount = basic.groups()
                items.append(dict(description=desc, quantity=qty, unit_price=price, amount=amount, **ref))
            elif re.match(r'^\w+-\d+\s+.+\d+%',line):
                warnings.append(dict(message='Unparsed table row', **ref))
    if items and 'total' in fields:
        rows = sum(money(item['amount']) for item in items)
        expected = rows + sum(money(fields[k]['value']) for k in ('tax','handling') if k in fields)
        difference = money(fields['total']['value'])-expected
        if difference:
            warnings.insert(0,dict(message=f'Printed total differs by {difference:,.2f}. Rows plus detected charges total {expected:,.2f}.',
                                   **fields['total']))
    elif kind in ('Invoice','Credit note'):
        warnings.insert(0,dict(message='Missing rows or total. Verify document completeness.',
                               **source(doc, 1, first.splitlines()[0] if first else '')))
    return dict(kind=kind, pages=pages, fields=fields, items=items, register=register, warnings=warnings)

"""Propuneri Toyota din linii OCR poziționate. Nicio decizie în locul operatorului."""
import re

from classify import classify
from domain import Action, Code, Extraction, OcrPage, Order, Reading, Stop
from toyota_rules import COMPANIES, LINES, markers, trailer_role, written_deadline


TRUCK = re.compile(r'\b(' + '|'.join(' *'.join(prefix) for prefix in COMPANIES) + r')[ :\-]*(\d+)\b', re.I)
ROUTE = re.compile(r'\b(' + '|'.join(' *'.join(prefix) for prefix in LINES) + r')[ :\-]*(\d{1,2} \d{1,2}|\d+)\b', re.I)
TRAILER = re.compile(r'\b(GEF(?:\s*(?:\([12]\)|[12](?=\s+\d|[:=])))?|CEV|STL)[ :=\-]*(\d+)\b', re.I)
REF = re.compile(r'\b(?:order|auftrag|comanda|comandă|ref)(?:\s+(?:no|nr|id))?[.# :=\-]+'
                 r'((?=[\w/-]*\d)[\w/-]+)', re.I)
TIME = re.compile(r'(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d(?!\d)')
DATE = re.compile(r'\b(?:\d{4}-\d\d-\d\d|\d\d\.\d\d(?:\.\d{4})?)\b')
TASK = re.compile(r'\b(?:start|eta|parking|стоянка|смена|прицеп)\b', re.I)
STOP = re.compile(r'^(Loading|Unloading|Pickup|Delivery)\s*[:\-]\s*(.+)', re.I)


def reading(page, raw=None, value=None, uncertain=False):
    if not raw:
        return Reading(raw=None, value=None, page=None, source='unknown', quality='missing')
    return Reading(raw=raw, value=None if uncertain else value or raw, page=page,
                   source='unknown', quality='uncertain' if uncertain else 'clear')


def identifier(page, matches, route=False):
    if not matches:
        return reading(page)
    values = {m[1].upper().replace(' ', '') + m[2].replace(' ', '') for m in matches}
    # De exemplu DKV5 ar putea fi doar partea tipărită a liniei DKV509.
    partial = route and len(matches[0][2].replace(' ', '')) < 3
    return reading(page, ' / '.join(dict.fromkeys(m[0] for m in matches)),
                   next(iter(values)), len(values) != 1 or partial)


def action(page, text, origin):
    tags = markers(text)
    times = TIME.findall(text)
    if not (tags or times or TASK.search(text)):
        return None
    kind = tags[0] if tags else 'start' if re.search(r'\bstart\b', text, re.I) else 'unknown'
    if len(tags) > 1 or len(times) > 2:
        times = []
    first = times[0] if times else None
    role = ('deadline' if written_deadline(text, first) else
            'eta' if re.search(r'\beta\b', text, re.I) else
            'start' if kind == 'start' and first else 'unknown')
    date = DATE.search(text)
    raw = date[0] if date else None
    normalized = '-'.join(reversed(raw.split('.'))) if raw and '.' in raw else raw
    return Action(origin=origin, note=reading(page, text), kind=kind,
                  date=reading(page, raw, normalized, bool(raw and len(raw) != 10)),
                  time=reading(page, first, first.zfill(5) if first else None),
                  time_to=reading(page, times[1], times[1].zfill(5)) if len(times) == 2 else reading(page),
                  time_role=role, stop_index=None)


def blocks(lines):
    # Despărțire numai pe antete distincte, nu pe un cod de camion unic în lot.
    for pattern in REF, TRUCK:
        starts = [i for i, line in enumerate(lines) if pattern.search(line['text'])]
        if len(starts) >= 2 and all(lines[b]['y'] - lines[a]['y'] > 0.18
                                    for a, b in zip(starts, starts[1:])):
            cuts = [0, *starts[1:], len(lines)]
            return [lines[a:b] for a, b in zip(cuts, cuts[1:])]
    return [lines]


def propose(page, lines, top, template):
    text = '\n'.join(line['text'] for line in lines)
    trucks, routes, refs = [list(p.finditer(text)) for p in (TRUCK, ROUTE, REF)]
    if not (trucks or routes or refs or template != 'UNKNOWN'):
        return None
    codes, actions, stops = [], [], []
    for line in lines:
        s = line['text'].strip()
        for m in TRAILER.finditer(s):
            label = m[1].upper()
            codes.append(Code(label=label, reading=reading(page, m[2], uncertain=label == 'GEF' and m[2] in ('1','2'))))
        stop = STOP.match(s)
        if stop:
            kind = {'loading':'loading','pickup':'loading','unloading':'unloading','delivery':'delivery'}[stop[1].lower()]
            times = TIME.findall(s)
            site = TIME.split(stop[2])[0].strip(' -')
            stops.append(Stop(kind=kind, site=reading(page, site), date=reading(page),
                              time_from=reading(page, times[0], times[0].zfill(5)) if times else reading(page),
                              time_to=reading(page, times[1], times[1].zfill(5)) if len(times)==2 else reading(page)))
            continue
        origin = ('unknown' if line['y'] is None else
                  'corner' if line['y'] - top <= .2 and (line['x'] < .35 or line['x'] > .6)
                  else 'body')
        item = action(page, s, origin)
        if item:
            actions.append(item)
    indexed = any(trailer_role(c.label) in ('current', 'next') for c in codes)
    role = 'current' if indexed else 'tour'
    current = [c.reading for c in codes if trailer_role(c.label) == role]
    trailer = current[0] if len(current) == 1 else reading(page)
    return Order(template=template, pages=[page], truck=identifier(page, trucks),
                 route=identifier(page, routes, True), trailer=trailer, header_codes=codes,
                 order_ref=reading(page, refs[0][1] if refs else None, uncertain=len(refs)>1),
                 actions=actions, stops=stops, notes=[], references=[])


def combine_passes(row):
    """Folosim a doua citire pentru note chirilice și coduri omise la prima trecere."""
    lines = list(row['lines'])
    for ru in row.get('russian', []):
        text = ru['text']
        cyrillic = re.search(r'\b(?:загрузка|доставка|до|смена|стоянка|прицеп)\b', text, re.I)
        trailer = TRAILER.fullmatch(text.strip())
        if not (cyrillic or trailer):
            continue
        overlap = [line for line in lines if abs(line['y']-ru['y']) < .009
                   and abs(line['x']-ru['x']) < .04]
        if trailer:
            if any(TRAILER.search(line['text']) for line in overlap):
                continue
            # Nu interpretăm litera I ca cifra 1 fără o citire explicită.
            lines.append(ru)
        else:
            for line in overlap:
                if not any(pattern.search(line['text']) for pattern in (TRUCK, ROUTE, TRAILER, REF)):
                    lines.remove(line)
            lines.append(ru)
    return sorted(lines, key=lambda line: (line['y'], line['x']))


def extract(rows, count):
    if [row['page'] for row in rows] != list(range(1, count+1)):
        raise ValueError('OCR_PAGE_COUNT')
    result = Extraction(orders=[], unassigned_pages=[], unassigned_notes=[])
    pages = []
    for row in rows:
        number = row['page']
        lines = combine_passes(row)
        layer = row.get('layer', '').strip()
        positioned = bool(lines)
        if not positioned and layer:
            lines = [dict(text=t, x=None, y=None) for t in layer.splitlines() if t.strip()]
        template = classify(lines)
        raw = '\n'.join(line['text'] for line in lines)
        if row.get('russian'):
            for title, original in [('EN', row['lines']), ('RU', row['russian'])]:
                other = '\n'.join(line['text'] for line in sorted(original, key=lambda v: (v['y'], v['x'])))
                if other and other != raw:
                    raw += '\n\nOCR ' + title + '\n' + other
        if layer and layer != raw and positioned:
            raw += '\n\nText PDF\n' + layer
        pages.append(OcrPage(page=number, rotation=row.get('rotation', 0), status=row['status'],
                             template=template, text=raw[:32000], languages=row.get('languages', [])))
        groups = blocks(lines) if positioned else [lines]
        # Un strat text fără coordonate nu poate propune instrucțiuni de colț.
        if positioned and layer and len(groups) == 1:
            for pattern in (TRUCK, ROUTE, REF, TRAILER):
                if not any(pattern.search(v['text']) for v in lines):
                    for match in pattern.finditer(layer):
                        lines.append(dict(text=match[0], x=None, y=None))
        before = len(result.orders)
        for i, group in enumerate(groups):
            order = propose(number, group, group[0]['y'] if i else 0, classify(group))
            if order:
                result.orders.append(order)
        if before == len(result.orders):
            result.unassigned_pages.append(number)
    return result, pages

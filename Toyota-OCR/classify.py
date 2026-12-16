"""Clasifică local JSON-ul Windows, fără a exporta liniile OCR, nume sau coduri."""
from pathlib import Path
import argparse, json, re

def classify(lines):
    s=' '.join(line['text'] for line in lines).upper()
    c=re.sub(r'[^A-Z0-9]','',s)
    hits={
        'DAS1_LESQUIN':bool(re.search(r'DAS[1I]',c)) and 'LESQUIN' in c and 'AEROMETALLIC' in c,
        'CAP10_TRADISA':'CAP10' in c and 'TRADISA' in c and 'ONCD' in c,
        'DDP30_ONCD':'DDP30' in c and 'YUSEN' in c and 'ONCD' in c,
        'DKV_KOITO':'DKV' in c and 'KOITO' in c,
        'DKV_DENSO':'DKV' in c and ('DENSO' in c or 'LIBEREC' in c),
        'KRCD':'KRCD' in c and ('YUSEN' in c or 'KRUPKA' in c),
        'PCD':'PCD3' in c and 'GEFCO' in c,
        'DDV':'DDV' in c and ('DE52249' in c or 'TOYOTA' in c),
        'DHL':'DHLFREIGHT' in c or ('DHL' in c and 'TRANSPORTAUFTRAG' in c),
        'GEFCO_24PLUS':'GEFCO' in c and ('24PLUS' in c or 'BRAINE' in c),
        'GEFCO_DOURGES':'GEFCO' in c and 'DOURGES' in c,
    }
    names=[key for key,matched in hits.items() if matched]
    return names[0] if len(names)==1 else 'UNKNOWN'

def index(data):
    pages=data['pages']
    if [p['page'] for p in pages]!=list(range(1,data['page_count']+1)):
        raise ValueError('INCOMPLETE_PAGES')
    return [{'page':p['page'],'template':classify(p['lines']),'lines':len(p['lines']),
             'status':p['status']} for p in pages]

if __name__=='__main__':
    args=argparse.ArgumentParser()
    args.add_argument('ocr_result',type=Path)
    opt=args.parse_args()
    print(json.dumps(index(json.loads(opt.ocr_result.read_text(encoding='utf-8-sig'))),indent=2))

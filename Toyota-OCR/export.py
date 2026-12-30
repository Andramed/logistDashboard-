"""Generează contractul și exemplele fictive. Rulare offline."""
from pathlib import Path
from routing import Plan,plan
from budget import Snapshot
import json
from domain import Extraction, Order, Job, Settings, Start, Update, Confirm, Problem, OpenAIAccess
from pilot import make_review, new_job, HERE
from vehicle_catalog import VehicleCatalog
from dkv_points import DkvReview, SetDkvReference
from compact_review import CompactReview, AcceptGroup

def save(name,value):
    p=HERE/name
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def r(text,source='printed',quality='clear'):
    if text is None:
        return dict(raw=None,value=None,page=None,source='unknown',quality='missing')
    return dict(raw=text,value=text if quality=='clear' else None,page=1,source=source,quality=quality)

def order(i,origin,dest,day,t1,t2):
    def stop(k,site,d,t):
        return dict(kind=k,site=r(site),date=r(d),time_from=r(t),time_to=r(None))
    return dict(template='UNKNOWN',header_codes=[],actions=[],pages=[1],order_ref=r('DEMO-0007'+i),
                route=r('LINE-X'+i),truck=r('DEMO-T0'+i),trailer=r('DEMO-R0'+i),references=[],
                stops=[stop('loading',origin,day,t1),stop('unloading',dest,'2026-12-18',t2)],
                notes=[r('Check the trailer seal.')] if i=='1' else [r('Позвонить перед выездом. Ворота 0?','handwritten','uncertain')])

def fake():
    return Extraction.model_validate(dict(orders=[
        order('1','North Demo Hub','East Demo Site','2026-12-17','23:40','03:15'),
        order('2','West Demo Hub','South Demo Site','2026-12-18','04:10','07:30')],
        unassigned_pages=[],unassigned_notes=[]))

def header_test():
    o=order('1','Test A','Test B','2026-12-17','23:40','03:15')
    o.update(template='DKV_KOITO',order_ref=r(None),route=r('DKV5 09','mixed'),truck=r(None),trailer=r(None),
             header_codes=[dict(label=k,reading=r(v,'handwritten')) for k,v in [('LTM','LTM 9000'),('GEF(1)','0007'),('GEF(2)',None)]],
             actions=[dict(origin='corner',time_to=r(None),note=r('Доставка ETA 00³⁰','handwritten'),kind='delivery',date=r(None),
                     time=dict(r('00³⁰','handwritten'),value='00:30'),time_role='eta',stop_index=None)],
             notes=[])
    return Extraction.model_validate(dict(orders=[o],unassigned_pages=[],unassigned_notes=[]))

def toyota_demo():
    """Scenarii sintetice pentru UI. Nu provin din scanarea reală."""
    cases = [
        ('LTM 112','DKV5 09','Dostavka','dostavka',[('GEF','0071')]),
        ('LTM113','DDV104','Загрузка','zagruzka',[('GEF(1)','T02'),('GEF(2)',None)]),
        ('LTM 014','CAP007','Check','check',[('GEF','0017')]),
        ('LTM115','DKV103','Загрузка + Доставка','unknown',[('GEF(1)','T04'),('GEF(2)','T05')]),
    ]
    orders=[]
    for truck,route,note,kind,gef in cases:
        o=header_test().orders[0].model_dump()
        o.update(template='UNKNOWN',route=r(route,'mixed'),truck=r(truck,'handwritten'),
                 header_codes=[dict(label=k,reading=r(v,'handwritten')) for k,v in [('LTM',truck),*gef]],
                 actions=[dict(origin='corner',time_to=r(None),note=r(note,'handwritten'),kind=kind,date=r(None),
                               time=r(None),time_role='unknown',stop_index=None)],
                 stops=[])
        if kind=='check':
            o['actions'].append(dict(origin='body',note=r('Zagruzka 06:00'),kind='zagruzka',
                                    date=r('2026-12-17'),time=r('06:00'),time_to=r(None),
                                    time_role='appointment',stop_index=None))
        orders.append(o)
    return Extraction(orders=[Order.model_validate(o) for o in orders],
                      unassigned_pages=[],unassigned_notes=[])

def spec():
    defs={}
    for c in (Job,Settings,Start,Update,Confirm,Problem,Snapshot,Plan,OpenAIAccess,VehicleCatalog,DkvReview,SetDkvReference,CompactReview,AcceptGroup):
        schema=c.model_json_schema(ref_template='#/components/schemas/{model}')
        defs.update(schema.pop('$defs',{}));defs[c.__name__]=schema
    paths={}
    def payload(typ):
        if typ=='jpeg':
            return {'image/jpeg':{'schema':{'type':'string','format':'binary'}}}
        if typ=='pdf':
            return {'application/pdf':{'schema':{'type':'string','format':'binary'}}}
        return {'application/json':{'schema':{'$ref':'#/components/schemas/'+typ}}}
    def op(method,path,name,success,body=None):
        d={'operationId':name,'responses':{str(k):{'description':label,'content':payload(typ)} for k,(label,typ) in success.items()}}
        if body:
            d['requestBody']={'required':True,'content':payload(body)}
        if '{id}' in path:
            d['parameters']=[{'name':'id','in':'path','required':True,'schema':{'type':'string'}}]
        if '{page}' in path:
            d['parameters'].append({'name':'page','in':'path','required':True,'schema':{'type':'integer','minimum':1}})
        if '{order_index}' in path:
            d['parameters'].append({'name':'order_index','in':'path','required':True,'schema':{'type':'integer','minimum':0}})
        for status,label in [(400,'Cerere incorectă'),(401,'Neautentificat'),(403,'Acces refuzat'),(404,'Import inexistent'),(409,'Versiune sau stare incompatibilă'),(413,'Document prea mare'),(415,'Tip incompatibil'),(422,'Date de verificat'),(429,'Limită atinsă'),(503,'Serviciu indisponibil')]:
            d['responses'][str(status)]={'description':label,'content':payload('Problem')}
        paths.setdefault('/api/v1/toyota'+path,{})[method]=d
    ok={200:('Import','Job')}
    op('get','/budget','getTokenBudget',{200:('Bugetul local al zilei UTC','Snapshot')})
    op('get','/imports/{id}/plan','getRoutingPlan',{200:('Plan local de recunoaștere','Plan')})
    paths['/api/v1/toyota/imports/{id}/plan']['get']['parameters'].append(
        {'name':'model','in':'query','required':False,'schema':{'type':'string'}})
    op('get','/settings','getSettings',{200:('Setări publice','Settings')})
    op('post','/openai/check','checkOpenAI',{200:('Modelele acceptate din proiect, fără document sau generare','OpenAIAccess')})
    op('post','/imports','uploadPdf',{200:('Import existent','Job'),201:('Import creat','Job')},'pdf')
    paths['/api/v1/toyota/imports']['post']['parameters'] = [
        {'name':'mode','in':'query','required':False,
         'schema':{'type':'string','enum':['demo','local_review','private'],'default':'demo'}}]
    op('get','/imports/{id}','getJob',ok)
    op('get','/imports/{id}/catalog/{order_index}','vehicleCatalog',
       {200:('Potriviri din catalogul local pentru linia orderului în verificare','VehicleCatalog')})
    op('get','/imports/{id}/dkv-points','compareDkvPoints',
       {200:('Compararea punctelor DKV1 și DKV5 cu referințele locale','DkvReview')})
    op('put','/imports/{id}/dkv-points','setDkvReference',
       {200:('Referință aleasă dintr-un order confirmat','DkvReview')},'SetDkvReference')
    op('get','/imports/{id}/source','getPdf',{200:('Original','pdf')})
    op('get','/imports/{id}/preview/{page}','previewPage',{200:('Imagine pregătită local','jpeg')})
    op('post','/imports/{id}/recognize','startRecognition',{202:('Prelucrare','Job')},'Start')
    op('get','/imports/{id}/compact-review','compactReview',
       {200:('Verificarea orderelor înainte de acceptarea în grup','CompactReview')})
    op('put','/imports/{id}/compact-review','acceptGroup',ok,'AcceptGroup')
    op('put','/imports/{id}/draft','saveDraft',ok,'Update')
    op('post','/imports/{id}/confirm','confirmImport',ok,'Confirm')
    return {'openapi':'3.1.0','info':{'title':'Toyota OCR','version':'0.8.0','description':'Demo și OCR Windows rămân locale. Lansarea privată cere X-Toyota-Session. Numai mode=private cu approve_external=true și pagini explicite poate apela OpenAI.'},
            'servers':[{'url':'http://127.0.0.1:8765'}],'paths':paths,'components':{'schemas':defs}}

if __name__=='__main__':
    save('contract/openapi.json',spec())
    save('contract/recognition.schema.json',Extraction.model_json_schema())
    scenarios=toyota_demo()
    save('examples/toyota-actions.json',scenarios.model_dump())
    demo=new_job(job_id='demo-actions')
    demo.status='processing';demo.revision=2
    save('examples/toyota-review.json',make_review(demo,scenarios).model_dump())
    x=fake()
    save('examples/ocr.json',x.model_dump())
    save('examples/plan.json',plan(x).model_dump())
    save('examples/handwriting-test.json',header_test().model_dump())
    j=new_job();j.status='processing';j.revision=2
    save('examples/start.json',Start(revision=1,approve_external=False).model_dump(exclude_none=True))
    make_review(j,x)
    save('examples/review.json',j.model_dump())
    for item in j.draft.orders:
        item.decision='include'
    j.draft.orders[1].notes[0]='Позвонить перед выездом. Numărul porții trebuie confirmat.'
    save('examples/update.json',Update(revision=3,draft=j.draft).model_dump())
    save('examples/confirm.json',Confirm(revision=4,checked_orders=[0,1],accept_warnings=True).model_dump())

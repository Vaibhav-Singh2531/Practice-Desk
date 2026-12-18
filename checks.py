"""Run against a disposable PostgreSQL schema in the configured database."""
import os
import secrets
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / '.deps'))

from fastapi.testclient import TestClient
from psycopg import sql

import db
from extract import extract
from app import app
from worker import process_one


def check(label, condition):
    if not condition:
        raise AssertionError(label)
    print('PASS', label, flush=True)


def post(session, url, **payload):
    result = session.post('/api/'+url, headers={'X-Desk':'1'}, json=payload)
    result.raise_for_status()
    return result.json()


def account(email, practice=''):
    session = TestClient(app)
    post(session,'session',email=email,password=password,practice=practice)
    return session


def upload(session, client, pattern, rename=None):
    file = next(db.ROOT.glob(pattern))
    response = session.post(f'/api/clients/{client}/upload',headers={'X-Desk':'1'},
                            files={'files':(rename or file.name,file.read_bytes())})
    assert response.status_code == 202
    return response.json()[0]


def ask(session, client, question, **kwargs):
    return post(session,f'clients/{client}/ask',question=question,**kwargs)


def run():
    first = account('admin@one.example','One')
    second = account('admin@two.example','Two')
    a,b,c = [post(first,'clients',name=name)['id'] for name in ('Juniper','Meridian','Cedar')]
    other = post(second,'clients',name='Other')['id']
    post(first,f'clients/{a}/members',email='employee@one.example',password=password,role='accountant')
    employee = account('employee@one.example')
    steel = upload(first,a,'01*/01*')
    check('Asynchronous upload',steel['state']=='Queued')
    process_one()
    file = f"/api/clients/{a}/documents/{steel['id']}"
    result = employee.get(file).json()['result']
    check('Steel invoice',len(result['items'])==30 and result['fields']['total']['value']=='112,406.80')
    check('Duplicate bytes',upload(first,a,'01*/01*','different.pdf')['id']==steel['id'])
    check('Source page opens',employee.get(file+'/pages/1').content.startswith(b'\x89PNG'))
    question = 'Who supplied our steel?'
    check('Supplier','Northforge' in ask(employee,a,question)['answer'])
    check('Cache hit',ask(employee,a,question)['cached'])
    check('Unanswered',not ask(employee,a,'Who supplied our diamonds?')['citations'])
    timber = upload(first,a,'01*/02*',next(db.ROOT.glob('01*/01*')).name)
    check('Same filename, different bytes',timber['id']!=steel['id'])
    check('Same client search during upload','Northforge' in ask(employee,a,question)['answer'])
    process_one()
    extraction = first.get(f"/api/clients/{a}/documents/{timber['id']}").json()['result']
    check('Timber reconciliation',len(extraction['items'])==24 and '75.00' in extraction['warnings'][0]['message'])
    check('Invalidation',not ask(employee,a,question)['cached'])
    total = ask(first,a,'What is the printed timber invoice total?')
    check('Total and reconciliation evidence','273,877.48' in total['answer'] and '75.00' in total['answer']
          and total['citations'][0]['page']==2)
    upload(first,b,'02*/01*')
    process_one()
    registration = upload(first,b,'02*/03*')
    process_one()
    link = f"/api/clients/{b}/documents/{registration['id']}/pages/1"
    check('Both denials',employee.get(link).status_code==second.get(link).status_code==403)
    check('Wrong workspace document',employee.get(link.replace(f'clients/{b}',f'clients/{a}')).status_code==404)
    answer = ask(first,b,'Who supplied our steel, who manufactured it and what GSTIN belongs to the manufacturer?')
    check('Manufacturer evidence',all(term in answer['answer'] for term in
        ['Arcbeam','Rivetlane','05DEMOX0105A1ZX']) and len({r['id'] for r in answer['citations']})==2)
    upload(first,c,'03*/01*')
    process_one()
    agreement = upload(first,c,'03*/02*')
    process_one()
    answer = ask(first,c,'What is the claim deadline for a delayed temperature-controlled shipment?')
    check('Specific deadline','14 calendar days' in answer['answer'] and answer['citations'][0]['page']==13
          and '01. An incident' in answer['answer'])
    check('Single file filter',all(r['id']==agreement['id'] for r in
        ask(first,c,'What is the claim deadline for a delayed temperature-controlled shipment?',
            document=agreement['id'])['citations']))
    bad = upload(second,other,'04*/corrupt*')
    process_one()
    check('Corrupt PDF isolated',second.get(f"/api/clients/{other}/documents/{bad['id']}").json()['state']=='Failed')
    job = upload(second,other,'04*/01*')
    started = Event()
    release = Event()

    def slow_extract(*args):
        started.set()
        if not release.wait(30):
            raise TimeoutError()
        return extract(*args)

    with patch('worker.extract',slow_extract), ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(process_one, fail_index=True)
        try:
            assert started.wait(10)
            check('Cross-firm search during OCR', 'Northforge' in ask(employee,a,question)['answer'])
            check('No partial evidence', not ask(second,other,'Who supplied cable trays?')['citations'])
        finally:
            release.set()
        pending.result()
    location = f"clients/{other}/documents/{job['id']}"
    check('Rolled back index',second.get('/api/'+location).json()['state']=='Failed'
          and not ask(second,other,'Who supplied cable trays?')['citations'])
    post(second,location+'/retry')
    process_one()
    check('Retry recovered','Northbay' in ask(second,other,'Who supplied cable trays?')['answer'])
    image = upload(second,other,'04*/03*png')
    process_one()
    scan = second.get(f"/api/clients/{other}/documents/{image['id']}").json()['result']
    check('Handwritten note', 'recheck freight' in scan['pages'][0]['text'].lower()
          and '10.00' in scan['warnings'][0]['message'])
    upload(first,b,'02*/04*')
    process_one()
    docs = first.get(f'/api/clients/{b}').json()['documents']
    register = first.get(f"/api/clients/{b}/documents/{docs[0]['id']}").json()['result']
    check('Register tax lines',len(register['register'])==173)
    check('Register columns',register['register'][125]['cells']['Section']=='CREDIT'
          and register['register'][150]['cells']['Section']=='AMEND')
    credit = upload(first,b,'02*/02*')
    process_one()
    note = first.get(f"/api/clients/{b}/documents/{credit['id']}").json()['result']
    check('Credit note reference',note['fields']['original_invoice']['value']=='RM-071')
    rotated = upload(second,other,'04*/*jpg')
    process_one()
    image = second.get(f"/api/clients/{other}/documents/{rotated['id']}").json()['result']
    check('Rotated JPEG',image['pages'][0]['rotation'] in (90,270)
          and image['fields'].get('gstin',{}).get('value') in (None,'05DEMOX0205T1ZX'))
    mixed = upload(first,c,'03*/03*')
    process_one()
    packet = first.get(f"/api/clients/{c}/documents/{mixed['id']}").json()['result']
    check('Mixed handwriting',packet['pages'][0]['method']=='text'
          and 'Hold 2 for check' in packet['pages'][1]['text'] and packet['warnings'])
    post(first,f'clients/{b}/members',email='employee@one.example',role='accountant')
    check('Additional assignment',employee.get(link).status_code==200)
    check('Workspace history',employee.get(f'/api/clients/{a}').json()['messages']
          and not second.get(f'/api/clients/{a}').is_success)


if __name__ == '__main__':
    password = secrets.token_urlsafe(18)
    schema = 'desk_check_'+secrets.token_hex(8)
    with db.connect() as connection:
        connection.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    try:
        os.environ['PGOPTIONS'] = '-c search_path='+schema
        with patch.dict(os.environ, VERCEL='1', DATABASE_URL='', POSTGRES_URL=''):
            missing = TestClient(app).get('/api/me')
            check('Missing hosted database',missing.status_code==503 and 'DATABASE_URL' in missing.json()['detail'])
        # Exercise a fresh ASGI deployment without the local run.py launcher.
        with TestClient(app) as client:
            check('First request creates tables',client.get('/api/me').status_code==401)
            check('Database readiness',client.get('/healthz').json()=={'status':'ok'})
        run()
    finally:
        with db.connect() as connection:
            connection.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))

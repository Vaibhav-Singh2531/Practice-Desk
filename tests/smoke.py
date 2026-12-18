"""Self-contained API smoke test for a disposable stack. No external fixtures."""
import io
import secrets
import time

import httpx
import pymupdf
from PIL import Image, ImageDraw

token = secrets.token_hex(10)
account = dict(email=f'test-{token}@example.org', password=secrets.token_urlsafe(18))
with pymupdf.open() as pdf:
    page = pdf.new_page()
    page.insert_text((60,70), """Invoice VX-123
Vendor: Bay Street Trading
Date: 12 Jan 2026
Currency: INR
Description   Qty   Unit price   Amount
Green notebooks   2   12.00   24.00
Total: INR 24.00""")
    invoice = pdf.tobytes()

scan = Image.new('RGB', (1100,650), 'white')
ImageDraw.Draw(scan).multiline_text((65,80), 'DELIVERY RECORD\n\nShipment received\n\nSigned receipt',
                                   fill='black',font_size=52)
image = io.BytesIO()
scan.save(image,format='PNG')


def verify(client):
    def post(path, **payload):
        response = client.post(path, json=payload)
        response.raise_for_status()
        return response.json()

    assert client.get('/healthz').json()['status']=='ok'
    post('/api/session', practice='Disposable test', **account)
    workspace = post('/api/clients',name='Test books')['id']
    path = f'/api/clients/{workspace}'
    files = [('files',('invoice.pdf',invoice)),('files',('receipt.png',image.getvalue()))]
    uploaded = client.post(path+'/upload', files=files)
    assert uploaded.status_code == 202
    doc, scan_doc = uploaded.json()
    assert client.post(path+'/upload',files=files).json()[0]['duplicate']
    for _ in range(60):
        jobs = client.get(path).json()['documents']
        assert len(jobs)==2 and not any(j['state']=='Failed' for j in jobs), jobs
        if all(j['state']=='Ready' for j in jobs):
            break
        time.sleep(1)
    else:
        raise AssertionError('Worker did not finish both jobs')
    result = client.get(f"{path}/documents/{doc['id']}").json()['result']
    assert result['items'][0]['amount']=='24.00'
    assert result['fields']['total']['value']=='24.00'
    receipt = client.get(f"{path}/documents/{scan_doc['id']}").json()['result']
    assert 'receipt' in receipt['pages'][0]['text'].lower()
    response = post(path+'/ask',question='Who supplied notebooks?')
    assert 'Bay Street Trading' in response['answer']
    ref = response['citations'][0]
    url = f"{path}/documents/{ref['id']}/pages/{ref['page']}"
    assert client.get(url).content.startswith(b'\x89PNG')
    post('/api/logout')
    assert client.get(url).status_code==401
    print('PASS database, session, batch upload, worker, OCR, rows, search, citation and logout')


if __name__ == '__main__':
    with httpx.Client(base_url='http://127.0.0.1:8000', headers={'X-Desk':'1'},timeout=20) as client:
        verify(client)

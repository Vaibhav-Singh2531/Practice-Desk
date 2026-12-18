"""Seed private local credentials and synthetic examples once."""
import json
import secrets
from db import LOCAL, ROOT, connect, enqueue, new_user


def seed():
    LOCAL.mkdir(exist_ok=True)
    path = LOCAL/'demo.json'
    if path.exists():
        print('Demo already configured. See .local/demo.json')
        return
    password = secrets.token_urlsafe(16)
    accounts = {}
    with connect() as db:
        for practice, slug, folders in [('Harbour Accounting','harbour',['01','02','03']),
                                        ('Aspen Partners','aspen',['04'])]:
            firm = db.execute('INSERT INTO firms(name) VALUES(%s) RETURNING id',(practice,)).fetchone()['id']
            for role in ['admin','accountant','client']:
                email = f'{role}@{slug}.example'
                accounts[email] = new_user(db,firm,email,password,role)
            for i, folder in enumerate(folders):
                directory = next(ROOT.glob(folder+'_*'))
                name = directory.name[3:].replace('_',' ')
                client = db.execute('INSERT INTO clients(firm,name) VALUES(%s,%s) RETURNING id',
                                    (firm,name)).fetchone()['id']
                if i == 0:
                    for role in ['accountant','client']:
                        db.execute('INSERT INTO assignments VALUES(%s,%s)',(accounts[f'{role}@{slug}.example'],client))
                for file in sorted(directory.glob('*.pdf')):
                    enqueue(db,client,file.name,'application/pdf',file.read_bytes())
        path.write_text(json.dumps(dict(accounts=list(accounts),password=password),indent=2))
    print('Created two practices. Logins saved to .local/demo.json')

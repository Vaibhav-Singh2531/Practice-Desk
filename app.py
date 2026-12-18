import io
import logging
import os
import secrets
from threading import Lock

import pymupdf
import psycopg
from fastapi import FastAPI, Request, Response, HTTPException, Depends, UploadFile
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from db import MissingDatabaseURL, connect, create_tables, digest, enqueue, new_user, password_hash, ROOT
from extract import render, open_image
from search import retrieve, VERSION

app = FastAPI(title='Practice Desk')
app.mount('/static', StaticFiles(directory=ROOT/'static'), name='static')
render_lock = Lock()
search_lock = Lock()


@app.get('/')
def home():
    return FileResponse(ROOT/'static/index.html')


@app.exception_handler(MissingDatabaseURL)
@app.exception_handler(psycopg.Error)
async def database_error(request: Request, exc: Exception):
    # Never log connection strings, SQL parameters or database error text.
    logging.error('Database failure: %s SQLSTATE=%s', type(exc).__name__, getattr(exc, 'sqlstate', None))
    if isinstance(exc, MissingDatabaseURL):
        detail = 'Database is not configured. Set DATABASE_URL and redeploy.'
    elif isinstance(exc, psycopg.errors.InsufficientPrivilege):
        detail = 'Database permissions are insufficient. Check schema and table access.'
    elif isinstance(exc, psycopg.OperationalError):
        detail = 'Database connection failed. Check the connection settings and database availability.'
    else:
        detail = 'Database request failed. Check the database configuration and server logs.'
    return JSONResponse(status_code=503, content={'detail':detail})


@app.middleware('http')
async def protect(request: Request, call_next):
    if request.method == 'POST' and request.headers.get('x-desk') != '1':
        return Response(status_code=403)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'SAMEORIGIN'
    return response


schema_ready = False


def database():
    global schema_ready
    with connect() as db:
        # ASGI hosts can import app.py directly, bypassing the run.py launcher.
        if not schema_ready:
            with db.transaction():
                missing = db.execute("""
                    SELECT 1 FROM unnest(ARRAY['firms','users','sessions','clients','assignments',
                                                'documents','passages','messages']) AS tables(name)
                    WHERE to_regclass(name) IS NULL LIMIT 1
                """).fetchone()
                if missing:
                    create_tables(db)
            schema_ready = True
        yield db


DB = Depends(database, scope='function')


@app.get('/healthz')
def health(db=DB):
    db.execute('SELECT 1 FROM clients LIMIT 1')
    return {'status':'ok'}


def member(request: Request, db=DB):
    token = digest(request.cookies.get('desk','').encode())
    user = db.execute("""SELECT u.id,u.email,u.role,u.firm,f.name AS practice
                       FROM users u JOIN sessions s ON s.member=u.id JOIN firms f ON f.id=u.firm
                       WHERE s.token=%s AND s.expires>now()""",(token,)).fetchone()
    if not user:
        raise HTTPException(401,'Please sign in.')
    return user


USER = Depends(member)


def admin(user=USER):
    if user['role'] != 'admin':
        raise HTTPException(403,'Administrator access required.')
    return user


def access(client:int, user=USER, db=DB):
    row = db.execute("""SELECT id,name,revision FROM clients WHERE id=%s AND firm=%s
                     AND (%s='admin' OR EXISTS (SELECT 1 FROM assignments WHERE client=%s AND member=%s))""",
                     (client,user['firm'],user['role'],client,user['id'])).fetchone()
    if not row:
        raise HTTPException(403,'Workspace access denied.')
    return row


CLIENT = Depends(access)


class Login(BaseModel):
    email: str = Field(pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$', max_length=200)
    password: str = Field(min_length=8,max_length=200)
    practice: str = Field(default='',max_length=100)


class Name(BaseModel):
    name: str = Field(min_length=1,max_length=100,pattern=r'\S')


class Person(BaseModel):
    email: str = Field(pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$', max_length=200)
    password: str = Field(default='', max_length=200)
    role: str = Field(pattern='^(client|accountant)$')


class Question(BaseModel):
    question: str = Field(min_length=1,max_length=500,pattern=r'\S')
    document: int | None = None


@app.post('/api/session')
def start(body:Login,response:Response,db=DB):
    if body.practice.strip():
        firm = db.execute('INSERT INTO firms(name) VALUES(%s) RETURNING id',
                          (body.practice.strip(),)).fetchone()['id']
        try:
            uid = new_user(db,firm,body.email,body.password,'admin')
        except UniqueViolation:
            raise HTTPException(409,'Email already registered.')
    else:
        record = db.execute('SELECT * FROM users WHERE email=%s',(body.email.lower(),)).fetchone()
        if not record or not secrets.compare_digest(record['password'],
                password_hash(body.password,record['password'].split('.')[0])):
            raise HTTPException(401,'Check your email and password.')
        uid = record['id']
    token = secrets.token_urlsafe(32)
    db.execute('INSERT INTO sessions(token,member) VALUES(%s,%s)',(digest(token.encode()),uid))
    response.set_cookie('desk',token,httponly=True,samesite='lax',secure=os.getenv('SECURE_COOKIE')=='1')
    return {'id':uid}


@app.post('/api/logout')
def logout(request:Request,response:Response,db=DB):
    db.execute('DELETE FROM sessions WHERE token=%s',(digest(request.cookies.get('desk','').encode()),))
    response.delete_cookie('desk')
    return {'ok':True}


@app.get('/api/me')
def profile(user=USER,db=DB):
    clients = db.execute("""SELECT id,name FROM clients WHERE firm=%s AND
        (%s='admin' OR id IN (SELECT client FROM assignments WHERE member=%s)) ORDER BY id""",
        (user['firm'],user['role'],user['id'])).fetchall()
    return dict(user,clients=clients)


@app.post('/api/clients')
def create(body:Name,user=Depends(admin),db=DB):
    try:
        return db.execute('INSERT INTO clients(name,firm) VALUES(%s,%s) RETURNING id',
                          (body.name.strip(),user['firm'])).fetchone()
    except UniqueViolation:
        raise HTTPException(409,'Client name is already in use.')


BASE = '/api/clients/{client}'


@app.post(BASE+'/members')
def assign(body:Person, workspace=CLIENT,user=Depends(admin),db=DB):
    existing = db.execute('SELECT id,firm,role FROM users WHERE email=%s FOR UPDATE',
                          (body.email.lower(),)).fetchone()
    if existing:
        if existing['firm'] != user['firm'] or existing['role']!='accountant' or body.role!='accountant':
            raise HTTPException(409,'This account cannot be assigned.')
        uid = existing['id']
    else:
        if len(body.password) < 8:
            raise HTTPException(422,'New accounts need a password with at least 8 characters.')
        try:
            uid = new_user(db,user['firm'],body.email,body.password,body.role)
        except UniqueViolation:
            raise HTTPException(409,'Account already exists.')
    db.execute('INSERT INTO assignments VALUES(%s,%s) ON CONFLICT DO NOTHING',(uid,workspace['id']))
    return {'id':uid}


@app.get(BASE)
def workspace_info(workspace=CLIENT,user=USER,db=DB):
    docs = db.execute("""SELECT id,name,pages,state,stage,attempts,error,created,warnings,
                    result->>'kind' AS kind FROM documents WHERE client=%s ORDER BY id DESC""",
                    (workspace['id'],)).fetchall()
    messages = db.execute("""SELECT question,response FROM messages WHERE client=%s AND member=%s
                            ORDER BY id DESC LIMIT 25""",(workspace['id'],user['id'])).fetchall()
    return dict(workspace,documents=docs,messages=messages[::-1])


@app.post(BASE+'/upload',status_code=202)
def upload(files:list[UploadFile], workspace=CLIENT,db=DB):
    if len(files)>50:
        raise HTTPException(413,'Select up to 50 files at a time.')
    results = []
    for file in files:
        name = (file.filename or '')[:250]
        data = file.file.read(20*1024*1024+1)
        try:
            if not data or len(data)>20*1024*1024:
                raise ValueError('Provide a non-empty file up to 20 MB.')
            if data.startswith(b'%PDF-'):
                mime = 'application/pdf'
            elif data.startswith(b'\x89PNG\r\n\x1a\n'):
                mime = 'image/png'
            elif data.startswith(b'\xff\xd8\xff'):
                mime = 'image/jpeg'
            else:
                raise ValueError('Unsupported format. Choose PDF, PNG or JPEG.')
            results.append(dict(name=name,**enqueue(db,workspace['id'],name,mime,data)))
        except ValueError as exc:
            results.append(dict(name=name,error=str(exc)))
    return results


DOC = BASE+'/documents/{doc}'


@app.post(DOC+'/retry')
def retry(doc:int,workspace=CLIENT,db=DB):
    row = db.execute("""UPDATE documents SET state='Queued',stage='extraction',modified=now(),error=NULL
                    WHERE client=%s AND id=%s AND state='Failed' AND attempts<3 RETURNING id""",
                    (workspace['id'],doc)).fetchone()
    if not row:
        raise HTTPException(409,'Job unavailable or retry limit reached.')
    return row


def document(db,workspace,doc,columns):
    record = db.execute(f'SELECT {columns} FROM documents WHERE id=%s AND client=%s',
                        (doc,workspace['id'])).fetchone()
    if not record:
        raise HTTPException(404,'Document unavailable.')
    return record


@app.get(DOC)
def details(doc:int,workspace=CLIENT,db=DB):
    return document(db,workspace,doc,'id,name,state,result')


@app.get(DOC+'/original')
def original(doc:int,workspace=CLIENT,db=DB):
    row = document(db,workspace,doc,'original,mime')
    return Response(bytes(row['original']),media_type=row['mime'])


@app.get(DOC+'/pages/{page}')
def preview(doc:int,page:int,workspace=CLIENT,db=DB):
    row = document(db,workspace,doc,'original,mime,pages')
    if not row['pages'] or not 1<=page<=row['pages']:
        raise HTTPException(404,'Page unavailable.')
    data = bytes(row['original'])
    with render_lock:
        if row['mime']=='application/pdf':
            with pymupdf.open(stream=data,filetype='pdf') as pdf:
                image = render(pdf[page-1],1600)
        else:
            image = open_image(data)
            image.thumbnail((1800,2400))
        buf = io.BytesIO()
        image.save(buf,format='PNG')
    return Response(buf.getvalue(),media_type='image/png')


@app.post(BASE+'/ask')
def ask(body:Question,workspace=CLIENT,user=USER,db=DB):
    if body.document is not None:
        if document(db,workspace,body.document,'state')['state']!='Ready':
            raise HTTPException(409,'Wait for the document to become ready.')
    with search_lock:
        before = retrieve.cache_info().hits
        result = retrieve(user['firm'],workspace['id'],workspace['revision'],body.document,
                          ' '.join(body.question.lower().split()),VERSION)
        response = dict(result, cached=retrieve.cache_info().hits>before)
    db.execute('INSERT INTO messages(member,client,question,response) VALUES(%s,%s,%s,%s)',
               (user['id'],workspace['id'],body.question,Jsonb(response)))
    return response

import time
import logging

from psycopg import OperationalError
from psycopg.types.json import Jsonb
from db import connect, initialize
from extract import extract
from search import passages


def process_one(fail_index=False):
    with connect() as db:
        db.execute("""UPDATE documents SET state='Failed',error='Worker lease expired'
                      WHERE state='Processing' AND modified < now()-interval '20 minutes'
                      AND attempts>=3""")
        job = db.execute("""UPDATE documents SET state='Processing',modified=now(),
                            stage='extraction',attempts=attempts+1,error=NULL WHERE id=(
            SELECT id FROM documents WHERE attempts<3 AND (state='Queued' OR
            (state='Processing' AND modified < now()-interval '20 minutes'))
            ORDER BY modified FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING id,original,mime,attempts,client""").fetchone()
    if not job:
        return False
    doc = job['id']
    key = (doc, job['attempts'])
    stage = 'extraction'
    try:
        result = extract(doc, bytes(job['original']), job['mime'])
        stage = 'indexing'
        with connect() as db:
            changed = db.execute("""UPDATE documents SET stage='indexing',modified=now()
                                 WHERE id=%s AND attempts=%s AND state='Processing'""",key)
            if not changed.rowcount:
                return True
        with connect() as db:
            if not db.execute("""SELECT id FROM documents WHERE id=%s AND attempts=%s
                               AND state='Processing' FOR UPDATE""",key).fetchone():
                return True
            db.execute('DELETE FROM passages WHERE doc=%s',(doc,))
            db.cursor().executemany('INSERT INTO passages VALUES(%s,%s,%s,%s,%s)',
                                    [(doc,*row) for row in passages(result)])
            if fail_index:
                raise RuntimeError('Simulated transient failure')
            db.execute("""UPDATE documents SET state='Ready',stage='complete',result=%s,
                          pages=%s,warnings=%s,modified=now() WHERE id=%s""",
                       (Jsonb(result),len(result['pages']),len(result['warnings']),doc))
            db.execute('UPDATE clients SET revision=revision+1 WHERE id=%s',(job['client'],))
    except Exception as exc:
        logging.warning('Job %s failed in %s (%s)',doc,stage,type(exc).__name__)
        message = str(exc) if type(exc) is ValueError and len(str(exc)) < 85 else 'Processing error. Verify input or retry.'
        with connect() as db:
            db.execute("""UPDATE documents SET state='Failed',error=%s,modified=now()
                          WHERE id=%s AND attempts=%s AND state='Processing'""",(message,*key))
    return True


def run():
    initialized = False
    waiting = False
    while True:
        try:
            if not initialized:
                initialize()
                initialized = True
                print('Practice Desk worker started.', flush=True)
            processed = process_one()
        except OperationalError:
            if not waiting:
                logging.warning(
                    'PostgreSQL unavailable. Retrying every 5 seconds. '
                    'For local setup, start local-db.ps1. Otherwise check DATABASE_URL.'
                )
                waiting = True
            time.sleep(5)
            continue
        except Exception as exc:
            if not initialized:
                raise
            logging.error('Queue processing error (%s). Retrying in 5 seconds.', type(exc).__name__)
            time.sleep(5)
            continue
        if waiting:
            print('PostgreSQL reconnected. Queue processing resumed.', flush=True)
            waiting = False
        if not processed:
            time.sleep(1)

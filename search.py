"""Extractive search. Only indexed, authorized passages can supply an answer."""
import re
from functools import lru_cache

from db import connect

STOP = set('a the to for our us what who how why which are do did from can have we it about were was is in of with my and or by does that there on this please show me list me any has be belongs listed give all state'.split())
ALIASES = {
    'supplied':'supplier', 'seller':'supplier','vendor':'supplier','supplies':'supplier',
    'manufactured':'manufacturer','shoes':'footwear','shoe':'footwear','stock':'goods',
    'claims':'remedy','claim':'remedy','delay':'delayed','delays':'delayed',
    'shipments':'shipment','days':'day','due':'deadline','cold':'temperature',
}
VERSION = 'extractive-2'
SCANNED_ID = re.compile(r'\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]{3}')
NO_ANSWER = 'Not found in the indexed documents.'


def tokens(text):
    return {ALIASES.get(t,t) for t in re.findall('[a-z0-9]+',text.lower()) if t not in STOP}


def passages(result):
    for page in result['pages']:
        section = ''
        paragraph = ''
        for line in page['text'].splitlines() + ['']:
            line = ' '.join(line.split())
            heading = re.match(r'^\d{1,2}\.\d*\s+[A-Z]',line) and not paragraph
            if paragraph and (not line or heading or len(paragraph)>600):
                yield page['number'], section, paragraph, list(tokens(paragraph+' '+section))
                paragraph = ''
            if heading:
                section = line
            elif line:
                paragraph = (paragraph+' '+line).strip()
                if (line.endswith(('.','!','?')) or result['kind'] != 'Document'
                        or re.match(r'^\d+\s',line)):
                    yield page['number'], section, paragraph, list(tokens(paragraph+' '+section))
                    paragraph = ''


def cite(row, page, text, context=''):
    return dict(id=row['id'], name=row['name'], page=page, passage=text, context=context)


def invoice_answer(query, docs):
    key = 'total' if 'total' in query else 'invoice_number' if 'number' in query else 'date'
    wanted = query - set('total grand invoice number date printed amount payable invoice bill credited credit note'.split())
    answers, refs = [], []
    for doc in docs:
        if doc['kind'] != ('Credit note' if 'credit' in query else 'Invoice'):
            continue
        fields = doc['fields']
        if key not in fields:
            continue
        label = fields.get('invoice_number',{}).get('value',doc['name'])
        context = label+' '+fields.get('vendor',{}).get('value','')
        products = ' '.join(item['description'] for item in doc['items'])
        if not wanted.issubset(tokens(context+' '+products)):
            continue
        field = fields[key]
        unit = fields.get('currency',{}).get('value','') if key=='total' else ''
        answers.append(f"{label} · {key.replace('_',' ')} · {unit} {field['value']}".replace('  ',' '))
        refs.append(cite(doc,field['page'],field['anchor'],context))
        for warning in doc['warnings']:
            if key=='total' and warning['message'].startswith('Printed total differs'):
                answers.append(warning['message'])
    return '\n'.join(answers), refs


def parties(query, docs):
    wanted = query - set('supplier manufacturer gstin buyer registrant name supplied number invoice bill registration goods safety tax tell their separate separately cite'.split())
    answers, citations = [], []
    for doc in docs:
        if doc['kind'] != 'Invoice':
            continue
        fields = doc['fields']
        vendor = fields.get('vendor')
        if not vendor:
            continue
        items = doc['items']
        matches = [i for i in items if tokens(i['description']) & wanted]
        if wanted and not matches and not (tokens(vendor['value']) & wanted):
            continue
        parts = []
        for key, label in [('vendor','Supplier'),('manufacturer','Manufacturer'),('buyer','Buyer')]:
            if key != 'vendor' and key not in query:
                continue
            field = fields.get(key)
            if field:
                parts.append(f"{label} · {field['value']}")
                citations.append(cite(doc,field['page'],field['anchor'],label))
            else:
                parts.append(f'{label} not established')
        if matches:
            item = matches[0]
            citations.append(cite(doc,item['page'],item['anchor'],'Invoice line'))
        if 'gstin' in query:
            party = doc
            if 'manufacturer' in query:
                manufacturer = fields.get('manufacturer',{}).get('value','')
                party = next((r for r in docs if r['kind']=='Registration' and manufacturer
                              and r['fields'].get('registrant',{}).get('value','').casefold()
                              == manufacturer.casefold()),None)
            registration = party['fields'].get('gstin') if party else None
            if registration and (not party['scanned'] or SCANNED_ID.fullmatch(registration['value'])):
                label = 'Manufacturer' if 'manufacturer' in query else 'Supplier'
                parts.append(f"{label} GSTIN · {registration['value']}")
                if party['scanned']:
                    parts[-1] += ' (verify scan)'
                entity = party['fields'].get('registrant',{}).get('anchor','')
                citations.append(cite(party,registration['page'],registration['anchor'],entity or label))
            else:
                parts.append('GSTIN not established. Check the source document.')
        answers.append('\n'.join(parts))
    return '\n\n'.join(answers), citations


@lru_cache(maxsize=128)
def retrieve(firm, client, revision, selected, question, version):
    query = tokens(question)
    scope = " FROM documents d JOIN clients c ON c.id=d.client WHERE c.firm=%s AND c.id=%s AND d.state='Ready'"
    args = (firm, client)
    if selected:
        scope += ' AND d.id=%s'
        args += (selected,)
    with connect() as db:
        party_query = bool(query & {'supplier','manufacturer','buyer'})
        invoice_query = 'total' in query or ('invoice' in query and query & {'date','number'})
        if party_query or invoice_query:
            docs = db.execute("""SELECT d.id,d.name,result->>'kind' AS kind,
                result->'fields' AS fields,result->'items' AS items,
                result->'warnings' AS warnings,
                result->'pages'->0->>'method' <> 'text' AS scanned""" + scope+' ORDER BY d.id', args).fetchall()
            answer, refs = invoice_answer(query,docs) if invoice_query else parties(query, docs)
            return dict(answer=answer or NO_ANSWER, citations=refs)
        sql = """SELECT d.id,d.name,p.page,p.body,p.section,p.terms FROM passages p
                 JOIN documents d ON d.id=p.doc """ + scope.split('FROM documents d')[1]
        rows = db.execute(sql+' AND p.terms && %s::text[] ORDER BY d.id,p.page',args+(list(query),)).fetchall()
    scored = []
    for row in rows:
        overlap = query.intersection(row['terms'])
        text = row['body']
        score = len(overlap)
        if not score or score < len(query)*.38:
            continue
        if 'deadline' in query:
            duration = re.search(r'\b\d+[- ](?:calendar[- ]|business[- ])?(?:day|hour|week)s?\b',text,re.I)
            if duration:
                score += 4
            elif re.search(r'does not .{0,25}state|defined in the service agreement',text,re.I):
                score += 2
            else:
                continue
        if 'gstin' in query and ('gstin' not in overlap or not re.search(r'\b'+SCANNED_ID.pattern+r'\b',text)):
            continue
        if re.search('override|supersede|amended',text,re.I):
            score += 1
        scored.append((score,row))
    scored.sort(key=lambda pair: -pair[0])
    refs = []
    for score,row in scored:
        if len(refs) >= 4 or any(r['passage']==row['body'] for r in refs):
            continue
        if refs and score < scored[0][0]-2 and 'deadline' not in query:
            break
        refs.append(cite(row,row['page'],row['body'],row['section']))
    if not refs:
        return dict(answer=NO_ANSWER,citations=[])
    answer = refs[0]['passage']
    for ref in refs[1:]:
        if re.search(r'does not .{0,25}state|supersede|amended|override',ref['passage'],re.I):
            answer += '\n\n'+ref['passage']
        elif 'deadline' in query and re.search(r'\b\d+[- ](?:calendar[- ]|business[- ])?(?:day|hour|week)s?\b',ref['passage'],re.I):
            answer += '\n\nCompare the scope of this additional timing rule before applying it.\n'+ref['passage']
    return dict(answer=answer,citations=refs)

"""Read-only, paginated Gmail Trash membership. Cache missing headers only."""
import contextlib,datetime,re,sqlite3
from email.utils import getaddresses
from email.header import decode_header,make_header

def listing(api):
    ids=set();pages=set();token=None
    while True:
        p=dict(labelIds='TRASH',includeSpamTrash='true',maxResults=500,
               fields='nextPageToken,messages(id),resultSizeEstimate')
        if token:p['pageToken']=token
        page=api('messages',p)
        if not isinstance(page,dict) or not ('messages' in page or page.get('resultSizeEstimate')==0):
            raise RuntimeError('Invalid Trash response. Repeat --discover.')
        for row in page.get('messages',[]):
            mid=row.get('id','')
            if not re.fullmatch('[a-fA-F0-9]{1,40}',mid):raise RuntimeError('Unexpected Gmail ID')
            ids.add(mid)
        token=page.get('nextPageToken')
        if not token:break
        if token in pages:raise RuntimeError('Repeated page token. Repeat --discover.')
        pages.add(token)
        if len(pages)%20==0:print(f'{len(ids):,} Trash messages listed…')
    print(f'{len(ids):,} distinct messages in Gmail Trash')
    return ids

def header(api,mid):
    x=api('messages/'+mid,dict(format='metadata',metadataHeaders=['Subject','From'],
        fields='id,labelIds,internalDate,payload(headers)'))
    if not x or 'TRASH' not in x.get('labelIds',[]):return None
    if x.get('id')!=mid:raise RuntimeError('Header ID mismatch')
    h={v['name'].casefold():v['value'] for v in x.get('payload',{}).get('headers',[])}
    try:addr=getaddresses([h.get('from','')])
    except ValueError:addr=[]
    sender=addr[0][1].casefold() if len(addr)==1 else ''
    sub=h.get('subject','').strip()
    try:sub=str(make_header(decode_header(sub)))
    except (LookupError,UnicodeError,ValueError):pass
    date=datetime.datetime.fromtimestamp(int(x.get('internalDate',0))/1000,datetime.timezone.utc).date().isoformat()
    return (mid,date,sender,sub)

def sync(base,account,api,corpus,panel):
    print('Listing current Gmail Trash, including manual moves…')
    ids=listing(api)
    known={m for m,dt,a,s,l in corpus(base) if s.strip()}
    with contextlib.closing(sqlite3.connect(base/'trash-headers82.sqlite')) as db:
        db.execute('create table if not exists headers(account,mid,dt,sender,subject,primary key(account,mid))')
        extra={m:(m,d,a,s,['TRASH']) for m,d,a,s in db.execute(
            'select mid,dt,sender,subject from headers where account=?',(account,)) if m not in known}
        start=ids.copy();fetched=0
        for attempt in range(4):
            missing=sorted(ids-known-extra.keys())
            print(f'{len(missing):,} uncached headers needed')
            if missing:
                with panel(len(missing)) as progress:
                    for mid in missing:
                        v=header(api,mid)
                        if v is not None:
                            with db:db.execute('insert or replace into headers values(?,?,?,?,?)',(account,*v))
                            extra[mid]=(*v,['TRASH']);fetched+=1
                        progress.done+=1
                        if not progress.tty and progress.done%100==0:print(progress.done,'/',len(missing))
            print('Rechecking Trash membership…')
            latest=listing(api)
            if latest==ids and not latest-known-extra.keys():
                extra={m:r for m,r in extra.items() if m in latest and r[3].strip()}
                stamp=datetime.datetime.now().astimezone().isoformat(timespec='seconds')
                print('Verified two matching listings ·',len(latest-start),'added ·',len(start-latest),'removed')
                return dict(ids=latest,extra=extra,stamp=stamp,fetched=fetched,usable=len(latest&known)+len(extra))
            ids=latest
        raise RuntimeError('Trash kept changing or some headers were unavailable. Repeat --discover. No stale report was substituted.')

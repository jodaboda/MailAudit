"""Check deposit status in memory. Never store or log message bodies."""
import base64, binascii, html, re
from html.parser import HTMLParser
from email.message import Message

def mobile(s):
    return bool(re.search(r'\bmobile[ -]+(?:(?:check|cheque)[ -]+)?deposits?\b',s,re.I))

def failed(s):
    text=' '.join(s.lower().replace('’',"'").split())
    return bool(re.search(
        r"\b(?:fail(?:ed|ure|ing)?|declin\w*|reject\w*|return(?:ed|s)?|revers\w*|cancel\w*|"
        r"unsuccessful\w*|denied|denial|invalid|ineligible|problem|error|exception|unable|unpaid|"
        r"dishonou?red|resubmi\w*|resubmit|re-submit|unacceptable|insufficient funds|action (?:is )?(?:required|needed)|"
        r"cannot|can't|couldn't|didn't|hasn't|haven't|wasn't|weren't|wasnt|werent|couldnt|didnt|not|no longer)\b",text))

class Text(HTMLParser):
    def __init__(self):
        super().__init__();self.parts=[];self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in ('style','script','head'):self.hidden+=1
    def handle_endtag(self,tag):
        if tag in ('style','script','head') and self.hidden:self.hidden-=1
    def handle_data(self,s):
        if not self.hidden:self.parts.append(s)

def decode(p):
    mime=p.get('mimeType','').lower()
    if mime.startswith('multipart/'):
        if not p.get('parts'):raise ValueError()
        for child in p['parts']:yield from decode(child)
    elif mime in ('text/plain','text/html') and not p.get('filename'):
        body=p.get('body',{})
        if not body.get('data'):raise ValueError()
        raw=base64.b64decode(body['data']+'='*(-len(body['data'])%4),altchars=b'-_',validate=True)
        if len(raw)!=body.get('size',len(raw)):raise ValueError()
        msg=Message()
        for h in p.get('headers',[]):
            if h['name'].lower()=='content-type':msg['Content-Type']=h['value']
        text=raw.decode(msg.get_content_charset() or 'utf-8')
        if mime=='text/html':
            parser=Text();parser.feed(text);parser.close();text=' '.join(parser.parts)
        yield html.unescape(text)

def status(api,mid,tid,subject):
    if failed(subject):return 'possible failed deposit'
    part='mimeType,filename,headers,body(data,size)'
    fields=part
    for i in range(5):fields=part+',parts('+fields+')'
    msg=api('messages/'+mid,dict(format='full',fields='id,threadId,payload('+fields+')'))
    if msg.get('id')!=mid or msg.get('threadId')!=tid:return 'deposit identity unknown'
    try:
        text=' '.join(' '.join(decode(msg['payload'])).lower().replace('’',"'").split())
    except (UnicodeError,LookupError,ValueError,TypeError,binascii.Error,AssertionError):
        return 'deposit text unreadable'
    if not text:return 'deposit text missing'
    # Treat explicit negative status as a veto. Ignore a few routine disclaimers.
    filtered=re.sub(r"\b(?:do not reply|do not respond|not a monitored mailbox|not intended|do not open|not responsible for|do not disclose|please do not respond|do not endorse|do not destroy|do not discard|do not re-deposit|do not redeposit|do not share|do not contact|do not send|do not forward|do not include|do not provide|do not click|please do not reply|do not respond|not a monitored mailbox|not intended|do not open|not responsible for|do not disclose|not monitored)\b",'',text)
    if failed(filtered):return 'possible failed deposit'
    return 'ready'

"""Additional user-selected rules, evaluated by UTC calendar day."""
import datetime,re,unicodedata,deposits

def clean(s):
    s=unicodedata.normalize('NFKC',s).casefold().replace('’',"'")
    return ' '.join(re.sub(r'[-–—:]+',' ',s).split())

FAST="""thanks for your report to youtube
your security code is
your one time code is
your authentication code is
your temporary access code is
your login code is
your otp is
never share this code
come back and get
come back and save
we want you back
we miss you
exclusive welcome back offer
reactivate and save""".splitlines()
SHORT="""trip with uber
your prescriptions have arrived
your prescriptions are arriving
card may not have been present
mobile check deposit completed
mobile check deposit in process
pharmacy order ready for pick up
pharmacy order ready for pickup
verification code
made it easy to get back on instagram
secure code
login link
confirm your email
signed in with a new device
new device logged in
new voicemail
charging session
vehicle is charging
vehicle is now charging
parking session
you have unread messages
plugins were automatically updated
sent you a polo on marco polo"""
MONTH="""confirming your recent billing transaction
newsletter
foreign transaction was made
just messaged you
real time location on google maps
has sent you a message about their
security alert
account auto reload successful
venmo standard transfer has been initiated
just posted to the feed
oracle cloud infrastructure identity
new remembered device
payment method is expiring
new message from
action required
statement is now available
transaction material is now available
correspondence is now available
new account statement
your order is on its way
new trade confirmation
login attempt was not successful
document available for viewing
security information has been changed
mobile boarding pass
payment reminder
back in stock
price drop
updates to our terms
privacy policy
ends tonight
statement is here
statement is ready
survey
chance to win
check in for your
payment is scheduled
updating our terms
assigned to you
new document
new device
did you recently sign"""
RULES=[(x,7) for x in FAST]+[(x,d) for d,terms in [(7,SHORT),(30,MONTH)] for x in terms.splitlines()]
def tax(s):
    return bool(re.search(r'\b(?:tax (?:documents?|forms?|statements?)|1099|w[ -]?2|1098|1040)\b',s,re.I))
def notice(s):
    return tax(s) and bool(re.search(r'\b(?:available|ready|view (?:your|online))\b',s,re.I)) and not re.search(r'\b(?:attached|enclosed|attachment)\b',s,re.I)
def match(addr,sub):
    s=clean(sub)
    if re.match(r'^(?:\[[^]]+\]\s*)*(?:re|fw|fwd)\s*:',sub.strip(),re.I):return None
    if deposits.mobile(s):
        return None if deposits.failed(s) else ('Mobile deposit',7)
    if re.search(r'\byour (?:january|february|march|april|may|june|july|august|september|october|november|december) statements?\b',s):
        return ('Monthly statement',7)
    if notice(sub) and re.search(r'\b1099 int\b',s):return ('1099-INT availability',7)
    if tax(s):return ('Tax form availability',30) if notice(s) else None
    if 'declined transaction from gofundme' in s:
        domain=addr.casefold().rpartition('@')[2]
        if any(domain==k or domain.endswith('.'+k) for k in ['gofundme.com','americanexpress.com','aexp.com']):return ('Declined transaction from GoFundMe',30)
        return None
    if re.search(r'\bnew message\s*:',sub,re.I):return ('New Message:',30)
    for term,days in RULES:
        if term in s:return term,days
    return None

def age(date):
    try:return (datetime.datetime.now(datetime.timezone.utc).date()-datetime.date.fromisoformat(date)).days
    except (ValueError,TypeError):return -1

def no_files(api,m):
    # Partial response requests MIME structure only. Reject opaque or truncated containers.
    part='mimeType,filename,body(attachmentId)'
    fields=part
    for _ in range(5):fields=part+',parts('+fields+')'
    response=api('messages/'+m,dict(format='full',fields='id,payload('+fields+')'))
    def safe(node):
        if node.get('filename') or node.get('body',{}).get('attachmentId'):return False
        mime=node.get('mimeType','').lower()
        if mime in ('text/plain','text/html'):return not node.get('parts')
        return mime=='multipart/alternative' and bool(node.get('parts')) and all(safe(x) for x in node['parts'])
    return response.get('id')==m and safe(response.get('payload',{}))

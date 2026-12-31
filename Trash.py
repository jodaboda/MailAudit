"""Move saved selections only to Gmail Trash. No permanent deletion endpoint."""

import io, argparse, contextlib, datetime, fcntl, hashlib, json, os, re, sqlite3, sys, tarfile, time, zipfile
from collections import Counter, defaultdict
from pathlib import Path
from email.utils import getaddresses
from email.parser import BytesHeaderParser

ROOT = Path.home() / ".local/share/mailaudit"
HEX = re.compile("[a-fA-F0-9]{1,40}")


def require(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def query(file, sql, optional=False):
    if optional and not file.exists():
        return []
    with contextlib.closing(
        sqlite3.connect(file.resolve().as_uri() + "?mode=ro", uri=True)
    ) as c:
        return c.execute(sql).fetchall()


def norm(s):
    return " ".join(s.casefold().split())


def family(s):
    return (norm(s) + "/").startswith("friends & family/")


def choose():
    reports = sorted(p for p in ROOT.glob("*/report.html") if p.parent.name != "demo")
    require(reports, "No real MailAudit report. Run a protected scan first.")
    for n, path in enumerate(reports, 1):
        print(n, path.parent.name)
    n = 1 if len(reports) == 1 else int(input("Select account number: "))
    require(1 <= n <= len(reports), "Invalid selection.")
    return reports[n - 1]


def load(full):
    base = full.parent
    raw = (base / "report.html").read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    account, summary, rows = json.loads(
        raw.split(b"const [title,summary,rows]=", 1)[1].split(
            b", el=id=>document.getElementById", 1
        )[0]
    )
    del raw
    require(
        "@" in account
        and "messages protected by label" in summary
        and "AI disabled" not in summary,
        "Invalid or unprotected report.",
    )
    policy = ROOT / (
        "protection-" + hashlib.sha256(account.encode()).hexdigest()[:20] + ".json"
    )
    prefs = json.loads(policy.read_text())
    require(prefs["fixed"], "No fixed protected label saved.")
    senders = {
        norm(a)
        for a, in query(
            base / "sender-protection.sqlite", "select address from senders"
        )
    }
    held = set()
    selected = set()
    drafts = base / ("public-review-" + digest + ".sqlite")
    require(
        drafts.is_file(), "Open Review.py and save Delete drafts for this report first."
    )
    for i, a in query(drafts, "select id,action from plan"):
        require(type(i) == int and 0 <= i < len(rows), "Old draft mismatch.")
        if a == "Delete":
            selected.add(i)
        else:
            held.add(rows[i][0])
    require(selected, "No saved Delete drafts.")
    bykey = defaultdict(list)
    for i, r in enumerate(rows):
        if (
            set(r[10].split(", ")) - {"", "IMPORTANT"}
            or r[9]
            or any(family(s) for s in r[8])
            or norm(r[2]) in senders
        ):
            held.add(r[0])
        bykey[tuple(r[:8])].append(i)
    # Report row indices are never used as Gmail IDs. Resolve a unique cached
    # message by thread, date, sender, subject, size, inbox, unread and list flag.
    matches = defaultdict(list)
    with contextlib.closing(
        sqlite3.connect(
            (base / "index.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as c:
        for mid, encoded in c.execute("select id,data from mail"):
            m = json.loads(encoded)
            if m[2] == "1970-01-01":
                m[2] = "Unknown"
            k = tuple(m[1:9])
            if k in bykey and mid == m[0] and HEX.fullmatch(mid):
                matches[k].append(mid)
    members = defaultdict(set)
    resolved = {}
    for k, indices in bykey.items():
        tid = k[0]
        if len(indices) != 1 or len(matches[k]) != 1 or not HEX.fullmatch(tid):
            held.add(tid)
            continue
        i = indices[0]
        mid = matches[k][0]
        members[tid].add(mid)
        if i in selected:
            resolved[mid] = rows[i]
    plan = {mid: r for mid, r in resolved.items() if r[0] not in held}
    print(
        "Unique saved selections",
        len(selected),
        "· held or ambiguous",
        len(selected) - len(plan),
    )
    require(plan, "No verified selections remain.")
    return account, prefs, plan, members, senders


def midkey(value):
    return re.sub(r"\s+", "", value or "").strip("<>")


def mbox(stream, keys):
    # Read full ZIP members to check CRC. Only parse headers at envelope boundaries.
    headers = None
    for line in stream:
        if line.startswith(b"From "):
            headers = bytearray()
        elif headers is not None:
            if line in (b"\n", b"\r\n"):
                msg = BytesHeaderParser().parsebytes(bytes(headers))
                mids = msg.get_all("Message-ID", [])
                if len(mids) == 1:
                    key = midkey(str(mids[0]))
                    if key:
                        keys.add(key)
                headers = None
            elif len(headers) + len(line) > 1048576:
                headers = None
            else:
                headers.extend(line)


def backup(files):
    keys = set()
    for p in files:
        before = len(keys)
        print("Reading", p.name, flush=True)
        if p.name.lower().endswith(".mbox"):
            with p.open("rb") as stream:
                mbox(stream, keys)
        elif zipfile.is_zipfile(p):
            with zipfile.ZipFile(p) as z:
                for item in z.infolist():
                    if item.filename.lower().endswith(".mbox"):
                        with z.open(item) as stream:
                            mbox(io.BufferedReader(stream, 1048576), keys)
        elif p.name.lower().endswith((".tgz", ".tar.gz", ".tar")):
            with tarfile.open(p, "r|*") as tar:
                for item in tar:
                    if item.isfile() and item.name.lower().endswith(".mbox"):
                        with tar.extractfile(item) as stream:
                            mbox(stream, keys)
        else:
            raise RuntimeError("Expected a Takeout ZIP, TGZ or MBOX.")
        print(f"  Added {len(keys)-before:,} distinct IDs", flush=True)
    require(keys, "No Mail MBOX with Message-ID headers found. Check Takeout parts.")
    print(f"{len(keys):,} distinct backup Message-IDs found.")
    return keys


def archives(args):
    files = [Path(p).expanduser() for p in args]
    result = []
    for p in files:
        if p.is_dir():
            result.extend(
                x
                for x in p.rglob("*")
                if x.name.lower().endswith((".mbox", ".zip", ".tgz", ".tar.gz"))
            )
        else:
            result.append(p)
    return result


class Pacer:
    def __init__(self):
        self.next = 0

    def wait(self, path, post):
        cost = 20 if post else 40 if path.startswith("threads/") else 20
        delay = self.next - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        self.next = time.monotonic() + cost / 90


class Retry(Exception):
    def __init__(self, status, after=0):
        self.status = status
        self.after = after


def login(account):
    from google_auth_oauthlib.flow import InstalledAppFlow
    from google.auth.transport.requests import AuthorizedSession

    config = json.loads((ROOT / "credentials.json").read_text())["installed"]
    require(
        config["auth_uri"] == "https://accounts.google.com/o/oauth2/auth"
        and config["token_uri"] == "https://oauth2.googleapis.com/token",
        "Unexpected OAuth configuration.",
    )
    flow = InstalledAppFlow.from_client_config(
        {"installed": config},
        ["https://www.googleapis.com/auth/gmail.modify"],
        autogenerate_code_verifier=True,
    )
    cred = flow.run_local_server(
        host="127.0.0.1",
        port=0,
        access_type="offline",
        prompt="consent select_account",
        login_hint=account,
        timeout_seconds=1800,
        authorization_prompt_message="Sign in to the matching Gmail account in the browser.",
    )
    require(
        cred.refresh_token,
        "Google did not grant offline access. Restart and approve offline access for the long run.",
    )
    session = AuthorizedSession(cred)
    pacer = Pacer()
    from requests.exceptions import Timeout, ConnectionError

    def request(path, params=None, post=False):
        pacer.wait(path, post)
        url = "https://gmail.googleapis.com/gmail/v1/users/me/" + path
        try:
            res = session.request(
                "POST" if post else "GET",
                url,
                params=params,
                timeout=60,
                allow_redirects=False,
            )
        except (Timeout, ConnectionError):
            raise Retry("network")
        if res.status_code == 404 and not post:
            return {}
        if res.status_code in (429, 500, 502, 503, 504) or (
            res.status_code == 403 and "ratelimit" in res.text.lower()
        ):
            after = res.headers.get("Retry-After", "")
            seconds = int(after) if after.isdigit() else 0
            if after and not after.isdigit():
                from email.utils import parsedate_to_datetime

                try:
                    seconds = max(
                        0,
                        int(parsedate_to_datetime(after).timestamp() - time.time()) + 1,
                    )
                except (ValueError, TypeError, OverflowError):
                    pass
            raise Retry(res.status_code, seconds)
        require(
            res.status_code == 200,
            "Google HTTP "
            + str(res.status_code)
            + " · stopped. Check authorization and quota.",
        )
        return res.json()

    require(
        norm(request("profile")["emailAddress"]) == norm(account),
        "Wrong Google account. Stopped.",
    )
    return request


def protections(api, prefs):
    labels = {
        x["id"]: x["name"] for x in api("labels")["labels"] if x["type"] == "user"
    }
    saved = set(prefs["fixed"]) | set(prefs["selected"])
    require(
        saved <= labels.keys() and any(family(x) for x in labels.values()),
        "Protected label missing or changed. Stopped.",
    )
    roots = [norm(labels[k]) + "/" for k in saved]
    return {
        k
        for k, s in labels.items()
        if family(s) or any((norm(s) + "/").startswith(t) for t in roots)
    }


def check(api, mid, r, members, blocked, senders, keys, moved):
    tid = r[0]
    t = api(
        "threads/" + tid,
        dict(
            format="metadata",
            metadataHeaders=["From", "Message-ID", "Subject"],
            fields="id,messages(id,threadId,labelIds,payload(headers))",
        ),
    )
    if not t:
        return "missing"
    require(t.get("id") == tid, "Unexpected thread response.")
    group = t["messages"]
    if {x["id"] for x in group} != members[tid]:
        return "changed conversation"
    target = None
    for x in group:
        if x.get("threadId") != tid:
            return "unverified thread"
        if not isinstance(x.get("labelIds"), list):
            return "unverified labels"
        labels = set(x["labelIds"])
        if x["id"] == mid and "TRASH" in labels:
            return "already in Trash"
        if labels & (blocked | {"STARRED", "SENT", "DRAFT", "SPAM"}):
            return "live protection"
        if "TRASH" in labels and x["id"] not in moved:
            return "changed conversation"
        fields = defaultdict(list)
        for h in x.get("payload", {}).get("headers", []):
            fields[h["name"].lower()].append(h["value"])
        addrs = getaddresses(fields["from"])
        if len(addrs) != 1 or not addrs[0][1] or norm(addrs[0][1]) in senders:
            return "protected or unclear sender"
        if x["id"] == mid:
            if (
                norm(addrs[0][1]) != norm(r[2])
                or (fields["subject"] or [""])[0][:350] != r[3]
            ):
                return "header mismatch"
            if not fields["message-id"]:
                return "no live Message-ID"
            if len(fields["message-id"]) != 1:
                return "multiple live Message-IDs"
            if not midkey(fields["message-id"][0]):
                return "empty live Message-ID"
            if midkey(fields["message-id"][0]) not in keys:
                return "ID absent from backup index"
            target = x["id"]
    return "ready" if target == mid else "missing"


def process(api, db, plan, members, prefs, senders, keys, restore=False, limit=None):
    db.execute(
        "create table if not exists journal(mid text primary key,status text,stamp integer)"
    )
    db.commit()

    def mark(mid, status):
        with db:
            db.execute(
                "insert or replace into journal values(?,?,?)",
                (mid, status, int(time.time())),
            )

    states = dict(db.execute("select mid,status from journal"))
    moved = {k for k, v in states.items() if v == "moved"}
    todo = [
        i
        for i in (sorted(moved) if restore else sorted(plan))
        if restore or states.get(i) not in ("moved", "restored")
    ]
    if not restore:
        todo.sort(key=lambda mid: states.get(mid, "").startswith("skip:"))
    if limit:
        todo = todo[:limit]
    print("Paced run · maximum target 5,400 units/minute · previous skips checked last")
    print("To check this run", len(todo), "· already moved", len(moved), flush=True)
    summary = Counter()
    blocked = None
    last = 0
    start = time.monotonic()
    for n, mid in enumerate(todo, 1):
        require(HEX.fullmatch(mid), "Unexpected message ID.")
        for attempt in range(8):
            try:
                if restore:
                    live = api(
                        "messages/" + mid,
                        {"format": "minimal", "fields": "id,labelIds"},
                    )
                    if not live or "TRASH" not in live.get("labelIds", []):
                        result = "not in Trash"
                        if live.get("id") == mid:
                            mark(mid, "restored")
                    else:
                        response = api("messages/" + mid + "/untrash", post=True)
                        require(
                            response.get("id") == mid
                            and "TRASH" not in response.get("labelIds", []),
                            "Untrash could not be verified.",
                        )
                        mark(mid, "restored")
                        result = "restored"
                else:
                    if blocked is None or time.monotonic() - last > 60:
                        blocked = protections(api, prefs)
                        last = time.monotonic()
                    result = check(
                        api, mid, plan[mid], members, blocked, senders, keys, moved
                    )
                    if result == "ready":
                        mark(mid, "pending")
                        response = api("messages/" + mid + "/trash", post=True)
                        require(
                            response.get("id") == mid,
                            "Unexpected trash response. Stopped.",
                        )
                        if "TRASH" not in response.get("labelIds", []):
                            live = api(
                                "messages/" + mid,
                                {"format": "minimal", "fields": "id,labelIds"},
                            )
                            require(
                                live.get("id") == mid
                                and "TRASH" in live.get("labelIds", []),
                                "Trash change unconfirmed. Rerun to reconcile.",
                            )
                        mark(mid, "moved")
                        moved.add(mid)
                        result = "moved"
                    elif (
                        result == "already in Trash"
                        and db.execute(
                            "select 1 from journal where mid=? and status='pending'",
                            (mid,),
                        ).fetchone()
                    ):
                        mark(mid, "moved")
                        moved.add(mid)
                        result = "reconciled"
                    elif result != "already in Trash":
                        mark(mid, "skip: " + result)
                summary[result] += 1
                break
            except Retry as exc:
                delay = max(
                    exc.after,
                    65 if exc.status in (403, 429) else 0,
                    min(120, 5 * 2**attempt),
                )
                print(
                    "Retry reason",
                    exc.status,
                    "· rechecking in",
                    delay,
                    "seconds.",
                    flush=True,
                )
                time.sleep(delay)
        else:
            raise RuntimeError("Repeated quota or server errors. Resume later.")
        if n <= 3 or n % 100 == 0 or n == len(todo):
            print(
                f"{n:,}/{len(todo):,} · {dict(summary)} · {(time.monotonic()-start)*(len(todo)-n)/n/60:.0f} min left",
                flush=True,
            )
        if (
            n == 25
            and not restore
            and not (
                summary["moved"] + summary["reconciled"] + summary["already in Trash"]
            )
        ):
            print("First 25 held. Check skip reasons above.", flush=True)
    print(
        "Finished this run.",
        dict(summary),
        "· recorded in Trash",
        db.execute("select count(*) from journal where status='moved'").fetchone()[0],
    )
    return summary


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--undo", action="store_true")
    parser.add_argument("--limit", type=int)
    parser.add_argument("archives", nargs="*")
    args = parser.parse_args()
    require(args.limit is None or args.limit > 0, "Use a positive limit.")
    full = choose()
    locks = []
    for path in (full.parent / "public-review.lock", full.parent / "scan.lock"):
        f = path.open("a")
        locks.append(f)
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(
                "Close running MailAudit dashboards with Ctrl+C before starting."
            )
    journal = full.with_name("public-trash.sqlite")
    if args.undo:
        require(journal.exists(), "No journal found.")
        db = sqlite3.connect(journal)
        account = db.execute("select account from owner").fetchone()[0]
        print("Restore all journaled moves for", ascii(account), flush=True)
        require(input("Type RESTORE to continue: ") == "RESTORE", "Cancelled.")
        process(login(account), db, {}, None, None, None, None, True, args.limit)
        return
    if args.apply:
        require(args.archives, "Supply the Takeout files or folder for this account.")
        files = archives(args.archives)
        require(
            files and all(p.is_file() for p in files), "Check Takeout file locations."
        )
        with (full.parent / "report.html").open("rb") as report:
            prefix = report.read(65536).split(b"const [title,summary,rows]=[", 1)
        require(len(prefix) == 2, "Cannot identify report account.")
        expected = json.JSONDecoder().raw_decode(
            prefix[1].decode("utf-8", errors="ignore")
        )[0]
        require(
            isinstance(expected, str) and "@" in expected, "Invalid report account."
        )

    account, prefs, plan, members, senders = load(full)
    if args.apply:
        require(account == expected, "Report account changed. Stopped.")
    print("Gmail account", ascii(account), "· maximum eligible", len(plan), flush=True)
    print("Largest selected senders")
    for sender, count in Counter(r[2] for r in plan.values()).most_common(12):
        print(f"{count:7,}", ascii(sender))
    preview = full.parent / "public-trash-preview.jsonl"
    with preview.open("w", encoding="utf-8") as fp:
        for mid, row in sorted(plan.items()):
            print(
                json.dumps(dict(id=mid, date=row[1], sender=row[2], subject=row[3])),
                file=fp,
            )
    print("Private plan before live checks and journal exclusions", preview)
    if not args.apply:
        print("Local preview only. No Google access.")
        return
    phrase = "TRASH " + str(len(plan))
    require(
        input("Type " + phrase + " to authorize this plan: ") == phrase, "Cancelled."
    )
    api = login(account)
    print("Account verified. Checking Takeout before moving messages…", flush=True)
    keys = backup(files)
    require(
        norm(api("profile")["emailAddress"]) == norm(account),
        "Account mismatch after backup check. Stopped.",
    )
    db = sqlite3.connect(journal)
    db.execute("create table if not exists owner(account text primary key)")
    with db:
        db.execute("insert or ignore into owner values(?)", (account,))
    require(
        db.execute("select account from owner").fetchall() == [(account,)],
        "Account mismatch.",
    )
    print(
        "Moving verified selections only to Trash. Ctrl+C pauses. Run the same command to resume.",
        flush=True,
    )
    process(api, db, plan, members, prefs, senders, keys, False, args.limit)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Stopped. Resume with the same command.")
    except (
        RuntimeError,
        OSError,
        sqlite3.Error,
        zipfile.BadZipFile,
        tarfile.TarError,
    ) as exc:
        sys.exit(str(exc))
    except Exception as exc:
        sys.exit(
            type(exc).__name__ + " · stopped. Check sign-in, connection and files."
        )

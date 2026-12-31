"""Read a MailAudit 0.4/0.5 report without executing any of its HTML."""

import argparse, datetime, hashlib, json, os, re, secrets, sqlite3, webbrowser
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from collections import Counter

ROOT = Path.home() / ".local/share/mailaudit"
choices = ["", "Keep", "Archive", "Archive-- Unsure", "Delete"]
dates = re.compile(
    r"\b(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+(?:\d{1,2},?\s+)?\d{4})\b"
)
numbers = re.compile(r"\b\d{5,}\b")


def pattern(s):
    return numbers.sub("[number]", dates.sub("[date]", " ".join(s.casefold().split())))


def prepare(path):
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    marker = b"const [title,summary,rows]="
    data = raw.split(marker, 1)[1].split(b", el=id=>document.getElementById", 1)[0]
    title, summary, rows = json.loads(data)
    del raw, data
    if "AI disabled pending" in summary or "messages protected by label" not in summary:
        raise ValueError(
            "Protection could not be confirmed. Verify protected labels before using this report."
        )
    from collections import defaultdict

    blocked = defaultdict(set)
    order = [
        "Protected label",
        "File / media",
        "STARRED",
        "SENT",
        "Own address",
        "Self-mail",
        "DRAFT",
        "SPAM",
        "TRASH",
        "Missing MIME data",
    ]
    threads = {}
    important = set()
    for r in rows:
        if len(r) != 13 or not r[0] or not isinstance(r[8], list):
            raise ValueError("Unexpected report structure")
        if "IMPORTANT" in r[10].split(", "):
            important.add(r[0])
        flags = set(r[10].split(", ")) - {"IMPORTANT", ""}
        if r[9]:
            flags.add("File / media")
        if any(x.casefold().split("/")[0].strip() == "friends & family" for x in r[8]):
            flags.add("Protected label")
        if flags:
            blocked[r[0]].update(flags)
    counts = Counter()
    inventory = Counter()
    eligible = []
    for i, r in enumerate(rows):
        threads[i, r[0]] = r[2].casefold().strip()
        reasons = blocked.get(r[0], set())
        file_match = bool(r[9])
        subscribed = any(x.strip().casefold() == "subscribed" for x in r[8])
        if file_match:
            inventory["direct"] += 1
            if subscribed:
                inventory["subscribed"] += 1
            if r[5]:
                inventory["inbox"] += 1
        if reasons and "Protected label" not in reasons and "File / media" in reasons:
            inventory["old_file_count"] += 1
            if not file_match:
                inventory["related"] += 1
        # Only the actual flagged message may take an exception. All other
        # thread protections have priority, even when labels overlap.
        kind = "regular"
        hard = reasons - {"File / media"}
        if hard:
            reason = next((f for f in order if f in hard), "Other flag")
            counts[reason] += 1
            continue
        if "File / media" in reasons:
            if not file_match:
                counts["Other messages in file threads"] += 1
                continue
            if subscribed:
                kind = "subscribed"
            elif r[5]:
                kind = "inbox"
            else:
                counts["Files without an exception"] += 1
                continue
        if (
            r[1] == "Unknown"
            or r[1].startswith("1970-")
            or r[3] in ("", "(no subject)")
            or "@" not in r[2]
        ):
            counts["Missing or uncertain metadata"] += 1
            continue
        eligible.append(
            [
                i,
                r[1],
                r[2].casefold(),
                r[3],
                r[4] or 0,
                r[5],
                r[8],
                pattern(r[3]),
                r[0] in important,
                kind,
                bool(r[7]),
            ]
        )
    return digest, dict(
        threads=threads,
        account=title,
        summary=summary,
        total=len(rows),
        excluded=dict(counts),
        rows=eligible,
        inventory=dict(inventory),
    )


def run(path):
    print("Reading local report and checking conversation flags…", flush=True)
    digest, info = prepare(path)
    print(
        f"{info['total']:,} messages • {len(info['rows']):,} available for review",
        flush=True,
    )
    import fcntl

    lock = (path.parent / "public-review.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    store = path.parent / ("public-review-" + digest + ".sqlite")
    db = sqlite3.connect(store)
    db.execute(
        "CREATE TABLE IF NOT EXISTS scores(id INTEGER PRIMARY KEY, action TEXT, reason TEXT, model TEXT)"
    )
    info["scores"] = {
        i: [a, r, m]
        for i, a, r, m in db.execute("select id,action,reason,model from scores")
    }
    db.execute(
        "CREATE TABLE IF NOT EXISTS plan(id INTEGER PRIMARY KEY, action TEXT NOT NULL)"
    )
    valid = {r[0] for r in info["rows"]}
    kinds = {r[0]: r[9] for r in info["rows"]}
    important_ids = {r[0] for r in info["rows"] if r[8]}
    db.execute(
        "ATTACH DATABASE ? AS policy", (str(path.parent / "sender-protection.sqlite"),)
    )
    db.execute("CREATE TABLE IF NOT EXISTS policy.senders(address TEXT PRIMARY KEY)")
    db.execute(
        "CREATE TABLE IF NOT EXISTS history(seq INTEGER PRIMARY KEY, changes TEXT, action TEXT)"
    )
    threads = info.pop("threads")
    addresses = set(threads.values())

    def state():
        protected = {x[0] for x in db.execute("SELECT address FROM policy.senders")}
        locks = {t for (i, t), a in threads.items() if a in protected}
        hidden = {i for (i, t) in threads if t in locks and i in valid}
        drafts = dict(db.execute("SELECT id,action FROM plan ORDER BY id"))
        recent = db.execute(
            "SELECT seq,action,changes FROM history ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        version = hashlib.sha256(
            repr((sorted(protected), drafts, recent)).encode()
        ).hexdigest()
        undo = None
        if recent:
            undo = (recent[1] or "Clear") + " · " + str(len(json.loads(recent[2])))
        return dict(
            version=version,
            protected=sorted(protected),
            hidden=list(hidden),
            undo=undo,
            plan={k: v for k, v in drafts.items() if k in valid and k not in hidden},
        )

    def apply(obj):
        try:
            db.execute("BEGIN IMMEDIATE")
            before = state()
            if obj["version"] != before["version"]:
                raise ValueError
            operation = obj.get("op", "save")
            if operation in ("protect", "unprotect"):
                address = obj["address"].casefold().strip()
                if operation == "protect":
                    if address not in addresses:
                        raise ValueError
                    db.execute(
                        "INSERT OR IGNORE INTO policy.senders VALUES(?)", (address,)
                    )
                else:
                    db.execute("DELETE FROM policy.senders WHERE address=?", (address,))
            elif operation == "undo":
                latest = db.execute(
                    "SELECT seq,changes FROM history ORDER BY seq DESC LIMIT 1"
                ).fetchone()
                if not latest:
                    raise ValueError
                updates = json.loads(latest[1])
                if any(i not in valid for i, a in updates):
                    raise ValueError
                db.executemany(
                    "DELETE FROM plan WHERE id=?", ((i,) for i, a in updates if not a)
                )
                db.executemany(
                    "INSERT OR REPLACE INTO plan VALUES(?,?)",
                    ((i, a) for i, a in updates if a),
                )
                db.execute("DELETE FROM history WHERE seq=?", (latest[0],))
            elif operation == "save":
                ids, action = obj["ids"], obj["action"]
                if (
                    not isinstance(ids, list)
                    or not ids
                    or action not in choices
                    or any(type(i) != int or i not in valid for i in ids)
                ):
                    raise ValueError
                ids = set(ids)
                lane = obj.get("lane", "regular")
                if lane not in ("regular", "subscribed", "inbox") or any(
                    kinds[i] != lane for i in ids
                ):
                    raise ValueError
                if lane == "inbox" and obj.get("optIn") is not True:
                    raise ValueError
                if ids.intersection(before["hidden"]):
                    raise ValueError
                mode = obj.get("scope", "exclude")
                if mode not in ("exclude", "include", "only"):
                    raise ValueError
                if mode == "exclude" and important_ids.intersection(ids):
                    raise ValueError
                if mode == "only" and not important_ids.issuperset(ids):
                    raise ValueError
                previous = [
                    (i, before["plan"].get(i, ""))
                    for i in ids
                    if before["plan"].get(i, "") != action
                ]
                if previous:
                    db.execute(
                        "INSERT INTO history(changes,action) VALUES(?,?)",
                        (json.dumps(previous), action),
                    )
                    if action:
                        db.executemany(
                            "INSERT OR REPLACE INTO plan VALUES(?,?)",
                            ((i, action) for i in ids),
                        )
                    else:
                        db.executemany(
                            "DELETE FROM plan WHERE id=?", ((i,) for i in ids)
                        )
            else:
                raise ValueError
            after = state()
            db.commit()
            return after
        except Exception:
            db.rollback()
            raise

    page = Path(__file__).with_name("review.html").read_bytes()
    route = "/" + secrets.token_urlsafe(24) + "/"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(15)

        def send(self, body, mime="application/json"):
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; frame-ancestors 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Host") != host:
                return self.send_error(403)
            if self.path == route:
                return self.send(page, "text/html")
            if self.path != route + "data":
                return self.send_error(404)
            self.send(json.dumps(dict(info, **state()), separators=(",", ":")).encode())

        def do_POST(self):
            if (
                self.path != route + "save"
                or self.headers.get("Host") != host
                or self.headers.get("Origin") != "http://" + host
                or self.headers.get("Content-Type") != "application/json"
            ):
                return self.send_error(403)
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n < 4000000:
                    raise ValueError
                obj = json.loads(self.rfile.read(n))
                reply = apply(obj)
            except (AttributeError, TypeError, KeyError, ValueError):
                return self.send_error(400)
            except sqlite3.Error:
                return self.send_error(500)
            self.send(json.dumps(reply, separators=(",", ":")).encode())

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        host = "127.0.0.1:" + str(server.server_port)
        url = "http://" + host + route
        print("Offline review • Ctrl+C to stop", url, flush=True)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            db.close()


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    parser.add_argument(
        "--score",
        metavar="MODEL",
        help="Score unprotected Standard messages with local Ollama before opening review",
    )
    parser.add_argument(
        "--limit", type=int, default=100, help="Maximum new suggestions, 0 for all"
    )
    args = parser.parse_args()
    if args.limit < 0:
        parser.error("Negative limit")
    files = sorted(p for p in ROOT.glob("*/report.html") if p.parent.name != "demo")
    path = args.report
    if not path:
        if not files:
            raise SystemExit("No MailAudit report found. Complete a scan first.")
        if len(files) > 1:
            for i, p in enumerate(files, 1):
                print(
                    i, p.parent.name, datetime.datetime.fromtimestamp(p.stat().st_mtime)
                )
            i = int(input("Report number: "))
            if not 1 <= i <= len(files):
                raise SystemExit("Unknown report")
            path = files[i - 1]
        else:
            path = files[0]
    try:
        if args.score:
            from scoring import score

            score(path, args.score, args.limit)
        run(path)
    except RuntimeError as exc:
        raise SystemExit(str(exc))
    except (IndexError, ValueError, OSError) as e:
        raise SystemExit("Cannot open report. " + str(e))

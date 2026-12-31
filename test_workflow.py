import tempfile, sqlite3, zipfile, hashlib, json
from pathlib import Path
import Review, scoring
from unittest.mock import patch
import Trash as t


def exercise(tmp):
    t.ROOT = base = Path(tmp)
    who = "account@example.org"
    prefs = {"fixed": ["F"], "selected": []}
    (
        base / ("protection-" + hashlib.sha256(who.encode()).hexdigest()[:20] + ".json")
    ).write_text(json.dumps(prefs))
    full = base / "report.html"
    index = sqlite3.connect(base / "index.sqlite")
    index.execute("create table mail(id text primary key,data text)")
    rows = []
    live = {}
    for i in range(14):
        mid = hex(i + 200)[2:]
        tid = mid
        if i == 12:
            tid = hex(211)[2:]
        r = [
            mid,
            tid,
            "2026-12-01",
            "a@example.com",
            "notice",
            120,
            0,
            1,
            0,
            None,
            [],
            [],
        ]
        index.execute("insert into mail values(?,?)", (mid, json.dumps(r)))
        rows.append([tid, *r[2:9], [], False, "STARRED" if i == 7 else "", "", ""])
        live[mid] = dict(
            id=mid,
            threadId=tid,
            labelIds={2: ["STARRED"], 3: ["child"], 5: ["DRAFT"], 6: ["SENT"]}.get(
                i, []
            ),
            payload=dict(
                headers=[
                    {"name": "From", "value": r[3]},
                    {"name": "Subject", "value": r[4]},
                    {"name": "Message-ID", "value": f"<{i}@a>"},
                ]
            ),
        )
    index.commit()
    (base / "report.html").write_text(
        "const [title,summary,rows]="
        + json.dumps([who, "messages protected by label", rows])
        + ", el=id=>document.getElementById"
    )
    digest, info = Review.prepare(full)
    assert 7 not in [r[0] for r in info["rows"]]
    with patch.object(scoring, "local_model", return_value="mock"), patch.object(
        scoring, "predict", return_value={"action": "Keep", "reason": "test"}
    ) as mock:
        scoring.score(full, "local", 1)
        scoring.score(full, "local", 1)
        assert mock.call_count == 2
    c = sqlite3.connect(base / ("public-review-" + digest + ".sqlite"))
    assert c.execute("select count(*) from scores").fetchone() == (2,)
    c.execute("create table plan(id integer primary key,action text not null)")
    c.executemany(
        "insert into plan values(?,?)",
        [(i, "Keep" if i == 9 else "Delete") for i in range(14) if i != 10],
    )
    c.commit()
    a, p, plan, members, senders = t.load(full)
    assert set(plan) == {hex(i + 200)[2:] for i in (0, 1, 2, 3, 4, 5, 6, 8, 13)}
    mbox = b"".join(
        f"From test Sat Jan 01 00:00:00 2022\r\nMessage-ID: <{i}@a>\r\n\r\nMail\n".encode()
        for i in range(14)
        if i != 8
    )
    archive = base / "takeout1.zip"
    with zipfile.ZipFile(archive, "w", 8) as z:
        z.writestr("Takeout/Mail/All.mbox", mbox)
    keys = t.backup([archive])
    assert len(keys) == 13
    ops = []

    def api(path, params=None, post=False):
        if path == "labels":
            return {
                "labels": [
                    dict(id=k, name="FRIENDS & FAMILY" + suffix, type="user")
                    for k, suffix in [("F", ""), ("child", "/Family")]
                ]
            }
        kind, mid, *rest = path.split("/")
        if kind == "threads":
            g = [live[mid]]
            if mid == "d5":
                g.append(dict(id="face"))
            return dict(id=mid, messages=g)
        if post:
            ops.append((mid, rest[0]))
            live[mid]["labelIds"] = ["TRASH"] if rest[0] == "trash" else []
        return live[mid]

    journal = sqlite3.connect(":memory:")
    for undo in [False, False, True, False]:
        t.process(api, journal, plan, members, prefs, senders, keys, undo)
    assert ops == [
        (i, k) for k in ("trash", "untrash") for i in ("c8", "c9", "cc")
    ], ops
    print("PASS")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(tmp)
    clock = [0.0]

    def sleep(t):
        clock[0] += t

    with patch.object(t.time, "monotonic", lambda: clock[0]), patch.object(
        t.time, "sleep", sleep
    ):
        pace = t.Pacer()
        for i in range(90):
            pace.wait("threads/abc", False)
            pace.wait("messages/abc/trash", True)
        assert 59.7 < clock[0] < 60
        print("Pacing test passed", clock)

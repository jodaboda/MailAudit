Inbox 8.2 · Discover phrases in current Gmail Trash

Run the repository's Start-MailAudit.sh scanner for a real account first.
This edition opens its report.html or a previous Inbox account snapshot.
A partial inventory limits comparison counts. Kept uses legacy ratings when
present and does not import Review.py drafts. The current public Trash.py
journal and older full-mailbox journals supply the journal comparison.
Personal sender rules are excluded. INFO must exist in Gmail for automatic
INFO filing. Choose another existing label in the dashboard if necessary.

Stop any earlier MailAudit dashboard with Ctrl+C. From this folder run
systemd-inhibit --what=sleep --why=MailAudit bash Run.sh --discover

Sign in to the matching Gmail account. Discovery uses read-only Gmail access.
Each run lists every page of the TRASH label including messages manually moved
in Gmail. The local index supplies known subjects. Missing From and Subject
headers are fetched without message bodies or attachments and cached in
trash-headers82.sqlite. No Ollama or Takeout required. If interrupted, repeat
--discover. Completed headers are reused but membership is always refreshed.

Two consecutive full listings must agree on the message IDs. A changing
folder triggers another pass. If verification fails the program stops.
The snapshot time is displayed. Repeat --discover to include later changes.
Gmail Trash counts individual messages. Messages without usable subjects
count toward the total but are excluded from phrase extraction.

Outside original journal counts messages now in Trash that were not recorded
as moved in the old full-mailbox journal. This includes manual moves and
other automated runs. It does not establish who moved a message. Only live
Trash membership determines the Trash column, even for previous Keep ratings.
Kept and Other use local historical data. Kept counts available Keep/Archive
ratings and earlier individual Keep/File edits. Other excludes cached sent,
spam, drafts and trash. Share is Trash divided by Trash + Kept + Other.
This is not a prediction of accuracy. Inbox counts use the last Inbox 8
snapshot excluding current Trash IDs. They do not refresh the Inbox.

Expand any phrase for example subjects. Review the sender scope before
selecting Approve. Approval saves the rule locally and Remove revokes it.
No Gmail changes or Inbox plan resets occur during discovery.

Discovery considers English phrases of 2–6 words in at least three Trash
messages. Common date words, identifiers with digits, links and email
addresses split phrases. Some greetings are stripped. Names can still appear.
Ranking favors frequent moves, low overlap with other mail, sender diversity
and relevance to the last Inbox 8 snapshot. Overlapping results are reduced.
Up to 2,500 phrases appear. Inbox matches are rough, before age and sender
checks. Repeated counts can overlap. No previous Inbox 8 scan is required.

When ready, stop discovery with Ctrl+C and run
systemd-inhibit --what=sleep --why=MailAudit bash Run.sh --rescan

The new review uses approvals for otherwise unmatched, one-way conversations
whose active subjects all match approved rules and are at least seven days old.
Earlier rules can still make independent suggestions. Use the Approved phrases
filter to review the new suggestions specifically. Approval never writes Gmail.
Rule changes take effect on the next new scan only. Rescanning resets the
previous plan. Inbox 8.2 shares the Inbox 8 database.

cleanup-rules.json is the shareable generic phrase list, including terms of
service, departure gate change, delayed and bill is ready. Other existing
logic lives in Python. Never publish approved-phrases.json, which stays inside
your private MailAudit account directory, or your journal, cache or reports.

MailAudit Inbox 8 · Conversation review for existing MailAudit users

Stop earlier dashboards. From the extracted folder run
systemd-inhibit --what=sleep --why=MailAudit bash Run.sh --rescan

Sign in to the matching account. This read-only scan gets current Gmail
thread metadata. It uses previous Inbox suggestions and local rules.
Mobile deposit text is checked locally when needed. This scan does not
run new Ollama inference. Version 8 stores its own plan in threads8.sqlite.
It does not import approvals from older versions. Run --resume after an
interrupted scan. Run bash Run.sh to reopen the latest completed review.
A new --rescan resets version 8 decisions.

One row represents a Gmail thread. Expand its subject to see its members.
Starred or Important on ANY member locks the entire thread. No action.
Scanner-protected labels, their descendants, FRIENDS & FAMILY and saved
protected senders also lock the conversation.
Otherwise any custom label on a non-trashed member protects against Trash.
Archive marks read and removes Inbox without adding, replacing or copying
labels. Labels stay on their original messages. Automatic Gmail categories
do not count as custom labels.

Unlabeled mail has editable recommendations. Receipts and contribution
acknowledgments default to INFO. Sensitive or uncertain records may stay
in Review. Explicit Trash rules can take precedence over participation.
Other multi-sender or sent conversations generally default to File. A thread
of repeated messages from one sender without a sent reply generally defaults
to Trash when the newest active message is seven or more UTC calendar days
old. Single messages are evaluated separately. Sent identifies participation
and does not prove who started the conversation.

Back up before applying. Inbox commands do not verify Takeout archives.
All default File and Trash decisions are preselected in the
plan. Checkboxes are only for editing groups. Review leaves mail untouched.
Review Trash, File and the Sent in Trash plan filter. Save plan covers ALL
pages and filters. Stop the dashboard with Ctrl+C after the saved notice.
Gmail is unchanged until you run a separate command and confirm in Konsole.

bash Run.sh --file       Type FILE to process green File and Archive rows.
bash Run.sh --apply      Type TRASH to process red rows including sent replies.
bash Run.sh --undo-file  Reverse confirmed unchanged filings from last file plan.
bash Run.sh --undo       Untrash confirmed unchanged moves from last Trash plan.
                         Previous Inbox placement is not guaranteed.

The program checks thread membership and labels again before changing each
thread. It skips changed conversations. Already trashed mail stays in Trash.
Writes are per message, so interruptions can leave partial changes. Repeat
the command to resume. Check unconfirmed changes in Gmail. No permanent
deletion. Keep your local data, reports and credentials private.

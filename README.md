# MailAudit

Project goal from the original README

> GMAIL audit emails and delete old junk, protecting emails by sender, label, date, and attachments

## Scan, review and plan

Start with the read-only 0.5 scanner. Review and protect messages locally. A separate experimental command can move explicitly selected mail to Gmail Trash.

Read-only Gmail inventory for Linux with a local browser dashboard and optional Ollama label suggestions. The scanner can resume using a local SQLite cache. It uses custom labels and excludes protected threads from AI suggestions.

## Try the demo

Run `python3 MailAudit-0.5.py` with Python 3.10 or later. Select protected labels in the browser and keep the terminal open. Press Ctrl+C to stop the dashboard.

## Scan Gmail

Run `python3 MailAudit-0.5.py --setup` for Google OAuth desktop client setup. Keep credentials outside this repository. The launcher uses Python venv and pip to install google-auth-oauthlib and expects the desktop client file at `~/.local/share/mailaudit/credentials.json` or initially in Downloads.

- Run `bash Start-MailAudit.sh` for up to 250 messages.
- Run `bash Start-MailAudit.sh --limit 0` to scan the whole account or resume.
- Optionally append `--model qwen3:4b --sample 25` for suggestions using an installed local Ollama model. Eligible sender addresses, subjects and allowed label names go to the local server.
- Run `python3 test_recovery.py` from the project directory with the Google authentication dependencies installed for synthetic recovery tests.

## Inbox 8.2 and live Trash discovery (experimental)

After running the scanner above, stop other dashboards with Ctrl+C. From the repository root run `bash inbox/Run.sh --discover`. Sign in to the matching Gmail account. Two consecutive listings must agree on the current Trash message IDs, including manual moves. Missing sender and subject headers are cached locally. A full 0.5 inventory gives better comparison counts. A partial inventory can overstate the share in Trash. Approval saves phrase rules locally.

Run `bash inbox/Run.sh --rescan` for a fresh read-only Inbox review. This resets the Inbox plan. Use `--resume` after an interruption or omit flags to reopen a completed review. Each row represents a whole conversation. This workflow is independent of the Review.py drafts and requires no Ollama model.

**Read the [Inbox guide](inbox/README.txt) before applying changes.** Suggested Trash and File actions are preselected across all pages. A confirmed Inbox Trash plan can move archived messages and sent replies without checking a Takeout backup. Filing marks mail read and removes it from the Inbox. Back up first. Undo is best effort.

Run `python3 -m unittest discover -s inbox` to exercise the Inbox workflow with simulated Gmail responses.

## Review saved mail

Run `python3 Review.py` after a scan. For the synthetic mailbox use
`python3 Review.py --report ~/.local/share/mailaudit/demo/report.html`.
The browser connects to a local server. Keep the terminal open and use one tab.

1. Filter by age, custom label, importance, list headers or search text. Sort by message count or estimated storage.
2. Check senders across pages and choose **Review checked senders**. Changing filters clears checks. You can also review one address, an exact domain or a normalized subject group.
3. Inspect the original subjects. All matching rows across pages start selected. Uncheck exceptions and save a local draft. **Draft decisions** and **Undo** work across restarts. Undo can affect a different queue.
4. Use **Protect** to suspend drafts for entire conversations involving that sender. Removing protection can reactivate those drafts.

The Standard queue excludes starred, sent, draft, spam, trash, protected and file-bearing threads. The SUBSCRIBED queue shows directly matched files under that custom label. Enable the Inbox exception to see other directly matched inbox files. These two queues are for local review only. File detection can include inline images. Size estimates cover whole messages. Importance and age are display filters. Changing them leaves previously saved drafts intact.

### Optional local classification

With Ollama running and a local model installed, try `python3 Review.py --score qwen3:8b --limit 100`. Use `--limit 0` for all eligible rows. Rerunning resumes scoring for that report and model. The dashboard opens after scoring. Press Ctrl+C and run `python3 Review.py` to examine partial results. Use **Local suggestion** to filter and open a group to see reasons.

This sends metadata (sender, subject, dates and list signal) to Ollama on loopback. It skips Important threads, nonstandard queues and protected senders. Suggestions can misclassify valuable records. They never create drafts. The optional scanner label suggestions are separate.

## Optional Gmail Trash tool (experimental)

The scanner and review dashboard cannot change Gmail. Only the separate runner requests Gmail modification access. This version uses its own report-specific drafts. It does not import plans from experimental builds.

1. Download a complete Google Takeout Mail export, check that it opens and keep a separate copy. Close MailAudit dashboards. Avoid rescanning or changing labels during cleanup.
2. Run `python3 Trash.py` for a local preview. Inspect the private JSON Lines file it prints. The plan includes **all saved Delete drafts** for the report regardless of current display filters. File threads, protected mail, conflicting drafts and ambiguous matches are excluded.
3. To try up to ten pending checks, run `~/.local/share/mailaudit/venv/bin/python Trash.py --apply --limit 10 ~/Downloads/takeout*.zip`. Supply your actual ZIP, TGZ or MBOX paths. Confirm the displayed plan count and sign in to the matching account before the archive scan. The command can move real messages.
4. Inspect Gmail Trash. Repeat without `--limit 10` to process the remaining items. The runner checks the live conversation, protected labels and Message-ID presence in the export. This cannot guarantee a complete backup. Gmail reads and moves are separate calls. A stopped run may have moved some messages.
5. To untrash journaled moves for this account folder across runs, use `~/.local/share/mailaudit/venv/bin/python Trash.py --undo` and confirm. Original label and inbox states may differ. Keep the journal. Do not empty Trash. [Gmail automatically deletes messages in Trash after 30 days](https://support.google.com/mail/answer/7401).

The runner paces requests and retries transient errors. Google sign-in is required on each run. [Gmail modification scope](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/trash) is broader than the operations used here. There is no permanent-delete request.

## Tests

Run `python3 test_workflow.py` for simulated scoring, protection, Takeout, Trash, resume, undo and pacing checks. Run `~/.local/share/mailaudit/venv/bin/python test_recovery.py` after launcher setup for the scanner recovery tests. Neither test uses real mail.

## Protected labels

The default protected label is `FRIENDS & FAMILY`. It and its nested labels are locked in the browser checklist. If the default is missing, the audit still runs, but AI suggestions are disabled. Additional selections are stored locally. Protected conversations remain visible in inventory results.

## Privacy and limitations

The scanner uses read-only access. Its index is not a mailbox backup. MailAudit stores unencrypted sensitive metadata, plans, journals and reports under `~/.local/share/mailaudit/`. Never commit credentials, mailbox exports, logs, caches or reports. The Git ignore list allows only the project files by default.

Cached labels may be stale. Attachment detection is approximate. An isolated HTTP 400 can be deferred and retried. Review incomplete scan notices before interpreting totals. No automatic restart after logout or reboot.

## Roadmap

These are proposals for future releases. MailAudit does not access contacts.

### Protect mail from contacts

- Start with local CSV and vCard imports. Preview the addresses found, including secondary addresses, and choose which contacts to protect. Keep the original address book out of the project directory.
- Offer an optional read-only Google Contacts connection with separate consent. Let users choose all saved contacts or selected contact groups. Keep automatically collected addresses separate and off by default.
- Match sender email addresses, never display names alone. Protect the entire conversation if any message matches. Contact matches are a reason to preserve mail, never proof of sender identity.
- Show the number of newly protected messages and explain each match. Keep existing protections in place if a sync fails. Ask before removing protections when a contact disappears.
- Keep matching local. Exclude the address book from AI prompts, diagnostic logs and shared reports.

### Other improvements

- **Flexible protections.** Let users choose their own protected label names in any language, review starred and sent mail settings, and configure aliases separately for each account.
- **Rule preview.** Show which rule wins when protections overlap. Include examples of messages affected by a proposed change before saving it.
- **Offline review.** Support local mailbox exports for people who prefer to audit their mail without creating a Google developer project.
- **Privacy and accessibility.** Add redacted diagnostics for bug reports, keyboard navigation and screen reader testing.
- **Backup verification.** Add a restore rehearsal and content verification beyond Message-ID matching.

## License

[The Unlicense](LICENSE)

# MailAudit

Project goal from the original README

> GMAIL audit emails and delete old junk, protecting emails by sender, label, date, and attachments

## Version 0.5

This release covers the audit stage only. Deletion and automated cleanup are future work.

Read-only Gmail inventory for Linux with a local browser dashboard and optional Ollama label suggestions. The scanner can resume using a local SQLite cache. It uses custom labels and excludes protected threads from AI suggestions.

## Try the demo

Run `python3 MailAudit-0.5.py` with Python 3.10 or later. Select protected labels in the browser and keep the terminal open. Press Ctrl+C to stop the dashboard.

## Scan Gmail

Run `python3 MailAudit-0.5.py --setup` for Google OAuth desktop client setup. Keep credentials outside this repository. The launcher uses Python venv and pip to install google-auth-oauthlib and expects the desktop client file at `~/.local/share/mailaudit/credentials.json` or initially in Downloads.

- Run `bash Start-MailAudit.sh` for up to 250 messages.
- Run `bash Start-MailAudit.sh --limit 0` to scan the whole account or resume.
- Optionally append `--model qwen3:4b --sample 25` for suggestions using an installed local Ollama model. Eligible sender addresses, subjects and allowed label names go to the local server.
- Run `python3 test_recovery.py` from the project directory with the Google authentication dependencies installed for synthetic recovery tests.

## Protected labels

The default protected label is `FRIENDS & FAMILY`. It and its nested labels are locked in the browser checklist. If the default is missing, the audit still runs, but AI suggestions are disabled. Additional selections are stored locally. Protected conversations remain visible in inventory results.

## Privacy and limitations

The Gmail permission is read-only. The program cannot delete or archive messages. Its index is not a mailbox backup. It stores unencrypted sensitive metadata and reports under `~/.local/share/mailaudit/`. Never commit credentials, mailbox exports, logs, caches or reports. The Git ignore list allows only the project files by default.

Cached labels may be stale. Attachment detection is approximate. An isolated HTTP 400 can be deferred and retried. Review incomplete scan notices before interpreting totals. No automatic restart after logout or reboot.

## License

[The Unlicense](LICENSE)

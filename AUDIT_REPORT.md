# Warehouse application audit and fixes

18 November 2026

The review covered the Flask application, desktop interface, Excel read/write paths, four-user permissions, purchase-order extraction and revisions, Outlook ingestion, email delivery, document generators, companion scanner, and launch scripts. Confirmed defects were fixed in the workspace.

## Main fixes

| Area | Defects corrected |
| --- | --- |
| Shared Excel database | Persist the complete selected workbook path. An unavailable shared drive no longer causes a silent switch to a local workbook. Validate uploads before activating them and keep uploads separate from application source files. Reject unsupported `.xls` files with instructions to convert them to `.xlsx`. |
| Concurrent saves | Hold a shared file lock across reading, checking and saving. Save a complete temporary workbook before replacing the original. Check for external changes and reject stale forms or conflicting batches. Include invoice, payment, quantity, notes and attachment changes in row versions. |
| Excel data correctness | Preserve records beyond long blank gaps, append after existing content, and avoid allocating millions of empty cells in formatted sheets. Clearing a field now clears its cell. Keep identifiers as text, preserve unchanged legacy hyperlinks, retain distinct customer/vendor line numbers, and reject overlong cell values instead of silently truncating them. |
| User access | Enforce permissions on the server even when testing is enabled. Accounting can change invoice/payment fields; warehouse staff cannot change those fields. Completed operational records remain restricted to administrators. Entering the first tracking number no longer locks the form before it can be saved. |
| Accounts payable/receivable | Give vendor invoices and payments their own columns. Saving a payable no longer overwrites customer receivable details. Existing invoice/payment values are preserved in the original receivable columns. |
| Order entry and revisions | Retain structured part numbers, quantities and line identifiers. Apply accepted revisions to existing lines rather than appending duplicate orders. Preserve receiving, shipping, invoice and attachment information. Mark removed, unprocessed lines cancelled without shifting row numbers; refuse removal of lines already processed. Save reviewed form corrections and reject conflicting later edits. |
| Pending orders and notifications | Reconcile newer local/cloud statuses, retain stable notification IDs and offline read status, serialize nested dates safely, and use complete file replacements. Repeated acceptance is safe. Preview requests no longer substitute an unrelated sample PDF when the real document is missing. |
| Outlook ingestion | Match actual sender domains rather than substrings. Disable developer test senders unless configured. Deduplicate repeated attachments without reopening accepted orders. Keep successful checkpoints per folder, retain failed emails for retry, handle failed sorting safely, honor storage overrides, and make `--all` scan unread messages. Archive failures leave the order available for retry. |
| PO extraction | Preserve different delivery addresses instead of replacing them with a loosely similar saved address. Support identifiers with hyphens and decimal quantities. Determine manufacturers per item and reject unsupported/empty extraction results clearly. |
| Photos and documents | Save the files and Excel links before removing scanner copies. Check row versions and completed-record permissions. Preserve file extensions, existing links, Windows/UNC paths and quoted names. Deduplicate retries and refresh the form's row version after linking. Manual photo uploads now return usable filenames/paths and avoid filename collisions. |
| Emails | Shipping emails now open an editable popup with recipients, subject and message. Only **Confirm & Send Email** submits the draft; cancellation sends nothing. Preserve drafts on failure and block duplicate clicks while sending. Report failed acknowledgements as failures. Validate recipients, bound network waits, preserve empty positions in box measurements, and distinguish a failed team copy from a successfully sent customer email. |
| Generated documents | Actually write the commercial invoice PDF; it previously returned without building it. Use decimal currency calculations, include requested notes, repeat table headers across pages, fit the receiving table within the page, and preserve label descriptions. Stage all three documents before publishing them so invalid inputs do not overwrite existing output files. |
| Scanner | Correct session encoding/expiry checks and defer database connections until needed. Retry failed connections. Validate capture data and paginate attachment responses. Release camera streams reliably, isolate scanner instances and photo decoding, release temporary resources, preserve document aspect ratios, and accept valid shorter carrier barcodes. |
| Interface and startup | Preserve structured item values and entered box measurements, group orders by customer and PO, match edits by actual row ID, search invoice numbers, clear stale editors when users change, and display actionable errors. Fix dependency probes and stale hardcoded Outlook launch paths. Reuse an existing RMS instance rather than killing an arbitrary process on port 5001. |

The existing uncommitted edits in `static/app.js` were retained. The three supplied Excel workbooks and existing environment credentials were not changed.

## Local data recovery

Both existing queue files were invalid JSON, ending at an unfinished `created_at` value. The complete preceding fields were recovered, without guessing timestamps or other unwritten metadata.

| File | Recovery | Untouched original |
| --- | --- | --- |
| `pending_orders_local.json` | One pending-order record is readable again. | `pending_orders_local.json.corrupt-backup-66217d1e70694da5ae91faaaf89a6984` |
| `warehouse_notifications.json` | One notification record is readable again. | `warehouse_notifications.json.corrupt-backup-69cd6d14dac04d9e8e9a37206d00b89b` |

The original backups remain beside the recovered files. Runtime queues and backups are ignored by Git. `repair_local_data.py` documents and tests this narrowly scoped recovery; ordinary application saves do not guess how to repair damaged data.

## Verification

**96 automated tests passed.**

| Check | Result |
| --- | --- |
| Existing Python tests | 30 passed |
| New Python regressions | 42 passed |
| Desktop interface tests | 14 passed |
| Scanner API, authentication and media tests | 10 passed |
| Python/JavaScript syntax and macOS launcher syntax | Passed |
| Scanner TypeScript and ESLint | Passed; no lint errors or warnings |
| Scanner production build | Passed on Next.js 16.2.9 |
| Browser verification with disposable data | Shipping and receiving first-tracking saves succeeded. Completed records locked. Accounting fields remained editable while operational fields were disabled. Separate receivable and payable values persisted after switching screens. |
| Shipping email popup | Verified cancellation produces no delivery requests. Edited recipients, subject and message reached exactly one simulated customer delivery and one team copy only after confirmation. No real emails were sent. |

Regression coverage includes two independent processes updating the same workbook, stale-row conflicts, failed saves preserving original bytes, attachment retention on Excel failure, attachment retries, revisions without duplicate rows, offline status reconciliation, malformed uploads, address preservation, timestamp recovery, Outlook failure checkpoints, and multi-page invoices containing all items.

All automated workbook/file mutations used disposable fixtures. Email and cloud services were mocked; the browser preview had outbound integrations disabled and used sample orders. The temporary preview was stopped after verification.

To rerun the automated checks:

```text
python -m unittest -v test_app test_regressions
node --test test_frontend.cjs

# From qr-scanner-app:
npm test
npm run lint
npm run build
```

The Python tests use the supplied local workbook, template, PDF and email fixtures. Those confidential/example assets should remain available locally when running the suite.

## Before using the changes on the client's Windows machines

1. Close running copies, update all desktop installations together, and update the companion scanner. Include the new Python helper modules and install the updated requirements.
2. Select the intended Z-drive workbook and restart once to confirm that the full path is retained. Test simultaneous edits on a **copy** of the shared workbook from two Windows machines. Verify both separate-row saves and a same-row conflict, plus the message shown when Excel holds the file open.
3. Run Outlook sync under the client's logged-in Windows/Outlook profile. Check one real GE/Jord attachment, a repeated attachment, and recovery after temporarily losing shared-drive access. Review `outlook_sync.log`.
4. Link a real scanner photo and receiving PDF to that test workbook. Open the saved links from another user's machine and confirm the expected shared folders. Scanner folder defaults remain `Z:/shipping_captures` and `Z:/receiving_captures`; the existing PO archive folder structure is preserved. `PHOTO_UPLOAD_DIR` configures the older manual-photo endpoint when used.
5. Verify Mailgun delivery with an approved test recipient. No customer or team emails were sent during this audit.
6. Review historical accounting entries if the old shared invoice/payment columns were used for payables: their values were preserved, and new vendor columns now keep payables separate.

Real Windows Outlook COM, mapped-drive permissions, SMB locking, physical mobile cameras and live email/cloud delivery could not be exercised in this macOS workspace. The tests and browser checks establish the behavior available here; the Windows checks above complete deployment verification.

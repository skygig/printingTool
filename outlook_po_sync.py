"""
RMS ODM - Outlook PO Ingestion & Sync Service
Monitors Outlook for GE and Jord customer RFQ/PO emails:
- Filters for emails received in the LAST 2 MINUTES (fast, 0-backlog scanning)
- Extracts PO PDF attachments
- Validates PO numbers (filters out non-PO reports like PUDN, bogus headers like 'Date' or 'rt')
- Archives documents into:
    - GE:   Z:\\RMS Orders\\GE\\<po>\\attachements
    - Jord: Z:\\RMS Orders\\Jord\\<po>\\pdfs
- Upserts into MongoDB scanner_db.pending_orders + local fallback (resilient to SSL/network drops)
- Marked for review by sales / raj in the Order Entry 'Pending Orders' section
"""

import os
import re
import sys
import json
import shutil
import tempfile
import hashlib
from datetime import datetime, timedelta, timezone
import pymongo
from storage import locked, read_json, write_json, update_json, file_lock
from order_utils import (safe_path_component, record_timestamp,
                         compare_purchase_orders)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 1. Load environment variables
def load_dotenv():
    env_path = os.path.join(BASE_DIR, '.env')
    if os.path.exists(env_path):
        try:
            with open(env_path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith('#'):
                        continue
                    if '=' in line:
                        k, v = line.split('=', 1)
                        os.environ.setdefault(k.strip(), v.strip().strip('"\''))
        except Exception as e:
            print(f"Error loading .env: {e}")

load_dotenv()

MONGODB_URI = os.environ.get('MONGODB_URI')
RMS_ORDERS_BASE_DIR = os.environ.get('RMS_ORDERS_BASE_DIR', r'Z:\RMS Orders')
LOCAL_PENDING_FILE = os.path.join(BASE_DIR, 'pending_orders_local.json')
SYNC_STATE_FILE = os.path.join(BASE_DIR, 'outlook_sync_state.json')

# Customer & internal domain recognition
INTERNAL_DOMAINS = ['rmsint.net']
GE_DOMAINS = ['gevernova.com', 'ge.com', 'geaerospace.com', 'geenergy.com']
JORD_DOMAINS = ['jordenergy.com.au', 'jord.com.au', 'jord.com']
TEST_EMAILS = [address.strip().lower() for address in os.environ.get('TEST_PO_EMAILS', '').split(',') if address.strip()]


def get_customer_from_sender(sender_email, sender_name='', subject=''):
    """
    Identifies expected customer based strictly on sender email domain.
    Internal RMS emails (e.g. accounting@rmsint.net, sales@rmsint.net) are explicitly rejected
    to prevent internal PO confirmations / packing slips from being added as customer orders.
    """
    from email.utils import parseaddr
    sender_clean = parseaddr(str(sender_email or ''))[1].strip().lower()
    if sender_clean.count('@') != 1:
        return None
    domain = sender_clean.rsplit('@', 1)[1]
    def matches(domains):
        return any(domain == expected or domain.endswith('.' + expected) for expected in domains)

    # 1. Reject internal RMS communications
    if matches(INTERNAL_DOMAINS):
        return 'IGNORE_INTERNAL'

    # 2. Check customer domains
    if matches(GE_DOMAINS):
        return 'GE'
    if matches(JORD_DOMAINS):
        return 'Jord'

    # 3. Check configured test emails
    clean_test = [t.strip().lower() for t in TEST_EMAILS if t.strip()]
    if sender_clean in clean_test:
        return 'TEST'

    return None

# Non-PO automated system notifications to ignore
IGNORED_SUBJECT_KEYWORDS = [
    'pudn report', 'remittance advice', 'shipment status', 'tracking notification',
    'delivery notice', 'automatic reply', 'out of office', 'undeliverable', 'statement of account'
]

# Invalid tokens that should never be treated as a PO number
INVALID_PO_VALUES = {
    'date', 'rt', 'report', 'number', 'none', 'null', 'po', 'order', 'unknown',
    'invoice', 'page', 'quote', 'shipment', 'status', 'clarification', 'rfq',
    'id', 'item', 'items', 'part', 'vendor', 'buyer'
}


def is_valid_po_number(po_str):
    """
    Validates that a PO number is a legitimate purchase order identifier
    and not a false-positive regex match from a table header or automated email.
    """
    if not po_str:
        return False
    clean = str(po_str).strip()
    clean_lower = clean.lower()

    if clean_lower in INVALID_PO_VALUES:
        return False
    if len(clean) < 4:
        return False
    # A real PO must contain at least one digit
    if not any(c.isdigit() for c in clean):
        return False
    try:
        safe_path_component(clean)
    except ValueError:
        return False
    return True


MONGO_CLIENT = None

def get_mongo_db():
    """
    Safely initializes and caches a MongoDB client connection pool with short timeout.
    """
    global MONGO_CLIENT
    if not MONGODB_URI:
        return None
    if MONGO_CLIENT is not None:
        try:
            return MONGO_CLIENT[os.environ.get('MONGODB_DB', 'scanner_db')]
        except Exception:
            MONGO_CLIENT = None

    try:
        kwargs = {
            'serverSelectionTimeoutMS': 10000,
            'connectTimeoutMS': 10000,
            'socketTimeoutMS': 10000
        }
        try:
            import certifi
            kwargs['tlsCAFile'] = certifi.where()
        except Exception:
            pass

        MONGO_CLIENT = pymongo.MongoClient(MONGODB_URI, **kwargs)
        return MONGO_CLIENT[os.environ.get('MONGODB_DB', 'scanner_db')]
    except Exception as e:
        print(f"[WARNING] MongoDB connection failed: {e}")
        return None


def get_target_storage_dir(customer, po_number, base_dir=None):
    """
    Returns exact directory for saving the PO PDF:
    - GE:   Z:\\RMS Orders\\GE\\<po>\\attachements
    - Jord: Z:\\RMS Orders\\Jord\\<po>\\pdfs
    """
    base = base_dir or RMS_ORDERS_BASE_DIR
    cust_norm = str(customer or '').strip().lower()
    folder_cust = 'GE' if 'ge' in cust_norm else 'Jord'
    subfolder = 'attachements' if folder_cust == 'GE' else 'pdfs'
    return os.path.join(base, folder_cust, safe_path_component(po_number), subfolder)


@locked(lambda *args, **kwargs: LOCAL_PENDING_FILE)
def save_pending_order_record(record, db=None):
    po_number = str(record['_id'])
    saved_local = saved_mongo = False
    try:
        update_json(LOCAL_PENDING_FILE, lambda orders: orders.__setitem__(po_number, record))
        saved_local = True
    except Exception as exc:
        print(f'[ERROR] Could not save pending PO locally: {exc}')
    if db is None:
        db = get_mongo_db()
    if db is not None:
        try:
            db['pending_orders'].replace_one({'_id': po_number}, record, upsert=True)
            saved_mongo = True
        except Exception as exc:
            print(f'[WARNING] Could not save pending PO to MongoDB: {exc}')
    return saved_local or saved_mongo


@locked(lambda *args, **kwargs: LOCAL_PENDING_FILE)

def process_po_pdf(pdf_path, email_metadata=None, base_storage_dir=None, db=None, expected_customer=None):
    """
    Core processor for a PO PDF attachment:
    1. Validates that the PDF matches the expected customer PO format (GE or Jord)
    2. Ensures the document is not an RMS internal document (packing slip, internal PO, CI, tax cert)
    3. Extracts PO details and verifies len(items) > 0
    4. Archives file to Z:\\RMS Orders\\<Customer>\\<PO>\\...
    5. Upserts to pending_orders (MongoDB + local fallback)
    """
    from po_extractor import (
        extract_pdf_texts, is_rms_internal_document,
        is_ge_po_format, is_jord_po_format,
        extract_ge_po, extract_jord_po, extract_and_sync_po
    )

    if not os.path.exists(pdf_path):
        print(f"[ERROR] PDF file does not exist: {pdf_path}")
        return None

    filename = os.path.basename(pdf_path)

    # 1. Extract text and check for RMS internal documents
    try:
        full_text, full_layout, layout_pages = extract_pdf_texts(pdf_path)
    except Exception as e:
        print(f"[ERROR] Failed extracting text from {filename}: {e}")
        return None

    is_rms, rms_reason = is_rms_internal_document(full_text, full_layout)
    if is_rms:
        print(f"[SKIP] Attachment '{filename}' rejected: {rms_reason} (not a customer PO).")
        return None

    # 2. Validate against expected customer PO format
    target_customer = expected_customer
    data = None
    customer = None

    if target_customer == 'GE':
        is_valid, reason = is_ge_po_format(full_text, full_layout)
        if not is_valid:
            print(f"[SKIP] Attachment '{filename}' does not match GE PO sample format: {reason}.")
            return None
        data = extract_ge_po(full_text, full_layout, layout_pages)
        customer = 'GE'
    elif target_customer in ['Jord', 'Jords']:
        is_valid, reason = is_jord_po_format(full_text, full_layout)
        if not is_valid:
            print(f"[SKIP] Attachment '{filename}' does not match Jord PO sample format: {reason}.")
            return None
        data = extract_jord_po(full_text, full_layout, layout_pages)
        customer = 'Jord'
    elif target_customer in ['TEST', None]:
        # For test emails or direct calls: check GE first, then Jord
        is_ge, ge_reason = is_ge_po_format(full_text, full_layout)
        if is_ge:
            data = extract_ge_po(full_text, full_layout, layout_pages)
            customer = 'GE'
        else:
            is_jord, jord_reason = is_jord_po_format(full_text, full_layout)
            if is_jord:
                data = extract_jord_po(full_text, full_layout, layout_pages)
                customer = 'Jord'
            else:
                print(f"[SKIP] Attachment '{filename}' does not match GE ({ge_reason}) or Jord ({jord_reason}) PO format.")
                return None
    else:
        print(f"[SKIP] Unrecognized customer '{target_customer}' for attachment '{filename}'.")
        return None

    po_num = str(data.get('customer_po') or '').strip()
    items = data.get('items', [])

    # 3. Validate that we have a real PO number extracted from the document
    if not is_valid_po_number(po_num):
        print(f"[SKIP] Attachment '{filename}' has invalid or missing PO number '{po_num}'.")
        return None

    # 4. CRITICAL: Strictly require len(items) > 0
    if len(items) == 0:
        print(f"[SKIP] Attachment '{filename}' listed 0 items (len(items) > 0 required for pending orders).")
        return None

    print(f"[INFO] Verified valid {customer} PO: #{po_num} | Items: {len(items)} from '{filename}'")

    with open(pdf_path, 'rb') as source:
        content_hash = hashlib.sha256(source.read()).hexdigest()
    existing_record = None
    if db is None:
        db = get_mongo_db()
    if db is not None:
        try:
            existing_record = db['pending_orders'].find_one({'_id': po_num})
        except Exception as exc:
            print(f'[WARNING] Could not check the previous MongoDB PO: {exc}')
    local = read_json(LOCAL_PENDING_FILE).get(po_num)
    if local and (not existing_record or record_timestamp(local) >= record_timestamp(existing_record)):
        existing_record = local
    if existing_record:
        if existing_record.get('content_hash') == content_hash or not compare_purchase_orders(existing_record, data)[0]:
            print(f'[SKIP] PO #{po_num} was already processed; keeping its current status.')
            return existing_record

    target_folder = get_target_storage_dir(customer, po_num, base_dir=base_storage_dir)
    os.makedirs(target_folder, exist_ok=True)
    original_dest = os.path.join(target_folder, safe_path_component(filename))
    already_on_disk = os.path.isfile(original_dest)
    dest_path = original_dest
    if already_on_disk:
        stem, extension = os.path.splitext(filename)
        dest_path = os.path.join(target_folder, f'{stem}_rev_{content_hash[:16]}{extension}')
    # A missing shared drive must leave the email available for retry, rather
    # than enqueue a PO whose archived document does not exist.
    if os.path.abspath(pdf_path) != os.path.abspath(dest_path):
        shutil.copy2(pdf_path, dest_path)
    print(f'[SUCCESS] Saved PO document to: {dest_path}')
    previous_version = None
    if existing_record and existing_record.get('status') in ('pending', 'updated') and existing_record.get('previous_version'):
        previous_version = existing_record['previous_version']
    elif existing_record:
        previous_version = {
            'customer': existing_record.get('customer'),
            'customer_po': existing_record.get('customer_po'),
            'received_date': existing_record.get('received_date'),
            'need_by_date': existing_record.get('need_by_date'),
            'customer_contact': existing_record.get('customer_contact'),
            'ship_to': existing_record.get('ship_to'),
            'notes': existing_record.get('notes'),
            'items': existing_record.get('items', []),
            'pdf_filename': existing_record.get('pdf_filename'),
            'pdf_path': existing_record.get('pdf_path'),
            'updated_at': str(existing_record.get('updated_at') or '')
        }
    elif already_on_disk and os.path.exists(original_dest):
        try:
            prev_extracted = extract_and_sync_po(original_dest)
            if prev_extracted and prev_extracted.get('items'):
                previous_version = {
                    'customer': prev_extracted.get('customer') or customer,
                    'customer_po': prev_extracted.get('customer_po') or po_num,
                    'received_date': prev_extracted.get('received_date') or '',
                    'need_by_date': prev_extracted.get('need_by_date') or '',
                    'customer_contact': prev_extracted.get('customer_contact') or '',
                    'ship_to': prev_extracted.get('ship_to') or '',
                    'notes': prev_extracted.get('notes') or '',
                    'items': prev_extracted.get('items', []),
                    'pdf_filename': os.path.basename(original_dest),
                    'pdf_path': original_dest,
                    'updated_at': str(datetime.fromtimestamp(os.path.getmtime(original_dest)))
                }
        except Exception as e:
            print(f"[WARNING] Could not parse existing disk file as previous_version: {e}")

    is_update = (previous_version is not None) or (existing_record is not None)
    now = datetime.now(timezone.utc)

    record = {
        '_id': po_num,
        'customer': customer,
        'customer_po': po_num,
        'status': 'updated' if is_update else 'pending',
        'content_hash': content_hash,
        'is_updated': is_update,
        'previous_version': previous_version,
        'received_date': data.get('received_date') or datetime.now().strftime('%m/%d/%Y'),
        'need_by_date': data.get('need_by_date') or '',
        'customer_contact': data.get('customer_contact') or '',
        'ship_to': data.get('ship_to') or '',
        'notes': data.get('notes') or '',
        'items': items,
        'pdf_filename': os.path.basename(dest_path),
        'pdf_path': dest_path,
        'email_metadata': email_metadata or {},
        'created_at': (existing_record or {}).get('created_at') or now,
        'updated_at': now
    }

    if is_update:
        print(f"[UPDATE] PO #{po_num} already existed! Updated record with latest items & quantities.")
    else:
        print(f"[INSERT] New PO #{po_num} registered in pending orders.")

    if not save_pending_order_record(record, db=db):
        raise OSError('The purchase order could not be saved. The email must be retried.')
    return record


def get_sender_smtp_address(message):
    """
    Extracts the clean SMTP email address from an Outlook MailItem,
    handling Exchange DN addresses, Office 365, and direct SMTP.
    """
    try:
        if getattr(message, 'SenderEmailType', '') == 'SMTP':
            return (message.SenderEmailAddress or '').strip().lower()

        # Try MAPI PropertyAccessor PR_SMTP_ADDRESS (0x5D01001F)
        try:
            prop = "http://schemas.microsoft.com/mapi/proptag/0x5D01001F"
            smtp = message.PropertyAccessor.GetProperty(prop)
            if smtp and '@' in smtp:
                return smtp.strip().lower()
        except Exception:
            pass

        # Try ExchangeUser object
        try:
            sender = message.Sender
            if sender:
                ex_user = sender.GetExchangeUser()
                if ex_user and ex_user.PrimarySmtpAddress:
                    return ex_user.PrimarySmtpAddress.strip().lower()
        except Exception:
            pass

        return (getattr(message, 'SenderEmailAddress', '') or '').strip().lower()
    except Exception:
        return ""


@locked(lambda *args, **kwargs: SYNC_STATE_FILE)
def scan_outlook_desktop_inbox(folder_name=None, lookback_minutes=2, mark_read=True, unread_only=False, base_storage_dir=None):
    """
    Connects to Windows Desktop Outlook via Python COM (win32com.client)
    and scans ONLY messages received in the last `lookback_minutes`.
    Stops immediately when encountering older emails (0-backlog, completes in <1s).
    """
    try:
        import win32com.client
    except ImportError:
        print("[ERROR] 'pywin32' is not installed. Run: pip install pywin32")
        return

    print("[INFO] Connecting to Windows Desktop Outlook via COM...")
    try:
        outlook = win32com.client.Dispatch("Outlook.Application")
        namespace = outlook.GetNamespace("MAPI")
        inbox = namespace.GetDefaultFolder(6)  # 6 = olFolderInbox
        if folder_name:
            inbox = inbox.Folders[folder_name]
    except Exception as e:
        print(f"[ERROR] Could not access Outlook MAPI: {e}")
        return

    messages = inbox.Items
    sorted_newest = False
    try:
        # Sort newest first so we can break early
        messages.Sort("[ReceivedTime]", True)
        sorted_newest = True
    except Exception:
        pass

    if lookback_minutes is not None and lookback_minutes <= 0:
        raise ValueError('The Outlook lookback must be greater than zero.')
    # Keep a separate successful checkpoint for each mailbox/folder.
    folder_key = str(getattr(inbox, 'EntryID', '') or folder_name or 'Inbox')
    def save_checkpoint(value):
        def change(state):
            state.setdefault('folders', {})[folder_key] = value.isoformat()
        update_json(SYNC_STATE_FILE, change)

    # Give a 30-second grace window to prevent boundary misses (e.g. 2.5 minutes)
    scan_started = datetime.now()
    cutoff_dt = scan_started - timedelta(minutes=lookback_minutes, seconds=30) if lookback_minutes is not None else None
    if cutoff_dt is not None:
        state = read_json(SYNC_STATE_FILE)
        try:
            previous = state.get('folders', {}).get(folder_key) or (state.get('last_success', '') if not folder_name else '')
            last_success = datetime.fromisoformat(previous)
            cutoff_dt = min(cutoff_dt, last_success - timedelta(seconds=30))
        except ValueError:
            save_checkpoint(cutoff_dt)
    print(f'[INFO] Scanning emails since: {cutoff_dt or "all unread messages"}')

    db = get_mongo_db()
    total_processed = 0
    scanned_count = 0
    had_errors = False

    with tempfile.TemporaryDirectory() as tmp_dir:
        for message in messages:
            scanned_count += 1
            try:
                # 1. Check ReceivedTime - STOP early if older than cutoff
                rec_time = getattr(message, 'ReceivedTime', None)
                if rec_time is not None and cutoff_dt is not None:
                    try:
                        rec_dt = datetime(
                            rec_time.year, rec_time.month, rec_time.day,
                            rec_time.hour, rec_time.minute, rec_time.second
                        )
                        if getattr(rec_time, 'tzinfo', None) is not None:
                            rec_dt = rec_time.astimezone().replace(tzinfo=None)
                        if rec_dt < cutoff_dt:
                            # Messages are sorted newest first; once older, we are done!
                            if sorted_newest:
                                break
                            continue
                    except Exception:
                        pass

                if unread_only and not getattr(message, 'UnRead', False):
                    continue
                if 'RMS-PO-Processed' in str(getattr(message, 'Categories', '') or ''):
                    continue

                sender_email = get_sender_smtp_address(message)
                sender_name = str(getattr(message, 'SenderName', '') or '').strip()
                subject = str(getattr(message, 'Subject', '') or '').strip()

                # Skip automated system notifications (PUDN reports, tracking notices, etc.)
                if any(ign in subject.lower() for ign in IGNORED_SUBJECT_KEYWORDS):
                    continue

                cust_type = get_customer_from_sender(sender_email, sender_name, subject)
                if cust_type == 'IGNORE_INTERNAL':
                    continue
                if not cust_type:
                    continue

                if cust_type == 'TEST':
                    print(f"[TEST] Processing test email from: {sender_email} | Subject: '{subject}'")
                else:
                    print(f"[INFO] Processing {cust_type} customer email: '{subject}' from {sender_email}")

                attachments = getattr(message, 'Attachments', None)
                if not attachments or attachments.Count == 0:
                    continue

                email_meta = {
                    'from': f"{sender_name} <{sender_email}>",
                    'subject': subject,
                    'date': str(rec_time or datetime.now()),
                    'source': 'outlook_desktop'
                }

                po_found_for_msg = False
                for att in attachments:
                    att_name = att.FileName
                    if att_name.lower().endswith('.pdf'):
                        temp_att_path = os.path.join(tmp_dir, safe_path_component(att_name.replace('\\', '/').rsplit('/', 1)[-1]))
                        att.SaveAsFile(temp_att_path)

                        result = process_po_pdf(
                            temp_att_path,
                            email_metadata=email_meta,
                            db=db,
                            expected_customer=cust_type,
                            base_storage_dir=base_storage_dir
                        )
                        if result:
                            po_found_for_msg = True
                            total_processed += 1

                if po_found_for_msg and mark_read:
                    try:
                        message.UnRead = False
                        cats = message.Categories or ""
                        if "RMS-PO-Processed" not in cats:
                            message.Categories = (cats + "; RMS-PO-Processed").strip("; ")
                            message.Save()
                    except Exception:
                        pass

            except Exception as msg_err:
                had_errors = True
                print(f"[ERROR] Error processing message: {msg_err}")

    if not had_errors and cutoff_dt is not None:
        save_checkpoint(scan_started)

    print(f"[INFO] Scan complete. Checked {scanned_count} recent message(s). {total_processed} purchase order(s) processed.")


def process_eml_file(eml_path, base_storage_dir=None, db=None):
    """
    Parses a saved .eml message file (useful for testing or manual imports).
    """
    import email
    print(f"\n[EML] Processing message file: {eml_path}")
    with open(eml_path, 'rb') as f:
        msg = email.message_from_binary_file(f)

    sender = msg.get('From', '')
    subject = msg.get('Subject', '')
    date_header = msg.get('Date', '')

    cust_type = get_customer_from_sender(sender, subject=subject)
    if cust_type in ('IGNORE_INTERNAL', None):
        print(f"[SKIP] Ignoring unrecognized or internal sender: {eml_path}")
        return False

    if any(keyword in subject.lower() for keyword in IGNORED_SUBJECT_KEYWORDS):
        return False

    email_meta = {
        'from': sender,
        'subject': subject,
        'date': date_header,
        'source': 'eml'
    }

    processed_any = False
    with tempfile.TemporaryDirectory() as tmp_dir:
        for part in msg.walk():
            filename = part.get_filename()
            if filename and filename.lower().endswith('.pdf'):
                tmp_file = os.path.join(tmp_dir, safe_path_component(filename.replace('\\', '/').rsplit('/', 1)[-1]))
                with open(tmp_file, 'wb') as pf:
                    pf.write(part.get_payload(decode=True))

                res = process_po_pdf(
                    tmp_file,
                    email_metadata=email_meta,
                    base_storage_dir=base_storage_dir,
                    db=db,
                    expected_customer=cust_type
                )
                if res:
                    processed_any = True

    return processed_any


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description="RMS ODM - Outlook PO Ingestion & Sync Service")
    parser.add_argument('--eml', type=str, help="Process a specific .eml email file")
    parser.add_argument('--folder', type=str, default=None, help="Specific Outlook folder name (defaults to Inbox)")
    parser.add_argument('--minutes', type=float, default=2.0, help="Scan only emails received in the last N minutes (default: 2)")
    parser.add_argument('--all', action='store_true', help="Scan all unread emails without 2-minute time filter")
    parser.add_argument('--base-dir', type=str, default=None, help="Override base storage directory")

    args = parser.parse_args()

    if args.eml:
        process_eml_file(args.eml, base_storage_dir=args.base_dir)
    else:
        if sys.platform == 'win32':
            scan_outlook_desktop_inbox(folder_name=args.folder,
                                      lookback_minutes=None if args.all else args.minutes,
                                      unread_only=args.all, base_storage_dir=args.base_dir)
        else:
            print('[INFO] Outlook desktop sync requires Windows. Use --eml to import a saved message explicitly.')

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
from datetime import datetime, timedelta, timezone
import pymongo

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
                        os.environ[k.strip()] = v.strip()
        except Exception as e:
            print(f"Error loading .env: {e}")

load_dotenv()

MONGODB_URI = os.environ.get('MONGODB_URI')
RMS_ORDERS_BASE_DIR = os.environ.get('RMS_ORDERS_BASE_DIR', r'Z:\RMS Orders')
LOCAL_PENDING_FILE = os.path.join(BASE_DIR, 'pending_orders_local.json')

# Customer & internal domain recognition
INTERNAL_DOMAINS = ['rmsint.net']
GE_DOMAINS = ['gevernova.com', 'ge.com', 'geaerospace.com', 'geenergy.com']
JORD_DOMAINS = ['jordenergy.com.au', 'jord.com.au', 'jord.com']
TEST_EMAILS = ['developer.akash8@gmail.com']


def get_customer_from_sender(sender_email, sender_name='', subject=''):
    """
    Identifies expected customer based strictly on sender email domain.
    Internal RMS emails (e.g. accounting@rmsint.net, sales@rmsint.net) are explicitly rejected
    to prevent internal PO confirmations / packing slips from being added as customer orders.
    """
    sender_clean = str(sender_email or '').strip().lower()

    # 1. Reject internal RMS communications
    if any(sender_clean.endswith('@' + d) or ('@' + d) in sender_clean for d in INTERNAL_DOMAINS):
        return 'IGNORE_INTERNAL'

    # 2. Check customer domains
    if any(d in sender_clean for d in GE_DOMAINS):
        return 'GE'
    if any(d in sender_clean for d in JORD_DOMAINS):
        return 'Jord'

    # 3. Check configured test emails
    clean_test = [t.strip().lower() for t in TEST_EMAILS if t.strip()]
    if any(t in sender_clean for t in clean_test):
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
            return MONGO_CLIENT['scanner_db']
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
        return MONGO_CLIENT['scanner_db']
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
    return os.path.join(base, folder_cust, str(po_number).strip(), subfolder)


def save_pending_order_record(record, db=None):
    """
    Persists a pending order record to MongoDB and to a local JSON file.
    Guarantees zero data loss even if MongoDB has SSL or network issues.
    """
    po_num = str(record['_id'])
    saved_mongo = False

    # 1. Try saving to MongoDB
    if db is None:
        db = get_mongo_db()

    if db is not None:
        try:
            coll = db['pending_orders']
            coll.replace_one({'_id': po_num}, record, upsert=True)
            saved_mongo = True
        except Exception as mongo_err:
            print(f"[WARNING] MongoDB write failed ({mongo_err}). Saved locally.")

    # 2. Always persist to local JSON fallback
    try:
        local_data = {}
        if os.path.exists(LOCAL_PENDING_FILE):
            try:
                with open(LOCAL_PENDING_FILE, 'r', encoding='utf-8') as f:
                    local_data = json.load(f)
            except Exception:
                local_data = {}

        serializable = dict(record)
        for k in ['created_at', 'updated_at']:
            val = serializable.get(k)
            if isinstance(val, datetime):
                serializable[k] = val.isoformat()

        local_data[po_num] = serializable

        with open(LOCAL_PENDING_FILE, 'w', encoding='utf-8') as f:
            json.dump(local_data, f, indent=2)
    except Exception as local_err:
        print(f"[ERROR] Could not write to local pending orders file: {local_err}")

    return saved_mongo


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
        extract_ge_po, extract_jord_po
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

    # Resolve target archive folder
    target_folder = get_target_storage_dir(customer, po_num, base_dir=base_storage_dir)
    try:
        os.makedirs(target_folder, exist_ok=True)
    except Exception as e:
        print(f"[WARNING] Could not create storage directory {target_folder}: {e}")
        fallback_base = os.path.join(BASE_DIR, 'Orders')
        target_folder = get_target_storage_dir(customer, po_num, base_dir=fallback_base)
        os.makedirs(target_folder, exist_ok=True)
        print(f"[INFO] Fallback directory used: {target_folder}")

    filename = os.path.basename(pdf_path)
    original_dest = os.path.join(target_folder, filename)
    already_on_disk = os.path.exists(original_dest)
    dest_path = original_dest
    if already_on_disk:
        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_name, ext = os.path.splitext(filename)
        dest_path = os.path.join(target_folder, f"{base_name}_rev_{timestamp_str}{ext}")

    try:
        shutil.copy2(pdf_path, dest_path)
        print(f"[SUCCESS] Saved PO document to: {dest_path}")
    except Exception as e:
        print(f"[ERROR] Failed copying PDF to target directory: {e}")

    # Check existing status and previous version from MongoDB or local file
    previous_version = None
    existing_record = None
    if db is None:
        db = get_mongo_db()
    if db is not None:
        try:
            existing_record = db['pending_orders'].find_one({'$or': [{'_id': po_num}, {'customer_po': po_num}]})
        except Exception:
            pass
    if not existing_record and os.path.exists(LOCAL_PENDING_FILE):
        try:
            with open(LOCAL_PENDING_FILE, 'r', encoding='utf-8') as f:
                loc_map = json.load(f)
                existing_record = loc_map.get(po_num)
        except Exception:
            pass

    if existing_record:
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
        'status': 'pending',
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
        'created_at': now,
        'updated_at': now
    }

    if is_update:
        print(f"[UPDATE] PO #{po_num} already existed! Updated record with latest items & quantities.")
    else:
        print(f"[INSERT] New PO #{po_num} registered in pending orders.")

    save_pending_order_record(record, db=db)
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


def scan_outlook_desktop_inbox(folder_name=None, lookback_minutes=2, mark_read=True):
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
    try:
        # Sort newest first so we can break early
        messages.Sort("[ReceivedTime]", True)
    except Exception:
        pass

    # Give a 30-second grace window to prevent boundary misses (e.g. 2.5 minutes)
    cutoff_dt = datetime.now() - timedelta(minutes=lookback_minutes, seconds=30)
    print(f"[INFO] Scanning emails received since: {cutoff_dt.strftime('%Y-%m-%d %H:%M:%S')} (Last {lookback_minutes} minutes)")

    db = get_mongo_db()
    total_processed = 0
    scanned_count = 0

    with tempfile.TemporaryDirectory() as tmp_dir:
        for message in messages:
            scanned_count += 1
            try:
                # 1. Check ReceivedTime - STOP early if older than cutoff
                rec_time = getattr(message, 'ReceivedTime', None)
                if rec_time is not None:
                    try:
                        rec_dt = datetime(
                            rec_time.year, rec_time.month, rec_time.day,
                            rec_time.hour, rec_time.minute, rec_time.second
                        )
                        if rec_dt < cutoff_dt:
                            # Messages are sorted newest first; once older, we are done!
                            break
                    except Exception:
                        pass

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
                        temp_att_path = os.path.join(tmp_dir, att_name)
                        att.SaveAsFile(temp_att_path)

                        result = process_po_pdf(
                            temp_att_path,
                            email_metadata=email_meta,
                            db=db,
                            expected_customer=cust_type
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
                print(f"[ERROR] Error processing message: {msg_err}")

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
    if cust_type == 'IGNORE_INTERNAL':
        print(f"[SKIP] Ignoring internal RMS email file: {eml_path}")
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
                tmp_file = os.path.join(tmp_dir, filename)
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
            lookback = 999999 if args.all else args.minutes
            scan_outlook_desktop_inbox(folder_name=args.folder, lookback_minutes=lookback)
        else:
            print("[INFO] Non-Windows OS detected. Testing with sample customer emails from repository...")
            sample_emls = [
                os.path.join(BASE_DIR, 'example-customer-emails', 'Price Confirmation – JEN2186_JEN2209 – Chevron Kilby E025 – Receptacle – RMS.eml'),
                os.path.join(BASE_DIR, 'example-customer-emails', 'PO Number_  42300302929.eml')
            ]
            for p in sample_emls:
                if os.path.exists(p):
                    process_eml_file(p, base_storage_dir=args.base_dir)

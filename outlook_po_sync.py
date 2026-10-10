"""
RMS ODM - Outlook PO Ingestion & Sync Service
Monitors Outlook for GE and Jord customer RFQ/PO emails:
- Extracts PO PDF attachments
- Extracts PO details (Customer, PO #, items, quantities, dates) using po_extractor
- Archives documents into:
    - GE:   Z:\\RMS Orders\\GE\\<po>\\attachements
    - Jord: Z:\\RMS Orders\\Jord\\<po>\\pdfs
- Upserts into MongoDB scanner_db.pending_orders
  (If PO already exists, updates items/quantities and marks is_updated=True)
- Marked for review by sales / raj in the Order Entry 'Pending Orders' section
"""

import os
import sys
import shutil
import tempfile
from datetime import datetime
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

# Customer domain recognition
GE_DOMAINS = ['gevernova.com', 'ge.com', 'geaerospace.com', 'geenergy.com']
JORD_DOMAINS = ['jordenergy.com.au', 'jord.com.au', 'jord.com']
TEST_EMAILS = ['developer.akash8@gmail.com']


def get_mongo_db():
    if not MONGODB_URI:
        print("[WARNING] MONGODB_URI not found in environment.")
        return None
    try:
        client = pymongo.MongoClient(MONGODB_URI, serverSelectionTimeoutMS=4000)
        return client['scanner_db']
    except Exception as e:
        print(f"[ERROR] MongoDB connection failed: {e}")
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


def process_po_pdf(pdf_path, email_metadata=None, base_storage_dir=None, db=None):
    """
    Core processor for a PO PDF attachment:
    1. Extracts PO details via po_extractor
    2. Identifies customer and PO number
    3. Archives file to Z:\\RMS Orders\\<Customer>\\<PO>\\...
    4. Upserts to MongoDB pending_orders (updates if already exists)
    """
    from po_extractor import extract_and_sync_po

    if not os.path.exists(pdf_path):
        print(f"[ERROR] PDF file does not exist: {pdf_path}")
        return None

    # Extract details
    try:
        data = extract_and_sync_po(pdf_path)
    except Exception as e:
        print(f"[ERROR] Failed extracting PO from {pdf_path}: {e}")
        return None

    customer = data.get('customer', 'UNKNOWN')
    po_num = str(data.get('customer_po') or '').strip()
    items = data.get('items', [])

    # Fallback customer from email metadata/subject if UNKNOWN
    if customer == 'UNKNOWN' and email_metadata:
        subj = (email_metadata.get('subject') or '').lower()
        if 'ge' in subj:
            customer = 'GE'
        elif 'jord' in subj:
            customer = 'Jord'

    # Fallback PO number from email subject if not detected in PDF
    if not po_num and email_metadata:
        import re
        subj = email_metadata.get('subject') or ''
        po_match = re.search(r'(?:PO\s*(?:Number|No\.?|#)?|Order\s*(?:No\.?|#)?)\s*[:#\-]?\s*([A-Za-z0-9\-]+)', subj, re.I)
        if po_match:
            po_num = po_match.group(1).strip()
            print(f"[INFO] Fallback: Extracted PO #{po_num} from email subject: '{subj}'")

    if not po_num:
        print(f"[SKIP] No PO number detected in {os.path.basename(pdf_path)}.")
        return None

    print(f"[INFO] Extracted PO: #{po_num} | Customer: {customer} | Items: {len(items)}")

    # Resolve target archive folder
    target_folder = get_target_storage_dir(customer, po_num, base_dir=base_storage_dir)
    try:
        os.makedirs(target_folder, exist_ok=True)
    except Exception as e:
        print(f"[WARNING] Could not create storage directory {target_folder}: {e}")
        # Fallback to local Orders directory if network drive Z: is unmounted or on non-Windows dev
        fallback_base = os.path.join(BASE_DIR, 'Orders')
        target_folder = get_target_storage_dir(customer, po_num, base_dir=fallback_base)
        os.makedirs(target_folder, exist_ok=True)
        print(f"[INFO] Fallback directory used: {target_folder}")

    filename = os.path.basename(pdf_path)
    dest_path = os.path.join(target_folder, filename)

    # Check if this exact file or PO already exists
    already_on_disk = os.path.exists(dest_path)
    if already_on_disk:
        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        base_name, ext = os.path.splitext(filename)
        dest_path = os.path.join(target_folder, f"{base_name}_rev_{timestamp_str}{ext}")

    try:
        shutil.copy2(pdf_path, dest_path)
        print(f"[SUCCESS] Saved PO document to: {dest_path}")
    except Exception as e:
        print(f"[ERROR] Failed copying PDF to target directory: {e}")

    # Upsert to MongoDB pending_orders
    if db is None:
        db = get_mongo_db()

    if db is not None:
        coll = db['pending_orders']
        existing = coll.find_one({'_id': po_num}) or coll.find_one({'customer_po': po_num})

        is_update = existing is not None
        now = datetime.utcnow()

        record = {
            '_id': po_num,
            'customer': customer,
            'customer_po': po_num,
            'status': 'pending',
            'is_updated': is_update,
            'received_date': data.get('received_date') or datetime.now().strftime('%m/%d/%Y'),
            'need_by_date': data.get('need_by_date') or '',
            'customer_contact': data.get('customer_contact') or '',
            'ship_to': data.get('ship_to') or '',
            'notes': data.get('notes') or '',
            'items': items,
            'pdf_filename': os.path.basename(dest_path),
            'pdf_path': dest_path,
            'email_metadata': email_metadata or {},
            'updated_at': now
        }

        if is_update:
            record['revision_count'] = existing.get('revision_count', 1) + 1
            print(f"[UPDATE] PO #{po_num} already existed in pending_orders! Updated with latest items & quantities.")
        else:
            record['created_at'] = now
            record['revision_count'] = 1
            print(f"[INSERT] New PO #{po_num} added to pending_orders.")

        coll.replace_one({'_id': po_num}, record, upsert=True)
        return record
    else:
        print("[WARNING] MongoDB not connected; pending order not stored in database.")
        return None


def process_eml_file(eml_path, base_storage_dir=None, db=None):
    """
    Parses a saved .eml message file (useful for testing or batch imports).
    """
    import email
    print(f"\n[EML] Processing message file: {eml_path}")
    with open(eml_path, 'rb') as f:
        msg = email.message_from_binary_file(f)

    sender = msg.get('From', '')
    subject = msg.get('Subject', '')
    date_header = msg.get('Date', '')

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

                res = process_po_pdf(tmp_file, email_metadata=email_meta, base_storage_dir=base_storage_dir, db=db)
                if res:
                    processed_any = True

    return processed_any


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


def scan_outlook_desktop_inbox(folder_name=None, unread_only=True, mark_read=True):
    """
    Connects to Windows Desktop Outlook via Python COM (win32com.client)
    and scans the Inbox (or a designated subfolder) for GE & Jord emails.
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
        # 6 = olFolderInbox
        inbox = namespace.GetDefaultFolder(6)
        if folder_name:
            inbox = inbox.Folders[folder_name]
    except Exception as e:
        print(f"[ERROR] Could not access Outlook MAPI: {e}")
        return

    messages = inbox.Items
    try:
        messages.Sort("[ReceivedTime]", True)
    except Exception:
        pass

    if unread_only:
        messages = messages.Restrict("[UnRead] = True")

    db = get_mongo_db()
    total_processed = 0

    print(f"[INFO] Scanning {messages.Count} messages...")
    with tempfile.TemporaryDirectory() as tmp_dir:
        for message in list(messages):
            try:
                sender_email = get_sender_smtp_address(message)
                sender_name = str(getattr(message, 'SenderName', '') or '').strip()
                subject = str(getattr(message, 'Subject', '') or '').strip()
                combined_sender = (sender_email + " " + sender_name).lower()
                clean_test_emails = [e.strip().lower() for e in TEST_EMAILS if e.strip()]

                # Check if sender matches GE, Jord, or Test emails
                is_ge = any(d in combined_sender for d in GE_DOMAINS) or 'ge' in subject.lower()
                is_jord = any(d in combined_sender for d in JORD_DOMAINS) or 'jord' in subject.lower()
                is_test = any(t in combined_sender or t == sender_email for t in clean_test_emails)

                if not (is_ge or is_jord or is_test):
                    continue

                if is_test:
                    print(f"[TEST] Processing test email from: {sender_email or combined_sender} | Subject: '{subject}'")

                attachments = message.Attachments
                if attachments.Count == 0:
                    continue

                email_meta = {
                    'from': f"{sender_name} <{sender_email}>",
                    'subject': subject,
                    'date': str(getattr(message, 'ReceivedTime', datetime.now())),
                    'source': 'outlook_desktop'
                }

                po_found_for_msg = False
                for att in attachments:
                    att_name = att.FileName
                    if att_name.lower().endswith('.pdf'):
                        temp_att_path = os.path.join(tmp_dir, att_name)
                        att.SaveAsFile(temp_att_path)

                        result = process_po_pdf(temp_att_path, email_metadata=email_meta, db=db)
                        if result:
                            po_found_for_msg = True
                            total_processed += 1

                if po_found_for_msg:
                    if mark_read:
                        message.UnRead = False
                    # Categorize message
                    try:
                        cats = message.Categories or ""
                        if "RMS-PO-Processed" not in cats:
                            message.Categories = (cats + "; RMS-PO-Processed").strip("; ")
                            message.Save()
                    except Exception:
                        pass

            except Exception as msg_err:
                print(f"[ERROR] Error processing Outlook message: {msg_err}")

    print(f"[INFO] Outlook scan complete. {total_processed} purchase orders processed.")


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description="RMS ODM - Outlook PO Ingestion & Sync Service")
    parser.add_argument('--eml', type=str, help="Process a specific .eml email file")
    parser.add_argument('--folder', type=str, default=None, help="Specific Outlook folder name (defaults to Inbox)")
    parser.add_argument('--all', action='store_true', help="Scan all emails (not just unread)")
    parser.add_argument('--base-dir', type=str, default=None, help="Override base storage directory")

    args = parser.parse_args()

    if args.eml:
        process_eml_file(args.eml, base_storage_dir=args.base_dir)
    else:
        if sys.platform == 'win32':
            scan_outlook_desktop_inbox(folder_name=args.folder, unread_only=not args.all)
        else:
            print("[INFO] Non-Windows OS detected. Windows COM only runs on Windows with Outlook.")
            print("[INFO] Testing with sample customer emails from repository...")
            sample_emls = [
                os.path.join(BASE_DIR, 'example-customer-emails', 'Price Confirmation – JEN2186_JEN2209 – Chevron Kilby E025 – Receptacle – RMS.eml'),
                os.path.join(BASE_DIR, 'example-customer-emails', 'PO Number_  42300302929.eml')
            ]
            for p in sample_emls:
                if os.path.exists(p):
                    process_eml_file(p, base_storage_dir=args.base_dir)

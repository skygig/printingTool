import os
import sys
import json
import re
import math
import openpyxl
import webbrowser
from threading import Timer, RLock
from flask import Flask, jsonify, request, send_from_directory, session, g
from werkzeug.utils import secure_filename

from docx_generator import generate_docx_labels
from pdf_generator import generate_printing_slip, generate_commercial_invoice, generate_warehouse_receiving_pdf
import help_guides_data
from po_extractor import extract_and_sync_po
from storage import (file_lock, locked, atomic_output, file_version, save_workbook,
                     read_json, write_json, update_json, json_default)
from order_utils import (compare_purchase_orders, customer_key, normalized,
                         record_timestamp, safe_path_component)

import pymongo
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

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
                        key, val = line.split('=', 1)
                        os.environ.setdefault(key.strip(), val.strip().strip('"\''))
        except Exception as e:
            print(f"Error loading env file: {e}")

load_dotenv()

app = Flask(__name__, static_folder='static', static_url_path='')
def _resolve_secret_key():
    """Session signing key.

    A constant checked into source would let anyone forge a session cookie, so
    the key comes from SECRET_KEY, or from a generated file kept beside the app
    (gitignored) so sessions still survive a restart.
    """
    env_key = os.environ.get('SECRET_KEY', '').strip()
    if env_key:
        return env_key
    key_path = os.path.join(BASE_DIR, '.secret_key')
    try:
        if os.path.exists(key_path):
            with open(key_path, 'r', encoding='utf-8') as f:
                stored = f.read().strip()
            if stored:
                return stored
        generated = os.urandom(32).hex()
        with open(key_path, 'w', encoding='utf-8') as f:
            f.write(generated)
        try:
            os.chmod(key_path, 0o600)
        except Exception:
            pass
        return generated
    except Exception as e:
        print(f"Could not persist session key ({e}); using an in-memory key.")
        return os.urandom(32)


app.secret_key = _resolve_secret_key()

# Load MONGODB_URI from environment
MONGODB_URI = os.environ.get('MONGODB_URI')

MONGO_CLIENT = None

def get_mongo_db():
    global MONGO_CLIENT
    if not MONGODB_URI:
        return None
    if MONGO_CLIENT is None:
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
        except Exception as e:
            print(f"MongoDB connection error: {e}")
            return None
    try:
        return MONGO_CLIENT[os.environ.get('MONGODB_DB', 'scanner_db')]
    except Exception as e:
        print(f"Error retrieving MongoDB scanner_db: {e}")
        return None

# User database configuration
USERS = {
    'raj': {'password': 'Plainfield1$', 'role': 'admin'},
    'sales': {'password': 'Rms12361$', 'role': 'admin'},
    'accounting': {'password': 'Acc12361$', 'role': 'employee'},
    'warehouse': {'password': 'Rhea12361$', 'role': 'employee'}
}

# Active workbook selection. File locks protect saves across app instances.
CURRENT_DB_NAME = None
CURRENT_DB_PATH = None
CURRENT_SHEET = None
EXCEL_SHEETS = []
CURRENT_HEADER_ROW = 1
DATABASE_SELECTION_LOCK = RLock()

CONFIG_PATH = os.path.join(BASE_DIR, "db_config.json")

VENDOR_ACCOUNTING_FIELDS = {
    'vendor_invoice_date': 'Vendor Invoice Date',
    'vendor_invoice_number': 'Vendor Invoice Number',
    'vendor_invoice_status': 'Vendor Invoice Status',
    'vendor_payment_type': 'Vendor Payment Type',
    'vendor_payment_reference': 'Vendor Payment Reference',
    'vendor_payment_date': 'Vendor Payment Date',
    'vendor_payment_mode': 'Vendor Payment Mode',
}
EXTRA_FIELDS = {**VENDOR_ACCOUNTING_FIELDS, 'item_amount': 'Item Amount',
                'backordered_qty': 'Backordered Qty',
                'inbound_charges': 'Inbound Shipping Charges',
                'shipping_charges': 'Ship out Charges'}

def detect_sheet_format(sheet, header_row_idx=1):
    """
    Detects whether the sheet follows the NEW_FORMAT (as in Formatted_Warehouse_Tracking_sheet_1.xlsx Main sheet)
    or OLD_FORMAT (the legacy 34-column layout).
    Returns (format_type, effective_header_row_idx).
    """
    try:
        max_c = min(sheet.max_column or 0, 45)
    except Exception:
        max_c = 40
        
    r1 = [str(sheet.cell(row=1, column=c).value or '').strip().lower() for c in range(1, max_c + 1)]
    r2 = [str(sheet.cell(row=2, column=c).value or '').strip().lower() for c in range(1, max_c + 1)]

    # 1. Row 1 has section headers (e.g. "Customer P.O", "RMS P.O", "WAREHOUSE Receiving")
    if any('customer p.o' in h for h in r1[:5]) and any('rms' in h for h in r1[8:15]):
        return 'NEW_FORMAT', 2
    # 2. Row 2 has the new format column header layout
    if len(r2) >= 14 and ('customer' in r2[1:3] and any('rms' in h for h in r2[10:14])):
        return 'NEW_FORMAT', 2
    # 3. If explicit header row > 1 was requested, inspect that row
    if header_row_idx and int(header_row_idx) > 1:
        rh = [str(sheet.cell(row=int(header_row_idx), column=c).value or '').strip().lower() for c in range(1, max_c + 1)]
        if len(rh) >= 14 and ('customer' in rh[1:3] and any('rms' in h for h in rh[10:14])):
            return 'NEW_FORMAT', int(header_row_idx)

    return 'OLD_FORMAT', max(1, int(header_row_idx or 1))


def load_db_config():
    global CURRENT_DB_NAME, CURRENT_DB_PATH, CURRENT_SHEET, EXCEL_SHEETS, CURRENT_HEADER_ROW
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
                config = json.load(f)
            
            filename = config.get('filename')
            if filename:
                # A mapped-drive selection must survive restarts. Keep an
                # unavailable shared path selected instead of using stale data.
                file_path = config.get('file_path') or os.path.join(BASE_DIR, filename)
                CURRENT_DB_NAME = filename
                CURRENT_DB_PATH = file_path
                CURRENT_SHEET = config.get('sheet_name')
                EXCEL_SHEETS = config.get('sheets', [])
                CURRENT_HEADER_ROW = max(1, int(config.get('header_row') or 1))
        except Exception as e:
            print(f"Error loading db_config.json: {e}")
            
    # Default fallback if config load fails or config doesn't exist
    if not CURRENT_DB_NAME or not CURRENT_DB_PATH:
        if os.path.exists(os.path.join(BASE_DIR, "Formatted_Warehouse_Tracking_sheet_1.xlsx")):
            CURRENT_DB_NAME = "Formatted_Warehouse_Tracking_sheet_1.xlsx"
            CURRENT_DB_PATH = os.path.join(BASE_DIR, CURRENT_DB_NAME)
            CURRENT_SHEET = "Main"
            CURRENT_HEADER_ROW = 2
        else:
            CURRENT_DB_NAME = "Warehouse_Tracking_sheet_1.xlsx"
            CURRENT_DB_PATH = os.path.join(BASE_DIR, CURRENT_DB_NAME)
            CURRENT_SHEET = "Main"
            CURRENT_HEADER_ROW = 1
        EXCEL_SHEETS = ["Main"]

    # Dynamically discover all sheets in the Excel workbook if file exists
    if CURRENT_DB_PATH and os.path.exists(CURRENT_DB_PATH):
        ext = os.path.splitext(CURRENT_DB_PATH)[1].lower()
        if ext in ['.xlsx', '.xls']:
            try:
                wb = openpyxl.load_workbook(CURRENT_DB_PATH, read_only=True)
                actual_sheets = wb.sheetnames
                if actual_sheets:
                    EXCEL_SHEETS = actual_sheets
                    if not CURRENT_SHEET or CURRENT_SHEET not in EXCEL_SHEETS:
                        CURRENT_SHEET = "Main" if "Main" in EXCEL_SHEETS else EXCEL_SHEETS[0]
                    if CURRENT_SHEET in wb.sheetnames:
                        sheet = wb[CURRENT_SHEET]
                        fmt, detected_h = detect_sheet_format(sheet, CURRENT_HEADER_ROW)
                        if fmt == 'NEW_FORMAT' and CURRENT_HEADER_ROW == 1:
                            CURRENT_HEADER_ROW = detected_h
                wb.close()
            except Exception as e:
                print(f"Error inspecting sheet names from {CURRENT_DB_PATH}: {e}")

    print(f"Loaded database configuration: {CURRENT_DB_NAME} (Sheet: {CURRENT_SHEET}, Header: {CURRENT_HEADER_ROW}, Sheets: {EXCEL_SHEETS})")


def save_db_config():
    try:
        config = {
            'filename': CURRENT_DB_NAME,
            'file_path': CURRENT_DB_PATH,
            'sheet_name': CURRENT_SHEET,
            'sheets': EXCEL_SHEETS,
            'header_row': CURRENT_HEADER_ROW
        }
        write_json(CONFIG_PATH, config)
        print(f"Saved database configuration to config file: {CURRENT_DB_NAME}")
    except Exception as e:
        print(f"Error saving db_config.json: {e}")

# Load configuration on startup
load_db_config()

CUSTOMERS_DATA_FILE = os.path.join(BASE_DIR, "customers_data.json")

TEMPLATE_DOCX_PATH = os.path.join(BASE_DIR, "GE Label - 42300276510.docx")
OUTPUTS_DIR = os.path.join(BASE_DIR, "Outputs")

# Ensure outputs directory exists
os.makedirs(OUTPUTS_DIR, exist_ok=True)


def calculate_record_hash(rec):
    keys = [
        'inbound_date', 'rms_po', 'part_received', 'vendor', 'promise_date',
        'inbound_notes', 'vendor_contact', 'received_date', 'inbound_carrier', 'inbound_tracking',
        'inbound_l', 'inbound_w', 'inbound_h', 'inbound_weight', 'inbound_charges',
        'outbound_date', 'customer', 'customer_po', 'rms_invoice', 'ship_to',
        'line_num', 'hs_code', 'shipped_date', 'invoice_status', 'outbound_l',
        'outbound_w', 'outbound_h', 'outbound_weight', 'outbound_carrier', 'outbound_tracking',
        'crating_charges', 'shipping_charges', 'customer_contact', 'outbound_notes',
        'no_of_boxes', 'photo', 'report',
        'payment_type', 'payment_reference', 'payment_date', 'payment_mode',
        'vendor_po'
    ]
    keys.extend(['customer_description', 'customer_qty', 'customer_promise_date',
                 'rms_line_num', 'rms_qty', 'part_no', 'manufacturer',
                 'receiving_notes', 'invoice_date', 'invoice_number',
                 'captures', 'receiving_documents'])
    keys.extend(k for k in EXTRA_FIELDS if k not in keys)
    content = json.dumps([rec.get(k, [] if k in ('captures', 'receiving_documents') else '')
                          for k in keys], ensure_ascii=False, sort_keys=True)
    import hashlib
    return hashlib.md5(content.encode('utf-8')).hexdigest()


def extra_columns(sheet, header):
    result = {}
    for col in range(1, sheet.max_column + 1):
        title = normalized(sheet.cell(row=header, column=col).value)
        for key, label in EXTRA_FIELDS.items():
            if title in (normalized(label), key):
                result[key] = col
    return result


def parse_captures(val):
    import re
    import ntpath
    if not val:
        return []
    text = str(val).strip()
    if text.startswith('='):
        matches = re.findall(r'HYPERLINK\(\s*"((?:""|[^"])*)"(?:\s*[,;]\s*"((?:""|[^"])*)")?\s*\)', text, re.I)
        return [{'path': path.replace('""', '"'),
                 'name': (name or ntpath.basename(path)).replace('""', '"')}
                for path, name in matches]
    paths = [part.strip() for part in text.split(',') if part.strip()]
    return [{'path': path if path.lower().startswith('file://') else excel_file_url(path),
             'name': ntpath.basename(path.rstrip('/\\'))} for path in paths]


def find_header_col(sheet, header_row_idx, needles):
    """Return the 1-based column index whose header matches any needle, else -1."""
    try:
        max_col = sheet.max_column or 0
    except Exception:
        return -1
    for c in range(1, max_col + 1):
        val = sheet.cell(row=header_row_idx, column=c).value
        h = str(val).strip().lower() if val is not None else ""
        if not h:
            continue
        # Vendor invoices/payments belong to Accounts Payable and must never
        # be mistaken for the legacy Accounts Receivable columns.
        if h.startswith(('vendor ', 'vendor_')) and not any(n.startswith('vendor') for n in needles):
            continue
        if any(n in h for n in needles):
            return c
    return -1


def read_cell_text(sheet, row_idx, col_idx):
    """Read one cell as the same normalized string parse_excel_database produces."""
    if col_idx is None or col_idx < 1:
        return ""
    val = sheet.cell(row=row_idx, column=col_idx).value
    if val is None:
        return ""
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    val_str = str(val)
    if val_str.endswith(" 00:00:00"):
        val_str = val_str[:-9]
    return val_str.strip()


def get_excel_row_record(sheet, row_idx, boxes_col_idx, photo_col_idx, report_col_idx, header_row_idx=1):
    fmt, effective_header_idx = detect_sheet_format(sheet, header_row_idx)

    no_of_boxes = ""
    if boxes_col_idx != -1 and boxes_col_idx <= sheet.max_column:
        no_of_boxes = read_cell_text(sheet, row_idx, boxes_col_idx)
        
    photo = ""
    if photo_col_idx != -1 and photo_col_idx <= sheet.max_column:
        val = sheet.cell(row=row_idx, column=photo_col_idx).value
        photo = str(val).strip() if val is not None else ""
        
    report = ""
    if report_col_idx != -1 and report_col_idx <= sheet.max_column:
        val = sheet.cell(row=row_idx, column=report_col_idx).value
        report = str(val).strip() if val is not None else ""

    if fmt == 'NEW_FORMAT':
        row = []
        for c in range(1, 41):
            val = sheet.cell(row=row_idx, column=c).value
            if val is None:
                row.append("")
            elif isinstance(val, float) and val.is_integer():
                row.append(str(int(val)))
            else:
                val_str = str(val)
                if val_str.endswith(" 00:00:00"):
                    val_str = val_str[:-9]
                row.append(val_str)

        if len(row) < 40:
            row = row + [""] * (40 - len(row))

        rec = {
            'inbound_date': row[10].strip().replace(" 00:00:00", ""),
            'rms_po': row[11].strip(),
            'part_received': row[13].strip() or row[4].strip(),
            'vendor': row[17].strip(),
            'promise_date': row[18].strip().replace(" 00:00:00", ""),
            'inbound_notes': row[19].strip(),
            'vendor_contact': row[20].strip(),
            'received_date': row[21].strip().replace(" 00:00:00", ""),
            'inbound_carrier': row[22].strip(),
            'inbound_tracking': row[23].strip(),
            'inbound_l': row[24].strip(),
            'inbound_w': row[25].strip(),
            'inbound_h': row[26].strip(),
            'inbound_weight': row[27].strip(),
            'inbound_charges': "",
            'outbound_date': row[0].strip().replace(" 00:00:00", ""),
            'customer': row[1].strip(),
            'customer_po': row[2].strip(),
            'rms_invoice': "",
            'ship_to': row[6].strip(),
            'line_num': row[3].strip() or row[12].strip(),
            'hs_code': row[8].strip(),
            'shipped_date': row[37].strip().replace(" 00:00:00", ""),
            'invoice_status': row[39].strip(),
            'outbound_l': row[29].strip(),
            'outbound_w': row[30].strip(),
            'outbound_h': row[31].strip(),
            'outbound_weight': row[32].strip(),
            'outbound_carrier': row[33].strip(),
            'outbound_tracking': row[34].strip(),
            'crating_charges': row[38].strip(),
            'shipping_charges': "",
            'customer_contact': row[7].strip() or row[35].strip(),
            'outbound_notes': row[36].strip(),
            'customer_description': row[4].strip(),
            'customer_qty': row[5].strip(),
            'customer_promise_date': row[9].strip().replace(" 00:00:00", ""),
            'rms_line_num': row[12].strip(),
            'rms_qty': row[14].strip(),
            'part_no': row[15].strip(),
            'manufacturer': row[16].strip(),
            'receiving_notes': row[28].strip(),
            'no_of_boxes': no_of_boxes,
            'photo': photo,
            'report': report,
        }
    else:
        row = []
        for c in range(1, 35):
            val = sheet.cell(row=row_idx, column=c).value
            if val is None:
                row.append("")
            elif isinstance(val, float) and val.is_integer():
                row.append(str(int(val)))
            else:
                val_str = str(val)
                if val_str.endswith(" 00:00:00"):
                    val_str = val_str[:-9]
                row.append(val_str)
                
        if len(row) < 34:
            row = row + [""] * (34 - len(row))

        rec = {
            'inbound_date': row[0].strip(),
            'rms_po': row[1].strip(),
            'part_received': row[2].strip(),
            'vendor': row[3].strip(),
            'promise_date': row[4].strip(),
            'inbound_notes': row[5].strip(),
            'vendor_contact': row[6].strip(),
            'received_date': row[7].strip(),
            'inbound_carrier': row[8].strip(),
            'inbound_tracking': row[9].strip(),
            'inbound_l': row[10].strip(),
            'inbound_w': row[11].strip(),
            'inbound_h': row[12].strip(),
            'inbound_weight': row[13].strip(),
            'inbound_charges': row[14].strip(),
            'outbound_date': row[15].strip().replace(" 00:00:00", ""),
            'customer': row[16].strip(),
            'customer_po': row[17].strip(),
            'rms_invoice': row[18].strip(),
            'ship_to': row[19].strip(),
            'line_num': row[20].strip(),
            'hs_code': row[21].strip(),
            'shipped_date': row[22].strip(),
            'invoice_status': row[23].strip(),
            'outbound_l': row[24].strip(),
            'outbound_w': row[25].strip(),
            'outbound_h': row[26].strip(),
            'outbound_weight': row[27].strip(),
            'outbound_carrier': row[28].strip(),
            'outbound_tracking': row[29].strip(),
            'crating_charges': row[30].strip(),
            'shipping_charges': row[31].strip(),
            'customer_contact': row[32].strip(),
            'outbound_notes': row[33].strip(),
            'no_of_boxes': no_of_boxes,
            'photo': photo,
            'report': report,
        }

    # Payment / invoice columns are part of the record hash, so they must be
    # read here too or the hash will never match the one handed to the client.
    for key, needles in (
        ('invoice_date', ('invoice date', 'invoice_date', 'inv date')),
        ('invoice_number', ('invoice number', 'invoice_number', 'invoice #', 'inv #')),
        ('payment_type', ("payment type", "payment_type", "pay type")),
        ('payment_reference', ("payment reference", "payment_reference", "payment ref", "payment_ref", "pay ref")),
        ('payment_date', ("payment date", "payment_date", "pay date")),
        ('payment_mode', ("payment mode", "payment_mode", "pay mode")),
        ('vendor_po', ("vendor p.o", "vendor po", "vendor_po")),
    ):
        col = find_header_col(sheet, effective_header_idx, needles)
        rec[key] = read_cell_text(sheet, row_idx, col) if col != -1 else ""

    if fmt == 'OLD_FORMAT' and not rec['invoice_number']:
        rec['invoice_number'] = rec['rms_invoice']
    for key, needles in (('captures', ('captures',)),
                         ('receiving_documents', ('receiving documents', 'receiving_documents'))):
        col = find_header_col(sheet, effective_header_idx, needles)
        rec[key] = parse_captures(read_cell_text(sheet, row_idx, col))
    for key in EXTRA_FIELDS:
        col = extra_columns(sheet, effective_header_idx).get(key)
        if col:
            rec[key] = read_cell_text(sheet, row_idx, col)
        else:
            rec.setdefault(key, '')

    return rec


def parse_excel_database(file_path, sheet_name=None, header_row=1):
    """
    Parses the warehouse tracking Excel sheet.
    Detects sheet format (new format with section headers or legacy 34-column layout)
    and maps columns accordingly.
    """
    records = []
    if not os.path.exists(file_path):
        print(f"Warning: Excel file not found at {file_path}")
        return records
        
    wb = None
    try:
        wb = openpyxl.load_workbook(file_path, read_only=True, data_only=False)
        if sheet_name and sheet_name not in wb.sheetnames:
            raise ValueError('The selected sheet no longer exists. Select a valid sheet before continuing.')
        sheet = wb[sheet_name] if sheet_name else wb.active
            
        fmt, effective_header = detect_sheet_format(sheet, header_row)
        
        row_iterator = sheet.iter_rows(values_only=True)
        h_idx = effective_header
        
        headers = None
        for _ in range(h_idx):
            try:
                headers = next(row_iterator)
            except StopIteration:
                break
                
        if not headers:
            return records
            
        headers_clean = [str(h).strip().lower() if h is not None else "" for h in headers]
        extra_idxs = {key: i for i, title in enumerate(headers_clean)
                      for key, label in EXTRA_FIELDS.items()
                      if title in (normalized(label), key)}
        boxes_idx = next((i for i, h in enumerate(headers_clean) if "boxes" in h or "no. of boxes" in h), -1)
        photo_idx = next((i for i, h in enumerate(headers_clean) if "photo" in h), -1)
        report_idx = next((i for i, h in enumerate(headers_clean) if "report" in h), -1)
        captures_idx = next((i for i, h in enumerate(headers_clean) if "captures" in h), -1)
        receiving_docs_idx = next((i for i, h in enumerate(headers_clean) if "receiving documents" in h or "receiving_documents" in h), -1)
        inv_date_idx = find_header_col(sheet, effective_header, ('invoice date', 'invoice_date', 'inv date')) - 1
        inv_num_idx = find_header_col(sheet, effective_header, ('invoice number', 'invoice_number', 'invoice #', 'inv #')) - 1
        pay_type_idx = find_header_col(sheet, effective_header, ('payment type', 'payment_type', 'pay type')) - 1
        pay_ref_idx = find_header_col(sheet, effective_header, ('payment reference', 'payment_reference', 'payment ref', 'payment_ref', 'pay ref')) - 1
        pay_date_idx = find_header_col(sheet, effective_header, ('payment date', 'payment_date', 'pay date')) - 1
        pay_mode_idx = find_header_col(sheet, effective_header, ('payment mode', 'payment_mode', 'pay mode')) - 1
        # find_header_col returns -1 for missing; array indexes use -1 too.
        inv_date_idx, inv_num_idx, pay_type_idx, pay_ref_idx, pay_date_idx, pay_mode_idx = (
            max(-1, i) for i in (inv_date_idx, inv_num_idx, pay_type_idx, pay_ref_idx, pay_date_idx, pay_mode_idx))
        vendor_po_idx = next((i for i, h in enumerate(headers_clean) if "vendor p.o" in h or "vendor po" in h or "vendor_po" in h), -1)
        
        consecutive_empty_count = 0
        
        # Iterate data rows starting after the header
        for idx, row_cells in enumerate(row_iterator):
            row = []
            for val in row_cells:
                if val is None:
                    row.append("")
                elif isinstance(val, float) and val.is_integer():
                    # Format float representing integers as integers (e.g. 9141.0 -> "9141")
                    row.append(str(int(val)))
                else:
                    # Convert cell value to clean string
                    val_str = str(val)
                    if val_str.endswith(" 00:00:00"):
                        val_str = val_str[:-9]
                    row.append(val_str)
                    
            if not row or all(cell.strip() == "" for cell in row):
                consecutive_empty_count += 1
                continue
                
            consecutive_empty_count = 0  # Reset counter for non-empty row
            
            # Skip rows containing "cancelled" (case-insensitive)
            if any(re.search(r'\b(?:order\s+(?:was\s+)?cancelled|customer\s+cancelled\s+(?:the\s+)?order)\b', cell, re.I)
                   or re.match(r'^\W*cancelled\b', cell, re.I) for cell in row):
                continue
                
            min_len = 40 if fmt == 'NEW_FORMAT' else 34
            max_len = max(min_len, boxes_idx + 1, photo_idx + 1, report_idx + 1, captures_idx + 1, receiving_docs_idx + 1, inv_date_idx + 1, inv_num_idx + 1, pay_type_idx + 1, pay_ref_idx + 1, pay_date_idx + 1, pay_mode_idx + 1, vendor_po_idx + 1)
            if len(row) < max_len:
                row = row + [""] * (max_len - len(row))
                
            if fmt == 'NEW_FORMAT':
                record = {
                    'row_id': idx + h_idx + 1, # Line number in sheet (1-indexed, starts at header_row + 1)
                    'inbound_date': row[10].strip().replace(" 00:00:00", ""),
                    'rms_po': row[11].strip(),
                    'part_received': row[13].strip() or row[4].strip(),
                    'vendor': row[17].strip(),
                    'promise_date': row[18].strip().replace(" 00:00:00", ""),
                    'inbound_notes': row[19].strip(),
                    'vendor_contact': row[20].strip(),
                    'received_date': row[21].strip().replace(" 00:00:00", ""),
                    'inbound_carrier': row[22].strip(),
                    'inbound_tracking': row[23].strip(),
                    'inbound_l': row[24].strip(),
                    'inbound_w': row[25].strip(),
                    'inbound_h': row[26].strip(),
                    'inbound_weight': row[27].strip(),
                    'inbound_charges': "",
                    'outbound_date': row[0].strip().replace(" 00:00:00", ""),
                    'customer': row[1].strip(),
                    'customer_po': row[2].strip(),
                    'rms_invoice': "",
                    'ship_to': row[6].strip(),
                    'line_num': row[3].strip() or row[12].strip(),
                    'hs_code': row[8].strip(),
                    'shipped_date': row[37].strip().replace(" 00:00:00", ""),
                    'invoice_status': row[39].strip(),
                    'outbound_l': row[29].strip(),
                    'outbound_w': row[30].strip(),
                    'outbound_h': row[31].strip(),
                    'outbound_weight': row[32].strip(),
                    'outbound_carrier': row[33].strip(),
                    'outbound_tracking': row[34].strip(),
                    'crating_charges': row[38].strip(),
                    'shipping_charges': "",
                    'customer_contact': row[7].strip() or row[35].strip(),
                    'outbound_notes': row[36].strip(),
                    # Additional fields present in new format
                    'customer_description': row[4].strip(),
                    'customer_qty': row[5].strip(),
                    'customer_promise_date': row[9].strip().replace(" 00:00:00", ""),
                    'rms_line_num': row[12].strip(),
                    'rms_qty': row[14].strip(),
                    'part_no': row[15].strip(),
                    'manufacturer': row[16].strip(),
                    'receiving_notes': row[28].strip(),
                    # Dynamic columns
                    'no_of_boxes': row[boxes_idx].strip() if boxes_idx != -1 else "",
                    'photo': row[photo_idx].strip() if photo_idx != -1 else "",
                    'report': row[report_idx].strip() if report_idx != -1 else "",
                    'captures': parse_captures(row[captures_idx]) if captures_idx != -1 else [],
                    'receiving_documents': parse_captures(row[receiving_docs_idx]) if receiving_docs_idx != -1 else [],
                    'invoice_date': row[inv_date_idx].strip() if inv_date_idx != -1 and len(row) > inv_date_idx else "",
                    'invoice_number': row[inv_num_idx].strip() if inv_num_idx != -1 and len(row) > inv_num_idx else "",
                    'payment_type': row[pay_type_idx].strip() if pay_type_idx != -1 and len(row) > pay_type_idx else "",
                    'payment_reference': row[pay_ref_idx].strip() if pay_ref_idx != -1 and len(row) > pay_ref_idx else "",
                    'payment_date': row[pay_date_idx].strip() if pay_date_idx != -1 and len(row) > pay_date_idx else "",
                    'payment_mode': row[pay_mode_idx].strip() if pay_mode_idx != -1 and len(row) > pay_mode_idx else "",
                    'vendor_po': row[vendor_po_idx].strip() if vendor_po_idx != -1 and len(row) > vendor_po_idx else "",
                }
            else:
                record = {
                    'row_id': idx + h_idx + 1, # Line number in sheet (1-indexed, starts at header_row + 1)
                    'inbound_date': row[0].strip(),
                    'rms_po': row[1].strip(),
                    'part_received': row[2].strip(),
                    'vendor': row[3].strip(),
                    'promise_date': row[4].strip(),
                    'inbound_notes': row[5].strip(),
                    'vendor_contact': row[6].strip(),
                    'received_date': row[7].strip(),
                    'inbound_carrier': row[8].strip(),
                    'inbound_tracking': row[9].strip(),
                    'inbound_l': row[10].strip(),
                    'inbound_w': row[11].strip(),
                    'inbound_h': row[12].strip(),
                    'inbound_weight': row[13].strip(),
                    'inbound_charges': row[14].strip(),
                    'outbound_date': row[15].strip().replace(" 00:00:00", ""),
                    'customer': row[16].strip(),
                    'customer_po': row[17].strip(),
                    'rms_invoice': row[18].strip(),
                    'ship_to': row[19].strip(),
                    'line_num': row[20].strip(),
                    'hs_code': row[21].strip(),
                    'shipped_date': row[22].strip(),
                    'invoice_status': row[23].strip(),
                    'outbound_l': row[24].strip(),
                    'outbound_w': row[25].strip(),
                    'outbound_h': row[26].strip(),
                    'outbound_weight': row[27].strip(),
                    'outbound_carrier': row[28].strip(),
                    'outbound_tracking': row[29].strip(),
                    'crating_charges': row[30].strip(),
                    'shipping_charges': row[31].strip(),
                    'customer_contact': row[32].strip(),
                    'outbound_notes': row[33].strip(),
                    'no_of_boxes': row[boxes_idx].strip() if boxes_idx != -1 else "",
                    'photo': row[photo_idx].strip() if photo_idx != -1 else "",
                    'report': row[report_idx].strip() if report_idx != -1 else "",
                    'captures': parse_captures(row[captures_idx]) if captures_idx != -1 else [],
                    'receiving_documents': parse_captures(row[receiving_docs_idx]) if receiving_docs_idx != -1 else [],
                    'invoice_date': row[inv_date_idx].strip() if inv_date_idx != -1 and len(row) > inv_date_idx else "",
                    'invoice_number': row[inv_num_idx].strip() if inv_num_idx != -1 and len(row) > inv_num_idx else row[18].strip(),
                    'payment_type': row[pay_type_idx].strip() if pay_type_idx != -1 and len(row) > pay_type_idx else "",
                    'payment_reference': row[pay_ref_idx].strip() if pay_ref_idx != -1 and len(row) > pay_ref_idx else "",
                    'payment_date': row[pay_date_idx].strip() if pay_date_idx != -1 and len(row) > pay_date_idx else "",
                    'payment_mode': row[pay_mode_idx].strip() if pay_mode_idx != -1 and len(row) > pay_mode_idx else "",
                    'vendor_po': row[vendor_po_idx].strip() if vendor_po_idx != -1 and len(row) > vendor_po_idx else "",
                }

            for key in EXTRA_FIELDS:
                col_idx = extra_idxs.get(key)
                if col_idx is not None and col_idx < len(row):
                    record[key] = row[col_idx].strip()
                else:
                    record.setdefault(key, '')
            record['row_hash'] = calculate_record_hash(record)
            
            if record['rms_po'] or record['customer_po'] or record['part_received']:
                records.append(record)
                
    except Exception as e:
        raise ValueError(f"Could not read Excel database: {e}") from e
    finally:
        if wb:
            wb.close()
            
    records.reverse()
    return records


def load_current_database():
    """Loads records from the active database file."""
    if not CURRENT_DB_PATH or not os.path.exists(CURRENT_DB_PATH):
        print(f"Warning: Database path does not exist: {CURRENT_DB_PATH}")
        return []
        
    ext = os.path.splitext(CURRENT_DB_PATH)[1].lower()
    if ext in ['.xlsx', '.xls']:
        return parse_excel_database(CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW)
    return []


@locked(lambda *args, **kwargs: CUSTOMERS_DATA_FILE)
def init_or_load_customers_data(force_resync=False):
    """
    Loads customer data from MongoDB collection 'customers' (scanner_db).
    Falls back to customers_data.json or Excel database parsing if MongoDB is unavailable.
    Keeps MongoDB and customers_data.json in sync.
    """
    db = get_mongo_db()
    data_map = read_json(CUSTOMERS_DATA_FILE)

    # 1. Try loading from MongoDB if available
    if db is not None and not force_resync:
        try:
            collection = db['customers']
            docs = list(collection.find({}))
            if docs:
                for doc in docs:
                    cust_name = doc.get('customer') or doc.get('_id')
                    if cust_name:
                        details = data_map.setdefault(cust_name, {'addresses': [], 'contacts': []})
                        for key in ('addresses', 'contacts'):
                            details[key] = list(dict.fromkeys(details.get(key, []) + doc.get(key, [])))
                # Update local JSON file cache
                try:
                    write_json(CUSTOMERS_DATA_FILE, data_map)
                except Exception as ex_json:
                    print(f"Error updating local customers_data.json cache: {ex_json}")
        except Exception as e:
            print(f"Error fetching customers from MongoDB: {e}")

    # 2. Try loading from local customers_data.json if file exists and not force_resync
    if not force_resync and os.path.exists(CUSTOMERS_DATA_FILE):
        try:
            with open(CUSTOMERS_DATA_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                if isinstance(data, dict) and data:
                    data_map = data
        except Exception as e:
            print(f"Error reading customers_data.json: {e}")

    # 3. If data_map is still empty (or force_resync is True), extract from Excel database
    if not data_map or force_resync:
        if CURRENT_DB_PATH and os.path.exists(CURRENT_DB_PATH):
            try:
                records = parse_excel_database(CURRENT_DB_PATH, sheet_name=CURRENT_SHEET, header_row=CURRENT_HEADER_ROW)
                for r in records:
                    cust = (r.get('customer') or '').strip()
                    addr = (r.get('ship_to') or '').strip()
                    contact = (r.get('customer_contact') or '').strip()

                    if not cust:
                        continue

                    if cust not in data_map:
                        data_map[cust] = {
                            'addresses': [],
                            'contacts': []
                        }

                    if addr and addr not in data_map[cust]['addresses']:
                        data_map[cust]['addresses'].append(addr)
                    if contact and contact not in data_map[cust]['contacts']:
                        data_map[cust]['contacts'].append(contact)
            except Exception as e:
                print(f"Error extracting customers from DB: {e}")

    # Save to local customers_data.json file
    try:
        write_json(CUSTOMERS_DATA_FILE, data_map)
        print(f"Saved customers data to {CUSTOMERS_DATA_FILE}")
    except Exception as e:
        print(f"Error writing customers_data.json: {e}")

    # Sync to MongoDB collection 'customers' if connected
    if db is not None and data_map:
        try:
            collection = db['customers']
            for cust_name, details in data_map.items():
                doc = {
                    '_id': cust_name,
                    'customer': cust_name,
                    'addresses': details.get('addresses', []),
                    'contacts': details.get('contacts', []),
                    'updatedAt': datetime.utcnow()
                }
                collection.update_one({'_id': cust_name}, {
                    '$set': {'customer': cust_name, 'updatedAt': doc['updatedAt']},
                    '$addToSet': {'addresses': {'$each': doc['addresses']},
                                  'contacts': {'$each': doc['contacts']}}}, upsert=True)
            print(f"Synced {len(data_map)} customers to MongoDB scanner_db.customers collection.")
        except Exception as e:
            print(f"Error syncing customers to MongoDB: {e}")

    return data_map

# Customer data is loaded on demand; importing this module must not contact
# external services or overwrite customer caches.


@app.route('/api/login', methods=['POST'])
def login():
    data = request.json or {}
    username = data.get('username')
    password = data.get('password')
    
    if not isinstance(username, str) or not isinstance(password, str) or not username or not password:
        return jsonify({'error': 'Username and password are required.'}), 400
        
    user = USERS.get(username)
    if user and user['password'] == password:
        session.clear()
        session['username'] = username
        session['role'] = user['role']
        return jsonify({
            'success': True,
            'username': username,
            'role': user['role']
        })
        
    return jsonify({'error': 'Invalid username or password.'}), 401


@app.route('/api/logout', methods=['POST', 'GET'])
def logout():
    session.clear()
    return jsonify({'success': True})


@app.route('/api/quick-login', methods=['POST'])
def quick_login():
    if os.environ.get('MODE', '').strip().upper() != 'BOSS':
        return jsonify({'error': 'Quick login is only allowed in BOSS mode.'}), 403
    
    data = request.json or {}
    username = data.get('username')
    if not isinstance(username, str) or username not in USERS:
        return jsonify({'error': 'Invalid username for quick login.'}), 400
        
    user = USERS[username]
    session['username'] = username
    session['role'] = user['role']
    return jsonify({
        'success': True,
        'username': username,
        'role': user['role']
    })


@app.route('/api/auth-status', methods=['GET'])
def auth_status():
    boss_mode = (os.environ.get('MODE', '').strip().upper() == 'BOSS')
    if 'username' in session:
        return jsonify({
            'authenticated': True,
            'username': session['username'],
            'role': session.get('role', 'employee'),
            'boss_mode': boss_mode
        })
    return jsonify({
        'authenticated': False,
        'boss_mode': boss_mode
    })


@app.before_request
def check_auth():
    if request.is_json and request.content_length and request.method in ('POST', 'PUT', 'PATCH'):
        if not isinstance(request.get_json(silent=True), dict):
            return jsonify({'error': 'The request must contain a JSON object.'}), 400
    # Exclude auth APIs
    if request.path.startswith('/api/') and request.path not in ['/api/login', '/api/quick-login', '/api/logout', '/api/auth-status', '/api/health']:
        username = session.get('username')
        if username not in USERS:
            return jsonify({'error': 'Unauthorized. Please log in.'}), 401
        session['role'] = USERS[username]['role']
            
        # Role-based restriction:
        # "admin: raj and sales, can access everything or all three section i.e. Shipping, Receiving and Order Entry"
        # "employee: accounting and warehousing, can only access Shipping and Receiving section"
        if request.path in ['/api/save-order', '/api/extract-po-pdf',
                            '/api/add-customer-data'] or request.path.startswith('/api/pending-orders'):
            role = session.get('role')
            if role != 'admin':
                return jsonify({'error': 'Forbidden. Only administrators can access this section.'}), 403
        if username == 'accounting' and request.path in (
            '/api/generate', '/api/send-email', '/api/shipping-email-preview', '/api/upload-photo',
            '/api/link-shipping-images', '/api/link-receiving-documents'):
            return jsonify({'error': 'Forbidden. Accounting can update invoice and payment details only.'}), 403
        if request.path in ('/api/warehouse/notifications/mark-all-read',) or (
                request.path.startswith('/api/warehouse/notifications/') and request.path.endswith('/read')):
            if username != 'warehouse' and session['role'] != 'admin':
                return jsonify({'error': 'Forbidden.'}), 403

        supplied_context = request.headers.get('X-Database-Context')
        uses_database = request.path in (
            '/api/records', '/api/db-status', '/api/pick-file', '/api/upload-database',
            '/api/load-sheet', '/api/save-order', '/api/update-records',
            '/api/link-shipping-images', '/api/link-receiving-documents',
        ) or request.path.startswith('/api/pending-orders')
        if uses_database:
            if not DATABASE_SELECTION_LOCK.acquire(timeout=10):
                return jsonify({'error': 'Another database operation is in progress. Please try again.'}), 409
            g.database_selection_locked = True
        if request.method in ('POST', 'DELETE') and supplied_context and request.path not in ('/api/load-sheet',):
            if supplied_context != database_context():
                return jsonify({'error': 'The selected database or sheet changed. Reload the database before saving.'}), 409


def database_context():
    import hashlib
    return hashlib.sha256(json.dumps([CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW]).encode()).hexdigest()


@app.route('/')
def index():
    return send_from_directory('static', 'index.html')


@app.route('/api/health')
def health():
    return jsonify({'application': 'rms-odm', 'status': 'ok'})


@app.after_request
def add_header(response):
    """Disable caching for development"""
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, post-check=0, pre-check=0, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '-1'
    if request.path in ('/api/records', '/api/load-sheet', '/api/upload-database') and response.status_code < 400:
        response.headers['X-Database-Context'] = database_context()
    return response


@app.teardown_request
def release_database_selection(error=None):
    if g.pop('database_selection_locked', False):
        DATABASE_SELECTION_LOCK.release()


@app.errorhandler(TimeoutError)
def file_busy(error):
    return jsonify({'error': str(error)}), 409


@app.errorhandler(json.JSONDecodeError)
def corrupt_local_data(error):
    return jsonify({'error': 'A local data file is damaged. Restore it from a valid backup before saving.'}), 503


@app.errorhandler(OSError)
def unavailable_file(error):
    return jsonify({'error': f'Could not access the data file: {error}'}), 503


@app.route('/api/records')
def get_records():
    try:
        if not CURRENT_DB_PATH or not os.path.isfile(CURRENT_DB_PATH):
            return jsonify({'error': 'The selected Excel database is unavailable. Check the shared drive.'}), 503
        with file_lock(CURRENT_DB_PATH):
            records = load_current_database()
        return jsonify(records)
    except (OSError, ValueError, TimeoutError) as exc:
        return jsonify({'error': str(exc)}), 503


@app.route('/api/db-status')
def get_db_status():
    global EXCEL_SHEETS, CURRENT_SHEET
    if CURRENT_DB_PATH and os.path.exists(CURRENT_DB_PATH):
        ext = os.path.splitext(CURRENT_DB_PATH)[1].lower()
        if ext in ['.xlsx', '.xls']:
            try:
                wb = openpyxl.load_workbook(CURRENT_DB_PATH, read_only=True)
                actual_sheets = wb.sheetnames
                wb.close()
                if actual_sheets:
                    EXCEL_SHEETS = actual_sheets
                    if CURRENT_SHEET and CURRENT_SHEET not in EXCEL_SHEETS:
                        return jsonify({'error': 'The selected sheet no longer exists. Select a valid sheet.'}), 409
            except Exception:
                pass
    return jsonify({
        'filename': CURRENT_DB_NAME,
        'sheet_name': CURRENT_SHEET,
        'sheets': EXCEL_SHEETS,
        'header_row': CURRENT_HEADER_ROW
    })


@app.route('/api/help-guides', methods=['GET'])
def get_help_guides():
    username = session.get('username')
    if not username:
        return jsonify({'error': 'Unauthorized. Please log in.'}), 401
    
    result = {}
    for guide_id, guide in help_guides_data.HELP_GUIDES.items():
        if guide_id == 'rms-scanner' or guide.get('owner') == username:
            # Only return available documentation for the currently logged-in user and shared scanner
            g_copy = dict(guide)
            g_copy['is_locked'] = False
            g_copy['is_current_user'] = (guide.get('owner') == username)
            result[guide_id] = g_copy
            
    return jsonify({
        'current_user': username,
        'guides': result
    })


@app.route('/api/help-guides/unlock', methods=['POST'])
def unlock_help_guide():
    username = session.get('username')
    if not username:
        return jsonify({'error': 'Unauthorized. Please log in.'}), 401
        
    data = request.json or {}
    guide_id = data.get('guide_id')
    password = data.get('password')
    
    if not guide_id or not password:
        return jsonify({'error': 'Guide ID and password are required.'}), 400
        
    guide = help_guides_data.HELP_GUIDES.get(guide_id)
    if not guide:
        return jsonify({'error': 'Guide not found.'}), 404
        
    owner = guide.get('owner')
    expected_password = USERS.get(owner, {}).get('password')
    if not expected_password or password != expected_password:
        return jsonify({'error': 'Incorrect password. Access denied.'}), 403
        
    g_copy = dict(guide)
    g_copy['is_locked'] = False
    g_copy['unlocked_via_credentials'] = True
    return jsonify({
        'success': True,
        'guide': g_copy
    })


@app.route('/api/user-guides/download/<guide_id>', methods=['GET'])
def download_user_guide(guide_id):
    username = session.get('username')
    if not username:
        return jsonify({'error': 'Unauthorized. Please log in.'}), 401
        
    guide = help_guides_data.HELP_GUIDES.get(guide_id)
    if not guide:
        return jsonify({'error': 'Guide not found.'}), 404
        
    owner = guide.get('owner')
    user_role = session.get('role', 'employee')
    # Guide download permission: owning user, or admin
    if owner != username and user_role != 'admin':
        return jsonify({'error': 'Forbidden. You are only authorized to download your own user guide.'}), 403
        
    pdf_filename = guide.get('pdf_filename')
    if not pdf_filename:
        return jsonify({'error': 'PDF document not available for this guide.'}), 404
        
    guides_dir = os.path.join(BASE_DIR, 'User Guides')
    file_path = os.path.join(guides_dir, pdf_filename)
    if not os.path.exists(file_path):
        return jsonify({'error': 'Guide file not found on disk.'}), 404
        
    return send_from_directory(guides_dir, pdf_filename, as_attachment=True)


@app.route('/api/pick-file', methods=['POST', 'GET'])
def pick_file():
    global CURRENT_DB_PATH, CURRENT_DB_NAME, CURRENT_SHEET, EXCEL_SHEETS, CURRENT_HEADER_ROW
    import platform
    import subprocess
    
    file_path = None
    system_os = platform.system()
    
    if system_os == 'Darwin':
        # macOS: Run AppleScript to open a native file dialog
        script = 'POSIX path of (choose file of type {"xlsx", "org.openxmlformats.spreadsheetml.sheet"} with prompt "Select Excel Database File")'
        try:
            proc = subprocess.run(['osascript', '-e', script], capture_output=True, text=True)
            if proc.returncode == 0:
                file_path = proc.stdout.strip()
        except Exception as e:
            print(f"Error opening macOS dialog: {e}")
            
    elif system_os == 'Windows':
        # Windows: Run PowerShell System.Windows.Forms dialog
        ps_script = (
            "[System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms') | Out-Null;"
            "$dialog = New-Object System.Windows.Forms.OpenFileDialog;"
            "$dialog.Filter = 'Excel Files (*.xlsx)|*.xlsx';"
            "$dialog.Title = 'Select Excel Database File';"
            "$res = $dialog.ShowDialog();"
            "if ($res -eq 'OK') { Write-Output $dialog.FileName }"
        )
        try:
            proc = subprocess.run(
                ['powershell', '-NoProfile', '-Command', ps_script],
                capture_output=True,
                text=True,
                creationflags=0x08000000 # CREATE_NO_WINDOW
            )
            if proc.returncode == 0:
                file_path = proc.stdout.strip()
        except Exception as e:
            print(f"Error opening Windows dialog: {e}")
            
    if not file_path:
        return jsonify({'cancelled': True})
        
    if not os.path.exists(file_path):
        return jsonify({'error': 'Selected file does not exist.'}), 400
        
    filename = os.path.basename(file_path)
    if os.path.splitext(filename)[1].lower() != '.xlsx':
        return jsonify({'error': 'Only .xlsx workbooks are supported. Save legacy .xls files as .xlsx in Excel first.'}), 400
    try:
        sheets, selected_sheet, header = activate_database(file_path, filename)
        return jsonify({'success': True, 'file_path': file_path, 'filename': filename,
                        'sheets': sheets, 'selected_sheet': selected_sheet, 'header_row': header})
    except Exception as exc:
        return jsonify({'error': f'Failed to read Excel file: {exc}'}), 400


def activate_database(file_path, filename):
    global CURRENT_DB_PATH, CURRENT_DB_NAME, CURRENT_SHEET, EXCEL_SHEETS, CURRENT_HEADER_ROW
    wb = openpyxl.load_workbook(file_path, read_only=True)
    try:
        sheets = wb.sheetnames
        if not sheets:
            raise ValueError('The workbook has no worksheets.')
        selected_sheet = 'Main' if 'Main' in sheets else sheets[0]
        _, header = detect_sheet_format(wb[selected_sheet], 1)
    finally:
        wb.close()
    # Publish the new selection only after the workbook has been validated.
    CURRENT_DB_PATH, CURRENT_DB_NAME = file_path, filename
    CURRENT_SHEET, EXCEL_SHEETS, CURRENT_HEADER_ROW = selected_sheet, sheets, header
    save_db_config()
    return sheets, selected_sheet, header


@app.route('/api/upload-database', methods=['POST'])
def upload_database():
    import tempfile
    file = request.files.get('file')
    if not file or not file.filename:
        return jsonify({'error': 'No selected file'}), 400
    filename = secure_filename(file.filename)
    if not filename or os.path.splitext(filename)[1].lower() != '.xlsx':
        return jsonify({'error': 'Unsupported file format. Please upload an Excel .xlsx workbook.'}), 400
    upload_root = os.path.join(BASE_DIR, 'Database_Uploads')
    os.makedirs(upload_root, exist_ok=True)
    directory = tempfile.mkdtemp(dir=upload_root)
    file_path = os.path.join(directory, filename)
    try:
        file.save(file_path)
        # Parse before activating: a bad upload cannot replace the current DB.
        wb = openpyxl.load_workbook(file_path, read_only=True)
        try:
            selected = 'Main' if 'Main' in wb.sheetnames else wb.sheetnames[0]
            _, header = detect_sheet_format(wb[selected], 1)
        finally:
            wb.close()
        records = parse_excel_database(file_path, selected, header)
        sheets, selected, header = activate_database(file_path, filename)
        return jsonify({'success': True, 'type': 'excel', 'filename': filename,
                        'sheets': sheets, 'selected_sheet': selected,
                        'header_row': header, 'records': records})
    except Exception as exc:
        import shutil
        shutil.rmtree(directory)
        return jsonify({'error': f'Failed to read Excel workbook: {exc}'}), 400


@app.route('/api/load-sheet', methods=['POST'])
@locked(lambda: CURRENT_DB_PATH)
def load_sheet():
    global CURRENT_SHEET, CURRENT_HEADER_ROW
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'error': 'No data provided'}), 400
    if not CURRENT_DB_PATH or not os.path.isfile(CURRENT_DB_PATH):
        return jsonify({'error': 'The selected database is unavailable. Check the shared drive.'}), 503
    try:
        sheet_name = data.get('sheet_name') or CURRENT_SHEET
        header_value = data.get('header_row')
        header = int(header_value) if header_value is not None else 1
        if isinstance(header_value, bool) or header < 1 or header > 1048576:
            raise ValueError('Header row must be a positive Excel row number.')
        wb = openpyxl.load_workbook(CURRENT_DB_PATH, read_only=True)
        try:
            if sheet_name not in wb.sheetnames:
                raise ValueError(f"Sheet '{sheet_name}' not found in workbook.")
            if header > wb[sheet_name].max_row:
                raise ValueError('Header row is beyond the end of this sheet.')
            _, header = detect_sheet_format(wb[sheet_name], header)
        finally:
            wb.close()
        records = parse_excel_database(CURRENT_DB_PATH, sheet_name, header)
        CURRENT_SHEET, CURRENT_HEADER_ROW = sheet_name, header
        save_db_config()
        return jsonify({'success': True, 'filename': CURRENT_DB_NAME, 'sheet_name': sheet_name,
                        'header_row': header, 'records': records})
    except (ValueError, TypeError) as exc:
        return jsonify({'error': str(exc)}), 400
    except OSError as exc:
        return jsonify({'error': str(exc)}), 503


@app.route('/api/customers-data', methods=['GET'])
def get_customers_data():
    customers = init_or_load_customers_data()
    return jsonify({'success': True, 'customers': customers})


@app.route('/api/add-customer-data', methods=['POST'])
@locked(lambda: CUSTOMERS_DATA_FILE)
def add_customer_data():
    data = request.json or {}
    cust = (data.get('customer') or '').strip()
    addr = (data.get('customer_address') or data.get('address') or data.get('ship_to') or '').strip()
    contact = (data.get('customer_contact') or data.get('contact') or '').strip()

    if not cust:
        return jsonify({'error': 'Customer name is required'}), 400

    customers = init_or_load_customers_data()

    if cust not in customers:
        customers[cust] = {
            'addresses': [],
            'contacts': []
        }

    if addr and addr not in customers[cust]['addresses']:
        customers[cust]['addresses'].append(addr)

    if contact and contact not in customers[cust]['contacts']:
        customers[cust]['contacts'].append(contact)

    try:
        write_json(CUSTOMERS_DATA_FILE, customers)
    except Exception as e:
        return jsonify({'error': f'Failed to update customers_data.json: {str(e)}'}), 500

    # Sync updated customer document to MongoDB collection 'customers'
    db = get_mongo_db()
    if db is not None:
        try:
            collection = db['customers']
            doc = {
                '_id': cust,
                'customer': cust,
                'addresses': customers[cust]['addresses'],
                'contacts': customers[cust]['contacts'],
                'updatedAt': datetime.utcnow()
            }
            collection.update_one({'_id': cust}, {
                '$set': {'customer': cust, 'updatedAt': doc['updatedAt']},
                '$addToSet': {'addresses': {'$each': doc['addresses']},
                              'contacts': {'$each': doc['contacts']}}}, upsert=True)
        except Exception as ex_mongo:
            print(f"Error updating MongoDB customer collection: {ex_mongo}")

    return jsonify({
        'success': True,
        'message': f'Customer details for "{cust}" updated successfully.',
        'customers': customers
    })


@app.route('/api/extract-po-pdf', methods=['POST'])
@locked(lambda: CUSTOMERS_DATA_FILE)
def extract_po_pdf():
    if session.get('role') != 'admin':
        return jsonify({'error': 'Forbidden. Only administrators can access this section.'}), 403

    pdf_file = request.files.get('file') or request.files.get('pdf')
    file_path = None
    if not pdf_file and request.is_json:
        file_path = (request.json or {}).get('file_path')

    if not pdf_file and not file_path:
        return jsonify({'error': 'No PDF file provided'}), 400

    try:
        cust_map = init_or_load_customers_data()
        input_target = pdf_file if pdf_file else file_path
        db = get_mongo_db()
        result = extract_and_sync_po(
            input_target,
            customers_data=cust_map,
            customers_data_file=CUSTOMERS_DATA_FILE,
            mongo_db=db
        )
        if not result.get('customer') or not result.get('items'):
            return jsonify({'error': 'No supported customer purchase order with line items could be extracted from this PDF.'}), 422
        return jsonify({
            'success': True,
            'customer': result.get('customer', ''),
            'customer_po': result.get('customer_po', ''),
            'received_date': result.get('received_date', ''),
            'need_by_date': result.get('need_by_date', ''),
            'customer_contact': result.get('customer_contact', ''),
            'ship_to': result.get('ship_to', ''),
            'notes': result.get('notes', ''),
            'items': result.get('items', []),
            'customers': cust_map,
            'contact_added': result.get('contact_added', False),
            'address_added': result.get('address_added', False)
        })
    except Exception as e:
        print(f"Error extracting PO PDF: {e}")
        return jsonify({'error': f"Failed to extract PO details: {str(e)}"}), 500



def set_excel_cell(sheet, row, column, value):
    if isinstance(value, str) and len(value) > 32767:
        raise ValueError('A value exceeds the Excel cell limit of 32,767 characters.')
    cell = sheet.cell(row=row, column=column)
    if cell.value == value:
        return cell
    cell.value = value
    if isinstance(value, str):
        cell.data_type = 's'
    return cell


@locked(lambda *args, **kwargs: CURRENT_DB_PATH)
def write_order_to_excel(data, revise_existing=False):
    """
    Writes order data and line items to the active Excel worksheet in CURRENT_DB_PATH,
    preserving all column mappings, date formats, and syncing customer contacts/addresses.
    Returns (True, success_message) or (False, error_message).
    """
    global CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW
    if not CURRENT_DB_PATH or not os.path.exists(CURRENT_DB_PATH):
        return False, 'No active database file loaded.'
    if not isinstance(data, dict) or not str(data.get('customer') or '').strip() or not str(data.get('customer_po') or '').strip():
        return False, 'Customer and customer PO are required.'

    items = data.get('items')
    if items is None:
        if not str(data.get('part_received') or '').strip():
            return False, 'At least one order item is required.'
        items = [{'line_num': data.get('line_num', '1'), 'part_received': data['part_received']}]
    if not isinstance(items, list) or not items or any(not isinstance(item, dict) for item in items):
        return False, 'Order items must be a non-empty list of objects.'
    items = [dict(item) for item in items]
    for item in items:
        for key, aliases in (('qty', ('quantity', 'customer_qty')), ('desc', ('description', 'part_desc')),
                             ('part_no', ('part_num', 'item_code'))):
            if item.get(key) is None or str(item[key]).strip() == '':
                item[key] = next((item[alias] for alias in aliases if item.get(alias) is not None), '')
    if any(not any(str(item.get(key) or '').strip() for key in ('desc', 'description', 'part_received', 'part_no', 'part_num', 'item_code')) for item in items):
        return False, 'Every order item needs a description or part number.'

    ext = os.path.splitext(CURRENT_DB_PATH)[1].lower()
    if ext not in ['.xlsx', '.xls']:
        return False, 'Unsupported file format for saving.'

    try:
        original_version = file_version(CURRENT_DB_PATH)
        wb = openpyxl.load_workbook(CURRENT_DB_PATH)
        if CURRENT_SHEET and CURRENT_SHEET not in wb.sheetnames:
            raise ValueError('The selected sheet no longer exists. Reload the database.')
        if not CURRENT_SHEET:
            sheet = wb.active
        else:
            sheet = wb[CURRENT_SHEET]

        fmt, effective_header_idx = detect_sheet_format(sheet, CURRENT_HEADER_ROW)

        def cast_val(val, is_numeric=False):
            if val is None:
                return None
            val_str = str(val).strip()
            if val_str == "":
                return None
            if not is_numeric:
                return val_str
            try:
                if val_str.isdigit():
                    return int(val_str)
                float_val = float(val_str)
                if float_val.is_integer():
                    return int(float_val)
                return float_val
            except ValueError:
                return val_str

        # Normal worksheets hold loaded cells sparsely. Avoid allocating cells
        # for every blank row in a heavily formatted workbook.
        content_rows = {row for (row, _), cell in sheet._cells.items()
                        if row > effective_header_idx and cell.value is not None and str(cell.value).strip()}
        last_content_row = max(content_rows, default=effective_header_idx)
        next_row = last_content_row + 1

        customer_col, po_col, line_col = (2, 3, 4) if fmt == 'NEW_FORMAT' else (17, 18, 21)
        existing_rows = {}
        for row_index in sorted(content_rows):
            if (normalized(read_cell_text(sheet, row_index, po_col)) == normalized(data.get('customer_po'))
                    and customer_key(read_cell_text(sheet, row_index, customer_col)) == customer_key(data.get('customer'))):
                existing_line = read_cell_text(sheet, row_index, line_col)
                if existing_line in existing_rows:
                    raise ValueError('This PO has duplicate line numbers in Excel. Correct them before applying a revision.')
                existing_rows[existing_line] = row_index
        if existing_rows and not revise_existing:
            return False, 'This customer PO already exists. Apply its pending revision instead of adding duplicate rows.'
        supplied_lines = [str(it.get('line_num') or i + 1).strip() for i, it in enumerate(items)]
        if len(supplied_lines) != len(set(supplied_lines)):
            return False, 'Order line numbers must be unique.'
        matched_rows = set()

        if fmt == 'NEW_FORMAT':
            numeric_cols = {6, 15, 25, 26, 27, 28, 30, 31, 32, 33, 39}
        else:
            numeric_cols = {11, 12, 13, 14, 15, 25, 26, 27, 28, 31, 32}

        vendor_po_col = None
        if any(str(it.get('vendor_po') or '').strip() for it in items):
            vendor_po_col = ensure_vendor_po_header_excel(sheet, effective_header_idx)

        for item_index, item in enumerate(items):
            line_num = supplied_lines[item_index]
            item_desc = str(item.get('desc') or item.get('rms_description') or item.get('part_received', '')).strip()
            part_received_legacy = str(item.get('part_received') or '').strip()
            if not part_received_legacy:
                part_received_legacy = ' '.join(filter(None, [
                    f"QTY {item.get('qty', item.get('quantity', '1'))}",
                    f"PN {item.get('part_no') or item.get('part_num') or item.get('item_code')}"
                    if item.get('part_no') or item.get('part_num') or item.get('item_code') else '',
                    str(item.get('desc') or item.get('description') or ''),
                ]))

            def field(key):
                v = data.get(key)
                return '' if v is None else str(v).strip()

            def item_field(key, fallback_key=None):
                v = item.get(key)
                if v is not None and str(v).strip() != '':
                    return str(v).strip()
                return field(fallback_key) if fallback_key else ''

            outbound_date_val = field('outbound_date') or field('date') or field('received_date')
            notes_val = field('outbound_notes') or field('notes')
            promise_date_val = field('promise_date') or field('need_by_date')

            if fmt == 'NEW_FORMAT':
                row_data = [
                    # Col 1: Customer PO Date (outbound_date)
                    outbound_date_val,
                    # Col 2: Customer
                    field('customer'),
                    # Col 3: Customer P.O
                    field('customer_po'),
                    # Col 4: Line #
                    line_num,
                    # Col 5: Description (Customer)
                    str(item.get('customer_description') or item.get('desc') or '').strip(),
                    # Col 6: QTY (Customer)
                    item_field('customer_qty') or item_field('qty'),
                    # Col 7: Ship To
                    field('ship_to'),
                    # Col 8: Customer contact
                    field('customer_contact'),
                    # Col 9: HS code
                    str(item.get('hs_code') or data.get('hs_code') or '').strip(),
                    # Col 10: Promise date (Customer)
                    str(item.get('customer_promise_date') or item.get('rms_need_by_date') or data.get('need_by_date') or '').strip(),
                    # Col 11: RMS P.O Date (inbound_date)
                    item_field('rms_order_date', 'inbound_date') or outbound_date_val,
                    # Col 12: RMS P.O
                    item_field('rms_po', 'rms_po'),
                    # Col 13: Line No. (RMS)
                    str(item.get('rms_line_num') or line_num or '').strip(),
                    # Col 14: Description (RMS / part_received)
                    item_desc,
                    # Col 15: QTY (RMS)
                    item_field('rms_qty') or item_field('qty'),
                    # Col 16: Part No.
                    str(item.get('part_no') or item.get('part_num') or '').strip(),
                    # Col 17: Manufacturer
                    str(item.get('manufacturer') or '').strip(),
                    # Col 18: Vendor
                    item_field('vendor', 'vendor'),
                    # Col 19: Promise date (RMS)
                    item_field('rms_need_by_date', 'promise_date') or promise_date_val,
                    # Col 20: Notes (RMS)
                    item_field('notes', 'inbound_notes') or notes_val,
                    # Col 21: Vendor Contact
                    field('vendor_contact'),
                    # Col 22: Recieved Date
                    field('warehouse_received_date'),
                    # Col 23: Carrier (Receiving)
                    field('inbound_carrier'),
                    # Col 24: Trackin/Pro# (Receiving)
                    field('inbound_tracking'),
                    # Col 25: L (Receiving)
                    field('inbound_l'),
                    # Col 26: W (Receiving)
                    field('inbound_w'),
                    # Col 27: H (Receiving)
                    field('inbound_h'),
                    # Col 28: Weight (Receiving)
                    field('inbound_weight'),
                    # Col 29: Notes (Receiving)
                    field('receiving_notes'),
                    # Col 30: L (Shipping)
                    field('outbound_l'),
                    # Col 31: W (Shipping)
                    field('outbound_w'),
                    # Col 32: H (Shipping)
                    field('outbound_h'),
                    # Col 33: Weight (Shipping)
                    field('outbound_weight'),
                    # Col 34: Carrier (Shipping)
                    field('outbound_carrier'),
                    # Col 35: Tracking/ Pro# (Shipping)
                    field('outbound_tracking'),
                    # Col 36: Customer contact (Shipping)
                    field('customer_contact'),
                    # Col 37: Notes (Shipping)
                    notes_val,
                    # Col 38: Shipped
                    field('shipped_date'),
                    # Col 39: Packaginging/ Handling charges
                    field('crating_charges'),
                    # Col 40: Invoice Status
                    field('invoice_status'),
                ]
            else:
                row_data = [
                    # Col A "Date"  -> the line's RMS Order Date
                    item_field('rms_order_date', 'inbound_date') or outbound_date_val,
                    # Col B "RMS P.O" -> the line's RMS P.O.
                    item_field('rms_po', 'rms_po'),
                    part_received_legacy,
                    item_field('vendor', 'vendor'),
                    # Col E "Promise date" -> the line's RMS Need by Date
                    item_field('rms_need_by_date', 'promise_date') or promise_date_val,
                    item_field('notes', 'inbound_notes') or notes_val,
                    field('vendor_contact'),
                    field('warehouse_received_date'),
                    field('inbound_carrier'),
                    field('inbound_tracking'),
                    field('inbound_l'),
                    field('inbound_w'),
                    field('inbound_h'),
                    field('inbound_weight'),
                    field('inbound_charges'),
                    outbound_date_val,
                    field('customer'),
                    field('customer_po'),
                    field('rms_invoice'),
                    field('ship_to'),
                    line_num,
                    str(item.get('hs_code') or data.get('hs_code') or '').strip(),
                    field('shipped_date'),
                    field('invoice_status'),
                    field('outbound_l'),
                    field('outbound_w'),
                    field('outbound_h'),
                    field('outbound_weight'),
                    field('outbound_carrier'),
                    field('outbound_tracking'),
                    field('crating_charges'),
                    field('shipping_charges'),
                    field('customer_contact'),
                    notes_val,
                ]

            target_row = existing_rows.get(line_num) if revise_existing else None
            if target_row is not None:
                matched_rows.add(target_row)
                # A customer revision updates the order section. Receiving,
                # shipping, payment, invoice and attachment cells stay intact.
                revision_cols = set(range(1, 11)) if fmt == 'NEW_FORMAT' else {3, 16, 17, 18, 20, 21, 22}
                for col_idx in revision_cols:
                    set_excel_cell(sheet, row=target_row, column=col_idx, value=cast_val(
                        row_data[col_idx - 1], is_numeric=col_idx in numeric_cols))
                for key, col in ({'rms_po': 12, 'vendor': 18, 'rms_order_date': 11,
                                  'rms_need_by_date': 19}.items() if fmt == 'NEW_FORMAT' else
                                 {'rms_po': 2, 'vendor': 4, 'rms_order_date': 1, 'rms_need_by_date': 5}.items()):
                    if item.get(key) is not None and str(item[key]).strip():
                        set_excel_cell(sheet, row=target_row, column=col, value=cast_val(item[key]))
                if vendor_po_col and item.get('vendor_po'):
                    set_excel_cell(sheet, row=target_row, column=vendor_po_col, value=cast_val(item['vendor_po']))
                status_col = find_header_col(sheet, effective_header_idx, ('order status',))
                if status_col != -1:
                    sheet.cell(row=target_row, column=status_col).value = None
                continue

            for col_idx, val in enumerate(row_data, 1):
                is_num = col_idx in numeric_cols
                set_excel_cell(sheet, row=next_row, column=col_idx, value=cast_val(val, is_numeric=is_num))

            if vendor_po_col:
                set_excel_cell(sheet, row=next_row, column=vendor_po_col,
                           value=cast_val(item.get('vendor_po')))

            next_row += 1

        removed_rows = set(existing_rows.values()) - matched_rows if revise_existing else set()
        for row_index in removed_rows:
            operational_cols = (22, 24, 35, 38, 40) if fmt == 'NEW_FORMAT' else (8, 10, 23, 24, 30)
            if any(read_cell_text(sheet, row_index, col) for col in operational_cols):
                raise ValueError('The revision removes a line that has receiving, shipping or invoice details. Review that line before accepting.')
        if removed_rows:
            status_col = find_header_col(sheet, effective_header_idx, ('order status',))
            if status_col == -1:
                status_col = sheet.max_column + 1
                set_excel_cell(sheet, row=effective_header_idx, column=status_col, value='Order Status')
            for row_index in removed_rows:
                set_excel_cell(sheet, row=row_index, column=status_col, value='Cancelled')

        try:
            save_workbook(wb, CURRENT_DB_PATH, original_version)
        except PermissionError:
            wb.close()
            filename = os.path.basename(CURRENT_DB_PATH) if CURRENT_DB_PATH else 'database'
            return False, f"The Excel file '{filename}' is currently open in another program (e.g. Microsoft Excel). Please close the file and try again."
        wb.close()

        try:
            sync_order_customer(data)
        except Exception as exc:
            print(f'Order saved; customer details could not be cached: {exc}')

        return True, 'Order saved successfully!'

    except Exception as e:
        print(f"Error writing order to excel: {e}")
        return False, str(e)
    finally:
        if 'wb' in locals():
            wb.close()


@locked(lambda *args, **kwargs: CUSTOMERS_DATA_FILE)
def sync_order_customer(data):
    customer = str(data.get('customer') or '').strip()
    if not customer:
        return
    customers = init_or_load_customers_data()
    details = customers.setdefault(customer, {'addresses': [], 'contacts': []})
    for key, source in (('addresses', 'ship_to'), ('contacts', 'customer_contact')):
        value = str(data.get(source) or '').strip()
        if value and value not in details[key]:
            details[key].append(value)
    write_json(CUSTOMERS_DATA_FILE, customers)
    db = get_mongo_db()
    if db is not None:
        db['customers'].update_one({'_id': customer}, {
            '$set': {'customer': customer, 'updatedAt': datetime.utcnow()},
            '$addToSet': {'addresses': {'$each': details['addresses']},
                          'contacts': {'$each': details['contacts']}}}, upsert=True)


RMS_ORDERS_BASE_DIR = os.environ.get('RMS_ORDERS_BASE_DIR', r'Z:\RMS Orders')

def get_target_storage_dir(customer, po_number, base_dir=None):
    r"""
    Resolves target storage path based on customer:
    - GE:   Z:\RMS Orders\GE\<po>\attachements
    - Jord: Z:\RMS Orders\Jord\<po>\pdfs
    """
    cust_norm = str(customer or '').strip().lower()
    folder_cust = 'GE' if 'ge' in cust_norm else 'Jord'
    subfolder = 'attachements' if folder_cust == 'GE' else 'pdfs'
    return os.path.join(base_dir or RMS_ORDERS_BASE_DIR, folder_cust, safe_path_component(po_number), subfolder)


@app.route('/api/save-order', methods=['POST'])
def save_order():
    if session.get('role') != 'admin':
        return jsonify({'error': 'Forbidden. Only administrators can access this section.'}), 403

    data = request.json
    if not data:
        return jsonify({'error': 'No data provided'}), 400

    success, msg = write_order_to_excel(data)
    if not success:
        status_code = 500 if 'currently open in another program' in msg or 'Error' in msg else 400
        return jsonify({'error': msg}), status_code

    # Automatically notify warehouse of newly entered order
    warning = None
    try:
        create_warehouse_notification(
            customer=data.get('customer'),
            customer_po=data.get('customer_po'),
            order_data=data,
            source='New Order Entry',
            created_by=session.get('username', 'admin')
        )
    except Exception as e:
        print(f"[WARNING] Failed to create warehouse notification on save-order: {e}")
        warning = 'The order was saved, but its warehouse notification could not be created. Check the notification data file.'

    return jsonify({'success': True, 'message': msg, **({'warning': warning} if warning else {})})


# ==============================================================================
# WAREHOUSE NOTIFICATIONS & ORDERS TO RECEIVE
# ==============================================================================
WAREHOUSE_NOTIFS_FILE = os.path.join(BASE_DIR, 'warehouse_notifications.json')

def load_warehouse_notifications(include_pending=False):
    merged = {}
    db = get_mongo_db()
    if db is not None:
        try:
            for doc in db['warehouse_notifications'].find({}):
                identity = str(doc.get('id') or doc.get('_id') or '')
                if identity:
                    doc['id'] = identity
                    merged[identity] = json_compatible(doc)
        except Exception as exc:
            print(f'[WARNING] Could not load warehouse notifications from MongoDB: {exc}')
    for item in read_json(WAREHOUSE_NOTIFS_FILE, list):
        identity = str(item.get('id') or item.get('_id') or '')
        if identity in merged:
            # Marking a notification read offline must survive reconnection.
            merged[identity]['read'] = bool(item.get('read') or merged[identity].get('read'))
        else:
            merged[identity] = item
    notifs = [item for key, item in merged.items()
              if key and not key.startswith(('notif_ge_seed', 'notif_jord_seed'))]
    if not include_pending:
        pending = {(customer_key(doc.get('customer')), normalized(doc.get('customer_po') or key))
                   for key, doc in pending_orders_map().items() if doc.get('status') in ('pending', 'updated')}
        notifs = [item for item in notifs
                  if (customer_key(item.get('customer')), normalized(item.get('customer_po'))) not in pending]
    notifs.sort(key=lambda item: str(item.get('timestamp') or ''), reverse=True)
    return notifs


def save_warehouse_notifications_to_disk(notifs):
    write_json(WAREHOUSE_NOTIFS_FILE, notifs)


@locked(lambda *args, **kwargs: WAREHOUSE_NOTIFS_FILE)
def create_warehouse_notification(customer, customer_po, order_data, source='Accepted Order', created_by='admin'):
    import uuid
    now = datetime.now()
    customer_display = str(customer or '').strip() or 'Customer'
    clean_order = json_compatible(order_data or {})
    notif_id = 'notif_' + uuid.uuid4().hex
    notification = {
        '_id': notif_id, 'id': notif_id, 'customer': customer_display,
        'customer_po': str(customer_po or clean_order.get('customer_po') or '').strip(),
        'title': f'New Order by {customer_display}',
        'time_str': 'at ' + now.strftime('%I:%M %p').lstrip('0').lower(),
        'timestamp': now.isoformat(), 'source': source, 'created_by': created_by,
        'read': False, 'items_count': len(clean_order.get('items') or []) or 1,
        'order_data': clean_order,
    }
    # Read the unfiltered list so pending revisions cannot erase older notices.
    notifs = load_warehouse_notifications(include_pending=True)
    notifs.insert(0, notification)
    save_warehouse_notifications_to_disk(notifs)
    db = get_mongo_db()
    if db is not None:
        try:
            db['warehouse_notifications'].insert_one(dict(notification))
        except Exception as exc:
            print(f'[WARNING] Warehouse notification saved locally: {exc}')
    return notification


def mark_notifications_read(notif_id=None):
    with file_lock(WAREHOUSE_NOTIFS_FILE):
        notifs = load_warehouse_notifications(include_pending=True)
        for item in notifs:
            if notif_id is None or str(item.get('id')) == str(notif_id):
                item['read'] = True
                item['read_at'] = datetime.utcnow().isoformat()
        save_warehouse_notifications_to_disk(notifs)
    db = get_mongo_db()
    if db is not None:
        try:
            query = {} if notif_id is None else {'$or': [{'id': notif_id}, {'_id': notif_id}]}
            db['warehouse_notifications'].update_many(query, {'$set': {'read': True}})
        except Exception as exc:
            print(f'[WARNING] Read status saved locally: {exc}')


@app.route('/api/warehouse/notifications', methods=['GET'])
def get_warehouse_notifications():
    if session.get('username') != 'warehouse':
        return jsonify({
            'success': True,
            'notifications': [],
            'unread_count': 0
        })
    try:
        notifs = load_warehouse_notifications()
        unread_count = sum(1 for n in notifs if not n.get('read', False))
        return jsonify({
            'success': True,
            'notifications': notifs,
            'unread_count': unread_count
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/warehouse/notifications/<notif_id>/read', methods=['POST'])
def mark_warehouse_notification_read(notif_id):
    mark_notifications_read(notif_id)
    return jsonify({'success': True})


@app.route('/api/warehouse/notifications/mark-all-read', methods=['POST'])
def mark_all_warehouse_notifications_read():
    mark_notifications_read()
    return jsonify({'success': True})


@app.route('/api/warehouse/orders/<target_id>/print-items', methods=['GET'])
def print_warehouse_order_items(target_id):
    """
    Generates and returns the Warehouse Receiving & Item Checklist PDF (without prices).
    Target ID can be notification ID or Customer PO.
    """
    try:
        notifs = load_warehouse_notifications()
        matched_notif = None
        for n in notifs:
            if str(n.get('id')) == str(target_id) or str(n.get('customer_po')) == str(target_id):
                matched_notif = n
                break

        order_data = None
        if matched_notif and matched_notif.get('order_data'):
            order_data = dict(matched_notif['order_data'])
            mark_notifications_read(matched_notif['id'])
        else:
            older = get_existing_po_record(target_id)
            if older:
                order_data = older
            else:
                order_data = {
                    'customer_po': target_id,
                    'customer': 'Customer',
                    'items': []
                }

        po_num = str(order_data.get('customer_po') or target_id).strip()
        clean_po = "".join(c for c in po_num if c.isalnum() or c in '-_') or "ORDER"
        pdf_filename = f"Warehouse_Receiving_{clean_po}.pdf"
        pdf_path = os.path.join(OUTPUTS_DIR, pdf_filename)

        # Generate the PDF without prices
        generate_warehouse_receiving_pdf(pdf_path, order_data)

        if not os.path.exists(pdf_path):
            return jsonify({'error': 'Failed to generate warehouse receiving PDF'}), 500

        as_attachment = (request.args.get('download') == '1')
        return send_from_directory(
            os.path.dirname(pdf_path),
            os.path.basename(pdf_path),
            mimetype='application/pdf',
            as_attachment=as_attachment
        )
    except Exception as e:
        print(f"Error in print_warehouse_order_items: {e}")
        return jsonify({'error': str(e)}), 500


LOCAL_PENDING_FILE = os.path.join(BASE_DIR, 'pending_orders_local.json')
PENDING_REVIEW_FIELDS = {
    'customer', 'customer_po', 'items', 'ship_to', 'customer_contact', 'received_date',
    'outbound_date', 'need_by_date', 'promise_date', 'notes', 'outbound_notes',
    'rms_po', 'inbound_date', 'vendor', 'vendor_contact', 'hs_code',
}

def load_local_pending_orders():
    return read_json(LOCAL_PENDING_FILE)


def save_local_pending_orders(data):
    write_json(LOCAL_PENDING_FILE, data)
    return True


def pending_orders_map():
    merged = {}
    db = get_mongo_db()
    if db is not None:
        try:
            for doc in db['pending_orders'].find({}):
                key = str(doc.get('customer_po') or doc.get('_id') or '')
                if key:
                    merged[key] = doc
        except Exception as exc:
            print(f'[WARNING] Could not read MongoDB pending orders: {exc}')
    for key, doc in load_local_pending_orders().items():
        identity = str(doc.get('customer_po') or doc.get('_id') or key)
        if identity not in merged or record_timestamp(doc) >= record_timestamp(merged[identity]):
            merged[identity] = doc
    return merged


def find_pending_order(po_id):
    for key, doc in pending_orders_map().items():
        if normalized(po_id) in (normalized(key), normalized(doc.get('_id'))):
            return doc
    return None


def json_compatible(value):
    return json.loads(json.dumps(value, default=json_default))


def set_pending_status(doc, status, approved=None):
    now = datetime.utcnow()
    user = session.get('username')
    update = {'status': status, 'updated_at': now,
              f'{status}_by': user, f'{status}_at': now}
    if approved is not None:
        update.update({key: approved[key] for key in PENDING_REVIEW_FIELDS if key in approved})
    po = str(doc.get('customer_po') or doc['_id'])
    def persist(local):
        key = next((k for k, item in local.items()
                    if str(item.get('customer_po') or item.get('_id') or k) == po), po)
        local[key] = {**doc, **update}
    update_json(LOCAL_PENDING_FILE, persist)
    db = get_mongo_db()
    if db is not None:
        try:
            db['pending_orders'].update_one({'_id': doc.get('_id', po)}, {'$set': update})
        except Exception as exc:
            print(f'[WARNING] Status saved locally; MongoDB update failed: {exc}')


def get_existing_po_record(po_id, doc=None, records=None):
    """
    Retrieves the older/existing version of a purchase order:
    1. From doc['previous_version'] if present (saved during sync when a revised PO arrived)
    2. From matching records in the loaded Excel database
    3. From previous PDF files on disk in the order storage directory
    Returns a normalized dictionary of the older PO version or None.
    """
    if doc and doc.get('previous_version') and isinstance(doc['previous_version'], dict):
        prev = dict(doc['previous_version'])
        prev['source'] = 'Previous PO Document'
        return prev

    clean_po = str(po_id or '').strip()
    clean_po_lower = clean_po.lower()
    if not clean_po_lower:
        return None

    # 2. Check active Excel tracking sheet
    try:
        if records is None:
            records = load_current_database()
        matching_rows = [r for r in records if str(r.get('customer_po') or '').strip().lower() == clean_po_lower
                         and (not doc or not doc.get('customer') or customer_key(r.get('customer')) == customer_key(doc.get('customer')))]
        matching_rows.sort(key=lambda r: r['row_id'])

        if matching_rows:
            items = []
            for idx, r in enumerate(matching_rows):
                part_no = str(r.get('part_no') or r.get('part_received') or '').strip()
                desc = str(r.get('customer_description') or r.get('part_received') or '').strip()
                qty = str(r.get('customer_qty') or r.get('rms_qty') or '1').strip()
                need_by = str(r.get('customer_promise_date') or r.get('promise_date') or '').strip()
                line_num = str(r.get('line_num') or r.get('rms_line_num') or (idx + 1)).strip()
                notes = str(r.get('receiving_notes') or r.get('inbound_notes') or r.get('outbound_notes') or '').strip()

                items.append({
                    'line_num': line_num,
                    'part_no': part_no,
                    'desc': desc,
                    'qty': qty,
                    'rms_need_by_date': need_by,
                    'need_by_date': need_by,
                    'notes': notes,
                    'vendor': r.get('vendor', ''),
                    'manufacturer': r.get('manufacturer', '')
                })

            r0 = matching_rows[0]
            sheet_label = CURRENT_SHEET or 'Main'
            return {
                'customer': r0.get('customer') or '',
                'customer_po': po_id,
                'received_date': r0.get('outbound_date') or r0.get('received_date') or '',
                'need_by_date': r0.get('customer_promise_date') or r0.get('promise_date') or '',
                'customer_contact': r0.get('customer_contact') or '',
                'ship_to': r0.get('ship_to') or '',
                'notes': r0.get('outbound_notes') or '',
                'items': items,
                'source': f'Active Sheet ({sheet_label})'
            }
    except Exception as e:
        print(f"[WARNING] Error fetching existing PO records from Excel: {e}")

    # 3. Check disk for earlier PDF documents
    try:
        customer = (doc.get('customer') if doc else '') or ''
        current_pdf = os.path.basename(doc.get('pdf_filename') or doc.get('pdf_path') or '') if doc else ''

        search_dirs = []
        if doc and doc.get('pdf_path'):
            raw_p = doc.get('pdf_path')
            for cand in [raw_p, raw_p.replace('\\', '/'), os.path.join(BASE_DIR, raw_p), os.path.join(BASE_DIR, raw_p.replace('\\', '/'))]:
                if os.path.exists(cand):
                    d = os.path.dirname(cand)
                    if d not in search_dirs:
                        search_dirs.append(d)

        for cust in [customer, 'GE', 'Jord']:
            if not cust:
                continue
            for base in [RMS_ORDERS_BASE_DIR, os.path.join(BASE_DIR, RMS_ORDERS_BASE_DIR)]:
                d = get_target_storage_dir(cust, clean_po, base_dir=base)
                if os.path.exists(d) and d not in search_dirs:
                    search_dirs.append(d)
                d2 = os.path.join(BASE_DIR, r'Z:\RMS Orders', 'GE' if 'ge' in str(cust).lower() else 'Jord', clean_po, 'attachements' if 'ge' in str(cust).lower() else 'pdfs')
                if os.path.exists(d2) and d2 not in search_dirs:
                    search_dirs.append(d2)

        candidates = []
        for d in search_dirs:
            if not os.path.isdir(d):
                continue
            for f in os.listdir(d):
                if not f.lower().endswith('.pdf'):
                    continue
                if current_pdf and f.lower() == current_pdf.lower():
                    continue
                full_path = os.path.join(d, f)
                candidates.append((os.path.getmtime(full_path), full_path, f))

        if candidates:
            # Sort descending by mtime (most recent older PDF first)
            candidates.sort(key=lambda x: x[0], reverse=True)
            chosen_older_path = candidates[0][1]
            chosen_older_filename = candidates[0][2]

            import po_extractor
            parsed = po_extractor.extract_and_sync_po(chosen_older_path)
            if parsed and parsed.get('items'):
                parsed['source'] = f"Previous Document ({chosen_older_filename})"
                return parsed
    except Exception as e:
        print(f"[WARNING] Error fetching previous PO document from disk: {e}")

    return None



def check_po_has_differences(older, newer):
    return compare_purchase_orders(older, newer)


@app.route('/api/pending-orders', methods=['GET'])
def get_pending_orders():
    orders = []
    records_snapshot = None
    for key, original in pending_orders_map().items():
        if original.get('status') not in ('pending', 'updated') or not original.get('items'):
            continue
        doc = json_compatible(original)
        doc['id'] = str(doc.get('customer_po') or key)
        if not doc.get('previous_version') and records_snapshot is None:
            records_snapshot = load_current_database()
        older = get_existing_po_record(doc['id'], doc, records=records_snapshot)
        has_diff, _ = check_po_has_differences(older, doc)
        doc.update(has_existing_record=older is not None, is_updated=older is not None,
                   has_difference=has_diff, is_identical=older is not None and not has_diff)
        orders.append(doc)
    orders.sort(key=record_timestamp, reverse=True)
    return jsonify({'success': True, 'pending_orders': orders})


@app.route('/api/pending-orders/<po_id>', methods=['GET'])
def get_pending_order_detail(po_id):
    doc = find_pending_order(po_id)
    if not doc:
        return jsonify({'error': 'Pending order not found.'}), 404
    doc = json_compatible(doc)
    doc['id'] = str(doc.get('customer_po') or po_id)
    older = get_existing_po_record(doc['id'], doc)
    has_diff, _ = check_po_has_differences(older, doc)
    doc.update(is_updated=older is not None, has_existing_record=older is not None,
               has_difference=has_diff, is_identical=older is not None and not has_diff)
    return jsonify({'success': True, 'order': doc, 'is_updated': doc['is_updated'],
                    'older_version': older, 'has_difference': has_diff, 'is_identical': doc['is_identical']})


@app.route('/api/pending-orders/<po_id>/accept', methods=['POST'])
@locked(lambda *args, **kwargs: LOCAL_PENDING_FILE)
def accept_pending_order(po_id):
    doc = find_pending_order(po_id)
    if not doc:
        return jsonify({'error': 'Pending order not found.'}), 404
    body = request.get_json(silent=True) or {}
    if doc.get('status') == 'accepted':
        if any(body[key] != doc.get(key) for key in PENDING_REVIEW_FIELDS if key in body):
            return jsonify({'error': 'This order was already accepted with different details. Reload it before making further edits.'}), 409
        return jsonify({'success': True, 'message': f'Order {po_id} is already accepted.'})
    if doc.get('status') not in ('pending', 'updated'):
        return jsonify({'error': 'This order is no longer pending. Refresh the list.'}), 409
    expected = body.pop('expected_updated_at', None)
    if expected and str(json_compatible(doc).get('updated_at')) != str(expected):
        return jsonify({'error': 'A newer PO revision arrived. Refresh and review it before accepting.'}), 409
    order_data = dict(doc)
    order_data.update({k: v for k, v in body.items() if k in PENDING_REVIEW_FIELDS})
    if (normalized(order_data.get('customer_po')) != normalized(doc.get('customer_po')) or
            customer_key(order_data.get('customer')) != customer_key(doc.get('customer'))):
        return jsonify({'error': 'The customer and PO must match the pending order.'}), 400
    success, message = write_order_to_excel(order_data, revise_existing=True)
    if not success:
        return jsonify({'error': f'Failed to add order to Excel: {message}'}), 400
    set_pending_status(doc, 'accepted', approved=order_data)
    warning = None
    try:
        create_warehouse_notification(order_data.get('customer'), order_data.get('customer_po'),
                                      order_data, source='Accepted Pending PO', created_by=session.get('username'))
    except Exception as exc:
        print(f'[WARNING] Accepted order could not be announced to the warehouse: {exc}')
        warning = 'The order was saved, but its warehouse notification could not be created. Check the notification data file.'
    return jsonify({'success': True, 'message': f'Order {po_id} accepted and written to Excel sheet!',
                    **({'warning': warning} if warning else {})})


@app.route('/api/pending-orders/<po_id>/delete', methods=['POST', 'DELETE'])
@locked(lambda *args, **kwargs: LOCAL_PENDING_FILE)
def delete_pending_order(po_id):
    doc = find_pending_order(po_id)
    if not doc:
        return jsonify({'error': 'Pending order not found.'}), 404
    if doc.get('status') not in ('pending', 'updated', 'rejected'):
        return jsonify({'error': 'Only pending orders can be rejected.'}), 409
    set_pending_status(doc, 'rejected')
    return jsonify({'success': True, 'message': f'Pending order {po_id} rejected and removed.'})


def resolve_pdf_for_po(doc, po_id):
    """
    Robustly resolves the absolute disk path for a pending order PDF,
    handling Windows drive mappings, relative paths, and storage folders.
    """
    if not doc:
        return None
    pdf_path = str(doc.get('pdf_path') or '').strip()
    pdf_filename = str(doc.get('pdf_filename') or os.path.basename(pdf_path) or '').strip()
    clean_po = str(doc.get('customer_po') or po_id or '').strip()
    cust = str(doc.get('customer') or '').strip()

    candidates = [
        pdf_path,
        pdf_path.replace('\\', '/'),
        os.path.join(BASE_DIR, pdf_path),
        os.path.join(BASE_DIR, pdf_path.replace('\\', '/')),
    ]
    for c in candidates:
        if c and c.lower().endswith('.pdf') and os.path.isfile(c):
            return c

    # Search in order target storage directories
    for c_cust in ([cust] if cust else ['GE', 'Jord']):
        for base in [RMS_ORDERS_BASE_DIR, os.path.join(BASE_DIR, RMS_ORDERS_BASE_DIR)]:
            d = get_target_storage_dir(c_cust, clean_po, base_dir=base)
            if pdf_filename and os.path.exists(os.path.join(d, pdf_filename)):
                return os.path.join(d, pdf_filename)
            d2 = os.path.join(BASE_DIR, r'Z:\RMS Orders', 'GE' if 'ge' in c_cust.lower() else 'Jord', clean_po, 'attachements' if 'ge' in c_cust.lower() else 'pdfs')
            if pdf_filename and os.path.exists(os.path.join(d2, pdf_filename)):
                return os.path.join(d2, pdf_filename)
            if os.path.isdir(d):
                for f in os.listdir(d):
                    if not pdf_filename and f.lower().endswith('.pdf'):
                        return os.path.join(d, f)
            if os.path.isdir(d2):
                for f in os.listdir(d2):
                    if not pdf_filename and f.lower().endswith('.pdf'):
                        return os.path.join(d2, f)

    return None


@app.route('/api/pending-orders/<po_id>/pdf', methods=['GET'])
def get_pending_order_pdf(po_id):
    if session.get('role') != 'admin':
        return jsonify({'error': 'Forbidden. Only administrators can access this section.'}), 403

    doc = find_pending_order(po_id)
    if not doc:
        return jsonify({'error': 'Pending order not found.'}), 404

    pdf_path = resolve_pdf_for_po(doc, po_id)
    if not pdf_path or not os.path.exists(pdf_path):
        return jsonify({'error': f"PDF file not found on disk"}), 404

    return send_from_directory(
        os.path.dirname(pdf_path),
        os.path.basename(pdf_path),
        mimetype='application/pdf'
    )


@app.route('/api/generate', methods=['POST'])
def generate_documents():
    data = request.json
    if not data:
        return jsonify({'error': 'No data provided'}), 400
        
    try:
        po_num = str(data.get('customer_po') or 'UNKNOWN_PO').strip()
        rms_po = str(data.get('rms_po') or 'UNKNOWN_RMS').strip()
        
        # Clean filenames (replace slashes and spaces)
        clean_po = "".join(c for c in po_num if c.isalnum() or c in '-_')
        clean_rms = "".join(c for c in rms_po if c.isalnum() or c in '-_')
        
        # Output filenames
        ps_filename = f"PS_{clean_po}_{clean_rms}.pdf"
        ci_filename = f"CI_{clean_po}_{clean_rms}.pdf"
        label_filename = f"Label_{clean_po}_{clean_rms}.docx"
        
        ps_path = os.path.join(OUTPUTS_DIR, ps_filename)
        ci_path = os.path.join(OUTPUTS_DIR, ci_filename)
        label_path = os.path.join(OUTPUTS_DIR, label_filename)
        
        items = data.get('items')
        if items is not None and (not isinstance(items, list) or not items or any(not isinstance(item, dict) for item in items)):
            raise ValueError('Document items must be a list of objects.')
        import tempfile
        import shutil
        with file_lock(os.path.join(OUTPUTS_DIR, f'.documents_{clean_po}_{clean_rms}')):
            with tempfile.TemporaryDirectory(prefix='.generation-', dir=OUTPUTS_DIR) as staging:
                staged_ps, staged_ci, staged_label = (os.path.join(staging, name) for name in (ps_filename, ci_filename, label_filename))
                generate_printing_slip(staged_ps, data)
                generate_commercial_invoice(staged_ci, data)
                generate_docx_labels(TEMPLATE_DOCX_PATH, staged_label, po_num=po_num,
                                     part_num=data.get('part_num', ''), description=data.get('part_desc', ''),
                                     qty=data.get('qty', 4), items=items)
                # Publish only after all generators have completed successfully.
                for staged, destination in ((staged_ps, ps_path), (staged_ci, ci_path), (staged_label, label_path)):
                    with atomic_output(destination) as temporary:
                        shutil.copyfile(staged, temporary)

        return jsonify({
            'success': True,
            'message': 'All documents generated successfully!',
            'files': {
                'printing_slip': {
                    'filename': ps_filename,
                    'path': ps_path
                },
                'commercial_invoice': {
                    'filename': ci_filename,
                    'path': ci_path
                },
                'part_labels': {
                    'filename': label_filename,
                    'path': label_path
                }
            }
        })
        
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    except Exception as e:
        print(f"Error generating files: {e}")
        return jsonify({'error': str(e)}), 500



def ensure_receiving_headers_excel(sheet, header_row_idx):
    # Find existing headers
    max_col = sheet.max_column
    headers = [sheet.cell(row=header_row_idx, column=c).value for c in range(1, max_col + 1)]
    headers_clean = [str(h).strip().lower() if h is not None else "" for h in headers]
    
    boxes_idx = -1
    photo_idx = -1
    report_idx = -1
    
    for i, h in enumerate(headers_clean):
        if "boxes" in h or "no. of boxes" in h:
            boxes_idx = i + 1
        elif "photo" in h:
            photo_idx = i + 1
        elif "report" in h:
            report_idx = i + 1
            
    # If not found, append to the end
    curr_len = len(headers)
    if boxes_idx == -1:
        curr_len += 1
        set_excel_cell(sheet, row=header_row_idx, column=curr_len, value="No. of boxes")
        boxes_idx = curr_len
    if photo_idx == -1:
        curr_len += 1
        set_excel_cell(sheet, row=header_row_idx, column=curr_len, value="photo")
        photo_idx = curr_len
    if report_idx == -1:
        curr_len += 1
        set_excel_cell(sheet, row=header_row_idx, column=curr_len, value="Report")
        report_idx = curr_len
        
    return boxes_idx, photo_idx, report_idx


def ensure_captures_header_excel(sheet, header_row_idx):
    max_col = sheet.max_column
    headers = [sheet.cell(row=header_row_idx, column=c).value for c in range(1, max_col + 1)]
    headers_clean = [str(h).strip().lower() if h is not None else "" for h in headers]
    
    captures_idx = -1
    for i, h in enumerate(headers_clean):
        if h == "captures":
            captures_idx = i + 1
            break
            
    if captures_idx == -1:
        new_col = len(headers) + 1
        set_excel_cell(sheet, row=header_row_idx, column=new_col, value="Captures")
        captures_idx = new_col
        
    return captures_idx


def ensure_receiving_documents_header_excel(sheet, header_row_idx):
    max_col = sheet.max_column
    headers = [sheet.cell(row=header_row_idx, column=c).value for c in range(1, max_col + 1)]
    headers_clean = [str(h).strip().lower() if h is not None else "" for h in headers]
    
    docs_idx = -1
    for i, h in enumerate(headers_clean):
        if h in ["receiving documents", "receiving_documents"]:
            docs_idx = i + 1
            break
            
    if docs_idx == -1:
        new_col = len(headers) + 1
        set_excel_cell(sheet, row=header_row_idx, column=new_col, value="receiving documents")
        docs_idx = new_col
        
    return docs_idx


def ensure_invoice_date_header_excel(sheet, header_row_idx):
    max_col = sheet.max_column
    headers = [sheet.cell(row=header_row_idx, column=c).value for c in range(1, max_col + 1)]
    headers_clean = [str(h).strip().lower() if h is not None else "" for h in headers]
    
    inv_date_idx = -1
    for i, h in enumerate(headers_clean):
        if h.startswith(('vendor ', 'vendor_')):
            continue
        if "invoice date" in h or "invoice_date" in h or "inv date" in h:
            inv_date_idx = i + 1
            break
            
    if inv_date_idx == -1:
        new_col = len(headers) + 1
        set_excel_cell(sheet, row=header_row_idx, column=new_col, value="Invoice Date")
        inv_date_idx = new_col
        
    return inv_date_idx


def ensure_invoice_number_header_excel(sheet, header_row_idx):
    max_col = sheet.max_column
    headers = [sheet.cell(row=header_row_idx, column=c).value for c in range(1, max_col + 1)]
    headers_clean = [str(h).strip().lower() if h is not None else "" for h in headers]
    
    inv_num_idx = -1
    for i, h in enumerate(headers_clean):
        if h.startswith(('vendor ', 'vendor_')):
            continue
        if "invoice number" in h or "invoice_number" in h or h == "invoice #" or h == "inv #":
            inv_num_idx = i + 1
            break
            
    if inv_num_idx == -1:
        fmt, _ = detect_sheet_format(sheet, header_row_idx)
        if fmt == 'OLD_FORMAT' and len(headers_clean) >= 19 and ("rms invoice" in headers_clean[18] or "invoice" in headers_clean[18]):
            inv_num_idx = 19
        else:
            new_col = len(headers) + 1
            set_excel_cell(sheet, row=header_row_idx, column=new_col, value="Invoice Number")
            inv_num_idx = new_col
        
    return inv_num_idx


def ensure_payment_type_header_excel(sheet, header_row_idx):
    max_col = sheet.max_column
    headers = [sheet.cell(row=header_row_idx, column=c).value for c in range(1, max_col + 1)]
    headers_clean = [str(h).strip().lower() if h is not None else "" for h in headers]
    
    idx = -1
    for i, h in enumerate(headers_clean):
        if h.startswith(('vendor ', 'vendor_')):
            continue
        if "payment type" in h or "payment_type" in h or "pay type" in h:
            idx = i + 1
            break
            
    if idx == -1:
        new_col = len(headers) + 1
        set_excel_cell(sheet, row=header_row_idx, column=new_col, value="Payment Type")
        idx = new_col
        
    return idx


def ensure_payment_reference_header_excel(sheet, header_row_idx):
    max_col = sheet.max_column
    headers = [sheet.cell(row=header_row_idx, column=c).value for c in range(1, max_col + 1)]
    headers_clean = [str(h).strip().lower() if h is not None else "" for h in headers]
    
    idx = -1
    for i, h in enumerate(headers_clean):
        if h.startswith(('vendor ', 'vendor_')):
            continue
        if "payment reference" in h or "payment_reference" in h or "payment ref" in h or "payment_ref" in h or "pay ref" in h:
            idx = i + 1
            break
            
    if idx == -1:
        new_col = len(headers) + 1
        set_excel_cell(sheet, row=header_row_idx, column=new_col, value="Payment Reference")
        idx = new_col
        
    return idx


def ensure_payment_date_header_excel(sheet, header_row_idx):
    max_col = sheet.max_column
    headers = [sheet.cell(row=header_row_idx, column=c).value for c in range(1, max_col + 1)]
    headers_clean = [str(h).strip().lower() if h is not None else "" for h in headers]
    
    idx = -1
    for i, h in enumerate(headers_clean):
        if h.startswith(('vendor ', 'vendor_')):
            continue
        if "payment date" in h or "payment_date" in h or "pay date" in h:
            idx = i + 1
            break
            
    if idx == -1:
        new_col = len(headers) + 1
        set_excel_cell(sheet, row=header_row_idx, column=new_col, value="Payment Date")
        idx = new_col
        
    return idx


def ensure_payment_mode_header_excel(sheet, header_row_idx):
    max_col = sheet.max_column
    headers = [sheet.cell(row=header_row_idx, column=c).value for c in range(1, max_col + 1)]
    headers_clean = [str(h).strip().lower() if h is not None else "" for h in headers]
    
    idx = -1
    for i, h in enumerate(headers_clean):
        if h.startswith(('vendor ', 'vendor_')):
            continue
        if "payment mode" in h or "payment_mode" in h or "pay mode" in h:
            idx = i + 1
            break
            
    if idx == -1:
        new_col = len(headers) + 1
        set_excel_cell(sheet, row=header_row_idx, column=new_col, value="Payment Mode")
        idx = new_col
        
    return idx


def ensure_vendor_po_header_excel(sheet, header_row_idx):
    max_col = sheet.max_column
    headers = [sheet.cell(row=header_row_idx, column=c).value for c in range(1, max_col + 1)]
    headers_clean = [str(h).strip().lower() if h is not None else "" for h in headers]

    idx = -1
    for i, h in enumerate(headers_clean):
        if "vendor p.o" in h or "vendor po" in h or "vendor_po" in h:
            idx = i + 1
            break

    if idx == -1:
        new_col = len(headers) + 1
        set_excel_cell(sheet, row=header_row_idx, column=new_col, value="Vendor P.O")
        idx = new_col

    return idx

@locked(lambda file_path, *args, **kwargs: file_path)
def update_excel_records(file_path, sheet_name, header_row_idx, updates):
    original_version = file_version(file_path)
    wb = openpyxl.load_workbook(file_path)
    try:
        if sheet_name and sheet_name not in wb.sheetnames:
            raise ValueError('The selected sheet no longer exists. Reload the database.')
        if not sheet_name:
            sheet = wb.active
        else:
            sheet = wb[sheet_name]
            
        fmt, effective_header_idx = detect_sheet_format(sheet, header_row_idx)
        boxes_idx, photo_idx, report_idx = ensure_receiving_headers_excel(sheet, effective_header_idx)

        # Locate Customer Contact column dynamically or default to 8 (NEW_FORMAT) or 33 (OLD_FORMAT)
        contact_col = 8 if fmt == 'NEW_FORMAT' else 33
        for c in range(1, sheet.max_column + 1):
            h = str(sheet.cell(row=effective_header_idx, column=c).value or '').strip().lower()
            if h in ['customer contact', 'customer_contact', 'customer email', 'contact']:
                contact_col = c
                break
        
        # Helper to clean/cast values for Excel while preserving exact strings for identifiers and dates
        def cast_val(val, is_numeric=False):
            if val is None:
                return None
            val_str = str(val).strip()
            if val_str == "":
                return None
            if not is_numeric:
                return val_str
            try:
                if val_str.isdigit():
                    return int(val_str)
                float_val = float(val_str)
                if float_val.is_integer():
                    return int(float_val)
                return float_val
            except ValueError:
                return val_str

        for update in updates:
            if not isinstance(update, dict):
                raise ValueError('Each update must be an object.')
            for value in update.values():
                if isinstance(value, bool) or (value is not None and not isinstance(value, (str, int, float))):
                    raise ValueError('Update fields must contain text or numbers.')
                if isinstance(value, float) and not math.isfinite(value):
                    raise ValueError('Update numbers must be finite.')
            if 'no_of_boxes' in update:
                try:
                    count = float(update['no_of_boxes'])
                    if not math.isfinite(count) or count < 1 or not count.is_integer():
                        raise ValueError()
                except (ValueError, TypeError):
                    raise ValueError('The number of boxes must be a positive whole number.')
            raw_id = update.get('row_id')
            if isinstance(raw_id, bool) or not str(raw_id).isdigit():
                raise ValueError('A valid row number is required.')
            row_id = int(raw_id)
            if row_id <= effective_header_idx or row_id > sheet.max_row:
                raise ValueError('The selected row is not a data row. Reload the database.')
            current_rec = get_excel_row_record(sheet, row_id, boxes_idx, photo_idx, report_idx, effective_header_idx)
            if not any(current_rec.get(key) for key in ('rms_po', 'customer_po', 'part_received')):
                raise ValueError('The selected row is empty. Reload the database.')

            # Verify row_hash if provided
            row_hash = update.get('row_hash')
            if row_hash:
                current_hash = calculate_record_hash(current_rec)
                if current_hash != row_hash:
                    raise ValueError(f"Row {row_id} has been modified by another user. Please refresh page and re-apply changes.")

            # Accounting fields
            if 'invoice_date' in update or 'invoice_number' in update:
                inv_d_val = str(update.get('invoice_date', current_rec.get('invoice_date')) or '').strip()
                inv_n_val = str(update.get('invoice_number', current_rec.get('invoice_number')) or '').strip()
                if inv_d_val and inv_n_val:
                    update['invoice_status'] = 'Invoiced'
                elif 'invoice_status' not in update:
                    update['invoice_status'] = 'To Be Invoiced'

            if 'invoice_date' in update:
                inv_d_col = ensure_invoice_date_header_excel(sheet, effective_header_idx)
                set_excel_cell(sheet, row=row_id, column=inv_d_col, value=cast_val(update['invoice_date']))
            if 'invoice_number' in update:
                inv_n_col = ensure_invoice_number_header_excel(sheet, effective_header_idx)
                set_excel_cell(sheet, row=row_id, column=inv_n_col, value=cast_val(update['invoice_number']))
            if 'payment_type' in update:
                pt_col = ensure_payment_type_header_excel(sheet, effective_header_idx)
                set_excel_cell(sheet, row=row_id, column=pt_col, value=cast_val(update['payment_type']))
            if 'payment_reference' in update or 'payment_ref' in update:
                pref_val = update.get('payment_reference', update.get('payment_ref', ''))
                pref_col = ensure_payment_reference_header_excel(sheet, effective_header_idx)
                set_excel_cell(sheet, row=row_id, column=pref_col, value=cast_val(pref_val))
            if 'payment_date' in update:
                pd_col = ensure_payment_date_header_excel(sheet, effective_header_idx)
                set_excel_cell(sheet, row=row_id, column=pd_col, value=cast_val(update['payment_date']))
            if 'payment_mode' in update:
                pm_col = ensure_payment_mode_header_excel(sheet, effective_header_idx)
                set_excel_cell(sheet, row=row_id, column=pm_col, value=cast_val(update['payment_mode']))
            if 'vendor_po' in update:
                vpo_col = ensure_vendor_po_header_excel(sheet, effective_header_idx)
                set_excel_cell(sheet, row=row_id, column=vpo_col, value=cast_val(update['vendor_po']))

            extra_cols = extra_columns(sheet, effective_header_idx)
            for key, title in EXTRA_FIELDS.items():
                if key in update:
                    col = extra_cols.get(key)
                    if fmt == 'OLD_FORMAT' and key in ('inbound_charges', 'shipping_charges'):
                        col = 15 if key == 'inbound_charges' else 32
                    if col is None:
                        col = sheet.max_column + 1
                        set_excel_cell(sheet, row=effective_header_idx, column=col, value=title)
                    set_excel_cell(sheet, row=row_id, column=col, value=cast_val(update[key]))
            if 'vendor_invoice_date' in update or 'vendor_invoice_number' in update:
                invoice_date = update.get('vendor_invoice_date', current_rec.get('vendor_invoice_date'))
                invoice_number = update.get('vendor_invoice_number', current_rec.get('vendor_invoice_number'))
                col = extra_cols.get('vendor_invoice_status') or extra_columns(sheet, effective_header_idx).get('vendor_invoice_status')
                if col is None:
                    col = sheet.max_column + 1
                    set_excel_cell(sheet, row=effective_header_idx, column=col, value='Vendor Invoice Status')
                set_excel_cell(sheet, row=row_id, column=col,
                               value='Invoiced' if str(invoice_date or '').strip() and str(invoice_number or '').strip() else 'To Be Invoiced')

            # Dynamic receiving columns
            if boxes_idx != -1 and 'no_of_boxes' in update:
                set_excel_cell(sheet, row=row_id, column=boxes_idx, value=cast_val(update['no_of_boxes'], is_numeric=True))
            if photo_idx != -1 and 'photo' in update:
                set_excel_cell(sheet, row=row_id, column=photo_idx, value=cast_val(update['photo']))
            if report_idx != -1 and 'report' in update:
                set_excel_cell(sheet, row=row_id, column=report_idx, value=cast_val(update['report']))

            if fmt == 'NEW_FORMAT':
                # Section: Customer P.O (Cols 1-10)
                if 'outbound_date' in update:
                    set_excel_cell(sheet, row=row_id, column=1, value=cast_val(update['outbound_date']))
                if 'customer' in update:
                    set_excel_cell(sheet, row=row_id, column=2, value=cast_val(update['customer']))
                if 'customer_po' in update:
                    set_excel_cell(sheet, row=row_id, column=3, value=cast_val(update['customer_po']))
                if 'line_num' in update:
                    set_excel_cell(sheet, row=row_id, column=4, value=cast_val(update['line_num']))
                if 'customer_description' in update:
                    set_excel_cell(sheet, row=row_id, column=5, value=cast_val(update['customer_description']))
                if 'customer_qty' in update:
                    set_excel_cell(sheet, row=row_id, column=6, value=cast_val(update['customer_qty'], is_numeric=True))
                if 'ship_to' in update:
                    set_excel_cell(sheet, row=row_id, column=7, value=cast_val(update['ship_to']))
                if 'customer_contact' in update:
                    set_excel_cell(sheet, row=row_id, column=8, value=cast_val(update['customer_contact']))
                    if sheet.max_column >= 36:
                        set_excel_cell(sheet, row=row_id, column=36, value=cast_val(update['customer_contact']))
                if 'hs_code' in update:
                    set_excel_cell(sheet, row=row_id, column=9, value=cast_val(update['hs_code']))
                if 'customer_promise_date' in update:
                    set_excel_cell(sheet, row=row_id, column=10, value=cast_val(update['customer_promise_date']))

                # Section: RMS P.O (Cols 11-21)
                if 'inbound_date' in update:
                    set_excel_cell(sheet, row=row_id, column=11, value=cast_val(update['inbound_date']))
                if 'rms_po' in update:
                    set_excel_cell(sheet, row=row_id, column=12, value=cast_val(update['rms_po']))
                if 'rms_line_num' in update:
                    set_excel_cell(sheet, row=row_id, column=13, value=cast_val(update['rms_line_num']))
                if 'part_received' in update:
                    set_excel_cell(sheet, row=row_id, column=14, value=cast_val(update['part_received']))
                if 'rms_qty' in update:
                    set_excel_cell(sheet, row=row_id, column=15, value=cast_val(update['rms_qty'], is_numeric=True))
                if 'part_no' in update:
                    set_excel_cell(sheet, row=row_id, column=16, value=cast_val(update['part_no']))
                if 'manufacturer' in update:
                    set_excel_cell(sheet, row=row_id, column=17, value=cast_val(update['manufacturer']))
                if 'vendor' in update:
                    set_excel_cell(sheet, row=row_id, column=18, value=cast_val(update['vendor']))
                if 'promise_date' in update:
                    set_excel_cell(sheet, row=row_id, column=19, value=cast_val(update['promise_date']))
                if 'inbound_notes' in update:
                    set_excel_cell(sheet, row=row_id, column=20, value=cast_val(update['inbound_notes']))
                if 'vendor_contact' in update:
                    set_excel_cell(sheet, row=row_id, column=21, value=cast_val(update['vendor_contact']))

                # Section: WAREHOUSE Receiving (Cols 22-29)
                if 'received_date' in update:
                    set_excel_cell(sheet, row=row_id, column=22, value=cast_val(update['received_date']))
                if 'inbound_carrier' in update:
                    set_excel_cell(sheet, row=row_id, column=23, value=cast_val(update['inbound_carrier']))
                if 'inbound_tracking' in update:
                    set_excel_cell(sheet, row=row_id, column=24, value=cast_val(update['inbound_tracking']))
                if 'inbound_l' in update:
                    set_excel_cell(sheet, row=row_id, column=25, value=cast_val(update['inbound_l'], is_numeric=True))
                if 'inbound_w' in update:
                    set_excel_cell(sheet, row=row_id, column=26, value=cast_val(update['inbound_w'], is_numeric=True))
                if 'inbound_h' in update:
                    set_excel_cell(sheet, row=row_id, column=27, value=cast_val(update['inbound_h'], is_numeric=True))
                if 'inbound_weight' in update:
                    set_excel_cell(sheet, row=row_id, column=28, value=cast_val(update['inbound_weight'], is_numeric=True))
                if 'receiving_notes' in update:
                    set_excel_cell(sheet, row=row_id, column=29, value=cast_val(update['receiving_notes']))

                # Section: Warehouse shippimg (Cols 30-39)
                if 'outbound_l' in update:
                    set_excel_cell(sheet, row=row_id, column=30, value=cast_val(update['outbound_l'], is_numeric=True))
                if 'outbound_w' in update:
                    set_excel_cell(sheet, row=row_id, column=31, value=cast_val(update['outbound_w'], is_numeric=True))
                if 'outbound_h' in update:
                    set_excel_cell(sheet, row=row_id, column=32, value=cast_val(update['outbound_h'], is_numeric=True))
                if 'outbound_weight' in update:
                    set_excel_cell(sheet, row=row_id, column=33, value=cast_val(update['outbound_weight'], is_numeric=True))
                if 'outbound_carrier' in update:
                    set_excel_cell(sheet, row=row_id, column=34, value=cast_val(update['outbound_carrier']))
                if 'outbound_tracking' in update:
                    set_excel_cell(sheet, row=row_id, column=35, value=cast_val(update['outbound_tracking']))
                if 'outbound_notes' in update:
                    set_excel_cell(sheet, row=row_id, column=37, value=cast_val(update['outbound_notes']))
                if 'shipped_date' in update:
                    set_excel_cell(sheet, row=row_id, column=38, value=cast_val(update['shipped_date']))
                if 'crating_charges' in update:
                    set_excel_cell(sheet, row=row_id, column=39, value=cast_val(update['crating_charges'], is_numeric=True))

                # Section: Accounting (Col 40)
                if 'invoice_status' in update:
                    set_excel_cell(sheet, row=row_id, column=40, value=cast_val(update['invoice_status']))

            else:
                # Legacy 34-column layout
                if 'received_date' in update:
                    set_excel_cell(sheet, row=row_id, column=8, value=cast_val(update['received_date']))
                if 'inbound_carrier' in update:
                    set_excel_cell(sheet, row=row_id, column=9, value=cast_val(update['inbound_carrier']))
                if 'inbound_tracking' in update:
                    set_excel_cell(sheet, row=row_id, column=10, value=cast_val(update['inbound_tracking']))
                if 'inbound_l' in update:
                    set_excel_cell(sheet, row=row_id, column=11, value=cast_val(update['inbound_l'], is_numeric=True))
                if 'inbound_w' in update:
                    set_excel_cell(sheet, row=row_id, column=12, value=cast_val(update['inbound_w'], is_numeric=True))
                if 'inbound_h' in update:
                    set_excel_cell(sheet, row=row_id, column=13, value=cast_val(update['inbound_h'], is_numeric=True))
                if 'inbound_weight' in update:
                    set_excel_cell(sheet, row=row_id, column=14, value=cast_val(update['inbound_weight'], is_numeric=True))
                if 'inbound_notes' in update:
                    set_excel_cell(sheet, row=row_id, column=6, value=cast_val(update['inbound_notes']))
                if 'invoice_status' in update:
                    set_excel_cell(sheet, row=row_id, column=24, value=cast_val(update['invoice_status']))
                if 'part_received' in update:
                    set_excel_cell(sheet, row=row_id, column=3, value=cast_val(update['part_received']))
                if 'outbound_date' in update:
                    set_excel_cell(sheet, row=row_id, column=16, value=cast_val(update['outbound_date']))
                if 'customer_po' in update:
                    set_excel_cell(sheet, row=row_id, column=18, value=cast_val(update['customer_po']))
                if 'ship_to' in update:
                    set_excel_cell(sheet, row=row_id, column=20, value=cast_val(update['ship_to']))
                if 'line_num' in update:
                    set_excel_cell(sheet, row=row_id, column=21, value=cast_val(update['line_num']))
                if 'hs_code' in update:
                    set_excel_cell(sheet, row=row_id, column=22, value=cast_val(update['hs_code']))
                if 'outbound_l' in update:
                    set_excel_cell(sheet, row=row_id, column=25, value=cast_val(update['outbound_l'], is_numeric=True))
                if 'outbound_w' in update:
                    set_excel_cell(sheet, row=row_id, column=26, value=cast_val(update['outbound_w'], is_numeric=True))
                if 'outbound_h' in update:
                    set_excel_cell(sheet, row=row_id, column=27, value=cast_val(update['outbound_h'], is_numeric=True))
                if 'outbound_weight' in update:
                    set_excel_cell(sheet, row=row_id, column=28, value=cast_val(update['outbound_weight'], is_numeric=True))
                if 'shipped_date' in update:
                    set_excel_cell(sheet, row=row_id, column=23, value=cast_val(update['shipped_date']))
                if 'outbound_carrier' in update:
                    set_excel_cell(sheet, row=row_id, column=29, value=cast_val(update['outbound_carrier']))
                if 'outbound_tracking' in update:
                    set_excel_cell(sheet, row=row_id, column=30, value=cast_val(update['outbound_tracking']))
                if 'customer_contact' in update:
                    sheet.cell(row=row_id, column=contact_col).value = cast_val(update['customer_contact'])
                if 'outbound_notes' in update:
                    set_excel_cell(sheet, row=row_id, column=34, value=cast_val(update['outbound_notes']))
                if 'customer' in update:
                    set_excel_cell(sheet, row=row_id, column=17, value=cast_val(update['customer']))
                if 'inbound_date' in update:
                    set_excel_cell(sheet, row=row_id, column=1, value=cast_val(update['inbound_date']))
                if 'rms_po' in update:
                    set_excel_cell(sheet, row=row_id, column=2, value=cast_val(update['rms_po']))
                if 'vendor' in update:
                    set_excel_cell(sheet, row=row_id, column=4, value=cast_val(update['vendor']))
                if 'promise_date' in update:
                    set_excel_cell(sheet, row=row_id, column=5, value=cast_val(update['promise_date']))
                if 'vendor_contact' in update:
                    set_excel_cell(sheet, row=row_id, column=7, value=cast_val(update['vendor_contact']))
                if 'crating_charges' in update:
                    set_excel_cell(sheet, row=row_id, column=31, value=cast_val(update['crating_charges'], is_numeric=True))
                if 'inbound_charges' in update:
                    set_excel_cell(sheet, row=row_id, column=15, value=cast_val(update['inbound_charges'], is_numeric=True))
                if 'shipping_charges' in update:
                    set_excel_cell(sheet, row=row_id, column=32, value=cast_val(update['shipping_charges'], is_numeric=True))

        try:
            save_workbook(wb, file_path, original_version)
        except PermissionError:
            wb.close()
            filename = os.path.basename(file_path)
            raise Exception(f"The Excel file '{filename}' is currently open in another program (e.g. Microsoft Excel). Please close the file and try again.")
        wb.close()
    finally:
        wb.close()


def excel_file_url(local_path):
    import re
    from pathlib import Path, PureWindowsPath
    path = str(local_path)
    if re.match(r'^[A-Za-z]:[/\\]', path) or path.startswith(('\\\\', '//')):
        return PureWindowsPath(path).as_uri()
    return Path(path).absolute().as_uri()


def excel_quote(text):
    """Escape a string for embedding inside an Excel formula literal."""
    return str(text).replace('"', '""')


def photo_upload_folder():
    return os.environ.get('PHOTO_UPLOAD_DIR') or os.path.join(app.static_folder, 'uploads')


@app.route('/api/upload-photo', methods=['POST'])
def upload_photo():
    import uuid
    file = request.files.get('file')
    if not file or not file.filename:
        return jsonify({'error': 'No selected file'}), 400
    original = secure_filename(file.filename)
    extension = os.path.splitext(original)[1].lower()
    if extension not in ('.jpg', '.jpeg', '.png', '.webp', '.gif'):
        return jsonify({'error': 'Select a JPG, PNG, WebP or GIF photo.'}), 400
    filename = f'{uuid.uuid4().hex}_{original}'
    folder = photo_upload_folder()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, filename)
    with atomic_output(path) as temporary:
        file.save(temporary)
    return jsonify({'success': True, 'filename': filename, 'path': path,
                    'url': f'/api/uploaded-photo/{filename}'})


@app.route('/api/uploaded-photo/<filename>')
def uploaded_photo(filename):
    return send_from_directory(photo_upload_folder(), filename)


ACCOUNTING_FIELDS = {
    'invoice_status', 'invoice_date', 'invoice_number', 'payment_type',
    'payment_reference', 'payment_ref', 'payment_date', 'payment_mode',
}


def record_update_error(update, record, section=None):
    role, username = session.get('role'), session.get('username')
    keys = set(update) - {'row_id', 'row_hash'}
    if role == 'admin':
        return None
    if username == 'accounting':
        if keys - ACCOUNTING_FIELDS - set(VENDOR_ACCOUNTING_FIELDS):
            return 'Accounting can update invoice and payment details only.'
        return None
    if keys & (ACCOUNTING_FIELDS | set(VENDOR_ACCOUNTING_FIELDS)):
        return 'Only accounting or an administrator can update invoice and payment details.'
    changed = {key for key in keys if str(update[key] or '').strip() != str(record.get(key) or '').strip()}
    shipping = {'outbound_date', 'customer_po', 'ship_to', 'customer_contact', 'outbound_notes',
                'shipped_date', 'outbound_tracking', 'outbound_carrier', 'outbound_l',
                'outbound_w', 'outbound_h', 'outbound_weight', 'shipping_charges', 'crating_charges'}
    receiving = {'received_date', 'inbound_tracking', 'inbound_carrier', 'inbound_l',
                 'inbound_w', 'inbound_h', 'inbound_weight', 'inbound_notes', 'receiving_notes',
                 'inbound_charges', 'photo', 'report'}
    shared = changed - shipping - receiving
    shipping_changed = bool(changed & shipping) or (bool(shared) and section != 'receiving')
    receiving_changed = bool(changed & receiving) or (bool(shared) and section != 'shipping')
    if shipping_changed and str(record.get('outbound_tracking') or '').strip():
        return 'This order is completed in Shipping. Only an Admin can edit details.'
    if receiving_changed and str(record.get('inbound_tracking') or '').strip():
        return 'This order is completed in Receiving. Only an Admin can edit details.'
    return None


@app.route('/api/update-records', methods=['POST'])
@locked(lambda: CURRENT_DB_PATH)
def update_records():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get('updates'), list) or not data['updates']:
        return jsonify({'error': 'A non-empty updates list is required.'}), 400
    if not CURRENT_DB_PATH or not os.path.isfile(CURRENT_DB_PATH):
        return jsonify({'error': 'No active database file loaded. Check the shared drive.'}), 400
    updates = data['updates']
    try:
        current_records = load_current_database()
        records_by_id = {r['row_id']: r for r in current_records}
        seen = set()
        for update in updates:
            if not isinstance(update, dict):
                raise ValueError('Each update must be an object.')
            raw_id = update.get('row_id')
            if isinstance(raw_id, bool) or not str(raw_id).isdigit():
                raise ValueError('A valid row number is required.')
            row_id = int(raw_id)
            if row_id in seen:
                raise ValueError('The same row cannot be updated twice in one request.')
            seen.add(row_id)
            update['row_id'] = row_id
            record = records_by_id.get(row_id)
            if record is None:
                raise ValueError('The selected row no longer exists. Reload the database.')
            error = record_update_error(update, record, data.get('section'))
            if error:
                return jsonify({'error': error}), 403
            allowed = set(record) | ACCOUNTING_FIELDS | set(EXTRA_FIELDS) | {'payment_ref', 'row_id', 'row_hash'}
            unknown = set(update) - allowed
            if unknown:
                raise ValueError('Unsupported update fields: ' + ', '.join(sorted(unknown)))
            if not update.get('row_hash'):
                raise ValueError('The row version is required. Reload the database before saving.')
        update_excel_records(CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW, updates)
        return jsonify({'success': True, 'message': 'Records updated successfully!'})
    except ValueError as exc:
        status = 409 if 'modified by another user' in str(exc) else 400
        return jsonify({'error': str(exc)}), status
    except Exception as exc:
        return jsonify({'error': f'Failed to update records: {exc}'}), 500


def html_escape(value):
    """Escape a value for safe interpolation into an HTML email body."""
    import html as _html
    if value is None:
        return ""
    return _html.escape(str(value), quote=True)


def extract_box_details(record):
    """Extract list of box dicts from record, supporting explicit 'boxes' list or comma-separated fields."""
    boxes = record.get('boxes')
    if isinstance(boxes, list) and len(boxes) > 0:
        cleaned = []
        for idx, b in enumerate(boxes, 1):
            if isinstance(b, dict):
                cleaned.append({
                    'box_num': b.get('box_num') or idx,
                    'weight': str(b.get('weight') or '').strip(),
                    'l': str(b.get('l') or '').strip(),
                    'w': str(b.get('w') or '').strip(),
                    'h': str(b.get('h') or '').strip(),
                })
        if cleaned:
            return cleaned

    # Fallback to comma-separated fields or single box
    try:
        raw_num = str(record.get('no_of_boxes') or '1').strip()
        num_boxes = int(raw_num) if raw_num.isdigit() else 1
    except (ValueError, TypeError):
        num_boxes = 1

    weights_raw = str(record.get('outbound_weight') or record.get('inbound_weight') or '').strip()
    l_raw = str(record.get('outbound_l') or record.get('inbound_l') or '').strip()
    w_raw = str(record.get('outbound_w') or record.get('inbound_w') or '').strip()
    h_raw = str(record.get('outbound_h') or record.get('inbound_h') or '').strip()

    weights = [x.strip() for x in weights_raw.split(',')]
    ls = [x.strip() for x in l_raw.split(',')]
    ws = [x.strip() for x in w_raw.split(',')]
    hs = [x.strip() for x in h_raw.split(',')]

    count = max(num_boxes, len(weights), len(ls), len(ws), len(hs))
    if count <= 0:
        count = 1

    cleaned = []
    for i in range(count):
        w_val = weights[i] if i < len(weights) else (weights[0] if len(weights) == 1 else '')
        l_val = ls[i] if i < len(ls) else (ls[0] if len(ls) == 1 else '')
        w_val_dim = ws[i] if i < len(ws) else (ws[0] if len(ws) == 1 else '')
        h_val = hs[i] if i < len(hs) else (hs[0] if len(hs) == 1 else '')
        cleaned.append({
            'box_num': i + 1,
            'weight': w_val,
            'l': l_val,
            'w': w_val_dim,
            'h': h_val
        })
    return cleaned


def build_shipping_email(record):
    """Build the same shipment message for preview and delivery."""
    if not isinstance(record, dict) or not record:
        raise ValueError('Missing record data')

    # Construct email details
    customer_po = str(record.get('customer_po') or '').strip() or "N/A"
    rms_po = str(record.get('rms_po') or '').strip() or "N/A"
    shipped_date = str(record.get('shipped_date') or '').strip() or "N/A"
    order_date = str(record.get('outbound_date') or '').strip() or "N/A"
    carrier = str(record.get('outbound_carrier') or '').strip() or "N/A"
    tracking = str(record.get('outbound_tracking') or '').strip() or "N/A"
    customer_name = str(record.get('customer') or '').strip() or "Valued Customer"

    boxes_data = extract_box_details(record)
    is_multi_box = len(boxes_data) > 1

    if is_multi_box:
        box_rows_html = ""
        box_lines_text = []
        for idx, b in enumerate(boxes_data, 1):
            b_num = b['box_num']
            b_w = b['weight'] or 'N/A'
            b_l = b['l'] or '-'
            b_w_dim = b['w'] or '-'
            b_h = b['h'] or '-'
            dim_str = f"{b_l} x {b_w_dim} x {b_h} Inches" if (b_l != '-' and b_w_dim != '-' and b_h != '-') else "N/A"
            bg_col = "#ffffff" if idx % 2 != 0 else "#f9fafb"
            box_rows_html += f"""
            <tr style="background-color: {bg_col}; color: #1f2937;">
              <td style="padding: 10px 12px; text-align: center; border: 1px solid #e2e8f0; font-weight: bold;">#{b_num}</td>
              <td style="padding: 10px 12px; text-align: center; border: 1px solid #e2e8f0;">{html_escape(b_w)}</td>
              <td style="padding: 10px 12px; text-align: center; border: 1px solid #e2e8f0;">{html_escape(b_l)}</td>
              <td style="padding: 10px 12px; text-align: center; border: 1px solid #e2e8f0;">{html_escape(b_w_dim)}</td>
              <td style="padding: 10px 12px; text-align: center; border: 1px solid #e2e8f0;">{html_escape(b_h)}</td>
              <td style="padding: 10px 12px; text-align: center; border: 1px solid #e2e8f0; font-weight: 500;">{html_escape(dim_str)}</td>
            </tr>
            """
            box_lines_text.append(f"  Box #{b_num}: Weight: {b_w} | Dimensions: {dim_str} (L:{b_l}\", W:{b_w_dim}\", H:{b_h}\")")

        boxes_text_block = "\n".join(box_lines_text)

        box_metadata_html = f"""
        <tr style="background-color: #f9fafb;">
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; font-weight: 600; color: #4b5563; width: 45%; font-size: 14px;">No. of Boxes</td>
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; color: #1f2937; font-size: 14px; font-weight: bold;">{len(boxes_data)}</td>
        </tr>
        """
        box_metadata_text = f"No. of Boxes: {len(boxes_data)}\n\nBox Weights & Dimensions:\n{boxes_text_block}"

        boxes_html_section = f"""
      <div style="margin-top: 25px; margin-bottom: 25px;">
        <h3 style="font-size: 15px; color: #1f2937; margin: 0 0 12px 0; border-bottom: 2px solid #1a56db; padding-bottom: 6px; display: inline-block;">Box Weights &amp; Dimensions</h3>
        <table style="width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 13px;">
          <thead>
            <tr style="background-color: #f1f5f9; color: #374151;">
              <th style="padding: 10px 12px; text-align: center; border: 1px solid #e2e8f0; font-weight: 600; width: 60px;">Box #</th>
              <th style="padding: 10px 12px; text-align: center; border: 1px solid #e2e8f0; font-weight: 600;">Weight (Lbs.)</th>
              <th style="padding: 10px 12px; text-align: center; border: 1px solid #e2e8f0; font-weight: 600; width: 50px;">L</th>
              <th style="padding: 10px 12px; text-align: center; border: 1px solid #e2e8f0; font-weight: 600; width: 50px;">W</th>
              <th style="padding: 10px 12px; text-align: center; border: 1px solid #e2e8f0; font-weight: 600; width: 50px;">H</th>
              <th style="padding: 10px 12px; text-align: center; border: 1px solid #e2e8f0; font-weight: 600;">Dimensions (LxWxH)</th>
            </tr>
          </thead>
          <tbody>
            {box_rows_html}
          </tbody>
        </table>
      </div>
        """
    else:
        weight = str(record.get('outbound_weight') or '').strip() or (boxes_data[0]['weight'] if boxes_data else '') or "N/A"
        out_l = str(record.get('outbound_l') or '').strip() or (boxes_data[0]['l'] if boxes_data else '') or "N/A"
        out_w = str(record.get('outbound_w') or '').strip() or (boxes_data[0]['w'] if boxes_data else '') or "N/A"
        out_h = str(record.get('outbound_h') or '').strip() or (boxes_data[0]['h'] if boxes_data else '') or "N/A"
        dimensions = f"{out_l} x {out_w} x {out_h} Inches"
        if out_l == "N/A" and out_w == "N/A" and out_h == "N/A":
            dimensions = "N/A"

        box_metadata_html = f"""
        <tr style="background-color: #f9fafb;">
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; font-weight: 600; color: #4b5563; width: 45%; font-size: 14px;">Weight (Lbs.)</td>
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; color: #1f2937; font-size: 14px;">{html_escape(weight)}</td>
        </tr>
        <tr style="background-color: #ffffff;">
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; font-weight: 600; color: #4b5563; width: 45%; font-size: 14px;">LxWxH (Inches)</td>
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; color: #1f2937; font-size: 14px;">{html_escape(dimensions)}</td>
        </tr>
        """
        box_metadata_text = f"Weight (Lbs.): {weight}\nLxWxH (Inches): {dimensions}"
        boxes_html_section = ""

    # Text fallback with only metadata (excluding Line Number)
    body = (
        f"Dear {customer_name},\n\n"
        f"This is a shipment notification for your order. Please find the shipping and order metadata below:\n\n"
        f"Customer P.O.: {customer_po}\n"
        f"Shipping Date: {shipped_date}\n"
        f"Order Date: {order_date}\n"
        f"{box_metadata_text}\n"
        f"Carrier: {carrier}\n"
        f"Tracking / Pro #: {tracking}\n\n"
        f"If you have any questions, please feel free to contact us.\n\n"
        f"Best regards,\n"
        f"RMS Team"
    )

    # Beautiful HTML table template (excluding Line Number)
    html_body = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Shipment Notification</title>
</head>
<body style="font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; color: #333333; background-color: #f4f6f8; padding: 20px 0; margin: 0; width: 100%; -webkit-font-smoothing: antialiased;">
  <div style="max-width: 600px; margin: 0 auto; background: #ffffff; border-radius: 8px; overflow: hidden; box-shadow: 0 4px 6px rgba(0, 0, 0, 0.05); border: 1px solid #e1e4e8;">
    <div style="background-color: #1a56db; color: #ffffff; padding: 24px; text-align: center;">
      <h2 style="margin: 0; font-size: 20px; font-weight: 600; letter-spacing: 0.5px;">Shipment Notification</h2>
    </div>
    <div style="padding: 30px;">
      <p style="font-size: 15px; line-height: 1.5; margin: 0 0 16px 0;">Dear {html_escape(customer_name)},</p>
      <p style="font-size: 15px; line-height: 1.5; margin: 0 0 24px 0;">This is a shipment notification for your order. Please find the shipping and order metadata below:</p>

      <table style="width: 100%; border-collapse: collapse; margin-top: 15px; margin-bottom: 25px;">
        <tr style="background-color: #ffffff;">
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; font-weight: 600; color: #4b5563; width: 45%; font-size: 14px;">Customer P.O.</td>
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; color: #1f2937; font-size: 14px;">{html_escape(customer_po)}</td>
        </tr>
        <tr style="background-color: #f9fafb;">
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; font-weight: 600; color: #4b5563; width: 45%; font-size: 14px;">Shipping Date</td>
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; color: #1f2937; font-size: 14px;">{html_escape(shipped_date)}</td>
        </tr>
        <tr style="background-color: #ffffff;">
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; font-weight: 600; color: #4b5563; width: 45%; font-size: 14px;">Order Date</td>
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; color: #1f2937; font-size: 14px;">{html_escape(order_date)}</td>
        </tr>
        {box_metadata_html}
        <tr style="background-color: #f9fafb;">
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; font-weight: 600; color: #4b5563; width: 45%; font-size: 14px;">Carrier</td>
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; color: #1f2937; font-size: 14px;">{html_escape(carrier)}</td>
        </tr>
        <tr style="background-color: #ffffff;">
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; font-weight: 600; color: #4b5563; width: 45%; font-size: 14px;">Tracking / Pro #</td>
          <td style="padding: 12px 16px; text-align: left; border-bottom: 1px solid #eef2f6; color: #1f2937; font-size: 14px; font-weight: bold;">{html_escape(tracking)}</td>
        </tr>
      </table>

      {boxes_html_section}

      <p style="font-size: 15px; line-height: 1.5; margin: 0 0 20px 0;">If you have any questions, please feel free to contact us.</p>
    </div>
    <div style="background-color: #f9fafb; padding: 20px; text-align: center; border-top: 1px solid #eef2f6; font-size: 13px; color: #6b7280;">
      Best regards,<br>
      <span style="font-weight: bold; color: #1f2937;">RMS Team</span>
    </div>
  </div>
</body>
</html>"""

    subject = f"Shipment Notification - RMS P.O. #{rms_po} / Customer P.O. #{customer_po}"
    return subject, body, html_body


def customer_email_recipients(data):
    import re
    from email.utils import getaddresses

    raw_emails = data.get('customer_emails') or data.get('customer_email')
    values = [raw_emails] if isinstance(raw_emails, str) else raw_emails
    if not isinstance(values, list) or any(not isinstance(value, str) or '\r' in value or '\n' in value for value in values):
        raise ValueError('A valid customer email list is required.')
    emails = [email for _, email in getaddresses([value.replace(';', ',') for value in values])]
    if not emails or any(not re.fullmatch(r'[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+', email) for email in emails):
        raise ValueError('Enter valid customer email addresses.')
    return list(dict.fromkeys(emails))


@app.route('/api/shipping-email-preview', methods=['POST'])
def shipping_email_preview():
    data = request.get_json(silent=True) or {}
    try:
        recipients = customer_email_recipients(data)
        subject, body, _ = build_shipping_email(data.get('record'))
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    return jsonify({'success': True, 'customer_emails': recipients, 'subject': subject, 'body': body})


@app.route('/api/send-email', methods=['POST'])
def send_email_route():
    data = request.json
    if not data:
        return jsonify({'error': 'No data provided'}), 400

    try:
        customer_emails = customer_email_recipients(data)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    if data.get('email_type') == 'acknowledgement' and (
            not isinstance(data.get('items', []), list) or any(not isinstance(item, dict) for item in data.get('items', []))):
        return jsonify({'error': 'Order items must be a list of objects.'}), 400
    customer_email_to = ", ".join(customer_emails)

    if data.get('email_type') == 'acknowledgement':
        customer_po = data.get('customer_po', '').strip() or "N/A"
        customer_name = data.get('customer', '').strip() or "Valued Customer"
        hs_code = data.get('hs_code', '').strip() or "N/A"
        received_date = data.get('received_date', '').strip() or data.get('outbound_date', '').strip() or "N/A"
        items = data.get('items', [])

        item_rows_html = ""
        item_text_lines = []

        for idx, item in enumerate(items, 1):
            part_no = item.get('part_no', '').strip() or "N/A"
            desc = item.get('desc', '').strip() or "N/A"
            qty = str(item.get('qty', '1')).strip()
            mfr = item.get('manufacturer', '').strip() or "N/A"

            bg_color = "#ffffff" if idx % 2 != 0 else "#f9fafb"
            item_rows_html += f"""
            <tr style="background-color: {bg_color}; color: #1f2937;">
              <td style="padding: 10px; text-align: center; border: 1px solid #e2e8f0; font-weight: bold;">{idx}</td>
              <td style="padding: 10px; border: 1px solid #e2e8f0;">{html_escape(part_no)}</td>
              <td style="padding: 10px; border: 1px solid #e2e8f0;">{html_escape(desc)}</td>
              <td style="padding: 10px; text-align: center; border: 1px solid #e2e8f0; font-weight: bold;">{html_escape(qty)}</td>
              <td style="padding: 10px; border: 1px solid #e2e8f0;">{html_escape(mfr)}</td>
            </tr>
            """
            item_text_lines.append(f"{idx}. Part No: {part_no} | Desc: {desc} | QTY: {qty} | MFR: {mfr}")

        items_text_str = "\n".join(item_text_lines) if item_text_lines else "No items listed."

        body = (
            f"Dear {customer_name},\n\n"
            f"Thank you for your order! This is an order acknowledgement for your records.\n\n"
            f"Customer P.O. #: {customer_po}\n"
            f"Customer Name: {customer_name}\n"
            f"HS Code: {hs_code}\n"
            f"Received Date: {received_date}\n\n"
            f"Requested Items:\n"
            f"{items_text_str}\n\n"
            f"If you have any questions, please feel free to contact us.\n\n"
            f"Best regards,\n"
            f"RMS Team"
        )

        html_body = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Order Acknowledgement</title>
</head>
<body style="font-family: 'Helvetica Neue', Helvetica, Arial, sans-serif; color: #333333; background-color: #f4f6f8; padding: 20px 0; margin: 0; width: 100%; -webkit-font-smoothing: antialiased;">
  <div style="max-width: 650px; margin: 0 auto; background: #ffffff; border-radius: 8px; overflow: hidden; box-shadow: 0 4px 6px rgba(0, 0, 0, 0.05); border: 1px solid #e1e4e8;">
    <div style="background-color: #2563eb; color: #ffffff; padding: 24px; text-align: center;">
      <h2 style="margin: 0; font-size: 20px; font-weight: 600; letter-spacing: 0.5px;">Order Acknowledgement</h2>
    </div>
    <div style="padding: 30px;">
      <p style="font-size: 15px; line-height: 1.5; margin: 0 0 16px 0;">Dear {html_escape(customer_name)},</p>
      <p style="font-size: 15px; line-height: 1.5; margin: 0 0 20px 0;">Thank you for your order! We have received your request and processed the order with the following details:</p>

      <table style="width: 100%; border-collapse: collapse; margin-bottom: 25px; background-color: #f9fafb; border-radius: 6px; overflow: hidden;">
        <tr>
          <td style="padding: 10px 16px; font-weight: 600; color: #4b5563; border-bottom: 1px solid #eef2f6; width: 35%;">Customer Name</td>
          <td style="padding: 10px 16px; color: #1f2937; border-bottom: 1px solid #eef2f6;">{html_escape(customer_name)}</td>
        </tr>
        <tr>
          <td style="padding: 10px 16px; font-weight: 600; color: #4b5563; border-bottom: 1px solid #eef2f6;">Customer P.O. #</td>
          <td style="padding: 10px 16px; color: #1f2937; border-bottom: 1px solid #eef2f6; font-weight: bold;">{html_escape(customer_po)}</td>
        </tr>
        <tr>
          <td style="padding: 10px 16px; font-weight: 600; color: #4b5563; border-bottom: 1px solid #eef2f6;">HS Code</td>
          <td style="padding: 10px 16px; color: #1f2937; border-bottom: 1px solid #eef2f6;">{html_escape(hs_code)}</td>
        </tr>
        <tr>
          <td style="padding: 10px 16px; font-weight: 600; color: #4b5563;">Received Date</td>
          <td style="padding: 10px 16px; color: #1f2937;">{html_escape(received_date)}</td>
        </tr>
      </table>

      <h3 style="font-size: 15px; color: #1f2937; margin: 0 0 12px 0; border-bottom: 2px solid #2563eb; padding-bottom: 6px; display: inline-block;">Requested Items</h3>

      <table style="width: 100%; border-collapse: collapse; margin-top: 8px; margin-bottom: 20px; font-size: 13px;">
        <thead>
          <tr style="background-color: #cbd5e1; color: #1e293b;">
            <th style="padding: 10px; text-align: center; border: 1px solid #94a3b8; width: 35px;">#</th>
            <th style="padding: 10px; text-align: left; border: 1px solid #94a3b8;">Part No</th>
            <th style="padding: 10px; text-align: left; border: 1px solid #94a3b8;">Description</th>
            <th style="padding: 10px; text-align: center; border: 1px solid #94a3b8; width: 45px;">QTY</th>
            <th style="padding: 10px; text-align: left; border: 1px solid #94a3b8;">Manufacturer</th>
          </tr>
        </thead>
        <tbody>
          {item_rows_html}
        </tbody>
      </table>

      <p style="font-size: 14px; line-height: 1.5; color: #4b5563; margin-top: 20px;">If you have any questions or require updates regarding this order, please contact our support team.</p>
    </div>
    <div style="background-color: #f9fafb; padding: 18px; text-align: center; border-top: 1px solid #eef2f6; font-size: 13px; color: #6b7280;">
      Best regards,<br>
      <span style="font-weight: bold; color: #1f2937;">RMS Team</span>
    </div>
  </div>
</body>
</html>"""

        api_key = os.environ.get('MAILGUN_API_KEY', '').strip()
        domain = os.environ.get('MAILGUN_DOMAIN', '').strip()
        if not api_key or not domain:
            return jsonify({'error': 'Email is not configured. Set MAILGUN_API_KEY and MAILGUN_DOMAIN in the .env file.'}), 500
        url = f"https://api.mailgun.net/v3/{domain}/messages"

        import base64
        import urllib.request
        import urllib.parse
        import urllib.error

        auth_str = f"api:{api_key}"
        auth_b64 = base64.b64encode(auth_str.encode('utf-8')).decode('utf-8')
        headers = {
            "Authorization": f"Basic {auth_b64}",
            "Content-Type": "application/x-www-form-urlencoded"
        }

        customer_subject = f"Order Acknowledgement - Customer P.O. #{customer_po}"
        default_sender = f"RMS Team <orders@{domain}>" if not domain.startswith("sandbox") else f"Mailgun Sandbox <postmaster@{domain}>"
        mail_sender = os.environ.get('MAILGUN_FROM_EMAIL', '').strip() or default_sender
        post_data_customer = {
            "from": mail_sender,
            "to": customer_email_to,
            "subject": customer_subject,
            "text": body,
            "html": html_body
        }
        encoded_customer = urllib.parse.urlencode(post_data_customer).encode('utf-8')
        req_customer = urllib.request.Request(url, data=encoded_customer, headers=headers, method="POST")

        try:
            with urllib.request.urlopen(req_customer, timeout=30) as response:
                pass
            print(f"[EMAIL SENT] Acknowledgement email sent successfully to {customer_email_to}")
            return jsonify({'success': True, 'message': 'Acknowledgement email sent successfully!'})
        except urllib.error.HTTPError as exc:
            print(f'[EMAIL ERROR] Acknowledgement rejected by Mailgun (HTTP {exc.code}).')
            return jsonify({'success': False, 'error': f'Acknowledgement email was not sent. Mailgun returned HTTP {exc.code}.'}), 502
        except Exception as exc:
            print(f'[EMAIL ERROR] Acknowledgement delivery failed: {exc}')
            return jsonify({'success': False, 'error': 'Acknowledgement email was not sent. Check the email configuration and connection.'}), 502

    if 'record' not in data:
        return jsonify({'error': 'Missing record data'}), 400

    record = data.get('record') or {}

    try:
        customer_subject, body, html_body = build_shipping_email(record)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    customer_po = str(record.get('customer_po') or '').strip() or 'N/A'

    # Only accept plain text edits: the HTML alternative must contain the same message.
    if 'email_subject' in data or 'email_body' in data:
        subject, edited_body = data.get('email_subject'), data.get('email_body')
        if (not isinstance(subject, str) or not subject.strip() or len(subject) > 255
                or any(ord(char) < 32 or ord(char) == 127 for char in subject)):
            return jsonify({'error': 'Enter a subject of 1–255 characters on one line.'}), 400
        if not isinstance(edited_body, str) or not edited_body.strip() or len(edited_body) > 50000:
            return jsonify({'error': 'Enter an email message of 1–50,000 characters.'}), 400
        customer_subject = subject.strip()
        if edited_body != body:
            html_body = (
                '<!DOCTYPE html><html><head><meta charset="utf-8"><title>Shipment Notification</title></head>'
                '<body style="font-family:Arial,sans-serif;color:#1f2937;line-height:1.6;padding:24px">'
                '<div style="max-width:650px;margin:auto;overflow-wrap:anywhere">'
                + html_escape(edited_body).replace('\n', '<br>') + '</div></body></html>'
            )
        body = edited_body

    api_key = os.environ.get('MAILGUN_API_KEY', '').strip()
    domain = os.environ.get('MAILGUN_DOMAIN', '').strip()
    if not api_key or not domain:
        return jsonify({'error': 'Email is not configured. Set MAILGUN_API_KEY and MAILGUN_DOMAIN in the .env file.'}), 500
    url = f"https://api.mailgun.net/v3/{domain}/messages"

    import base64
    import urllib.request
    import urllib.parse

    auth_str = f"api:{api_key}"
    auth_b64 = base64.b64encode(auth_str.encode('utf-8')).decode('utf-8')
    headers = {
        "Authorization": f"Basic {auth_b64}",
        "Content-Type": "application/x-www-form-urlencoded"
    }

    # 1. Send to Customer(s)
    default_sender = f"RMS Team <orders@{domain}>" if not domain.startswith("sandbox") else f"Mailgun Sandbox <postmaster@{domain}>"
    mail_sender = os.environ.get('MAILGUN_FROM_EMAIL', '').strip() or default_sender
    post_data_customer = {
        "from": mail_sender,
        "to": customer_email_to,
        "subject": customer_subject,
        "text": body,
        "html": html_body
    }
    encoded_customer = urllib.parse.urlencode(post_data_customer).encode('utf-8')
    req_customer = urllib.request.Request(url, data=encoded_customer, headers=headers, method="POST")

    # 2. Send to Team
    team_subject = f"Copy of shipment email sent Customer: {customer_po}"
    team_emails = ["rajan@rmsint.net", "sales@rmsint.net"]
    team_to_str = ", ".join(team_emails)
    post_data_team = {
        "from": mail_sender,
        "to": team_to_str,
        "subject": team_subject,
        "text": body,
        "html": html_body
    }
    encoded_team = urllib.parse.urlencode(post_data_team).encode('utf-8')
    req_team = urllib.request.Request(url, data=encoded_team, headers=headers, method="POST")

    try:
        # Send customer email
        with urllib.request.urlopen(req_customer, timeout=30) as response_cust:
            res_body_cust = response_cust.read().decode('utf-8')

        # Send team email (fail-safe wrapper)
        team_warning = None
        try:
            with urllib.request.urlopen(req_team, timeout=30) as response_team:
                pass
        except Exception as e_team:
            print(f"Error sending email to team: {e_team}")
            team_warning = "The customer email was sent, but the team copy failed. Do not resend the customer email."

        return jsonify({
            'success': True,
            'message': 'Email sent successfully!',
            'response': res_body_cust,
            **({'warning': team_warning} if team_warning else {})
        })
    except Exception as e:
        print(f"Error sending email: {e}")
        error_body = ""
        if hasattr(e, 'read'):
            try:
                error_body = e.read().decode('utf-8')
            except Exception:
                pass
        err_msg = f"{str(e)}: {error_body}" if error_body else str(e)
        if "401" in err_msg or "Unauthorized" in err_msg:
            return jsonify({'error': f"Failed to send email: Mailgun API Key is invalid or unauthorized (HTTP 401). Please update MAILGUN_API_KEY in .env file."}), 500
        return jsonify({'error': f"Failed to send email: {err_msg}"}), 500


def fetch_from_scanner_api(endpoint, method='GET', payload=None):
    import urllib.request
    import json
    import os
    
    scanner_url = os.environ.get('SCANNER_APP_URL', 'https://rms-scanner.vercel.app')
    token = os.environ.get('SHARED_API_TOKEN', '')
    if not token:
        return {'success': False, 'error': 'SHARED_API_TOKEN is not set. Add it to the .env file.'}
    
    import ssl
    import urllib.parse
    url = f"{scanner_url.rstrip('/')}{endpoint}"
    context = ssl.create_default_context()
    aggregate = None
    seen_cursors = set()
    try:
        while True:
            req = urllib.request.Request(url, method=method)
            req.add_header('Authorization', f'Bearer {token}')
            req.add_header('Content-Type', 'application/json')
            body = json.dumps(payload).encode('utf-8') if payload is not None else None
            with urllib.request.urlopen(req, data=body, timeout=30, context=context) as response:
                result = json.loads(response.read().decode('utf-8'))
            if not result.get('success'):
                return result
            key = 'captures' if 'captures' in result else 'documents' if 'documents' in result else None
            if aggregate is None:
                aggregate = result
            elif key:
                aggregate[key].extend(result.get(key, []))
            cursor = result.get('next_cursor')
            if method != 'GET' or not key or not cursor:
                aggregate.pop('next_cursor', None)
                return aggregate
            if cursor in seen_cursors:
                raise ValueError('The scanner returned a repeated attachment page. Please try again.')
            seen_cursors.add(cursor)
            parsed = urllib.parse.urlsplit(url)
            query = dict(urllib.parse.parse_qsl(parsed.query))
            query['cursor'] = cursor
            url = urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(query)))
    except Exception as exc:
        print(f'Error fetching from scanner API: {exc}')
        return {'success': False, 'error': str(exc)}


@app.route('/api/check-scans')
def check_scans():
    res = fetch_from_scanner_api('/api/scan')
    if not res.get('success'):
        return jsonify({'error': f"Failed to fetch scans from scanner app: {res.get('error')}"}), 500
    return jsonify({'success': True, 'scans': res.get('scans', [])})


@app.route('/api/shipping-captures')
def get_shipping_captures():
    res = fetch_from_scanner_api('/api/shipping-capture')
    if not res.get('success'):
        return jsonify({'error': f"Failed to fetch captures from scanner app: {res.get('error')}"}), 500
    return jsonify({'success': True, 'captures': res.get('captures', [])})


def link_scanner_attachments(kind):
    import base64
    import hashlib
    import binascii
    ids_key = 'image_ids' if kind == 'shipping' else 'document_ids'
    collection_key = 'captures' if kind == 'shipping' else 'documents'
    content_key = 'image' if kind == 'shipping' else 'pdf'
    endpoint = '/api/shipping-capture' if kind == 'shipping' else '/api/receiving-documents'
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({'error': 'Missing required parameters'}), 400
    ids = body.get(ids_key)
    if not isinstance(ids, list) or not ids or any(not isinstance(i, str) for i in ids):
        return jsonify({'error': 'Select at least one attachment.'}), 400
    ids = list(dict.fromkeys(ids))
    folder = str(body.get('folder_path') or '').strip()
    if not folder:
        return jsonify({'error': 'Folder path cannot be empty'}), 400
    raw_row = body.get('row_id')
    if isinstance(raw_row, bool) or not str(raw_row).isdigit() or not body.get('row_hash'):
        return jsonify({'error': 'Select a current record before linking attachments.'}), 400
    row_id = int(raw_row)
    if not CURRENT_DB_PATH or not os.path.isfile(CURRENT_DB_PATH):
        return jsonify({'error': 'The selected Excel database is unavailable. Check the shared drive.'}), 503
    import urllib.parse
    result = fetch_from_scanner_api(endpoint + '?ids=' + urllib.parse.quote(','.join(ids)))
    if not result.get('success'):
        return jsonify({'error': f"Failed to fetch attachments: {result.get('error')}"}), 502
    available = {str(doc.get('id')): doc for doc in result.get(collection_key, [])}
    decoded = []
    try:
        for identity in ids:
            safe_path_component(identity)
            doc = available.get(identity)
            if not doc:
                raise ValueError('A selected attachment is no longer available. Refresh the attachment list.')
            value = doc.get(content_key) or ''
            header, encoded = value.split(',', 1)
            data = base64.b64decode(encoded, validate=True)
            if kind == 'receiving':
                if not re.fullmatch(r'data:application/pdf(?:;filename=[^;,]+)?;base64', header) or not data.startswith(b'%PDF-'):
                    raise ValueError('A selected document is not a valid PDF.')
                extension = 'pdf'
            else:
                formats = {'data:image/jpeg;base64': ('jpg', b'\xff\xd8\xff'),
                           'data:image/png;base64': ('png', b'\x89PNG\r\n\x1a\n'),
                           'data:image/webp;base64': ('webp', b'RIFF')}
                if header not in formats or not data.startswith(formats[header][1]):
                    raise ValueError('A selected photo is not a supported image.')
                extension = formats[header][0]
            digest = hashlib.sha256(data).hexdigest()[:12]
            filename = f'{"capture" if kind == "shipping" else "doc"}_{identity}_{digest}.{extension}'
            decoded.append((identity, os.path.join(folder, filename), extension, data))
    except (ValueError, binascii.Error) as exc:
        return jsonify({'error': str(exc)}), 400
    linked = []
    try:
        with file_lock(CURRENT_DB_PATH):
            original_version = file_version(CURRENT_DB_PATH)
            wb = openpyxl.load_workbook(CURRENT_DB_PATH)
            try:
                if CURRENT_SHEET not in wb.sheetnames:
                    raise ValueError('The selected sheet no longer exists. Reload the database.')
                sheet = wb[CURRENT_SHEET]
                _, header_row = detect_sheet_format(sheet, CURRENT_HEADER_ROW)
                if row_id <= header_row or row_id > sheet.max_row:
                    raise ValueError('The selected row no longer exists. Reload the database.')
                boxes, photo, report = ensure_receiving_headers_excel(sheet, header_row)
                record = get_excel_row_record(sheet, row_id, boxes, photo, report, header_row)
                if calculate_record_hash(record) != body['row_hash']:
                    return jsonify({'error': 'This row has been modified by another user. Reload before linking.'}), 409
                if normalized(body.get('customer_po')) != normalized(record.get('customer_po')):
                    raise ValueError('The selected row belongs to a different order. Reload the database.')
                tracking = 'outbound_tracking' if kind == 'shipping' else 'inbound_tracking'
                if session.get('role') != 'admin' and str(record.get(tracking) or '').strip():
                    return jsonify({'error': 'This order is completed. Only an Admin can link attachments.'}), 403
                os.makedirs(folder, exist_ok=True)
                prefix = '_'.join(filter(None, [record.get('customer_po'), record.get('rms_po')])) or 'attachment'
                for index, (identity, path, extension, data) in enumerate(decoded):
                    with atomic_output(path) as temporary:
                        with open(temporary, 'wb') as target:
                            target.write(data)
                    linked.append({'path': excel_file_url(path),
                                   'name': f'{prefix}{"_" + str(index + 1) if len(decoded) > 1 else ""}.{extension}'})
                column = (ensure_captures_header_excel if kind == 'shipping'
                          else ensure_receiving_documents_header_excel)(sheet, header_row)
                cell = sheet.cell(row=row_id, column=column)
                previous = parse_captures(cell.value)
                if cell.value and not previous:
                    raise ValueError('The existing attachment cell is not a recognized link. Review it in Excel first.')
                combined = list(previous)
                for link in linked:
                    if not any(old['path'] == link['path'] for old in combined):
                        combined.append(link)
                formula = '=' + ' & ", " & '.join(
                    f'HYPERLINK("{excel_quote(link["path"])}", "{excel_quote(link["name"])}")' for link in combined)
                if len(formula) > 8192:
                    raise ValueError('This attachment cell has reached the Excel formula limit.')
                cell.value = formula
                save_workbook(wb, CURRENT_DB_PATH, original_version)
                record[collection_key if kind == 'shipping' else 'receiving_documents'] = combined
                row_hash = calculate_record_hash(record)
            finally:
                wb.close()
        # Delete cloud copies only after all files and the workbook are durable.
        cleanup = fetch_from_scanner_api(endpoint, method='POST', payload={'action': 'delete', ids_key: ids})
        response = {'success': True, 'row_id': row_id, 'row_hash': row_hash,
                    collection_key: linked,
                    'message': f'Successfully linked {len(linked)} {"images" if kind == "shipping" else "document(s)"}. Saved in {folder}.'}
        if not cleanup.get('success'):
            response['warning'] = 'The files and Excel links are saved. The scanner copies could not be removed; refresh before linking them again.'
        return jsonify(response)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 409 if 'modified by another user' in str(exc) else 400
    except Exception as exc:
        return jsonify({'error': f'Failed to link attachments: {exc}. Scanner copies have been retained.'}), 500


@app.route('/api/link-shipping-images', methods=['POST'])
def link_shipping_images():
    return link_scanner_attachments('shipping')


@app.route('/api/receiving-documents')
def get_receiving_documents():
    result = fetch_from_scanner_api('/api/receiving-documents')
    if not result.get('success'):
        return jsonify({'error': f"Failed to fetch documents: {result.get('error')}"}), 502
    return jsonify({'success': True, 'documents': result.get('documents', [])})


@app.route('/api/link-receiving-documents', methods=['POST'])
def link_receiving_documents():
    return link_scanner_attachments('receiving')


@app.route('/api/browse-directory', methods=['POST'])
def browse_directory():
    # Native dialogs per platform. tkinter cannot be used here: it must own the
    # process main thread, and this runs on a Flask worker thread (which throws
    # on macOS).
    import platform
    import subprocess

    system_os = platform.system()
    directory = None

    try:
        if system_os == 'Darwin':
            script = 'POSIX path of (choose folder with prompt "Select Shipping Captures Base Directory")'
            proc = subprocess.run(['osascript', '-e', script], capture_output=True, text=True)
            if proc.returncode == 0:
                directory = proc.stdout.strip()
        elif system_os == 'Windows':
            ps_script = (
                "[System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms') | Out-Null;"
                "$dialog = New-Object System.Windows.Forms.FolderBrowserDialog;"
                "$dialog.Description = 'Select Shipping Captures Base Directory';"
                "$res = $dialog.ShowDialog();"
                "if ($res -eq 'OK') { Write-Output $dialog.SelectedPath }"
            )
            proc = subprocess.run(
                ['powershell', '-NoProfile', '-Command', ps_script],
                capture_output=True,
                text=True,
                creationflags=0x08000000  # CREATE_NO_WINDOW
            )
            if proc.returncode == 0:
                directory = proc.stdout.strip()
        else:
            return jsonify({'error': 'Directory browsing is not supported on this platform. Type the folder path instead.'}), 400

        if directory:
            return jsonify({'success': True, 'directory': directory})
        return jsonify({'success': False, 'message': 'No directory selected'})
    except Exception as e:
        print(f"Error opening directory dialog: {e}")
        return jsonify({'error': f"Could not open directory browser: {str(e)}"}), 500


@app.route('/api/generated-files')
def get_generated_files():
    try:
        files = []
        if os.path.exists(OUTPUTS_DIR):
            for filename in os.listdir(OUTPUTS_DIR):
                if filename.startswith('.'):
                    continue
                path = os.path.join(OUTPUTS_DIR, filename)
                if os.path.isfile(path):
                    stat = os.stat(path)
                    files.append({
                        'name': filename,
                        'path': path,
                        'size': stat.st_size,
                        'mtime': stat.st_mtime
                    })
            # Sort by modification time, newest first
            files.sort(key=lambda x: x['mtime'], reverse=True)
        return jsonify(files)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


def clean_local_path(path_str):
    import re
    import urllib.parse
    import urllib.request
    if not path_str:
        return ''
    text = str(path_str).strip()
    if text.lower().startswith('file://'):
        parsed = urllib.parse.urlsplit(text)
        text = urllib.request.url2pathname(parsed.path)
        if parsed.netloc and parsed.netloc.lower() != 'localhost':
            text = '//' + parsed.netloc + text
        if re.match(r'^[/\\][A-Za-z]:', text):
            text = text[1:]
    # Raw paths can legitimately contain percent characters; decode only URLs.
    return os.path.normpath(text)


@app.route('/api/open-file')
def open_file():
    filepath = request.args.get('path')
    if filepath:
        filepath = clean_local_path(filepath)
        
    if not filepath or not os.path.isfile(filepath):
        return jsonify({'error': 'File not found'}), 404
    if os.path.splitext(filepath)[1].lower() not in ('.pdf', '.docx', '.xlsx', '.txt', '.csv', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.eml', '.msg'):
        return jsonify({'error': 'This file type cannot be opened from the warehouse tool.'}), 400
        
    try:
        # Open file using OS default application
        open_path_with_os(filepath)
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/open-outputs-folder')
def open_outputs_folder():
    try:
        open_path_with_os(OUTPUTS_DIR)
        return jsonify({'success': True})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


def open_path_with_os(target_path):
    """Open a file or folder with the OS default handler.

    Uses an argument list (never a shell string) so that paths containing
    quotes or shell metacharacters cannot be interpreted as commands.
    """
    import subprocess
    if sys.platform == 'darwin':
        subprocess.run(['open', '--', target_path], check=True)
    elif sys.platform == 'win32':
        os.startfile(target_path)  # noqa: S606 - Windows-only, no shell involved
    else:
        subprocess.run(['xdg-open', target_path], check=True)


def open_browser():
    webbrowser.open_new('http://localhost:5001')


if __name__ == '__main__':
    # Delay opening browser for 1 second to ensure Flask starts first
    Timer(1.0, open_browser).start()
    app.run(host='127.0.0.1', port=5001, debug=False)

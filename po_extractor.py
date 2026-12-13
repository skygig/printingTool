import os
import re
import json
from datetime import datetime
import pypdf


def format_date(d_str):
    """Normalize date string to MM/DD/YYYY format."""
    if not d_str:
        return ''
    d_clean = re.sub(r'[\r\n\t]+', ' ', str(d_str)).strip()
    d_clean = re.sub(r'\s+', ' ', d_clean)
    
    formats = (
        '%d-%b-%y', '%d-%b-%Y',
        '%d-%B-%y', '%d-%B-%Y',
        '%d %b %Y', '%d %b %y',
        '%d %B %Y', '%d %B %y',
        '%Y-%m-%d', '%m/%d/%Y',
        '%d/%m/%Y', '%m-%d-%Y'
    )
    for fmt in formats:
        try:
            return datetime.strptime(d_clean, fmt).strftime('%m/%d/%Y')
        except ValueError:
            pass
    return d_clean


def extract_pdf_texts(pdf_input):
    """
    Reads a PDF from a filepath or file-like object and returns:
    (full_text, full_layout_text, layout_pages_list)
    """
    reader = pypdf.PdfReader(pdf_input)
    page_texts = []
    layout_pages = []
    
    for page in reader.pages:
        try:
            page_texts.append(page.extract_text() or '')
        except Exception:
            page_texts.append('')
            
        try:
            layout_pages.append(page.extract_text(extraction_mode='layout') or '')
        except Exception:
            layout_pages.append(page_texts[-1])
            
    full_text = '\n'.join(page_texts)
    full_layout = '\n'.join(layout_pages)
    return full_text, full_layout, layout_pages


def is_rms_internal_document(full_text, full_layout):
    """
    Detects whether the document is an RMS internal document (e.g., Packing Slip,
    Commercial Invoice, internal stock PO issued by RMS to a vendor, or Certificate of Resale)
    rather than an incoming customer Purchase Order.
    Returns (is_internal: bool, reason: str).
    """
    first_1500 = (full_text[:1500] + '\n' + full_layout[:1500]).lower()
    combined = (full_text + '\n' + full_layout).lower()

    # 1. RMS Packing Slip (e.g. PS 42300304814, PS 42300276510)
    if 'packing slip' in first_1500 and ('s.o. no' in first_1500 or 'tax id 36-4426459' in combined or 'sold to' in first_1500):
        return True, 'RMS Packing Slip'

    # 2. RMS Commercial Invoice (e.g. CI 114784-2)
    if 'commercial invoice' in first_1500 and ('rms international' in combined or 'plainfield' in combined or 'tax id 36-4426459' in combined):
        return True, 'RMS Commercial Invoice'

    # 3. RMS Internal Purchase Order (e.g. PO 10055 where RMS orders parts from vendor Rittertech)
    # Issuer header is RMS INTERNATIONAL Inc, recipient is 'Vendor:', ship-to is RMS International
    if 'rms international' in first_1500 and ('accounting@rmsint.net' in combined or ('vendor:' in combined and ('ship to' in combined and 'rms' in combined))):
        return True, 'RMS Internal PO'

    # 4. Tax / Resale certificates (e.g. CRT-61)
    if 'certificate of resale' in combined or 'crt-61' in combined:
        return True, 'Certificate of Resale'

    return False, ''


def is_ge_po_format(full_text, full_layout):
    """
    Validates whether the PDF matches the GE Purchase Order format (sample_pos/ge_po_sample.pdf).
    Must:
    - Not be an RMS internal document (packing slip, internal PO, invoice)
    - Contain GE entity/identification (GE Energy, GE Vernova, GE Power, etc.)
    - Contain GE PO structural header (PURCHASE ORDER NUMBER, FAX_INFO)
    - Contain GE PO elements (BUYER, ORDER DATE, or GE POWER TERMS)
    Returns (is_valid: bool, reason: str).
    """
    is_internal, reason = is_rms_internal_document(full_text, full_layout)
    if is_internal:
        return False, f'Rejected: {reason}'

    combined = (full_text + '\n' + full_layout).lower()

    # Must contain GE identifier
    has_ge = any(k in combined for k in [
        'ge energy', 'ge vernova', 'ge power', 'ge gas power',
        'ge aerospace', 'ge internal', 'general electric'
    ])
    if not has_ge:
        return False, 'Missing GE customer identifier'

    # Must have GE PO identifier
    has_po_hdr = ('purchase order number' in combined) or ('fax_info:' in combined)
    if not has_po_hdr:
        return False, 'Missing PURCHASE ORDER NUMBER or FAX_INFO'

    # Must have GE PO structural fields
    has_buyer = 'buyer:' in combined
    has_order_date = 'order date:' in combined
    has_terms = 'ge power terms' in combined or 'invoice mail' in combined or 'supplier:' in combined
    if not (has_buyer or has_order_date or has_terms):
        return False, 'Missing GE PO structural fields (BUYER / ORDER DATE)'

    return True, 'Valid GE PO format'


def is_jord_po_format(full_text, full_layout):
    """
    Validates whether the PDF matches the Jord Purchase Order format (sample_pos/jord_po_sample.pdf).
    Must:
    - Not be an RMS internal document
    - Not be purely a Terms & Conditions document without order details
    - Not be a Quotation document
    - Contain Jord identifier
    - Contain Jord PO number header
    - Contain Jord order details and/or line items table
    Returns (is_valid: bool, reason: str).
    """
    is_internal, reason = is_rms_internal_document(full_text, full_layout)
    if is_internal:
        return False, f'Rejected: {reason}'

    first_1500 = (full_text[:1500] + '\n' + full_layout[:1500]).lower()
    combined = (full_text + '\n' + full_layout).lower()

    # Filter out secondary documents (e.g. Terms & Conditions attached alongside PO)
    if 'standard terms and conditions for purchase' in first_1500 and 'order details' not in combined and 'job no' not in combined:
        return False, 'Rejected: Jord Terms and Conditions document (no PO items)'

    # Filter out quotation documents
    if 'quotation' in first_1500 and 'purchase order' not in first_1500:
        return False, 'Rejected: Quotation document'

    has_jord = 'jord' in combined
    if not has_jord:
        return False, 'Missing Jord customer identifier'

    has_po_no = ('jord order no' in combined) or (re.search(r'order\s+no\.?\s*\d+', combined) is not None)
    has_details = ('order details' in combined) or (('order date' in combined) and ('delivery date' in combined or 'order initiator' in combined))
    has_items_hdr = ('job no' in combined) or ('cost code' in combined) or ('unit price' in combined) or ('total cost' in combined)

    if not (has_po_no and (has_details or has_items_hdr)):
        return False, 'Missing Jord PO structural fields (Order Details / Items table)'

    return True, 'Valid Jord PO format'


def detect_customer_type(full_text, full_layout):
    """Detect whether the PO belongs to GE, Jord, or unknown, respecting PO format validation."""
    if is_rms_internal_document(full_text, full_layout)[0]:
        return 'UNKNOWN'
    if is_ge_po_format(full_text, full_layout)[0]:
        return 'GE'
    if is_jord_po_format(full_text, full_layout)[0]:
        return 'Jord'
    return 'UNKNOWN'


def extract_ge_po(full_text, full_layout, layout_pages):
    """
    Extracts Purchase Order details from a General Electric (GE) PO PDF.
    """
    # 1. Customer PO Number
    po_m = re.search(r'PURCHASE\s+ORDER\s+NUMBER\s*[\n\r]+\s*(\w+)', full_text, re.I)
    if not po_m:
        po_m = re.search(r'FAX_INFO:(\d+):', full_text, re.I)
    customer_po = po_m.group(1).strip() if po_m else ''

    # 2. Order Date (Received Date)
    order_date = ''
    lines = full_text.splitlines()
    for i, line in enumerate(lines):
        if 'ORDER DATE:' in line.upper():
            for offset in range(4):
                if i + offset < len(lines):
                    dm = re.search(r'\b(\d{2}-[A-Za-z]{3}-\d{2,4})\b', lines[i + offset])
                    if dm:
                        order_date = format_date(dm.group(1))
                        break
            if order_date:
                break

    # 3. Buyer & Email (Customer Contact)
    buyer_m = re.search(r'BUYER:\s*([^\n\r]+)', full_text, re.I)
    email_m = re.search(r'EMAIL:\s*([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})', full_text, re.I)
    customer_contact = email_m.group(1).strip() if email_m else ''
    if not customer_contact and buyer_m:
        customer_contact = buyer_m.group(1).strip()

    # 4. Ship To Address
    ship_to = ''
    ship_m = re.search(r'SHIP\s+TO:\s*\n([\s\S]*?)(?=\n\s*(?:TAX\s*#:|\s*INVOICE\s+MAIL|\s*BUYER:))', full_text, re.I)
    if ship_m:
        s_lines = [l.strip() for l in ship_m.group(1).strip().splitlines() if l.strip()]
        ship_to = '\n'.join(s_lines)

    # 5. Line Items Extraction
    items = []
    item_header_matches = list(re.finditer(
        r'^\s*(\d+)\s+([\d,.]+)\s+([A-Za-z]+)\s+([^\n\r]+)$',
        full_text,
        re.M
    ))

    overall_need_by = ''
    for idx, m in enumerate(item_header_matches):
        line_num = m.group(1)
        qty_raw = m.group(2)
        try:
            qty_val = float(qty_raw.replace(',', ''))
            qty_str = str(int(qty_val)) if qty_val.is_integer() else str(qty_val)
        except Exception:
            qty_str = qty_raw
            
        part_line = m.group(4).strip()
        
        start_pos = m.end()
        end_pos = item_header_matches[idx + 1].start() if idx + 1 < len(item_header_matches) else len(full_text)
        block = full_text[start_pos:end_pos]
        if 'TOTAL:' in block:
            block = block[:block.index('TOTAL:')]
            
        price_date_m = re.search(
            r'([\d,.]+)\s+([\d,.]+)\s+([YN])\s+(\d{2}-[A-Za-z]{3}-\d{2,4})\s+(\d{2}-[A-Za-z]{3}-\d{2,4})',
            block
        )
        req_date = ''
        promise_date = ''
        if price_date_m:
            req_date = format_date(price_date_m.group(4))
            promise_date = format_date(price_date_m.group(5))
            desc_raw = block[:price_date_m.start()].strip()
        else:
            desc_raw = block.strip()
            
        desc_lines = [l.strip() for l in desc_raw.splitlines() if l.strip()]
        item_desc = desc_lines[0] if desc_lines else ''
        
        notes_parts = []
        quote_m = re.search(r'Your Quotation#:\s*([^\n\r]+)', desc_raw, re.I)
        if quote_m:
            notes_parts.append(f'Quote: {quote_m.group(1).strip()}')
        drawing_m = re.search(r'\b(\d{7})\b', desc_raw)
        if drawing_m:
            notes_parts.append(f'Drawing: {drawing_m.group(1)}')
            
        part_no = part_line
        rev_m = re.search(r'^(.*?)\s+(REV-.*)$', part_line, re.I)
        if rev_m:
            part_no = rev_m.group(1).strip()
            
        item_need_by = req_date or promise_date
        if not overall_need_by and item_need_by:
            overall_need_by = item_need_by

        items.append({
            'line_num': line_num,
            'part_no': part_no,
            'desc': item_desc,
            'qty': qty_str,
            'rms_order_date': order_date,
            'rms_need_by_date': item_need_by,
            'hs_code': '',
            'manufacturer': 'GE',
            'vendor': '',
            'notes': ', '.join(notes_parts)
        })

    return {
        'customer': 'GE',
        'customer_po': customer_po,
        'received_date': order_date,
        'need_by_date': overall_need_by,
        'customer_contact': customer_contact,
        'ship_to': ship_to,
        'notes': '',
        'items': items
    }


def extract_jord_po(full_text, full_layout, layout_pages):
    """
    Extracts Purchase Order details from a Jord PO PDF.
    """
    # 1. Customer PO Number
    po_m = re.search(r'Jord\s+Order\s+No\s*-\s*(\w+)', full_text, re.I)
    if not po_m:
        po_m = re.search(r'Order\s+No\.?\s*(\w+)', full_text, re.I)
    customer_po = po_m.group(1).strip() if po_m else ''

    # 2. Order Date (Received Date)
    od_m = re.search(r'Order\s+Date\s+([0-9]{1,2}\s+[A-Za-z]{3}\s+[0-9]{4})', full_text, re.I)
    order_date = format_date(od_m.group(1)) if od_m else ''

    # 3. Delivery Date (Need by Date)
    dd_m = re.search(r'Delivery\s+Date\s+([0-9]{1,2}\s+[A-Za-z]{3}\s+[0-9]{4})', full_text, re.I)
    delivery_date = format_date(dd_m.group(1)) if dd_m else ''

    # 4. Customer Contact (Order Initiator)
    oie_m = re.search(r'Order\s+Initiator\s+Email\s+([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})', full_text, re.I)
    customer_contact = oie_m.group(1).strip() if oie_m else ''
    if not customer_contact:
        oi_m = re.search(r'Order\s+Initiator\s+([^\n\r]+)', full_text, re.I)
        if oi_m:
            customer_contact = oi_m.group(1).strip()

    # 5. Ship To Address
    ship_to = ''
    st_m = re.search(r'SHIP\s+TO\s+ADDRESS:\s*([\s\S]*?)(?=Quote\s*:|Order\s+Details|\n\s*Pre\s+Tax)', full_text, re.I)
    if st_m:
        st_lines = [l.strip() for l in st_m.group(1).strip().splitlines() if l.strip()]
        # Strip generic labels like 'YANDA ADDRESS' if preferred or keep clean
        cleaned_st = []
        for sl in st_lines:
            if sl.upper() == 'YANDA ADDRESS':
                continue
            cleaned_st.append(sl)
        ship_to = '\n'.join(cleaned_st if cleaned_st else st_lines)

    # 6. General Order Notes
    notes_list = []
    proj_m = re.search(r'Project\s+Details:\s*([^\n\r]+)', full_text, re.I)
    if proj_m:
        notes_list.append(f'Project: {proj_m.group(1).strip()}')
    quote_m = re.search(r'Quote\s*:\s*([^\n\r]+)', full_text, re.I)
    if quote_m:
        notes_list.append(f'Quote: {quote_m.group(1).strip()}')
    tag_m = re.search(r'Please\s+Tag\s+Goods\s*?\s*([^\n\r]+)', full_text, re.I)
    if tag_m:
        notes_list.append(f'Tag: {tag_m.group(1).strip()}')
    general_notes = ' | '.join(notes_list)

    # 7. Line Items Extraction across pages
    items = []
    line_idx = 1

    for page_str in layout_pages:
        lines = page_str.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i]
            # Match item line: Qty, Description header, Job No, Cost Code, Unit Price, Cost
            m = re.match(
                r'^\s*(\d+)\s{2,}(.+?)\s{2,}([A-Z0-9_-]+)\s+([A-Z0-9]+)\s+([\d,.]+)\s+([\d,.]+)\s*$',
                line
            )
            if m:
                qty_raw = m.group(1)
                desc_head = m.group(2).strip()
                job_no = m.group(3).strip()
                cost_code = m.group(4).strip()
                unit_price = m.group(5).strip()
                
                try:
                    qty_val = float(qty_raw.replace(',', ''))
                    qty_str = str(int(qty_val)) if qty_val.is_integer() else str(qty_val)
                except Exception:
                    qty_str = qty_raw
                
                # Collect sub-description lines
                i += 1
                desc_block_lines = []
                while i < len(lines):
                    subline = lines[i]
                    if re.match(r'^\s*(\d+)\s{2,}(.+?)\s{2,}([A-Z0-9_-]+)\s+([A-Z0-9]+)\s+([\d,.]+)\s+([\d,.]+)\s*$', subline):
                        break
                    if 'Page ' in subline or 'Total Cost' in subline or 'Pre Tax' in subline:
                        break
                    if subline.strip():
                        desc_block_lines.append(subline.strip())
                    i += 1
                    
                desc_text = '\n'.join(desc_block_lines)
                
                ge_pn_m = re.search(r'GE\s+PN:\s*([^\n\r]+)', desc_text, re.I)
                ge_pn = ge_pn_m.group(1).strip() if ge_pn_m else ''
                
                manuf_pn_m = re.search(r'MANUF\s+PN:\s*([^\n\r]+)', desc_text, re.I)
                manuf_pn = manuf_pn_m.group(1).strip() if manuf_pn_m else ''
                
                jen_pn_m = re.search(r'JEN\s+PN:\s*([^\n\r]+)', desc_text, re.I)
                jen_pn = jen_pn_m.group(1).strip() if jen_pn_m else ''
                
                valve_type_m = re.search(r'(\d+\s+VALVE(?:\s+MANIFOLD)?)', desc_text, re.I)
                valve_type = valve_type_m.group(1).strip() if valve_type_m else ''
                
                part_no = ge_pn or manuf_pn
                
                if valve_type and valve_type.lower() not in desc_head.lower():
                    final_desc = f'{desc_head} ({valve_type})'
                else:
                    final_desc = desc_head
                    
                manufacturer = ''
                if 'TYCO' in jen_pn.upper() or 'TYCO' in full_text.upper():
                    manufacturer = 'Tyco'
                elif 'ROSEMOUNT' in desc_text.upper():
                    manufacturer = 'Rosemount'
                    
                item_notes_parts = []
                if manuf_pn and manuf_pn != part_no:
                    item_notes_parts.append(f'Manuf PN: {manuf_pn}')
                if job_no:
                    item_notes_parts.append(f'Job: {job_no}')
                if cost_code:
                    item_notes_parts.append(f'Cost Code: {cost_code}')
                if unit_price:
                    item_notes_parts.append(f'Unit Price: ${unit_price}')
                    
                items.append({
                    'line_num': str(line_idx),
                    'part_no': part_no,
                    'desc': final_desc,
                    'qty': qty_str,
                    'rms_order_date': order_date,
                    'rms_need_by_date': delivery_date,
                    'hs_code': '',
                    'manufacturer': manufacturer,
                    'vendor': '',
                    'notes': ', '.join(item_notes_parts)
                })
                line_idx += 1
                continue
            i += 1

    return {
        'customer': 'Jord',
        'customer_po': customer_po,
        'received_date': order_date,
        'need_by_date': delivery_date,
        'customer_contact': customer_contact,
        'ship_to': ship_to,
        'notes': general_notes,
        'items': items
    }


def extract_generic_po(full_text, full_layout, layout_pages):
    """Fallback extraction for general purchase orders."""
    po_m = re.search(r'(?:PO|P\.O\.|Purchase\s+Order)(?:\s+(?:No|Num|Number|#))?[:\s]+([A-Za-z0-9_-]+)', full_text, re.I)
    po_num = po_m.group(1).strip() if po_m else ''

    date_m = re.search(r'(?:Date|Order\s+Date)[:\s]+([0-9]{1,2}[-/\s][A-Za-z0-9]{3,}[-/\s][0-9]{2,4})', full_text, re.I)
    order_date = format_date(date_m.group(1)) if date_m else ''

    email_m = re.search(r'\b([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})\b', full_text)
    contact = email_m.group(1).strip() if email_m else ''

    ship_m = re.search(r'Ship\s+To[:\s]*\n([\s\S]*?)(?=\n\s*(?:Bill|Invoice|Terms|\n\n))', full_text, re.I)
    ship_to = ship_m.group(1).strip() if ship_m else ''

    return {
        'customer': '',
        'customer_po': po_num,
        'received_date': order_date,
        'need_by_date': '',
        'customer_contact': contact,
        'ship_to': ship_to,
        'notes': '',
        'items': []
    }


def match_or_add_address(cust_keys, raw_address, cust_data_map):
    """
    Checks if raw_address matches an existing address for customer in cust_data_map.
    If matching address found, returns (matched_addr, False).
    If no match found, appends to addresses list for all cust_keys and returns (raw_address, True).
    """
    if not raw_address or not cust_keys:
        return raw_address, False

    raw_norm = ' '.join(raw_address.lower().split())
    raw_tokens = set([t for t in re.findall(r'[a-zA-Z0-9]+', raw_norm) if len(t) > 2])

    primary_key = cust_keys[0]
    addresses = cust_data_map.get(primary_key, {}).get('addresses', [])

    best_match = None
    best_score = 0.0

    for addr in addresses:
        addr_norm = ' '.join(addr.lower().split())
        if addr_norm == raw_norm:
            return addr, False
        addr_tokens = set([t for t in re.findall(r'[a-zA-Z0-9]+', addr_norm) if len(t) > 2])
        if not addr_tokens:
            continue
        common = raw_tokens.intersection(addr_tokens)
        score = len(common) / max(len(raw_tokens), len(addr_tokens))
        if score > best_score:
            best_score = score
            best_match = addr

    if best_score >= 0.45 and best_match:
        return best_match, False

    # Otherwise, add to all matching customer keys
    for k in cust_keys:
        if k in cust_data_map:
            if raw_address not in cust_data_map[k].get('addresses', []):
                cust_data_map[k].setdefault('addresses', []).append(raw_address)

    return raw_address, True


def match_or_add_contact(cust_keys, contact, cust_data_map):
    """
    Checks if contact exists for customer in cust_data_map.
    If not, adds contact to all cust_keys and returns True (added).
    """
    if not contact or not cust_keys:
        return False

    contact_clean = contact.strip()
    contact_lower = contact_clean.lower()
    added = False

    for k in cust_keys:
        if k in cust_data_map:
            contacts = cust_data_map[k].get('contacts', [])
            exists = any(c.lower() == contact_lower for c in contacts)
            if not exists:
                cust_data_map[k].setdefault('contacts', []).append(contact_clean)
                added = True

    return added


def extract_and_sync_po(pdf_input, customers_data=None, customers_data_file=None, mongo_db=None):
    """
    End-to-end extraction from a PO PDF.
    Extracts all fields, syncs new contact / address into customers_data and MongoDB if applicable,
    and returns dictionary ready for API response.
    """
    full_text, full_layout, layout_pages = extract_pdf_texts(pdf_input)
    cust_type = detect_customer_type(full_text, full_layout)

    if cust_type == 'GE':
        data = extract_ge_po(full_text, full_layout, layout_pages)
    elif cust_type == 'Jord':
        data = extract_jord_po(full_text, full_layout, layout_pages)
    else:
        data = extract_generic_po(full_text, full_layout, layout_pages)

    contact_added = False
    address_added = False

    if customers_data is not None and data.get('customer'):
        cust_name = data['customer']
        # Map matching keys in customers_data
        matching_keys = []
        if cust_name == 'Jord':
            for k in ['Jord', 'Jords']:
                if k in customers_data:
                    matching_keys.append(k)
            if not matching_keys:
                customers_data['Jord'] = {'addresses': [], 'contacts': []}
                matching_keys.append('Jord')
        else:
            if cust_name in customers_data:
                matching_keys.append(cust_name)
            else:
                customers_data[cust_name] = {'addresses': [], 'contacts': []}
                matching_keys.append(cust_name)

        # 1. Sync contact
        if data.get('customer_contact'):
            contact_added = match_or_add_contact(matching_keys, data['customer_contact'], customers_data)

        # 2. Sync address
        if data.get('ship_to'):
            matched_addr, address_added = match_or_add_address(matching_keys, data['ship_to'], customers_data)
            data['ship_to'] = matched_addr

        # Persist updated customer data to JSON cache file if modified
        if (contact_added or address_added) and customers_data_file:
            try:
                with open(customers_data_file, 'w', encoding='utf-8') as f:
                    json.dump(customers_data, f, indent=4)
            except Exception as e:
                print(f"Error persisting customers_data.json: {e}")

        # Sync to MongoDB if connected
        if (contact_added or address_added) and mongo_db is not None:
            try:
                collection = mongo_db['customers']
                for k in matching_keys:
                    doc = {
                        '_id': k,
                        'customer': k,
                        'addresses': customers_data[k].get('addresses', []),
                        'contacts': customers_data[k].get('contacts', []),
                        'updatedAt': datetime.utcnow()
                    }
                    collection.replace_one({'_id': k}, doc, upsert=True)
            except Exception as ex_mongo:
                print(f"Error syncing customer data to MongoDB: {ex_mongo}")

    data['contact_added'] = contact_added
    data['address_added'] = address_added
    data['customers'] = customers_data
    return data

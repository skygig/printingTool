"""Purchase order comparison and safe archive names, shared with Outlook sync."""

import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation


def normalized(value):
    return re.sub(r'\s+', ' ', str(value if value is not None else '')).strip().casefold()


def customer_key(value):
    key = normalized(value)
    return 'jord' if key == 'jords' else key


def safe_path_component(value):
    value = str(value or '').strip()
    if (not value or value in ('.', '..') or
            re.search(r'[<>:"/\\|?*\x00-\x1f]', value) or value.endswith(('.', ' ')) or
            re.match(r'^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)', value, re.I)):
        raise ValueError('Invalid order number or file name for the storage folder.')
    return value


def record_timestamp(record):
    times = []
    for key in ('updated_at', 'created_at', 'accepted_at', 'rejected_at', 'read_at'):
        value = record.get(key)
        try:
            if not isinstance(value, datetime):
                value = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            times.append(value.timestamp())
        except (TypeError, ValueError):
            pass
    return max(times, default=0)


def _first(item, *keys, default=''):
    for key in keys:
        value = item.get(key)
        if value is not None and str(value).strip() != '':
            return value
    return default


def _number(value):
    try:
        number = Decimal(str(value).replace(',', '').strip())
        return str(number.normalize()) if number.is_finite() else normalized(value)
    except InvalidOperation:
        return normalized(value)


def _date(value):
    value = normalized(value)
    for fmt in ('%Y-%m-%d', '%m/%d/%Y', '%m/%d/%y', '%d-%b-%y', '%d-%b-%Y'):
        try:
            return datetime.strptime(value.split(' ')[0], fmt).date().isoformat()
        except ValueError:
            pass
    return value


def compare_purchase_orders(older, newer):
    if not older or not newer:
        return False, []
    differences = []
    for key in ('customer', 'customer_po', 'customer_contact', 'need_by_date', 'ship_to', 'notes', 'received_date'):
        old = older.get(key)
        new = newer.get(key)
        if key == 'received_date':
            old = old or older.get('outbound_date')
            new = new or newer.get('outbound_date')
        elif key == 'notes':
            old = old or older.get('outbound_notes')
            new = new or newer.get('outbound_notes')
        clean = _date if key in ('received_date', 'need_by_date') else customer_key if key == 'customer' else normalized
        if clean(old) != clean(new):
            differences.append(key)

    def item_signature(item):
        return (
            _number(_first(item, 'line_num', 'rms_line_num')),
            normalized(_first(item, 'part_no', 'part_num', 'item_code')),
            normalized(_first(item, 'desc', 'description', 'customer_description', 'part_received')),
            _number(_first(item, 'qty', 'quantity', 'customer_qty', default='1')),
            _date(_first(item, 'need_by_date', 'rms_need_by_date', 'customer_promise_date')),
            normalized(item.get('manufacturer')), normalized(item.get('vendor')),
            normalized(item.get('notes')), normalized(item.get('hs_code')),
        )
    old_items = older.get('items') or []
    new_items = newer.get('items') or []
    if len(old_items) != len(new_items):
        differences.append('items_count')
    if sorted(map(item_signature, old_items)) != sorted(map(item_signature, new_items)):
        differences.append('items')
    return bool(differences), differences

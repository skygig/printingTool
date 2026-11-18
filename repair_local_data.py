"""Recover the specific incomplete timestamp write produced by older versions.

No missing timestamp is guessed. Complete preceding JSON fields are retained,
and the original bytes are backed up before an explicit --apply operation.
"""

import argparse
import json
from pathlib import Path
import re
import shutil
import uuid

from storage import file_lock, write_json


def recover_timestamp_write(text):
    try:
        return json.loads(text), False
    except json.JSONDecodeError as error:
        if error.pos != len(text):
            raise ValueError('This is not an incomplete timestamp write; restore a valid backup.') from error
    prefix = re.sub(r',\s*"created_at"\s*:\s*\Z', '', text)
    if prefix == text:
        raise ValueError('The damaged field is not a recoverable created_at timestamp.')
    stack = []
    quoted = escaped = False
    for character in prefix:
        if quoted:
            if escaped:
                escaped = False
            elif character == '\\':
                escaped = True
            elif character == '"':
                quoted = False
        elif character == '"':
            quoted = True
        elif character in '[{':
            stack.append(']' if character == '[' else '}')
        elif character in ']}':
            if not stack or stack.pop() != character:
                raise ValueError('The JSON structure cannot be recovered safely.')
    if quoted or not stack:
        raise ValueError('The JSON structure cannot be recovered safely.')
    recovered = json.loads(prefix + ''.join(reversed(stack)))
    if not isinstance(recovered, (dict, list)):
        raise ValueError('Expected an order or notification collection.')
    return recovered, True


def repair_file(path, apply=False):
    path = Path(path)
    with file_lock(path):
        data, damaged = recover_timestamp_write(path.read_text(encoding='utf-8'))
        backup = None
        if damaged and apply:
            backup = path.with_name(path.name + '.corrupt-backup-' + uuid.uuid4().hex)
            shutil.copy2(path, backup)
            write_json(path, data)
        return data, damaged, backup


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='*', default=['pending_orders_local.json', 'warehouse_notifications.json'])
    parser.add_argument('--apply', action='store_true', help='Back up and repair matching damaged files.')
    arguments = parser.parse_args()
    for filename in arguments.files:
        data, damaged, backup = repair_file(filename, apply=arguments.apply)
        print(f'{filename}: {len(data)} records; ' + ('recovered' if backup else 'recoverable' if damaged else 'valid'))
        if backup:
            print(f'Original backup: {backup.resolve()}')

"""Regression tests using disposable workbooks, files and mocked services."""

import base64
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

import openpyxl
import app as warehouse
import outlook_po_sync as outlook
from storage import file_lock, read_json, update_json, write_json
from test_app import TestDocumentGeneratorApp as _LegacyTests, PROJECT_DIR

isolated_setup = _LegacyTests.setUp


OLD_HEADERS = [
    'Date', 'RMS P.O', 'Part Received', 'Vendor', 'Promise date', 'Notes', 'Vendor Contact',
    'Received Date', 'Carrier', 'Tracking', 'L', 'W', 'H', 'Weight', 'Inbound Shipping Charges',
    'Date', 'Customer', 'Customer P.O', 'RMS Invoice #', 'Ship To', 'Line #', 'HS code',
    'Shipped', 'Invoice Status', 'L', 'W', 'H', 'Weight', 'Carrier', 'Tracking',
    'Crating/ Handling charges', 'Ship out Charges', 'Customer contact', 'Notes',
]
NEW_HEADERS = [
    'Date', 'Customer', 'Customer P.O', 'Line #', 'Description', 'QTY', 'Ship To',
    'Customer contact', 'HS code', 'Promise date', 'Date', 'RMS P.O', 'Line No.',
    'Description', 'QTY', 'Part No.', 'Manufacturer', 'Vendor', 'Promise date', 'Notes',
    'Vendor Contact', 'Received Date', 'Carrier', 'Tracking', 'L', 'W', 'H', 'Weight',
    'Receiving Notes', 'L', 'W', 'H', 'Weight', 'Carrier', 'Tracking', 'Customer contact',
    'Notes', 'Shipped', 'Packaging/ Handling charges', 'Invoice Status',
]


class WarehouseRegressionTests(unittest.TestCase):
    def setUp(self):
        isolated_setup(self)
        self.directory = Path(self.temp_dir.name)
        self.use_workbook()

    def use_workbook(self, new=False, count=2):
        path = self.directory / ('new.xlsx' if new else 'old.xlsx')
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = 'Main'
        if new:
            sections = [''] * 40
            sections[0], sections[10] = 'Customer P.O', 'RMS P.O'
            sheet.append(sections)
        sheet.append(NEW_HEADERS if new else OLD_HEADERS)
        for index in range(count):
            row = [''] * (40 if new else 34)
            if new:
                for col, value in {2: 'GE', 3: 'PO-1', 4: str(index + 1), 5: 'Seal', 6: 3,
                                   7: '10 Main Street', 12: 'RMS-1', 13: str(index + 1),
                                   14: 'Seal', 15: 3, 16: f'SKU-{index + 1}'}.items():
                    row[col - 1] = value
            else:
                for col, value in {2: 'RMS-1', 3: f'QTY 3 PN SKU-{index + 1} Seal',
                                   17: 'GE', 18: 'PO-1', 20: '10 Main Street',
                                   21: str(index + 1)}.items():
                    row[col - 1] = value
            sheet.append(row)
        workbook.save(path)
        workbook.close()
        warehouse.CURRENT_DB_PATH = str(path)
        warehouse.CURRENT_DB_NAME = path.name
        warehouse.CURRENT_SHEET = 'Main'
        warehouse.CURRENT_HEADER_ROW = 2 if new else 1
        warehouse.EXCEL_SHEETS = ['Main']
        self.path = path

    def record(self, line='1'):
        return next(row for row in warehouse.load_current_database() if row['line_num'] == line)

    def update(self, changes, line='1', **body):
        record = self.record(line)
        return self.app.post('/api/update-records', json={
            'updates': [{'row_id': record['row_id'], 'row_hash': record['row_hash'], **changes}], **body})

    def sign_in(self, username):
        with self.app.session_transaction() as session:
            session.clear()
            session.update(username=username, role=warehouse.USERS[username]['role'])

    def test_shipping_email_preview_never_contacts_mailgun(self):
        record = {**self.record(), 'outbound_tracking': 'TRACK-PREVIEW', 'boxes': [
            {'box_num': 1, 'weight': '10', 'l': '8', 'w': '6', 'h': '4'},
            {'box_num': 2, 'weight': '12', 'l': '9', 'w': '7', 'h': '5'},
        ]}
        with patch('urllib.request.urlopen') as send:
            response = self.app.post('/api/shipping-email-preview', json={
                'customer_emails': ['buyer@example.test', 'buyer@example.test'], 'record': record})
        self.assertEqual(response.status_code, 200)
        draft = response.get_json()
        self.assertEqual(draft['customer_emails'], ['buyer@example.test'])
        self.assertIn('Customer P.O. #PO-1', draft['subject'])
        self.assertIn('TRACK-PREVIEW', draft['body'])
        self.assertIn('Box #2: Weight: 12', draft['body'])
        send.assert_not_called()

    def test_confirmed_shipping_email_uses_edited_recipient_subject_and_message(self):
        from unittest.mock import MagicMock
        from urllib.parse import parse_qs

        message = 'Dear buyer,\n\nUse dock <B> & call on arrival.\nRMS Team'
        result = MagicMock()
        result.__enter__.return_value = result
        result.read.return_value = b'{"message":"Queued"}'
        with patch.dict(os.environ, {'MAILGUN_API_KEY': 'test-key', 'MAILGUN_DOMAIN': 'mail.example.test'}):
            with patch('urllib.request.urlopen', return_value=result) as send:
                response = self.app.post('/api/send-email', json={
                    'record': self.record(), 'customer_emails': ['edited@example.test'],
                    'email_subject': 'Revised dispatch notice', 'email_body': message})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()['success'])
        self.assertEqual(send.call_count, 2)
        customer, team = [parse_qs(call.args[0].data.decode()) for call in send.call_args_list]
        self.assertEqual(customer['to'], ['edited@example.test'])
        self.assertEqual(customer['subject'], ['Revised dispatch notice'])
        for email in (customer, team):
            self.assertEqual(email['text'], [message])
            self.assertIn('Use dock &lt;B&gt; &amp; call on arrival.', email['html'][0])
            self.assertNotIn('Customer P.O.</td>', email['html'][0])

    def test_unedited_shipping_preview_preserves_formatted_email(self):
        from unittest.mock import MagicMock
        from urllib.parse import parse_qs

        record = self.record()
        draft = self.app.post('/api/shipping-email-preview', json={
            'record': record, 'customer_email': 'buyer@example.test'}).get_json()
        result = MagicMock()
        result.__enter__.return_value = result
        result.read.return_value = b'{}'
        with patch.dict(os.environ, {'MAILGUN_API_KEY': 'test-key', 'MAILGUN_DOMAIN': 'mail.example.test'}):
            with patch('urllib.request.urlopen', return_value=result) as send:
                response = self.app.post('/api/send-email', json={
                    'record': record, 'customer_emails': draft['customer_emails'],
                    'email_subject': draft['subject'], 'email_body': draft['body']})
        self.assertEqual(response.status_code, 200)
        email = parse_qs(send.call_args_list[0].args[0].data.decode())
        self.assertEqual(email['text'], [draft['body']])
        self.assertIn('<table', email['html'][0])

    def test_invalid_email_edits_cannot_send(self):
        for edits in ({'email_subject': '', 'email_body': 'Message'},
                      {'email_subject': 'Subject\r\nBcc: wrong@example.test', 'email_body': 'Message'},
                      {'email_subject': 'Subject', 'email_body': '   '},
                      {'email_subject': 'Subject', 'email_body': 'X' * 50001},
                      {'email_subject': 'Subject', 'email_body': {'invalid': 'object'}},
                      {'email_subject': 'Subject'}):
            with self.subTest(edits=tuple(edits)), patch('urllib.request.urlopen') as send:
                response = self.app.post('/api/send-email', json={
                    'record': self.record(), 'customer_email': 'buyer@example.test', **edits})
                self.assertEqual(response.status_code, 400)
                send.assert_not_called()

    def test_email_preview_enforces_existing_permissions_and_validates_inputs(self):
        with patch('urllib.request.urlopen') as send:
            self.app.post('/api/logout')
            self.assertEqual(self.app.post('/api/shipping-email-preview', json={}).status_code, 401)
            self.sign_in('accounting')
            self.assertEqual(self.app.post('/api/shipping-email-preview', json={}).status_code, 403)
            self.sign_in('warehouse')
            for payload in ({}, {'customer_email': 'buyer@example.test', 'record': 'bad'},
                            {'customer_email': 'invalid', 'record': self.record()}):
                self.assertEqual(self.app.post('/api/shipping-email-preview', json=payload).status_code, 400)
            send.assert_not_called()

    def test_clearing_cells_and_partial_invoice_update(self):
        self.assertEqual(self.update({'invoice_date': '11/18/2026', 'invoice_number': 'INV-1',
                                     'outbound_tracking': 'TRACK-1'}).status_code, 200)
        self.assertEqual(self.update({'invoice_date': '11/19/2026'}).status_code, 200)
        self.assertEqual(self.record()['invoice_status'], 'Invoiced')
        self.assertEqual(self.update({'invoice_number': '', 'outbound_tracking': ''}).status_code, 200)
        record = self.record()
        self.assertEqual(record['invoice_number'], '')
        self.assertEqual(record['rms_invoice'], '')
        self.assertEqual(record['outbound_tracking'], '')
        self.assertEqual(record['invoice_status'], 'To Be Invoiced')

    def test_invoice_date_alone_changes_the_row_version(self):
        self.update({'invoice_date': '11/18/2026', 'invoice_number': 'INV-1'})
        old = self.record()
        self.update({'invoice_date': '11/19/2026'})
        response = self.app.post('/api/update-records', json={'updates': [
            {'row_id': old['row_id'], 'row_hash': old['row_hash'], 'outbound_notes': 'stale'}]})
        self.assertEqual(response.status_code, 409)

    def test_customer_line_updates_preserve_distinct_vendor_line_numbers(self):
        self.use_workbook(new=True)
        self.update({'rms_line_num': '500'})
        response = self.update({'line_num': '10'})
        self.assertEqual(response.status_code, 200)
        record = self.record('10')
        self.assertEqual(record['rms_line_num'], '500')

    def test_unchanged_legacy_photo_formulas_are_preserved(self):
        workbook = openpyxl.load_workbook(self.path)
        sheet = workbook['Main']
        _, photo, _ = warehouse.ensure_receiving_headers_excel(sheet, 1)
        formula = '=HYPERLINK("file:///Z:/photo.jpg", "photo.jpg")'
        sheet.cell(row=2, column=photo).value = formula
        workbook.save(self.path)
        workbook.close()
        self.assertEqual(self.update({'photo': formula, 'inbound_notes': 'Received'}).status_code, 200)
        workbook = openpyxl.load_workbook(self.path)
        try:
            self.assertEqual(workbook['Main'].cell(row=2, column=photo).data_type, 'f')
        finally:
            workbook.close()

    def test_overlong_excel_text_is_rejected_without_truncating_data(self):
        original = self.path.read_bytes()
        response = self.update({'outbound_notes': 'x' * 32768})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.path.read_bytes(), original)

    def test_payables_do_not_overwrite_receivables(self):
        self.sign_in('accounting')
        self.assertEqual(self.update({'vendor_invoice_date': '11/17/2026', 'vendor_invoice_number': 'V-22',
                                     'vendor_payment_reference': 'WIRE-22'}).status_code, 200)
        self.assertEqual(self.update({'invoice_date': '11/18/2026', 'invoice_number': 'C-33',
                                     'payment_reference': 'CHECK-33'}).status_code, 200)
        record = self.record()
        self.assertEqual((record['vendor_invoice_number'], record['invoice_number']), ('V-22', 'C-33'))
        self.assertEqual((record['vendor_payment_reference'], record['payment_reference']), ('WIRE-22', 'CHECK-33'))
        self.assertEqual(record['vendor_invoice_status'], 'Invoiced')
        self.assertEqual(record['invoice_status'], 'Invoiced')

    def test_role_restrictions_and_first_tracking_save(self):
        self.sign_in('accounting')
        self.assertEqual(self.update({'received_date': '11/18/2026'}).status_code, 403)
        self.assertEqual(self.app.post('/api/generate', json={'qty': 1}).status_code, 403)
        self.sign_in('warehouse')
        self.assertEqual(self.update({'invoice_number': 'NOT-ALLOWED'}).status_code, 403)
        self.assertEqual(self.update({'inbound_tracking': 'IN-1'}, section='receiving').status_code, 200)
        self.assertEqual(self.update({'outbound_tracking': 'OUT-1'}, section='shipping').status_code, 200)
        self.assertEqual(self.update({'inbound_notes': 'edit'}, section='receiving').status_code, 403)
        self.assertEqual(self.update({'outbound_notes': 'edit'}, section='shipping').status_code, 403)

    def test_auth_is_enforced_with_testing_enabled(self):
        self.app.post('/api/logout')
        self.assertEqual(self.app.get('/api/records').status_code, 401)
        self.sign_in('warehouse')
        with self.app.session_transaction() as session:
            session['role'] = 'admin'
        self.assertEqual(self.app.post('/api/save-order', json={}).status_code, 403)

    def test_invalid_updates_do_not_write(self):
        original = self.path.read_bytes()
        for updates in ([], 'wrong', [{}], [{'row_id': 1, 'row_hash': 'x'}],
                        [{'row_id': True, 'row_hash': 'x'}], [{'row_id': 999, 'row_hash': 'x'}],
                        [{'row_id': 2, 'outbound_notes': 'missing version'}]):
            with self.subTest(updates=updates):
                self.assertEqual(self.app.post('/api/update-records', json={'updates': updates}).status_code, 400)
                self.assertEqual(self.path.read_bytes(), original)

    def test_batch_conflict_rolls_back_all_rows(self):
        first, second = self.record('1'), self.record('2')
        original = self.path.read_bytes()
        result = self.app.post('/api/update-records', json={'updates': [
            {'row_id': first['row_id'], 'row_hash': first['row_hash'], 'outbound_notes': 'new'},
            {'row_id': second['row_id'], 'row_hash': 'stale', 'outbound_notes': 'new'},
        ]})
        self.assertEqual(result.status_code, 409)
        self.assertEqual(self.path.read_bytes(), original)

    def test_excel_failure_leaves_original_bytes_intact(self):
        original = self.path.read_bytes()
        with patch('storage.os.replace', side_effect=PermissionError('Excel is open')):
            response = self.update({'outbound_notes': 'new'})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.directory.glob('.old.xlsx.*')))

    def test_two_processes_preserve_changes_to_different_rows(self):
        code = '''import sys
from pathlib import Path
from app import update_excel_records
Path(sys.argv[3]).write_text('ready')
update_excel_records(sys.argv[1], 'Main', 1, [{'row_id': int(sys.argv[2]), 'outbound_notes': sys.argv[2]}])
'''
        processes = []
        with file_lock(self.path):
            for row in (2, 3):
                ready = self.directory / f'ready-{row}'
                processes.append(subprocess.Popen([sys.executable, '-c', code, str(self.path), str(row), str(ready)],
                                                   cwd=PROJECT_DIR, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
            deadline = time.monotonic() + 5
            while not all((self.directory / f'ready-{row}').exists() for row in (2, 3)) and time.monotonic() < deadline:
                time.sleep(0.02)
        for process in processes:
            output, error = process.communicate(timeout=20)
            self.assertEqual(process.returncode, 0, (output, error))
        self.assertEqual(self.record('1')['outbound_notes'], '2')
        self.assertEqual(self.record('2')['outbound_notes'], '3')

    def test_rows_after_large_blank_gap_are_read_and_not_overwritten(self):
        workbook = openpyxl.load_workbook(self.path)
        sheet = workbook['Main']
        for column in range(1, 35):
            sheet.cell(row=200, column=column).value = sheet.cell(row=3, column=column).value
        sheet.cell(row=200, column=21).value = '200'
        workbook.save(self.path)
        workbook.close()
        self.assertEqual(len(warehouse.load_current_database()), 3)
        response = self.app.post('/api/save-order', json={'customer': 'GE', 'customer_po': 'NEW-2',
                                  'items': [{'line_num': '1', 'desc': 'New seal', 'qty': '2', 'part_no': 'S-2'}]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(next(r for r in warehouse.load_current_database() if r['customer_po'] == 'NEW-2')['row_id'], 201)

    def test_invalid_upload_does_not_change_the_selected_database(self):
        path, original = warehouse.CURRENT_DB_PATH, self.path.read_bytes()
        for filename, contents in [('app.py', b'bad'), ('bad.xlsx', b'not a workbook'), ('old.xls', b'old')]:
            result = self.app.post('/api/upload-database', data={'file': (io.BytesIO(contents), filename)})
            self.assertEqual(result.status_code, 400)
            self.assertEqual(warehouse.CURRENT_DB_PATH, path)
            self.assertEqual(self.path.read_bytes(), original)

    def test_shared_database_path_survives_restart_and_disconnect(self):
        warehouse.save_db_config()
        self.assertEqual(read_json(warehouse.CONFIG_PATH)['file_path'], str(self.path))
        self.path.unlink()
        warehouse.CURRENT_DB_PATH = warehouse.CURRENT_DB_NAME = None
        warehouse.load_db_config()
        self.assertEqual(warehouse.CURRENT_DB_PATH, str(self.path))
        self.assertEqual(self.app.get('/api/records').status_code, 503)

    def test_stale_database_selection_is_rejected(self):
        context = self.app.get('/api/records').headers['X-Database-Context']
        warehouse.CURRENT_HEADER_ROW = 2
        response = self.app.post('/api/save-order', headers={'X-Database-Context': context},
                                 json={'customer': 'GE', 'customer_po': 'DO-NOT-SAVE'})
        self.assertEqual(response.status_code, 409)

    def media_record(self, pdf=False):
        return {'id': '64b0f9f3f9f3f9f3f9f3f9f3',
                'pdf' if pdf else 'image': ('data:application/pdf;filename=generated.pdf;base64,' if pdf else 'data:image/png;base64,') +
                base64.b64encode(b'%PDF-1.4\nfixture' if pdf else b'\x89PNG\r\n\x1a\nfixture').decode()}

    def link(self, pdf=False):
        record = self.record()
        return self.app.post('/api/link-receiving-documents' if pdf else '/api/link-shipping-images', json={
            'document_ids' if pdf else 'image_ids': [self.media_record(pdf)['id']],
            'folder_path': str(self.directory / 'attachments'), 'row_id': record['row_id'],
            'row_hash': record['row_hash'], 'customer_po': record['customer_po']})

    def test_scanner_copies_survive_excel_save_failure(self):
        with patch('app.fetch_from_scanner_api', return_value={'success': True, 'captures': [self.media_record()]}) as fetch:
            with patch('app.save_workbook', side_effect=PermissionError('Excel is open')):
                response = self.link()
        self.assertEqual(response.status_code, 500)
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(self.record()['captures'], [])

    def test_attachment_retry_deduplicates_links_and_preserves_extension(self):
        def fetch(endpoint, method='GET', payload=None):
            if method == 'POST':
                self.assertEqual(len(self.record()['captures']), 1)
                return {'success': False, 'error': 'offline'}
            return {'success': True, 'captures': [self.media_record()]}
        with patch('app.fetch_from_scanner_api', side_effect=fetch):
            self.assertEqual(self.link().status_code, 200)
            result = self.link()
        self.assertEqual(result.status_code, 200)
        self.assertIn('warning', result.get_json())
        self.assertEqual(len(self.record()['captures']), 1)
        self.assertEqual(len(list((self.directory / 'attachments').glob('*.png'))), 1)

    def test_jspdf_filename_metadata_is_supported(self):
        with patch('app.fetch_from_scanner_api', return_value={'success': True, 'documents': [self.media_record(True)]}):
            result = self.link(True)
        self.assertEqual(result.status_code, 200, result.get_json())
        self.assertEqual(len(self.record()['receiving_documents']), 1)

    def test_attachment_formula_round_trip_quotes_commas_and_unc(self):
        path = self.directory / 'a, "quoted" document.pdf'
        url = warehouse.excel_file_url(path)
        name = 'A, "quoted" document.pdf'
        formula = f'=HYPERLINK("{warehouse.excel_quote(url)}", "{warehouse.excel_quote(name)}")'
        self.assertEqual(warehouse.parse_captures(formula), [{'path': url, 'name': name}])
        self.assertEqual(warehouse.clean_local_path(url), str(path))
        self.assertEqual(warehouse.excel_file_url(r'Z:\RMS Orders\GE\one.pdf'), 'file:///Z:/RMS%20Orders/GE/one.pdf')
        self.assertEqual(warehouse.clean_local_path('file://server/share/one%20two.pdf'), os.path.normpath('//server/share/one two.pdf'))

    def test_revision_acceptance_preserves_operations_and_is_idempotent(self):
        self.use_workbook(new=True)
        self.update({'outbound_tracking': 'OUT-1', 'invoice_date': '11/18/2026', 'invoice_number': 'INV-1'})
        original_id = self.record()['row_id']
        pending = {'_id': 'PO-1', 'customer': 'GE', 'customer_po': 'PO-1', 'status': 'updated',
                   'ship_to': '20 Main Street', 'items': [
                       {'line_num': '1', 'part_no': 'SKU-1', 'desc': 'Updated seal', 'qty': '5'},
                       {'line_num': '3', 'part_no': 'SKU-3', 'desc': 'New seal', 'qty': '1'}]}
        write_json(warehouse.LOCAL_PENDING_FILE, {'PO-1': pending})
        for _ in range(2):
            response = self.app.post('/api/pending-orders/PO-1/accept')
            self.assertEqual(response.status_code, 200, response.get_json())
        record = self.record()
        self.assertEqual(record['row_id'], original_id)
        self.assertEqual(record['outbound_tracking'], 'OUT-1')
        self.assertEqual(record['invoice_number'], 'INV-1')
        self.assertEqual(record['customer_qty'], '5')
        self.assertEqual(record['customer_description'], 'Updated seal')
        self.assertEqual({r['line_num'] for r in warehouse.load_current_database()}, {'1', '3'})
        self.assertEqual(len(read_json(warehouse.WAREHOUSE_NOTIFS_FILE, list)), 1)

    def test_changed_pending_revision_requires_review(self):
        write_json(warehouse.LOCAL_PENDING_FILE, {'PO-1': {'_id': 'PO-1', 'customer_po': 'PO-1',
                   'customer': 'GE', 'status': 'pending', 'updated_at': '2026-11-18T12:00:00', 'items': [{'qty': '1'}]}})
        result = self.app.post('/api/pending-orders/PO-1/accept', json={'expected_updated_at': '2026-11-18T11:00:00'})
        self.assertEqual(result.status_code, 409)

    def test_reviewed_form_edits_are_persisted_and_stale_edits_are_rejected(self):
        pending = {'_id': 'PO-1', 'customer': 'GE', 'customer_po': 'PO-1', 'status': 'pending',
                   'items': [{'line_num': '1', 'part_no': 'SKU-1', 'desc': 'Seal', 'qty': '3'}]}
        write_json(warehouse.LOCAL_PENDING_FILE, {'PO-1': pending})
        edited_items = [{**pending['items'][0], 'desc': 'Reviewed seal', 'qty': '4'}]
        response = self.app.post('/api/pending-orders/PO-1/accept', json={'items': edited_items})
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(read_json(warehouse.LOCAL_PENDING_FILE)['PO-1']['items'], edited_items)
        self.assertEqual(self.app.post('/api/pending-orders/PO-1/accept', json={'items': edited_items}).status_code, 200)
        self.assertEqual(self.app.post('/api/pending-orders/PO-1/accept', json={'items': pending['items']}).status_code, 409)

    def test_offline_accepted_status_beats_older_cloud_pending_status(self):
        local = {'_id': 'PO-1', 'customer_po': 'PO-1', 'status': 'accepted', 'updated_at': '2026-11-18T12:00:00'}
        write_json(warehouse.LOCAL_PENDING_FILE, {'PO-1': local})
        database = unittest.mock.MagicMock()
        database['pending_orders'].find.return_value = [{**local, 'status': 'pending', 'updated_at': '2026-11-18T11:00:00'}]
        with patch('app.get_mongo_db', return_value=database):
            self.assertEqual(warehouse.pending_orders_map()['PO-1']['status'], 'accepted')

    def test_notification_identity_and_read_state_survive_mongodb(self):
        from bson import ObjectId
        notification = {'id': 'notif-stable', 'customer': 'GE', 'customer_po': 'PO-1', 'read': True}
        write_json(warehouse.WAREHOUSE_NOTIFS_FILE, [notification])
        database = unittest.mock.MagicMock()
        database['warehouse_notifications'].find.return_value = [{**notification, '_id': ObjectId(), 'read': False}]
        database['pending_orders'].find.return_value = []
        with patch('app.get_mongo_db', return_value=database):
            items = warehouse.load_warehouse_notifications()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['id'], 'notif-stable')
        self.assertTrue(items[0]['read'])

    def test_corrupt_json_is_never_replaced_with_empty_data(self):
        path = self.directory / 'damaged.json'
        path.write_text('{"unfinished":')
        with self.assertRaises(json.JSONDecodeError):
            update_json(path, lambda data: data.update(new=1))
        self.assertEqual(path.read_text(), '{"unfinished":')

    def test_known_timestamp_damage_is_recovered_without_guessing_values(self):
        from repair_local_data import repair_file, recover_timestamp_write
        damaged = '{"PO-1": {"customer_po": "PO-1", "items": [{"desc": "Seal"}], "created_at": '
        path = self.directory / 'pending.json'
        path.write_text(damaged)
        recovered, needed, backup = repair_file(path, apply=True)
        self.assertTrue(needed)
        self.assertEqual(recovered['PO-1']['items'], [{'desc': 'Seal'}])
        self.assertNotIn('created_at', recovered['PO-1'])
        self.assertEqual(backup.read_text(), damaged)
        self.assertEqual(read_json(path), recovered)
        with self.assertRaises(ValueError):
            recover_timestamp_write('{"important_field": ')

    def test_identical_outlook_attachment_does_not_reopen_accepted_order(self):
        pdf = self.directory / 'sample_pos' / 'ge_po_sample.pdf'
        first = outlook.process_po_pdf(str(pdf), base_storage_dir=str(self.directory / 'Orders'), expected_customer='GE')
        orders = read_json(outlook.LOCAL_PENDING_FILE)
        orders[first['_id']]['status'] = 'accepted'
        orders[first['_id']]['accepted_at'] = '2099-01-01T00:00:00'
        write_json(outlook.LOCAL_PENDING_FILE, orders)
        second = outlook.process_po_pdf(str(pdf), base_storage_dir=str(self.directory / 'Orders'), expected_customer='GE')
        self.assertEqual(second['status'], 'accepted')
        self.assertEqual(len(list((self.directory / 'Orders').rglob('*.pdf'))), 1)

    def test_sender_domain_matching_cannot_be_spoofed(self):
        for sender in ('buyer@ge.com.evil.example', 'ge.com@evil.example', 'buyer+jord.com@evil.example',
                       'GE <untrusted@example.com>'):
            self.assertIsNone(outlook.get_customer_from_sender(sender))
        self.assertEqual(outlook.get_customer_from_sender('Buyer <buyer@division.ge.com>'), 'GE')
        self.assertEqual(outlook.get_customer_from_sender('Staff <sales@rmsint.net>'), 'IGNORE_INTERNAL')

    def test_similar_address_never_replaces_a_different_street_number(self):
        from po_extractor import match_or_add_address
        customers = {'GE': {'addresses': ['100 Main Road, Atlanta, GA 30001'], 'contacts': []}}
        incoming = '900 Main Road, Atlanta, GA 30001'
        address, added = match_or_add_address(['GE'], incoming, customers)
        self.assertEqual(address, incoming)
        self.assertTrue(added)

    def test_single_item_po_differences_include_part_description_and_cleared_fields(self):
        old = {'customer': 'GE', 'ship_to': 'Old address', 'items': [{'line_num': '1', 'part_no': 'A', 'desc': 'Seal', 'qty': '2'}]}
        for changed in ({**old, 'ship_to': ''}, {**old, 'items': [{'line_num': '1', 'part_no': 'B', 'desc': 'Seal', 'qty': '2'}]},
                        {**old, 'items': [{'line_num': '1', 'part_no': 'A', 'desc': 'New seal', 'qty': '2'}]}):
            self.assertTrue(warehouse.check_po_has_differences(old, changed)[0])
        equal = copy.deepcopy(old)
        equal['items'][0]['qty'] = '2.0'
        self.assertFalse(warehouse.check_po_has_differences(old, equal)[0])

    @patch.dict(os.environ, {'MAILGUN_API_KEY': 'fixture', 'MAILGUN_DOMAIN': 'example.test'})
    def test_acknowledgement_delivery_failure_is_reported_as_failure(self):
        with patch('urllib.request.urlopen', side_effect=OSError('offline')):
            response = self.app.post('/api/send-email', json={'email_type': 'acknowledgement',
                                      'customer_email': 'buyer@example.test', 'items': []})
        self.assertEqual(response.status_code, 502)
        self.assertFalse(response.get_json()['success'])

    def test_box_dimensions_keep_empty_positions(self):
        boxes = warehouse.extract_box_details({'no_of_boxes': '3', 'outbound_l': '10, , 30', 'outbound_w': '2, 3, 4'})
        self.assertEqual([box['l'] for box in boxes], ['10', '', '30'])

    def test_multi_page_invoice_is_written_with_all_items_and_notes(self):
        import pypdf
        payload = {'customer_po': 'PO-MULTI', 'rms_po': 'RMS-MULTI', 'notes': ['Handle carefully'],
                   'free_replacement_note': 'Replacement', 'items': [
                       {'part_num': f'SKU-{index:03}', 'part_desc': 'Seal & <gasket>', 'qty': '1',
                        'backordered': '0', 'amount': 'US$1,234.56'} for index in range(1, 61)]}
        response = self.app.post('/api/generate', json=payload)
        self.assertEqual(response.status_code, 200, response.get_json())
        path = response.get_json()['files']['commercial_invoice']['path']
        reader = pypdf.PdfReader(path)
        text = '\n'.join(page.extract_text() for page in reader.pages)
        self.assertGreater(len(reader.pages), 1)
        for expected in ('SKU-001', 'SKU-060', '74,073.60', 'Handle carefully', 'Replacement'):
            self.assertIn(expected, text)

    def test_failed_document_generation_preserves_the_existing_files(self):
        payload = {'customer_po': 'STAGED-1', 'rms_po': 'RMS-1', 'qty': '2', 'part_num': 'S-1',
                   'amount': '10.00'}
        first = self.app.post('/api/generate', json=payload)
        self.assertEqual(first.status_code, 200)
        paths = [Path(item['path']) for item in first.get_json()['files'].values()]
        original = {path: path.read_bytes() for path in paths}
        second = self.app.post('/api/generate', json={**payload, 'amount': 'not an amount'})
        self.assertEqual(second.status_code, 400)
        for path in paths:
            self.assertEqual(path.read_bytes(), original[path])

    def test_manual_photo_upload_names_are_unique_and_stored_in_configured_folder(self):
        folder = self.directory / 'shared-photos'
        with patch.dict(os.environ, {'PHOTO_UPLOAD_DIR': str(folder)}):
            uploads = []
            for _ in range(2):
                response = self.app.post('/api/upload-photo', data={'file': (io.BytesIO(b'\x89PNG\r\n\x1a\nfixture'), 'photo.png')})
                self.assertEqual(response.status_code, 200)
                uploads.append(response.get_json())
            self.assertNotEqual(uploads[0]['filename'], uploads[1]['filename'])
            self.assertTrue(all(Path(upload['path']).parent == folder for upload in uploads))
            preview = self.app.get(uploads[0]['url'])
            self.assertEqual(preview.status_code, 200)
            preview.close()

    def test_outlook_unsorted_messages_and_failures_keep_retry_checkpoints(self):
        from datetime import datetime, timedelta
        from types import SimpleNamespace, ModuleType
        from unittest.mock import MagicMock

        class Messages(list):
            def Sort(self, *args):
                raise RuntimeError('Outlook sort is unavailable')

        def message(minutes_ago):
            attachment = SimpleNamespace(FileName='PO.pdf', SaveAsFile=lambda path: Path(path).write_bytes(b'%PDF-1.4'))
            class Attachments(list):
                Count = 1
            return SimpleNamespace(ReceivedTime=datetime.now() - timedelta(minutes=minutes_ago),
                                   SenderEmailType='SMTP', SenderEmailAddress='buyer@ge.com', SenderName='Buyer',
                                   Subject='Purchase Order', Attachments=Attachments([attachment]),
                                   UnRead=True, Categories='', Save=MagicMock())

        old, recent = message(20), message(0)
        inbox = SimpleNamespace(Items=Messages([old, recent]), EntryID='inbox-fixture')
        client = ModuleType('win32com.client')
        client.Dispatch = lambda name: SimpleNamespace(GetNamespace=lambda name: SimpleNamespace(GetDefaultFolder=lambda number: inbox))
        package = ModuleType('win32com')
        package.client = client
        with patch.dict(sys.modules, {'win32com': package, 'win32com.client': client}):
            with patch('outlook_po_sync.process_po_pdf', return_value={'customer_po': 'PO-1'}) as process:
                outlook.scan_outlook_desktop_inbox(base_storage_dir=str(self.directory / 'archive'))
                self.assertEqual(process.call_count, 1)
                self.assertEqual(process.call_args.kwargs['base_storage_dir'], str(self.directory / 'archive'))
                self.assertFalse(recent.UnRead)
            recent.Categories = ''
            recent.UnRead = True
            previous = read_json(outlook.SYNC_STATE_FILE)
            with patch('outlook_po_sync.process_po_pdf', side_effect=OSError('shared drive is offline')):
                outlook.scan_outlook_desktop_inbox()
            self.assertTrue(recent.UnRead)
            self.assertEqual(read_json(outlook.SYNC_STATE_FILE), previous)


# Avoid collecting the imported legacy test class a second time.
del _LegacyTests

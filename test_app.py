import os
import json
import unittest
import unittest.mock
from app import app

class TestDocumentGeneratorApp(unittest.TestCase):
    def setUp(self):
        app.config['TESTING'] = True
        self.app = app.test_client()
        import app as app_module
        app_module.CURRENT_DB_NAME = 'Warehouse_Tracking_sheet_1.xlsx'
        app_module.CURRENT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'Warehouse_Tracking_sheet_1.xlsx')
        app_module.CURRENT_SHEET = 'Main'
        app_module.CURRENT_HEADER_ROW = 1



    def test_api_records_endpoint(self):
        print("Testing /api/records endpoint...")
        response = self.app.get('/api/records')
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)
        self.assertTrue(isinstance(data, list))
        self.assertTrue(len(data) > 0)
        print(f"  API returned {len(data)} records successfully.")

    def test_api_generate_endpoint(self):
        print("Testing /api/generate endpoint...")
        test_payload = {
            'date': '06/07/2026',
            'order_date': '05/01/2026',
            'customer_po': '42300191168',
            'rms_po': '9679',
            'ref_num': '191168-9679',
            'tax_id': '36-4426459',
            'line_num': '1',
            'part_num': '1-503-24-065',
            'part_desc': 'TEFLON SEAL (TEST_RUN)',
            'description': 'TEFLON SEAL (TEST_RUN)',
            'qty': '6',
            'backordered': '0',
            'hs_code': '3926.90.9985',
            'amount': '250.00',
            'weight': '2LBS',
            'size': '13x11x5',
            'ship_to_address': 'GE Energy Parts\nEnergy Services - Energy Parts COE\n4955 Mason Road\nAtlanta, GA 30349',
            'sold_to_address': 'GE Energy Parts\nEnergy Services - Energy Parts COE\n4955 Mason Road\nAtlanta, GA 30349',
            'notes': ['1. Test Note 1', '2. Test Note 2'],
            'free_replacement_note': 'Free replacement'
        }
        
        response = self.app.post(
            '/api/generate',
            data=json.dumps(test_payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)
        self.assertTrue(data['success'])
        self.assertIn('files', data)
        
        # Verify files are written to disk
        ps_path = data['files']['printing_slip']['path']
        ci_path = data['files']['commercial_invoice']['path']
        label_path = data['files']['part_labels']['path']
        
        self.assertTrue(os.path.exists(ps_path), f"Packing slip file not found: {ps_path}")
        self.assertTrue(os.path.exists(ci_path), f"Commercial Invoice file not found: {ci_path}")
        self.assertTrue(os.path.exists(label_path), f"Label file not found: {label_path}")
        
        print("  All three files generated and written to Outputs successfully.")
        print(f"    PS: {ps_path}")
        print(f"    CI: {ci_path}")
        print(f"    Label: {label_path}")

    def test_api_generate_endpoint_multiple_items(self):
        print("Testing /api/generate endpoint with multiple items...")
        test_payload = {
            'date': '06/07/2026',
            'order_date': '05/01/2026',
            'customer_po': '42300191168-MULTI',
            'rms_po': '9679',
            'ref_num': '191168-9679-MULTI',
            'tax_id': '36-4426459',
            'weight': '4LBS',
            'size': '13x11x10',
            'ship_to_address': 'GE Energy Parts\nAtlanta, GA 30349',
            'sold_to_address': 'GE Energy Parts\nAtlanta, GA 30349',
            'notes': ['1. Multi Item test note'],
            'free_replacement_note': 'Free replacement',
            'items': [
                {
                    'rms_po': '9679',
                    'line_num': '1',
                    'part_received': 'QTY 2 PN 1-503-24-065 TEFLON SEAL',
                    'part_num': '1-503-24-065',
                    'part_desc': 'TEFLON SEAL',
                    'qty': '2',
                    'backordered': '0',
                    'hs_code': '3926.90.9985',
                    'amount': '120.00'
                },
                {
                    'rms_po': '9680',
                    'line_num': '2',
                    'part_received': 'QTY 3 PN 2-300-11-233 GASKET',
                    'part_num': '2-300-11-233',
                    'part_desc': 'GASKET',
                    'qty': '3',
                    'backordered': '1',
                    'hs_code': '3926.90.9985',
                    'amount': '80.00'
                }
            ]
        }
        
        response = self.app.post(
            '/api/generate',
            data=json.dumps(test_payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)
        self.assertTrue(data['success'])
        self.assertIn('files', data)
        
        # Verify files are written to disk
        ps_path = data['files']['printing_slip']['path']
        ci_path = data['files']['commercial_invoice']['path']
        label_path = data['files']['part_labels']['path']
        
        self.assertTrue(os.path.exists(ps_path), f"Packing slip file not found: {ps_path}")
        self.assertTrue(os.path.exists(ci_path), f"Commercial Invoice file not found: {ci_path}")
        self.assertTrue(os.path.exists(label_path), f"Label file not found: {label_path}")
        
        print("  All multiple items files generated and written to Outputs successfully.")

    def test_database_picker_api(self):
        print("Testing Database Picker and Upload endpoints...")
        
        # Test 1: Get DB Status
        response = self.app.get('/api/db-status')
        self.assertEqual(response.status_code, 200)
        status = json.loads(response.data)
        self.assertIn('filename', status)
        self.assertIn('sheet_name', status)
        self.assertIn('sheets', status)
        print("  /api/db-status verified.")
        
        # Test 2: Verify CSV upload is rejected
        import io
        csv_content = "Inbound Date,RMS P.O.\n06/07/2026,9999\n"
        data = {
            'file': (io.BytesIO(csv_content.encode('utf-8')), 'test_mock_db.csv')
        }
        response = self.app.post(
            '/api/upload-database',
            data=data,
            content_type='multipart/form-data'
        )
        self.assertEqual(response.status_code, 400)
        res = json.loads(response.data)
        self.assertIn('Unsupported file format', res['error'])
        print("  /api/upload-database CSV rejection verified.")

        # Test 3: Upload a sample XLSX database
        import openpyxl
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "MainSheet"
        headers = [
            "Inbound Date", "RMS P.O.", "Part Received/QTY/PN", "Vendor", "Promise Date",
            "Inbound Notes", "Vendor Contact", "Received Date", "Inbound Carrier", "Inbound Tracking",
            "Inbound L", "Inbound W", "Inbound H", "Inbound Weight", "Inbound Charges",
            "Outbound Date", "Customer", "Customer P.O.", "RMS Invoice", "Ship To",
            "Line Num", "HS Code", "Shipped Date", "Invoice Status", "Outbound L",
            "Outbound W", "Outbound H", "Outbound Weight", "Outbound Carrier", "Outbound Tracking",
            "Crating Charges", "Shipping Charges", "Customer Contact", "Outbound Notes"
        ]
        ws.append(headers)
        row_data = [""] * 34
        row_data[1] = "8888"
        row_data[2] = "PART_B QTY 5 PN 789-012"
        row_data[16] = "CUST_B"
        row_data[17] = "42300000001"
        ws.append(row_data)
        
        excel_file = io.BytesIO()
        wb.save(excel_file)
        excel_file.seek(0)
        
        data_xlsx = {
            'file': (excel_file, 'test_mock_db.xlsx')
        }
        
        response = self.app.post(
            '/api/upload-database',
            data=data_xlsx,
            content_type='multipart/form-data'
        )
        self.assertEqual(response.status_code, 200)
        upload_res = json.loads(response.data)
        self.assertTrue(upload_res['success'])
        self.assertEqual(upload_res['type'], 'excel')
        self.assertEqual(upload_res['filename'], 'test_mock_db.xlsx')
        self.assertIn('sheets', upload_res)
        self.assertEqual(upload_res['sheets'], ['MainSheet'])
        self.assertTrue(len(upload_res['records']) > 0)
        self.assertEqual(upload_res['records'][0]['rms_po'], '8888')
        print("  /api/upload-database XLSX upload verified.")
        
        # Cleanup mock file
        mock_file_path_xlsx = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'test_mock_db.xlsx')
        if os.path.exists(mock_file_path_xlsx):
            os.remove(mock_file_path_xlsx)

        # Test 4: Load a sheet with a custom header row number
        wb_offset = openpyxl.Workbook()
        ws_offset = wb_offset.active
        ws_offset.title = "OffsetSheet"
        ws_offset.append(["Garbage Title Row", "", "", ""]) # Row 1
        ws_offset.append(headers) # Row 2
        row_offset = [""] * 34
        row_offset[1] = "7777"
        row_offset[2] = "PART_C QTY 3 PN 345-678"
        row_offset[16] = "CUST_C"
        row_offset[17] = "42300000002"
        ws_offset.append(row_offset) # Row 3
        
        excel_file_offset = io.BytesIO()
        wb_offset.save(excel_file_offset)
        excel_file_offset.seek(0)
        
        data_offset = {
            'file': (excel_file_offset, 'test_header_offset.xlsx')
        }
        
        response = self.app.post(
            '/api/upload-database',
            data=data_offset,
            content_type='multipart/form-data'
        )
        self.assertEqual(response.status_code, 200)
        
        response = self.app.post(
            '/api/load-sheet',
            data=json.dumps({
                'sheet_name': 'OffsetSheet',
                'header_row': 2
            }),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        load_res = json.loads(response.data)
        self.assertTrue(load_res['success'])
        self.assertEqual(load_res['header_row'], 2)
        self.assertTrue(len(load_res['records']) > 0)
        self.assertEqual(load_res['records'][0]['row_id'], 3)
        self.assertEqual(load_res['records'][0]['rms_po'], '7777')
        print("  /api/load-sheet with header_row offset verified.")
        
        # Test 5: Verify db_config.json is created and loaded correctly
        config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'db_config.json')
        self.assertTrue(os.path.exists(config_path), "db_config.json was not created.")
        
        with open(config_path, 'r', encoding='utf-8') as f:
            config_data = json.load(f)
            
        self.assertEqual(config_data['filename'], 'test_header_offset.xlsx')
        self.assertEqual(config_data['sheet_name'], 'OffsetSheet')
        self.assertEqual(config_data['header_row'], 2)
        print("  db_config.json creation and correct contents verified.")
        
        # Verify startup loader can parse this configuration
        from app import load_db_config
        import app as app_module
        app_module.CURRENT_DB_NAME = None
        app_module.CURRENT_SHEET = None
        app_module.CURRENT_HEADER_ROW = 1
        
        # Load config
        load_db_config()
        self.assertEqual(app_module.CURRENT_DB_NAME, 'test_header_offset.xlsx')
        self.assertEqual(app_module.CURRENT_SHEET, 'OffsetSheet')
        self.assertEqual(app_module.CURRENT_HEADER_ROW, 2)
        print("  app.load_db_config() startup reload verified.")
        
        # Cleanup mock offset file and config file
        mock_file_path_offset = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'test_header_offset.xlsx')
        if os.path.exists(mock_file_path_offset):
            os.remove(mock_file_path_offset)
        if os.path.exists(config_path):
            os.remove(config_path)

        app_module.CURRENT_DB_NAME = 'Warehouse_Tracking_sheet_1.xlsx'
        app_module.CURRENT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'Warehouse_Tracking_sheet_1.xlsx')
        app_module.CURRENT_SHEET = 'Main'
        app_module.CURRENT_HEADER_ROW = 1

    def test_save_order_endpoint(self):
        print("Testing /api/save-order endpoint...")
        # Save order to a mock Excel sheet
        import openpyxl
        
        headers = [
            "Date", "RMS P.O", "Part Received", "Vendor", "Promise date", "Notes", "Vendor Contact", 
            "Recieved Date", "Carrier", "Trackin/Pro#", "L", "W", "H", "Weight", "Inbound Shipping Charges", 
            "Date", "Customer", "Customer P.O", "RMS Invoice #", "Ship To", "Line #", "HS code", 
            "Shipped", "Invoice Status", "L", "W", "H", "Weight", "Carrier", "Tracking/ Pro#", 
            "Crating/ Handling charges", "Ship out Charges", "Customer contact", "Notes"
        ]
        
        # Set app global active DB
        import app as app_module
        old_db_path = app_module.CURRENT_DB_PATH
        old_db_name = app_module.CURRENT_DB_NAME
        
        base_dir = os.path.dirname(os.path.abspath(__file__))
        mock_xlsx_path = os.path.join(base_dir, "test_mock_save.xlsx")
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "MainSheet"
        ws.append(headers)
        wb.save(mock_xlsx_path)
        wb.close()
        
        app_module.CURRENT_DB_PATH = mock_xlsx_path
        app_module.CURRENT_DB_NAME = "test_mock_save.xlsx"
        app_module.CURRENT_SHEET = "MainSheet"
        app_module.CURRENT_HEADER_ROW = 1
        
        # Call save-order endpoint
        test_payload = {
            'inbound_date': '06/07/2026',
            'rms_po': '1111',
            'part_received': 'QTY 2 PN PN-TEST PART',
            'vendor': 'VEND_TEST',
            'customer': 'CUST_TEST',
            'customer_po': 'PO-TEST',
            'invoice_status': ''
        }
        
        response = self.app.post(
            '/api/save-order',
            data=json.dumps(test_payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        res_data = json.loads(response.data)
        self.assertTrue(res_data['success'])
        
        # Verify Excel sheet records
        records_xlsx = app_module.parse_excel_database(mock_xlsx_path, "MainSheet", 1)
        self.assertEqual(len(records_xlsx), 1)
        self.assertEqual(records_xlsx[0]['rms_po'], '1111')
        self.assertEqual(records_xlsx[0]['customer_po'], 'PO-TEST')
        
        # Restore old globals
        app_module.CURRENT_DB_PATH = old_db_path
        app_module.CURRENT_DB_NAME = old_db_name
        app_module.CURRENT_SHEET = None
        app_module.CURRENT_HEADER_ROW = 1
        
        # Clean up files
        if os.path.exists(mock_xlsx_path):
            os.remove(mock_xlsx_path)
            
        print("  /api/save-order endpoints tests verified successfully for XLSX!")

    def test_optimistic_locking(self):
        print("Testing Optimistic Concurrency Control...")
        import openpyxl
        base_dir = os.path.dirname(os.path.abspath(__file__))
        mock_xlsx_path = os.path.join(base_dir, "test_mock_lock.xlsx")
        
        headers = [
            "Date", "RMS P.O", "Part Received", "Vendor", "Promise date", "Notes", "Vendor Contact", 
            "Recieved Date", "Carrier", "Trackin/Pro#", "L", "W", "H", "Weight", "Inbound Shipping Charges", 
            "Date", "Customer", "Customer P.O", "RMS Invoice #", "Ship To", "Line #", "HS code", 
            "Shipped", "Invoice Status", "L", "W", "H", "Weight", "Carrier", "Tracking/ Pro#", 
            "Crating/ Handling charges", "Ship out Charges", "Customer contact", "Notes"
        ]
        
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "MainSheet"
        ws.append(headers)
        row_data = [""] * 34
        row_data[1] = "5555"
        row_data[2] = "PN-TEST"
        ws.append(row_data)
        wb.save(mock_xlsx_path)
        wb.close()
        
        import app as app_module
        old_db_path = app_module.CURRENT_DB_PATH
        old_db_name = app_module.CURRENT_DB_NAME
        app_module.CURRENT_DB_PATH = mock_xlsx_path
        app_module.CURRENT_DB_NAME = "test_mock_lock.xlsx"
        app_module.CURRENT_SHEET = "MainSheet"
        app_module.CURRENT_HEADER_ROW = 1
        
        # Parse it to get current records and their row hash
        records = app_module.parse_excel_database(mock_xlsx_path, "MainSheet", 1)
        self.assertEqual(len(records), 1)
        rec = records[0]
        correct_hash = rec['row_hash']
        
        # Try updating with wrong hash
        payload_wrong = {
            'updates': [{
                'row_id': rec['row_id'],
                'row_hash': 'wrong_hash_value',
                'customer_po': 'NEW-PO'
            }]
        }
        response = self.app.post(
            '/api/update-records',
            data=json.dumps(payload_wrong),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 500)
        res_data = json.loads(response.data)
        self.assertIn('modified by another user', res_data['error'])
        print("  Blocked update with mismatching row hash verified.")
        
        # Try updating with correct hash
        payload_correct = {
            'updates': [{
                'row_id': rec['row_id'],
                'row_hash': correct_hash,
                'customer_po': 'NEW-PO',
                'outbound_tracking': 'TRACKING-12345',
                'inbound_notes': 'TEST RECEIVING NOTES'
            }]
        }
        response = self.app.post(
            '/api/update-records',
            data=json.dumps(payload_correct),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        res_data = json.loads(response.data)
        self.assertTrue(res_data['success'])
        
        # Verify value in Excel
        import openpyxl
        wb_check = openpyxl.load_workbook(mock_xlsx_path)
        ws_check = wb_check["MainSheet"]
        saved_tracking = ws_check.cell(row=rec['row_id'], column=30).value
        saved_notes = ws_check.cell(row=rec['row_id'], column=6).value
        self.assertEqual(saved_tracking, 'TRACKING-12345')
        self.assertEqual(saved_notes, 'TEST RECEIVING NOTES')
        wb_check.close()
        
        print("  Allowed update with matching row hash verified.")
        
        # Restore old globals and cleanup
        app_module.CURRENT_DB_PATH = old_db_path
        app_module.CURRENT_DB_NAME = old_db_name
        app_module.CURRENT_SHEET = None
        app_module.CURRENT_HEADER_ROW = 1
        if os.path.exists(mock_xlsx_path):
            os.remove(mock_xlsx_path)

    def test_save_order_per_item_columns(self):
        """Order Entry writes RMS P.O., order date, need-by date and Vendor P.O. per line.

        These four moved from the order-level form onto each requested-item row,
        so two lines on one customer P.O. must land in the sheet with their own
        values rather than sharing the order-level ones.
        """
        print("Testing per-item RMS P.O. / dates / Vendor P.O. in /api/save-order...")
        import openpyxl
        import app as app_module

        headers = [
            "Date", "RMS P.O", "Part Received", "Vendor", "Promise date", "Notes",
            "Vendor Contact", "Recieved Date", "Carrier", "Trackin/Pro#", "L", "W", "H",
            "Weight", "Inbound Shipping Charges", "Date", "Customer", "Customer P.O",
            "RMS Invoice #", "Ship To", "Line #", "HS code", "Shipped", "Invoice Status",
            "L", "W", "H", "Weight", "Carrier", "Tracking/ Pro#",
            "Crating/ Handling charges", "Ship out Charges", "Customer contact", "Notes",
        ]
        wb = openpyxl.Workbook()
        sheet = wb.active
        sheet.title = "Main"
        for i, h in enumerate(headers, 1):
            sheet.cell(row=1, column=i, value=h)
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_oe_columns.xlsx")
        wb.save(path)

        old_path, old_name = app_module.CURRENT_DB_PATH, app_module.CURRENT_DB_NAME
        old_sheet, old_header = app_module.CURRENT_SHEET, app_module.CURRENT_HEADER_ROW
        app_module.CURRENT_DB_PATH = path
        app_module.CURRENT_DB_NAME = "test_oe_columns.xlsx"
        app_module.CURRENT_SHEET = "Main"
        app_module.CURRENT_HEADER_ROW = 1

        try:
            payload = {
                'customer': 'GE',
                'customer_po': 'PO-UNIT-1',
                'rms_po': '',
                'inbound_date': '',
                'promise_date': '',
                'items': [
                    {'line_num': '1', 'part_received': 'QTY 2 PN L-225',
                     'rms_po': '9781', 'vendor_po': 'VPO-4471',
                     'rms_order_date': '08/26/2026', 'rms_need_by_date': '09/10/2026'},
                    {'line_num': '2', 'part_received': 'QTY 1 PN CV-880',
                     'rms_po': '9782', 'vendor_po': 'VPO-4472',
                     'rms_order_date': '08/27/2026', 'rms_need_by_date': '09/15/2026'},
                ],
            }
            response = self.app.post('/api/save-order', data=json.dumps(payload),
                                     content_type='application/json')
            self.assertEqual(response.status_code, 200)
            self.assertTrue(json.loads(response.data)['success'])

            wb2 = openpyxl.load_workbook(path)
            s2 = wb2["Main"]
            hdr = [s2.cell(row=1, column=c).value for c in range(1, s2.max_column + 1)]
            vpo_col = next((i for i, h in enumerate(hdr, 1)
                            if h and 'vendor p.o' in str(h).lower()), None)
            self.assertIsNotNone(vpo_col, "a Vendor P.O column should have been appended")
            self.assertEqual(vpo_col, 35, "Vendor P.O must be appended, never inserted mid-sheet")

            expected = [
                ('08/26/2026', '9781', '09/10/2026', 'VPO-4471'),
                ('08/27/2026', '9782', '09/15/2026', 'VPO-4472'),
            ]
            for offset, (order_date, rms_po, need_by, vendor_po) in enumerate(expected):
                r = 2 + offset
                self.assertEqual(str(s2.cell(row=r, column=1).value), order_date)   # A Date
                self.assertEqual(str(s2.cell(row=r, column=2).value), rms_po)       # B RMS P.O
                self.assertEqual(str(s2.cell(row=r, column=5).value), need_by)      # E Promise date
                self.assertEqual(str(s2.cell(row=r, column=vpo_col).value), vendor_po)
            wb2.close()

            # And the new column must not break the optimistic-lock hash.
            records = app_module.parse_excel_database(path, "Main", 1)
            self.assertEqual(len(records), 2)
            wb3 = openpyxl.load_workbook(path)
            s3 = wb3["Main"]
            b_i, p_i, r_i = app_module.ensure_receiving_headers_excel(s3, 1)
            for rec in records:
                current = app_module.get_excel_row_record(s3, rec['row_id'], b_i, p_i, r_i, 1)
                self.assertEqual(rec['row_hash'], app_module.calculate_record_hash(current),
                                 "vendor_po must hash identically on both sides")
                self.assertTrue(current['vendor_po'].startswith('VPO-'))
            wb3.close()
            print("  Per-item Order Entry columns verified.")
        finally:
            app_module.CURRENT_DB_PATH, app_module.CURRENT_DB_NAME = old_path, old_name
            app_module.CURRENT_SHEET, app_module.CURRENT_HEADER_ROW = old_sheet, old_header
            if os.path.exists(path):
                os.remove(path)

    def test_row_hash_matches_after_payment_data(self):
        """A row carrying payment data must still hash identically on both sides.

        Regression: get_excel_row_record() did not read the payment columns that
        calculate_record_hash() includes, so once a row had payment details every
        later save was rejected with "modified by another user".
        """
        print("Testing row-hash stability with payment columns populated...")
        import openpyxl
        import app as app_module

        headers = [
            "Inbound Date", "RMS PO", "Part Received", "Vendor", "Promise Date", "Inbound Notes",
            "Vendor Contact", "Received Date", "Inbound Carrier", "Inbound Tracking", "L", "W", "H",
            "Weight", "Charges", "Outbound Date", "Customer", "Customer PO", "RMS Invoice", "Ship To",
            "Line #", "HS Code", "Shipped Date", "Invoice Status", "Out L", "Out W", "Out H",
            "Out Weight", "Out Carrier", "Out Tracking", "Crating", "Shipping", "Customer Contact",
            "Outbound Notes", "No. of boxes", "photo", "Report", "Invoice Date", "Invoice Number",
            "Payment Type", "Payment Reference", "Payment Date", "Payment Mode",
        ]
        data_row = [""] * len(headers)
        data_row[1] = "RMSPO-HASH"
        data_row[2] = "QTY 1 PN TESTPART"
        data_row[17] = "CPO-HASH"
        data_row[39] = "Full"
        data_row[40] = "CHK-8891"
        data_row[41] = "03/05/2026"
        data_row[42] = "Check"

        wb = openpyxl.Workbook()
        sheet = wb.active
        sheet.title = "Main"
        for i, h in enumerate(headers, 1):
            sheet.cell(row=1, column=i, value=h)
        for i, v in enumerate(data_row, 1):
            sheet.cell(row=2, column=i, value=v)
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_hash_payment.xlsx")
        wb.save(path)

        try:
            records = app_module.parse_excel_database(path, "Main", 1)
            self.assertEqual(len(records), 1)
            client_hash = records[0]['row_hash']

            wb2 = openpyxl.load_workbook(path)
            sheet2 = wb2["Main"]
            boxes_idx, photo_idx, report_idx = app_module.ensure_receiving_headers_excel(sheet2, 1)
            current = app_module.get_excel_row_record(sheet2, 2, boxes_idx, photo_idx, report_idx, 1)
            server_hash = app_module.calculate_record_hash(current)
            wb2.close()

            self.assertEqual(
                client_hash, server_hash,
                "Row hash must match on both sides once payment columns are populated."
            )
            print("  Row-hash stability with payment data verified.")
        finally:
            if os.path.exists(path):
                os.remove(path)

    @unittest.mock.patch.dict(os.environ, {'MAILGUN_API_KEY': 'test-key', 'MAILGUN_DOMAIN': 'mail.example.test'})
    @unittest.mock.patch('urllib.request.urlopen')
    def test_send_email_route(self, mock_urlopen):
        print("Testing /api/send-email endpoint...")
        # Mock successful Mailgun API response
        mock_response = unittest.mock.MagicMock()
        mock_response.__enter__.return_value = mock_response
        mock_response.getcode.return_value = 200
        mock_response.read.return_value = b'{"id":"<test-id>","message":"Queued. Thank you."}'
        mock_urlopen.return_value = mock_response

        payload = {
            'customer_email': 'test@customer.com',
            'record': {
                'customer_po': '12345',
                'rms_po': '9999',
                'line_num': '1',
                'shipped_date': '05/20/2026',
                'outbound_date': '04/14/2026',
                'outbound_weight': '2 LBS',
                'outbound_l': '13',
                'outbound_w': '11',
                'outbound_h': '5',
                'outbound_carrier': 'UPS',
                'outbound_tracking': '1Z9999',
                'customer': 'Test Customer',
                'part_received': 'QTY 5 PN 12345 Test Item'
            }
        }
        response = self.app.post(
            '/api/send-email',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        res_data = json.loads(response.data)
        self.assertTrue(res_data['success'])
        self.assertIn('Queued. Thank you.', res_data['response'])
        print("  /api/send-email success flow verified.")

        # Test multi-box shipment email flow (tabular box details)
        multi_box_payload = {
            'customer_email': 'test@customer.com',
            'record': {
                'customer_po': 'PO-MULTI-001',
                'rms_po': '9776',
                'shipped_date': '08/02/2026',
                'outbound_date': '04/28/2025',
                'no_of_boxes': '3',
                'outbound_weight': '10 LBS, 12 LBS, 15 LBS',
                'outbound_l': '10, 15, 20',
                'outbound_w': '8, 9, 10',
                'outbound_h': '5, 6, 7',
                'boxes': [
                    {'box_num': 1, 'weight': '10 LBS', 'l': '10', 'w': '8', 'h': '5'},
                    {'box_num': 2, 'weight': '12 LBS', 'l': '15', 'w': '9', 'h': '6'},
                    {'box_num': 3, 'weight': '15 LBS', 'l': '20', 'w': '10', 'h': '7'}
                ],
                'outbound_carrier': 'UPS',
                'outbound_tracking': '1Z999AA10123456784',
                'customer': 'GE Energy',
                'part_received': 'QTY 1 HUB 1-1/4'
            }
        }
        response_multi = self.app.post(
            '/api/send-email',
            data=json.dumps(multi_box_payload),
            content_type='application/json'
        )
        self.assertEqual(response_multi.status_code, 200)
        # Verify Mailgun request contains tabular box details
        req_sent = mock_urlopen.call_args[0][0]
        data_sent = req_sent.data.decode('utf-8')
        import urllib.parse
        parsed_post = urllib.parse.parse_qs(data_sent)
        html_sent = parsed_post['html'][0]
        self.assertIn('Box Weights &amp; Dimensions', html_sent)
        self.assertIn('No. of Boxes', html_sent)
        self.assertIn('#1', html_sent)
        self.assertIn('10 LBS', html_sent)
        self.assertIn('10 x 8 x 5 Inches', html_sent)
        self.assertIn('#2', html_sent)
        self.assertIn('12 LBS', html_sent)
        self.assertIn('15 x 9 x 6 Inches', html_sent)
        self.assertIn('#3', html_sent)
        self.assertIn('15 LBS', html_sent)
        self.assertIn('20 x 10 x 7 Inches', html_sent)
        print("  /api/send-email multi-box tabular email flow verified.")

        # Test acknowledgement email flow
        mock_urlopen.side_effect = None
        mock_urlopen.return_value = mock_response
        ack_payload = {
            'customer_email': 'buyer@client.com',
            'email_type': 'acknowledgement',
            'customer_po': 'PO-98765',
            'customer': 'Acme Corp',
            'items': [
                {'part_no': 'ABC-123', 'desc': 'Test Part', 'qty': '10', 'manufacturer': 'RMS'}
            ]
        }
        ack_response = self.app.post(
            '/api/send-email',
            data=json.dumps(ack_payload),
            content_type='application/json'
        )
        self.assertEqual(ack_response.status_code, 200)
        ack_data = json.loads(ack_response.data)
        self.assertTrue(ack_data['success'])
        self.assertIn('Acknowledgement email sent successfully', ack_data['message'])
        print("  /api/send-email acknowledgement email flow verified.")

        # Test error handling when Mailgun fails
        mock_urlopen.side_effect = Exception("Mailgun connection error")
        response = self.app.post(
            '/api/send-email',
            data=json.dumps(payload),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 500)
        res_data = json.loads(response.data)
        self.assertIn('Failed to send email', res_data['error'])
        print("  /api/send-email failure flow verified.")

    def test_authentication_flow(self):
        print("Testing Authentication and Authorization Flow...")
        
        # Turn off testing mode configuration so the middleware runs
        app.config['TESTING'] = False
        
        # 1. Access protected route without logging in -> 401
        response = self.app.get('/api/records')
        self.assertEqual(response.status_code, 401)
        
        # 2. Login with invalid credentials -> 401
        response = self.app.post(
            '/api/login',
            data=json.dumps({'username': 'raj', 'password': 'wrongpassword'}),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 401)
        
        # 3. Login as employee (accounting) -> 200
        response = self.app.post(
            '/api/login',
            data=json.dumps({'username': 'accounting', 'password': 'Acc12361$'}),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        data = json.loads(response.data)
        self.assertTrue(data['success'])
        self.assertEqual(data['role'], 'employee')
        
        # 4. Access shipping records as employee -> 200
        response = self.app.get('/api/records')
        self.assertEqual(response.status_code, 200)
        
        # 5. Access save-order (restricted to admin) as employee -> 403 Forbidden
        response = self.app.post(
            '/api/save-order',
            data=json.dumps({}),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 403)
        
        # 6. Logout -> 200
        response = self.app.post('/api/logout')
        self.assertEqual(response.status_code, 200)
        
        # 7. Check auth-status -> False
        response = self.app.get('/api/auth-status')
        self.assertEqual(response.status_code, 200)
        status = json.loads(response.data)
        self.assertFalse(status['authenticated'])
        
        # 8. Login as admin (raj) -> 200
        response = self.app.post(
            '/api/login',
            data=json.dumps({'username': 'raj', 'password': 'Plainfield1$'}),
            content_type='application/json'
        )
        self.assertEqual(response.status_code, 200)
        
        # 9. Access save-order as admin. Bypasses 403 Forbidden and hits route logic
        # (which returns 400 since there is no active DB path loaded in app context for this test)
        response = self.app.post(
            '/api/save-order',
            data=json.dumps({}),
            content_type='application/json'
        )
        self.assertNotEqual(response.status_code, 403)
        
        # Restore testing configuration
        app.config['TESTING'] = True
        print("  Authentication and role-based authorization tests passed successfully!")

    @unittest.mock.patch('app.fetch_from_scanner_api')
    def test_shipping_captures_flow(self, mock_fetch):
        print("Testing /api/shipping-captures and /api/link-shipping-images endpoints...")
        
        mock_doc = {
            'id': '64b0f9f3f9f3f9f3f9f3f9f3',
            'image': 'data:image/jpeg;base64,dGVzdA==', # base64 of 'test'
            'capturedAt': '2026-07-16T03:20:28',
            'username': 'raj@rmsint.net'
        }
        
        # Configure fetch_from_scanner_api return value for GET /api/shipping-capture
        mock_fetch.return_value = {
            'success': True,
            'captures': [mock_doc],
            'scans': []
        }
        
        # 1. Test GET /api/shipping-captures
        response = self.app.get('/api/shipping-captures')
        self.assertEqual(response.status_code, 200)
        res_data = json.loads(response.data)
        self.assertTrue(res_data['success'])
        self.assertEqual(len(res_data['captures']), 1)
        self.assertEqual(res_data['captures'][0]['id'], '64b0f9f3f9f3f9f3f9f3f9f3')
        print("  /api/shipping-captures GET verified.")

        # Test GET /api/check-scans
        mock_fetch.return_value = {
            'success': True,
            'captures': [mock_doc],
            'scans': [{'trackingId': '1Z9999999999999999', 'scannedAt': '2026-09-25T03:30:00'}]
        }
        res_scans = self.app.get('/api/check-scans')
        self.assertEqual(res_scans.status_code, 200)
        scans_data = json.loads(res_scans.data)
        self.assertTrue(scans_data['success'])
        self.assertEqual(len(scans_data['scans']), 1)
        self.assertEqual(scans_data['scans'][0]['trackingId'], '1Z9999999999999999')
        print("  /api/check-scans GET verified.")
        
        # 2. Test POST /api/link-shipping-images
        # Mock os.makedirs, openpyxl, and open to prevent actual file writes
        with unittest.mock.patch('os.makedirs') as mock_makedirs, \
             unittest.mock.patch('openpyxl.load_workbook') as mock_load_wb, \
             unittest.mock.patch('builtins.open', unittest.mock.mock_open()) as mock_file:
            
            mock_sheet = unittest.mock.MagicMock()
            mock_sheet.max_column = 34
            mock_load_wb.return_value = unittest.mock.MagicMock(active=mock_sheet, sheetnames=['Main'])
            mock_load_wb.return_value.__getitem__.return_value = mock_sheet
            
            payload = {
                'image_ids': ['64b0f9f3f9f3f9f3f9f3f9f3'],
                'folder_path': 'Z:/shipping_captures/Test Customer_PO12345',
                'row_id': 2,
                'customer_po': 'PO12345'
            }
            
            response = self.app.post(
                '/api/link-shipping-images',
                data=json.dumps(payload),
                content_type='application/json'
            )
            
            self.assertEqual(response.status_code, 200)
            res_data = json.loads(response.data)
            self.assertTrue(res_data['success'])
            self.assertIn('Successfully linked 1 images', res_data['message'])
            
            mock_makedirs.assert_called_once_with('Z:/shipping_captures/Test Customer_PO12345', exist_ok=True)
            mock_file.assert_called_once()
            
            # Verify fetch_from_scanner_api was called to delete
            mock_fetch.assert_any_call('/api/shipping-capture', method='POST', payload={
                'action': 'delete',
                'image_ids': ['64b0f9f3f9f3f9f3f9f3f9f3']
            })
            print("  /api/link-shipping-images POST verified.")

    @unittest.mock.patch('app.fetch_from_scanner_api')
    def test_receiving_documents_flow(self, mock_fetch):
        print("Testing /api/receiving-documents and /api/link-receiving-documents endpoints...")
        
        mock_doc = {
            'id': '64b0f9f3f9f3f9f3f9f3f9f4',
            'pdf': 'data:application/pdf;base64,dGVzdA==',
            'pagesCount': 2,
            'capturedAt': '2026-07-28T04:00:00',
            'username': 'raj@rmsint.net'
        }
        
        # Configure fetch_from_scanner_api return value for GET /api/receiving-documents
        mock_fetch.return_value = {
            'success': True,
            'documents': [mock_doc]
        }
        
        # 1. Test GET /api/receiving-documents
        response = self.app.get('/api/receiving-documents')
        self.assertEqual(response.status_code, 200)
        res_data = json.loads(response.data)
        self.assertTrue(res_data['success'])
        self.assertEqual(len(res_data['documents']), 1)
        self.assertEqual(res_data['documents'][0]['id'], '64b0f9f3f9f3f9f3f9f3f9f4')
        print("  /api/receiving-documents GET verified.")
        
        # 2. Test POST /api/link-receiving-documents
        with unittest.mock.patch('os.makedirs') as mock_makedirs, \
             unittest.mock.patch('openpyxl.load_workbook') as mock_load_wb, \
             unittest.mock.patch('builtins.open', unittest.mock.mock_open()) as mock_file:
            
            mock_sheet = unittest.mock.MagicMock()
            mock_sheet.max_column = 34
            mock_load_wb.return_value = unittest.mock.MagicMock(active=mock_sheet, sheetnames=['Main'])
            mock_load_wb.return_value.__getitem__.return_value = mock_sheet
            
            payload = {
                'document_ids': ['64b0f9f3f9f3f9f3f9f3f9f4'],
                'folder_path': 'Z:/receiving_captures/Test Customer_PO12345_RMS99',
                'row_id': 2,
                'customer_po': 'PO12345',
                'rms_po': 'RMS99'
            }
            
            response = self.app.post(
                '/api/link-receiving-documents',
                data=json.dumps(payload),
                content_type='application/json'
            )
            
            self.assertEqual(response.status_code, 200)
            res_data = json.loads(response.data)
            self.assertTrue(res_data['success'])
            self.assertIn('Successfully linked 1 document(s)', res_data['message'])
            
            mock_makedirs.assert_called_once_with('Z:/receiving_captures/Test Customer_PO12345_RMS99', exist_ok=True)
            mock_file.assert_called_once()
            
            mock_fetch.assert_any_call('/api/receiving-documents', method='POST', payload={
                'action': 'delete',
                'document_ids': ['64b0f9f3f9f3f9f3f9f3f9f4']
            })
            print("  /api/link-receiving-documents POST verified.")

    def test_completed_record_update_restriction(self):
        print("Testing completed record update restriction for non-admin vs admin...")
        # 1. Login as employee
        self.app.post(
            '/api/login',
            data=json.dumps({'username': 'accounting', 'password': 'Acc12361$'}),
            content_type='application/json'
        )
        
        # Mock load_current_database in app to return a completed record with tracking
        with unittest.mock.patch('app.load_current_database') as mock_load, \
             unittest.mock.patch('app.os.path.exists', return_value=True), \
             unittest.mock.patch('app.update_excel_records') as mock_update:
            
            mock_load.return_value = [{
                'row_id': 2,
                'rms_po': '9679',
                'customer_po': '42300276510',
                'outbound_tracking': '1Z999AA10123456784',
                'inbound_tracking': ''
            }]
            
            # Non-admin try to update record #2
            response = self.app.post(
                '/api/update-records',
                data=json.dumps({'updates': [{'row_id': 2, 'shipped_date': '05/20/2026'}]}),
                content_type='application/json'
            )
            self.assertEqual(response.status_code, 403)
            data = json.loads(response.data)
            self.assertIn('completed', data['error'].lower())
            
            # 2. Login as admin (raj)
            self.app.post(
                '/api/login',
                data=json.dumps({'username': 'raj', 'password': 'Plainfield1$'}),
                content_type='application/json'
            )
            
            # Admin update record #2 -> Allowed
            response = self.app.post(
                '/api/update-records',
                data=json.dumps({'updates': [{'row_id': 2, 'shipped_date': '05/20/2026'}]}),
                content_type='application/json'
            )
            self.assertEqual(response.status_code, 200)
            mock_update.assert_called_once()
        print("  Completed record update restriction verified successfully!")

    def test_accounting_user_invoice_updates(self):
        print("Testing accounting user invoice update capabilities...")
        # 1. Login as accounting user
        res = self.app.post(
            '/api/login',
            data=json.dumps({'username': 'accounting', 'password': 'Acc12361$'}),
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)

        # 2. Verify Order Entry is forbidden
        from app import app as flask_app
        flask_app.testing = False
        res = self.app.post(
            '/api/save-order',
            data=json.dumps({'customer_po': 'PO-ACC-TEST'}),
            content_type='application/json'
        )
        flask_app.testing = True
        self.assertEqual(res.status_code, 403)

        # 3. Verify updating accounting fields on completed records is permitted
        with unittest.mock.patch('app.load_current_database') as mock_load, \
             unittest.mock.patch('app.os.path.exists', return_value=True), \
             unittest.mock.patch('app.update_excel_records') as mock_update:
            
            mock_load.return_value = [{
                'row_id': 5,
                'rms_po': '9999',
                'customer_po': '42300000000',
                'outbound_tracking': '1Z9999999999999999',
                'inbound_tracking': ''
            }]

            response = self.app.post(
                '/api/update-records',
                data=json.dumps({'updates': [{
                    'row_id': 5,
                    'invoice_status': 'Invoiced',
                    'invoice_date': '07/31/2026',
                    'invoice_number': 'INV-1001',
                    'received_date': '07/31/2026',
                    'payment_type': 'Full',
                    'payment_reference': 'CHK-12345',
                    'payment_date': '08/06/2026',
                    'payment_mode': 'Wire'
                }]}),
                content_type='application/json'
            )
            self.assertEqual(response.status_code, 200)
            mock_update.assert_called_once()
        print("  Accounting user invoice & payment update test passed successfully!")

    def test_outbound_notes_and_string_preservation(self):
        print("Testing outbound_notes update & string format preservation...")
        from app import update_excel_records, parse_excel_database, load_current_database, CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW
        records = load_current_database()
        self.assertTrue(len(records) > 0)
        target_rec = records[0]
        r_id = target_rec['row_id']

        # Perform update with leading zeros PO, trailing zero HS code, and outbound_notes
        test_update = {
            'row_id': r_id,
            'customer_po': '0012345',
            'inbound_tracking': '001Z9999',
            'hs_code': '8481.80',
            'outbound_notes': 'Test Outbound Note 12345',
            'customer_contact': 'developer.akash8@gmail.com, buyer@ge.com'
        }

        update_excel_records(CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW, [test_update])

        # Reload records and verify exact string values are preserved
        updated_recs = parse_excel_database(CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW)
        matched = next(r for r in updated_recs if r['row_id'] == r_id)
        self.assertEqual(matched['customer_po'], '0012345')
        self.assertEqual(matched['inbound_tracking'], '001Z9999')
        self.assertEqual(matched['hs_code'], '8481.80')
        self.assertEqual(matched['outbound_notes'], 'Test Outbound Note 12345')
        self.assertEqual(matched['customer_contact'], 'developer.akash8@gmail.com, buyer@ge.com')

        # Test clearing/updating customer_contact
        update_excel_records(CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW, [{
            'row_id': r_id,
            'customer_contact': ''
        }])
        cleared_recs = parse_excel_database(CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW)
        matched_cleared = next(r for r in cleared_recs if r['row_id'] == r_id)
        self.assertEqual(matched_cleared['customer_contact'], '')
        print("  customer_contact, outbound_notes and exact string preservation test passed successfully!")

    def test_multi_box_comma_separated_values(self):
        print("Testing multi-box comma-separated values in Excel update...")
        from app import update_excel_records, parse_excel_database, load_current_database, CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW
        records = load_current_database()
        self.assertTrue(len(records) > 0)
        target_rec = records[0]
        r_id = target_rec['row_id']

        test_update = {
            'row_id': r_id,
            'no_of_boxes': '3',
            'inbound_weight': '10 LBS, 12 LBS, 15 LBS',
            'inbound_l': '10, 15, 20',
            'inbound_w': '8, 9, 10',
            'inbound_h': '5, 6, 7',
            'outbound_weight': '10 LBS, 12 LBS, 15 LBS',
            'outbound_l': '10, 15, 20',
            'outbound_w': '8, 9, 10',
            'outbound_h': '5, 6, 7'
        }

        update_excel_records(CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW, [test_update])

        updated_recs = parse_excel_database(CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW)
        matched = next(r for r in updated_recs if r['row_id'] == r_id)
        self.assertEqual(str(matched['no_of_boxes']), '3')
        self.assertEqual(matched['inbound_weight'], '10 LBS, 12 LBS, 15 LBS')
        self.assertEqual(matched['inbound_l'], '10, 15, 20')
        self.assertEqual(matched['inbound_w'], '8, 9, 10')
        self.assertEqual(matched['inbound_h'], '5, 6, 7')
        self.assertEqual(matched['outbound_weight'], '10 LBS, 12 LBS, 15 LBS')
        self.assertEqual(matched['outbound_l'], '10, 15, 20')
        self.assertEqual(matched['outbound_w'], '8, 9, 10')
        self.assertEqual(matched['outbound_h'], '5, 6, 7')
        print("  multi-box comma-separated values test passed successfully!")

    def test_excel_file_permission_error_handling(self):
        print("Testing Excel file PermissionError handling...")
        from app import update_excel_records, CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW
        
        with unittest.mock.patch('openpyxl.Workbook.save', side_effect=PermissionError("Permission denied")):
            with self.assertRaises(Exception) as cm:
                update_excel_records(CURRENT_DB_PATH, CURRENT_SHEET, CURRENT_HEADER_ROW, [{'row_id': 2, 'inbound_notes': 'test'}])
            self.assertIn("open in another program", str(cm.exception))
        print("  Excel PermissionError handling test passed successfully!")

    def test_boss_mode_quick_login(self):
        print("Testing BOSS mode and quick-login endpoint...")
        app.config['TESTING'] = False
        
        # Test 1: MODE is NOT BOSS -> /api/quick-login returns 403 Forbidden
        with unittest.mock.patch.dict(os.environ, {'MODE': 'EMPLOYEE'}):
            res = self.app.post('/api/quick-login', data=json.dumps({'username': 'raj'}), content_type='application/json')
            self.assertEqual(res.status_code, 403)
            
            res = self.app.get('/api/auth-status')
            data = json.loads(res.data)
            self.assertFalse(data.get('boss_mode'))

        # Test 2: MODE is BOSS -> /api/quick-login works for all 4 users
        with unittest.mock.patch.dict(os.environ, {'MODE': 'BOSS'}):
            res = self.app.get('/api/auth-status')
            data = json.loads(res.data)
            self.assertTrue(data.get('boss_mode'))
            
            for username, expected_role in [('raj', 'admin'), ('sales', 'admin'), ('accounting', 'employee'), ('warehouse', 'employee')]:
                res = self.app.post('/api/quick-login', data=json.dumps({'username': username}), content_type='application/json')
                self.assertEqual(res.status_code, 200)
                user_data = json.loads(res.data)
                self.assertTrue(user_data['success'])
                self.assertEqual(user_data['username'], username)
                self.assertEqual(user_data['role'], expected_role)
                
                # Check auth status confirms login
                res_status = self.app.get('/api/auth-status')
                status_data = json.loads(res_status.data)
                self.assertTrue(status_data['authenticated'])
                self.assertEqual(status_data['username'], username)
                self.assertEqual(status_data['role'], expected_role)
                self.assertTrue(status_data['boss_mode'])
                
                # Logout for next user
                self.app.post('/api/logout')

            # Invalid quick login username -> 400
            res = self.app.post('/api/quick-login', data=json.dumps({'username': 'nonexistent'}), content_type='application/json')
            self.assertEqual(res.status_code, 400)
            
        print("  BOSS mode and quick-login test passed successfully!")

    def test_help_guides_endpoint_and_locking(self):
        print("Testing Help Guides endpoint, encryption, locking and PDF downloads...")
        app.config['TESTING'] = False
        
        # 1. Unauthenticated -> 401
        self.app.post('/api/logout')
        res = self.app.get('/api/help-guides')
        self.assertEqual(res.status_code, 401)
        
        # 2. Login as accounting
        with unittest.mock.patch.dict(os.environ, {'MODE': 'BOSS'}):
            self.app.post('/api/quick-login', data=json.dumps({'username': 'accounting'}), content_type='application/json')
            
        res = self.app.get('/api/help-guides')
        self.assertEqual(res.status_code, 200)
        data = json.loads(res.data)
        guides = data.get('guides', {})
        
        # accounting guide must be UNLOCKED
        self.assertIn('accounting', guides)
        self.assertFalse(guides['accounting']['is_locked'])
        self.assertTrue(guides['accounting']['is_current_user'])
        self.assertIn('parts', guides['accounting'])
        self.assertEqual(len(guides['accounting']['parts']), 4)
        
        # rms-scanner guide must be UNLOCKED (shared tool)
        self.assertIn('rms-scanner', guides)
        self.assertFalse(guides['rms-scanner']['is_locked'])
        self.assertIn('parts', guides['rms-scanner'])
        
        # warehouse, raj, and sales must NOT be returned for accounting user
        self.assertEqual(len(guides), 2)
        self.assertNotIn('warehouse', guides)
        self.assertNotIn('raj', guides)
        self.assertNotIn('sales', guides)
        
        # 3. Test unlocking warehouse guide via /api/help-guides/unlock
        # Wrong password -> 403
        bad_unlock = self.app.post('/api/help-guides/unlock', data=json.dumps({
            'guide_id': 'warehouse',
            'password': 'WrongPassword123'
        }), content_type='application/json')
        self.assertEqual(bad_unlock.status_code, 403)
        
        # Correct password ('Rhea12361$') -> 200 and decrypted content returned
        good_unlock = self.app.post('/api/help-guides/unlock', data=json.dumps({
            'guide_id': 'warehouse',
            'password': 'Rhea12361$'
        }), content_type='application/json')
        self.assertEqual(good_unlock.status_code, 200)
        unlocked_data = json.loads(good_unlock.data)
        self.assertTrue(unlocked_data['success'])
        self.assertFalse(unlocked_data['guide']['is_locked'])
        self.assertIn('parts', unlocked_data['guide'])
        self.assertEqual(len(unlocked_data['guide']['parts']), 4)
        
        # 4. Test PDF download authorization
        # accounting downloading own guide -> 200
        res_dl = self.app.get('/api/user-guides/download/accounting')
        self.assertEqual(res_dl.status_code, 200)
        
        # accounting downloading raj's guide -> 403 Forbidden
        res_dl_forbidden = self.app.get('/api/user-guides/download/raj')
        self.assertEqual(res_dl_forbidden.status_code, 403)
        
        # 5. Switch to raj (admin)
        with unittest.mock.patch.dict(os.environ, {'MODE': 'BOSS'}):
            self.app.post('/api/quick-login', data=json.dumps({'username': 'raj'}), content_type='application/json')
            
        res_raj = self.app.get('/api/help-guides')
        self.assertEqual(res_raj.status_code, 200)
        data_raj = json.loads(res_raj.data)
        guides_raj = data_raj.get('guides', {})
        self.assertEqual(len(guides_raj), 2)
        self.assertIn('raj', guides_raj)
        self.assertFalse(guides_raj['raj']['is_locked'])
        self.assertTrue(guides_raj['raj']['is_current_user'])
        self.assertIn('rms-scanner', guides_raj)
        self.assertNotIn('accounting', guides_raj)
        self.assertNotIn('warehouse', guides_raj)
        self.assertNotIn('sales', guides_raj)
        
        # raj (admin) can download any guide
        res_admin_dl = self.app.get('/api/user-guides/download/accounting')
        self.assertEqual(res_admin_dl.status_code, 200)
        
        # Clean up
        self.app.post('/api/logout')
        print("  Help Guides endpoint, encryption, locking and PDF downloads test passed successfully!")

    def test_new_format_warehouse_tracking_sheet_detection_and_parsing(self):
        """Test detection and parsing of the new 40-column Formatted_Warehouse_Tracking_sheet_1.xlsx format."""
        print("Testing Formatted_Warehouse_Tracking_sheet_1.xlsx detection and parsing...")
        import openpyxl
        import app as app_module

        file_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'Formatted_Warehouse_Tracking_sheet_1.xlsx')
        self.assertTrue(os.path.exists(file_path), "Formatted_Warehouse_Tracking_sheet_1.xlsx must exist")

        wb = openpyxl.load_workbook(file_path, read_only=True)
        sheet = wb['Main']
        fmt, detected_header = app_module.detect_sheet_format(sheet, 1)
        wb.close()

        self.assertEqual(fmt, 'NEW_FORMAT', "Sheet should be detected as NEW_FORMAT")
        self.assertEqual(detected_header, 2, "Effective header row for new format should be Row 2")

        records = app_module.parse_excel_database(file_path, 'Main', 2)
        self.assertEqual(len(records), 602, f"Expected 602 records, got {len(records)}")

        # Verify oldest record fields (Row 3 in Excel, at end of reversed list)
        row3_rec = records[-1]
        self.assertEqual(row3_rec['row_id'], 3)
        self.assertTrue(bool(row3_rec.get('customer')), "customer should be populated")
        self.assertTrue(bool(row3_rec.get('customer_po')), "customer_po should be populated")
        self.assertTrue(bool(row3_rec.get('rms_po')), "rms_po should be populated")
        self.assertIn('row_hash', row3_rec)
        self.assertTrue(bool(row3_rec['row_hash']), "row_hash should be populated")

        # Verify OCC hash consistency
        wb2 = openpyxl.load_workbook(file_path, data_only=True)
        sheet2 = wb2['Main']
        b_i, p_i, r_i = app_module.ensure_receiving_headers_excel(sheet2, 2)
        for rec in records[:15]:
            current = app_module.get_excel_row_record(sheet2, rec['row_id'], b_i, p_i, r_i, 2)
            calc_hash = app_module.calculate_record_hash(current)
            self.assertEqual(rec['row_hash'], calc_hash, f"Hash mismatch on row {rec['row_id']}")
        wb2.close()
        print("  Formatted_Warehouse_Tracking_sheet_1.xlsx parsing and hash consistency verified successfully!")

    def test_new_format_record_update_and_occ(self):
        """Test updating fields in Formatted_Warehouse_Tracking_sheet_1.xlsx with row hash verification."""
        print("Testing record updates in Formatted_Warehouse_Tracking_sheet_1.xlsx...")
        import shutil
        import openpyxl
        import app as app_module

        src_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'Formatted_Warehouse_Tracking_sheet_1.xlsx')
        temp_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'test_temp_formatted.xlsx')
        shutil.copyfile(src_path, temp_path)

        try:
            records = app_module.parse_excel_database(temp_path, 'Main', 2)
            first_rec = records[0]
            target_row_id = first_rec['row_id']
            orig_hash = first_rec['row_hash']

            # 1. Update receiving, shipping, and accounting fields
            update_payload = {
                'row_id': target_row_id,
                'row_hash': orig_hash,
                'received_date': '09/01/2026',
                'inbound_carrier': 'FEDEX GROUND',
                'inbound_tracking': 'TRK-IN-8899',
                'inbound_l': 12,
                'inbound_w': 10,
                'inbound_h': 8,
                'inbound_weight': 25,
                'receiving_notes': 'Received in good condition',
                'outbound_carrier': 'UPS AIR',
                'outbound_tracking': '1Z999999999',
                'crating_charges': 75.0,
                'invoice_date': '09/03/2026',
                'invoice_number': 'INV-9090',
            }

            app_module.update_excel_records(temp_path, 'Main', 2, [update_payload])

            # 2. Inspect Excel workbook directly
            wb = openpyxl.load_workbook(temp_path)
            sheet = wb['Main']

            # Col 22: Recieved Date
            self.assertEqual(str(sheet.cell(row=target_row_id, column=22).value), '09/01/2026')
            # Col 23: Carrier (Receiving)
            self.assertEqual(str(sheet.cell(row=target_row_id, column=23).value), 'FEDEX GROUND')
            # Col 24: Trackin/Pro# (Receiving)
            self.assertEqual(str(sheet.cell(row=target_row_id, column=24).value), 'TRK-IN-8899')
            # Col 25: L
            self.assertEqual(sheet.cell(row=target_row_id, column=25).value, 12)
            # Col 28: Weight
            self.assertEqual(sheet.cell(row=target_row_id, column=28).value, 25)
            # Col 29: Notes (Receiving)
            self.assertEqual(str(sheet.cell(row=target_row_id, column=29).value), 'Received in good condition')
            # Col 34: Carrier (Shipping)
            self.assertEqual(str(sheet.cell(row=target_row_id, column=34).value), 'UPS AIR')
            # Col 35: Tracking (Shipping)
            self.assertEqual(str(sheet.cell(row=target_row_id, column=35).value), '1Z999999999')
            # Col 39: Packaginging/ Handling charges
            self.assertEqual(sheet.cell(row=target_row_id, column=39).value, 75.0)
            # Col 40: Invoice Status
            self.assertEqual(str(sheet.cell(row=target_row_id, column=40).value), 'Invoiced')

            wb.close()

            # 3. Verify OCC: trying to apply update with stale orig_hash should fail
            with self.assertRaises(Exception) as ctx:
                app_module.update_excel_records(temp_path, 'Main', 2, [{
                    'row_id': target_row_id,
                    'row_hash': orig_hash,
                    'inbound_carrier': 'OTHER'
                }])
            self.assertIn("has been modified by another user", str(ctx.exception))

            print("  Record updates in Formatted_Warehouse_Tracking_sheet_1.xlsx verified successfully!")
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def test_new_format_save_order(self):
        """Test creating an order in Formatted_Warehouse_Tracking_sheet_1.xlsx via /api/save-order."""
        print("Testing /api/save-order on Formatted_Warehouse_Tracking_sheet_1.xlsx...")
        import shutil
        import openpyxl
        import app as app_module

        src_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'Formatted_Warehouse_Tracking_sheet_1.xlsx')
        temp_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'test_temp_save_order_fmt.xlsx')
        shutil.copyfile(src_path, temp_path)

        old_path = app_module.CURRENT_DB_PATH
        old_name = app_module.CURRENT_DB_NAME
        old_sheet = app_module.CURRENT_SHEET
        old_header = app_module.CURRENT_HEADER_ROW

        try:
            app_module.CURRENT_DB_PATH = temp_path
            app_module.CURRENT_DB_NAME = 'test_temp_save_order_fmt.xlsx'
            app_module.CURRENT_SHEET = 'Main'
            app_module.CURRENT_HEADER_ROW = 2

            payload = {
                'customer': 'Siemens Energy',
                'customer_po': 'SIE-PO-2026',
                'outbound_date': '09/10/2026',
                'ship_to': 'Berlin, Germany',
                'customer_contact': 'procurement@siemens.com',
                'items': [
                    {
                        'line_num': '1',
                        'desc': 'TURBINE BLADE',
                        'qty': '4',
                        'part_no': 'TB-8800',
                        'manufacturer': 'Siemens',
                        'vendor': 'Precision Aero',
                        'rms_po': 'RMS-7701',
                        'vendor_po': 'VPO-5544',
                        'rms_order_date': '09/08/2026',
                        'rms_need_by_date': '09/20/2026',
                    }
                ]
            }

            response = self.app.post('/api/save-order', data=json.dumps(payload), content_type='application/json')
            self.assertEqual(response.status_code, 200)
            res_json = json.loads(response.data)
            self.assertTrue(res_json.get('success'))

            wb = openpyxl.load_workbook(temp_path)
            sheet = wb['Main']

            # Find the new row (last row)
            new_row_idx = sheet.max_row
            # 602 initial data rows + 2 header rows = row 604 was the last original data row.
            self.assertGreaterEqual(new_row_idx, 605)

            # Col 1: Customer PO Date
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=1).value), '09/10/2026')
            # Col 2: Customer
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=2).value), 'Siemens Energy')
            # Col 3: Customer P.O
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=3).value), 'SIE-PO-2026')
            # Col 4: Line #
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=4).value), '1')
            # Col 5: Description (Customer)
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=5).value), 'TURBINE BLADE')
            # Col 6: QTY (Customer)
            self.assertEqual(sheet.cell(row=new_row_idx, column=6).value, 4)
            # Col 7: Ship To
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=7).value), 'Berlin, Germany')
            # Col 8: Customer contact
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=8).value), 'procurement@siemens.com')
            # Col 11: RMS P.O Date
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=11).value), '09/08/2026')
            # Col 12: RMS P.O
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=12).value), 'RMS-7701')
            # Col 14: Description (RMS)
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=14).value), 'TURBINE BLADE')
            # Col 15: QTY (RMS)
            self.assertEqual(sheet.cell(row=new_row_idx, column=15).value, 4)
            # Col 16: Part No.
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=16).value), 'TB-8800')
            # Col 17: Manufacturer
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=17).value), 'Siemens')
            # Col 18: Vendor
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=18).value), 'Precision Aero')
            # Col 19: Promise date (RMS)
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=19).value), '09/20/2026')

            # Vendor P.O. header must be on Row 2
            vpo_col = None
            for c in range(1, sheet.max_column + 1):
                if 'vendor p.o' in str(sheet.cell(row=2, column=c).value or '').lower():
                    vpo_col = c
                    break
            self.assertIsNotNone(vpo_col, "Vendor P.O header should be added to Row 2")
            self.assertEqual(str(sheet.cell(row=new_row_idx, column=vpo_col).value), 'VPO-5544')

            wb.close()
            print("  /api/save-order on Formatted_Warehouse_Tracking_sheet_1.xlsx verified successfully!")
        finally:
            app_module.CURRENT_DB_PATH = old_path
            app_module.CURRENT_DB_NAME = old_name
            app_module.CURRENT_SHEET = old_sheet
            app_module.CURRENT_HEADER_ROW = old_header
            if os.path.exists(temp_path):
                os.remove(temp_path)

    def test_new_format_captures_and_docs_header_placement(self):
        """Test that captures and receiving documents dynamic headers are placed on Row 2."""
        print("Testing dynamic header placement on Row 2 for new format...")
        import openpyxl
        import app as app_module

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Main"
        # Row 1: Section headers
        ws.cell(row=1, column=1, value="Customer P.O")
        ws.cell(row=1, column=11, value="RMS P.O")
        # Row 2: 40 Columns
        for c in range(1, 41):
            ws.cell(row=2, column=c, value=f"Col {c}")

        fmt, eff_h = app_module.detect_sheet_format(ws, 1)
        self.assertEqual(eff_h, 2)

        captures_col = app_module.ensure_captures_header_excel(ws, eff_h)
        self.assertEqual(ws.cell(row=2, column=captures_col).value, "Captures")
        self.assertIsNone(ws.cell(row=1, column=captures_col).value)

        docs_col = app_module.ensure_receiving_documents_header_excel(ws, eff_h)
        self.assertEqual(ws.cell(row=2, column=docs_col).value, "receiving documents")
        self.assertIsNone(ws.cell(row=1, column=docs_col).value)
        print("  Dynamic header placement on Row 2 verified successfully!")

    def test_extract_ge_po_pdf(self):
        """Test extracting PO details from GE Purchase Order PDF."""
        print("Testing /api/extract-po-pdf with GE PO...")
        ge_pdf_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sample_pos', 'ge_po_sample.pdf')
        self.assertTrue(os.path.exists(ge_pdf_path))

        with open(ge_pdf_path, 'rb') as f:
            from io import BytesIO
            data = {
                'file': (BytesIO(f.read()), 'GE_PO_423977703.pdf')
            }
            response = self.app.post('/api/extract-po-pdf', data=data, content_type='multipart/form-data')

        self.assertEqual(response.status_code, 200)
        res = json.loads(response.data)
        self.assertTrue(res.get('success'))
        self.assertEqual(res.get('customer'), 'GE')
        self.assertEqual(res.get('customer_po'), '423977703')
        self.assertEqual(res.get('received_date'), '12/06/2021')
        self.assertEqual(res.get('need_by_date'), '12/20/2021')
        self.assertEqual(res.get('customer_contact'), 'arun.c@ge.com')
        self.assertIn('4955 Mason Road', res.get('ship_to', ''))
        self.assertEqual(len(res.get('items', [])), 1)

        item = res['items'][0]
        self.assertEqual(item.get('line_num'), '1')
        self.assertEqual(item.get('part_no'), '4881-0302-SVL2')
        self.assertEqual(item.get('desc'), 'SOLENOID VALVE')
        self.assertEqual(item.get('qty'), '3')
        self.assertEqual(item.get('rms_order_date'), '12/06/2021')
        self.assertEqual(item.get('rms_need_by_date'), '12/20/2021')
        self.assertEqual(item.get('manufacturer'), 'GE')
        print("  GE PO extraction verified successfully!")

    def test_extract_jord_po_pdf(self):
        """Test extracting PO details from Jord Purchase Order PDF."""
        print("Testing /api/extract-po-pdf with Jord PO...")
        jord_pdf_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sample_pos', 'jord_po_sample.pdf')
        self.assertTrue(os.path.exists(jord_pdf_path))

        with open(jord_pdf_path, 'rb') as f:
            from io import BytesIO
            data = {
                'file': (BytesIO(f.read()), 'Jord_PO_105983.pdf')
            }
            response = self.app.post('/api/extract-po-pdf', data=data, content_type='multipart/form-data')

        self.assertEqual(response.status_code, 200)
        res = json.loads(response.data)
        self.assertTrue(res.get('success'))
        self.assertEqual(res.get('customer'), 'Jord')
        self.assertEqual(res.get('customer_po'), '105983')
        self.assertEqual(res.get('received_date'), '06/10/2021')
        self.assertEqual(res.get('need_by_date'), '03/31/2022')
        self.assertEqual(res.get('customer_contact'), 'LKumara@jordenergy.com.au')
        self.assertIn('Shanghai', res.get('ship_to', ''))
        self.assertIn('Huancheng Road', res.get('ship_to', ''))
        self.assertEqual(len(res.get('items', [])), 3)

        item1 = res['items'][0]
        self.assertEqual(item1.get('line_num'), '1')
        self.assertEqual(item1.get('part_no'), '348A5633P0016')
        self.assertIn('VALVE MANIFOLD', item1.get('desc', ''))
        self.assertEqual(item1.get('qty'), '36')
        self.assertEqual(item1.get('rms_order_date'), '06/10/2021')
        self.assertEqual(item1.get('rms_need_by_date'), '03/31/2022')

        item2 = res['items'][1]
        self.assertEqual(item2.get('line_num'), '2')
        self.assertEqual(item2.get('part_no'), '348A5633P0026')
        self.assertIn('5 VALVE', item2.get('desc', ''))
        self.assertEqual(item2.get('qty'), '6')

        item3 = res['items'][2]
        self.assertEqual(item3.get('line_num'), '3')
        self.assertEqual(item3.get('part_no'), '348A5633P0016')
        self.assertEqual(item3.get('qty'), '56')
        print("  Jord PO extraction verified successfully!")

    def test_extract_po_syncs_new_contact_and_address(self):
        """Test that PO extraction automatically updates customer contact and address if not present."""
        print("Testing that PO extraction adds contact if not existing...")
        from po_extractor import extract_and_sync_po

        test_customers = {
            'GE': {'addresses': ['Old Address'], 'contacts': []},
            'Jord': {'addresses': [], 'contacts': []}
        }
        ge_pdf_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sample_pos', 'ge_po_sample.pdf')
        res_ge = extract_and_sync_po(ge_pdf_path, customers_data=test_customers)
        self.assertIn('arun.c@ge.com', test_customers['GE']['contacts'])
        self.assertTrue(res_ge['contact_added'])

        jord_pdf_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sample_pos', 'jord_po_sample.pdf')
        res_jord = extract_and_sync_po(jord_pdf_path, customers_data=test_customers)
        self.assertIn('LKumara@jordenergy.com.au', test_customers['Jord']['contacts'])
        self.assertTrue(res_jord['contact_added'])
        self.assertTrue(len(test_customers['Jord']['addresses']) > 0)
        self.assertTrue(res_jord['address_added'])
        print("  Contact and address auto-sync verified successfully!")

    def test_pending_orders_api_and_role_permissions(self):
        """Test admin-only protection and target storage directories for pending orders."""
        print("Testing Pending Orders API authorization and folder logic...")
        from app import get_target_storage_dir

        # 1. Verify target directory mapping
        ge_dir = get_target_storage_dir('GE', '42300302929')
        self.assertTrue(ge_dir.endswith(os.path.join('GE', '42300302929', 'attachements')))

        jord_dir = get_target_storage_dir('Jord', '116509')
        self.assertTrue(jord_dir.endswith(os.path.join('Jord', '116509', 'pdfs')))

        app.config['TESTING'] = False
        app.testing = False
        try:
            # 2. Unauthenticated access -> 401
            unauth_resp = self.app.get('/api/pending-orders')
            self.assertEqual(unauth_resp.status_code, 401)

            # 3. Employee (accounting) access -> Forbidden 403
            login_resp = self.app.post('/api/login', json={'username': 'accounting', 'password': 'Acc12361$'})
            self.assertEqual(login_resp.status_code, 200)

            emp_get = self.app.get('/api/pending-orders')
            self.assertEqual(emp_get.status_code, 403)

            emp_accept = self.app.post('/api/pending-orders/test_po/accept')
            self.assertEqual(emp_accept.status_code, 403)

            emp_delete = self.app.post('/api/pending-orders/test_po/delete')
            self.assertEqual(emp_delete.status_code, 403)

            emp_pdf = self.app.get('/api/pending-orders/test_po/pdf')
            self.assertEqual(emp_pdf.status_code, 403)

            # 4. Admin (raj or sales) access -> 200
            self.app.post('/api/logout')
            admin_login = self.app.post('/api/login', json={'username': 'raj', 'password': 'Plainfield1$'})
            self.assertEqual(admin_login.status_code, 200)

            admin_get = self.app.get('/api/pending-orders')
            self.assertEqual(admin_get.status_code, 200)
            self.assertTrue(admin_get.get_json().get('success'))

            # 5. Verify local JSON fallback persistence and endpoints
            from app import LOCAL_PENDING_FILE, load_local_pending_orders, save_local_pending_orders
            test_pending = {
                'TEST_LOCAL_PO_999': {
                    '_id': 'TEST_LOCAL_PO_999',
                    'customer_po': 'TEST_LOCAL_PO_999',
                    'customer': 'GE',
                    'status': 'pending',
                    'items': [{'item_code': 'WIDGET-X', 'quantity': 10, 'description': 'Fallback Widget'}]
                }
            }
            save_local_pending_orders(test_pending)
            admin_get_fallback = self.app.get('/api/pending-orders')
            self.assertEqual(admin_get_fallback.status_code, 200)
            orders_list = admin_get_fallback.get_json().get('pending_orders', [])
            po_ids = [o.get('customer_po') for o in orders_list]
            self.assertIn('TEST_LOCAL_PO_999', po_ids)

            # Detail route
            detail_res = self.app.get('/api/pending-orders/TEST_LOCAL_PO_999')
            self.assertEqual(detail_res.status_code, 200)
            self.assertEqual(detail_res.get_json().get('order', {}).get('customer'), 'GE')

            # PDF preview endpoint
            pdf_res = self.app.get('/api/pending-orders/TEST_LOCAL_PO_999/pdf')
            self.assertEqual(pdf_res.status_code, 200)
            self.assertEqual(pdf_res.content_type, 'application/pdf')

            # Delete / Reject route
            del_res = self.app.post('/api/pending-orders/TEST_LOCAL_PO_999/delete')
            self.assertEqual(del_res.status_code, 200)
            updated_data = load_local_pending_orders()
            self.assertEqual(updated_data.get('TEST_LOCAL_PO_999', {}).get('status'), 'rejected')

            # Cleanup
            if os.path.exists(LOCAL_PENDING_FILE):
                try:
                    os.remove(LOCAL_PENDING_FILE)
                except Exception:
                    pass

            print("  Pending Orders API authorization, folder paths, and local fallback verified successfully!")
        finally:
            app.config['TESTING'] = True
            app.testing = True

    def test_po_format_validation_and_rejection_rules(self):
        """Test strict PO format validation and rejection of RMS internal documents / quotes."""
        print("Testing PO format validation and rejection rules...")
        from po_extractor import (
            extract_pdf_texts, is_rms_internal_document,
            is_ge_po_format, is_jord_po_format, detect_customer_type
        )

        base_dir = os.path.dirname(os.path.abspath(__file__))
        ge_pdf = os.path.join(base_dir, 'sample_pos', 'ge_po_sample.pdf')
        jord_pdf = os.path.join(base_dir, 'sample_pos', 'jord_po_sample.pdf')
        ps_pdf = os.path.join(base_dir, 'PS 42300276510.pdf')
        ci_pdf = os.path.join(base_dir, 'CI 114784-2.pdf')

        # 1. GE PO sample must pass GE validation and detect as GE
        txt, ltxt, _ = extract_pdf_texts(ge_pdf)
        self.assertFalse(is_rms_internal_document(txt, ltxt)[0])
        ge_valid, _ = is_ge_po_format(txt, ltxt)
        self.assertTrue(ge_valid)
        self.assertFalse(is_jord_po_format(txt, ltxt)[0])
        self.assertEqual(detect_customer_type(txt, ltxt), 'GE')

        # 2. Jord PO sample must pass Jord validation and detect as Jord
        txt_j, ltxt_j, _ = extract_pdf_texts(jord_pdf)
        self.assertFalse(is_rms_internal_document(txt_j, ltxt_j)[0])
        jord_valid, _ = is_jord_po_format(txt_j, ltxt_j)
        self.assertTrue(jord_valid)
        self.assertFalse(is_ge_po_format(txt_j, ltxt_j)[0])
        self.assertEqual(detect_customer_type(txt_j, ltxt_j), 'Jord')

        # 3. RMS Packing Slip must be identified as internal and rejected
        if os.path.exists(ps_pdf):
            txt_ps, ltxt_ps, _ = extract_pdf_texts(ps_pdf)
            is_internal, reason = is_rms_internal_document(txt_ps, ltxt_ps)
            self.assertTrue(is_internal)
            self.assertIn('Packing Slip', reason)
            self.assertFalse(is_ge_po_format(txt_ps, ltxt_ps)[0])
            self.assertFalse(is_jord_po_format(txt_ps, ltxt_ps)[0])
            self.assertEqual(detect_customer_type(txt_ps, ltxt_ps), 'UNKNOWN')

        # 4. RMS Commercial Invoice must be identified as internal and rejected
        if os.path.exists(ci_pdf):
            txt_ci, ltxt_ci, _ = extract_pdf_texts(ci_pdf)
            is_internal_ci, reason_ci = is_rms_internal_document(txt_ci, ltxt_ci)
            self.assertTrue(is_internal_ci)
            self.assertIn('Commercial Invoice', reason_ci)
            self.assertFalse(is_ge_po_format(txt_ci, ltxt_ci)[0])
            self.assertFalse(is_jord_po_format(txt_ci, ltxt_ci)[0])
            self.assertEqual(detect_customer_type(txt_ci, ltxt_ci), 'UNKNOWN')

        print("  PO format validation and rejection rules verified successfully!")

    def test_outlook_po_sync_rules_and_internal_filtering(self):
        """Test sender classification, attachment validation, and 0-item skipping in outlook_po_sync."""
        print("Testing outlook sync sender filtering and attachment rules...")
        import tempfile
        from outlook_po_sync import get_customer_from_sender, process_po_pdf, process_eml_file

        # 1. Sender classification
        self.assertEqual(get_customer_from_sender('accounting@rmsint.net'), 'IGNORE_INTERNAL')
        self.assertEqual(get_customer_from_sender('sales@rmsint.net'), 'IGNORE_INTERNAL')
        self.assertEqual(get_customer_from_sender('support@rmsint.net'), 'IGNORE_INTERNAL')
        self.assertEqual(get_customer_from_sender('buyer@ge.com'), 'GE')
        self.assertEqual(get_customer_from_sender('buyer@gevernova.com'), 'GE')
        self.assertEqual(get_customer_from_sender('contact@jordenergy.com.au'), 'Jord')
        self.assertEqual(get_customer_from_sender('developer.akash8@gmail.com'), 'TEST')
        self.assertIsNone(get_customer_from_sender('random_spam@xyz.com'))

        # 2. process_po_pdf rejects internal documents
        base_dir = os.path.dirname(os.path.abspath(__file__))
        ps_pdf = os.path.join(base_dir, 'PS 42300276510.pdf')
        if os.path.exists(ps_pdf):
            res_ps = process_po_pdf(ps_pdf, expected_customer='GE')
            self.assertIsNone(res_ps)

        # 3. process_po_pdf accepts valid GE PO
        ge_pdf = os.path.join(base_dir, 'sample_pos', 'ge_po_sample.pdf')
        with tempfile.TemporaryDirectory() as tmp_storage:
            res_ge = process_po_pdf(ge_pdf, expected_customer='GE', base_storage_dir=tmp_storage)
            self.assertIsNotNone(res_ge)
            self.assertEqual(res_ge['customer'], 'GE')
            self.assertTrue(len(res_ge['items']) > 0)

        # 4. Multi-attachment EML: processes only genuine PO, skips Quote attachment
        jord_eml = os.path.join(base_dir, 'example-customer-emails', 'Price Confirmation – JEN2186_JEN2209 – Chevron Kilby E025 – Receptacle – RMS.eml')
        if os.path.exists(jord_eml):
            with tempfile.TemporaryDirectory() as tmp_storage:
                processed = process_eml_file(jord_eml, base_storage_dir=tmp_storage)
                self.assertTrue(processed)
                # Verify PO-116509 was saved in target storage
                jord_order_dir = os.path.join(tmp_storage, 'Jord', '116509', 'pdfs')
                self.assertTrue(os.path.exists(jord_order_dir))
                files_saved = os.listdir(jord_order_dir)
                self.assertTrue(any('PO-116509' in f for f in files_saved))
                # Verify quote was NOT saved
                self.assertFalse(any('Quote' in f for f in files_saved))

        print("  Outlook sync sender filtering and attachment rules verified successfully!")

    def test_existing_po_diff_detection_and_api(self):
        """Test detection of existing POs, diff older_version generation, and API responses."""
        print("Testing existing PO diff detection and older_version API...")
        from app import (
            get_existing_po_record, load_local_pending_orders,
            save_local_pending_orders, LOCAL_PENDING_FILE
        )

        # 1. Test get_existing_po_record with an existing PO in Excel (e.g. 111718 or 105983)
        older = get_existing_po_record('111718')
        if older:
            self.assertEqual(older.get('customer_po'), '111718')
            self.assertIn('Active Sheet', older.get('source', ''))
            self.assertTrue(len(older.get('items', [])) > 0)

        # 2. Test older_version priority when doc['previous_version'] exists
        prev_doc = {
            'customer': 'GE',
            'customer_po': '42300999999',
            'received_date': '01/01/2026',
            'items': [{'line_num': '1', 'part_no': 'OLD-PART', 'qty': '5', 'desc': 'Old Part'}]
        }
        current_doc = {
            'customer': 'GE',
            'customer_po': '42300999999',
            'received_date': '02/01/2026',
            'items': [{'line_num': '1', 'part_no': 'OLD-PART', 'qty': '10', 'desc': 'Updated Part'}],
            'previous_version': prev_doc,
            'is_updated': True
        }
        from_doc = get_existing_po_record('42300999999', current_doc)
        self.assertIsNotNone(from_doc)
        self.assertEqual(from_doc['source'], 'Previous PO Document')
        self.assertEqual(from_doc['items'][0]['qty'], '5')

        # 3. Test API endpoint returns older_version and is_updated
        test_local = {
            'TEST_DIFF_PO_1': {
                'customer': 'Jord',
                'customer_po': 'TEST_DIFF_PO_1',
                'status': 'pending',
                'items': [{'line_num': '1', 'part_no': 'J-100', 'qty': '20', 'desc': 'New Jord Part'}],
                'previous_version': {
                    'customer': 'Jord',
                    'customer_po': 'TEST_DIFF_PO_1',
                    'items': [{'line_num': '1', 'part_no': 'J-100', 'qty': '10', 'desc': 'Original Jord Part'}]
                },
                'is_updated': True
            }
        }
        save_local_pending_orders(test_local)
        try:
            # Login as admin to query API
            self.app.post('/api/login', json={'username': 'admin', 'password': 'Adm12361$!'})
            res = self.app.get('/api/pending-orders')
            self.assertEqual(res.status_code, 200)
            pending_list = res.get_json().get('pending_orders', [])
            target = next((p for p in pending_list if p.get('customer_po') == 'TEST_DIFF_PO_1'), None)
            self.assertIsNotNone(target)
            self.assertTrue(target.get('is_updated'))
            self.assertTrue(target.get('has_existing_record'))

            # Detail route
            detail_res = self.app.get('/api/pending-orders/TEST_DIFF_PO_1')
            self.assertEqual(detail_res.status_code, 200)
            data = detail_res.get_json()
            self.assertTrue(data.get('is_updated'))
            self.assertIsNotNone(data.get('older_version'))
            self.assertEqual(data['older_version']['items'][0]['qty'], '10')
            self.assertEqual(data['order']['items'][0]['qty'], '20')
            self.assertTrue(data.get('has_difference'))
            self.assertFalse(data.get('is_identical'))

            # 4. Test Identical PO (Same values -> has_difference: False, is_identical: True)
            test_identical = {
                'TEST_IDENTICAL_PO_2': {
                    'customer': 'GE',
                    'customer_po': 'TEST_IDENTICAL_PO_2',
                    'received_date': '05/10/2026',
                    'status': 'pending',
                    'items': [{'line_num': '1', 'part_no': 'SAME-PART', 'qty': '3', 'desc': 'Identical Valve'}],
                    'previous_version': {
                        'customer': 'GE',
                        'customer_po': 'TEST_IDENTICAL_PO_2',
                        'received_date': '05/10/2026',
                        'items': [{'line_num': '1', 'part_no': 'SAME-PART', 'qty': '3', 'desc': 'Identical Valve'}]
                    },
                    'is_updated': True
                }
            }
            save_local_pending_orders(test_identical)
            id_res = self.app.get('/api/pending-orders/TEST_IDENTICAL_PO_2')
            self.assertEqual(id_res.status_code, 200)
            id_data = id_res.get_json()
            self.assertFalse(id_data.get('has_difference'))
            self.assertTrue(id_data.get('is_identical'))

            # 5. Test PO with older version on disk (42300302929)
            ge_disk_res = self.app.get('/api/pending-orders/42300302929')
            if ge_disk_res.status_code == 200:
                ge_data = ge_disk_res.get_json()
                self.assertIsNotNone(ge_data.get('older_version'))
                self.assertIn('Previous Document', ge_data['older_version'].get('source', ''))
                self.assertFalse(ge_data.get('has_difference'))
                self.assertTrue(ge_data.get('is_identical'))

            # 6. Test PO with no older version anywhere (118104)
            jord_res = self.app.get('/api/pending-orders/118104')
            if jord_res.status_code == 200:
                jord_data = jord_res.get_json()
                self.assertIsNone(jord_data.get('older_version'))
                self.assertFalse(jord_data.get('is_updated'))
                self.assertFalse(jord_data.get('has_difference'))
                self.assertFalse(jord_data.get('is_identical'))

        finally:
            if os.path.exists(LOCAL_PENDING_FILE):
                try:
                    os.remove(LOCAL_PENDING_FILE)
                except Exception:
                    pass

        print("  Existing PO diff detection and older_version API verified successfully!")


if __name__ == '__main__':
    unittest.main()





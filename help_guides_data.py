import os
import json
import base64
import hashlib
import hmac
import secrets

# ==========================================
# Cryptographic Locking & Encryption Helpers
# ==========================================

def derive_key(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 100000)

def encrypt_payload(data: dict or list or str, password: str) -> dict:
    """
    Encrypts a JSON serializable payload using PBKDF2-HMAC-SHA256 CTR stream cipher
    with HMAC authentication tag. Returns a dictionary with ciphertext and crypto metadata.
    """
    plaintext = json.dumps(data).encode('utf-8')
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(16)
    key = derive_key(password, salt)
    
    # Keystream generation (CTR mode)
    keystream = bytearray()
    counter = 0
    while len(keystream) < len(plaintext):
        block = hmac.new(key, nonce + counter.to_bytes(4, 'big'), hashlib.sha256).digest()
        keystream.extend(block)
        counter += 1
        
    ciphertext = bytes(p ^ k for p, k in zip(plaintext, keystream[:len(plaintext)]))
    mac = hmac.new(key, salt + nonce + ciphertext, hashlib.sha256).digest()
    
    encrypted_blob = base64.b64encode(salt + nonce + mac + ciphertext).decode('ascii')
    # Short preview snippet of the ciphertext for UI visualization
    cipher_preview = base64.b16encode(ciphertext[:24]).decode('ascii') + "..."
    
    return {
        "encrypted_blob": encrypted_blob,
        "cipher_algo": "AES/CTR-PBKDF2-HMAC-SHA256",
        "cipher_preview": cipher_preview,
        "is_locked": True
    }

def decrypt_payload(encrypted_blob: str, password: str):
    """
    Decrypts an encrypted blob with the user's password.
    Returns the parsed JSON data, or raises ValueError on invalid password or tampering.
    """
    raw = base64.b64decode(encrypted_blob.encode('ascii'))
    if len(raw) < 16 + 16 + 32:
        raise ValueError("Malformed ciphertext.")
    
    salt = raw[:16]
    nonce = raw[16:32]
    expected_mac = raw[32:64]
    ciphertext = raw[64:]
    
    key = derive_key(password, salt)
    computed_mac = hmac.new(key, salt + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(expected_mac, computed_mac):
        raise ValueError("Invalid password or authentication failed.")
    
    keystream = bytearray()
    counter = 0
    while len(keystream) < len(ciphertext):
        block = hmac.new(key, nonce + counter.to_bytes(4, 'big'), hashlib.sha256).digest()
        keystream.extend(block)
        counter += 1
        
    plaintext = bytes(c ^ k for c, k in zip(ciphertext, keystream[:len(ciphertext)]))
    return json.loads(plaintext.decode('utf-8'))


# ==========================================
# Comprehensive Guide Contents
# ==========================================

HELP_GUIDES = {
    "accounting": {
        "id": "accounting",
        "title": "Accounting User Guide",
        "subtitle": "Operational Data Management · Invoicing & Payments",
        "owner": "accounting",
        "role": "employee",
        "badge": "accounting ACCOUNTING",
        "icon": "💵",
        "pdf_filename": "RMS ODM Guide - accounting.pdf",
        "overview": {
            "summary": "Your job in the tool is the invoice and payment boxes on each order. Everything else is shown to you read-only, so you can see the full picture without risk of changing it.",
            "what_you_can_do": [
                "Account Receivable — record invoice and payment details against outbound orders.",
                "Account Payable — record invoice and payment details against incoming deliveries.",
                "Set the invoice status: it turns to INVOICED once both the invoice date and invoice number are filled in.",
                "You cannot change shipping or receiving details — dates, carriers, weights and part details are read-only for you.",
                "You cannot generate documents or create orders."
            ]
        },
        "parts": [
            {
                "id": "part-1",
                "title": "Part 1 · Signing in and finding your way around",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Open the tool and sign in",
                        "description": "Start the tool the way you normally do (the desktop shortcut). It opens in your web browser at the sign-in screen. Type your username ('accounting'), type your password, then click Sign In.",
                        "tip": "If the screen ever jumps back to sign-in while you are working, your session has expired. Sign in again — nothing you already saved is lost."
                    },
                    {
                        "step_number": 2,
                        "title": "Check the top bar",
                        "description": "Once you are in, the bar across the top confirms who you are signed in as (accounting employee), how many records loaded, and gives you the light/dark switch and the Logout button."
                    },
                    {
                        "step_number": 3,
                        "title": "Pick the file, sheet and section",
                        "description": "The second bar shows which Excel file the tool is reading and which sheet inside it. Your two sections are named for the work you do: Account Receivable (money coming in, from outbound orders) and Account Payable (money going out, against deliveries).",
                        "tip": "Pick File opens a file browser if you ever need to point the tool at a different workbook. The sheet dropdown switches between the sheets inside the current file — leave it on Main unless you are told otherwise."
                    },
                    {
                        "step_number": 4,
                        "title": "Everything except your fields is read-only",
                        "description": "When you open a record, the shipping and receiving details are shown but greyed out, and there is no Generate button. That is expected — you only fill in the invoice and payment boxes.",
                        "tip": "This protects the warehouse's data from accidental edits. If a shipping detail is wrong, ask raj or sales to correct it."
                    }
                ]
            },
            {
                "id": "part-2",
                "title": "Part 2 · Account Receivable — invoicing outbound orders",
                "description": "Use this tab to record what you invoiced the customer and what they paid.",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Find the order you need",
                        "description": "The list on the left shows every row from the sheet, newest first. Use Previous and Next at the bottom to move through the pages. Click any row to open it."
                    },
                    {
                        "step_number": 2,
                        "title": "Search instead of scrolling",
                        "description": "Type into the search box to narrow the list. It matches on P.O. number, RMS P.O., part description, customer and date — so any of those will find a row.",
                        "tip": "Searching a customer P.O. number is usually the fastest way to land on the right row. Clear the box to get the full list back."
                    },
                    {
                        "step_number": 3,
                        "title": "Open the order and find your fields",
                        "description": "Click the row. Each line on the P.O. gets its own card, with the part details at the top (read-only) and your invoice and payment boxes underneath."
                    },
                    {
                        "step_number": 4,
                        "title": "Enter the invoice date and number",
                        "description": "Fill in the Invoice Number and the Invoice Date. As soon as you type an invoice number, today's date is filled in for you — change it if the invoice is dated differently.",
                        "tip": "The status on the record list changes to INVOICED once both the invoice date and the invoice number are filled in. With either one missing it stays TO BE INVOICED."
                    },
                    {
                        "step_number": 5,
                        "title": "Record the payment",
                        "description": "Fill in Payment Type (for example Full or Partial), Payment Reference (a cheque or reference number), Payment Mode (Wire, Check, ACH) and the Payment Date. Typing a reference or a mode fills today's date in for you."
                    },
                    {
                        "step_number": 6,
                        "title": "Save your changes",
                        "description": "Click Save Changes at the bottom of the panel. Your invoice and payment details are written into the Excel sheet.",
                        "note": "If the workbook is open in Microsoft Excel on this machine, saving fails. Close it in Excel and click Save Changes again."
                    }
                ]
            },
            {
                "id": "part-3",
                "title": "Part 3 · Account Payable — invoices against deliveries",
                "description": "Same job, on the incoming side. The screen works identically.",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Switch to Account Payable",
                        "description": "Click the Account Payable tab. The list shows deliveries rather than outbound orders."
                    },
                    {
                        "step_number": 2,
                        "title": "Open the delivery",
                        "description": "Click the row. Again the delivery details are read-only, and each line gets a card with your invoice and payment boxes."
                    },
                    {
                        "step_number": 3,
                        "title": "Enter the invoice and payment details",
                        "description": "Fill in the same six boxes: invoice date, invoice number, payment type, payment reference, payment date and payment mode."
                    },
                    {
                        "step_number": 4,
                        "title": "Save to Sheet",
                        "description": "Click Save to Sheet at the bottom of the panel to persist all invoice and payment updates."
                    }
                ]
            },
            {
                "id": "part-4",
                "title": "Part 4 · Quick reference & Troubleshooting",
                "quick_reference": [
                    {"action": "Find an order fast", "instructions": "Type the customer P.O. or invoice number into the search box."},
                    {"action": "Mark something as invoiced", "instructions": "Fill in both the invoice date and the invoice number."},
                    {"action": "Leave something to be invoiced", "instructions": "Leave either box blank — the status stays TO BE INVOICED."},
                    {"action": "See which rows are still outstanding", "instructions": "Look at the status column in the record list."},
                    {"action": "Correct a shipping or receiving detail", "instructions": "Ask raj or sales — those fields are read-only for you."},
                    {"action": "Switch between a light and dark screen", "instructions": "Click the sun / moon button, top right."},
                    {"action": "Sign out", "instructions": "Click Logout, top right."}
                ],
                "troubleshooting": [
                    {
                        "issue": "'The Excel file is currently open in another program'",
                        "solution": "The workbook is open in Microsoft Excel on this machine. Close it there, then save again."
                    },
                    {
                        "issue": "The record list is empty",
                        "solution": "Check the sheet dropdown in the second bar is set to Main."
                    },
                    {
                        "issue": "The screen jumps back to sign-in",
                        "solution": "Your session expired. Sign in again; anything you already saved is safe."
                    },
                    {
                        "issue": "A field will not let me type in it",
                        "solution": "If it is greyed out, it is not one of yours. Only the invoice and payment boxes on the item cards are editable for you."
                    },
                    {
                        "issue": "The status still says TO BE INVOICED",
                        "solution": "It only flips to INVOICED when the invoice date and the invoice number are both filled in."
                    },
                    {
                        "issue": "There is no Generate button",
                        "solution": "That is correct. Documents are generated by the warehouse and admin sign-ins."
                    }
                ]
            }
        ]
    },

    "warehouse": {
        "id": "warehouse",
        "title": "Warehouse User Guide",
        "subtitle": "Operational Data Management · Shipping & Receiving",
        "owner": "warehouse",
        "role": "employee",
        "badge": "warehouse WAREHOUSE",
        "icon": "🏭",
        "pdf_filename": "RMS ODM Guide - warehouse.pdf",
        "overview": {
            "summary": "This guide covers the two things you do in the tool: booking deliveries in, and getting orders out with their paperwork printed. Work down the panel and save at the end.",
            "what_you_can_do": [
                "Shipping — complete an outbound order, attach parcel photos, email the customer, and generate the packing slip, commercial invoice and part labels.",
                "Receiving — book a delivery in, pull barcode scans from the phone scanner, attach scanned paperwork.",
                "You cannot create new orders — there is no Order Entry tab. Ask raj or sales.",
                "You cannot change an order once its tracking number is saved. Ask an admin."
            ]
        },
        "parts": [
            {
                "id": "part-1",
                "title": "Part 1 · Signing in and finding your way around",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Open the tool and sign in",
                        "description": "Start the tool the way you normally do (the desktop shortcut). It opens in your web browser at the sign-in screen. Type your username ('warehouse'), type your password, then click Sign In.",
                        "tip": "If the screen ever jumps back to sign-in while you are working, your session has expired. Sign in again — nothing you already saved is lost."
                    },
                    {
                        "step_number": 2,
                        "title": "Check the top bar",
                        "description": "Once you are in, the bar across the top confirms who you are signed in as (warehouse employee), how many records loaded, and gives you the light/dark switch and the Logout button."
                    },
                    {
                        "step_number": 3,
                        "title": "Pick the file, sheet and section",
                        "description": "The second bar shows which Excel file the tool is reading and which sheet inside it. You have two sections: Shipping and Receiving. Click a tab to switch between them. (Order Entry is for administrators, so you will not see that tab.)",
                        "tip": "Pick File opens a file browser if you ever need to point the tool at a different workbook. Leave it on Main unless you are told otherwise."
                    }
                ]
            },
            {
                "id": "part-2",
                "title": "Part 2 · Shipping — sending an order out",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Find the order you need",
                        "description": "The list on the left shows every row from the sheet, newest first. Use Previous and Next at the bottom to move through the pages. Click any row to open it."
                    },
                    {
                        "step_number": 2,
                        "title": "Search instead of scrolling",
                        "description": "Type into the search box to narrow the list. It matches on P.O. number, RMS P.O., part description, customer and date.",
                        "tip": "Searching a customer P.O. number is usually the fastest way to land on the right row."
                    },
                    {
                        "step_number": 3,
                        "title": "Open the order",
                        "description": "Click the row. The panel on the right fills in with the details for that customer P.O. If the P.O. has several lines, all of them open together."
                    },
                    {
                        "step_number": 4,
                        "title": "Enter the boxes, weights and dimensions",
                        "description": "Set No. of boxes first. If it is 1 you get a single row of fields. If it is more than 1, you get a line per box so each carton gets its own weight and size.",
                        "tip": "Fill in every row. These weights and sizes print on the paperwork."
                    },
                    {
                        "step_number": 5,
                        "title": "Choose the carrier and enter the tracking number",
                        "description": "Pick the carrier — FedEx, DHL, UPS, Shippo, or Others to type a name yourself — then paste in the tracking or pro number.",
                        "note": "Enter the tracking number last. The moment it is saved, the order is locked and you will not be able to change anything else on it."
                    },
                    {
                        "step_number": 6,
                        "title": "Check the item details",
                        "description": "Each line on the P.O. gets its own card. Check the part number, description, quantity, backordered quantity and HS code against what you are actually shipping."
                    },
                    {
                        "step_number": 7,
                        "title": "Attach the parcel photos",
                        "description": "Click Capture a image on the item card. Photos you took in the phone scanner app are listed here. Tick the ones for this shipment, check the destination folder at the top, then click Link images to current shipping."
                    },
                    {
                        "step_number": 8,
                        "title": "Confirm the photo attached",
                        "description": "The photo appears in a Linked Images list on the item card. Click the file name to open it and check it is the right one.",
                        "tip": "The folder is filled in for you from the customer and P.O. numbers — you normally do not need to change it."
                    },
                    {
                        "step_number": 9,
                        "title": "Tick Accepted on every item",
                        "description": "Each item must be marked Accepted before the tool will generate anything. The tick only takes if that item has a photo linked and every field filled in.",
                        "tip": "If the tick springs back off, read the message. It tells you whether a photo is missing or a field is blank, and the empty fields turn red."
                    },
                    {
                        "step_number": 10,
                        "title": "Generate the three documents",
                        "description": "Click Generate All 3 Documents. The tool builds the packing slip and commercial invoice as PDFs, and the part labels as a Word file, into the Outputs folder."
                    },
                    {
                        "step_number": 11,
                        "title": "Print and find the files",
                        "description": "Everything generated is listed under Generated Documents below the records list. Click a file to open it, then print it as usual. Show in Folder opens the folder."
                    },
                    {
                        "step_number": 12,
                        "title": "Save your changes to the sheet",
                        "description": "Click Save Changes. This writes the dates, boxes, weights, carrier, tracking and item details back into the Excel file.",
                        "note": "If the workbook is open in Microsoft Excel on this machine, saving fails. Close it in Excel and try again."
                    },
                    {
                        "step_number": 13,
                        "title": "What a locked order looks like",
                        "description": "If the order already has a tracking number, a padlock banner appears at the top of the panel. Every field turns read-only, the Save Changes button disappears, and Generate All 3 Documents and Send Email stop working. You can still read everything.",
                        "tip": "If something on a locked order genuinely needs changing — or you need to re-print its documents — ask raj or sales. They can still edit it."
                    }
                ]
            },
            {
                "id": "part-3",
                "title": "Part 3 · Receiving — booking a delivery in",
                "description": "Use this tab when goods arrive from a vendor.",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Switch to the Receiving tab and find the delivery",
                        "description": "Click Receiving. Same layout: list on the left, panel on the right. Search by RMS P.O. or part description to find the row."
                    },
                    {
                        "step_number": 2,
                        "title": "Record what arrived",
                        "description": "Fill in the received date, pick the Courier from the dropdown, and enter the tracking or pro number. If the courier is not listed — a freight carrier, or a customer pick-up — choose Others and type the name in the box that appears."
                    },
                    {
                        "step_number": 3,
                        "title": "Pull a tracking number from the phone scanner",
                        "description": "Rather than typing a long number, click Check scans. Barcodes you scanned in the phone app in the last few minutes appear here — click one to drop it in."
                    },
                    {
                        "step_number": 4,
                        "title": "Check the items and count the boxes",
                        "description": "Each line gets a card. Correct anything that does not match the delivery, and fill in the number of boxes with their weights and sizes."
                    },
                    {
                        "step_number": 5,
                        "title": "Attach the delivery paperwork",
                        "description": "Click Capture Documents on an item card. Paperwork you scanned in the phone app appears as PDFs — tick the ones for this delivery and link them."
                    },
                    {
                        "step_number": 6,
                        "title": "Add notes and save",
                        "description": "Add anything worth recording, then click Save to Sheet.",
                        "note": "Receiving locks the same way as shipping: once the receiving tracking number is saved, only an admin can change that row."
                    }
                ]
            },
            {
                "id": "part-4",
                "title": "Part 4 · Quick reference & Troubleshooting",
                "quick_reference": [
                    {"action": "Find an order fast", "instructions": "Type the customer P.O. or RMS P.O. into the search box."},
                    {"action": "Attach a photo you just took", "instructions": "Click Capture a image, tick it, link it."},
                    {"action": "Print the packing slip and invoice", "instructions": "Tick Accepted on each item, then Generate All 3 Documents."},
                    {"action": "Get a tracking number off a barcode", "instructions": "Receiving tab → Check scans."},
                    {"action": "Enter a courier that is not listed", "instructions": "Pick Others, then type the name in the box that appears."},
                    {"action": "Change or re-print a locked order", "instructions": "Ask raj or sales — both are blocked once tracking is saved."},
                    {"action": "Create a new order", "instructions": "Ask raj or sales — Order Entry is admin-only."},
                    {"action": "Switch between a light and dark screen", "instructions": "Click the sun / moon button, top right."},
                    {"action": "Sign out", "instructions": "Click Logout, top right."}
                ],
                "troubleshooting": [
                    {
                        "issue": "'The Excel file is currently open in another program'",
                        "solution": "The workbook is open in Microsoft Excel on this machine. Close it there, then save again."
                    },
                    {
                        "issue": "The record list is empty",
                        "solution": "Check the sheet dropdown in the second bar is set to Main."
                    },
                    {
                        "issue": "The screen jumps back to sign-in",
                        "solution": "Your session expired. Sign in again; anything you already saved is safe."
                    },
                    {
                        "issue": "The Accepted tick will not stay on",
                        "solution": "That item needs a linked photo, or a field is empty. The message says which, and empty fields turn red."
                    },
                    {
                        "issue": "'This order is completed ... only an Admin can edit'",
                        "solution": "A tracking number is already saved on that row. Ask raj or sales."
                    },
                    {
                        "issue": "No scans or photos in the pop-up",
                        "solution": "Nothing was captured in the phone app recently, or the tool cannot reach it. Click Refresh first."
                    }
                ]
            }
        ]
    },

    "raj": {
        "id": "raj",
        "title": "Raj Administrator Guide",
        "subtitle": "Operational Data Management · Full System Control",
        "owner": "raj",
        "role": "admin",
        "badge": "raj ADMINISTRATOR",
        "icon": "👑",
        "pdf_filename": "RMS ODM Guide - raj (Admin).pdf",
        "overview": {
            "summary": "Every part of the tool is available to you: shipping, receiving, creating new orders, and editing orders that are locked for everyone else. This guide walks through each one in turn.",
            "what_you_can_do": [
                "Shipping — complete an outbound order, attach parcel photos, email the customer, and generate the packing slip, commercial invoice and part labels.",
                "Receiving — book a delivery in, pull barcode scans from the phone scanner, attach scanned paperwork.",
                "Order Entry — create a brand-new order, and add new customers, addresses and contacts. Each requested line carries its own RMS P.O., Vendor P.O. and RMS dates.",
                "Edit orders that are completed and locked for warehouse staff.",
                "Switch which Excel file and which sheet the tool reads."
            ]
        },
        "parts": [
            {
                "id": "part-1",
                "title": "Part 1 · Signing in and finding your way around",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Open the tool and sign in",
                        "description": "Start the tool the way you normally do (the desktop shortcut). It opens in your web browser at the sign-in screen. Type your username ('raj'), type your password, then click Sign In.",
                        "tip": "If the screen ever jumps back to sign-in while you are working, your session has expired. Sign in again — nothing you already saved is lost."
                    },
                    {
                        "step_number": 2,
                        "title": "Check the top bar",
                        "description": "Once you are in, the bar across the top confirms who you are signed in as (raj admin), how many records loaded, and gives you the light/dark switch and the Logout button."
                    },
                    {
                        "step_number": 3,
                        "title": "Pick the file, sheet and section",
                        "description": "The second bar shows which Excel file the tool is reading and which sheet inside it. You have three sections: Shipping, Receiving and Order Entry. Click a tab to switch between them.",
                        "tip": "Pick File opens a file browser if you ever need to point the tool at a different workbook. Leave it on Main unless you are told otherwise."
                    }
                ]
            },
            {
                "id": "part-2",
                "title": "Part 2 · Shipping — sending an order out",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Find the order you need",
                        "description": "The list on the left shows every row from the sheet, newest first. Use Previous and Next at the bottom to move through the pages. Click any row to open it."
                    },
                    {
                        "step_number": 2,
                        "title": "Search instead of scrolling",
                        "description": "Type into the search box to narrow the list. It matches on P.O. number, RMS P.O., part description, customer and date — so any of those will find a row."
                    },
                    {
                        "step_number": 3,
                        "title": "Open the order",
                        "description": "Click the row. The panel on the right fills in with everything the tool knows about that customer P.O. If a P.O. has several lines, all of them open together."
                    },
                    {
                        "step_number": 4,
                        "title": "Enter the boxes, weights and dimensions",
                        "description": "Set No. of boxes first. If it is 1 you get a single row of fields. If it is more than 1, the tool gives you a line per box so each carton gets its own weight and size.",
                        "tip": "Change No. of boxes and the rows below update immediately. Fill every row — these weights and sizes print on the paperwork."
                    },
                    {
                        "step_number": 5,
                        "title": "Choose the carrier and enter the tracking number",
                        "description": "Pick the carrier from the dropdown — FedEx, DHL, UPS, Shippo, or Others if you need to type a name yourself. Then paste in the tracking or pro number.",
                        "note": "Once a tracking number is saved this order counts as completed. Warehouse staff can no longer edit it — only raj and sales can."
                    },
                    {
                        "step_number": 6,
                        "title": "Check the item details",
                        "description": "Each line on the P.O. gets its own card. Confirm the part number, description, quantity, backordered quantity, HS code and invoice amount — these are what print on the invoice."
                    },
                    {
                        "step_number": 7,
                        "title": "Attach the parcel photos",
                        "description": "Click Capture a image on the item card. The tool lists photos taken in the phone scanner app. Tick the ones for this shipment, check the destination folder at the top, then click Link images to current shipping."
                    },
                    {
                        "step_number": 8,
                        "title": "Confirm the photo attached",
                        "description": "Once linked, the photo appears in a Linked Images list on the item card. Click the file name to open it.",
                        "tip": "The destination folder is filled in for you from the customer and P.O. numbers. Linked photos are copied there and a link is written into the sheet."
                    },
                    {
                        "step_number": 9,
                        "title": "Check the addresses and notes",
                        "description": "The Sold To and Ship To addresses come from the sheet. Below them you can add a free replacement line and any invoice notes — one note per line."
                    },
                    {
                        "step_number": 10,
                        "title": "Email the customer",
                        "description": "Type an address into Customer Email and press comma or space to turn it into a tag. Add as many as you need, then click Send Email. A copy also goes to rajan@rmsint.net and sales@rmsint.net."
                    },
                    {
                        "step_number": 11,
                        "title": "Tick Accepted on every item",
                        "description": "Before the tool will generate anything, each item must be marked Accepted. The tick only takes if that item has a photo linked and every field filled in.",
                        "tip": "If the tick springs back off, read the message — it says whether a photo is missing or a field is blank, and the empty fields turn red."
                    },
                    {
                        "step_number": 12,
                        "title": "Generate the three documents",
                        "description": "Click Generate All 3 Documents. The tool builds the packing slip and the commercial invoice as PDFs, and the part labels as a Word file, all into your Outputs folder."
                    },
                    {
                        "step_number": 13,
                        "title": "Find the files again later",
                        "description": "Everything you have generated is listed under Generated Documents, below the records list. Click a file name to open it, or Show in Folder to open the whole folder."
                    },
                    {
                        "step_number": 14,
                        "title": "Save your changes to the sheet",
                        "description": "Click Save Changes. This writes the dates, boxes, weights, carrier, tracking and item details back into the Excel file.",
                        "note": "If the workbook is open in Microsoft Excel on this machine, saving fails. Close it in Excel and click Save Changes again."
                    }
                ]
            },
            {
                "id": "part-3",
                "title": "Part 3 · Receiving — booking a delivery in",
                "description": "Use this tab when goods arrive from a vendor.",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Switch to the Receiving tab",
                        "description": "Click Receiving at the top. You get the same layout — a list on the left, a panel on the right."
                    },
                    {
                        "step_number": 2,
                        "title": "Open the delivery and record what arrived",
                        "description": "Click the row, then fill in the received date, pick the Courier from the dropdown, and enter the tracking or pro number. If the courier is not in the list — choose Others and type the name in the box that appears.",
                        "tip": "The dropdown matches the one in Shipping. Existing rows load into it automatically — anything that is not one of the five options shows as Others with the original text kept."
                    },
                    {
                        "step_number": 3,
                        "title": "Pull a tracking number from the phone scanner",
                        "description": "Rather than typing a long tracking number, click Check scans. Barcodes scanned in the phone app in the last few minutes appear here — click one to drop it into the box."
                    },
                    {
                        "step_number": 4,
                        "title": "Check the items received",
                        "description": "Each line gets a card: line number, part number, description and quantity received. Correct anything that does not match what actually turned up."
                    },
                    {
                        "step_number": 5,
                        "title": "Attach the delivery paperwork",
                        "description": "Click Capture Documents on an item card. Paperwork scanned in the phone app appears as PDFs — tick the ones for this delivery, check the folder, and link them."
                    },
                    {
                        "step_number": 6,
                        "title": "Add notes and save",
                        "description": "Add anything worth recording about the delivery, then click Save to Sheet."
                    }
                ]
            },
            {
                "id": "part-4",
                "title": "Part 4 · Order Entry — creating a new order",
                "description": "This tab is only available to raj and sales. Use it to review automated pending customer POs or to manually enter an order.",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Check the Pending Orders queue (auto-synced from email)",
                        "description": "At the top of the Order Entry tab, the Pending Orders section automatically displays customer purchase orders extracted from incoming emails (GE and Jord). Each row shows Customer, Customer P.O. #, Date Received, Need By Date, number of line items, Status / Revision badge, and available action buttons.",
                        "image": "/guide_assets/pending_orders_table.png",
                        "image_caption": "Pending Orders queue showing customer orders, status badges, and action buttons.",
                        "buttons": [
                            {"name": "🔄 Refresh", "description": "Fetches the latest incoming customer purchase orders from the database without refreshing the whole web page."},
                            {"name": "🔍 Verify & Accept", "description": "Displayed for brand new customer POs ('New RFQ / PO'). Opens the split document verification view to review the original customer PDF against extracted fields before adding to Excel."},
                            {"name": "🔍 Review Difference", "description": "Displayed for revised POs ('⚠️ Revision / Updated'). Opens a side-by-side comparison modal with previous version values on the left and updated values highlighted in green on the right."},
                            {"name": "👁️ View Details", "description": "Displayed for identical existing POs ('⚠️ Existing'). Opens the standard view of the order information and line items."},
                            {"name": "✅ Accept", "description": "Displayed on identical existing POs ('⚠️ Existing') to immediately commit and write the order to the Excel tracking sheet."},
                            {"name": "🗑️ Delete", "description": "Rejects the pending purchase order and removes it permanently from the pending review list."}
                        ],
                        "tip": "Internal RMS documents (e.g. Packing Slips, Commercial Invoices) and zero-item confirmation messages are automatically filtered out during email synchronization."
                    },
                    {
                        "step_number": 2,
                        "title": "Verify customer PO document & extracted records (for New POs)",
                        "description": "When clicking 🔍 Verify & Accept on a new order, a split verification modal opens. Staff can visually verify the customer's attached PDF document on the left against the extracted order details and line items table on the right.",
                        "image": "/guide_assets/po_document_verification.png",
                        "image_caption": "Document Verification View with original PDF preview on the left and extracted Excel fields on the right.",
                        "buttons": [
                            {"name": "Document Preview (Left)", "description": "Interactive embedded PDF viewer showing the customer's purchase order with thumbnail navigation panel collapsed for full width reading."},
                            {"name": "Open Full PDF ↗", "description": "Opens the complete PDF in a new browser tab for full-screen inspection, printing, or local download."},
                            {"name": "Extracted Details (Right)", "description": "Lists customer info, order dates, contact email, delivery address, notes, and the line items table that will be written to Excel."},
                            {"name": "☑️ Verified Checkbox", "description": "Mandatory check: 'I have verified the customer PO document & extracted data'. The Accept button stays locked until this is ticked."},
                            {"name": "📝 Load into Form", "description": "Transfers all extracted customer header fields and line items directly into the manual Order Entry form below for further manual edits."},
                            {"name": "🗑️ Delete", "description": "Rejects and dismisses the pending order from the review queue."},
                            {"name": "💾 Accept & Add to Sheet", "description": "Enabled only after checking the verification box. Immediately appends the new order and line items to the active Excel tracking sheet."}
                        ],
                        "note": "The Accept button is intentionally disabled until an employee checks the verification checkbox to prevent incorrect or uninspected data from entering the tracking sheet."
                    },
                    {
                        "step_number": 3,
                        "title": "Review revisions & compare differences (for Updated POs)",
                        "description": "If a customer sends a revised version of a PO that already exists in the system, it is marked as '⚠️ Revision / Updated'. Clicking 🔍 Review Difference displays a side-by-side comparison.",
                        "image": "/guide_assets/po_difference_view.png",
                        "image_caption": "Revision Difference View comparing the Older Version on the left against the Newer Version on the right with green highlights.",
                        "buttons": [
                            {"name": "Older Version (Left)", "description": "Displays the previous version of the PO currently saved in the database or active Excel tracking sheet."},
                            {"name": "Newer Version (Right)", "description": "Displays the latest revision received from the customer, highlighting newly added items or modified quantities in light green."},
                            {"name": "View Mode Toggle", "description": "Allows switching between the Side-by-Side Difference View and the Single Document Verification View."},
                            {"name": "💾 Accept & Add to Sheet", "description": "Confirms the revision and updates the existing PO records in the Excel tracking sheet."}
                        ]
                    },
                    {
                        "step_number": 4,
                        "title": "Fill in the customer details for manual orders",
                        "description": "If creating an order manually from scratch (or after clicking 📝 Load into Form), click Order Entry, then pick the customer. Choosing one fills the Ship To Address and Contact dropdowns with the details already on file for them. Anything you type in Notes here applies to the whole order."
                    },
                    {
                        "step_number": 5,
                        "title": "Add a customer, address or contact that is missing",
                        "description": "Pick + Add New Customer... from any of those three dropdowns, fill in the box and save. It is remembered for next time."
                    },
                    {
                        "step_number": 6,
                        "title": "Give each line its RMS P.O., Vendor P.O. and dates",
                        "description": "The first four columns of the items table belong to that line only. RMS P.O. is required on every line. Vendor P.O., RMS Order Date and RMS Need by Date are optional.",
                        "tip": "Click + Add Item and the new line copies the RMS P.O. and both dates down from the line above. Overtype them on any line that differs."
                    },
                    {
                        "step_number": 7,
                        "title": "Fill in part details, add notes and save",
                        "description": "The rest of the row is the part itself: part number, description, quantity, and optionally manufacturer, vendor and notes. After filling in details, click Save Order, and the new rows appear in Shipping and Receiving straight away.",
                        "note": "If a line is missing its RMS P.O. the save stops and that box is outlined in red. Fill it in and click Save Order again."
                    }
                ]
            },
            {
                "id": "part-5",
                "title": "Part 5 · Quick reference & Troubleshooting",
                "quick_reference": [
                    {"action": "Check incoming customer POs", "instructions": "Go to Order Entry and view the Pending Orders table at the top."},
                    {"action": "Verify a new customer PO document", "instructions": "Click 🔍 Verify & Accept, compare PDF with extracted data, tick the verification checkbox, and click Accept."},
                    {"action": "Review differences on a revised PO", "instructions": "Click 🔍 Review Difference to view older vs newer values highlighted in green."},
                    {"action": "Transfer pending PO into manual form", "instructions": "Open the order modal and click 📝 Load into Form."},
                    {"action": "Reject a pending customer PO", "instructions": "Click 🗑️ Delete on the pending order row or inside the review modal."},
                    {"action": "Find an order fast", "instructions": "Type the customer P.O. into the search box."},
                    {"action": "Change which Excel file is used", "instructions": "Click Pick File in the second bar."},
                    {"action": "Change the sheet", "instructions": "Use the dropdown beside the file name. Normally Main."},
                    {"action": "Switch between a light and dark screen", "instructions": "Click the sun / moon button, top right."},
                    {"action": "Re-open a document you generated", "instructions": "Click it under Generated Documents, or Show in Folder."},
                    {"action": "Edit an order the warehouse cannot", "instructions": "Just open it — the lock does not apply to you."},
                    {"action": "Create an order that is not in the sheet", "instructions": "Use the Order Entry tab."},
                    {"action": "Put two lines on different RMS P.O.s", "instructions": "Type a different RMS P.O. on each line in the items table."},
                    {"action": "Sign out", "instructions": "Click Logout, top right."}
                ],
                "troubleshooting": [
                    {
                        "issue": "'The Excel file is currently open in another program'",
                        "solution": "The workbook is open in Microsoft Excel on this machine. Close it there, then save again."
                    },
                    {
                        "issue": "The record list is empty",
                        "solution": "Check the sheet dropdown in the second bar is set to Main."
                    },
                    {
                        "issue": "The screen jumps back to sign-in",
                        "solution": "Your session expired. Sign in again; anything you already saved is safe."
                    },
                    {
                        "issue": "The Accepted tick will not stay on",
                        "solution": "That item is missing a linked photo or has an empty field. The message tells you which, and empty fields turn red."
                    },
                    {
                        "issue": "'This order is completed'",
                        "solution": "A tracking number is already saved. You can still edit it; warehouse staff cannot."
                    },
                    {
                        "issue": "No scans or photos in the pop-up",
                        "solution": "Nothing has been captured in the phone app recently, or the tool cannot reach it. Click Refresh first."
                    }
                ]
            }
        ]
    },

    "sales": {
        "id": "sales",
        "title": "Sales Administrator Guide",
        "subtitle": "Operational Data Management · Full System Control",
        "owner": "sales",
        "role": "admin",
        "badge": "sales ADMINISTRATOR",
        "icon": "💼",
        "pdf_filename": "RMS ODM Guide - sales (Admin).pdf",
        "overview": {
            "summary": "You have the same full access as raj: shipping, receiving, creating new orders, and editing orders that are locked for warehouse staff. This guide walks through each one in turn.",
            "what_you_can_do": [
                "Shipping — complete an outbound order, attach parcel photos, email the customer, and generate the packing slip, commercial invoice and part labels.",
                "Receiving — book a delivery in, pull barcode scans from the phone scanner, attach scanned paperwork.",
                "Order Entry — create a brand-new order, and add new customers, addresses and contacts. Each requested line carries its own RMS P.O., Vendor P.O. and RMS dates.",
                "Edit orders that are completed and locked for warehouse staff.",
                "Switch which Excel file and which sheet the tool reads."
            ]
        },
        "parts": [
            {
                "id": "part-1",
                "title": "Part 1 · Signing in and finding your way around",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Open the tool and sign in",
                        "description": "Start the tool the way you normally do (the desktop shortcut). It opens in your web browser at the sign-in screen. Type your username ('sales'), type your password, then click Sign In.",
                        "tip": "If the screen ever jumps back to sign-in while you are working, your session has expired. Sign in again — nothing you already saved is lost."
                    },
                    {
                        "step_number": 2,
                        "title": "Check the top bar",
                        "description": "Once you are in, the bar across the top confirms who you are signed in as (sales admin), how many records loaded, and gives you the light/dark switch and the Logout button."
                    },
                    {
                        "step_number": 3,
                        "title": "Pick the file, sheet and section",
                        "description": "The second bar shows which Excel file the tool is reading and which sheet inside it. You have three sections: Shipping, Receiving and Order Entry. Click a tab to switch between them.",
                        "tip": "Pick File opens a file browser if you ever need to point the tool at a different workbook. Leave it on Main unless you are told otherwise."
                    }
                ]
            },
            {
                "id": "part-2",
                "title": "Part 2 · Shipping — sending an order out",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Find the order you need",
                        "description": "The list on the left shows every row from the sheet, newest first. Use Previous and Next at the bottom to move through the pages. Click any row to open it."
                    },
                    {
                        "step_number": 2,
                        "title": "Search instead of scrolling",
                        "description": "Type into the search box to narrow the list. It matches on P.O. number, RMS P.O., part description, customer and date."
                    },
                    {
                        "step_number": 3,
                        "title": "Open the order",
                        "description": "Click the row. The panel on the right fills in with everything the tool knows about that customer P.O. If a P.O. has several lines, all of them open together."
                    },
                    {
                        "step_number": 4,
                        "title": "Enter the boxes, weights and dimensions",
                        "description": "Set No. of boxes first. If it is 1 you get a single row of fields. If it is more than 1, the tool gives you a line per box so each carton gets its own weight and size.",
                        "tip": "Change No. of boxes and the rows below update immediately. Fill every row — these weights and sizes print on the paperwork."
                    },
                    {
                        "step_number": 5,
                        "title": "Choose the carrier and enter the tracking number",
                        "description": "Pick the carrier from the dropdown — FedEx, DHL, UPS, Shippo, or Others if you need to type a name yourself. Then paste in the tracking or pro number.",
                        "note": "Once a tracking number is saved this order counts as completed. Warehouse staff can no longer edit it — only raj and sales can."
                    },
                    {
                        "step_number": 6,
                        "title": "Check the item details",
                        "description": "Each line on the P.O. gets its own card. Confirm the part number, description, quantity, backordered quantity, HS code and invoice amount."
                    },
                    {
                        "step_number": 7,
                        "title": "Attach the parcel photos",
                        "description": "Click Capture a image on the item card. Tick the ones for this shipment, check the destination folder at the top, then click Link images to current shipping."
                    },
                    {
                        "step_number": 8,
                        "title": "Confirm the photo attached",
                        "description": "Once linked, the photo appears in a Linked Images list on the item card. Click the file name to open it.",
                        "tip": "Linked photos are copied there and a link is written into the sheet."
                    },
                    {
                        "step_number": 9,
                        "title": "Check the addresses and notes",
                        "description": "The Sold To and Ship To addresses come from the sheet. Below them you can add a free replacement line and any invoice notes — one note per line."
                    },
                    {
                        "step_number": 10,
                        "title": "Email the customer",
                        "description": "Type an address into Customer Email and press comma or space to turn it into a tag. Add as many as you need, then click Send Email. A copy also goes to rajan@rmsint.net and sales@rmsint.net."
                    },
                    {
                        "step_number": 11,
                        "title": "Tick Accepted on every item",
                        "description": "Before the tool will generate anything, each item must be marked Accepted. The tick only takes if that item has a photo linked and every field filled in."
                    },
                    {
                        "step_number": 12,
                        "title": "Generate the three documents",
                        "description": "Click Generate All 3 Documents. The tool builds the packing slip and the commercial invoice as PDFs, and the part labels as a Word file, all into your Outputs folder."
                    },
                    {
                        "step_number": 13,
                        "title": "Find the files again later",
                        "description": "Everything you have generated is listed under Generated Documents, below the records list. Click a file name to open it, or Show in Folder to open the whole folder."
                    },
                    {
                        "step_number": 14,
                        "title": "Save your changes to the sheet",
                        "description": "Click Save Changes. This writes the dates, boxes, weights, carrier, tracking and item details back into the Excel file."
                    }
                ]
            },
            {
                "id": "part-3",
                "title": "Part 3 · Receiving — booking a delivery in",
                "description": "Use this tab when goods arrive from a vendor.",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Switch to the Receiving tab",
                        "description": "Click Receiving at the top. You get the same layout — a list on the left, a panel on the right."
                    },
                    {
                        "step_number": 2,
                        "title": "Open the delivery and record what arrived",
                        "description": "Click the row, then fill in the received date, pick the Courier from the dropdown, and enter the tracking or pro number."
                    },
                    {
                        "step_number": 3,
                        "title": "Pull a tracking number from the phone scanner",
                        "description": "Rather than typing a long tracking number, click Check scans. Barcodes scanned in the phone app in the last few minutes appear here — click one to drop it into the box."
                    },
                    {
                        "step_number": 4,
                        "title": "Check the items received",
                        "description": "Each line gets a card: line number, part number, description and quantity received. Correct anything that does not match what actually turned up."
                    },
                    {
                        "step_number": 5,
                        "title": "Attach the delivery paperwork",
                        "description": "Click Capture Documents on an item card. Paperwork scanned in the phone app appears as PDFs — tick the ones for this delivery, check the folder, and link them."
                    },
                    {
                        "step_number": 6,
                        "title": "Add notes and save",
                        "description": "Add anything worth recording about the delivery, then click Save to Sheet."
                    }
                ]
            },
            {
                "id": "part-4",
                "title": "Part 4 · Order Entry — creating a new order",
                "description": "This tab is only available to raj and sales. Use it to review automated pending customer POs or to manually enter an order.",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Check the Pending Orders queue (auto-synced from email)",
                        "description": "At the top of the Order Entry tab, the Pending Orders section automatically displays customer purchase orders extracted from incoming emails (GE and Jord). Each row shows Customer, Customer P.O. #, Date Received, Need By Date, number of line items, Status / Revision badge, and available action buttons.",
                        "image": "/guide_assets/pending_orders_table.png",
                        "image_caption": "Pending Orders queue showing customer orders, status badges, and action buttons.",
                        "buttons": [
                            {"name": "🔄 Refresh", "description": "Fetches the latest incoming customer purchase orders from the database without refreshing the whole web page."},
                            {"name": "🔍 Verify & Accept", "description": "Displayed for brand new customer POs ('New RFQ / PO'). Opens the split document verification view to review the original customer PDF against extracted fields before adding to Excel."},
                            {"name": "🔍 Review Difference", "description": "Displayed for revised POs ('⚠️ Revision / Updated'). Opens a side-by-side comparison modal with previous version values on the left and updated values highlighted in green on the right."},
                            {"name": "👁️ View Details", "description": "Displayed for identical existing POs ('⚠️ Existing'). Opens the standard view of the order information and line items."},
                            {"name": "✅ Accept", "description": "Displayed on identical existing POs ('⚠️ Existing') to immediately commit and write the order to the Excel tracking sheet."},
                            {"name": "🗑️ Delete", "description": "Rejects the pending purchase order and removes it permanently from the pending review list."}
                        ],
                        "tip": "Internal RMS documents (e.g. Packing Slips, Commercial Invoices) and zero-item confirmation messages are automatically filtered out during email synchronization."
                    },
                    {
                        "step_number": 2,
                        "title": "Verify customer PO document & extracted records (for New POs)",
                        "description": "When clicking 🔍 Verify & Accept on a new order, a split verification modal opens. Staff can visually verify the customer's attached PDF document on the left against the extracted order details and line items table on the right.",
                        "image": "/guide_assets/po_document_verification.png",
                        "image_caption": "Document Verification View with original PDF preview on the left and extracted Excel fields on the right.",
                        "buttons": [
                            {"name": "Document Preview (Left)", "description": "Interactive embedded PDF viewer showing the customer's purchase order with thumbnail navigation panel collapsed for full width reading."},
                            {"name": "Open Full PDF ↗", "description": "Opens the complete PDF in a new browser tab for full-screen inspection, printing, or local download."},
                            {"name": "Extracted Details (Right)", "description": "Lists customer info, order dates, contact email, delivery address, notes, and the line items table that will be written to Excel."},
                            {"name": "☑️ Verified Checkbox", "description": "Mandatory check: 'I have verified the customer PO document & extracted data'. The Accept button stays locked until this is ticked."},
                            {"name": "📝 Load into Form", "description": "Transfers all extracted customer header fields and line items directly into the manual Order Entry form below for further manual edits."},
                            {"name": "🗑️ Delete", "description": "Rejects and dismisses the pending order from the review queue."},
                            {"name": "💾 Accept & Add to Sheet", "description": "Enabled only after checking the verification box. Immediately appends the new order and line items to the active Excel tracking sheet."}
                        ],
                        "note": "The Accept button is intentionally disabled until an employee checks the verification checkbox to prevent incorrect or uninspected data from entering the tracking sheet."
                    },
                    {
                        "step_number": 3,
                        "title": "Review revisions & compare differences (for Updated POs)",
                        "description": "If a customer sends a revised version of a PO that already exists in the system, it is marked as '⚠️ Revision / Updated'. Clicking 🔍 Review Difference displays a side-by-side comparison.",
                        "image": "/guide_assets/po_difference_view.png",
                        "image_caption": "Revision Difference View comparing the Older Version on the left against the Newer Version on the right with green highlights.",
                        "buttons": [
                            {"name": "Older Version (Left)", "description": "Displays the previous version of the PO currently saved in the database or active Excel tracking sheet."},
                            {"name": "Newer Version (Right)", "description": "Displays the latest revision received from the customer, highlighting newly added items or modified quantities in light green."},
                            {"name": "View Mode Toggle", "description": "Allows switching between the Side-by-Side Difference View and the Single Document Verification View."},
                            {"name": "💾 Accept & Add to Sheet", "description": "Confirms the revision and updates the existing PO records in the Excel tracking sheet."}
                        ]
                    },
                    {
                        "step_number": 4,
                        "title": "Fill in customer details for manual orders",
                        "description": "If creating an order manually from scratch (or after clicking 📝 Load into Form), click Order Entry, then pick the customer. Choosing one fills the Ship To Address and Contact dropdowns with the details already on file for them."
                    },
                    {
                        "step_number": 5,
                        "title": "Add a customer, address or contact that is missing",
                        "description": "Pick + Add New Customer... from any of those three dropdowns, fill in the box and save. It is remembered for next time."
                    },
                    {
                        "step_number": 6,
                        "title": "Give each line its RMS P.O., Vendor P.O. and dates",
                        "description": "RMS P.O. is required on every line. Vendor P.O., RMS Order Date and RMS Need by Date are optional.",
                        "tip": "Click + Add Item and the new line copies the RMS P.O. and both dates down from the line above."
                    },
                    {
                        "step_number": 7,
                        "title": "Fill in part details, add notes and save",
                        "description": "Fill in part number, description, quantity, and optionally manufacturer, vendor and notes. Then click Save Order, and the new rows appear in Shipping and Receiving straight away."
                    }
                ]
            },
            {
                "id": "part-5",
                "title": "Part 5 · Quick reference & Troubleshooting",
                "quick_reference": [
                    {"action": "Check incoming customer POs", "instructions": "Go to Order Entry and view the Pending Orders table at the top."},
                    {"action": "Verify a new customer PO document", "instructions": "Click 🔍 Verify & Accept, compare PDF with extracted data, tick the verification checkbox, and click Accept."},
                    {"action": "Review differences on a revised PO", "instructions": "Click 🔍 Review Difference to view older vs newer values highlighted in green."},
                    {"action": "Transfer pending PO into manual form", "instructions": "Open the order modal and click 📝 Load into Form."},
                    {"action": "Reject a pending customer PO", "instructions": "Click 🗑️ Delete on the pending order row or inside the review modal."},
                    {"action": "Find an order fast", "instructions": "Type the customer P.O. into the search box."},
                    {"action": "Change which Excel file is used", "instructions": "Click Pick File in the second bar."},
                    {"action": "Change the sheet", "instructions": "Use the dropdown beside the file name. Normally Main."},
                    {"action": "Switch between a light and dark screen", "instructions": "Click the sun / moon button, top right."},
                    {"action": "Re-open a document you generated", "instructions": "Click it under Generated Documents, or Show in Folder."},
                    {"action": "Edit an order the warehouse cannot", "instructions": "Just open it — the lock does not apply to you."},
                    {"action": "Create an order that is not in the sheet", "instructions": "Use the Order Entry tab."},
                    {"action": "Put two lines on different RMS P.O.s", "instructions": "Type a different RMS P.O. on each line in the items table."},
                    {"action": "Sign out", "instructions": "Click Logout, top right."}
                ],
                "troubleshooting": [
                    {
                        "issue": "'The Excel file is currently open in another program'",
                        "solution": "The workbook is open in Microsoft Excel on this machine. Close it there, then save again."
                    },
                    {
                        "issue": "The record list is empty",
                        "solution": "Check the sheet dropdown in the second bar is set to Main."
                    },
                    {
                        "issue": "The screen jumps back to sign-in",
                        "solution": "Your session expired. Sign in again; anything you already saved is safe."
                    },
                    {
                        "issue": "The Accepted tick will not stay on",
                        "solution": "That item is missing a linked photo or has an empty field. The message tells you which, and empty fields turn red."
                    },
                    {
                        "issue": "'This order is completed'",
                        "solution": "A tracking number is already saved. You can still edit it; warehouse staff cannot."
                    },
                    {
                        "issue": "No scans or photos in the pop-up",
                        "solution": "Nothing has been captured in the phone app recently, or the tool cannot reach it. Click Refresh first."
                    }
                ]
            }
        ]
    },

    "rms-scanner": {
        "id": "rms-scanner",
        "title": "RMS Phone Scanner Guide",
        "subtitle": "Mobile Barcode, QR Code & Document Capture Workflow",
        "owner": "all",
        "role": "shared",
        "badge": "rms-scanner MOBILE TOOL",
        "icon": "📱",
        "tool_url": "https://rms-scanner.vercel.app",
        "credentials": {
            "username": "rms",
            "password": "Rms12361"
        },
        "overview": {
            "summary": "RMS Scanner is the companion mobile web app used on smartphones and warehouse tablets for barcode scanning, QR code capturing, and parcel photography with live sync directly into the PC desktop tool.",
            "what_you_can_do": [
                "Scan barcodes and QR codes with your phone camera directly into the desktop tracking input.",
                "Capture high-resolution parcel photos and link them to outbound shipping records.",
                "Scan receiving documents and delivery paperwork as multi-page PDFs.",
                "Sync instantly without any manual cable connection or retyping long tracking numbers."
            ]
        },
        "parts": [
            {
                "id": "scanner-workflow",
                "title": "Mobile Scanner Workflow (Receiving & Parcel Photos)",
                "steps": [
                    {
                        "step_number": 1,
                        "title": "Start the PC tool",
                        "description": "Double-click on 'Start Tool' (or start.command) on the desktop to launch the RMS ODM desktop application in your web browser."
                    },
                    {
                        "step_number": 2,
                        "title": "Go to Receiving or Shipping section",
                        "description": "In the desktop application, navigate to Receiving (or Shipping) and click on the record you want to process."
                    },
                    {
                        "step_number": 3,
                        "title": "Open the scanner tool on your phone",
                        "description": "Open your mobile browser (Safari, Chrome, etc.) and navigate to the web scanner: https://rms-scanner.vercel.app",
                        "action_link": "https://rms-scanner.vercel.app"
                    },
                    {
                        "step_number": 4,
                        "title": "Login to the scanner tool",
                        "description": "Log in with the mobile scanner credentials: Username: rms | Password: Rms12361",
                        "credentials_highlight": True
                    },
                    {
                        "step_number": 5,
                        "title": "Access camera scanner",
                        "description": "Once logged in, the live camera scanner interface appears with the scanning reticle and tracking ID input field."
                    },
                    {
                        "step_number": 6,
                        "title": "Scan barcode / QR code and submit",
                        "description": "Point the phone camera at the package barcode or QR code. Once recognized, click 'Capture & Submit' to send the scan to the cloud database."
                    },
                    {
                        "step_number": 7,
                        "title": "Click 'Check for Scans' on PC",
                        "description": "Return to your computer screen in RMS ODM. Beside the Tracking# / Pro Number field, click the '🔍 Check for scans' button."
                    },
                    {
                        "step_number": 8,
                        "title": "Select the latest scan from the dropdown",
                        "description": "A dropdown will appear displaying recent scans captured from the phone within the last few minutes with timestamps."
                    },
                    {
                        "step_number": 9,
                        "title": "Auto-populate tracking number",
                        "description": "Click the scan value in the dropdown list — it is automatically filled into the Tracking# / Pro Number field without any manual typing."
                    },
                    {
                        "step_number": 10,
                        "title": "Save to Sheet",
                        "description": "Review the details and click 'Save Changes' (or 'Save to Sheet') at the bottom of the panel. The tracking number and records are persisted into the Excel database."
                    }
                ]
            },
            {
                "id": "scanner-tips",
                "title": "Scanner Tips & Troubleshooting",
                "quick_reference": [
                    {"action": "Open Scanner on phone", "instructions": "Visit https://rms-scanner.vercel.app in Safari or Chrome."},
                    {"action": "Mobile login credentials", "instructions": "Username: rms, Password: Rms12361."},
                    {"action": "Import barcode to PC", "instructions": "Click 'Check for scans' next to Tracking input on PC."},
                    {"action": "Attach parcel photos", "instructions": "Click 'Capture a image' on item card → select photos → 'Link images'."},
                    {"action": "Attach inbound delivery paperwork", "instructions": "Click 'Capture Documents' on item card → select PDFs → 'Link Documents'."}
                ],
                "troubleshooting": [
                    {
                        "issue": "Barcode scan does not appear in 'Check for Scans' list",
                        "solution": "Ensure 'Capture & Submit' was tapped on the phone. Then click 'Check for scans' again or wait a few seconds for cloud synchronization."
                    },
                    {
                        "issue": "Camera permission prompt",
                        "solution": "Allow browser permission to access the device camera when prompted on your smartphone."
                    },
                    {
                        "issue": "Scanned tracking number is blurry or truncated",
                        "solution": "Hold camera 6-8 inches away with good lighting, or type the code manually in the scanner app input before submitting."
                    }
                ]
            }
        ]
    }
}

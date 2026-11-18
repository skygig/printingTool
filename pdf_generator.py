import os
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, Image, KeepTogether
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfgen import canvas

class NumberedCanvas(canvas.Canvas):
    """
    Custom canvas to handle basic drawing or headers if needed,
    but primarily keeps standard page creation clean.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_page_number(num_pages)
            canvas.Canvas.showPage(self)
        canvas.Canvas.save(self)

    def draw_page_number(self, page_count):
        # We can draw page numbers at the bottom center
        self.saveState()
        self.setFont("Helvetica", 9)
        self.setFillColor(colors.HexColor("#666666"))
        page_text = f"Page {self._pageNumber} of {page_count}"
        self.drawCentredString(letter[0] / 2.0, 30, page_text)
        self.restoreState()


def get_image_path(filename):
    """Locates the logo image if available, else returns None"""
    base_dir = os.path.dirname(os.path.abspath(__file__))
    paths = [
        os.path.join(base_dir, "Extracted_Images", filename),
        os.path.join(base_dir, filename),
        # Fallback to current directory
        filename
    ]
    for p in paths:
        if os.path.exists(p):
            return p
    return None


def clean_date(date_val):
    if not date_val:
        return ""
    date_str = str(date_val).strip()
    date_str = re.sub(r'(?:T|\s)\d{2}:\d{2}:\d{2}.*$', '', date_str)
    return date_str


def para_text(value):
    """Coerce a value to text that is safe inside a reportlab Paragraph.

    Paragraph parses its input as mini-XML: an unescaped '<' or '&' either
    swallows the surrounding text (e.g. a description like 'SEAL <TYPE-A>')
    or aborts parsing. Non-string values (JSON numbers) would raise instead.
    """
    from xml.sax.saxutils import escape as _xml_escape
    if value is None:
        return ""
    return _xml_escape(str(value))


def append_order_notes(story, data, style):
    notes = data.get('notes') or []
    if isinstance(notes, str):
        notes = notes.splitlines()
    replacement = data.get('free_replacement_note')
    if replacement:
        story.extend([Spacer(1, 8), Paragraph(para_text(replacement), style)])
    for note in notes:
        if str(note).strip():
            story.append(Paragraph(para_text(note), style))


def generate_printing_slip(output_path, data):
    """
    Generates a Printing/Packing Slip PDF that matches the exact visual grid format
    and structure of the example document (PS 42300276510.pdf).
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    
    # 0.5 inch margins = 36 points
    doc = SimpleDocTemplate(
        output_path,
        pagesize=letter,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36
    )
    
    styles = getSampleStyleSheet()
    
    date_val = clean_date(data.get('date', ''))
    order_date_val = clean_date(data.get('order_date', ''))
    
    # Custom styles
    title_style = ParagraphStyle(
        'PSTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=24,
        leading=28,
        textColor=colors.HexColor("#000000"),
        alignment=2 # Right-aligned
    )
    
    exporter_body_style = ParagraphStyle(
        'PSExporterBody',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=11,
        leading=14,
        textColor=colors.HexColor("#000000")
    )
    
    address_title_style = ParagraphStyle(
        'PSAddressTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=10,
        leading=12,
        textColor=colors.HexColor("#000000")
    )
    
    address_body_style = ParagraphStyle(
        'PSAddressBody',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#000000")
    )
    
    meta_header_style = ParagraphStyle(
        'PSMetaHeader',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=9,
        leading=11,
        alignment=1 # Centered
    )
    
    meta_value_style = ParagraphStyle(
        'PSMetaValue',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=9,
        leading=11,
        alignment=1 # Centered
    )
    
    table_header_style = ParagraphStyle(
        'PSTableHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=10,
        textColor=colors.HexColor("#000000"),
        alignment=1 # Centered
    )
    
    table_cell_style = ParagraphStyle(
        'PSTableCell',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=9,
        leading=11,
        textColor=colors.HexColor("#000000")
    )
    
    table_cell_center_style = ParagraphStyle(
        'PSTableCellCenter',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=9,
        leading=11,
        textColor=colors.HexColor("#000000"),
        alignment=1 # Centered
    )

    story = []
    
    # --- HEADER SECTION (Logo on left, Exporter address underneath, Packing Slip Title & Date on right) ---
    logo_path = get_image_path("PS42300276510_p1_img1_Image1.png")
    
    logo_flowable = None
    if logo_path:
        logo_flowable = Image(logo_path, width=158, height=49)
    else:
        logo_flowable = Paragraph("<b>RMS International, Inc.</b>", styles['Heading3'])
        
    exporter_text = f"""
    Plainfield, IL 60585<br/>
    Tax ID {para_text(data.get('tax_id') or '36-4426459')}<br/>
    """
    left_header = [
        logo_flowable,
        Spacer(1, 8),
        Paragraph(exporter_text, exporter_body_style)
    ]
    
    # Date sub-table
    date_data = [
        [Paragraph("Date", meta_header_style), Paragraph(para_text(date_val), meta_value_style)]
    ]
    date_table = Table(date_data, colWidths=[60, 90])
    date_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#000000")),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    
    right_header = [
        Paragraph("Packing Slip", title_style),
        Spacer(1, 10),
        # Wrap to align right (120 points spacer + 150 points table = 270 points column width)
        Table([["", date_table]], colWidths=[120, 150])
    ]
    
    # Setup outer table to align left and right headers
    top_table = Table([[left_header, right_header]], colWidths=[270, 270])
    top_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(top_table)
    story.append(Spacer(1, 15))
    
    # --- SOLD TO / SHIP TO SECTION (Boxed layout) ---
    ship_to_html = para_text(data.get('ship_to_address', '')).replace('\n', '<br/>')
    sold_to_html = para_text(data.get('sold_to_address', '')).replace('\n', '<br/>')
    
    # Ship To Box
    ship_to_box_data = [
        [Paragraph("Ship To", address_title_style)],
        [Paragraph(ship_to_html, address_body_style)]
    ]
    ship_to_box = Table(ship_to_box_data, colWidths=[260])
    ship_to_box.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#000000")),
        ('LINEBELOW', (0, 0), (0, 0), 0.5, colors.HexColor("#000000")),
        ('TOPPADDING', (0, 0), (-1, 0), 4),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 1), (-1, 1), 6),
        ('BOTTOMPADDING', (0, 1), (-1, 1), 6),
    ]))
    
    # Sold To Box
    sold_to_box_data = [
        [Paragraph("Sold To", address_title_style)],
        [Paragraph(sold_to_html, address_body_style)]
    ]
    sold_to_box = Table(sold_to_box_data, colWidths=[260])
    sold_to_box.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#000000")),
        ('LINEBELOW', (0, 0), (0, 0), 0.5, colors.HexColor("#000000")),
        ('TOPPADDING', (0, 0), (-1, 0), 4),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 1), (-1, 1), 6),
        ('BOTTOMPADDING', (0, 1), (-1, 1), 6),
    ]))
    
    # Combine side-by-side
    address_table = Table([[ship_to_box, "", sold_to_box]], colWidths=[260, 20, 260])
    address_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(address_table)
    story.append(Spacer(1, 15))
    
    # --- THREE METADATA TABLES (Order Date, S.O. No, P.O. No) ---
    # 1. Order Date Table
    order_date_data = [
        [Paragraph("Order Date", meta_header_style), Paragraph(para_text(order_date_val), meta_value_style)]
    ]
    order_date_table = Table(order_date_data, colWidths=[65, 65])
    order_date_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#000000")),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    
    # 2. S.O. No Table
    so_data = [
        [Paragraph("S.O. No.", meta_header_style), Paragraph(para_text(data.get('customer_po', '')), meta_value_style)]
    ]
    so_table = Table(so_data, colWidths=[60, 70])
    so_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#000000")),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    
    # 3. P.O. No Table
    po_data = [
        [Paragraph("P.O. No.", meta_header_style), Paragraph(para_text(data.get('customer_po', '')), meta_value_style)]
    ]
    po_table = Table(po_data, colWidths=[60, 70])
    po_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#000000")),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    
    # Combine side-by-side with spacer columns
    metadata_outer_table = Table(
        [[order_date_table, "", so_table, "", po_table]], 
        colWidths=[130, 75, 130, 75, 130]
    )
    metadata_outer_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(metadata_outer_table)
    story.append(Spacer(1, 20))
    
    # --- MAIN ITEMS TABLE ---
    # Column Headers: Line, Item, Description, Qty Ordered, Backordered, Ref
    table_headers = [
        Paragraph("Line", table_header_style),
        Paragraph("Item", table_header_style),
        Paragraph("Description", table_header_style),
        Paragraph("Qty Ordered", table_header_style),
        Paragraph("Backordered", table_header_style),
        Paragraph("Ref", table_header_style)
    ]
    
    # Values
    items = data.get('items', [])
    if not items:
        items = [{
            'line_num': data.get('line_num', '1'),
            'part_num': data.get('part_num', ''),
            'description': data.get('description', ''),
            'qty': data.get('qty', '0'),
            'backordered': data.get('backordered', '0')
        }]
        
    items_table_data = [table_headers]
    for item in items:
        line_no = item.get('line_num', '1')
        part_no = item.get('part_num') or item.get('part_no') or item.get('item_code') or ''
        desc = item.get('part_desc') or item.get('description') or item.get('desc') or ''
        qty = item.get('qty', '0')
        backordered = item.get('backordered', '0')
        ref_num = data.get('ref_num', '')
        if item.get('rms_po') and data.get('customer_po'):
            ref_num = f"{str(data['customer_po'])[-5:]}-{item['rms_po']}"
        
        item_row = [
            Paragraph(para_text(line_no), table_cell_center_style),
            Paragraph(para_text(part_no), table_cell_style),
            Paragraph(para_text(desc), table_cell_style),
            Paragraph(para_text(qty), table_cell_center_style),
            Paragraph(para_text(backordered), table_cell_center_style),
            Paragraph(para_text(ref_num), table_cell_center_style)
        ]
        items_table_data.append(item_row)
        
    # Spacing row to push grid borders down
    spacing_row = ["", "", "", "", "", ""]
    items_table_data.append(spacing_row)
    
    # Total printable width is 540 points
    # Col widths: Line(35), Item(85), Description(210), Qty(65), Backorder(65), Ref(80) = 540
    # Heights: Header(auto), Data(auto), Spacing(400)
    spacing_height = max(50, 300 - (len(items) - 1) * 20)
    row_heights = [None] + [None]*len(items) + [spacing_height]
    
    items_table = Table(
        items_table_data, 
        colWidths=[35, 80, 195, 70, 80, 80],
        rowHeights=row_heights,
        repeatRows=1
    )
    
    items_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#000000")), # Main solid grid borders
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#EAEAEA")), # Light gray background for headers
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]))
    
    story.append(items_table)
    append_order_notes(story, data, table_cell_style)
    
    # Build PDF
    doc.build(story, canvasmaker=NumberedCanvas)
    return output_path


def generate_commercial_invoice(output_path, data):
    """
    Generates a Commercial Invoice PDF that matches the exact visual grid format
    and structure of the example document (CI 114784-2.pdf).
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    
    # 0.5 inch margins = 36 points
    doc = SimpleDocTemplate(
        output_path,
        pagesize=letter,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36
    )
    
    styles = getSampleStyleSheet()
    
    date_val = clean_date(data.get('date', ''))
    
    # Custom styles
    title_style = ParagraphStyle(
        'CITitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=24,
        leading=28,
        textColor=colors.HexColor("#000000"),
        alignment=2 # Right-aligned
    )
    
    exporter_body_style = ParagraphStyle(
        'CIExporterBody',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=11,
        leading=14,
        textColor=colors.HexColor("#000000")
    )
    
    address_title_style = ParagraphStyle(
        'CIAddressTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=11,
        textColor=colors.HexColor("#000000")
    )
    
    address_body_style = ParagraphStyle(
        'CIAddressBody',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=9,
        leading=11,
        textColor=colors.HexColor("#000000")
    )
    
    meta_header_style = ParagraphStyle(
        'CIMetaHeader',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=9,
        leading=11,
        alignment=1 # Centered
    )
    
    meta_value_style = ParagraphStyle(
        'CIMetaValue',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=9,
        leading=11,
        alignment=1 # Centered
    )
    
    table_header_style = ParagraphStyle(
        'CITableHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=10,
        textColor=colors.HexColor("#000000"),
        alignment=1 # Centered
    )
    
    table_cell_style = ParagraphStyle(
        'CITableCell',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=9,
        leading=11,
        textColor=colors.HexColor("#000000")
    )
    
    table_cell_center_style = ParagraphStyle(
        'CITableCellCenter',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=9,
        leading=11,
        textColor=colors.HexColor("#000000"),
        alignment=1 # Centered
    )
    
    table_cell_right_style = ParagraphStyle(
        'CITableCellRight',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=9,
        leading=11,
        textColor=colors.HexColor("#000000"),
        alignment=2 # Right-aligned
    )
    
    decl_style = ParagraphStyle(
        'CIDeclaration',
        parent=styles['Normal'],
        fontName='Times-Roman',
        fontSize=8,
        leading=9,
        textColor=colors.HexColor("#000000")
    )
    
    total_label_style = ParagraphStyle(
        'CITotalLabel',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=15,
        leading=18,
        textColor=colors.HexColor("#000000"),
        alignment=1 # Centered
    )
    
    total_val_style = ParagraphStyle(
        'CITotalValue',
        parent=styles['Normal'],
        fontName='Times-Bold',
        fontSize=13,
        leading=16,
        textColor=colors.HexColor("#000000"),
        alignment=1 # Centered
    )

    story = []
    
    # --- HEADER SECTION (Logo on left, Exporter address underneath, Invoice Title on right) ---
    logo_path = get_image_path("CI114784-2_p1_img1_Im5.png")
    
    logo_flowable = None
    if logo_path:
        logo_flowable = Image(logo_path, width=158, height=49)
    else:
        logo_flowable = Paragraph("<b>RMS International, Inc.</b>", styles['Heading3'])
        
    exporter_text = f"""
    Plainfield, IL 60585<br/>
    Tel: {data.get('exporter_tel', '+1 708 638 1777')}<br/>
    Tax ID {para_text(data.get('tax_id') or '36-4426459')}<br/>
    """
    left_header = [
        logo_flowable,
        Spacer(1, 8),
        Paragraph(exporter_text, exporter_body_style)
    ]
    
    top_table = Table([[left_header, Paragraph("Commercial Invoice", title_style)]], colWidths=[270, 270])
    top_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(top_table)
    story.append(Spacer(1, 10))
    
    # --- SOLD TO / SHIP TO SECTION ---
    sold_to_html = para_text(data.get('sold_to_address', '')).replace('\n', '<br/>')
    ship_to_html = para_text(data.get('ship_to_address', '')).replace('\n', '<br/>')
    
    address_data = [
        [Paragraph("Sold To", address_title_style), Paragraph("Ship To", address_title_style)],
        [Paragraph(sold_to_html, address_body_style), Paragraph(ship_to_html, address_body_style)]
    ]
    
    address_table = Table(address_data, colWidths=[260, 280])
    address_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LINEBELOW', (0, 0), (0, 0), 1, colors.HexColor("#000000")), # Solid black line under Sold To
        ('LINEBELOW', (1, 0), (1, 0), 1, colors.HexColor("#000000")), # Solid black line under Ship To
        ('BOTTOMPADDING', (0, 0), (-1, 0), 2),
        ('TOPPADDING', (0, 1), (-1, 1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 10),
    ]))
    story.append(address_table)
    story.append(Spacer(1, 20))
    
    # --- METADATA TABLE (Size, Weight, PO, Date) ALIGNED TO THE RIGHT ---
    meta_data = [
        [Paragraph("Size in Inches", meta_header_style), Paragraph("Weight in Lbs.", meta_header_style), Paragraph("P.O. No.", meta_header_style), Paragraph("Date", meta_header_style)],
        [Paragraph(para_text(data.get('size', '')), meta_value_style), Paragraph(para_text(data.get('weight', '')), meta_value_style), Paragraph(para_text(data.get('customer_po', '')), meta_value_style), Paragraph(para_text(date_val), meta_value_style)]
    ]
    meta_table = Table(meta_data, colWidths=[80, 80, 85, 80])
    meta_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#000000")),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    
    # Wrap in outer table to align to right
    meta_outer_table = Table([["", meta_table]], colWidths=[215, 325])
    meta_outer_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'BOTTOM'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(meta_outer_table)
    
    # --- MAIN TABLE: ITEMS GRID + INTEGRATED FOOTER ---
    # Column Headers
    table_headers = [
        Paragraph("Item", table_header_style),
        Paragraph("Description", table_header_style),
        Paragraph("HS Code", table_header_style),
        Paragraph("Qty Ordered", table_header_style),
        Paragraph("Qty Backordered", table_header_style),
        Paragraph("Amount", table_header_style)
    ]
    
    # Values
    items = data.get('items', [])
    if not items:
        items = [{
            'part_num': data.get('part_num', ''),
            'part_desc': data.get('part_desc', ''),
            'hs_code': data.get('hs_code', ''),
            'qty': data.get('qty', '0'),
            'backordered': data.get('backordered', '0'),
            'amount': data.get('amount', '0.00')
        }]
        
    main_table_data = [table_headers]
    total_amount_val = Decimal('0.00')
    
    def safe_float(val):
        if val is None or str(val).strip() == '':
            return Decimal('0.00')
        val_clean = str(val).replace('US$', '').replace('$', '').replace(',', '').strip()
        try:
            amount = Decimal(val_clean)
            if not amount.is_finite():
                raise ValueError('Invoice amounts must be finite numbers.')
            return amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        except InvalidOperation as exc:
            raise ValueError(f'Invalid invoice amount: {val}') from exc
            
    for idx, item in enumerate(items):
        part_no = item.get('part_num') or item.get('part_no') or item.get('item_code') or ''
        part_desc = item.get('part_desc') or item.get('description') or item.get('desc') or ''
        hs_code = item.get('hs_code', '')
        qty_ordered = item.get('qty', '0')
        qty_backordered = item.get('backordered', '0')
        amount_str = item.get('amount', '0.00')
        amount_str = '' if amount_str is None else str(amount_str)
        
        # Add to total
        amount_value = safe_float(amount_str)
        total_amount_val += amount_value
        amount_str = f'{amount_value:,.2f}'
        
        if not amount_str.startswith('$') and not amount_str.startswith('US$'):
            try:
                amount_val = float(amount_str)
                amount_str = f"{amount_val:,.2f}"
            except ValueError:
                pass
                
        # Description cell holds the part description only.
        desc_flowables = [Paragraph(para_text(part_desc), table_cell_style)]

        item_row = [
            Paragraph(para_text(part_no), table_cell_style),
            desc_flowables,
            Paragraph(para_text(hs_code), table_cell_center_style),
            Paragraph(para_text(qty_ordered), table_cell_center_style),
            Paragraph(para_text(qty_backordered), table_cell_center_style),
            Paragraph(para_text(amount_str), table_cell_right_style)
        ]
        main_table_data.append(item_row)
    
    # Spacing row (to push vertical grid lines down)
    spacing_row = ["", "", "", "", "", ""]
    main_table_data.append(spacing_row)
    
    # Construct bottom-left merged cell contents (Declaration + Signature block)
    decl_text = "These commodities were exported from the United States of America in accordance with the Export Administration Regulations. Diversion contrary to U.S. law is prohibited."
    sig_data = [
        ["_______________________________________", "________________"],
        ["Rajan Madassery", "Date"],
        ["President, RMS International, Inc.", ""]
    ]
    sig_table = Table(sig_data, colWidths=[205, 105])
    sig_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
        ('TOPPADDING', (0, 0), (-1, -1), 1),
        ('FONTNAME', (0, 0), (-1, -1), 'Times-Roman'),
        ('FONTSIZE', (0, 0), (-1, -1), 9),
    ]))
    
    bottom_left_flowables = [
        Paragraph(decl_text, decl_style),
        Spacer(1, 10),
        sig_table
    ]
    
    # Total Amount right cells
    total_amount_text = f"US$&nbsp;&nbsp;&nbsp;&nbsp;{total_amount_val:,.2f}"
    
    footer_row_top = [
        bottom_left_flowables, "", "",
        Paragraph("Total Amount of Invoice", total_label_style), "", ""
    ]
    
    footer_row_bottom = [
        "", "", "",
        Paragraph(total_amount_text, total_val_style), "", ""
    ]
    
    main_table_data.append(footer_row_top)
    main_table_data.append(footer_row_bottom)
    
    # Widths: Item(85), Description(205), HS Code(60), Qty Ord(60), Qty Back(80), Amount(50) = 540
    # Heights: header(auto), data_rows(auto), spacing(220), footer_top(auto), footer_bottom(auto)
    spacing_height = max(50, 220 - (len(items) - 1) * 20)
    row_heights = [None] + [None]*len(items) + [spacing_height, None, None]
    
    main_table = Table(
        main_table_data, 
        colWidths=[80, 175, 60, 70, 100, 55],
        rowHeights=row_heights,
        repeatRows=1
    )
    
    N = len(items)
    main_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#000000")), # Main solid grid borders
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#EAEAEA")), # Light gray background for headers
        
        # Merge bottom-left block (declaration & signature) across columns 0-2 and rows N+2 to N+3
        ('SPAN', (0, N + 2), (2, N + 3)),
        
        # Merge bottom-right top block (Total label) across columns 3-5 in row N+2
        ('SPAN', (3, N + 2), (5, N + 2)),
        ('VALIGN', (3, N + 2), (5, N + 2), 'MIDDLE'),
        
        # Merge bottom-right bottom block (Total value) across columns 3-5 in row N+3
        ('SPAN', (3, N + 3), (5, N + 3)),
        ('VALIGN', (3, N + 3), (5, N + 3), 'MIDDLE'),
        
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]))
    
    story.append(main_table)
    append_order_notes(story, data, table_cell_style)
    doc.build(story, canvasmaker=NumberedCanvas)
    
    return output_path


def generate_warehouse_receiving_pdf(output_path, data):
    """
    Generates a Warehouse Receiving & Item Checklist PDF (WITHOUT prices).
    Includes:
    - Order Details (Customer, PO, Dates, Contact, Ship To, Notes)
    - Tabular Line Items with columns:
      1. Line No.
      2. Part No.
      3. Description
      4. QTY
      5. Need By
      6. Notes
      7. Receiving Notes
    - Warehouse Inspection & Sign-off footer
    """
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    # 0.5 inch margins = 36 points
    doc = SimpleDocTemplate(
        output_path,
        pagesize=letter,
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36
    )
    
    styles = getSampleStyleSheet()
    
    title_style = ParagraphStyle(
        'WRTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=18,
        leading=22,
        textColor=colors.HexColor("#0f172a"),
        alignment=2
    )
    
    subtitle_style = ParagraphStyle(
        'WRSubtitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9.5,
        leading=12,
        textColor=colors.HexColor("#2563eb"),
        alignment=2
    )

    doc_meta_style = ParagraphStyle(
        'WRDocMeta',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#64748b"),
        alignment=2
    )

    company_title_style = ParagraphStyle(
        'WRCompanyTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=13,
        leading=16,
        textColor=colors.HexColor("#0f172a")
    )
    
    company_sub_style = ParagraphStyle(
        'WRCompanySub',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor("#475569")
    )

    section_heading_style = ParagraphStyle(
        'WRSectionHeading',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=11,
        textColor=colors.HexColor("#1e293b")
    )

    meta_label_style = ParagraphStyle(
        'WRMetaLabel',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=7.5,
        leading=9.5,
        textColor=colors.HexColor("#64748b")
    )

    meta_value_style = ParagraphStyle(
        'WRMetaValue',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#0f172a")
    )

    meta_value_bold_style = ParagraphStyle(
        'WRMetaValueBold',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=11.5,
        textColor=colors.HexColor("#0f172a")
    )

    table_header_style = ParagraphStyle(
        'WRTableHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#ffffff"),
        alignment=1
    )

    table_header_left_style = ParagraphStyle(
        'WRTableHeaderLeft',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#ffffff"),
        alignment=0
    )

    cell_center_style = ParagraphStyle(
        'WRCellCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        leading=10.5,
        alignment=1
    )

    cell_center_bold = ParagraphStyle(
        'WRCellCenterBold',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11,
        alignment=1
    )

    cell_left_style = ParagraphStyle(
        'WRCellLeft',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor("#0f172a")
    )

    cell_left_bold = ParagraphStyle(
        'WRCellLeftBold',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#0f172a")
    )

    receiving_cell_style = ParagraphStyle(
        'WRRecvCell',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7,
        leading=9,
        textColor=colors.HexColor("#475569")
    )

    sign_line_style = ParagraphStyle(
        'WRSignLine',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.5,
        leading=10.5,
        textColor=colors.HexColor("#334155")
    )

    story = []

    # 1. HEADER SECTION (Logo/Brand on Left, Title on Right)
    logo_path = get_image_path("PS42300276510_p1_img1_Image1.png")
    if logo_path:
        logo_flowable = Image(logo_path, width=135, height=42)
    else:
        logo_flowable = Paragraph("<b>RMS International, Inc.</b>", company_title_style)

    company_info = Paragraph(
        "<b>RMS INTERNATIONAL, INC.</b><br/>"
        "12001 Rhea Drive, Plainfield, IL 60585<br/>"
        "Warehouse Logistics & Receiving Department",
        company_sub_style
    )

    from datetime import datetime
    now_str = datetime.now().strftime("%m/%d/%Y at %I:%M %p")

    title_block = [
        Paragraph("ORDERS TO RECEIVE", title_style),
        Paragraph("WAREHOUSE RECEIVING & ITEM CHECKLIST", subtitle_style),
        Paragraph(f"Generated: {now_str} | Confidential (Pricing Excluded)", doc_meta_style)
    ]

    header_table = Table(
        [
            [[logo_flowable, Spacer(1, 3), company_info], title_block]
        ],
        colWidths=[270, 270]
    )
    header_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(header_table)
    story.append(Spacer(1, 8))

    # Decorative blue separator bar
    divider = Table([['']], colWidths=[540], rowHeights=[2.5])
    divider.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor("#2563eb")),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(divider)
    story.append(Spacer(1, 8))

    # 2. ORDER DETAILS SECTION (Metadata Card)
    cust_name = str(data.get('customer') or 'Unknown Customer').strip()
    cust_po = str(data.get('customer_po') or data.get('po_number') or '-').strip()
    rms_po = str(data.get('rms_po') or data.get('ref_num') or '-').strip()
    recv_date = clean_date(data.get('received_date') or data.get('order_date') or data.get('date') or datetime.now().strftime("%m/%d/%Y"))
    need_by = clean_date(data.get('need_by_date') or data.get('rms_need_by_date') or data.get('promise_date') or '-')
    contact = str(data.get('contact') or data.get('customer_contact') or '-').strip()
    ship_to = str(data.get('ship_to') or data.get('ship_to_address') or '-').strip()
    order_notes = data.get('notes') or data.get('order_notes') or '-'
    if isinstance(order_notes, list):
        order_notes = " | ".join(str(n) for n in order_notes)
    order_notes = str(order_notes).strip()

    order_details_data = [
        [
            Paragraph("CUSTOMER", meta_label_style),
            Paragraph(f"<b>{para_text(cust_name)}</b>", meta_value_bold_style),
            Paragraph("CUSTOMER P.O. #", meta_label_style),
            Paragraph(f"<b>{para_text(cust_po)}</b>", meta_value_bold_style)
        ],
        [
            Paragraph("DATE RECEIVED", meta_label_style),
            Paragraph(para_text(recv_date), meta_value_style),
            Paragraph("NEED BY DATE", meta_label_style),
            Paragraph(f"<font color='#b45309'><b>{para_text(need_by)}</b></font>", meta_value_bold_style)
        ],
        [
            Paragraph("RMS P.O. / JOB", meta_label_style),
            Paragraph(para_text(rms_po), meta_value_style),
            Paragraph("CUSTOMER CONTACT", meta_label_style),
            Paragraph(para_text(contact), meta_value_style)
        ],
        [
            Paragraph("SHIP TO ADDRESS", meta_label_style),
            Paragraph(para_text(ship_to), meta_value_style),
            Paragraph("ORDER NOTES", meta_label_style),
            Paragraph(para_text(order_notes), meta_value_style)
        ]
    ]

    details_table = Table(
        order_details_data,
        colWidths=[105, 165, 110, 160]
    )
    details_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor("#f8fafc")),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor("#cbd5e1")),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    story.append(details_table)
    story.append(Spacer(1, 10))

    # 3. TABULAR LINE ITEMS (WITHOUT PRICES)
    # Required columns:
    # 1. Line No. (35 pt)
    # 2. Part No. (95 pt)
    # 3. Description (145 pt)
    # 4. QTY (40 pt)
    # 5. Need By (65 pt)
    # 6. Notes (80 pt)
    # 7. Receiving Notes (80 pt)
    # Total = 540 pt
    col_widths = [30, 85, 130, 35, 65, 85, 110]
    
    items_table_data = [
        [
            Paragraph("Line No.", table_header_style),
            Paragraph("Part No.", table_header_left_style),
            Paragraph("Description", table_header_left_style),
            Paragraph("QTY", table_header_style),
            Paragraph("Need By", table_header_style),
            Paragraph("Notes", table_header_left_style),
            Paragraph("Receiving Notes", table_header_left_style),
        ]
    ]

    raw_items = data.get('items') or []
    if not isinstance(raw_items, list) or len(raw_items) == 0:
        raw_items = [{
            'line_num': data.get('line_num', '1'),
            'part_no': data.get('part_no') or data.get('part_num') or data.get('part_received') or '-',
            'description': data.get('description') or data.get('part_desc') or '-',
            'qty': data.get('qty') or '1',
            'need_by': data.get('need_by') or data.get('need_by_date') or need_by,
            'notes': data.get('line_notes') or '-'
        }]

    for idx, item in enumerate(raw_items):
        line_num = str(item.get('line_num') or item.get('rms_line_num') or (idx + 1)).strip()
        part_no = str(item.get('part_no') or item.get('part_num') or item.get('part_received') or item.get('customer_part_no') or '-').strip()
        desc = str(item.get('description') or item.get('desc') or item.get('customer_description') or '-').strip()
        qty = str(next((item[key] for key in ('qty', 'quantity', 'customer_qty')
                        if item.get(key) is not None and str(item[key]).strip() != ''), '1')).strip()
        item_need_by = clean_date(item.get('need_by') or item.get('rms_need_by_date') or item.get('promise_date') or item.get('need_by_date') or need_by)
        item_notes = str(item.get('notes') or item.get('receiving_notes') or item.get('inbound_notes') or '-').strip()
        
        recv_checklist = Paragraph(
            "[ ] Qty OK<br/>"
            "[ ] Cond OK<br/>"
            "Rack: ______",
            receiving_cell_style
        )

        items_table_data.append([
            Paragraph(para_text(line_num), cell_center_bold),
            Paragraph(f"<b>{para_text(part_no)}</b>", cell_left_bold),
            Paragraph(para_text(desc), cell_left_style),
            Paragraph(f"<b>{para_text(qty)}</b>", cell_center_bold),
            Paragraph(para_text(item_need_by), cell_center_style),
            Paragraph(para_text(item_notes), cell_left_style),
            recv_checklist
        ])

    items_table = Table(items_table_data, colWidths=col_widths, repeatRows=1)
    
    t_style = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#1e293b")),
        ('ALIGN', (0, 0), (-1, 0), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ('TOPPADDING', (0, 0), (-1, 0), 5),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 5),
        ('TOPPADDING', (0, 1), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]

    for r in range(1, len(items_table_data)):
        if r % 2 == 0:
            t_style.append(('BACKGROUND', (0, r), (-1, r), colors.HexColor("#f8fafc")))
        else:
            t_style.append(('BACKGROUND', (0, r), (-1, r), colors.HexColor("#ffffff")))

    items_table.setStyle(TableStyle(t_style))
    story.append(items_table)
    story.append(Spacer(1, 14))

    # 4. WAREHOUSE RECEIVING VERIFICATION SIGN-OFF BOX
    signoff_data = [
        [
            Paragraph("<b>RECEIVING VERIFICATION & INVENTORY CHECK-IN (WAREHOUSE USE ONLY)</b>", section_heading_style),
            ""
        ],
        [
            Paragraph(
                "<b>Received By:</b> ____________________________<br/>"
                "<b>Signature:</b> ______________________________",
                sign_line_style
            ),
            Paragraph(
                "<b>Date Received:</b> __________________ <b>Time:</b> ________<br/>"
                "<b>Staged Location / Rack:</b> ________________________",
                sign_line_style
            )
        ],
        [
            Paragraph(
                "<b>Total Packages / Boxes:</b> [   ] Boxes   [   ] Pallets<br/>"
                "<b>Packing Slip Included:</b> [ ] Yes  [ ] No",
                sign_line_style
            ),
            Paragraph(
                "<b>Inspection Status:</b> [ ] Accepted in Full   [ ] Discrepancy<br/>"
                "<b>Discrepancy / Damage Notes:</b> ____________________",
                sign_line_style
            )
        ]
    ]

    signoff_table = Table(signoff_data, colWidths=[270, 270])
    signoff_table.setStyle(TableStyle([
        ('SPAN', (0, 0), (1, 0)),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor("#94a3b8")),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    
    story.append(KeepTogether([signoff_table]))

    # Build PDF
    doc.build(story, canvasmaker=NumberedCanvas)
    return output_path



if __name__ == "__main__":
    # Test generators
    test_data = {
        'date': '05/19/2026',
        'order_date': '04/14/2026',
        'customer_po': '42300276510',
        'rms_po': '9943',
        'ref_num': '76510-9943',
        'tax_id': '36-4426459',
        'line_num': '1',
        'part_num': '1-503-24-065',
        'part_desc': 'TEFLON SEAL',
        'description': 'TEFLON SEAL',
        'qty': '4',
        'backordered': '0',
        'hs_code': '3926.90.9985',
        'amount': '120.00',
        'weight': '2LBS',
        'size': '13x11x5',
        'ship_to_address': 'GE Energy Parts\nEnergy Services - Energy Parts COE\n4955 Mason Road\nAtlanta, GA 30349',
        'sold_to_address': 'GE Energy Parts\nEnergy Services - Energy Parts COE\n4955 Mason Road\nAtlanta, GA 30349',
        'exporter_tel': '+1 708 638 1777',
        'notes': [
            '1.Vent Plug need to be shipped loose.',
            '2.Usage of Teflon tape is prohibited.',
            '3.SS BOLTS LENGTH 2.25"'
        ],
        'free_replacement_note': 'Free replacement'
    }
    base_dir = os.path.dirname(os.path.abspath(__file__))
    generate_printing_slip(os.path.join(base_dir, "Outputs/test_ps.pdf"), test_data)
    generate_commercial_invoice(os.path.join(base_dir, "Outputs/test_ci.pdf"), test_data)

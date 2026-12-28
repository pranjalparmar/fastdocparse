"""Generate the synthetic evaluation set for the fastdocparse benchmark (#19, part 1: #99).

Every document is rendered from the same Python record that becomes its ground-truth
JSON, so the visible text and the expected answer cannot drift apart. Output is
deterministic: PDFs are written without timestamps or random IDs, and every random
effect (scan noise, handwriting jitter) uses a fixed per-document seed.

    python benchmarks/eval_set/generate.py            # writes into benchmarks/eval_set/
    python benchmarks/eval_set/generate.py --out DIR  # writes somewhere else

Requires only the library's own dependencies (PyMuPDF and Pillow >= 10.1).
"""
from __future__ import annotations

import argparse
import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
PAGE_W, PAGE_H = 612, 792  # US Letter, in points
PNG_SCALE = 2.5  # 180 DPI raster for image documents

# ---------------------------------------------------------------------------
# Drawing primitives: layouts emit ops in page points; two backends render them.
# ---------------------------------------------------------------------------


@dataclass
class Text:
    x: float
    y: float  # baseline
    s: str
    size: float = 10
    style: str = "regular"  # regular | bold | hand


@dataclass
class Line:
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class Page:
    ops: list = field(default_factory=list)

    def text(self, x, y, s, size=10, style="regular"):
        self.ops.append(Text(x, y, str(s), size, style))

    def line(self, x0, y0, x1, y1):
        self.ops.append(Line(x0, y0, x1, y1))


def render_pdf(page: Page, path: Path) -> None:
    doc = pymupdf.open()
    p = doc.new_page(width=PAGE_W, height=PAGE_H)
    for op in page.ops:
        if isinstance(op, Text):
            font = "hebo" if op.style == "bold" else "helv"
            p.insert_text((op.x, op.y), op.s, fontsize=op.size, fontname=font)
        else:
            p.draw_line((op.x0, op.y0), (op.x1, op.y1), width=0.6)
    doc.set_metadata({})
    doc.save(path, garbage=3, deflate=True, no_new_id=True)


def _font(size: float) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size=max(6, round(size * PNG_SCALE)))


def _draw_hand(img: Image.Image, op: Text, rng: random.Random) -> None:
    """Simulated handwriting: per-character size, baseline and rotation jitter in ink blue."""
    x = op.x * PNG_SCALE
    base_y = op.y * PNG_SCALE
    drift = 0.0
    for ch in op.s:
        size = op.size * rng.uniform(1.05, 1.3)
        font = _font(size)
        drift += rng.uniform(-0.6, 0.6)
        drift = max(-4.0, min(4.0, drift))
        if ch != " ":
            box = round(size * PNG_SCALE * 2)
            glyph = Image.new("L", (box, box), 0)
            ImageDraw.Draw(glyph).text((box // 4, box * 3 // 4), ch, font=font, fill=255, anchor="ls")
            glyph = glyph.rotate(rng.uniform(-9, 9), resample=Image.BICUBIC, center=(box // 4, box * 3 // 4))
            ink = Image.new("RGB", (box, box), (25, 45, 125))
            img.paste(ink, (round(x - box // 4), round(base_y + drift * PNG_SCALE - box * 3 // 4)), glyph)
        x += font.getlength(ch) * rng.uniform(0.95, 1.12)


def render_png(page: Page, path: Path, seed: int, degrade: bool = False) -> None:
    rng = random.Random(seed)
    w, h = round(PAGE_W * PNG_SCALE), round(PAGE_H * PNG_SCALE)
    img = Image.new("RGB", (w, h), "white")
    draw = ImageDraw.Draw(img)
    for op in page.ops:
        if isinstance(op, Line):
            draw.line([(op.x0 * PNG_SCALE, op.y0 * PNG_SCALE), (op.x1 * PNG_SCALE, op.y1 * PNG_SCALE)],
                      fill="black", width=2)
        elif op.style == "hand":
            _draw_hand(img, op, rng)
        else:
            draw.text((op.x * PNG_SCALE, op.y * PNG_SCALE), op.s, font=_font(op.size), fill="black", anchor="ls")
    if degrade:
        # Photocopy-style scan: slight skew, speckle noise, soft blur, greyscale.
        img = img.convert("L").rotate(1.3, resample=Image.BICUBIC, expand=True, fillcolor=255)
        noise = Image.frombytes("L", img.size, rng.randbytes(img.size[0] * img.size[1]))
        noise = noise.point(lambda v: 150 if v < 6 else 255)
        img = ImageChops.darker(img, noise).filter(ImageFilter.GaussianBlur(0.7))
    img.save(path, optimize=True)


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------


def money(v: float, decimals: int = 2) -> str:
    return f"{v:,.{decimals}f}"


# ---------------------------------------------------------------------------
# Invoice layouts (ground truth matches src/fastdocparse/schemas/invoice.json)
# ---------------------------------------------------------------------------


def invoice_simple(gt: dict, d: dict) -> Page:
    """Single-column invoice: letterhead, bill-to block, one items table, grand total."""
    pg = Page()
    lab = d.get("labels", {})
    pg.text(50, 60, gt["exporter_name"], 16, "bold")
    for i, part in enumerate(d["exporter_address_lines"]):
        pg.text(50, 78 + i * 13, part)
    y = 78 + len(d["exporter_address_lines"]) * 13 + 25
    pg.text(50, y, lab.get("title", "INVOICE"), 14, "bold")
    pg.text(360, y, f"{lab.get('number', 'Invoice No')}: {gt['invoice_number']}")
    pg.text(360, y + 14, f"{lab.get('date', 'Date')}: {d['date_display']}")
    y += 40
    pg.text(50, y, lab.get("buyer", "BILL TO:"), 10, "bold")
    pg.text(50, y + 14, gt["importer_name"])
    for i, part in enumerate(d.get("importer_address_lines", [])):
        pg.text(50, y + 28 + i * 13, part)
    y += 40 + len(d.get("importer_address_lines", [])) * 13 + 10
    y = _items_table(pg, gt, d, y)
    pg.text(330, y + 10, f"{lab.get('total', 'Grand Total')}: {d['total_display']}", 11, "bold")
    if d.get("footer"):
        pg.text(50, 740, d["footer"], 8)
    return pg


def _items_table(pg: Page, gt: dict, d: dict, y: float) -> float:
    cur_dec = d.get("decimals", 2)
    has_hs = any(it["hs_code"] for it in gt["line_items"])
    has_desc = any(it["product_description"] for it in gt["line_items"])
    cols = [("Item", 50)]
    if has_desc:
        cols.append(("Description", 165))
    if has_hs:
        cols.append(("HS Code", 330))
    cols += [("Qty", 395), ("Unit Price", 435), ("Amount", 505)]
    pg.line(50, y, 562, y)
    for name, x in cols:
        pg.text(x, y + 13, name, 9, "bold")
    pg.line(50, y + 18, 562, y + 18)
    y += 32
    for it in gt["line_items"]:
        row = {"Item": it["product_name"], "Description": it["product_description"] or "",
               "HS Code": it["hs_code"] or "", "Qty": it["quantity"],
               "Unit Price": money(it["unit_price"], cur_dec),
               "Amount": money(it["unit_price"] * it["quantity"], cur_dec)}
        for name, x in cols:
            pg.text(x, y, row[name], 9)
        y += 15
    pg.line(50, y - 6, 562, y - 6)
    return y


def invoice_multicolumn(gt: dict, d: dict) -> Page:
    """Two-column header plus three tables (items, tax summary, payment schedule).

    Stresses layout: the grand total sits among several other money amounts
    (subtotal, VAT, freight, instalments) that a text-first pipeline must not confuse.
    """
    pg = Page()
    # Left column: seller. Right column: invoice meta.
    pg.text(50, 55, gt["exporter_name"], 14, "bold")
    for i, part in enumerate(d["exporter_address_lines"]):
        pg.text(50, 72 + i * 12, part, 9)
    pg.text(360, 55, "COMMERCIAL INVOICE", 13, "bold")
    pg.text(360, 72, f"Invoice No: {gt['invoice_number']}", 9)
    pg.text(360, 84, f"Issue Date: {d['date_display']}", 9)
    pg.text(360, 96, f"Currency: {gt['currency']}", 9)
    pg.text(360, 108, f"PO Ref: {d['po_ref']}", 9)
    # Two address columns side by side.
    y = 145
    pg.text(50, y, "SOLD TO", 9, "bold")
    pg.text(310, y, "SHIP TO", 9, "bold")
    pg.text(50, y + 13, gt["importer_name"], 9)
    pg.text(310, y + 13, d["ship_to_name"], 9)
    for i, part in enumerate(d["importer_address_lines"]):
        pg.text(50, y + 25 + i * 12, part, 9)
    for i, part in enumerate(d["ship_to_lines"]):
        pg.text(310, y + 25 + i * 12, part, 9)
    y += 25 + max(len(d["importer_address_lines"]), len(d["ship_to_lines"])) * 12 + 20
    y = _items_table(pg, gt, d, y)
    # Tax summary table (left) and payment schedule table (right), side by side.
    y += 15
    pg.text(50, y, "Tax Summary", 10, "bold")
    pg.text(310, y, "Payment Schedule", 10, "bold")
    ty = y + 18
    for label, amount in d["tax_rows"]:
        pg.text(50, ty, label, 9)
        pg.text(200, ty, money(amount), 9)
        ty += 14
    py_ = y + 18
    for label, amount in d["payment_rows"]:
        pg.text(310, py_, label, 9)
        pg.text(470, py_, money(amount), 9)
        py_ += 14
    y = max(ty, py_) + 10
    pg.line(50, y, 562, y)
    pg.text(330, y + 18, f"TOTAL DUE ({gt['currency']}): {money(gt['total_price'])}", 11, "bold")
    return pg


# ---------------------------------------------------------------------------
# Form layouts (ground truth matches benchmarks/eval_set/schemas/membership_form.json)
# ---------------------------------------------------------------------------

MEMBERSHIP_TYPES = ["individual", "family", "student", "senior"]


def _checkboxes(selected: str) -> str:
    return "   ".join(f"[{'X' if t == selected else ' '}] {t.title()}" for t in MEMBERSHIP_TYPES)


def form_simple(gt: dict, d: dict, answer_style: str = "regular") -> Page:
    """Single-column label: value form. answer_style='hand' gives the handwritten variant."""
    pg = Page()
    pg.text(50, 60, d["org_name"], 15, "bold")
    pg.text(50, 80, "Membership Application Form", 12)
    pg.line(50, 90, 562, 90)
    rows = [
        ("Full name", gt["full_name"]),
        ("Date of birth", d["dob_display"]),
        ("Email", gt["email"]),
        ("Phone", gt["phone"]),
        ("Street address", gt["street_address"]),
        ("City", gt["city"]),
        ("Postal code", gt["postal_code"]),
        ("Emergency contact", gt["emergency_contact_name"] or ""),
        ("Membership start date", d["start_display"]),
    ]
    y = 125
    for label, value in rows:
        pg.text(50, y, f"{label}:", 10, "bold")
        pg.line(200, y + 3, 562, y + 3)
        if value:
            pg.text(205, y - 1, value, 11 if answer_style == "hand" else 10, answer_style)
        y += 32
    pg.text(50, y + 5, "Membership type:", 10, "bold")
    if answer_style == "hand":
        # Printed boxes, hand-drawn tick: the selection is only visible as an X mark.
        x = 200
        for t in MEMBERSHIP_TYPES:
            pg.text(x, y + 5, f"[   ] {t.title()}", 10)
            if t == gt["membership_type"]:
                pg.text(x + 3, y + 5, "X", 11, "hand")
            x += 90
    else:
        pg.text(200, y + 5, _checkboxes(gt["membership_type"]), 10)
    pg.text(50, 740, d.get("footer", "Office use only: received ____________"), 8)
    return pg


def form_multicolumn(gt: dict, d: dict) -> Page:
    """Two-column form with a sidebar: fields read left-to-right across columns."""
    pg = Page()
    pg.text(50, 55, d["org_name"], 15, "bold")
    pg.text(50, 73, "Membership Application Form", 11)
    pg.line(50, 82, 562, 82)
    left = [("Full name", gt["full_name"]), ("Email", gt["email"]),
            ("Street address", gt["street_address"]), ("Postal code", gt["postal_code"])]
    right = [("Date of birth", d["dob_display"]), ("Phone", gt["phone"]),
             ("City", gt["city"]), ("Start date", d["start_display"])]
    y = 110
    for (ll, lv), (rl, rv) in zip(left, right):
        pg.text(50, y, ll, 8, "bold")
        pg.text(50, y + 13, lv, 10)
        pg.text(310, y, rl, 8, "bold")
        pg.text(310, y + 13, rv, 10)
        y += 38
    pg.text(50, y + 5, "Membership type", 8, "bold")
    pg.text(50, y + 20, _checkboxes(gt["membership_type"]), 10)
    y += 50
    pg.text(50, y, "In case of emergency contact", 8, "bold")
    pg.text(50, y + 13, gt["emergency_contact_name"] or "", 10)
    # Sidebar of distractor text in a separate box at the bottom.
    pg.line(50, y + 40, 562, y + 40)
    for i, s in enumerate(d["sidebar"]):
        pg.text(50, y + 58 + i * 12, s, 8)
    return pg


# ---------------------------------------------------------------------------
# The documents
# ---------------------------------------------------------------------------


def item(name, qty, price, desc=None, hs=None):
    return {"product_name": name, "product_description": desc, "hs_code": hs,
            "unit_price": price, "quantity": qty}


def invoice_total(items, extra=0.0):
    return round(sum(i["unit_price"] * i["quantity"] for i in items) + extra, 2)


@dataclass
class Doc:
    id: str
    schema: str  # path relative to the repo root
    fmt: str  # pdf | png
    stress: str
    category: str  # sweet_spot | weak_spot
    ground_truth: dict[str, Any]
    render: Any  # callable(gt) -> Page
    degrade: bool = False


INVOICE = "src/fastdocparse/schemas/invoice.json"
FORM = "benchmarks/eval_set/schemas/membership_form.json"


def build_docs() -> list[Doc]:
    docs: list[Doc] = []

    # 1. Clean, minimal digital invoice.
    items = [item("Ceramic Mug", 24, 6.5), item("Steel Water Bottle", 12, 14.0), item("Canvas Tote", 30, 4.25)]
    gt = {"invoice_number": "INV-1001", "invoice_date": "2025-03-14",
          "exporter_name": "Larkspur Supply Co.", "exporter_address": "88 Fenwick Lane, Portland, OR 97205, USA",
          "importer_name": "Juniper Cafe Group", "importer_address": "410 Alder Street, Boise, ID 83702, USA",
          "currency": "USD", "total_price": invoice_total(items), "line_items": items}
    d = {"exporter_address_lines": ["88 Fenwick Lane, Portland, OR 97205, USA"],
         "importer_address_lines": ["410 Alder Street, Boise, ID 83702, USA"],
         "date_display": "03/14/2025", "total_display": f"USD {money(gt['total_price'])}"}
    docs.append(Doc("inv_01_clean", INVOICE, "pdf", "Baseline: clean digital invoice, three line items, US date format.",
                    "sweet_spot", gt, lambda g, d=d: invoice_simple(g, d)))

    # 2. EUR invoice with HS codes and descriptions, European date format.
    items = [item("Espresso Grinder", 4, 189.0, "Conical burr, 54 mm", "8509.40"),
             item("Milk Pitcher", 20, 11.9, "Stainless, 600 ml", "7323.93"),
             item("Tamper", 10, 24.5, "58 mm aluminium base", "8210.00")]
    gt = {"invoice_number": "RE-2025-0472", "invoice_date": "2025-06-12",
          "exporter_name": "Kaffeewerk Brandt GmbH", "exporter_address": "Hafenstrasse 17, 20457 Hamburg, Germany",
          "importer_name": "Cafe Moreno S.L.", "importer_address": "Calle de Toledo 52, 28005 Madrid, Spain",
          "currency": "EUR", "total_price": invoice_total(items), "line_items": items}
    d = {"exporter_address_lines": ["Hafenstrasse 17, 20457 Hamburg, Germany"],
         "importer_address_lines": ["Calle de Toledo 52, 28005 Madrid, Spain"],
         "date_display": "12.06.2025", "total_display": f"EUR {money(gt['total_price'])}"}
    docs.append(Doc("inv_02_hs_codes", INVOICE, "pdf",
                    "HS codes and per-item descriptions; DD.MM.YYYY date that must be normalized.",
                    "sweet_spot", gt, lambda g, d=d: invoice_simple(g, d)))

    # 3. Clean image invoice (exercises the OCR path).
    items = [item("Oak Picture Frame", 15, 18.0), item("Linen Table Runner", 8, 22.5)]
    gt = {"invoice_number": "LW-3318", "invoice_date": "2025-09-02",
          "exporter_name": "Lowther & Wren Ltd", "exporter_address": "12 Quarry Road, Leeds LS6 2AB, United Kingdom",
          "importer_name": "Harbourside Gifts", "importer_address": "3 Pier Walk, Brighton BN2 1TW, United Kingdom",
          "currency": "GBP", "total_price": invoice_total(items), "line_items": items}
    d = {"exporter_address_lines": ["12 Quarry Road, Leeds LS6 2AB, United Kingdom"],
         "importer_address_lines": ["3 Pier Walk, Brighton BN2 1TW, United Kingdom"],
         "date_display": "2 September 2025", "total_display": f"GBP {money(gt['total_price'])}"}
    docs.append(Doc("inv_03_clean_image", INVOICE, "png",
                    "Clean raster invoice: same difficulty as inv_01 but through local OCR instead of a text layer.",
                    "sweet_spot", gt, lambda g, d=d: invoice_simple(g, d)))

    # 4. Label variants: Supplier / Consignee / Bill No, DD-Mon-YYYY, INR.
    items = [item("Cotton Kurta", 50, 420.0, hs="6206.30"), item("Silk Scarf", 40, 650.0, hs="6214.10")]
    gt = {"invoice_number": "BN/24-25/0917", "invoice_date": "2025-01-15",
          "exporter_name": "Saffron Loom Textiles Pvt. Ltd.",
          "exporter_address": "Plot 22, MIDC Andheri East, Mumbai 400093, India",
          "importer_name": "Meridian Imports LLC", "importer_address": "1200 Harbor Blvd, Long Beach, CA 90802, USA",
          "currency": "INR", "total_price": invoice_total(items), "line_items": items}
    d = {"exporter_address_lines": ["Plot 22, MIDC Andheri East, Mumbai 400093, India"],
         "importer_address_lines": ["1200 Harbor Blvd, Long Beach, CA 90802, USA"],
         "date_display": "15-Jan-2025", "total_display": f"INR {money(gt['total_price'])}",
         "labels": {"title": "TAX INVOICE", "number": "Bill No", "date": "Bill Date",
                    "buyer": "CONSIGNEE:", "total": "Amount Payable"}}
    docs.append(Doc("inv_04_label_variants", INVOICE, "pdf",
                    "Non-default labels (Bill No, Consignee, Amount Payable) and a DD-Mon-YYYY date.",
                    "sweet_spot", gt, lambda g, d=d: invoice_simple(g, d)))

    # 5. Long table: 12 line items.
    names = ["Hex Bolt M8", "Hex Nut M8", "Washer M8", "Hex Bolt M10", "Hex Nut M10", "Washer M10",
             "Wood Screw 4x40", "Wood Screw 5x60", "Wall Plug 6 mm", "Wall Plug 8 mm", "Cable Tie 200 mm",
             "Cable Tie 300 mm"]
    prices = [0.18, 0.06, 0.03, 0.27, 0.09, 0.04, 0.05, 0.08, 0.04, 0.05, 0.02, 0.03]
    qtys = [500, 500, 1000, 300, 300, 600, 2000, 1500, 800, 800, 5000, 2500]
    items = [item(n, q, p) for n, q, p in zip(names, qtys, prices)]
    gt = {"invoice_number": "FX-55120", "invoice_date": "2025-11-03",
          "exporter_name": "Ironbridge Fasteners Inc.", "exporter_address": "905 Mill Road, Akron, OH 44308, USA",
          "importer_name": "Cedar Ridge Hardware", "importer_address": "77 Pine Street, Burlington, VT 05401, USA",
          "currency": "USD", "total_price": invoice_total(items), "line_items": items}
    d = {"exporter_address_lines": ["905 Mill Road, Akron, OH 44308, USA"],
         "importer_address_lines": ["77 Pine Street, Burlington, VT 05401, USA"],
         "date_display": "2025-11-03", "total_display": f"USD {money(gt['total_price'])}"}
    docs.append(Doc("inv_05_long_table", INVOICE, "pdf",
                    "Twelve line items: tests that no table rows are dropped or merged.",
                    "sweet_spot", gt, lambda g, d=d: invoice_simple(g, d)))

    # 6. Degraded scan, JPY (no decimal places).
    items = [item("Matcha Tin 100g", 40, 1800.0), item("Bamboo Whisk", 25, 2400.0), item("Tea Bowl", 12, 5600.0)]
    gt = {"invoice_number": "KY-0388", "invoice_date": "2025-04-21",
          "exporter_name": "Kiyomizu Tea Trading", "exporter_address": "4-12 Gojo-dori, Higashiyama-ku, Kyoto 605-0846, Japan",
          "importer_name": "Greenleaf Tea House", "importer_address": "2210 Fillmore St, San Francisco, CA 94115, USA",
          "currency": "JPY", "total_price": invoice_total(items), "line_items": items}
    d = {"exporter_address_lines": ["4-12 Gojo-dori, Higashiyama-ku, Kyoto 605-0846, Japan"],
         "importer_address_lines": ["2210 Fillmore St, San Francisco, CA 94115, USA"],
         "date_display": "2025/04/21", "decimals": 0,
         "total_display": f"JPY {money(gt['total_price'], 0)}"}
    docs.append(Doc("inv_06_degraded_scan", INVOICE, "png",
                    "Photocopy-style scan: 1.3 degree skew, speckle noise and blur; JPY amounts with no decimals.",
                    "weak_spot", gt, lambda g, d=d: invoice_simple(g, d), degrade=True))

    # 7. Multi-column, multi-table layout with many distractor amounts.
    items = [item("Solar Panel 400W", 20, 165.0, "Monocrystalline", "8541.43"),
             item("Inverter 5kW", 4, 720.0, "Hybrid, single phase", "8504.40"),
             item("Mounting Rail 2m", 40, 21.0, "Anodised aluminium", "7610.90")]
    subtotal = invoice_total(items)
    freight, vat = 350.0, round(subtotal * 0.2, 2)
    total = round(subtotal + freight + vat, 2)
    gt = {"invoice_number": "SE-7741", "invoice_date": "2025-08-19",
          "exporter_name": "Sunfield Energy Systems", "exporter_address": "Unit 9, Riverside Park, Bristol BS1 6EZ, United Kingdom",
          "importer_name": "Atlantic Renewables BV", "importer_address": "Havenweg 31, 3011 AB Rotterdam, Netherlands",
          "currency": "USD", "total_price": total, "line_items": items}
    d = {"exporter_address_lines": ["Unit 9, Riverside Park,", "Bristol BS1 6EZ, United Kingdom"],
         "importer_address_lines": ["Havenweg 31, 3011 AB Rotterdam,", "Netherlands"],
         "ship_to_name": "Atlantic Renewables Warehouse 2",
         "ship_to_lines": ["Distriboulevard 8, 3199 LK Maasvlakte,", "Netherlands"],
         "date_display": "19 Aug 2025", "po_ref": "PO-88213",
         "tax_rows": [("Subtotal", subtotal), ("Freight", freight), ("VAT 20%", vat)],
         "payment_rows": [("Deposit (paid)", round(total * 0.3, 2)), ("Balance on delivery", round(total * 0.7, 2))]}
    docs.append(Doc("inv_07_multicolumn_tables", INVOICE, "pdf",
                    "Two-column header, separate ship-to, and three tables; the total is surrounded by subtotal, "
                    "freight, VAT and instalment amounts.", "weak_spot", gt, lambda g, d=d: invoice_multicolumn(g, d)))

    # 8. Missing optional field: no importer address on the document.
    items = [item("Consulting Hours", 18, 95.0), item("Travel Expenses", 1, 412.6)]
    gt = {"invoice_number": "2025-118", "invoice_date": "2025-10-30",
          "exporter_name": "Tamsin Okafor Design Studio", "exporter_address": "51 Wexford Court, Austin, TX 78704, USA",
          "importer_name": "Brightwater Marketing", "importer_address": None,
          "currency": "USD", "total_price": invoice_total(items), "line_items": items}
    d = {"exporter_address_lines": ["51 Wexford Court, Austin, TX 78704, USA"],
         "importer_address_lines": [],
         "date_display": "October 30, 2025", "total_display": f"USD {money(gt['total_price'])}",
         "footer": "Payment due within 30 days. Thank you for your business."}
    docs.append(Doc("inv_08_missing_field", INVOICE, "pdf",
                    "Buyer address is absent: the correct answer is null, so any value returned is a hallucination.",
                    "sweet_spot", gt, lambda g, d=d: invoice_simple(g, d)))

    # 9-12. Membership application forms.
    gt = {"full_name": "Priya Raman", "date_of_birth": "1991-07-08", "email": "priya.raman@example.com",
          "phone": "(503) 555-0142", "street_address": "2847 SE Clinton St", "city": "Portland",
          "postal_code": "97202", "membership_type": "family", "start_date": "2025-05-01",
          "emergency_contact_name": "Arjun Raman"}
    d = {"org_name": "Riverbend Community Pool", "dob_display": "07/08/1991", "start_display": "05/01/2025"}
    docs.append(Doc("form_01_clean", FORM, "pdf", "Clean digital form with label: value rows and a checkbox group.",
                    "sweet_spot", gt, lambda g, d=d: form_simple(g, d)))

    gt = {"full_name": "Marcus Delgado", "date_of_birth": "2004-02-19", "email": "m.delgado@example.org",
          "phone": "(617) 555-0198", "street_address": "19 Hemenway St, Apt 4", "city": "Boston",
          "postal_code": "02115", "membership_type": "student", "start_date": "2025-09-01",
          "emergency_contact_name": None}
    d = {"org_name": "Back Bay Climbing Gym", "dob_display": "Feb 19, 2004", "start_display": "Sep 1, 2025"}
    docs.append(Doc("form_02_clean_image", FORM, "png",
                    "Clean raster form through OCR; emergency contact left blank (correct answer null).",
                    "sweet_spot", gt, lambda g, d=d: form_simple(g, d)))

    gt = {"full_name": "Eleanor Whitfield", "date_of_birth": "1952-11-23", "email": "ewhitfield@example.net",
          "phone": "(802) 555-0117", "street_address": "6 Orchard Hill Rd", "city": "Montpelier",
          "postal_code": "05602", "membership_type": "senior", "start_date": "2025-06-15",
          "emergency_contact_name": "Thomas Whitfield"}
    d = {"org_name": "Green Mountain Walking Club", "dob_display": "23/11/1952", "start_display": "15/06/2025"}
    docs.append(Doc("form_03_handwritten", FORM, "png",
                    "Printed form filled in simulated handwriting (jittered, rotated glyphs); the membership "
                    "type is only indicated by a hand-drawn X.", "weak_spot", gt,
                    lambda g, d=d: form_simple(g, d, answer_style="hand")))

    gt = {"full_name": "Daniel Kowalczyk", "date_of_birth": "1986-03-30", "email": "dan.kowalczyk@example.com",
          "phone": "(312) 555-0163", "street_address": "1540 N Milwaukee Ave", "city": "Chicago",
          "postal_code": "60622", "membership_type": "individual", "start_date": "2026-01-05",
          "emergency_contact_name": "Agnieszka Kowalczyk"}
    d = {"org_name": "Wicker Park Rowing Association", "dob_display": "1986-03-30", "start_display": "2026-01-05",
         "sidebar": ["Fees: Individual $240/yr, Family $420/yr, Student $120/yr, Senior $150/yr.",
                     "Questions? Call the front desk at (312) 555-0100 or email info@example.com.",
                     "Mail completed forms to 2000 W Division St, Chicago, IL 60622."]}
    docs.append(Doc("form_04_multicolumn", FORM, "pdf",
                    "Two-column form read across columns, with a fee/contact sidebar containing a second phone, "
                    "email and address as distractors.", "weak_spot", gt, lambda g, d=d: form_multicolumn(g, d)))

    return docs


def generate(out: Path) -> list[dict]:
    (out / "documents").mkdir(parents=True, exist_ok=True)
    (out / "ground_truth").mkdir(parents=True, exist_ok=True)
    manifest = []
    for seed, doc in enumerate(build_docs()):
        page = doc.render(doc.ground_truth)
        doc_rel = f"documents/{doc.id}.{doc.fmt}"
        if doc.fmt == "pdf":
            render_pdf(page, out / doc_rel)
        else:
            render_png(page, out / doc_rel, seed=1000 + seed, degrade=doc.degrade)
        gt_rel = f"ground_truth/{doc.id}.json"
        (out / gt_rel).write_text(json.dumps(doc.ground_truth, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        manifest.append({"id": doc.id, "document": doc_rel, "ground_truth": gt_rel, "schema": doc.schema,
                         "format": doc.fmt, "category": doc.category, "stress": doc.stress})
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=HERE, help="output directory (default: this folder)")
    args = ap.parse_args()
    manifest = generate(args.out)
    print(f"wrote {len(manifest)} documents to {args.out}")


if __name__ == "__main__":
    main()

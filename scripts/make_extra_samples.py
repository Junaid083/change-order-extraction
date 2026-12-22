"""Write samples/extra/: five made-up change orders in layouts the pipeline was not built on.

Written, with their expected answers, before the pipeline was run on them. Each one has a trap:
NS-01 different labels, a credit in parentheses, all signed;
NS-02 a letter, everything in sentences, number words, no signatures;
NS-03 sums table with no 'this change order' label, schedule not mentioned, one signature missing;
NS-04 a pasted email (.txt), executed by its wording;
NS-05 a cover letter dated after the change order, a breakdown that adds up, an attached quote with a blank line.

needs_review is the truth about the document: none of the five has an error in it, so all are False.

Batch 2 (NS-06…10) was written after the vocabulary fixes and before any run on it: EJCDC C-941,
federal SF-30, a state DOT deduct, a pasted memo, a time-only change order.

Run: .venv/bin/python scripts/make_extra_samples.py, then make run FILE=samples/extra ARGS="--expected tests/fixtures/expected_extra --no-llm"
"""
from __future__ import annotations

import json
from pathlib import Path

import pymupdf

BATCHES = {1: (Path("samples/extra"), Path("tests/fixtures/expected_extra")),
           2: (Path("samples/fresh"), Path("tests/fixtures/expected_fresh")),
           3: (Path("samples/fresh2"), Path("tests/fixtures/expected_fresh2")),
           4: (Path("samples/fresh3"), Path("tests/fixtures/expected_fresh3"))}


def sign(page, x, y, w=120):
    """A handwritten-looking stroke ending just above a signature line at height y."""
    pts = [(x + 6 + k * w / 16, y - 5 - (9 if k % 2 else 0) - (3 if k % 3 == 0 else 0)) for k in range(16)]
    page.draw_polyline(pts, color=(0.05, 0.1, 0.55), width=1.4)


def sig_line(page, x, y, label, signed, w=170):
    page.draw_line((x, y), (x + w, y), width=0.7)
    page.insert_text((x, y + 10), label, fontsize=8)
    if signed:
        sign(page, x, y)


def text(page, x, y, s, size=10, bold=False):
    page.insert_text((x, y), s, fontsize=size, fontname="hebo" if bold else "helv")


def ns01():
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 200, 60, "CONTRACT MODIFICATION", 16, True)
    text(p, 60, 100, "Modification No.:  12")
    text(p, 330, 100, "Date Issued:  02/14/2025")
    text(p, 60, 120, "Owner's Project:  Lakeview Middle School Gym Addition")
    text(p, 60, 140, "Contract #:  LMS-2024-088")
    text(p, 60, 160, "Initiated by:  Owner (Lakeview Unified School District)")
    text(p, 60, 195, "Description of Work:", 10, True)
    text(p, 60, 212, "Delete acoustic wall panels in the east corridor per owner direction; panels to be")
    text(p, 60, 226, "furnished by owner under a separate contract.")
    text(p, 60, 260, "Contract Sum prior to this Modification:", 10)
    text(p, 400, 260, "$1,284,600.00")
    text(p, 60, 278, "Credit for this Modification:")
    text(p, 400, 278, "($9,750.00)")
    text(p, 60, 296, "Contract Sum including this Modification:")
    text(p, 400, 296, "$1,274,850.00")
    text(p, 60, 324, "Contract Time is extended by 14 calendar days.")
    sig_line(p, 60, 420, "ARCHITECT SIGNATURE", True)
    sig_line(p, 240, 420, "CONTRACTOR SIGNATURE", True)
    sig_line(p, 420, 420, "OWNER SIGNATURE", True, w=140)
    return doc, {
        "project_name": "Lakeview Middle School Gym Addition", "contract_number": "LMS-2024-088",
        "change_order_number": "12", "date": "2025-02-14",
        "requested_by": "Lakeview Unified School District", "amount": -9750.0,
        "schedule_impact_days": 14, "approval_status": "approved", "needs_review": False,
    }


def ns02():
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 60, 60, "APEX BUILDERS LLC", 14, True)
    text(p, 60, 76, "410 Industrial Way, Tacoma WA 98421   (253) 555-0147", 8)
    text(p, 60, 110, "March 3, 2025")
    text(p, 60, 140, "City of Riverside, Facilities Division")
    text(p, 60, 154, "Attn: Project Manager")
    text(p, 60, 184, "RE: Change Order #4 - Riverside Library Renovation (Contract RL-5530)", 10, True)
    body = [
        "We request the following change to the above contract. During demolition of the north",
        "stair, unforeseen asbestos-containing mastic was found under the existing flooring.",
        "Abatement by a licensed subcontractor is required before work can continue.",
        "",
        "The contract amount is hereby increased by $12,450.00, and the contract time is extended",
        "by ten (10) working days. Payment terms remain net 30 days from invoice.",
        "",
        "Please sign below to approve this change order.",
    ]
    for i, line in enumerate(body):
        text(p, 60, 214 + 15 * i, line)
    text(p, 60, 360, "Sincerely,")
    text(p, 60, 400, "Dana Ortiz, Project Manager, Apex Builders LLC")
    text(p, 60, 450, "APPROVED:", 10, True)
    sig_line(p, 60, 490, "BY:", False)
    sig_line(p, 300, 490, "DATE:", False, w=120)
    return doc, {
        "project_name": "Riverside Library Renovation", "contract_number": "RL-5530",
        "change_order_number": "4", "date": "2025-03-03", "requested_by": "Apex Builders LLC",
        "amount": 12450.0, "schedule_impact_days": 10, "approval_status": "pending", "needs_review": False,
    }


def ns03():
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 210, 60, "CHANGE ORDER", 16, True)
    rows = [("Project:", "Harbor Point Seawall Repair"), ("Change Order:", "CO-003"),
            ("Date:", "November 20, 2024"), ("Contractor:", "Bayside Marine Construction Inc.")]
    for i, (k, v) in enumerate(rows):
        text(p, 60, 100 + 18 * i, k, 10, True)
        text(p, 170, 100 + 18 * i, v)
    text(p, 60, 190, "Reason for change:", 10, True)
    text(p, 60, 206, "Replace 40 LF of corroded sheet pile cap identified during dive inspection.")
    y = 250
    for k, v in [("Original Contract Amount", "$2,150,000.00"), ("Previous Change Orders", "$31,420.00"),
                 ("This Change", "$18,775.50"), ("Revised Contract Amount", "$2,200,195.50")]:
        p.draw_rect(pymupdf.Rect(60, y - 12, 520, y + 6), width=0.5)
        text(p, 66, y, k)
        text(p, 400, y, v)
        y += 18
    sig_line(p, 60, 420, "Contractor Signature", True)
    sig_line(p, 320, 420, "Owner Signature", False)
    return doc, {
        "project_name": "Harbor Point Seawall Repair", "contract_number": None, "change_order_number": "3",
        "date": "2024-11-20", "requested_by": "Bayside Marine Construction Inc.", "amount": 18775.5,
        "schedule_impact_days": None, "approval_status": "pending", "needs_review": False,
    }


NS04_TEXT = """From: Priya Raman <priya.raman@northgatecivil.com>
Sent: Tuesday, July 8, 2025 9:12 AM
Subject: Change Order 7 - fully executed

Hi all,

Attached is the fully executed Change Order No. 7 for the Elm Street Culvert Replacement,
Contract No. ESC-19-204. All parties have signed.

Summary:
  Requested by:        Northgate Civil Engineering (design change)
  Change:              Upsize culvert from 48" to 60" RCP to meet revised hydraulic report
  Amount:              $64,300.00 (increase)
  Contract time:       no change

Change order date: July 3, 2025

Thanks,
Priya
"""


def ns04():
    return NS04_TEXT, {
        "project_name": "Elm Street Culvert Replacement", "contract_number": "ESC-19-204",
        "change_order_number": "7", "date": "2025-07-03", "requested_by": "Northgate Civil Engineering",
        "amount": 64300.0, "schedule_impact_days": 0, "approval_status": "approved", "needs_review": False,
    }


def ns05():
    doc = pymupdf.open()
    p = doc.new_page()  # cover letter, dated after the change order
    text(p, 60, 60, "SUMMIT ROOFING & SHEET METAL", 14, True)
    text(p, 60, 100, "DATE: January 5, 2026")
    text(p, 60, 130, "To: Oakridge County Public Works")
    text(p, 60, 160, "Enclosed please find the executed change order for your records.")
    p = doc.new_page()  # the form
    text(p, 200, 60, "CHANGE ORDER FORM", 16, True)
    text(p, 60, 100, "Change Order Number:  2")
    text(p, 330, 100, "Change Order Date:  December 18, 2025")
    text(p, 60, 120, "Project Name:  Oakridge County Fleet Maintenance Building Reroof")
    text(p, 60, 140, "Contract No.:  OC-PW-2025-17")
    text(p, 60, 160, "Proposed by:  Summit Roofing & Sheet Metal")
    text(p, 60, 195, "Scope:", 10, True)
    text(p, 60, 212, "Replace 1,200 SF of deteriorated roof deck found after tear-off.")
    lines = [("Subtotal", "$21,600.00"), ("OH&P 15%", "$3,240.00"), ("Total Change Order Amount", "$24,840.00")]
    for i, (k, v) in enumerate(lines):
        text(p, 60, 250 + 16 * i, k)
        text(p, 400, 250 + 16 * i, v)
    text(p, 60, 320, "Contract Time: increased by 5 days")
    sig_line(p, 60, 420, "Contractor Signature", True)
    sig_line(p, 320, 420, "Owner Signature", True)
    p = doc.new_page()  # attached supplier quote with its own empty acceptance line
    text(p, 60, 60, "Supplier Quote Q-8812", 12, True)
    text(p, 60, 90, "Roof deck panels, 1,200 SF ......  $14,880.00")
    sig_line(p, 60, 200, "Accepted by:", False)
    return doc, {
        "project_name": "Oakridge County Fleet Maintenance Building Reroof", "contract_number": "OC-PW-2025-17",
        "change_order_number": "2", "date": "2025-12-18", "requested_by": "Summit Roofing & Sheet Metal",
        "amount": 24840.0, "schedule_impact_days": 5, "approval_status": "approved", "needs_review": False,
    }


# --- batch 2: written after the vocabulary fixes, before any run on it --------------------------------


def ns06():
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 230, 55, "CHANGE ORDER", 16, True)
    text(p, 250, 72, "No. 5", 12, True)
    text(p, 60, 105, "Date of Issuance: April 2, 2025")
    text(p, 330, 105, "Effective Date: April 2, 2025")
    text(p, 60, 123, "Owner: Clearwater Regional Water Authority")
    text(p, 330, 123, "Owner's Contract No.: W-2287")
    text(p, 60, 141, "Project: Clearwater Intake Screen Upgrade")
    text(p, 330, 141, "Engineer's Project No.: 4471-02")
    text(p, 60, 172, "The Contract is modified as follows upon execution of this Change Order:", 10, True)
    text(p, 60, 188, "Description: Add stainless steel screen guides at intake bays 2 and 3.")
    y = 225
    for k, v in [("Original Contract Price:", "$850,000.00"),
                 ("[Increase] [Decrease] from previously approved Change Orders:", "$12,500.00"),
                 ("Contract Price prior to this Change Order:", "$862,500.00"),
                 ("[Increase] [Decrease] of this Change Order:", "$7,200.00"),
                 ("Contract Price incorporating this Change Order:", "$869,700.00")]:
        text(p, 60, y, k, 9)
        text(p, 430, y, v, 9)
        y += 16
    text(p, 60, 320, "Contract Times: Substantial Completion increased by 21 days.", 9)
    for i, (head, signed) in enumerate([("RECOMMENDED:", True), ("ACCEPTED:", True), ("APPROVED:", False)]):
        x = 60 + 170 * i
        text(p, x, 400, head, 9, True)
        sig_line(p, x, 440, "By:", signed, w=150)
    return doc, {
        "project_name": "Clearwater Intake Screen Upgrade", "contract_number": "W-2287",
        "change_order_number": "5", "date": "2025-04-02", "requested_by": None, "amount": 7200.0,
        "schedule_impact_days": 21, "approval_status": "pending", "needs_review": False,
    }


def ns07():
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 90, 50, "AMENDMENT OF SOLICITATION/MODIFICATION OF CONTRACT", 13, True)
    text(p, 60, 85, "2. AMENDMENT/MODIFICATION NO.  P00004", 9)
    text(p, 330, 85, "3. EFFECTIVE DATE  08/15/2024", 9)
    text(p, 60, 103, "6. ISSUED BY  USACE Kansas City District", 9)
    text(p, 60, 121, "10A. MODIFICATION OF CONTRACT/ORDER NO.  W912DQ-23-C-4011", 9)
    text(p, 60, 150, "14. DESCRIPTION OF AMENDMENT/MODIFICATION", 9, True)
    body = ["Project: Fort Leavenworth Barracks Roof Repair",
            "Add replacement of deteriorated roof insulation at Building 412.",
            "The total contract price is increased by $43,118.00 from $1,902,400.00 to $1,945,518.00.",
            "The period of performance is extended by 30 calendar days."]
    for i, line in enumerate(body):
        text(p, 60, 168 + 15 * i, line, 9)
    sig_line(p, 60, 330, "15B. CONTRACTOR (Signature of person authorized to sign)", True, w=220)
    sig_line(p, 320, 330, "16B. UNITED STATES OF AMERICA (Signature of Contracting Officer)", True, w=230)
    return doc, {
        "project_name": "Fort Leavenworth Barracks Roof Repair", "contract_number": "W912DQ-23-C-4011",
        "change_order_number": "P00004", "date": "2024-08-15", "requested_by": "USACE Kansas City District",
        "amount": 43118.0, "schedule_impact_days": 30, "approval_status": "approved", "needs_review": False,
    }


def ns08():
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 150, 55, "DEPARTMENT OF TRANSPORTATION - FIELD CHANGE ORDER", 12, True)
    text(p, 60, 90, "Contract No. 2024-117")
    text(p, 330, 90, "Federal Aid No. STP-0042(19)")
    text(p, 60, 108, "Project Name: Route 9 Resurfacing, Phase 2")
    text(p, 60, 126, "Change Order No. 3")
    text(p, 330, 126, "Date: 5/7/2024")
    text(p, 60, 144, "Ordered by: District Engineer")
    text(p, 60, 175, "Item", 9, True); text(p, 110, 175, "Description", 9, True); text(p, 430, 175, "Amount", 9, True)
    text(p, 60, 191, "0402", 9); text(p, 110, 191, "Delete pavement markings, sta. 12+00 to 18+50", 9)
    text(p, 430, 191, "($2,500.00)", 9)
    text(p, 60, 220, "DEDUCT", 9, True); text(p, 430, 220, "($2,500.00)", 9)
    text(p, 60, 250, "Contract Time: decreased by 3 working days", 9)
    sig_line(p, 60, 340, "Resident Engineer", False)
    sig_line(p, 320, 340, "Contractor", False)
    return doc, {
        "project_name": "Route 9 Resurfacing, Phase 2", "contract_number": "2024-117",
        "change_order_number": "3", "date": "2024-05-07", "requested_by": "District Engineer",
        "amount": -2500.0, "schedule_impact_days": -3, "approval_status": "pending", "needs_review": False,
    }


NS09_TEXT = """INTERNAL MEMO
CHANGE ORDER #11

Job:\tMercy Clinic Tenant Improvement
Job No.\t23-418
Date:\t10-02-2025
Requested By:\tMercy Health Facilities

Work: Relocate two exam room sinks and add a floor drain in the soiled utility room.

Add:\t$3,960.00
Schedule:\t+2 days
Status:\tPending owner signature
"""


def ns09():
    return NS09_TEXT, {
        "project_name": "Mercy Clinic Tenant Improvement", "contract_number": None, "change_order_number": "11",
        "date": "2025-10-02", "requested_by": "Mercy Health Facilities", "amount": 3960.0,
        "schedule_impact_days": 2, "approval_status": "pending", "needs_review": False,
    }


def ns10():
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 220, 55, "CHANGE ORDER", 16, True)
    text(p, 60, 95, "CO No. 3")
    text(p, 330, 95, "Date: 01/22/2026")
    text(p, 60, 113, "Project Name: Hillside Elementary Playground")
    text(p, 60, 131, "Contract No.: HES-PG-09")
    text(p, 60, 149, "Contractor: Granite Peak Builders Inc.")
    text(p, 60, 180, "Description of Change:", 10, True)
    text(p, 60, 196, "Weather delay for poured-in-place surfacing; no change in cost.")
    text(p, 60, 230, "Net Change:  $0.00")
    text(p, 60, 248, "The contract time is extended by 10 days.")
    sig_line(p, 60, 340, "Owner Signature", True, w=150)
    sig_line(p, 230, 340, "Architect Signature", True, w=150)
    sig_line(p, 400, 340, "Contractor Signature", True, w=150)
    return doc, {
        "project_name": "Hillside Elementary Playground", "contract_number": "HES-PG-09",
        "change_order_number": "3", "date": "2026-01-22", "requested_by": "Granite Peak Builders Inc.",
        "amount": 0.0, "schedule_impact_days": 10, "approval_status": "approved", "needs_review": False,
    }


# --- batch 3: written after the last three fixes, before any run on it ----------------------------------


def form_rows(p, rows, y=100, x2=180):
    for i, (k, v) in enumerate(rows):
        text(p, 60, y + 18 * i, k)
        text(p, x2, y + 18 * i, v)


def ns11():
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 220, 55, "CHANGE ORDER", 16, True)
    form_rows(p, [("Change Order Number:", "8"), ("Date:", "June 12, 2025"),
                  ("Project:", "Pinecrest Library HVAC Retrofit"), ("Contract Number:", "PL-2025-03"),
                  ("Requested by:", "Pinecrest Public Library")], x2=200)
    text(p, 60, 210, "Description: Replace two failed rooftop unit curbs found during demolition.")
    form_rows(p, [("The original Contract Sum was", "$410,000.00"),
                  ("Net change by previously authorized Change Orders", "$8,300.00"),
                  ("The Contract Sum prior to this Change Order was", "$418,300.00"),
                  ("The Contract Sum will be increased by this Change Order in the amount of", "$5,640.00"),
                  ("The new Contract Sum including this Change Order will be", "$423,940.00")], y=250, x2=440)
    text(p, 60, 350, "The Contract Time will be unchanged.")
    sig_line(p, 60, 440, "ARCHITECT SIGNATURE", True, w=150)
    sig_line(p, 230, 440, "CONTRACTOR SIGNATURE", True, w=150)
    sig_line(p, 400, 440, "OWNER SIGNATURE", False, w=150)
    return doc, {
        "project_name": "Pinecrest Library HVAC Retrofit", "contract_number": "PL-2025-03",
        "change_order_number": "8", "date": "2025-06-12", "requested_by": "Pinecrest Public Library",
        "amount": 5640.0, "schedule_impact_days": 0, "approval_status": "pending", "needs_review": False,
    }


NS12_TEXT = """From: Luis Ferreira <lferreira@harborsteel.com>
Subject: CO #2 - Dock 4 Canopy

Team,

Please find the change order summary below.

Project: Westport Logistics Dock 4 Canopy
Contract #: WL-7781
Change order date: 3/18/2026
Requested by: Westport Logistics LLC

Owner deleted the gutter extension on the north side.
Credit: $1,150.00 (deduct)
No change to the contract time.

Status: awaiting contractor signature.

Luis
"""


def ns12():
    return NS12_TEXT, {
        "project_name": "Westport Logistics Dock 4 Canopy", "contract_number": "WL-7781",
        "change_order_number": "2", "date": "2026-03-18", "requested_by": "Westport Logistics LLC",
        "amount": -1150.0, "schedule_impact_days": 0, "approval_status": "pending", "needs_review": False,
    }


def ns13():
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 60, 60, "BRIGHTLINE ELECTRIC CO.", 14, True)
    text(p, 60, 100, "September 9, 2024")
    text(p, 60, 130, "Maple Grove Housing Partners")
    text(p, 60, 160, "RE: Change Order No. 14 - Maple Grove Senior Housing, Contract No. MG-2210", 10, True)
    body = ["Per your direction, the site lighting poles in parking area B are deleted from our scope.",
            "Accordingly, the contract price will be reduced by $7,425.00, and the time for completion",
            "is extended by 6 calendar days to allow for revised utility coordination."]
    for i, line in enumerate(body):
        text(p, 60, 190 + 15 * i, line)
    text(p, 60, 260, "Respectfully, Brightline Electric Co.")
    sig_line(p, 60, 360, "Accepted by Owner:", True)
    sig_line(p, 320, 360, "Contractor Signature", True)
    return doc, {
        "project_name": "Maple Grove Senior Housing", "contract_number": "MG-2210",
        "change_order_number": "14", "date": "2024-09-09", "requested_by": "Maple Grove Housing Partners",
        "amount": -7425.0, "schedule_impact_days": 6, "approval_status": "approved", "needs_review": False,
    }


def ns14():
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 200, 55, "CHANGE ORDER   CO# 21", 15, True)
    form_rows(p, [("Date:", "2025-01-30"), ("Project Name:", "Tri-County Landfill Cell 7"),
                  ("Contract No.:", "TC-LF-07"), ("Prepared by:", "Summit Engineering"),
                  ("Requested by:", "Tri-County Solid Waste Authority")], x2=170)
    text(p, 60, 210, "Description: Additional geomembrane anchor trench along the east berm.")
    form_rows(p, [("Subtotal", "$98,000.00"), ("Markup 10%", "$9,800.00"), ("Bond", "$4,800.00"),
                  ("Total Change Order Amount", "$112,600.00")], y=250, x2=400)
    text(p, 60, 340, "Time Extension: 15 calendar days")
    for i, role in enumerate(["Engineer", "Contractor", "Owner"]):
        sig_line(p, 60 + 170 * i, 440, role, False, w=150)
    return doc, {
        "project_name": "Tri-County Landfill Cell 7", "contract_number": "TC-LF-07",
        "change_order_number": "21", "date": "2025-01-30", "requested_by": "Tri-County Solid Waste Authority",
        "amount": 112600.0, "schedule_impact_days": 15, "approval_status": "pending", "needs_review": False,
    }


def ns15():
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 60, 60, "TRANSMITTAL", 14, True)
    text(p, 60, 95, "DATE: 11/02/2025")
    text(p, 60, 120, "Enclosed: signed Change Order No. 1 for your files.")
    p = doc.new_page()
    text(p, 220, 55, "CHANGE ORDER", 16, True)
    form_rows(p, [("Change Order No.:", "1"), ("Change Order Date:", "10/27/2025"),
                  ("Project Name:", "Riverbend Park Restroom"), ("Contract No.:", "RPR-001"),
                  ("Contractor:", "Oak & Stone Construction")], x2=200)
    text(p, 60, 210, "Description: Add a second hand dryer and an exterior hose bib.")
    form_rows(p, [("Amount of this Change Order:", "$2,310.00")], y=250, x2=260)
    text(p, 60, 280, "The Contract Time will be increased by 0 days.")
    sig_line(p, 60, 400, "Owner Signature", True)
    sig_line(p, 320, 400, "Contractor Signature", True)
    return doc, {
        "project_name": "Riverbend Park Restroom", "contract_number": "RPR-001", "change_order_number": "1",
        "date": "2025-10-27", "requested_by": "Oak & Stone Construction", "amount": 2310.0,
        "schedule_impact_days": 0, "approval_status": "approved", "needs_review": False,
    }


# --- batch 4: complete, some fields missing, only a few fields. Written before any run on it. -----------


def ns16():
    """Every field present and clean; all three parties signed."""
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 60, 55, "HARBOR VIEW HEALTH PARTNERS", 13, True)
    text(p, 60, 75, "Change Order Request and Authorization", 11)
    form_rows(p, [("C.O. #:", "9"), ("Issued:", "04/14/2026"), ("Project:", "Harbor View Medical Office Building"),
                  ("Contract #:", "HV-MOB-2201"), ("Initiated by:", "Harbor View Health Partners")], y=110, x2=170)
    text(p, 60, 215, "Description of Change: Relocate the MRI suite shielding wall 4 feet east per revised equipment layout.")
    form_rows(p, [("Original Contract Sum", "$3,250,000.00"), ("Previous Change Orders", "$61,200.00"),
                  ("Contract Sum prior to this Change Order", "$3,311,200.00"),
                  ("Amount of this Change Order", "$18,450.00"),
                  ("Revised Contract Sum", "$3,329,650.00")], y=250, x2=330)
    text(p, 60, 355, "The Contract Time will be increased by 5 days.")
    sig_line(p, 60, 450, "Owner Signature", True, w=150)
    sig_line(p, 230, 450, "Architect Signature", True, w=150)
    sig_line(p, 400, 450, "Contractor Signature", True, w=150)
    return doc, {
        "project_name": "Harbor View Medical Office Building", "contract_number": "HV-MOB-2201",
        "change_order_number": "9", "date": "2026-04-14", "requested_by": "Harbor View Health Partners",
        "amount": 18450.0, "schedule_impact_days": 5, "approval_status": "approved", "needs_review": False,
    }


def ns17():
    """No contract number, no requester, nothing about time: those three must come back null."""
    doc = pymupdf.open()
    p = doc.new_page()
    text(p, 220, 55, "CHANGE ORDER", 16, True)
    form_rows(p, [("Change Order No.:", "3"), ("Date:", "February 5, 2026"),
                  ("Project Name:", "Cedar Hollow Elementary Gym Floor")], x2=200)
    text(p, 60, 170, "Description: Replace water-damaged subfloor panels found under the bleachers.")
    form_rows(p, [("Change Order Amount:", "$9,870.00")], y=205, x2=220)
    sig_line(p, 60, 320, "Contractor Signature", True)
    sig_line(p, 320, 320, "Owner Signature", False)
    return doc, {
        "project_name": "Cedar Hollow Elementary Gym Floor", "contract_number": None,
        "change_order_number": "3", "date": "2026-02-05", "requested_by": None,
        "amount": 9870.0, "schedule_impact_days": None, "approval_status": "pending", "needs_review": False,
    }


NS18_TEXT = """Quick note for the file -

CO 4 for the Lakeside Clubhouse: add two GFCI outlets in the pool equipment room.
Price is $640.
"""


def ns18():
    """Only four fields exist. No date and no sign of approval, so a person should check it."""
    return NS18_TEXT, {
        "project_name": "Lakeside Clubhouse", "contract_number": None, "change_order_number": "4",
        "date": None, "requested_by": None, "amount": 640.0, "schedule_impact_days": None,
        "approval_status": None, "needs_review": True,
    }


def main() -> None:
    plan = {1: [("NS-01", ns01), ("NS-02", ns02), ("NS-03", ns03), ("NS-04", ns04), ("NS-05", ns05)],
            2: [("NS-06", ns06), ("NS-07", ns07), ("NS-08", ns08), ("NS-09", ns09), ("NS-10", ns10)],
            3: [("NS-11", ns11), ("NS-12", ns12), ("NS-13", ns13), ("NS-14", ns14), ("NS-15", ns15)],
            4: [("NS-16", ns16), ("NS-17", ns17), ("NS-18", ns18)]}
    for batch, docs in plan.items():
        out, expected_dir = BATCHES[batch]
        out.mkdir(parents=True, exist_ok=True)
        expected_dir.mkdir(parents=True, exist_ok=True)
        for name, make in docs:
            doc, expected = make()
            if isinstance(doc, str):
                (out / f"{name}.txt").write_text(doc)
            else:
                doc.save(out / f"{name}.pdf")
            (expected_dir / f"{name}.json").write_text(json.dumps(expected, indent=2) + "\n")
            print("wrote", out / name)


if __name__ == "__main__":
    main()

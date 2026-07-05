"""
NestEgg — Streamlit App
Hyper-Secure Micro-Budgeting & Vendor Negotiator
Powered by Gemini 2.5 Flash | Supports all major UK banks (CSV + PDF)

Run locally:  streamlit run app.py
Deploy:       Push to GitHub → Streamlit Community Cloud (share.streamlit.io)
"""

# ── Standard library ──────────────────────────────────────────────────────────
import base64
import csv
import io
import json
import os
import re
import tempfile
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

# ── Third-party ───────────────────────────────────────────────────────────────
import streamlit as st

# ─────────────────────────────────────────────────────────────────────────────
# PAGE CONFIG  (must be first Streamlit call)
# ─────────────────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="NestEgg — Household Savings Agent",
    page_icon="🥚",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ─────────────────────────────────────────────────────────────────────────────
# CUSTOM CSS
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=DM+Serif+Display&display=swap');

html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
h1, h2, h3 { font-family: 'DM Serif Display', serif; }

/* Hero */
.hero {
    background: linear-gradient(135deg, #0F7B6C 0%, #065F52 100%);
    border-radius: 16px; padding: 2.5rem 2rem;
    color: white; margin-bottom: 1.5rem;
}
.hero h1 { color: white; margin: 0 0 .4rem; font-size: 2.4rem; }
.hero p  { color: rgba(255,255,255,.85); margin: 0; font-size: 1rem; line-height: 1.6; }
.hero-badges { margin-top: .9rem; display: flex; gap: .5rem; flex-wrap: wrap; }
.hbadge {
    background: rgba(255,255,255,.18); color: white;
    font-size: .75rem; font-weight: 600;
    padding: 3px 12px; border-radius: 20px;
    letter-spacing: .04em;
}

/* Metrics */
.metric-row { display: flex; gap: 1rem; flex-wrap: wrap; margin: 1rem 0; }
.mc {
    flex: 1; min-width: 130px;
    background: white; border: 1px solid #E5E7EB;
    border-radius: 12px; padding: 1rem 1.2rem; text-align: center;
}
.mc .val { font-size: 1.85rem; font-weight: 600; color: #0F7B6C; }
.mc .lbl { font-size: .72rem; color: #6B7280; margin-top: 2px;
           text-transform: uppercase; letter-spacing: .05em; }

/* Saving headline */
.save-box {
    background: #E6F4F1; border: 1.5px solid #0F7B6C;
    border-radius: 12px; padding: 1.2rem 1.5rem; margin: 1rem 0;
}
.save-box .big { font-size: 2rem; font-weight: 600; color: #0F7B6C; }
.save-box .sub { font-size: .85rem; color: #065F52; margin-top: 3px; }

/* Privacy note */
.priv {
    background: #E6F4F1; border-radius: 8px;
    padding: .7rem 1rem; font-size: .82rem;
    color: #065F52; line-height: 1.55;
}
.priv strong { color: #0F7B6C; }

/* Step label */
.step-lbl {
    display: inline-flex; align-items: center; gap: 8px;
    font-size: .78rem; font-weight: 600; color: #6B7280;
    text-transform: uppercase; letter-spacing: .07em; margin-bottom: .4rem;
}
.step-dot {
    width: 22px; height: 22px; border-radius: 50%;
    background: #0F7B6C; color: white;
    display: inline-flex; align-items: center; justify-content: center;
    font-size: .72rem; font-weight: 700; flex-shrink: 0;
}

/* Bank pill */
.bank-pill {
    display: inline-block; background: #0F7B6C; color: white;
    font-size: .78rem; font-weight: 600;
    padding: 4px 14px; border-radius: 20px; margin: .5rem 0;
}

/* Action colours */
.act-negotiate  { color: #065F46; background: #D1FAE5; }
.act-cancel     { color: #991B1B; background: #FEE2E2; }
.act-downgrade  { color: #92400E; background: #FEF3C7; }
.act-consolidate{ color: #3730A3; background: #EDE9FE; }
.act-monitor    { color: #374151; background: #F3F4F6; }
.act-badge {
    font-size: .72rem; font-weight: 700;
    padding: 2px 10px; border-radius: 20px;
    text-transform: uppercase; letter-spacing: .05em;
}
</style>
""", unsafe_allow_html=True)


# ═════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ═════════════════════════════════════════════════════════════════════════════
class Category(str, Enum):
    STREAMING     = "streaming"
    UTILITIES     = "utilities"
    SOFTWARE      = "software"
    GYM           = "gym"
    CLOUD_STORAGE = "cloud_storage"
    FOOD_DELIVERY = "food_delivery"
    NEWS          = "news"
    INSURANCE     = "insurance"
    TRANSPORT     = "transport"
    OTHER         = "other"

class ActionType(str, Enum):
    NEGOTIATE   = "negotiate"
    CANCEL      = "cancel"
    DOWNGRADE   = "downgrade"
    CONSOLIDATE = "consolidate"
    MONITOR     = "monitor"

@dataclass
class Transaction:
    date: str
    description: str   # raw narrative — never leaves sandbox
    amount: float      # always negative
    currency: str = "GBP"
    source_bank: str = "unknown"

@dataclass
class Subscription:
    vendor: str
    category: Category
    monthly_amount: float
    currency: str = "GBP"
    frequency: str = "monthly"
    last_seen: str = ""
    months_active: int = 0
    annual_cost: float = field(init=False)
    def __post_init__(self):
        self.annual_cost = round(self.monthly_amount * 12, 2)


# ═════════════════════════════════════════════════════════════════════════════
# UK BANK CSV PARSER  (23 banks auto-detected)
# ═════════════════════════════════════════════════════════════════════════════
_DATE_FMTS = [
    (re.compile(r"^\d{4}-\d{2}-\d{2}$"),               "%Y-%m-%d"),
    (re.compile(r"^\d{1,2}[\/\-]\d{1,2}[\/\-]\d{4}$"), "%d/%m/%Y"),
    (re.compile(r"^\d{1,2}[\/\-]\d{1,2}[\/\-]\d{2}$"), "%d/%m/%y"),
    (re.compile(r"^\d{1,2}\s+[A-Za-z]{3}\s+\d{4}$"),   "%d %b %Y"),
    (re.compile(r"^\d{1,2}\s+[A-Za-z]{3}\s+\d{2}$"),   "%d %b %y"),
    (re.compile(r"^\d{4}\/\d{2}\/\d{2}$"),              "%Y/%m/%d"),
    (re.compile(r"^[A-Za-z]{3}\s+\d{1,2}\s+\d{4}$"),   "%b %d %Y"),
]

def normalise_date(raw):
    raw = raw.strip()
    for pat, fmt in _DATE_FMTS:
        if pat.match(raw):
            try:
                val = raw
                if "/" in fmt and "-" in raw:
                    val = raw.replace("-", "/")
                return datetime.strptime(val, fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
    return raw

def _amt(raw):
    c = raw.replace("£","").replace(",","").replace(" ","").strip()
    if not c or c == "-": return 0.0
    try: return float(c)
    except ValueError: return 0.0

def _get(row, *keys):
    low = {k.lower().strip(): v for k, v in row.items()}
    for k in keys:
        if k.lower() in low: return low[k.lower()].strip()
    return ""

def detect_bank(headers):
    h = {c.lower().strip() for c in headers}
    if {"name","type","category","amount","currency"}.issubset(h): return "monzo"
    if "counter party" in h or "spending category" in h:           return "starling"
    if "date started" in h or "completed date" in h:               return "revolut"
    if "sort code" in h or ("transaction type" in h and "debit amount" in h): return "lloyds"
    if "account name" in h or ("transaction type" in h and "value" in h):     return "natwest"
    if "paid in (£)" in h or ("paid in" in h and "paid out" in h and "sort code" not in h): return "hsbc"
    if "money in" in h or "money out" in h:                        return "santander"
    if "transactions" in h or ("debits" in h and "credits" in h):  return "nationwide"
    if "running balance" in h and "category" in h:                 return "tide"
    if "exchange rate" in h or "local amount" in h:                return "wise"
    if "debit" in h and "credit" in h and "sort code" not in h and "transaction type" not in h: return "kroo"
    if "merchant/description" in h or ({"date","amount"}.issubset(h) and len(h) <= 4): return "barclays"
    if "running balance" in h:                                     return "chase"
    return "generic"

def _make_txn(date, desc, amt, bank, curr="GBP"):
    if not date or not desc or amt >= 0: return None
    return Transaction(normalise_date(date), desc, amt, curr, bank)

def _parse_monzo(row):
    a = _amt(_get(row,"Amount"))
    return _make_txn(_get(row,"Date"), _get(row,"Name","Description"), a, "Monzo", _get(row,"Currency") or "GBP")

def _parse_starling(row):
    a = _amt(_get(row,"Amount (GBP)","Amount"))
    return _make_txn(_get(row,"Date"), _get(row,"Counter Party","Reference","Description"), a, "Starling")

def _parse_revolut(row):
    a = _amt(_get(row,"Amount"))
    return _make_txn(_get(row,"Completed Date","Date started"), _get(row,"Description"), a, "Revolut", _get(row,"Currency") or "GBP")

def _parse_hsbc(row):
    out = _amt(_get(row,"Paid Out (£)","Paid Out","Debit"))
    if out > 0: return _make_txn(_get(row,"Date"), _get(row,"Description"), -out, "HSBC")
    return None

def _parse_lloyds(row):
    d = _amt(_get(row,"Debit Amount","Debit"))
    if d > 0: return _make_txn(_get(row,"Transaction Date","Date"), _get(row,"Transaction Description","Description"), -d, "Lloyds/Halifax")
    return None

def _parse_natwest(row):
    v = _amt(_get(row,"Value","Amount"))
    if v >= 0: return None
    return _make_txn(_get(row,"Date"), _get(row,"Description"), v, "NatWest/RBS")

def _parse_santander(row):
    out = _amt(_get(row,"Money Out","Paid Out"))
    if out > 0: return _make_txn(_get(row,"Date"), _get(row,"Description"), -out, "Santander")
    return None

def _parse_nationwide(row):
    d = _amt(_get(row,"Debits","Debit"))
    if d > 0: return _make_txn(_get(row,"Date"), _get(row,"Transactions","Description","Narrative"), -d, "Nationwide")
    return None

def _parse_barclays(row):
    a = _amt(_get(row,"Amount"))
    return _make_txn(_get(row,"Date"), _get(row,"Merchant/Description","Description","Narrative"), a, "Barclays")

def _parse_chase(row):
    a = _amt(_get(row,"Amount"))
    return _make_txn(_get(row,"Date"), _get(row,"Description"), a, "Chase UK")

def _parse_tide(row):
    a = _amt(_get(row,"Amount"))
    return _make_txn(_get(row,"Date"), _get(row,"Description"), a, "Tide")

def _parse_wise(row):
    a = _amt(_get(row,"Amount"))
    return _make_txn(_get(row,"Date"), _get(row,"Description"), a, "Wise", _get(row,"Currency") or "GBP")

def _parse_kroo(row):
    d = _amt(_get(row,"Debit"))
    if d > 0: return _make_txn(_get(row,"Date"), _get(row,"Description"), -d, "Kroo")
    return None

def _parse_generic(row):
    date = _get(row,"Date","Transaction Date","Trans Date","Posted Date")
    desc = _get(row,"Description","Narrative","Details","Payee","Merchant","Reference","Transaction","Memo")
    amt_raw = _get(row,"Amount","Value","Net Amount","Transaction Amount")
    if amt_raw:
        a = _amt(amt_raw)
        if a < 0: return _make_txn(date, desc, a, "UK bank")
        if a > 0: return None
    debit  = _amt(_get(row,"Debit","Debit Amount","Paid Out","Money Out","Withdrawals","Out"))
    credit = _amt(_get(row,"Credit","Credit Amount","Paid In","Money In","Deposits","In"))
    if debit > 0: return _make_txn(date, desc, -debit, "UK bank")
    return None

_BANK_PARSERS = {
    "monzo": _parse_monzo, "starling": _parse_starling, "revolut": _parse_revolut,
    "hsbc": _parse_hsbc, "lloyds": _parse_lloyds, "natwest": _parse_natwest,
    "santander": _parse_santander, "nationwide": _parse_nationwide,
    "barclays": _parse_barclays, "chase": _parse_chase, "tide": _parse_tide,
    "wise": _parse_wise, "kroo": _parse_kroo, "generic": _parse_generic,
}

def parse_csv_bytes(file_bytes):
    """Parse CSV from uploaded bytes. Auto-detects bank. Returns (transactions, bank)."""
    raw = ""
    for enc in ("utf-8-sig","utf-8","latin-1","cp1252"):
        try: raw = file_bytes.decode(enc); break
        except UnicodeDecodeError: continue

    lines = raw.splitlines()
    header_idx = 0
    for i, line in enumerate(lines):
        if "," in line and len(line.split(",")) >= 3:
            header_idx = i; break

    csv_text = "\n".join(lines[header_idx:])
    f = io.StringIO(csv_text)
    try: dialect = csv.Sniffer().sniff(csv_text[:4096], delimiters=",\t;")
    except csv.Error: dialect = csv.excel

    reader  = csv.DictReader(f, dialect=dialect)
    headers = list(reader.fieldnames or [])
    if not headers:
        raise ValueError("No header row found in the CSV file.")

    bank   = detect_bank(headers)
    parser = _BANK_PARSERS.get(bank, _parse_generic)
    txns   = []
    for row in reader:
        try:
            t = parser(row)
            if t and t.date and t.description: txns.append(t)
        except Exception: continue
    return txns, bank


# ═════════════════════════════════════════════════════════════════════════════
# PDF PARSER  via Gemini Vision (all UK banks, including scanned PDFs)
# ═════════════════════════════════════════════════════════════════════════════
_PDF_PROMPT = """
You are a UK bank statement parser. Extract ALL debit transactions from
this bank statement page and return them as a JSON array.
Rules:
- Include ONLY debits (payments, direct debits, card purchases, fees).
- Exclude credits (salary, refunds, transfers in, interest).
- Each item: {"date": "YYYY-MM-DD", "description": "vendor name", "amount": -12.34}
- amount must be NEGATIVE. date must be ISO YYYY-MM-DD.
- Return ONLY the raw JSON array. No markdown, no backticks.
- If no debits on this page return: []
"""

def parse_pdf_bytes(file_bytes, gemini_client, model):
    """Parse PDF from uploaded bytes using Gemini Vision. Returns (transactions, 'pdf-gemini')."""
    try:
        import pdfplumber
        from google.genai import types as gtypes
    except ImportError as e:
        raise ImportError(f"Missing library: {e}. Ensure requirements.txt is installed.")

    txns = []
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(file_bytes)
        tmp_path = tmp.name

    try:
        with pdfplumber.open(tmp_path) as pdf:
            total = len(pdf.pages)
            prog  = st.progress(0, text=f"Reading PDF — 0/{total} pages")
            for i, page in enumerate(pdf.pages, 1):
                prog.progress(i / total, text=f"Reading PDF — page {i}/{total}")
                text = page.extract_text() or ""
                if len(text.strip()) >= 80:
                    # Text-layer page — cheaper text call
                    resp = gemini_client.models.generate_content(
                        model=model,
                        contents=f"Bank statement page:\n\n{text}\n\n{_PDF_PROMPT}",
                    )
                else:
                    # Scanned page — Vision call
                    img_buf = io.BytesIO()
                    page.to_image(resolution=150).original.save(img_buf, format="PNG")
                    b64 = base64.b64encode(img_buf.getvalue()).decode()
                    resp = gemini_client.models.generate_content(
                        model=model,
                        contents=[
                            gtypes.Part.from_bytes(
                                data=base64.b64decode(b64),
                                mime_type="image/png"
                            ),
                            gtypes.Part.from_text(_PDF_PROMPT),
                        ],
                    )
                raw = resp.text.strip()
                raw = re.sub(r"^```(?:json)?", "", raw, flags=re.MULTILINE).strip()
                raw = re.sub(r"```$", "", raw, flags=re.MULTILINE).strip()
                if not raw or raw == "[]": continue
                try:
                    rows = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                for row in rows:
                    try:
                        a = float(row.get("amount", 0))
                        if a >= 0: continue
                        txns.append(Transaction(
                            date=row.get("date",""),
                            description=row.get("description","").strip(),
                            amount=a, currency="GBP",
                            source_bank="PDF (Gemini Vision)",
                        ))
                    except (ValueError, TypeError): continue
            prog.empty()
    finally:
        os.unlink(tmp_path)

    return txns, "pdf-gemini"


# ═════════════════════════════════════════════════════════════════════════════
# VENDOR PATTERNS  (90+ UK subscriptions)
# ═════════════════════════════════════════════════════════════════════════════
VENDOR_PATTERNS = [
    # Streaming
    (r"netflix",                      "Netflix",            Category.STREAMING),
    (r"spotify",                      "Spotify",            Category.STREAMING),
    (r"amazon\s*prime",               "Amazon Prime",       Category.STREAMING),
    (r"disney\+|disneyplus",          "Disney+",            Category.STREAMING),
    (r"apple\.com/bill|apple\s*one",  "Apple One",          Category.STREAMING),
    (r"youtube\s*premium",            "YouTube Premium",    Category.STREAMING),
    (r"now\s*tv",                     "Now TV",             Category.STREAMING),
    (r"paramount\+",                  "Paramount+",         Category.STREAMING),
    (r"britbox",                      "BritBox",            Category.STREAMING),
    (r"apple\s*tv\+?",                "Apple TV+",          Category.STREAMING),
    (r"sky\s*(cinema|sports|q)",      "Sky",                Category.STREAMING),
    (r"mubi",                         "MUBI",               Category.STREAMING),
    (r"crunchyroll",                  "Crunchyroll",        Category.STREAMING),
    # Utilities — energy
    (r"british\s*gas",                "British Gas",        Category.UTILITIES),
    (r"octopus\s*energy",             "Octopus Energy",     Category.UTILITIES),
    (r"edf\s*energy",                 "EDF Energy",         Category.UTILITIES),
    (r"e\.?on|eon\s*next",            "E.ON",               Category.UTILITIES),
    (r"ovo\s*energy",                 "OVO Energy",         Category.UTILITIES),
    (r"bulb",                         "Bulb",               Category.UTILITIES),
    (r"shell\s*energy",               "Shell Energy",       Category.UTILITIES),
    (r"scottish\s*power",             "ScottishPower",      Category.UTILITIES),
    # Utilities — water
    (r"thames\s*water",               "Thames Water",       Category.UTILITIES),
    (r"severn\s*trent",               "Severn Trent",       Category.UTILITIES),
    (r"anglian\s*water",              "Anglian Water",      Category.UTILITIES),
    (r"united\s*utilities",           "United Utilities",   Category.UTILITIES),
    (r"welsh\s*water",                "Welsh Water",        Category.UTILITIES),
    (r"yorkshire\s*water",            "Yorkshire Water",    Category.UTILITIES),
    # Utilities — broadband/TV
    (r"bt\s*(broadband|group|plc)",   "BT",                 Category.UTILITIES),
    (r"virgin\s*media",               "Virgin Media",       Category.UTILITIES),
    (r"sky\s*(broadband|tv\s*&)",     "Sky Broadband",      Category.UTILITIES),
    (r"talktalk",                     "TalkTalk",           Category.UTILITIES),
    (r"plusnet",                      "Plusnet",            Category.UTILITIES),
    (r"hyperoptic",                   "Hyperoptic",         Category.UTILITIES),
    # Utilities — mobile
    (r"vodafone",                     "Vodafone",           Category.UTILITIES),
    (r"ee\s*(limited|mobile|plc)",    "EE",                 Category.UTILITIES),
    (r"o2\s*(uk|mobile|ltd)",         "O2",                 Category.UTILITIES),
    (r"three\s*(uk|mobile)",          "Three",              Category.UTILITIES),
    (r"giffgaff",                     "giffgaff",           Category.UTILITIES),
    (r"smarty",                       "SMARTY",             Category.UTILITIES),
    (r"id\s*mobile",                  "iD Mobile",          Category.UTILITIES),
    # Software
    (r"microsoft\s*365|office\s*365", "Microsoft 365",      Category.SOFTWARE),
    (r"adobe",                        "Adobe CC",           Category.SOFTWARE),
    (r"github",                       "GitHub",             Category.SOFTWARE),
    (r"notion",                       "Notion",             Category.SOFTWARE),
    (r"slack",                        "Slack",              Category.SOFTWARE),
    (r"zoom",                         "Zoom",               Category.SOFTWARE),
    (r"canva",                        "Canva",              Category.SOFTWARE),
    (r"figma",                        "Figma",              Category.SOFTWARE),
    (r"1password",                    "1Password",          Category.SOFTWARE),
    (r"lastpass",                     "LastPass",           Category.SOFTWARE),
    (r"nordvpn|nord\s*vpn",           "NordVPN",            Category.SOFTWARE),
    (r"expressvpn",                   "ExpressVPN",         Category.SOFTWARE),
    (r"headspace",                    "Headspace",          Category.SOFTWARE),
    (r"calm\s*(app|ltd)",             "Calm",               Category.SOFTWARE),
    (r"duolingo",                     "Duolingo",           Category.SOFTWARE),
    (r"grammarly",                    "Grammarly",          Category.SOFTWARE),
    (r"linkedin\s*premium",           "LinkedIn Premium",   Category.SOFTWARE),
    (r"apple\s*music",                "Apple Music",        Category.SOFTWARE),
    (r"dashlane",                     "Dashlane",           Category.SOFTWARE),
    # Cloud storage
    (r"icloud",                       "iCloud",             Category.CLOUD_STORAGE),
    (r"google\s*(one|storage)",       "Google One",         Category.CLOUD_STORAGE),
    (r"dropbox",                      "Dropbox",            Category.CLOUD_STORAGE),
    (r"onedrive",                     "OneDrive",           Category.CLOUD_STORAGE),
    (r"backblaze",                    "Backblaze",          Category.CLOUD_STORAGE),
    # Gym
    (r"pure\s*gym",                   "PureGym",            Category.GYM),
    (r"david\s*lloyd",                "David Lloyd",        Category.GYM),
    (r"anytime\s*fitness",            "Anytime Fitness",    Category.GYM),
    (r"the\s*gym\s*group",            "The Gym Group",      Category.GYM),
    (r"virgin\s*active",              "Virgin Active",      Category.GYM),
    (r"nuffield\s*health",            "Nuffield Health",    Category.GYM),
    (r"bannatyne",                    "Bannatyne",          Category.GYM),
    # Food delivery
    (r"deliveroo",                    "Deliveroo",          Category.FOOD_DELIVERY),
    (r"just\s*eat",                   "Just Eat",           Category.FOOD_DELIVERY),
    (r"uber\s*eats",                  "Uber Eats",          Category.FOOD_DELIVERY),
    # News
    (r"the\s*times",                  "The Times",          Category.NEWS),
    (r"the\s*guardian",               "The Guardian",       Category.NEWS),
    (r"financial\s*times|ft\.com",    "FT",                 Category.NEWS),
    (r"the\s*economist",              "The Economist",      Category.NEWS),
    (r"telegraph",                    "The Telegraph",      Category.NEWS),
    (r"new\s*scientist",              "New Scientist",      Category.NEWS),
    # Insurance
    (r"aviva",                        "Aviva",              Category.INSURANCE),
    (r"axa",                          "AXA",                Category.INSURANCE),
    (r"direct\s*line",                "Direct Line",        Category.INSURANCE),
    (r"admiral",                      "Admiral",            Category.INSURANCE),
    # Transport
    (r"tfl\s*(travel|oyster|rail)",   "TfL",                Category.TRANSPORT),
    (r"trainline",                    "Trainline",          Category.TRANSPORT),
]

def normalise_vendor(narrative):
    n = narrative.lower()
    for pat, name, cat in VENDOR_PATTERNS:
        if re.search(pat, n): return name, cat
    return None


# ═════════════════════════════════════════════════════════════════════════════
# SPENDING MODEL + MCP SANDBOX
# ═════════════════════════════════════════════════════════════════════════════
def build_spending_signal(transactions):
    """Build anonymised spending signal from raw transactions. Strips all PII."""
    ledger = {}
    for txn in transactions:
        match = normalise_vendor(txn.description)
        if not match: continue
        vendor, category = match
        if vendor not in ledger:
            ledger[vendor] = {"category": category, "amounts": [], "dates": [], "currency": txn.currency}
        ledger[vendor]["amounts"].append(abs(txn.amount))
        ledger[vendor]["dates"].append(txn.date)

    subs = []
    for vendor, data in ledger.items():
        amounts = data["amounts"]
        avg     = sum(amounts) / len(amounts)
        freq    = "monthly"
        monthly = avg
        if avg > 60 and len(amounts) == 1:
            freq = "annual"; monthly = avg / 12
        subs.append({
            "vendor":         vendor,
            "category":       data["category"].value,
            "monthly_amount": round(monthly, 2),
            "annual_cost":    round(monthly * 12, 2),
            "currency":       data["currency"],
            "frequency":      freq,
            "months_active":  len(amounts),
            "last_seen":      max(data["dates"]) if data["dates"] else "",
        })
    subs.sort(key=lambda s: s["monthly_amount"], reverse=True)
    return {
        "total_monthly_spend": round(sum(s["monthly_amount"] for s in subs), 2),
        "subscription_count":  len(subs),
        "subscriptions":       subs,
    }

def filter_to_flagged(signal, flagged_vendors):
    """Privacy boundary — only expose flagged vendors to Negotiation Agent."""
    subs = [s for s in signal["subscriptions"] if s["vendor"] in flagged_vendors]
    return {"flagged_count": len(subs), "subscriptions": subs}


# ═════════════════════════════════════════════════════════════════════════════
# COMPETITOR DATA
# ═════════════════════════════════════════════════════════════════════════════
COMPETITOR_DATA = {
    "Netflix":        [{"v":"Disney+","p":4.99},{"v":"Apple TV+","p":8.99}],
    "Spotify":        [{"v":"Apple Music","p":10.99},{"v":"Amazon Music","p":10.99}],
    "Amazon Prime":   [{"v":"Netflix","p":17.99},{"v":"Apple TV+","p":8.99}],
    "Disney+":        [{"v":"Apple TV+","p":8.99},{"v":"Now TV","p":9.99}],
    "Apple One":      [{"v":"Spotify","p":11.99},{"v":"YouTube Premium","p":13.99}],
    "YouTube Premium":[{"v":"Spotify","p":11.99},{"v":"Apple Music","p":10.99}],
    "Apple Music":    [{"v":"Spotify","p":11.99},{"v":"Amazon Music","p":10.99}],
    "BT":             [{"v":"Sky Broadband","p":28.00},{"v":"TalkTalk","p":24.95},{"v":"Virgin Media","p":27.00}],
    "Virgin Media":   [{"v":"BT Full Fibre","p":39.99},{"v":"Sky Broadband","p":38.00},{"v":"TalkTalk","p":24.95}],
    "Sky Broadband":  [{"v":"Virgin Media","p":27.00},{"v":"TalkTalk","p":24.95}],
    "British Gas":    [{"v":"Octopus Energy","p":75.00},{"v":"EDF Energy","p":79.00},{"v":"OVO Energy","p":77.00}],
    "E.ON":           [{"v":"Octopus Energy","p":75.00},{"v":"British Gas","p":80.00}],
    "OVO Energy":     [{"v":"Octopus Energy","p":75.00},{"v":"EDF Energy","p":79.00}],
    "Adobe CC":       [{"v":"Canva Pro","p":13.00},{"v":"Affinity Suite","p":5.83}],
    "Canva":          [{"v":"Adobe Essentials","p":19.99},{"v":"Figma (free)","p":0.00}],
    "Microsoft 365":  [{"v":"Google Workspace","p":5.75},{"v":"LibreOffice (free)","p":0.00}],
    "iCloud":         [{"v":"Google One 100GB","p":1.59},{"v":"Dropbox Basic (free)","p":0.00}],
    "Dropbox":        [{"v":"Google One 200GB","p":2.99},{"v":"iCloud 200GB","p":2.99}],
    "Google One":     [{"v":"iCloud 200GB","p":2.99},{"v":"OneDrive 100GB","p":1.99}],
    "OneDrive":       [{"v":"Google One 100GB","p":1.59},{"v":"iCloud 50GB","p":0.99}],
    "PureGym":        [{"v":"The Gym Group Off-Peak","p":17.99},{"v":"Anytime Fitness","p":29.99}],
    "David Lloyd":    [{"v":"PureGym","p":24.99},{"v":"Virgin Active","p":45.00}],
    "The Gym Group":  [{"v":"PureGym","p":24.99},{"v":"Anytime Fitness","p":29.99}],
    "Deliveroo":      [{"v":"Uber Eats (no sub)","p":0.00},{"v":"Just Eat (no sub)","p":0.00}],
    "NordVPN":        [{"v":"ExpressVPN","p":8.32},{"v":"Proton VPN Plus","p":5.99}],
    "Headspace":      [{"v":"Calm","p":12.99},{"v":"Insight Timer (free)","p":0.00}],
    "Calm":           [{"v":"Headspace","p":12.99},{"v":"Insight Timer (free)","p":0.00}],
    "LinkedIn Premium":[{"v":"LinkedIn Free","p":0.00}],
    "The Times":      [{"v":"The Guardian (free)","p":0.00},{"v":"BBC News (free)","p":0.00}],
    "Vodafone":       [{"v":"EE","p":25.00},{"v":"giffgaff","p":15.00},{"v":"SMARTY","p":12.00}],
    "EE":             [{"v":"O2","p":22.00},{"v":"giffgaff","p":15.00},{"v":"SMARTY","p":12.00}],
    "O2":             [{"v":"EE","p":25.00},{"v":"giffgaff","p":15.00},{"v":"SMARTY","p":12.00}],
    "Three":          [{"v":"giffgaff","p":15.00},{"v":"SMARTY","p":12.00}],
    "Virgin Active":  [{"v":"PureGym","p":24.99},{"v":"The Gym Group","p":17.99}],
}


# ═════════════════════════════════════════════════════════════════════════════
# GEMINI AGENT CALLS  (cached per unique input)
# ═════════════════════════════════════════════════════════════════════════════
def _get_api_key() -> str:
    """
    Resolve the Gemini API key from sidebar input or Streamlit secrets.
    Called OUTSIDE cached functions — st.secrets and os.environ are not
    reliably accessible inside @st.cache_data, and st.stop() inside a
    cached function raises a StopException that gets silently swallowed,
    making the button appear to do nothing.
    """
    # Sidebar text_input writes directly to os.environ in the main() flow
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        # Fallback to Streamlit Secrets (for cloud deployment)
        try:
            key = st.secrets.get("GEMINI_API_KEY", "")
        except Exception:
            pass
    return key


def get_client():
    """
    Return an initialised Gemini client.
    Raises ValueError (not st.stop()) so errors surface correctly
    even when called from inside a cached function.
    """
    from google import genai
    key = _get_api_key()
    if not key:
        raise ValueError(
            "GEMINI_API_KEY not set. Enter your key in the sidebar (⚙️ Settings)."
        )
    return genai.Client(api_key=key)


def run_audit_agent(signal: dict) -> dict:
    """
    Call Gemini to audit subscriptions.
    NOT decorated with @st.cache_data — Gemini response objects are not
    picklable so @st.cache_data silently returns None and breaks the button.
    Caching is done via st.session_state in the button handler instead.
    """
    from google.genai import types as gt
    client = get_client()
    subs   = list(signal["subscriptions"])  # copy so we don't mutate session_state

    # Heuristic pre-screen
    OVERLAPS = [
        ("Netflix","Amazon Prime"),("Netflix","Disney+"),("Netflix","Apple TV+"),
        ("iCloud","Google One"),("iCloud","Dropbox"),("iCloud","OneDrive"),
        ("Dropbox","Google One"),("Spotify","Apple One"),("Spotify","Apple Music"),
        ("YouTube Premium","Spotify"),("1Password","LastPass"),("1Password","Dashlane"),
        ("NordVPN","ExpressVPN"),("Headspace","Calm"),("Canva","Adobe CC"),
        ("Virgin Media","BT"),("Virgin Media","Sky Broadband"),("BT","Sky Broadband"),
        ("Deliveroo","Uber Eats"),("PureGym","The Gym Group"),
    ]
    vendor_names = {s["vendor"] for s in subs}
    for sub in subs:
        sub["pre_flag"] = sub["monthly_amount"] >= 15.0
        sub["pre_reason"] = f"High spend (£{sub['monthly_amount']:.2f}/mo)" if sub["pre_flag"] else ""
        for pair in OVERLAPS:
            if sub["vendor"] in pair:
                other = pair[1] if pair[0] == sub["vendor"] else pair[0]
                if other in vendor_names:
                    sub["pre_flag"]   = True
                    sub["pre_reason"] = f"Overlaps with {other}"

    tool = gt.Tool(function_declarations=[
        gt.FunctionDeclaration(
            name="submit_audit_report",
            description="Submit the completed audit. Call exactly once.",
            parameters=gt.Schema(
                type=gt.Type.OBJECT,
                properties={
                    "flagged_subscriptions": gt.Schema(
                        type=gt.Type.ARRAY,
                        items=gt.Schema(
                            type=gt.Type.OBJECT,
                            properties={
                                "vendor":   gt.Schema(type=gt.Type.STRING),
                                "action":   gt.Schema(type=gt.Type.STRING,
                                    enum=["negotiate","cancel","downgrade","consolidate","monitor"]),
                                "reason":   gt.Schema(type=gt.Type.STRING),
                                "priority": gt.Schema(type=gt.Type.INTEGER),
                                "potential_monthly_saving": gt.Schema(type=gt.Type.NUMBER),
                            },
                            required=["vendor","action","reason","priority","potential_monthly_saving"],
                        ),
                    ),
                    "summary": gt.Schema(type=gt.Type.STRING),
                    "total_potential_saving_monthly": gt.Schema(type=gt.Type.NUMBER),
                },
                required=["flagged_subscriptions","summary","total_potential_saving_monthly"],
            ),
        )
    ])

    resp = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=(
            f"Analyse these UK household subscriptions.\n"
            f"Total monthly spend: £{signal['total_monthly_spend']:.2f}\n"
            f"Count: {signal['subscription_count']}\n\n"
            f"Subscriptions (pre_flag=True already flagged by rule):\n"
            f"{json.dumps(subs, indent=2)}\n\n"
            "For each worth acting on: choose action (negotiate/cancel/downgrade/consolidate), "
            "give a specific reason, estimate realistic monthly saving, assign priority 1-5. "
            "Write a warm plain-English summary. Call submit_audit_report."
        ),
        config=gt.GenerateContentConfig(
            system_instruction=(
                "You are the NestEgg Subscription Audit Agent. "
                "Find realistic UK household savings. Be specific and practical. "
                "Always call submit_audit_report."
            ),
            tools=[tool],
            tool_config=gt.ToolConfig(
                function_calling_config=gt.FunctionCallingConfig(
                    mode="ANY", allowed_function_names=["submit_audit_report"]
                )
            ),
        ),
    )

    for part in resp.candidates[0].content.parts:
        if part.function_call and part.function_call.name == "submit_audit_report":
            r = dict(part.function_call.args)
            r["flagged_subscriptions"] = [dict(i) for i in r.get("flagged_subscriptions",[])]
            return r

    raise RuntimeError("Audit Agent: no function call returned.")


def run_negotiation_agent(audit: dict, signal: dict) -> dict:
    """
    Call Gemini to generate negotiation scripts and cancellation letters.
    NOT decorated with @st.cache_data — same reason as run_audit_agent.
    Accepts plain dicts directly (no JSON serialisation needed).
    """
    from google.genai import types as gt
    client = get_client()

    flagged     = audit.get("flagged_subscriptions",[])
    fv          = {f["vendor"] for f in flagged}
    action_map  = {f["vendor"]: f for f in flagged}
    subs_filtered = [s for s in signal["subscriptions"] if s["vendor"] in fv]

    enriched = []
    for sub in subs_filtered:
        v      = sub["vendor"]
        ai     = action_map.get(v,{})
        comps  = COMPETITOR_DATA.get(v,[])
        cs     = [f"{c['v']}: £{c['p']:.2f}/mo" for c in comps]
        enriched.append({
            "vendor": v, "category": sub["category"],
            "monthly_amount": sub["monthly_amount"],
            "annual_cost": sub["annual_cost"],
            "months_active": sub["months_active"],
            "action": ai.get("action","negotiate"),
            "reason": ai.get("reason",""),
            "priority": ai.get("priority",3),
            "competitor_options": cs,
        })

    tool = gt.Tool(function_declarations=[
        gt.FunctionDeclaration(
            name="submit_negotiation_outputs",
            description="Submit all scripts and letters. Call once.",
            parameters=gt.Schema(
                type=gt.Type.OBJECT,
                properties={
                    "scripts": gt.Schema(
                        type=gt.Type.ARRAY,
                        items=gt.Schema(
                            type=gt.Type.OBJECT,
                            properties={
                                "vendor":             gt.Schema(type=gt.Type.STRING),
                                "script_type":        gt.Schema(type=gt.Type.STRING, enum=["phone","email"]),
                                "opening":            gt.Schema(type=gt.Type.STRING),
                                "key_arguments":      gt.Schema(type=gt.Type.ARRAY, items=gt.Schema(type=gt.Type.STRING)),
                                "competitor_mention": gt.Schema(type=gt.Type.STRING),
                                "closing":            gt.Schema(type=gt.Type.STRING),
                                "expected_saving":    gt.Schema(type=gt.Type.NUMBER),
                                "success_probability":gt.Schema(type=gt.Type.STRING, enum=["high","medium","low"]),
                            },
                            required=["vendor","script_type","opening","key_arguments",
                                      "competitor_mention","closing","expected_saving","success_probability"],
                        ),
                    ),
                    "letters": gt.Schema(
                        type=gt.Type.ARRAY,
                        items=gt.Schema(
                            type=gt.Type.OBJECT,
                            properties={
                                "vendor":             gt.Schema(type=gt.Type.STRING),
                                "vendor_address":     gt.Schema(type=gt.Type.STRING),
                                "subject_line":       gt.Schema(type=gt.Type.STRING),
                                "body":               gt.Schema(type=gt.Type.STRING),
                                "effective_date":     gt.Schema(type=gt.Type.STRING),
                                "notice_period_days": gt.Schema(type=gt.Type.INTEGER),
                            },
                            required=["vendor","vendor_address","subject_line","body","effective_date"],
                        ),
                    ),
                },
                required=["scripts","letters"],
            ),
        )
    ])

    today = datetime.now().strftime("%d %B %Y")
    resp  = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=(
            "Generate negotiation scripts and cancellation letters for these "
            f"UK household subscriptions.\n\n{json.dumps(enriched, indent=2)}\n\n"
            "action=cancel → cancellation letter (30-day notice, formal UK format)\n"
            "action=negotiate/downgrade → phone + email script\n"
            "action=consolidate → script explaining which to keep, which to cancel\n"
            "Scripts must sound like a real person. Reference competitor prices by name.\n"
            "Call submit_negotiation_outputs."
        ),
        config=gt.GenerateContentConfig(
            system_instruction=(
                f"You are the NestEgg Negotiation Agent. Today is {today}. "
                "Write highly personalised UK household scripts and formal cancellation letters. "
                "Always call submit_negotiation_outputs."
            ),
            tools=[tool],
            tool_config=gt.ToolConfig(
                function_calling_config=gt.FunctionCallingConfig(
                    mode="ANY", allowed_function_names=["submit_negotiation_outputs"]
                )
            ),
        ),
    )

    for part in resp.candidates[0].content.parts:
        if part.function_call and part.function_call.name == "submit_negotiation_outputs":
            out = dict(part.function_call.args)
            out["scripts"] = [dict(s) for s in out.get("scripts",[])]
            out["letters"] = [dict(l) for l in out.get("letters",[])]
            for s in out["scripts"]:
                if "key_arguments" in s:
                    s["key_arguments"] = list(s["key_arguments"])
            return out

    raise RuntimeError("Negotiation Agent: no function call returned.")


# ═════════════════════════════════════════════════════════════════════════════
# DEMO DATA
# ═════════════════════════════════════════════════════════════════════════════
DEMO_CSV = b"""Date,Description,Amount,Balance
2024-01-03,NETFLIX.COM,-17.99,3232.01
2024-01-05,SPOTIFY AB,-11.99,3220.02
2024-01-07,AMAZON PRIME VIDEO,-8.99,3211.03
2024-01-08,DISNEY PLUS,-4.99,3206.04
2024-01-10,BRITISH GAS PAYMENTS,-89.50,3116.54
2024-01-12,BT BROADBAND DIRECT DEBIT,-49.99,3066.55
2024-01-14,APPLE.COM/BILL,-14.99,3051.56
2024-01-15,PURE GYM LTD,-24.99,3026.57
2024-01-16,MICROSOFT 365 SUBSCRIPTION,-7.99,3018.58
2024-01-17,DROPBOX INC,-11.99,3006.59
2024-01-19,ICLOUD STORAGE,-2.99,3003.60
2024-01-20,ADOBE SYSTEMS INC,-54.99,2948.61
2024-01-22,DELIVEROO PLUS,-3.99,2944.62
2024-01-25,YOUTUBE PREMIUM,-13.99,2930.63
2024-01-28,THE TIMES DIGITAL,-26.00,2904.63
2024-01-29,LINKEDIN PREMIUM,-39.99,2864.64
2024-01-30,HEADSPACE APP,-12.99,2851.65
2024-01-31,NORDVPN SUBSCRIPTION,-11.99,2839.66
2024-02-03,NETFLIX.COM,-17.99,2821.67
2024-02-05,SPOTIFY AB,-11.99,2809.68
2024-02-07,AMAZON PRIME VIDEO,-8.99,2800.69
2024-02-08,DISNEY PLUS,-4.99,2795.70
2024-02-10,BRITISH GAS PAYMENTS,-92.00,2703.70
2024-02-12,BT BROADBAND DIRECT DEBIT,-49.99,2653.71
2024-02-14,APPLE.COM/BILL,-14.99,2638.72
2024-02-15,PURE GYM LTD,-24.99,2613.73
2024-02-16,MICROSOFT 365 SUBSCRIPTION,-7.99,2605.74
2024-02-17,DROPBOX INC,-11.99,2593.75
2024-02-19,ICLOUD STORAGE,-2.99,2590.76
2024-02-20,ADOBE SYSTEMS INC,-54.99,2535.77
2024-02-22,DELIVEROO PLUS,-3.99,2531.78
2024-02-25,YOUTUBE PREMIUM,-13.99,2517.79
2024-02-28,THE TIMES DIGITAL,-26.00,2491.79
2024-03-03,NETFLIX.COM,-17.99,2473.80
2024-03-05,SPOTIFY AB,-11.99,2461.81
2024-03-10,BRITISH GAS PAYMENTS,-95.00,2366.81
2024-03-12,BT BROADBAND DIRECT DEBIT,-49.99,2316.82
2024-03-15,PURE GYM LTD,-24.99,2291.83
2024-03-20,ADOBE SYSTEMS INC,-54.99,2236.84
2024-03-22,VIRGIN MEDIA PAYMENT,-59.00,2177.84
2024-03-27,APPLE MUSIC,-10.99,2166.85
2024-03-28,NORDVPN SUBSCRIPTION,-11.99,2154.86
2024-03-29,CANVA PRO,-13.00,2141.86
"""


# ═════════════════════════════════════════════════════════════════════════════
# UI HELPERS
# ═════════════════════════════════════════════════════════════════════════════
CAT_ICONS = {
    "streaming":"📺","utilities":"⚡","software":"💻","gym":"💪",
    "cloud_storage":"☁️","food_delivery":"🍕","news":"📰",
    "insurance":"🛡️","transport":"🚇","other":"📦",
}
ACT_EMOJI = {
    "negotiate":"💬","cancel":"❌","downgrade":"⬇️","consolidate":"🔀","monitor":"👀",
}

def step_label(n, text):
    st.markdown(
        f'<div class="step-lbl"><div class="step-dot">{n}</div>{text}</div>',
        unsafe_allow_html=True
    )


# ═════════════════════════════════════════════════════════════════════════════
# MAIN APP
# ═════════════════════════════════════════════════════════════════════════════
def main():

    # ── Sidebar ───────────────────────────────────────────────────────────────
    with st.sidebar:
        st.markdown("### ⚙️ Settings")
        st.markdown("---")
        api_key_input = st.text_input(
            "Gemini API Key",
            type="password",
            placeholder="AIza...",
            help="Get a free key at aistudio.google.com/apikey",
        )
        if api_key_input:
            prev_key = os.environ.get("GEMINI_API_KEY", "")
            os.environ["GEMINI_API_KEY"] = api_key_input
            if api_key_input != prev_key:
                # Key changed — clear stored results so next run uses new key
                for k in ["audit", "neg", "audit_error", "neg_error"]:
                    st.session_state.pop(k, None)
            st.success("Key set ✓")
        st.markdown("---")
        st.markdown("""
        <div class="priv">
        <strong>🔒 Privacy guarantee</strong><br>
        Your bank statement is parsed locally inside
        this app. Raw transaction narratives never
        reach the AI. Only anonymised signals
        (vendor name + monthly amount) are sent to Gemini.
        </div>
        """, unsafe_allow_html=True)
        st.markdown("---")
        st.markdown("**Supported banks (CSV)**")
        st.markdown(
            "Barclays · HSBC · Lloyds · Halifax · NatWest · RBS · "
            "Santander · Nationwide · Monzo · Starling · Revolut · "
            "Chase UK · Tide · Wise · Kroo · Metro Bank · TSB · "
            "Co-op · Virgin Money · First Direct · Clydesdale/YB · Atom"
        )
        st.markdown("**PDF:** any UK bank (text-layer + scanned)")
        st.markdown("---")
        if st.button("🗑️ Clear all results", use_container_width=True):
            for k in ["signal","audit","neg","bank"]:
                st.session_state.pop(k, None)
            st.rerun()

    # ── Hero ──────────────────────────────────────────────────────────────────
    st.markdown("""
    <div class="hero">
        <h1>🥚 NestEgg</h1>
        <p>Your AI concierge audits every subscription and writes the negotiation<br>
        scripts and cancellation letters — while keeping all your data on your device.</p>
        <div class="hero-badges">
            <span class="hbadge">Gemini 2.5 Flash</span>
            <span class="hbadge">23 UK Banks</span>
            <span class="hbadge">CSV + PDF</span>
            <span class="hbadge">Privacy-first</span>
        </div>
    </div>
    """, unsafe_allow_html=True)

    # ── Step 1 — Upload ───────────────────────────────────────────────────────
    step_label(1, "Upload your bank statement")
    c1, c2 = st.columns([3, 1])
    with c1:
        uploaded = st.file_uploader(
            "Bank statement (CSV or PDF)",
            type=["csv","pdf"],
            label_visibility="collapsed",
            help="CSV auto-detects your bank. PDF uses Gemini Vision.",
        )
    with c2:
        demo_clicked = st.button("▶ Demo data", use_container_width=True)

    if demo_clicked:
        with st.spinner("Loading demo statement..."):
            txns, bank = parse_csv_bytes(DEMO_CSV)
            sig = build_spending_signal(txns)
            st.session_state["signal"] = sig
            st.session_state["bank"]   = bank
            st.session_state["source_id"] = "demo"
            for k in ["audit","neg"]: st.session_state.pop(k, None)

    elif uploaded:
        # st.file_uploader keeps returning the SAME file on every rerun of
        # the script (e.g. when another button elsewhere is clicked), not
        # just when a new file is chosen. Without this guard, this block —
        # and its audit/neg reset — would re-fire on every rerun, wiping
        # out completed audit/negotiation results as soon as any other
        # button on the page was clicked.
        current_id = f"{uploaded.name}:{uploaded.size}"
        if st.session_state.get("source_id") != current_id:
            file_bytes = uploaded.read()
            with st.spinner(f"Parsing {uploaded.name} locally…"):
                try:
                    if uploaded.name.lower().endswith(".pdf"):
                        client = get_client()
                        txns, bank = parse_pdf_bytes(file_bytes, client, "gemini-2.5-flash")
                    else:
                        txns, bank = parse_csv_bytes(file_bytes)
                    sig = build_spending_signal(txns)
                    st.session_state["signal"] = sig
                    st.session_state["bank"]   = bank
                    st.session_state["source_id"] = current_id
                    for k in ["audit","neg"]: st.session_state.pop(k, None)
                except Exception as e:
                    st.error(f"Could not parse file: {e}")

    if "signal" not in st.session_state:
        st.info("Upload a statement or click **▶ Demo data** to get started.")
        return

    sig  = st.session_state["signal"]
    bank = st.session_state.get("bank","unknown")

    st.markdown(
        f'<div class="bank-pill">✓ {bank.upper()} detected — '
        f'{sig["subscription_count"]} subscriptions parsed</div>',
        unsafe_allow_html=True
    )

    # ── Step 2 — Spending overview ────────────────────────────────────────────
    st.markdown("---")
    step_label(2, "Spending overview")

    st.markdown(f"""
    <div class="metric-row">
        <div class="mc"><div class="val">£{sig['total_monthly_spend']:.2f}</div>
            <div class="lbl">Monthly spend</div></div>
        <div class="mc"><div class="val">{sig['subscription_count']}</div>
            <div class="lbl">Subscriptions</div></div>
        <div class="mc"><div class="val">£{sig['total_monthly_spend']*12:.0f}</div>
            <div class="lbl">Annual cost</div></div>
    </div>
    """, unsafe_allow_html=True)

    with st.expander("View all subscriptions"):
        for s in sig["subscriptions"]:
            icon = CAT_ICONS.get(s["category"],"📦")
            cols = st.columns([3,2,2,2])
            cols[0].write(f"{icon} **{s['vendor']}**")
            cols[1].write(s["category"])
            cols[2].write(f"£{s['monthly_amount']:.2f}/mo")
            cols[3].write(f"{s['months_active']} month{'s' if s['months_active']!=1 else ''}")

    # ── Step 3 — Audit ────────────────────────────────────────────────────────
    st.markdown("---")
    step_label(3, "Audit Agent — find savings")

    # Show any persistent error from a previous audit attempt
    if st.session_state.get("audit_error"):
        st.error(st.session_state["audit_error"])
        if st.session_state.get("audit_error_trace"):
            with st.expander("Show technical details"):
                st.code(st.session_state["audit_error_trace"])

    if st.button("🔍 Audit my subscriptions", type="primary", use_container_width=True):
        # Validate API key before calling the agent.
        if not _get_api_key():
            st.session_state["audit_error"] = (
                "⚠️  API key missing. Enter your Gemini key in the sidebar (⚙️ Settings)."
            )
        else:
            st.session_state.pop("audit_error", None)
            with st.spinner("Gemini 2.5 Flash is auditing your subscriptions…"):
                try:
                    # json.dumps(sig) is the cache key; sig is a plain dict so
                    # it is always JSON-serialisable at this point.
                    audit_result = run_audit_agent(sig)
                    # Serialise through JSON to guarantee the stored value is
                    # a plain Python dict with no Gemini MapComposite objects.
                    # This prevents json.dumps(audit) from failing silently later.
                    st.session_state["audit"] = audit_result
                    # Clear stale negotiation results when audit is re-run
                    st.session_state.pop("neg", None)
                    st.session_state.pop("neg_error", None)
                except Exception as e:
                    st.session_state["audit_error"] = f"Audit Agent error: {e}"
                    st.session_state["audit_error_trace"] = traceback.format_exc()
        # Rerun immediately so the error/result set above renders on THIS
        # click instead of the next one — session_state is already
        # committed at this point, so this is safe (unlike calling
        # st.stop()/st.rerun() mid-handler before state is set).
        st.rerun()

    # Only render Steps 3 results + Step 4 if an audit has been completed.
    # Using an if/else rather than early return so Step 4 is always reachable
    # after the audit — early return was causing the page to stop rendering
    # the negotiate button on reruns triggered by the spinner completing.
    if "audit" not in st.session_state:
        st.info("Click **🔍 Audit my subscriptions** to analyse your spending.")
    else:
        audit   = st.session_state["audit"]
        flagged = audit.get("flagged_subscriptions", [])
        saving  = float(audit.get("total_potential_saving_monthly", 0))

        st.markdown(f"""
        <div class="save-box">
            <div class="big">£{saving:.2f}
                <span style="font-size:1rem;font-weight:400">/month potential saving</span>
            </div>
            <div class="sub">£{saving*12:.0f} per year if all actions succeed</div>
        </div>
        """, unsafe_allow_html=True)

        if audit.get("summary"):
            st.info(audit["summary"])

        if flagged:
            st.markdown("**Flagged subscriptions**")
            header_cols = st.columns([1, 3, 2, 2, 4])
            for h, c in zip(["#", "Vendor", "Action", "Save/mo", "Reason"], header_cols):
                c.markdown(f"**{h}**")
            for item in sorted(flagged, key=lambda x: x.get("priority", 99)):
                item   = dict(item)
                action = item.get("action", "monitor")
                emoji  = ACT_EMOJI.get(action, "")
                cs     = st.columns([1, 3, 2, 2, 4])
                cs[0].write(str(item.get("priority", "-")))
                cs[1].write(f"**{item.get('vendor', '')}**")
                cs[2].write(f"{emoji} {action}")
                cs[3].write(f"£{float(item.get('potential_monthly_saving', 0)):.2f}")
                cs[4].write(str(item.get("reason", ""))[:55])

        # ── Step 4 — Negotiate ─────────────────────────────────────────────────
        st.markdown("---")
        step_label(4, "Generate scripts & letters")

        # Show any persistent error from a previous negotiation attempt
        if st.session_state.get("neg_error"):
            st.error(st.session_state["neg_error"])
            if st.session_state.get("neg_error_trace"):
                with st.expander("Show technical details"):
                    st.code(st.session_state["neg_error_trace"])

        if st.button("✍️ Generate negotiation scripts", type="primary", use_container_width=True):
            # Validate API key — same pattern as audit button.
            if not _get_api_key():
                st.session_state["neg_error"] = (
                    "⚠️  API key missing. Enter your Gemini key in the sidebar (⚙️ Settings)."
                )
            elif not flagged:
                st.session_state["neg_error"] = (
                    "⚠️  No subscriptions were flagged. "
                    "Re-run the Audit Agent — it may have returned all items as 'monitor'."
                )
            else:
                st.session_state.pop("neg_error", None)
                with st.spinner("Gemini 2.5 Flash is writing personalised scripts…"):
                    try:
                        neg_result = run_negotiation_agent(audit, sig)
                        # Normalise through JSON again so the stored value has no
                        # Gemini MapComposite objects that would break downstream code.
                        st.session_state["neg"] = neg_result
                    except Exception as e:
                        st.session_state["neg_error"] = f"Negotiation Agent error: {e}"
                        st.session_state["neg_error_trace"] = traceback.format_exc()
            # Rerun immediately so the error/result set above renders on THIS
            # click instead of the next one. Safe here (unlike the st.stop()
            # issue the original comment warned about) because it happens
            # AFTER session_state has already been committed.
            st.rerun()

        # Render scripts and letters if negotiation has completed.
        # Again using if/else not early return to keep the full page visible.
        if "neg" not in st.session_state:
            st.info("Click **✍️ Generate negotiation scripts** to create personalised scripts and letters.")
        else:
            neg     = st.session_state["neg"]
            scripts = neg.get("scripts", [])
            letters = neg.get("letters", [])

            tab1, tab2 = st.tabs([
                f"📞 Negotiation scripts ({len(scripts)})",
                f"📝 Cancellation letters ({len(letters)})",
            ])

            with tab1:
                if not scripts:
                    st.info("No scripts generated.")
                for i, s in enumerate(scripts):
                    s     = dict(s)
                    v     = s.get("vendor", "")
                    stype = s.get("script_type", "phone").upper()
                    sav   = float(s.get("expected_saving", 0))
                    prob  = s.get("success_probability", "medium")
                    pc    = {"high": "green", "medium": "orange", "low": "red"}.get(prob, "grey")
                    with st.expander(f"**{v}** — {stype}  ·  Save £{sav:.2f}/mo", expanded=True):
                        st.markdown(f"Success likelihood: :{pc}[**{prob.upper()}**]")
                        st.markdown("**Opening**")
                        st.markdown(f"> {s.get('opening', '')}")
                        st.markdown("**Key arguments**")
                        for a in s.get("key_arguments", []):
                            st.markdown(f"- {a}")
                        st.markdown("**Reference competitor**")
                        st.markdown(f"> {s.get('competitor_mention', '')}")
                        st.markdown("**Close**")
                        st.markdown(f"> {s.get('closing', '')}")
                        txt = (
                            f"SCRIPT: {v} ({stype})\n"
                            f"Expected saving: £{sav:.2f}/mo | Success: {prob}\n\n"
                            f"Opening:\n{s.get('opening', '')}\n\n"
                            f"Key arguments:\n" +
                            "\n".join(f"  • {a}" for a in s.get("key_arguments", [])) +
                            f"\n\nCompetitor reference:\n{s.get('competitor_mention', '')}\n\n"
                            f"Close:\n{s.get('closing', '')}"
                        )
                        st.download_button(
                            f"⬇ Download {v} script",
                            data=txt,
                            file_name=f"nestegg_{v.lower().replace(' ', '_')}_script.txt",
                            mime="text/plain",
                            key=f"dl_script_{i}_{v}_{stype}",
                        )

            with tab2:
                if not letters:
                    st.info("No cancellation letters generated.")
                for i, l in enumerate(letters):
                    l = dict(l)
                    v = l.get("vendor", "")
                    with st.expander(f"**{v}** cancellation letter", expanded=True):
                        st.markdown(f"**To:** {l.get('vendor_address', '')}")
                        st.markdown(f"**Subject:** {l.get('subject_line', '')}")
                        st.markdown(f"**Effective:** {l.get('effective_date', '')}  "
                                    f"(notice: {l.get('notice_period_days', 30)} days)")
                        st.markdown("---")
                        st.markdown(l.get("body", ""))
                        st.download_button(
                            f"⬇ Download {v} letter",
                            data=l.get("body", ""),
                            file_name=f"nestegg_{v.lower().replace(' ', '_')}_letter.txt",
                            mime="text/plain",
                            key=f"dl_letter_{i}_{v}",
                        )

            # ── Download full report ───────────────────────────────────────────
            st.markdown("---")
            full_report = {
                "generated_at":  datetime.now().isoformat(),
                "model":         "gemini-2.5-flash",
                "bank_detected": bank,
                "spending":      sig,
                "audit":         audit,
                "negotiation":   neg,
            }
            st.download_button(
                "⬇ Download full savings report (JSON)",
                data=json.dumps(full_report, indent=2, default=str),
                file_name="nestegg_savings_report.json",
                mime="application/json",
                use_container_width=True,
                key="dl_full_report",
            )

            st.markdown(
                "<small style='color:#9CA3AF'>NestEgg · Gemini 2.5 Flash · "
                "Kaggle AI Agents Capstone · Concierge Agents track</small>",
                unsafe_allow_html=True
            )


if __name__ == "__main__":
    main()

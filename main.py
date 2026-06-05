import os
import re
import tempfile
from difflib import get_close_matches
from typing import Optional

import pdfplumber
from dotenv import load_dotenv
from simple_salesforce import Salesforce
from fastapi import FastAPI, File, UploadFile, Form, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

load_dotenv()

app = FastAPI(title="Fellows Applications → Salesforce")
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

SF_PE_OBJECT = os.getenv("SF_PE_OBJECT", "pmdm__ProgramEngagement__c")
SF_PE_NAME_FIELD = os.getenv("SF_PE_NAME_FIELD", "Name")


def get_sf_client() -> Salesforce:
    """Create and return an authenticated Salesforce client."""
    domain = os.getenv("SF_DOMAIN") or None
    return Salesforce(
        username=os.getenv("SF_USERNAME"),
        password=os.getenv("SF_PASSWORD"),
        security_token=os.getenv("SF_SECURITY_TOKEN"),
        domain=domain,
    )


def extract_text_from_pdf(pdf_bytes: bytes) -> str:
    """Extract raw text from a PDF using pdfplumber."""
    text_parts = []
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(pdf_bytes)
        tmp_path = tmp.name
    try:
        with pdfplumber.open(tmp_path) as pdf:
            for page in pdf.pages:
                page_text = page.extract_text()
                if page_text:
                    text_parts.append(page_text)
    finally:
        os.unlink(tmp_path)
    return "\n\n".join(text_parts)

# Mapping from extracted field label → Salesforce API field name
FIELD_MAP = {
    "Email": "Email__c",
    "Cell Phone Number": "Primary_Phone__c",
    "Home Phone Number": "Secondary_Phone__c",
    "Mailing Address": "Street_Address__c",
    "City/Town": "City__c",
    "State": "State__c",
    "ZIP": "Zip_Code__c",
    "Relationship to Care Recipient": "Relation_to_CR__c",
    "Caregiver Start Year": "What_year_start_caregiving__c",
    "Hours Per Day Caregiving": "Hours_Per_Day_Caregiving__c",
    "Organizations / Volunteering": "List_Other_Volunteering__c",
    "Current Job and Employer": "Current_Job_and_Employer__c",
    "Care Recipient Name": "CR_First_Name__c",
    "CR Years of Military Service": "CR_Years_of_Service__c",
    "CR Era of Service": "CR_Era_of_Service__c",
    "CR Type of Discharge": "CR_Type_of_D__c",
    "CR Supportive of Fellowship": "CR_supportive_of_Fellowship__c",
    "CR Comfortable Sharing Details": "CR_Comfortable_Share_Details__c",
    "CR Open to Participating in Events": "CR_Open_Participating_in_Events__c",
    "CR Nature of Injury": "CR_Nature_of_Injury__c",
    "CR Disability Rating": "CR_Disability_Rating__c",
    "Letter to Senator Dole": "Letter_to_Senator__c",
}

# Valid picklist values for relationship field
RELATIONSHIP_PICKLIST = [
    "Former spouse, partner, or significant other",
    "Friend",
    "Grandchild",
    "Mother",
    "Neighbor",
    "Nephew",
    "Other",
    "Parent",
    "Sibling",
    "Spouse Partner or Significant Other",
    "Case Manager or Social Worker",
    "Child",
    "Cousin",
    "Father",
]

HOURS_PER_DAY_PICKLIST = [
    "1-2", "2-4", "4-6", "6-8", "8-10",
    "10-12", "12-14", "14-16", "16-18", "18-20", "20-24",
    "1-9", "10-15", "16-20", "21-24",
]

def match_picklist(raw_value: str, picklist: list) -> str:
    """Match a free-text answer to the closest picklist value using fuzzy matching."""
    if not raw_value:
        return ""
    for option in picklist:
        if raw_value.strip().lower() == option.lower():
            return option
    matches = get_close_matches(raw_value.strip(), picklist, n=1, cutoff=0.4)
    return matches[0] if matches else raw_value


def _next_lines(raw_text: str, pattern: re.Pattern, max_chars: int = 500) -> str:
    """
    Find pattern in raw_text, then return text after the match up to
    max_chars or the next blank line, whichever comes first.
    Used for multi-line open-text answers.
    """
    m = pattern.search(raw_text)
    if not m:
        return ""
    after = raw_text[m.end():].lstrip("\n")
    # Stop at double newline (next question block) or max_chars
    block = re.split(r"\n\s*\n", after, maxsplit=1)[0]
    return block.strip()[:max_chars]


# Regex patterns for each field label
FIELD_PATTERNS = {
    # Contact info
    "Email": re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}"),
    "Cell Phone Number": re.compile(
        r"(?:cell|mobile|cell\s*phone)[^\d\n]*(\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4})",
        re.IGNORECASE,
    ),
    "Home Phone Number": re.compile(
        r"(?:home|home\s*phone)[^\d\n]*(\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4})",
        re.IGNORECASE,
    ),
    "Mailing Address": re.compile(
        r"(?:mailing\s*address|street\s*address)[:\s]+([^\n,]{5,80})",
        re.IGNORECASE,
    ),
    "City/Town": re.compile(
        r"(?:city(?:/town)?|town)[:\s]+([A-Za-z\s]{2,40})(?=\s*[\n,]|state|zip)",
        re.IGNORECASE,
    ),
    "State": re.compile(
        r"(?:^|\b)state[:\s]+([A-Za-z]{2,20})",
        re.IGNORECASE | re.MULTILINE,
    ),
    "ZIP": re.compile(
        r"(?:zip(?:\s*code)?)[:\s]*(\d{5}(?:-\d{4})?)",
        re.IGNORECASE,
    ),
    # Caregiver info
    "Relationship to Care Recipient": re.compile(
        r"(?:relationship\s*to\s*(?:the\s*)?care\s*recipient|relation\s*to\s*care\s*recipient)[^\n]*\n([^\n]{2,60})",
        re.IGNORECASE,
    ),
    "Caregiver Duration": re.compile(
        r"how\s*long\s*have\s*you\s*been\s*serving\s+(\d[^\n]{2,60}$)|how\s*long\s*have\s*you\s*been\s*serving[^\n]*\n([^\n]{2,80})",
        re.IGNORECASE | re.MULTILINE,
    ),
    "Hours Per Day Caregiving": re.compile(
        r"how\s*many\s*hours\s*per\s*day[^\n]*?(\d[\d\-]+)\s*$|how\s*many\s*hours\s*per\s*day[^\n]*\n([^\n]{1,40})",
        re.IGNORECASE | re.MULTILINE,
    ),
    "Organizations / Volunteering": re.compile(
        r"do\s*you\s*belong\s*to\s*or\s*volunteer[^\n]*\n"
        r"(?:(?:examples\s+include|for\s+any\s+institutions|association[,\s]|service\s+organization)[^\n]*\n)*"
        r"((?:(?!in addition to|are you employed)[^\n]{3,}\n?)+)",
        re.IGNORECASE,
    ),
    "Current Job and Employer": re.compile(
        r"in\s*addition\s*to.*?caregiver.*?employed[^\n]*\n(?:company[^\n]*\n)?(.+?)(?=\n\s*\n|\Z)",
        re.IGNORECASE | re.DOTALL,
    ),
    # Care recipient info
    "Care Recipient Name": re.compile(
        r"(?:care\s*recipient['\u2019s]*\s*name|cr\s*name|recipient['\u2019s]*\s*name)[:\s]+([^\n]{2,60})"
        r"|^Name:\s*([^\n]{2,60})",
        re.IGNORECASE | re.MULTILINE,
    ),
    "CR Years of Military Service": re.compile(
        r"years\s*served\s*in\s*the\s*military[^\n]*\n([^\n]{2,40})",
        re.IGNORECASE,
    ),
    "CR Era of Service": re.compile(
        r"era\s*of\s*service[:\s]*\n?([^\n]{2,60})",
        re.IGNORECASE,
    ),
    "CR Type of Discharge": re.compile(
        r"type\s*of\s*discharge[^\n]*?:\s*([^\n]{2,80}$)|type\s*of\s*discharge[^\n]*\n([^\n]{2,80})",
        re.IGNORECASE | re.MULTILINE,
    ),
    "CR Supportive of Fellowship": re.compile(
        r"is\s*your\s*care\s*recipient\s*supportive\s*([Yy]es|[Nn]o)|supportive\s*of\s*you\s*applying[^\n]*\n([^\n]{1,20})",
        re.IGNORECASE,
    ),
    "CR Comfortable Sharing Details": re.compile(
        r"(?:is\s*your\s*care\s*recipient\s+)?([Yy]es|[Nn]o)\s*\ncomfortable\s*with\s*you\s*sharing|comfortable\s*with\s*you\s*sharing[^\n]*\n([^\n]{1,20})",
        re.IGNORECASE,
    ),
    "CR Open to Participating in Events": re.compile(
        r"would\s*your\s*care\s*recipient\s*be\s*([Yy]es|[Nn]o)\s*\n|open\s*to\s*participating[^\n]*\n([^\n]{1,20})",
        re.IGNORECASE,
    ),
    "CR Nature of Injury": re.compile(
        r"nature\s*of\s*wounds?[^\n]*\n([^\n]{2,200})",
        re.IGNORECASE,
    ),
    "CR Disability Rating": re.compile(
        r"disability\s*rating[^\n]*\n([^\n]{2,80})",
        re.IGNORECASE,
    ),
    "Letter to Senator Dole": re.compile(
        r"(Dear\s+Senator\s+Dole\b.*?)(?=\n\s*\n\s*\n|\Z)",
        re.IGNORECASE | re.DOTALL,
    ),
}

# Fallback: generic phone pattern used if labeled match fails
PHONE_PATTERN = re.compile(r"\(?\d{3}\)?[\s.\-]?\d{3}[\s.\-]?\d{4}")

# Fields that are Yes/No answers — normalize them
YES_NO_FIELDS = {
    "CR Supportive of Fellowship",
    "CR Comfortable Sharing Details",
    "CR Open to Participating in Events",
}

def normalize_yes_no(text: str) -> str:
    t = text.strip().lower()
    if t.startswith("y") or t == "yes":
        return "Yes"
    if t.startswith("n") or t == "no":
        return "No"
    return text.strip()


def parse_duration_to_years(text: str) -> float:
    """Parse '2 years 3 months' style text into a total float of years."""
    years, months = 0.0, 0.0
    ym = re.search(r"(\d+(?:\.\d+)?)\s*year", text, re.IGNORECASE)
    mm = re.search(r"(\d+(?:\.\d+)?)\s*month", text, re.IGNORECASE)
    if ym:
        years = float(ym.group(1))
    if mm:
        months = float(mm.group(1))
    return years + (months / 12)


def extract_fields_with_regex(raw_text: str, application_year: int = None) -> dict:
    """Extract all mapped fields from PDF text using regex."""
    results = {}

    # Email — find all matches and skip the foundation's own address
    EXCLUDED_EMAILS = {"fellowsapplication@elizabethdolefoundation.org"}
    for email_match in FIELD_PATTERNS["Email"].finditer(raw_text):
        if email_match.group(0).lower() not in EXCLUDED_EMAILS:
            results["Email"] = email_match.group(0)
            break

    # Cell phone — labeled match, fallback to first phone
    m = FIELD_PATTERNS["Cell Phone Number"].search(raw_text)
    if m:
        results["Cell Phone Number"] = m.group(1)
    else:
        phones = PHONE_PATTERN.findall(raw_text)
        if phones:
            results["Cell Phone Number"] = phones[0]

    # Home phone — labeled match, fallback to second phone
    m = FIELD_PATTERNS["Home Phone Number"].search(raw_text)
    if m:
        results["Home Phone Number"] = m.group(1)
    else:
        phones = PHONE_PATTERN.findall(raw_text)
        if len(phones) > 1:
            results["Home Phone Number"] = phones[1]

    # Single-line fields
    single_line_fields = (
        "Mailing Address", "City/Town", "State", "ZIP",
        "Relationship to Care Recipient", "Caregiver Duration",
        "Hours Per Day Caregiving", "Care Recipient Name",
        "CR Years of Military Service", "CR Era of Service",
        "CR Type of Discharge",
        "CR Supportive of Fellowship", "CR Comfortable Sharing Details",
        "CR Open to Participating in Events", "CR Nature of Injury",
        "CR Disability Rating",
    )
    for field in single_line_fields:
        m = FIELD_PATTERNS[field].search(raw_text)
        if m:
            # Some patterns have 2 groups (same-line vs next-line) — use whichever matched
            val = next((g.strip() for g in m.groups() if g), None)
            if not val:
                continue
            if field in YES_NO_FIELDS:
                val = normalize_yes_no(val)
            results[field] = val


    # Letter to Senator Dole — capture from "Dear Senator Dole" onward
    m = FIELD_PATTERNS["Letter to Senator Dole"].search(raw_text)
    if m:
        results["Letter to Senator Dole"] = m.group(1).strip()

    # Current Job and Employer — DOTALL pattern, skip the question continuation line
    m = FIELD_PATTERNS["Current Job and Employer"].search(raw_text)
    if m:
        results["Current Job and Employer"] = m.group(1).strip()

    # Organizations / Volunteering — skip example text, capture answer lines
    m = FIELD_PATTERNS["Organizations / Volunteering"].search(raw_text)
    if m:
        results["Organizations / Volunteering"] = m.group(1).strip()

    # Relationship — also store raw for display
    if "Relationship to Care Recipient" in results:
        raw = results["Relationship to Care Recipient"]
        results["_raw_Relationship to Care Recipient"] = raw
        results["Relationship to Care Recipient"] = match_picklist(raw, RELATIONSHIP_PICKLIST)

    # Hours per day — store raw and fuzzy-match to picklist
    if "Hours Per Day Caregiving" in results:
        raw = results["Hours Per Day Caregiving"]
        results["_raw_Hours Per Day Caregiving"] = raw
        results["Hours Per Day Caregiving"] = match_picklist(raw, HOURS_PER_DAY_PICKLIST)

    # Caregiver duration → calculate start year
    if "Caregiver Duration" in results:
        raw_duration = results.pop("Caregiver Duration")
        results["_raw_Caregiver Start Year"] = raw_duration
        if application_year:
            start_year = round(application_year - parse_duration_to_years(raw_duration))
            results["Caregiver Start Year"] = str(start_year)

    return results


def get_salesforce_pe_fields(sf: Salesforce) -> list[dict]:
    """Return a list of updateable fields on the Program Engagement object."""
    describe = getattr(sf, SF_PE_OBJECT).describe()
    return [
        {"name": f["name"], "label": f["label"], "type": f["type"]}
        for f in describe["fields"]
        if f["updateable"] and f["type"] not in ("id", "reference", "masterrecord")
    ]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.post("/debug-pdf", response_class=JSONResponse)
async def debug_pdf(file: UploadFile = File(...)):
    """Return raw PDF text and what each pattern matches — for debugging."""
    pdf_bytes = await file.read()
    raw_text = extract_text_from_pdf(pdf_bytes)
    address_lines = [l for l in raw_text.splitlines() if "address" in l.lower()]
    return JSONResponse({
        "address_lines": address_lines,
        "mailing_address_match": (lambda m: m.group(1).strip() if m else None)(FIELD_PATTERNS["Mailing Address"].search(raw_text)),
    })


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/upload", response_class=HTMLResponse)
async def upload_pdf(request: Request, file: UploadFile = File(...), application_year: int = Form(None)):
    """Accept a PDF upload, extract text, and use regex to pull out fields."""
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted.")

    pdf_bytes = await file.read()
    raw_text = extract_text_from_pdf(pdf_bytes)

    if not raw_text.strip():
        raise HTTPException(status_code=422, detail="Could not extract text from this PDF. It may be scanned/image-only.")

    extracted = extract_fields_with_regex(raw_text, application_year=application_year)

    return templates.TemplateResponse("review.html", {
        "request": request,
        "extracted": extracted,
        "filename": file.filename,
        "application_year": application_year,
        "field_map": FIELD_MAP,
        "relationship_picklist": RELATIONSHIP_PICKLIST,
        "hours_picklist": HOURS_PER_DAY_PICKLIST,
    })


@app.get("/search-records")
async def search_records(q: str):
    """Search Program Engagement records by name (SOSL)."""
    if not q or len(q) < 2:
        return JSONResponse([])
    try:
        sf = get_sf_client()
        sosl = f"FIND {{{q}}} IN NAME FIELDS RETURNING {SF_PE_OBJECT}(Id, {SF_PE_NAME_FIELD})"
        results = sf.search(sosl)
        records = results.get("searchRecords", [])
        return JSONResponse([
            {"id": r["Id"], "name": r.get(SF_PE_NAME_FIELD, r["Id"])}
            for r in records
        ])
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/sf-fields")
async def sf_fields():
    """Return the updateable fields for the Program Engagement object."""
    try:
        sf = get_sf_client()
        fields = get_salesforce_pe_fields(sf)
        return JSONResponse(fields)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/update-record")
async def update_record(request: Request):
    """
    Receive field mappings and update the Salesforce Program Engagement record.
    Body: { "record_id": "...", "fields": { "SF_Field__c": "value", ... } }
    """
    body = await request.json()
    record_id: str = body.get("record_id")
    fields: dict = body.get("fields", {})

    if not record_id or not fields:
        raise HTTPException(status_code=400, detail="record_id and fields are required.")

    try:
        sf = get_sf_client()
        getattr(sf, SF_PE_OBJECT).update(record_id, fields)
        return JSONResponse({"success": True, "record_id": record_id, "updated_fields": list(fields.keys())})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

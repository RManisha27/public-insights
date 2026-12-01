"""PPIIA - Public Policy Insight & Impact Analyzer (single-file Streamlit app)."""
import hashlib
import io
import json
import math
import os
import re
import time
from collections import Counter
 
import pandas as pd
import plotly.express as px
import requests
import streamlit as st
from bs4 import BeautifulSoup
from fpdf import FPDF
from pypdf import PdfReader
 
 
# ==================== config ====================
SECTORS = [
    "Agriculture",
    "Finance & Taxation",
    "Education",
    "Healthcare",
    "Technology & IT",
    "Environment",
    "Defence & Security",
    "Law & Justice",
    "Labour & Employment",
    "Infrastructure & Transport",
    "Energy",
    "Social Welfare",
    "Governance & Administration",
    "Other",
]
 
CHUNK_SIZE = 9000        # characters per bill section sent to the LLM
DIRECT_LIMIT = 11000     # bills shorter than this skip the map step
MATERIAL_LIMIT = 13000   # max characters of condensed notes for final prompts
QA_CHUNK_SIZE = 2500     # characters per retrieval chunk for the Q&A box
 
 
def get_secret(name: str, default: str = "") -> str:
    """Read a setting from env vars first, then Streamlit secrets."""
    value = os.environ.get(name)
    if value:
        return value.strip()
    try:
        import streamlit as st
 
        value = st.secrets.get(name, default)
    except Exception:
        value = default
    return str(value).strip() if value else default
 
# ==================== ingestion ====================
def extract_pdf_bytes(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            raise ValueError("This PDF is password protected.")
    pages = []
    for page in reader.pages:
        text = page.extract_text() or ""
        if text.strip():
            pages.append(text)
    return "\n".join(pages)
 
 
def extract_from_url(url: str) -> str:
    headers = {
        "User-Agent": "Mozilla/5.0 (PPIIA bill reader)",
        "Accept": "application/pdf,text/html;q=0.9,*/*;q=0.8",
    }
    resp = requests.get(url, headers=headers, timeout=30)
    resp.raise_for_status()
    ctype = resp.headers.get("Content-Type", "").lower()
 
    is_pdf = (
        "pdf" in ctype
        or url.lower().split("?")[0].endswith(".pdf")
        or resp.content[:4] == b"%PDF"
    )
    if is_pdf:
        return extract_pdf_bytes(resp.content)
 
    if "html" in ctype:
        soup = BeautifulSoup(resp.text, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "noscript"]):
            tag.decompose()
        text = soup.get_text("\n")
        if len(text.strip()) < 500:
            raise ValueError(
                "This page has very little readable text (portals like sansad.in "
                "load bills with JavaScript). Open the bill, copy the direct PDF "
                "link, or download and upload the PDF."
            )
        return text
 
    raise ValueError(f"Unsupported content type: {ctype or 'unknown'}")
 
# ==================== preprocess ====================
BILL_KEYWORDS = [
    "bill", "act", "parliament", "lok sabha", "rajya sabha",
    "statement of objects", "introduced", "passed", "minister",
    "section", "clause", "amend",
]
 
 
def is_valid_bill(text: str) -> bool:
    low = text.lower()
    hits = sum(1 for k in BILL_KEYWORDS if k in low)
    return len(text) > 500 and hits >= 4
 
 
def clean_text(text: str) -> str:
    text = text.replace("\r", "\n")
    text = re.sub(r"-\n(?=[a-z])", "", text)          # join hyphenated words
    text = re.sub(r"(?m)^\s*\d{1,3}\s*$", "", text)    # lone page numbers
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
 
 
_ACT_RE = re.compile(
    r"\b([A-Z][\w\-&'\(\)]*(?:\s+(?:[A-Z][\w\-&'\(\)]*|of|and|the|for|on|to|in)){0,9}"
    r"\s+Act),?\s+((?:18|19|20)\d{2})\b"
)
_LEADING_JUNK = {"in", "the", "under", "of", "by", "to", "for", "and", "with",
                 "from", "as", "section", "sections", "amendment", "this", "that"}
_COMMITTEE_RE = re.compile(
    r"\b((?:Standing|Joint|Select|Parliamentary)\s+Committee[^.\n]{0,60})")
_TITLE_RE = re.compile(
    r"((?:THE\s+)?[A-Z][A-Z\(\)&,\-\s]{3,80}?BILL,?\s*(?:19|20)\d{2})")
_BILL_NO_RE = re.compile(r"Bill\s+No\.?\s*(\d+)\s+of\s+((?:19|20)\d{2})", re.I)
 
 
def _strip_leading_junk(name: str) -> str:
    words = name.split()
    while words and words[0].lower() in _LEADING_JUNK:
        words.pop(0)
    return " ".join(words)
 
 
def extract_hints(text: str) -> dict:
    """Cheap, deterministic facts that ground the LLM and feed the chronology."""
    acts = Counter()
    for m in _ACT_RE.finditer(text):
        name = _strip_leading_junk(re.sub(r"\s+", " ", m.group(1)))
        if name.count(" ") >= 1 or name.lower().endswith("act"):
            acts[f"{name}, {m.group(2)}"] += 1
 
    title = ""
    m = _TITLE_RE.search(text[:4000])
    if m:
        title = re.sub(r"\s+", " ", m.group(1)).strip()
 
    bill_no = ""
    m = _BILL_NO_RE.search(text[:6000])
    if m:
        bill_no = f"Bill No. {m.group(1)} of {m.group(2)}"
 
    committees = []
    for m in _COMMITTEE_RE.finditer(text):
        c = re.sub(r"\s+", " ", m.group(1)).strip()
        if c not in committees:
            committees.append(c)
 
    return {
        "title_guess": title,
        "bill_no": bill_no,
        "acts": acts.most_common(15),
        "committees": committees[:5],
    }
 
 
def chunk_text(text: str, size: int = 9000, overlap: int = 300) -> list:
    """Split on line boundaries into ~size-character chunks with overlap."""
    chunks, cur, n = [], [], 0
    for line in text.split("\n"):
        if n + len(line) + 1 > size and cur:
            chunk = "\n".join(cur)
            chunks.append(chunk)
            tail = chunk[-overlap:] if overlap else ""
            cur, n = ([tail] if tail else []), len(tail)
        cur.append(line)
        n += len(line) + 1
    if cur:
        chunks.append("\n".join(cur))
    return [c for c in chunks if c.strip()]
 
 
def pick_chunks(chunks: list, max_n: int) -> list:
    """Evenly spaced chunk indexes (always includes first and last)."""
    if len(chunks) <= max_n:
        return list(range(len(chunks)))
    if max_n < 2:
        return [0]
    step = (len(chunks) - 1) / (max_n - 1)
    return sorted({round(i * step) for i in range(max_n)})
 
# ==================== llm ====================
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODELS_URL = "https://api.groq.com/openai/v1/models"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
 
 
class LLMError(Exception):
    """Raised with a readable message (status code + provider response)."""
 
 
def _models(setting: str, default: str) -> list:
    raw = get_secret(setting, default)
    return [m.strip() for m in raw.split(",") if m.strip()]
 
 
def providers() -> list:
    out = []
    groq_key = get_secret("GROQ_API_KEY")
    if groq_key:
        out.append({
            "name": "Groq", "url": GROQ_URL, "key": groq_key, "headers": {},
            "models": _models("GROQ_MODEL",
                              "llama-3.3-70b-versatile,llama-3.1-8b-instant"),
        })
    or_key = get_secret("OPENROUTER_API_KEY")
    if or_key:
        out.append({
            "name": "OpenRouter", "url": OPENROUTER_URL, "key": or_key,
            "headers": {"HTTP-Referer": "https://streamlit.app", "X-Title": "PPIIA"},
            "models": _models(
                "OPENROUTER_MODEL",
                "meta-llama/llama-3.3-70b-instruct:free,"
                "meta-llama/llama-3.3-70b-instruct"),
        })
    return out
 
 
def _retry_after(resp, default: float) -> float:
    try:
        return min(float(resp.headers.get("retry-after", default)), 30.0)
    except (TypeError, ValueError):
        return default
 
 
def _call(provider, model, messages, max_tokens, temperature, json_mode) -> str:
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    headers = {
        "Authorization": f"Bearer {provider['key']}",
        "Content-Type": "application/json",
        **provider["headers"],
    }
 
    last = "unknown error"
    for attempt in range(3):
        try:
            resp = requests.post(provider["url"], headers=headers,
                                 json=payload, timeout=120)
        except requests.RequestException as exc:
            last = f"network error: {exc}"
            time.sleep(2 * (attempt + 1))
            continue
 
        if resp.status_code == 200:
            data = resp.json()
            try:
                return data["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError):
                raise LLMError(f"unexpected response: {str(data)[:300]}")
 
        last = f"HTTP {resp.status_code}: {resp.text[:300]}"
        if resp.status_code == 400 and "response_format" in payload:
            payload.pop("response_format")      # model may not support JSON mode
            continue
        if resp.status_code in (429, 500, 502, 503, 504):
            time.sleep(_retry_after(resp, 4 * (attempt + 1)))
            continue
        break
    raise LLMError(last)
 
 
def chat(prompt, system=None, max_tokens=2500, temperature=0.1, json_mode=False):
    """Return (text, 'Provider · model'). Raises LLMError listing every failure."""
    provs = providers()
    if not provs:
        raise LLMError("No API keys found. Add GROQ_API_KEY and/or "
                       "OPENROUTER_API_KEY to Streamlit secrets.")
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
 
    errors = []
    for p in provs:
        for model in p["models"]:
            try:
                text = _call(p, model, messages, max_tokens, temperature, json_mode)
                if text.strip():
                    return text, f"{p['name']} · {model}"
                errors.append(f"{p['name']}/{model}: empty response")
            except LLMError as exc:
                errors.append(f"{p['name']}/{model}: {exc}")
    raise LLMError("All providers failed:\n" + "\n".join(errors))
 
 
def parse_json(text: str) -> dict:
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I)
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object found")
    return json.loads(t[start:end + 1])
 
 
def chat_json(prompt, system=None, max_tokens=3000):
    """Ask for JSON; on a parse failure retry once asking for shorter lists."""
    text, used = chat(prompt, system, max_tokens, json_mode=True)
    try:
        return parse_json(text), used
    except Exception:
        retry = (prompt + "\n\nIMPORTANT: your previous answer was not valid JSON "
                 "(possibly cut off). Keep every list to at most 5 short items and "
                 "return ONLY one complete JSON object.")
        text, used = chat(retry, system, max_tokens, json_mode=True)
        try:
            return parse_json(text), used
        except Exception as exc:
            raise LLMError(f"Model did not return valid JSON: {exc}")
 
 
def list_groq_models() -> list:
    key = get_secret("GROQ_API_KEY")
    if not key:
        return []
    try:
        r = requests.get(GROQ_MODELS_URL,
                         headers={"Authorization": f"Bearer {key}"}, timeout=20)
        r.raise_for_status()
        return sorted(m["id"] for m in r.json().get("data", []))
    except Exception:
        return []
 
 
def diagnose() -> list:
    """Tiny test call per configured model -> [(provider, model, status)]."""
    rows = []
    for p in providers():
        for m in p["models"]:
            try:
                _call(p, m, [{"role": "user", "content": "Reply with: OK"}],
                      10, 0, False)
                rows.append((p["name"], m, "✅ works"))
            except LLMError as exc:
                rows.append((p["name"], m, f"❌ {exc}"))
    return rows
 
# ==================== analyzer ====================
SYSTEM = (
    "You are a neutral, non-partisan public policy analyst for Indian "
    "parliamentary bills. Explain in plain English at an 8th-grade reading level. "
    "Use ONLY the supplied bill material; never invent clauses, numbers, dates or "
    "Acts. If something is not stated, write 'Not stated in the bill' or return an "
    "empty list. Present benefits and drawbacks in a balanced way."
)
 
MAP_PROMPT = (
    "Below is one part of an Indian government bill. List its key facts as at most "
    "12 short bullets: what each clause/section changes, amounts, rates, dates, "
    "penalties, who is affected, and any Acts, amendments or committees it "
    "mentions. Mention clause/section numbers when visible. Use only the text. "
    "No introduction.\n\nTEXT:\n"
)
 
CORE_INSTR = (
    "Analyse the bill material below and return ONE JSON object that matches the "
    "schema. Write for ordinary citizens. No markdown and no text outside the JSON."
)
 
CORE_SCHEMA = """{
  "title": "official short title of the bill",
  "ministry": "ministry or department that introduced it",
  "sector": "exactly ONE of: <SECTORS>",
  "secondary_sectors": ["other sectors touched"],
  "objective": "2-3 sentences: why the bill exists and what problem it addresses",
  "summary": ["10 to 20 plain-English bullets: what it means for a normal person"],
  "key_provisions": ["up to 12 main clauses/changes, with clause numbers when known"],
  "stakeholders": ["groups directly affected"],
  "positives": ["up to 8 benefits"],
  "negatives": ["up to 8 drawbacks or concerns"]
}""".replace("<SECTORS>", ", ".join(SECTORS))
 
IMPACT_INSTR = (
    "Analyse the bill material below and return ONE JSON object that matches the "
    "schema. Rules: at most 6 items per list and at most 8 industry_impact "
    "entries; chronology and related_acts may only include events/Acts that the "
    "bill text or the HINTS mention (add this bill itself as the last chronology "
    "event); forecast items are reasoned inferences, so word them with 'likely' "
    "or 'may'. No markdown and no text outside the JSON."
)
 
IMPACT_SCHEMA = """{
  "related_acts": [{"name": "", "year": "", "relation": "amends | repeals | builds on | refers to"}],
  "chronology": [{"year": "", "type": "Act | Amendment | Bill | Committee | Policy", "event": ""}],
  "impact_by_group": {
    "citizens": [], "businesses": [], "government": [],
    "industries_markets": [], "ngos": []
  },
  "industry_impact": [{"industry": "", "effect": "Benefit | Restriction | Mixed | Neutral",
                       "score": "integer from -5 (heavily restricted) to 5 (strong benefit)",
                       "reason": ""}],
  "new_opportunities": [],
  "forecast": {"short_term_0_1y": [], "medium_term_1_5y": [], "long_term_5y_plus": []},
  "risks": {
    "controversial_areas": [], "possible_public_backlash": [],
    "implementation_challenges": [], "cost_or_rights_concerns": []
  }
}"""
 
 
# ---------- helpers ----------
def _str_list(x) -> list:
    if x is None:
        return []
    if isinstance(x, str):
        return [x.strip()] if x.strip() else []
    if isinstance(x, dict):
        x = [x]
    if not isinstance(x, list):
        return []
    out = []
    for item in x:
        if isinstance(item, dict):
            item = " — ".join(str(v) for v in item.values() if v)
        item = str(item).strip()
        if item:
            out.append(item)
    return out
 
 
def _base_act(name: str) -> str:
    return re.sub(r",?\s*\d{4}$", "", name.strip()).lower()
 
 
def _normalize(core: dict, impact: dict, hints: dict) -> dict:
    out = {
        "title": str(core.get("title") or hints.get("title_guess")
                     or "Not stated in the bill"),
        "ministry": str(core.get("ministry") or "Not stated in the bill"),
        "sector": str(core.get("sector") or "Other"),
        "secondary_sectors": _str_list(core.get("secondary_sectors")),
        "objective": str(core.get("objective") or "Not stated in the bill"),
    }
    for key in ("summary", "key_provisions", "stakeholders", "positives", "negatives"):
        out[key] = _str_list(core.get(key))
 
    # related acts: LLM output + regex-detected Acts
    acts, seen = [], set()
    for a in impact.get("related_acts") or []:
        if isinstance(a, dict) and a.get("name"):
            base = _base_act(str(a["name"]))
            if base not in seen:
                seen.add(base)
                acts.append({"name": str(a["name"]), "year": str(a.get("year") or ""),
                             "relation": str(a.get("relation") or "refers to")})
    for name, _count in hints.get("acts", []):
        base = _base_act(name)
        if not any(base in s or s in base for s in seen):
            seen.add(base)
            acts.append({"name": re.sub(r",?\s*\d{4}$", "", name),
                         "year": name[-4:], "relation": "mentioned in bill text"})
    out["related_acts"] = acts
 
    out["chronology"] = [
        {"year": str(e.get("year") or ""), "type": str(e.get("type") or "Policy"),
         "event": str(e.get("event") or "")}
        for e in (impact.get("chronology") or [])
        if isinstance(e, dict) and e.get("event")
    ]
 
    groups = impact.get("impact_by_group") or {}
    out["impact_by_group"] = {
        k: _str_list(groups.get(k))
        for k in ("citizens", "businesses", "government", "industries_markets", "ngos")
    }
 
    inds = []
    for i in impact.get("industry_impact") or []:
        if not isinstance(i, dict) or not i.get("industry"):
            continue
        try:
            score = max(-5, min(5, int(float(i.get("score", 0)))))
        except (TypeError, ValueError):
            score = 0
        effect = str(i.get("effect") or "Neutral").split("|")[0].strip().title()
        inds.append({"industry": str(i["industry"]), "effect": effect,
                     "score": score, "reason": str(i.get("reason") or "")})
    out["industry_impact"] = inds
    out["new_opportunities"] = _str_list(impact.get("new_opportunities"))
 
    fc = impact.get("forecast") or {}
    out["forecast"] = {k: _str_list(fc.get(k)) for k in
                       ("short_term_0_1y", "medium_term_1_5y", "long_term_5y_plus")}
    rk = impact.get("risks") or {}
    out["risks"] = {k: _str_list(rk.get(k)) for k in
                    ("controversial_areas", "possible_public_backlash",
                     "implementation_challenges", "cost_or_rights_concerns")}
    return out
 
 
def _hint_text(hints: dict) -> str:
    lines = []
    if hints.get("title_guess"):
        lines.append(f"Title found in text: {hints['title_guess']}")
    if hints.get("bill_no"):
        lines.append(hints["bill_no"])
    if hints.get("acts"):
        lines.append("Acts mentioned: " + "; ".join(n for n, _ in hints["acts"]))
    if hints.get("committees"):
        lines.append("Committees mentioned: " + "; ".join(hints["committees"]))
    return "\n".join(lines) or "(none)"
 
 
# ---------- main pipeline ----------
def analyze_bill(text: str, max_sections: int = 8, progress=None) -> dict:
    progress = progress or (lambda msg: None)
    hints = extract_hints(text)
    chunks = chunk_text(text, CHUNK_SIZE)
    idx = pick_chunks(chunks, max_sections)
    models = []
 
    if len(text) <= DIRECT_LIMIT:
        material = text
    else:
        notes = []
        for n, i in enumerate(idx, 1):
            progress(f"Reading section {n}/{len(idx)} (of {len(chunks)} in the bill)…")
            out, used = chat(MAP_PROMPT + chunks[i], system=SYSTEM, max_tokens=900)
            models.append(used)
            notes.append(f"[Part {i + 1}/{len(chunks)}]\n{out.strip()}")
        material = "\n\n".join(notes)[:MATERIAL_LIMIT]
 
    hint_txt = _hint_text(hints)
 
    progress("Building summary, provisions and stakeholders…")
    core, used = chat_json(
        f"{CORE_INSTR}\n\nSCHEMA:\n{CORE_SCHEMA}\n\nHINTS:\n{hint_txt}\n\n"
        f"BILL MATERIAL:\n{material}", system=SYSTEM, max_tokens=3000)
    models.append(used)
 
    progress("Analysing impact, chronology and risks…")
    impact, used = chat_json(
        f"{IMPACT_INSTR}\n\nSCHEMA:\n{IMPACT_SCHEMA}\n\nHINTS:\n{hint_txt}\n\n"
        f"BILL MATERIAL:\n{material}", system=SYSTEM, max_tokens=3000)
    models.append(used)
 
    result = _normalize(core, impact, hints)
    result["_meta"] = {
        "sections_total": len(chunks),
        "sections_analysed": len(idx) if len(text) > DIRECT_LIMIT else len(chunks),
        "characters": len(text),
        "models": sorted(set(models)),
        "bill_no": hints.get("bill_no", ""),
        "committees": hints.get("committees", []),
    }
    return result
 
 
# ---------- Q&A over the bill ----------
_STOP = set("the and for are was were that this with from which shall may any such "
            "under into than then have has had not but can will its their there "
            "what when where who whom how does did".split())
 
 
def _tok(s: str) -> list:
    return [w for w in re.findall(r"[a-z0-9]{3,}", s.lower()) if w not in _STOP]
 
 
def build_qa_chunks(text: str) -> list:
    return chunk_text(text, QA_CHUNK_SIZE, overlap=150)
 
 
def retrieve(question: str, chunks: list, k: int = 4) -> list:
    q = set(_tok(question))
    if not q or not chunks:
        return chunks[:k]
    docs = [Counter(_tok(c)) for c in chunks]
    n = len(chunks)
    df = {t: sum(1 for d in docs if t in d) for t in q}
    scored = []
    for i, d in enumerate(docs):
        s = sum((1 + math.log(d[t])) * math.log(1 + n / (1 + df[t]))
                for t in q if d.get(t))
        scored.append((s, i))
    best = [i for s, i in sorted(scored, reverse=True)[:k] if s > 0]
    return [chunks[i] for i in sorted(best)] or chunks[:k]
 
 
def answer_question(question: str, qa_chunks: list, analysis: dict):
    excerpts = "\n\n---\n\n".join(retrieve(question, qa_chunks, 4))
    brief = json.dumps({k: analysis.get(k) for k in
                        ("title", "ministry", "objective", "summary")},
                       ensure_ascii=False)[:3000]
    prompt = (
        "Answer the question using ONLY the bill excerpts and the analysis below. "
        "Use simple English and mention clause/section numbers when visible. If the "
        "answer is not in them, say: 'The parts of the bill I have do not say.'\n\n"
        f"ANALYSIS:\n{brief}\n\nBILL EXCERPTS:\n{excerpts}\n\nQUESTION: {question}"
    )
    return chat(prompt, system=SYSTEM, max_tokens=900)
 
# ==================== visuals ====================
def _esc(text) -> str:
    return str(text).replace('"', "'").replace("\\", " ").replace("\n", " ")[:70]
 
 
def dependency_dot(analysis: dict) -> str:
    """Graphviz DOT: this bill -> Acts it amends/refers to."""
    lines = [
        "digraph G {",
        "rankdir=LR;",
        'node [shape=box, style="rounded,filled", fillcolor="#eef3ff", '
        'fontname="Helvetica"];',
        f'bill [label="{_esc(analysis.get("title", "This bill"))}", '
        'fillcolor="#ffe9a8"];',
    ]
    for i, act in enumerate(analysis.get("related_acts", [])[:15]):
        label = act["name"] + (f" ({act['year']})" if act.get("year") else "")
        lines.append(f'a{i} [label="{_esc(label)}"];')
        lines.append(f'bill -> a{i} [label="{_esc(act.get("relation", ""))}"];')
    lines.append("}")
    return "\n".join(lines)
 
# ==================== report ====================
_REPL = {"₹": "Rs.", "–": "-", "—": "-", "‘": "'", "’": "'",
         "“": '"', "”": '"', "•": "-", "…": "..."}
 
 
def _s(text) -> str:
    text = str(text)
    for a, b in _REPL.items():
        text = text.replace(a, b)
    return text.encode("latin-1", "replace").decode("latin-1")
 
 
class _PDF(FPDF):
    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "I", 8)
        self.cell(0, 8, _s(f"PPIIA - AI-generated summary; verify with the official "
                           f"bill text. Page {self.page_no()}"), align="C")
 
 
def build_pdf(a: dict) -> bytes:
    pdf = _PDF()
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
 
    def heading(t, size=13):
        pdf.ln(2)
        pdf.set_font("Helvetica", "B", size)
        pdf.set_text_color(20, 60, 120)
        pdf.multi_cell(0, 8, _s(t), new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)
 
    def para(t):
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(0, 5.5, _s(t), new_x="LMARGIN", new_y="NEXT")
 
    def bullets(items):
        if not items:
            para("Not stated.")
        for it in items:
            para("- " + str(it))
 
    heading(a.get("title", "Bill analysis"), 16)
    para(f"Ministry: {a.get('ministry', '')}")
    para(f"Sector: {a.get('sector', '')}")
 
    heading("Objective")
    para(a.get("objective", ""))
    heading("Summary for citizens")
    bullets(a.get("summary", []))
    heading("Key provisions")
    bullets(a.get("key_provisions", []))
    heading("Stakeholders")
    bullets(a.get("stakeholders", []))
 
    heading("Impact by group")
    for group, items in a.get("impact_by_group", {}).items():
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, _s(group.replace("_", " ").title()),
                 new_x="LMARGIN", new_y="NEXT")
        bullets(items)
 
    heading("Industry impact")
    for i in a.get("industry_impact", []):
        para(f"- {i['industry']} [{i['effect']}, {i['score']:+d}]: {i['reason']}")
    if a.get("new_opportunities"):
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, "New opportunities", new_x="LMARGIN", new_y="NEXT")
        bullets(a["new_opportunities"])
 
    heading("Impact forecast (AI inference)")
    labels = {"short_term_0_1y": "Short term (0-1 year)",
              "medium_term_1_5y": "Medium term (1-5 years)",
              "long_term_5y_plus": "Long term (>5 years)"}
    for k, label in labels.items():
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, label, new_x="LMARGIN", new_y="NEXT")
        bullets(a.get("forecast", {}).get(k, []))
 
    heading("Chronology")
    events = sorted(a.get("chronology", []), key=lambda e: e.get("year", ""))
    for e in events:
        para(f"- {e['year']} [{e['type']}] {e['event']}")
    if not events:
        para("Not stated.")
 
    heading("Positives")
    bullets(a.get("positives", []))
    heading("Risks and concerns")
    bullets(a.get("negatives", []))
    for k, items in a.get("risks", {}).items():
        if items:
            pdf.set_font("Helvetica", "B", 10)
            pdf.cell(0, 6, _s(k.replace("_", " ").title()),
                     new_x="LMARGIN", new_y="NEXT")
            bullets(items)
 
    return bytes(pdf.output())
 
# ==================== app ====================
st.set_page_config(page_title="PPIIA - Public Policy Insight & Impact Analyzer",
                   page_icon="🏛️", layout="wide")
 
st.title("🏛️ Public Policy Insight & Impact Analyzer (PPIIA)")
st.caption("Simplifying Government Bills for Every Citizen")
 
# ---------------- session state ----------------
for key, default in {"bill_text": "", "source_key": None, "analysis": None,
                     "qa_chunks": [], "chat": []}.items():
    st.session_state.setdefault(key, default)
 
# ---------------- sidebar ----------------
with st.sidebar:
    st.header("⚙️ Settings")
    max_sections = st.slider(
        "Max bill sections to analyse", 2, 20, 8,
        help="Each section is about 9,000 characters. Long bills are sampled "
             "evenly across the document. More sections = better coverage, but "
             "slower and more API usage (free tiers have rate limits).")
    st.subheader("API status")
    st.write("Groq key:", "✅" if get_secret("GROQ_API_KEY") else "❌ missing")
    st.write("OpenRouter key:", "✅" if get_secret("OPENROUTER_API_KEY") else "❌ missing")
    if st.button("🔌 Test connections"):
        with st.spinner("Testing models…"):
            for provider, model, status in diagnose():
                st.markdown(f"**{provider}** `{model}`")
                st.text(status)
            ids = list_groq_models()
            if ids:
                with st.expander("Models your Groq key can use"):
                    st.code("\n".join(ids))
 
# ---------------- input ----------------
mode = st.radio("Select input type", ["PDF Upload", "URL"], horizontal=True)
source_key, loader = None, None
 
if mode == "PDF Upload":
    uploaded = st.file_uploader("Upload Government Bill PDF", type=["pdf"])
    if uploaded:
        data = uploaded.getvalue()
        source_key = hashlib.md5(data).hexdigest()
        loader = lambda: extract_pdf_bytes(data)  # noqa: E731
else:
    url = st.text_input("Government Bill URL (direct PDF link works best)")
    if url:
        source_key = url.strip()
        loader = lambda: extract_from_url(url.strip())  # noqa: E731
 
if source_key and source_key != st.session_state.source_key:
    try:
        with st.spinner("Reading document…"):
            text = clean_text(loader())
    except Exception as exc:
        st.error(f"❌ Could not read the document: {exc}")
        st.stop()
    st.session_state.update(bill_text=text, source_key=source_key,
                            analysis=None, qa_chunks=[], chat=[])
 
text = st.session_state.bill_text
if source_key and text:
    if len(text) < 200:
        st.error("❌ Almost no text could be extracted. The PDF may be a scanned "
                 "image; it needs OCR first.")
        st.stop()
    if not is_valid_bill(text):
        st.error("❌ This does not look like a government bill.")
        st.stop()
 
    st.success("✅ Valid government bill detected")
    c1, c2 = st.columns(2)
    c1.metric("Characters extracted", f"{len(text):,}")
    c2.metric("≈ Sections of 9,000 chars", max(1, len(text) // 9000 + 1))
    with st.expander("📜 Preview extracted text"):
        st.text_area("Bill text", text[:3000], height=250)
 
    if st.button("🔍 GENERATE ANALYSIS", type="primary"):
        st.session_state.chat = []
        with st.status("Analysing bill…", expanded=True) as status:
            try:
                result = analyze_bill(text, max_sections,
                                      progress=lambda m: st.write(m))
                st.session_state.analysis = result
                st.session_state.qa_chunks = build_qa_chunks(text)
                status.update(label="Analysis complete", state="complete")
            except LLMError as exc:
                status.update(label="Analysis failed", state="error")
                st.error(f"❌ {exc}")
                st.info("Use **Test connections** in the sidebar to check your "
                        "keys and model names.")
 
 
# ---------------- rendering ----------------
def bullets(items, empty="Not stated in the bill."):
    if not items:
        st.caption(empty)
    for it in items:
        st.markdown(f"- {it}")
 
 
def year_key(event: dict):
    digits = "".join(ch for ch in event.get("year", "") if ch.isdigit())[:4]
    return int(digits) if len(digits) == 4 else 9999
 
 
ICONS = {"act": "📜", "amendment": "✏️", "bill": "🏛️", "committee": "👥", "policy": "📌"}
COLORS = {"Benefit": "#2e9e5b", "Restriction": "#d64545",
          "Mixed": "#e0a030", "Neutral": "#8a8f98"}
 
 
def render(a: dict):
    meta = a.get("_meta", {})
    st.success("✅ Analysis generated using: " + ", ".join(meta.get("models", [])))
    if meta.get("sections_analysed", 0) < meta.get("sections_total", 0):
        st.warning(f"Analysed {meta['sections_analysed']} of {meta['sections_total']} "
                   "sections (sampled evenly). Increase the slider in the sidebar for "
                   "fuller coverage.")
 
    st.header(a["title"])
    m1, m2, m3 = st.columns(3)
    m1.metric("Ministry", a["ministry"])
    m2.metric("Sector", a["sector"])
    m3.metric("Also touches", ", ".join(a["secondary_sectors"]) or "—")
 
    d1, d2, _ = st.columns([1, 1, 4])
    d1.download_button("⬇️ JSON", json.dumps(a, indent=2, ensure_ascii=False),
                       "bill_analysis.json", "application/json")
    try:
        d2.download_button("⬇️ PDF", build_pdf(a), "bill_summary.pdf",
                           "application/pdf")
    except Exception as exc:
        d2.caption(f"PDF unavailable: {exc}")
 
    tabs = st.tabs(["📝 Summary", "🧩 Provisions", "📈 Impact", "🏭 Industries",
                    "🕰️ Chronology", "⚠️ Risks", "⚖️ Pros & Cons", "🗂️ JSON"])
 
    with tabs[0]:
        st.subheader("What does the bill mean for a normal person?")
        bullets(a["summary"])
        st.subheader("Why was it introduced?")
        st.write(a["objective"])
 
    with tabs[1]:
        left, right = st.columns(2)
        with left:
            st.subheader("Key provisions")
            bullets(a["key_provisions"])
        with right:
            st.subheader("Stakeholders")
            bullets(a["stakeholders"])
 
    with tabs[2]:
        st.subheader("Who is affected, and how?")
        labels = {"citizens": "👥 Citizens", "businesses": "🏢 Businesses",
                  "government": "🏛️ Government",
                  "industries_markets": "📊 Industries / markets", "ngos": "🤝 NGOs"}
        for k, label in labels.items():
            with st.expander(label, expanded=(k == "citizens")):
                bullets(a["impact_by_group"].get(k, []))
        st.subheader("Impact forecast")
        st.caption("AI inference from the bill's provisions, not a prediction.")
        s, mdl, lng = st.columns(3)
        with s:
            st.markdown("**Short term (0–1 year)**")
            bullets(a["forecast"]["short_term_0_1y"])
        with mdl:
            st.markdown("**Medium term (1–5 years)**")
            bullets(a["forecast"]["medium_term_1_5y"])
        with lng:
            st.markdown("**Long term (>5 years)**")
            bullets(a["forecast"]["long_term_5y_plus"])
 
    with tabs[3]:
        inds = a["industry_impact"]
        if inds:
            df = pd.DataFrame(inds)
            fig = px.bar(df, x="score", y="industry", orientation="h",
                         color="effect", color_discrete_map=COLORS,
                         hover_data=["reason"], range_x=[-5, 5],
                         labels={"score": "Impact (-5 restricted … +5 benefit)",
                                 "industry": ""})
            fig.update_layout(height=60 + 50 * len(df), legend_title_text="")
            st.plotly_chart(fig, use_container_width=True)
            st.dataframe(df[["industry", "effect", "score", "reason"]],
                         use_container_width=True, hide_index=True)
        else:
            st.caption("No industry impact identified.")
        st.subheader("New business opportunities")
        bullets(a["new_opportunities"])
 
    with tabs[4]:
        st.subheader("Policy timeline")
        events = sorted(a["chronology"], key=year_key)
        if events:
            for e in events:
                icon = ICONS.get(e["type"].split("|")[0].strip().lower(), "📌")
                st.markdown(f"**{e['year'] or '—'}** · {icon} *{e['type']}* — {e['event']}")
        else:
            st.caption("No chronology could be derived from the text.")
        st.subheader("Related Acts")
        if a["related_acts"]:
            st.graphviz_chart(dependency_dot(a), use_container_width=True)
        else:
            st.caption("No related Acts detected.")
        if a["_meta"].get("committees"):
            st.markdown("**Committees mentioned:** " + "; ".join(a["_meta"]["committees"]))
 
    with tabs[5]:
        st.subheader("Risk & controversy detector")
        names = {"controversial_areas": "🔥 Controversial areas",
                 "possible_public_backlash": "📢 Possible public backlash",
                 "implementation_challenges": "🛠️ Implementation challenges",
                 "cost_or_rights_concerns": "💰 Cost / rights concerns"}
        for k, label in names.items():
            st.markdown(f"**{label}**")
            bullets(a["risks"][k])
 
    with tabs[6]:
        p, n = st.columns(2)
        with p:
            st.subheader("👍 Positives")
            bullets(a["positives"])
        with n:
            st.subheader("👎 Negatives")
            bullets(a["negatives"])
 
    with tabs[7]:
        st.json(a)
 
    st.markdown("---")
    st.subheader("💬 Ask about this bill")
    for role, msg in st.session_state.chat:
        with st.chat_message(role):
            st.write(msg)
    question = st.chat_input("Ask a question about this bill…")
    if question:
        st.session_state.chat.append(("user", question))
        with st.chat_message("user"):
            st.write(question)
        with st.chat_message("assistant"):
            with st.spinner("Searching the bill…"):
                try:
                    reply, used = answer_question(
                        question, st.session_state.qa_chunks, a)
                    reply += f"\n\n*— {used}*"
                except LLMError as exc:
                    reply = f"⚠️ {exc}"
            st.write(reply)
        st.session_state.chat.append(("assistant", reply))
 
 
if st.session_state.analysis:
    render(st.session_state.analysis)
 

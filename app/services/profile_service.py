"""Business logic for candidate profile, PII sanitization, and local CV extraction."""

import hashlib
import io
import json
import re
from pathlib import Path
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from docx import Document
from pypdf import PdfReader
from sqlmodel import Session

from app.config import get_settings
from app.daos import profile_dao
from app.models import CVBase, Profile, utc_now

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,3}\)?[\s.-]?)?\d{4,5}[\s.-]?\d{4}")
SOCIAL_URL_RE = re.compile(
    r"https?://(?:www\.)?(?:linkedin\.com|github\.com|gitlab\.com|behance\.net|linktr\.ee)[^\s)>\]]*",
    re.IGNORECASE,
)


VALID_SENIORITIES = ("estagio", "junior", "pleno", "senior", "transicao_de_carreira")
_SENIORITY_ORDER = {"estagio": 0, "transicao_de_carreira": 0, "junior": 1, "pleno": 2, "senior": 3}


VISIT_GAP_MINUTES = 30


def register_jobs_visit(session: Session, now: Optional[datetime] = None) -> Profile:
    """Registra um acesso à lista de vagas; uma pausa de mais de 30 min abre uma nova visita."""
    ts = now or utc_now()
    profile = profile_dao.get_or_create_profile(session)
    last = profile.jobs_last_visit_at
    if last is not None and ts - last > timedelta(minutes=VISIT_GAP_MINUTES):
        profile.jobs_previous_visit_at = last
    profile.jobs_last_visit_at = ts
    session.add(profile)
    session.commit()
    session.refresh(profile)
    return profile


def get_seniority_range(profile: Profile) -> tuple[str, str]:
    """Return the (min, max) seniority range, falling back to the legacy single value."""
    lo = (profile.seniority_min or "").strip()
    hi = (profile.seniority_max or "").strip()
    if lo not in VALID_SENIORITIES or hi not in VALID_SENIORITIES:
        legacy = profile.seniority if profile.seniority in VALID_SENIORITIES else "junior"
        if legacy == "transicao_de_carreira":
            return "transicao_de_carreira", "junior"
        return legacy, legacy
    if _SENIORITY_ORDER[lo] > _SENIORITY_ORDER[hi]:
        lo, hi = hi, lo
    return lo, hi


def parse_json_list(raw: str) -> List[str]:
    """Decode a JSON string list safely."""
    try:
        data = json.loads(raw or "[]")
        if isinstance(data, list):
            return [str(x).strip() for x in data if str(x).strip()]
    except Exception:
        pass
    return []


def normalize_tag_list(raw_items: List[str] | str) -> List[str]:
    """Normalize comma/newline/list tag inputs while preserving order and deduplicating."""
    if isinstance(raw_items, str):
        parts = re.split(r"[,;\n]+", raw_items)
    else:
        parts = raw_items
    seen: set[str] = set()
    cleaned: List[str] = []
    for item in parts:
        val = re.sub(r"\s+", " ", str(item)).strip()
        if not val:
            continue
        key = val.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(val)
    return cleaned


def _normalize_optional_url(raw: object) -> str:
    val = str(raw or "").strip()
    if not val:
        return ""
    if not re.match(r"^https?://", val, re.IGNORECASE):
        return f"https://{val}"
    return val


def parse_languages_list(raw: str) -> List[Dict[str, str]]:
    """Parse 'Português (Nativo), Inglês (Intermediário)' into structured items."""
    text = (raw or "").strip()
    if not text:
        return []
    items: List[Dict[str, str]] = []
    seen: set[str] = set()
    for part in re.split(r"[,;\n]+", text):
        chunk = part.strip()
        if not chunk:
            continue
        m = re.match(r"^(.+?)\s*\(([^)]+)\)\s*$", chunk)
        if m:
            lang = m.group(1).strip()
            prof = m.group(2).strip()
        elif " - " in chunk:
            lang, prof = [p.strip() for p in chunk.split(" - ", 1)]
        else:
            lang, prof = chunk, "Intermediário"
        if not lang:
            continue
        key = lang.lower()
        if key not in seen:
            seen.add(key)
            items.append({"language": lang, "proficiency": prof or "Intermediário"})
    return items


def get_profile_view_data(session: Session) -> Dict[str, Any]:
    """Return profile and latest CV formatted for templates and services."""
    profile = profile_dao.get_or_create_profile(session)
    cv = profile_dao.get_latest_cv_base(session)
    profile_cv_versions = []
    favorite_count = 0
    try:
        from app.daos import llm_dao, job_dao
        profile_cv_versions = llm_dao.list_profile_cv_versions(session)
        favorite_count = len(job_dao.list_favorite_jobs(session))
    except Exception:
        pass
    return {
        "profile": profile,
        "seniority_range": get_seniority_range(profile),
        "tags_interest": parse_json_list(profile.tags_interest_json),
        "tags_avoid": parse_json_list(profile.tags_avoid_json),
        "work_modes": parse_json_list(profile.work_modes_json),
        "accepted_locations": parse_json_list(profile.accepted_locations_json),
        "languages_list": parse_languages_list(profile.languages),
        "cv": cv,
        "profile_cv_versions": profile_cv_versions,
        "favorite_count": favorite_count,
    }


def update_profile_from_form(session: Session, form_data: Dict[str, Any]) -> Profile:
    """Validate and persist profile fields from form payload."""
    profile = profile_dao.get_or_create_profile(session)
    profile.name = str(form_data.get("name", "")).strip()
    profile.email = str(form_data.get("email", "")).strip()
    profile.phone = str(form_data.get("phone", "")).strip()
    profile.city = str(form_data.get("city", "")).strip()
    profile.state = str(form_data.get("state", "")).strip().upper()[:2]
    profile.linkedin = _normalize_optional_url(form_data.get("linkedin", ""))
    profile.github = _normalize_optional_url(form_data.get("github", ""))
    profile.portfolio = _normalize_optional_url(form_data.get("portfolio", ""))

    lo = str(form_data.get("seniority_min", "")).strip()
    hi = str(form_data.get("seniority_max", "")).strip()
    if lo not in VALID_SENIORITIES and hi not in VALID_SENIORITIES:
        legacy = str(form_data.get("seniority", "junior")).strip()
        if legacy == "transicao_de_carreira":
            lo, hi = "transicao_de_carreira", "junior"
        else:
            lo = hi = legacy
    lo = lo if lo in VALID_SENIORITIES else hi
    hi = hi if hi in VALID_SENIORITIES else lo
    if lo in VALID_SENIORITIES:
        if _SENIORITY_ORDER[lo] > _SENIORITY_ORDER[hi]:
            lo, hi = hi, lo
        profile.seniority_min, profile.seniority_max = lo, hi
        profile.seniority = lo

    if "career_context" in form_data:
        # Imported here: career_service depends on profile_service.
        from app.services import career_service

        new_context = str(form_data.get("career_context") or "").strip()[: career_service.CAREER_CONTEXT_MAX_CHARS]
        new_hash = career_service.context_hash(new_context)
        if new_hash != career_service.context_hash(profile.career_context):
            profile.career_brief_json = ""
        profile.career_context = new_context
        profile.career_brief_hash = new_hash

    profile.about_me = str(form_data.get("about_me", "")).strip()
    profile.languages = str(form_data.get("languages", "")).strip()
    salary = str(form_data.get("salary_expectation", "")).strip()
    profile.salary_expectation = salary or None

    tags_interest = normalize_tag_list(form_data.get("tags_interest", ""))
    tags_avoid = normalize_tag_list(form_data.get("tags_avoid", ""))
    work_modes = normalize_tag_list(form_data.get("work_modes", []))
    accepted_locations = normalize_tag_list(form_data.get("accepted_locations", ""))

    profile.tags_interest_json = json.dumps(tags_interest, ensure_ascii=False)
    profile.tags_avoid_json = json.dumps(tags_avoid, ensure_ascii=False)
    profile.work_modes_json = json.dumps([m.lower() for m in work_modes], ensure_ascii=False)
    profile.accepted_locations_json = json.dumps(accepted_locations, ensure_ascii=False)

    return profile_dao.save_profile(session, profile)


def sanitize_pii(text: str, profile: Optional[Profile] = None) -> str:
    """Remove personal contact data from text before sending anything to an LLM."""
    if not text:
        return ""
    cleaned = text
    if profile is not None:
        exact_values = [
            profile.name,
            profile.email,
            profile.phone,
            profile.linkedin,
            profile.github,
            profile.portfolio,
        ]
        for val in exact_values:
            val_clean = (val or "").strip()
            if len(val_clean) >= 3:
                cleaned = re.sub(re.escape(val_clean), "[CONTATO_REMOVIDO]", cleaned, flags=re.IGNORECASE)
        # Also remove individual name parts if full name has multiple tokens (e.g., first + last name)
        if profile.name:
            name_parts = [p.strip() for p in profile.name.split() if len(p.strip()) >= 4]
            for part in name_parts:
                cleaned = re.sub(rf"\b{re.escape(part)}\b", "[NOME]", cleaned, flags=re.IGNORECASE)

    cleaned = EMAIL_RE.sub("[EMAIL_REMOVIDO]", cleaned)
    cleaned = SOCIAL_URL_RE.sub("[LINK_REMOVIDO]", cleaned)
    cleaned = PHONE_RE.sub("[TELEFONE_REMOVIDO]", cleaned)
    # Remove lines that are solely contact placeholders
    lines = []
    for line in cleaned.splitlines():
        stripped = line.strip()
        if stripped and re.fullmatch(r"(?:\[(?:CONTATO_REMOVIDO|EMAIL_REMOVIDO|LINK_REMOVIDO|TELEFONE_REMOVIDO|NOME)\][\s|,;/\-•]*)+", stripped):
            continue
        lines.append(line)
    return "\n".join(lines).strip()


def build_compact_profile(profile: Profile) -> str:
    """Build a deterministic compact profile summary WITHOUT any PII/contact details."""
    tags_interest = ", ".join(parse_json_list(profile.tags_interest_json)) or "não especificado"
    tags_avoid = ", ".join(parse_json_list(profile.tags_avoid_json)) or "nenhuma"
    work_modes = ", ".join(parse_json_list(profile.work_modes_json)) or "qualquer"
    locations = ", ".join(parse_json_list(profile.accepted_locations_json)) or "Brasil"
    about = sanitize_pii(profile.about_me, profile)[:600]
    city_uf = ", ".join([p for p in [profile.city, profile.state] if p]) or "Brasil"

    sen_min, sen_max = get_seniority_range(profile)
    seniority_text = sen_min if sen_min == sen_max else f"{sen_min} a {sen_max}"
    lines = [
        f"Seniority: {seniority_text}",
        f"Region/Locations accepted: {locations} (base: {city_uf})",
        f"Work modes accepted: {work_modes}",
        f"Interest tags: {tags_interest}",
        f"Avoid tags: {tags_avoid}",
        f"Languages: {profile.languages or 'Português'}",
    ]
    if about:
        lines.append(f"Summary: {about}")
    return "\n".join(lines)


def compute_profile_hash(profile: Profile) -> str:
    """Stable hash of the compact non-PII profile used to key AI analysis cache."""
    compact = build_compact_profile(profile)
    return hashlib.sha256(compact.encode("utf-8")).hexdigest()[:16]


def _normalize_extracted_text_to_markdown(raw_text: str) -> str:
    """Convert raw extracted lines into clean readable Markdown without calling AI."""
    lines = []
    prev_blank = False
    section_headers = {
        "resumo", "objetivo", "experiência", "experiencia", "experiências",
        "formação", "formacao", "educação", "educacao", "habilidades", "skills",
        "competências", "competencias", "projetos", "certificações", "certificacoes",
        "idiomas", "sobre", "summary", "experience", "education", "projects",
    }
    for raw_line in raw_text.splitlines():
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if not line:
            if not prev_blank and lines:
                lines.append("")
                prev_blank = True
            continue
        prev_blank = False
        normalized_key = line.rstrip(":").lower()
        if normalized_key in section_headers or (line.isupper() and 3 <= len(line) <= 40):
            lines.append(f"## {line.rstrip(':').title()}")
        elif line.startswith(("•", "-", "*", "▪", "◦")):
            lines.append(f"- {line.lstrip('•-*▪◦ ').strip()}")
        else:
            lines.append(line)
    return "\n".join(lines).strip()


def extract_text_from_pdf(content: bytes) -> str:
    """Extract text from PDF bytes using pypdf."""
    reader = PdfReader(io.BytesIO(content))
    pages_text: List[str] = []
    for page in reader.pages:
        txt = page.extract_text() or ""
        if txt.strip():
            pages_text.append(txt)
    return _normalize_extracted_text_to_markdown("\n\n".join(pages_text))


def extract_text_from_docx(content: bytes) -> str:
    """Extract text and headings from DOCX bytes using python-docx."""
    doc = Document(io.BytesIO(content))
    blocks: List[str] = []
    for para in doc.paragraphs:
        txt = re.sub(r"[ \t]+", " ", para.text).strip()
        if not txt:
            continue
        style_name = (para.style.name or "").lower() if para.style else ""
        if "heading 1" in style_name or "title" in style_name:
            blocks.append(f"# {txt}")
        elif "heading" in style_name:
            blocks.append(f"## {txt}")
        elif "list" in style_name and not txt.startswith("-"):
            blocks.append(f"- {txt}")
        else:
            blocks.append(txt)
    for table in doc.tables:
        for row in table.rows:
            cells = [re.sub(r"\s+", " ", c.text).strip() for c in row.cells if c.text.strip()]
            if cells:
                blocks.append(" | ".join(cells))
    return "\n\n".join(blocks).strip()


def save_uploaded_cv(
    session: Session,
    filename: str,
    content: bytes,
    mime_type: str = "",
) -> CVBase:
    """Save uploaded PDF/DOCX file to disk, extract Markdown locally, and persist CVBase."""
    ext = Path(filename).suffix.lower()
    if ext not in {".pdf", ".docx"}:
        raise ValueError("Formato inválido. Envie um arquivo .pdf ou .docx.")
    if not content:
        raise ValueError("O arquivo enviado está vazio.")

    file_hash = hashlib.sha256(content).hexdigest()
    settings = get_settings()
    settings.uploads_path.mkdir(parents=True, exist_ok=True)
    safe_name = f"cv_base_{file_hash[:12]}{ext}"
    dest_path = settings.uploads_path / safe_name
    dest_path.write_bytes(content)

    if ext == ".pdf":
        extracted_md = extract_text_from_pdf(content)
    else:
        extracted_md = extract_text_from_docx(content)

    if not extracted_md.strip():
        extracted_md = "*(Não foi possível extrair texto automaticamente deste arquivo; cole ou edite o conteúdo do seu currículo em Markdown aqui.)*"

    cv_base = CVBase(
        original_filename=Path(filename).name,
        file_path=str(dest_path),
        mime_type=mime_type or ("application/pdf" if ext == ".pdf" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        markdown_text=extracted_md,
        file_hash=file_hash,
    )
    return profile_dao.save_cv_base(session, cv_base)


def update_cv_markdown(session: Session, markdown_text: str) -> Optional[CVBase]:
    """Update the editable Markdown text and recompute content hash."""
    cv = profile_dao.get_latest_cv_base(session)
    if cv is None:
        return None
    cleaned = markdown_text.strip()
    cv.markdown_text = cleaned
    cv.file_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
    return profile_dao.save_cv_base(session, cv)


def build_contact_header(profile: Profile) -> str:
    """Format candidate contact header locally from profile (never via AI)."""
    name = profile.name.strip() or "Candidato(a)"
    parts = [p for p in [profile.city.strip(), profile.state.strip()] if p]
    location_str = "/".join(parts) if len(parts) == 2 else (parts[0] if parts else "")
    contacts = [
        c for c in [
            location_str,
            profile.email.strip(),
            profile.phone.strip(),
            profile.linkedin.strip(),
            profile.github.strip(),
            profile.portfolio.strip(),
        ] if c
    ]
    header_lines = [f"# {name}"]
    if contacts:
        header_lines.append(" | ".join(contacts))
    return "\n".join(header_lines)

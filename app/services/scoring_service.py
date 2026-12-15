"""Deterministic local scoring engine (0-100, zero AI tokens) with favorite-taste learning."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import re
from typing import List, Optional, Tuple

from sqlmodel import Session

from app.config import SCORE_WEIGHTS
from app.daos import job_dao, profile_dao
from app.models import Job, Profile, utc_now
from app.services.profile_service import get_seniority_range, parse_json_list

SENIORITY_RANK = {
    "estagio": 0,
    "transicao_de_carreira": 0,
    "junior": 1,
    "pleno": 2,
    "senior": 3,
}

STOPWORDS = {
    "para", "com", "sem", "uma", "uns", "das", "dos", "nos", "nas", "que", "por", "como",
    "mais", "sobre", "vaga", "vagas", "empresa", "time", "equipe", "atuar", "trabalho",
    "modelo", "local", "brasil", "remoto", "hibrido", "presencial", "requisitos", "area",
    "desejavel", "obrigatorio", "experiencia", "conhecimento", "conhecimentos", "habilidades",
    "buscamos", "pessoa", "pessoas", "oportunidade", "beneficios", "vale", "plano", "saude",
    "anos", "curso", "superior", "completo", "cursando", "graduacao", "nivel", "regiao",
    "and", "the", "with", "for", "you", "will", "are", "our", "your", "team", "work",
    "role", "experience", "skills", "requirements", "company", "about", "this", "that",
    "from", "have", "has", "not", "all", "tags", "detalhes", "atividades", "funcao",
    "júnior", "junior", "pleno", "sênior", "senior", "estágio", "estagio", "estagiario",
    "desenvolvedor", "desenvolvedora", "developer", "engineer", "analista", "nao", "não",
}


@dataclass
class TasteProfile:
    """Preference patterns learned locally from user's favorited ('Gostei') jobs."""

    favorite_count: int = 0
    keywords: List[str] = field(default_factory=list)
    preferred_work_mode: str = ""
    preferred_region: str = ""
    sample_titles: List[str] = field(default_factory=list)
    favorites_hash: str = "no_favorites"


def build_taste_profile(favorite_jobs: List[Job], max_keywords: int = 12) -> TasteProfile:
    """Extract recurring technical/domain keywords and mode preferences from liked jobs."""
    if not favorite_jobs:
        return TasteProfile()

    token_counts: Counter[str] = Counter()
    mode_counts: Counter[str] = Counter()
    region_counts: Counter[str] = Counter()
    titles: List[str] = []

    for job in favorite_jobs:
        if job.title:
            titles.append(job.title)
        if job.work_mode and job.work_mode != "nao_informado":
            mode_counts[job.work_mode] += 1
        if job.region:
            region_counts[job.region] += 1

        # Title tokens weigh 2x description tokens
        title_tokens = re.findall(r"[A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9+#.-]{1,24}", (job.title or "").lower())
        desc_tokens = re.findall(r"[A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9+#.-]{2,24}", (job.description or "")[:2000].lower())
        for tok in set(title_tokens):
            clean = tok.strip(".,-")
            if len(clean) >= 2 and not clean.isdigit() and clean not in STOPWORDS:
                token_counts[clean] += 2
        for tok in set(desc_tokens):
            clean = tok.strip(".,-")
            if len(clean) >= 3 and not clean.isdigit() and clean not in STOPWORDS:
                token_counts[clean] += 1

    keywords = [kw for kw, _cnt in token_counts.most_common(max_keywords)]
    pref_mode = mode_counts.most_common(1)[0][0] if mode_counts else ""
    pref_region = region_counts.most_common(1)[0][0] if region_counts else ""

    fav_ids = ",".join(str(j.id or j.external_id) for j in favorite_jobs)
    fav_hash = hashlib.sha256(f"{fav_ids}|{','.join(keywords)}".encode("utf-8")).hexdigest()[:16]

    return TasteProfile(
        favorite_count=len(favorite_jobs),
        keywords=keywords,
        preferred_work_mode=pref_mode,
        preferred_region=pref_region,
        sample_titles=titles[:5],
        favorites_hash=fav_hash,
    )


def get_current_taste_profile(session: Session) -> TasteProfile:
    """Load favorited jobs from DB and build TasteProfile."""
    favs = job_dao.list_favorite_jobs(session)
    return build_taste_profile(favs)


def _contains_term(text: str, term: str) -> bool:
    """Match technical tags cleanly (supporting C++, C#, Node.js, etc.)."""
    t = term.strip().lower()
    if not t:
        return False
    if re.search(r"[^a-z0-9à-ÿ\s]", t):
        return t in text
    return re.search(rf"\b{re.escape(t)}\b", text) is not None


def score_job(
    job: Job,
    profile: Profile,
    now: datetime | None = None,
    taste: Optional[TasteProfile] = None,
) -> Tuple[int, List[str]]:
    """Compute local compatibility score (0-100) and matched interest tags."""
    weights = SCORE_WEIGHTS
    score = weights["base"]

    title_low = (job.title or "").lower()
    desc_low = f"{job.company or ''} {job.description or ''}".lower()
    full_low = f"{title_low} {desc_low}"

    tags_interest = parse_json_list(profile.tags_interest_json)
    tags_avoid = parse_json_list(profile.tags_avoid_json)
    work_modes = {m.lower() for m in parse_json_list(profile.work_modes_json)}
    accepted_locations = [loc.lower() for loc in parse_json_list(profile.accepted_locations_json)]

    matched_tags: List[str] = []
    interest_pts = 0
    for tag in tags_interest:
        if _contains_term(title_low, tag):
            matched_tags.append(tag)
            interest_pts += weights["interest_title_hit"]
        elif _contains_term(desc_low, tag):
            matched_tags.append(tag)
            interest_pts += weights["interest_desc_hit"]
    score += min(interest_pts, weights["interest_cap"])

    avoid_penalty = 0
    for bad in tags_avoid:
        if _contains_term(full_low, bad):
            avoid_penalty += weights["avoid_hit_penalty"]
    score -= min(avoid_penalty, weights["avoid_cap"])

    # Seniority compatibility
    sen_min, sen_max = get_seniority_range(profile)
    min_rank = SENIORITY_RANK.get(sen_min, 1)
    max_rank = SENIORITY_RANK.get(sen_max, 1)
    job_rank = SENIORITY_RANK.get(job.seniority)
    if job_rank is not None:
        if job_rank > max_rank + 1:
            score -= weights["seniority_two_plus_above_penalty"]
        elif job_rank == max_rank + 1:
            score -= weights["seniority_one_above_penalty"]
        elif job_rank < min_rank:
            score += weights["seniority_adjacent_entry"]
        else:
            score += weights["seniority_exact"]

    # Work mode compatibility
    if job.work_mode != "nao_informado" and work_modes:
        if job.work_mode in work_modes:
            score += weights["work_mode_match"]

    # Region & location compatibility (Brazil prioritized by default)
    job_loc_low = f"{job.location} {job.city} {job.state} {job.region}".lower()
    if any(loc in job_loc_low for loc in accepted_locations if loc):
        score += weights["region_brasil_or_match"]
    elif job.region == "brasil":
        score += weights["region_brasil_or_match"]
    elif job.region == "latam":
        score += weights["region_latam_secondary"]
    else:
        score += weights["region_global_mismatch"]

    # Recency boost
    ref_now = now or utc_now()
    ref_date = job.published_at or job.first_seen_at or ref_now
    if ref_date.tzinfo is not None:
        ref_date = ref_date.astimezone(timezone.utc).replace(tzinfo=None)
    age_days = max(0, (ref_now - ref_date).days)
    if age_days <= 3:
        score += weights["recency_3_days"]
    elif age_days <= 7:
        score += weights["recency_7_days"]
    elif age_days <= 14:
        score += weights["recency_14_days"]

    # Taste learning affinity bonus from user's favorited jobs (non-AI)
    if taste and taste.favorite_count > 0:
        fav_pts = 0
        interest_low = {t.lower() for t in tags_interest}
        for kw in taste.keywords:
            if kw in interest_low:
                continue
            if _contains_term(full_low, kw):
                fav_pts += weights["favorite_keyword_hit"]
        score += min(fav_pts, weights["favorite_affinity_cap"])
        if taste.preferred_work_mode and job.work_mode == taste.preferred_work_mode:
            score += weights["favorite_work_mode_bonus"]

    clamped = max(0, min(100, int(round(score))))
    return clamped, matched_tags


def apply_score(job: Job, profile: Profile, taste: Optional[TasteProfile] = None) -> Job:
    """Compute and attach score + matched tags JSON onto Job instance."""
    pts, matched = score_job(job, profile, taste=taste)
    job.local_score = pts
    job.matched_tags_json = json.dumps(matched, ensure_ascii=False)
    return job


def rescore_all_jobs(session: Session) -> int:
    """Recompute local scores for all existing jobs after profile or favorite edits."""
    profile = profile_dao.get_or_create_profile(session)
    taste = get_current_taste_profile(session)
    jobs = job_dao.list_all_jobs(session)
    for job in jobs:
        apply_score(job, profile, taste=taste)
    job_dao.save_jobs_bulk(session, jobs)
    return len(jobs)

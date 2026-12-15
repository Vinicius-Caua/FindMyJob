"""Plugin registry for all job sources."""

from typing import Dict, List, Optional, Type

from app.scrapers.base import BoardSource, JobSource
from app.scrapers.ciee import CIEESource
from app.scrapers.github_issues import GitHubIssuesSource
from app.scrapers.gupy import GupySource
from app.scrapers.programathor import ProgramathorSource


def get_registered_sources() -> List[JobSource]:
    """Return all registered job source plugins (core + optional Phase 6 plugins)."""
    sources: List[JobSource] = [
        GupySource(),
        GitHubIssuesSource(),
        CIEESource(),
        ProgramathorSource(),
    ]
    # Phase 6 plugins are registered automatically when present
    optional_modules = [
        ("app.scrapers.greenhouse", "GreenhouseSource"),
        ("app.scrapers.lever", "LeverSource"),
        ("app.scrapers.ashby", "AshbySource"),
        ("app.scrapers.adzuna", "AdzunaSource"),
        ("app.scrapers.jsearch", "JSearchSource"),
        ("app.scrapers.jobicy", "JobicySource"),
        ("app.scrapers.himalayas", "HimalayasSource"),
        ("app.scrapers.weworkremotely", "WeWorkRemotelySource"),
        ("app.scrapers.workable", "WorkableSource"),
        ("app.scrapers.recruitee", "RecruiteeSource"),
    ]
    for mod_path, cls_name in optional_modules:
        try:
            mod = __import__(mod_path, fromlist=[cls_name])
            cls = getattr(mod, cls_name)
            sources.append(cls())
        except ImportError:
            pass
    return sources


def get_source_map() -> Dict[str, JobSource]:
    """Return mapping of source.name -> JobSource instance."""
    return {s.name: s for s in get_registered_sources()}


def get_enabled_sources(only_names: Optional[List[str]] = None) -> List[JobSource]:
    """Return configured and active job sources, optionally filtered by name."""
    all_sources = get_registered_sources()
    if only_names:
        allowed = set(only_names)
        return [s for s in all_sources if s.name in allowed and s.is_configured()]
    return [s for s in all_sources if s.is_configured()]


def get_board_source_classes() -> Dict[str, Type[BoardSource]]:
    """Map ATS name -> BoardSource class for the five recruiting systems."""
    from app.scrapers.ashby import AshbySource
    from app.scrapers.greenhouse import GreenhouseSource
    from app.scrapers.lever import LeverSource
    from app.scrapers.recruitee import RecruiteeSource
    from app.scrapers.workable import WorkableSource

    return {cls.ats: cls for cls in (GreenhouseSource, LeverSource, AshbySource, WorkableSource, RecruiteeSource)}

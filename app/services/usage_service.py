"""Service for transparent daily token/call quota tracking and reset countdowns."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlmodel import Session

from app.config import get_settings
from app.daos import llm_dao


def _safe_zoneinfo(tz_name: str):
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return timezone.utc


def format_compact_tokens(amount: int) -> str:
    """Format token integer cleanly (e.g., 250000 -> 250k, 184200 -> 184.2k, 950 -> 950)."""
    val = max(0, int(amount))
    if val >= 1_000_000:
        return f"{val / 1_000_000:.1f}M".replace(".0M", "M")
    if val >= 1_000:
        k = val / 1_000
        if k >= 100 or abs(k - round(k)) < 0.05:
            return f"{round(k)}k"
        return f"{k:.1f}k"
    return str(val)


def format_duration_hm(seconds: int) -> str:
    """Format countdown seconds into 'Xh Ym' or 'Ym'."""
    secs = max(0, int(seconds))
    hours, rem = divmod(secs, 3600)
    mins = rem // 60
    if hours > 0:
        return f"{hours}h {mins:02d}m"
    return f"{mins}m"


@dataclass
class QuotaStatus:
    """Snapshot of remaining daily tokens, calls, and reset timers."""

    api_key_configured: bool
    model: str
    tz_name: str

    tokens_used: int
    tokens_limit: int
    tokens_remaining: int
    tokens_remaining_pct: float
    tokens_remaining_compact: str
    tokens_limit_compact: str
    input_tokens_today: int
    output_tokens_today: int

    calls_used: int
    calls_limit: int
    calls_remaining: int
    calls_remaining_pct: float
    cache_hits_today: int

    local_reset_seconds: int
    local_reset_iso: str
    local_reset_display: str
    local_reset_short: str

    google_reset_seconds: int
    google_reset_iso: str
    google_reset_display: str
    google_reset_short: str

    status_level: str  # "unconfigured" | "ok" | "warning" | "danger" | "exhausted"
    min_remaining_pct: float
    thermometer_label: str
    thermometer_message: str


def get_local_day_start_utc(now_utc: Optional[datetime] = None) -> datetime:
    """Return naive UTC datetime corresponding to 00:00 in configured local timezone."""
    settings = get_settings()
    local_tz = _safe_zoneinfo(settings.tz)
    ref_utc = (now_utc or datetime.now(timezone.utc)).replace(tzinfo=timezone.utc) if (now_utc is None or now_utc.tzinfo is None) else now_utc.astimezone(timezone.utc)
    local_now = ref_utc.astimezone(local_tz)
    local_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return local_start.astimezone(timezone.utc).replace(tzinfo=None)


def get_quota_status(session: Session, now_utc: Optional[datetime] = None) -> QuotaStatus:
    """Compute remaining tokens, calls, percentages, and exact local + Google AI Studio reset timers."""
    settings = get_settings()
    local_tz = _safe_zoneinfo(settings.tz)
    google_tz = _safe_zoneinfo("America/Los_Angeles")

    if now_utc is None:
        ref_utc = datetime.now(timezone.utc)
    elif now_utc.tzinfo is None:
        ref_utc = now_utc.replace(tzinfo=timezone.utc)
    else:
        ref_utc = now_utc.astimezone(timezone.utc)

    # Local daily boundary (for local app limits)
    local_now = ref_utc.astimezone(local_tz)
    local_day_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    local_next_reset = local_day_start + timedelta(days=1)
    local_reset_seconds = max(0, int((local_next_reset.astimezone(timezone.utc) - ref_utc).total_seconds()))
    local_reset_iso = local_next_reset.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    local_reset_display = f"{local_next_reset.strftime('%H:%M')} ({settings.tz})"

    # Google AI Studio free tier daily reset (midnight Pacific Time)
    google_now = ref_utc.astimezone(google_tz)
    google_next_reset = google_now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    google_reset_in_local = google_next_reset.astimezone(local_tz)
    google_reset_seconds = max(0, int((google_next_reset.astimezone(timezone.utc) - ref_utc).total_seconds()))
    google_reset_iso = google_next_reset.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    google_reset_display = f"{google_reset_in_local.strftime('%H:%M')} (00:00 PT)"

    day_start_naive_utc = local_day_start.astimezone(timezone.utc).replace(tzinfo=None)
    totals = llm_dao.get_today_usage_totals(session, day_start_utc=day_start_naive_utc)

    tokens_limit = max(1, int(settings.llm_daily_token_limit))
    tokens_used = totals["total_tokens"]
    tokens_remaining = max(0, tokens_limit - tokens_used)
    tokens_pct = round((tokens_remaining / tokens_limit) * 100, 1)

    calls_limit = max(1, int(settings.llm_daily_call_limit))
    calls_used = totals["real_calls"]
    calls_remaining = max(0, calls_limit - calls_used)
    calls_pct = round((calls_remaining / calls_limit) * 100, 1)

    api_key_ok = bool(settings.gemini_api_key.strip())
    min_pct = round(min(tokens_pct, calls_pct), 1)
    local_short = format_duration_hm(local_reset_seconds)

    if not api_key_ok:
        level = "unconfigured"
        t_label = "Sem chave"
        t_msg = "Chave GEMINI_API_KEY ainda não configurada no .env. Nenhuma chamada paga ou gratuita foi feita."
    elif tokens_remaining == 0 or calls_remaining == 0:
        level = "exhausted"
        t_label = "Esgotado"
        t_msg = (
            f"Cota diária esgotada. Renova em {local_short} ({local_reset_display}). "
            "Vagas e CVs já em cache continuam abrindo sem gastar tokens."
        )
    elif min_pct <= 20:
        level = "danger"
        t_label = "Quase acabando"
        t_msg = (
            f"Alerta vermelho: restam só {format_compact_tokens(tokens_remaining)} tokens ({calls_remaining} chamadas) hoje. "
            f"Renova em {local_short}."
        )
    elif min_pct <= 50:
        level = "warning"
        t_label = "Atenção"
        t_msg = (
            f"Metade da cota já foi usada ({min_pct}% restante). "
            "Use o cache sempre que possível até a renovação."
        )
    else:
        level = "ok"
        t_label = "Saudável"
        if calls_used == 0 and tokens_used == 0:
            t_msg = "Nenhuma chamada de IA feita hoje ainda — 100% da cota diária está livre."
        else:
            t_msg = f"Consumo tranquilo hoje ({min_pct}% da cota ainda livre)."

    return QuotaStatus(
        api_key_configured=api_key_ok,
        model=settings.gemini_model,
        tz_name=settings.tz,
        tokens_used=tokens_used,
        tokens_limit=tokens_limit,
        tokens_remaining=tokens_remaining,
        tokens_remaining_pct=tokens_pct,
        tokens_remaining_compact=format_compact_tokens(tokens_remaining),
        tokens_limit_compact=format_compact_tokens(tokens_limit),
        input_tokens_today=totals["input_tokens"],
        output_tokens_today=totals["output_tokens"],
        calls_used=calls_used,
        calls_limit=calls_limit,
        calls_remaining=calls_remaining,
        calls_remaining_pct=calls_pct,
        cache_hits_today=totals["cache_hits"],
        local_reset_seconds=local_reset_seconds,
        local_reset_iso=local_reset_iso,
        local_reset_display=local_reset_display,
        local_reset_short=local_short,
        google_reset_seconds=google_reset_seconds,
        google_reset_iso=google_reset_iso,
        google_reset_display=google_reset_display,
        google_reset_short=format_duration_hm(google_reset_seconds),
        status_level=level,
        min_remaining_pct=min_pct,
        thermometer_label=t_label,
        thermometer_message=t_msg,
    )


def check_daily_quota(session: Session) -> Optional[str]:
    """Return friendly error message if daily calls or token budget is exhausted."""
    q = get_quota_status(session)
    if q.calls_used >= q.calls_limit:
        return (
            f"Limite diário de chamadas de IA atingido ({q.calls_used}/{q.calls_limit}). "
            f"Renova em {q.local_reset_short} ({q.local_reset_display}). As análises já em cache continuam disponíveis."
        )
    if q.tokens_used >= q.tokens_limit:
        return (
            f"Orçamento diário de tokens atingido ({q.tokens_used:,}/{q.tokens_limit:,} tokens). "
            f"Renova em {q.local_reset_short} ({q.local_reset_display})."
        )
    return None

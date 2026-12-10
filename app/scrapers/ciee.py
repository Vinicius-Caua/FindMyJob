"""CIEE public Vitrine de Vagas JSON API plugin."""

from typing import Any, Dict, List, Optional

import httpx

from app.scrapers.base import JobSource, RawJob, create_http_client, http_get_with_retry

TECH_KEYWORDS = {
    "tecnologia", "ti", "informática", "informatica", "sistemas", "computação",
    "computacao", "dados", "desenvolv", "programaç", "programac", "software",
    "web", "suporte", "redes", "qa", "python", "java", "front", "back",
    "analista", "ciencia de dados", "engenharia de software", "infraestrutura",
}


class CIEESource(JobSource):
    """Fetch internship and apprentice openings from CIEE public JSON showcase."""

    name = "ciee"
    label = "CIEE"
    is_full_board = False

    def __init__(self, max_pages: int = 3, page_size: int = 50):
        self.max_pages = max_pages
        self.page_size = page_size

    def _matches_tech_or_queries(self, item: Dict[str, Any], queries: List[str]) -> bool:
        haystack = " ".join(
            [
                str(item.get("areaProfissional") or ""),
                str(item.get("areaAtuacao") or ""),
                str(item.get("descricao") or ""),
                " ".join(str(a) for a in (item.get("atividades") or [])),
            ]
        ).lower()
        terms = set(TECH_KEYWORDS)
        for q in queries:
            q_clean = q.strip().lower()
            if len(q_clean) >= 2:
                terms.add(q_clean)
        return any(t in haystack for t in terms)

    def parse_response(self, payload: Dict[str, Any], queries: List[str]) -> List[RawJob]:
        """Parse CIEE Vitrine JSON payload into RawJob items filtered for tech/queries."""
        items = payload.get("content") or []
        jobs: List[RawJob] = []
        for item in items:
            if not self._matches_tech_or_queries(item, queries):
                continue
            code = item.get("codigoVaga")
            if not code:
                continue
            tipo = str(item.get("tipoVaga") or "ESTAGIO").upper()
            area = (item.get("areaProfissional") or item.get("areaAtuacao") or "Tecnologia").strip()
            tipo_label = "Estágio" if "ESTAG" in tipo else "Jovem Aprendiz" if "APREND" in tipo else tipo.title()
            title = f"{tipo_label} — {area}"

            local = item.get("local") or {}
            city = (local.get("cidade") or "").strip()
            uf = (local.get("uf") or "").strip().upper()
            bairro = (local.get("bairro") or "").strip()
            loc_str = ", ".join(p for p in [bairro, city, uf] if p)

            bolsa = item.get("bolsaAuxilio") or item.get("salario")
            bolsa_ate = item.get("bolsaAuxilioAte") or item.get("salarioAte")
            salary = None
            if bolsa and bolsa_ate:
                salary = f"R$ {bolsa} - R$ {bolsa_ate}"
            elif bolsa:
                salary = f"R$ {bolsa}"

            desc_parts: List[str] = []
            if item.get("descricao"):
                desc_parts.append(str(item["descricao"]))
            atividades = item.get("atividades") or []
            if atividades:
                desc_parts.append("Atividades:\n" + "\n".join(f"- {a}" for a in atividades))
            beneficios = [b.get("beneficio") for b in (item.get("beneficios") or []) if isinstance(b, dict) and b.get("beneficio")]
            if beneficios:
                desc_parts.append("Benefícios: " + ", ".join(beneficios))
            req = item.get("requisitos") or {}
            if req.get("semestreInicio") or req.get("semestreFinal"):
                desc_parts.append(
                    f"Semestre: {req.get('semestreInicio', '?')}º ao {req.get('semestreFinal', '?')}º"
                )

            vaga_url = f"https://portal.ciee.org.br/quero-uma-vaga?codigoVaga={code}"
            jobs.append(
                RawJob(
                    source=self.name,
                    external_id=str(code),
                    url=vaga_url,
                    apply_url=vaga_url,
                    title=title,
                    company=(item.get("nomeEmpresa") or "Empresa Confidencial").strip(),
                    location=loc_str,
                    seniority="estagio",
                    description="\n\n".join(desc_parts),
                    salary=salary,
                    region="brasil",
                    state=uf if len(uf) == 2 else "",
                    city=city,
                )
            )
        return jobs

    def fetch(self, queries: List[str], client: Optional[httpx.Client] = None) -> List[RawJob]:
        own_client = client is None
        http = client or create_http_client()
        collected: List[RawJob] = []
        seen_ids: set[str] = set()
        try:
            for page in range(self.max_pages):
                url = "https://api.ciee.org.br/vagas/vitrine-vaga/publicadas"
                resp = http_get_with_retry(
                    http,
                    url,
                    params={"page": page, "size": self.page_size},
                )
                payload = resp.json()
                for rj in self.parse_response(payload, queries):
                    if rj.external_id not in seen_ids:
                        seen_ids.add(rj.external_id)
                        collected.append(rj)
                if payload.get("last"):
                    break
        finally:
            if own_client:
                http.close()
        return collected

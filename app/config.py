"""Application settings, local scoring weights, and job source configurations."""

from functools import lru_cache
from pathlib import Path
from typing import Dict, List

from pydantic_settings import BaseSettings, SettingsConfigDict

SCORE_WEIGHTS: Dict[str, int] = {
    "base": 25,
    "interest_title_hit": 10,
    "interest_desc_hit": 5,
    "interest_cap": 45,
    "avoid_hit_penalty": 18,
    "avoid_cap": 40,
    "seniority_exact": 15,
    "seniority_adjacent_entry": 8,
    "seniority_one_above_penalty": 15,
    "seniority_two_plus_above_penalty": 35,
    "work_mode_match": 10,
    "region_brasil_or_match": 10,
    "region_latam_secondary": 4,
    "region_global_mismatch": 0,
    "recency_3_days": 10,
    "recency_7_days": 6,
    "recency_14_days": 3,
    "favorite_keyword_hit": 4,
    "favorite_affinity_cap": 12,
    "favorite_work_mode_bonus": 3,
}

DEFAULT_GITHUB_REPOS: List[str] = [
    "backend-br/vagas",
    "frontendbr/vagas",
    "soujava/vagas-java",
    "phpdevbr/vagas",
    "react-brasil/vagas",
    "dotnetdevbr/vagas",
    "qa-brasil/vagas",
    "androiddevbr/vagas",
    "CocoaHeadsBrasil/vagas",
]

DEFAULT_GREENHOUSE_BOARDS: List[str] = [
    # BR / LATAM tech
    "stone",
    "c6bank",
    "xpinc",
    "quintoandar",
    "inter",
    "gympass",
    "ebanx",
    "vtex",
    "wildlifestudios",
    "rdstation",
    "brex",
    "btgpactual",
    "clara",
    "jusbrasil",
    "incognia",
    # Global big tech with BR / remote-BR openings
    "stripe",
    "gitlab",
    "datadog",
    "mongodb",
    "elastic",
    "twilio",
    "databricks",
    "airbnb",
    "coinbase",
    "adyen",
    "figma",
    "braze",
    "sumup",
]

DEFAULT_LEVER_SITES: List[str] = [
    "ciandt",
    "neon",
    "flashapp",
    "kavak",
    "loadsmart",
    "swile",
    "starkbank",
]

DEFAULT_ASHBY_BOARDS: List[str] = [
    "supabase",
    "linear",
    "posthog",
    "airbyte",
    "replit",
    "elevenlabs",
    "notion",
    "ramp",
    "vanta",
    "belvo",
    "nubank",
]

ATS_NAMES = ("greenhouse", "lever", "ashby", "workable", "recruitee")

DEFAULT_COMPANY_BOARDS: Dict[str, List[str]] = {
    "greenhouse": DEFAULT_GREENHOUSE_BOARDS,
    "lever": DEFAULT_LEVER_SITES,
    "ashby": DEFAULT_ASHBY_BOARDS,
    "workable": [],
    "recruitee": [],
}

SENIORITY_OPTIONS = [
    ("estagio", "Estágio"),
    ("junior", "Júnior"),
    ("pleno", "Pleno"),
    ("senior", "Sênior"),
    ("transicao_de_carreira", "Transição de carreira"),
]

WORK_MODE_OPTIONS = [
    ("remoto", "Remoto"),
    ("hibrido", "Híbrido"),
    ("presencial", "Presencial"),
]

REGION_OPTIONS = [
    ("brasil", "Brasil"),
    ("latam", "LATAM"),
    ("global", "Global"),
]

APPLICATION_STATUSES = [
    ("salva", "Salva"),
    ("pendente_envio", "Pendente de envio"),
    ("enviada", "Enviada"),
    ("aguardando_resposta", "Aguardando resposta"),
    ("entrevista", "Entrevista"),
    ("teste_tecnico", "Teste técnico"),
    ("aprovada", "Aprovada"),
    ("reprovada", "Reprovada"),
    ("desisti", "Desisti"),
    ("sem_resposta", "Sem resposta"),
]

TAG_SUGGESTIONS: List[str] = [
    # Dados, BI & Office
    "PowerPoint", "Power BI", "Power Automate", "Power Query", "Excel", "Excel Avançado",
    "Planilhas", "Google Sheets", "Word", "Pacote Office", "Google Workspace", "VBA",
    "SQL", "PostgreSQL", "MySQL", "SQL Server", "Oracle", "SQLite", "MongoDB", "Redis",
    "Python", "Pandas", "NumPy", "Scikit-learn", "Jupyter", "R", "Tableau", "Looker",
    "Looker Studio", "Metabase", "BigQuery", "Snowflake", "Databricks", "Spark", "Airflow",
    "dbt", "ETL", "Análise de Dados", "Ciência de Dados", "Engenharia de Dados",
    "Machine Learning", "Estatística", "Banco de Dados", "Data Analytics", "BI",
    # CRM, ERP, Suporte & Produto
    "Salesforce", "SAP", "TOTVS", "HubSpot", "RD Station", "Zendesk", "Jira", "Trello",
    "Notion", "Confluence", "Scrum", "Kanban", "Metodologias Ágeis", "Suporte Técnico",
    "Service Desk", "Help Desk", "ITIL", "Atendimento ao Cliente", "Product Management",
    "Product Owner", "UX/UI", "Figma", "Automação de Processos", "RPA",
    # Desenvolvimento & Web
    "JavaScript", "TypeScript", "HTML", "CSS", "Tailwind CSS", "React", "Vue.js",
    "Angular", "Next.js", "Node.js", "Express", "NestJS", "FastAPI", "Django", "Flask",
    "Java", "Spring Boot", "C#", ".NET", "C++", "PHP", "Laravel", "Go", "Rust", "Ruby",
    "Ruby on Rails", "Flutter", "React Native", "Kotlin", "Swift", "REST API", "GraphQL",
    "Microsserviços", "Backend", "Frontend", "Full Stack", "Mobile",
    # Cloud, DevOps & QA
    "Git", "GitHub", "GitLab", "Docker", "Kubernetes", "Linux", "AWS", "Azure", "GCP",
    "Terraform", "CI/CD", "GitHub Actions", "QA", "Testes Automatizados", "Testes Manuais",
    "Pytest", "Cypress", "Selenium", "Playwright", "Postman", "DevOps", "SRE",
    "Segurança da Informação", "Redes", "Windows Server",
    # Comuns em tags a evitar
    "COBOL", "Delphi", "Presencial", "Plantão", "Viagem", "Sênior", "Staff",
    "Especialista", "PJ", "CLT",
]

LANGUAGE_SUGGESTIONS: List[str] = [
    "Português",
    "Inglês",
    "Espanhol",
    "Francês",
    "Alemão",
    "Italiano",
    "Japonês",
    "Mandarim",
    "Libras",
]

LANGUAGE_LEVELS: List[str] = [
    "Básico",
    "Intermediário",
    "Avançado",
    "Fluente",
    "Nativo",
]


class Settings(BaseSettings):
    """Environment-backed runtime configuration."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    data_dir: str = "./data"
    database_url: str = "sqlite:///./data/findmyjob.db"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    llm_daily_call_limit: int = 30
    llm_daily_token_limit: int = 250000
    llm_max_output_tokens: int = 1200
    llm_temperature: float = 0.2

    scrape_interval_hours: int = 6
    scrape_timeout_seconds: float = 15.0
    scrape_delay_seconds: float = 0.4
    github_token: str = ""
    gupy_max_queries: int = 8
    gupy_max_pages: int = 5
    gupy_delay_seconds: float = 1.0

    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    jsearch_rapidapi_key: str = ""

    testing: bool = False
    tz: str = "America/Sao_Paulo"

    @property
    def data_path(self) -> Path:
        return Path(self.data_dir)

    @property
    def uploads_path(self) -> Path:
        return self.data_path / "uploads"

    @property
    def generated_cvs_path(self) -> Path:
        return self.data_path / "generated_cvs"


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()

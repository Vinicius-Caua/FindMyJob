"""Structured output Pydantic schemas for LLM calls (no default values for Gemini compatibility)."""

from typing import List, Literal

from pydantic import BaseModel, Field


class RequirementMatch(BaseModel):
    """Single job requirement matched against candidate profile."""

    requisito: str
    atende: Literal["sim", "parcial", "nao"]
    detalhe: str


class JobAnalysisSchema(BaseModel):
    """Structured AI analysis for a single job posting."""

    resumo: List[str] = Field(max_length=5)
    requisitos_obrigatorios: List[RequirementMatch] = Field(max_length=8)
    requisitos_desejaveis: List[RequirementMatch] = Field(max_length=6)
    compatibilidade: int = Field(ge=0, le=100)
    chance: Literal["baixa", "media", "alta"]
    justificativa: str
    lacunas: List[str] = Field(max_length=5)
    dicas: List[str] = Field(max_length=3)


class OrganizedCVSchema(BaseModel):
    """Structured response for optional CV markdown organization."""

    markdown: str


class TailoredCVSchema(BaseModel):
    """Structured response for job-specific CV tailoring."""

    cv_markdown: str
    mudancas: List[str] = Field(max_length=8)


class StarStory(BaseModel):
    """One career story in STAR format (Situação, Tarefa, Ação, Resultado)."""

    titulo: str
    situacao: str
    tarefa: str
    acao: str
    resultado: str


class CareerBriefSchema(BaseModel):
    """Structured one-time summary of the candidate's career context."""

    destaques: List[str] = Field(max_length=8)
    stack: List[str] = Field(max_length=20)
    historias: List[StarStory] = Field(max_length=6)
    pontos_fortes: List[str] = Field(max_length=5)


class RecruiterMessageSchema(BaseModel):
    """Short outreach message to a recruiter."""

    assunto: str
    mensagem: str


class InterviewQuestion(BaseModel):
    """Likely interview question with the best STAR story and a short script."""

    pergunta: str
    historia: str
    roteiro: str


class GapTalk(BaseModel):
    """How to talk about a gap identified in the job analysis."""

    lacuna: str
    como_falar: str


class InterviewPrepSchema(BaseModel):
    """Interview preparation for a specific job."""

    perguntas: List[InterviewQuestion] = Field(min_length=6, max_length=8)
    lacunas: List[GapTalk] = Field(max_length=5)
    perguntas_para_empresa: List[str] = Field(min_length=3, max_length=3)

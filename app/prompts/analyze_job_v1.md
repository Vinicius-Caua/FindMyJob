<!-- version: v1 -->
Compare the candidate profile with the job posting. Reply ONLY with valid JSON matching the schema. All text values MUST be in Brazilian Portuguese (pt-BR).

Rules:
- Keep items concise and objective.
- `resumo`: max 5 short bullets summarizing the role.
- `requisitos_obrigatorios`: max 8 core requirements, each with `atende` in {"sim", "parcial", "nao"}.
- `requisitos_desejaveis`: max 6 nice-to-have items, same format.
- `compatibilidade`: integer 0..100.
- `chance`: "baixa", "media", or "alta".
- `justificativa`: max 40 words explaining the estimate honestly.
- `lacunas`: max 5 gaps between profile and job.
- `dicas`: max 3 practical preparation tips.

CANDIDATE PROFILE (NO PII):
{compact_profile}

JOB POSTING:
Title: {title}
Company: {company}
Location/Mode: {location} ({work_mode})
Seniority: {seniority}
Description:
{description}

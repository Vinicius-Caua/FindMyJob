<!-- version: v1 -->
Tailor the candidate's Markdown resume for the target job using ONLY the provided resume, compact profile, and job analysis JSON. Reply ONLY with valid JSON matching the schema.

Mandatory rules:
- NEVER invent experience, education, certification, technology, metric, or result.
- ONLY reorder, rewrite, and highlight facts already present in the base resume.
- Use keywords from the job ONLY when the candidate genuinely has that skill.
- Keep content concise so it fits within at most 2 pages.
- Write `cv_markdown` in the language of the job (`{job_language}`), and write `mudancas` (short bullet list of what changed) in Brazilian Portuguese (pt-BR).
- Do NOT include personal contact headers (the backend adds them locally).

TARGET JOB TITLE: {job_title}
COMPACT PROFILE (NO PII):
{compact_profile}

JOB ANALYSIS JSON:
{analysis_json}

BASE RESUME MARKDOWN (NO PII):
{base_cv_markdown}

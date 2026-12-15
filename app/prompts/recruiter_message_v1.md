<!-- version: v1 -->
Write a short message from the candidate to a recruiter about this job. Reply ONLY with valid JSON matching the schema (`assunto` and `mensagem`).

Rules:
- Write in {job_language}.
- `assunto`: a short email subject. `mensagem`: at most 120 words, friendly and direct.
- Mention 2 or 3 highlights from the career brief that match the requirements marked as met in the analysis.
- Use only facts present in the brief. Never invent employers, numbers or results.
- Do not include contact data, links or placeholders other than a greeting and a closing.

JOB: {job_title} at {company}

CAREER BRIEF (JSON):
{brief_json}

JOB ANALYSIS (JSON):
{analysis_json}

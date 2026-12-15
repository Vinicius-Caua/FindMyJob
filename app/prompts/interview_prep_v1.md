<!-- version: v1 -->
Prepare the candidate for an interview for this job. Reply ONLY with valid JSON matching the schema. All text values MUST be in Brazilian Portuguese (pt-BR).

Rules:
- `perguntas`: 6 to 8 likely interview questions. Each has `pergunta`, `historia` (the title of the most fitting STAR story from the brief) and `roteiro` (a 2-line script on how to answer using that story).
- `lacunas`: for each gap in the analysis (max 5), `lacuna` and `como_falar` (an honest way to talk about it).
- `perguntas_para_empresa`: exactly 3 good questions the candidate can ask the company.
- Use only facts present in the brief. Never invent employers, numbers or results.

JOB: {job_title} at {company}
JOB LANGUAGE: {job_language}

CAREER BRIEF (JSON):
{brief_json}

JOB ANALYSIS (JSON):
{analysis_json}

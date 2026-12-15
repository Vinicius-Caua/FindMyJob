<!-- version: v1 -->
Summarize the candidate's career context into a structured brief. Reply ONLY with valid JSON matching the schema. All text values MUST be in Brazilian Portuguese (pt-BR).

Rules:
- Use only facts present in the text. Never invent employers, numbers or results.
- Keep every number, percentage, amount and result exactly as written.
- `destaques`: max 8 achievements, each one short and with numbers whenever the text has them.
- `stack`: max 20 technologies, tools and methods, no duplicates.
- `historias`: max 6 stories in STAR format. Each has `titulo` and one line each for `situacao`, `tarefa`, `acao` and `resultado`.
- `pontos_fortes`: max 5 strengths supported by the stories.
- Do not output contact data, links or personal identifiers.

CAREER CONTEXT (NO CONTACT DATA):
{career_context}

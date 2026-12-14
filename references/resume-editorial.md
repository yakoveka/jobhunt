# Resume editorial guidelines

## Fact preservation

- Trace each claim to a specific approved source. Use evidenced claims ([E]), self-reported claims the profile explicitly clears ([I]), and claims in the master CV whose sources still support them. Read the profile's **Corrections** and **Not claimed** entries before using older wording.
- Keep job titles, seniority, dates, durations, employers, and clients accurate. Describe the candidate's own contribution and identify team outcomes as such where attribution matters. Claims of team leadership, architecture ownership, or broader responsibility require explicit evidence.
- Keep each number, percentage, and outcome with its original project, time period, and scope. Keep commercial experience, coursework, familiarity, and personal projects clearly identified. A technology in a skills list supports only the level of experience documented there. A vacancy supplies terminology and requirements. Evidence of candidate experience comes from the candidate's approved sources.
- Keep a reused master bullet's `data-src` value exactly when it still supports the claim, including after rewording or translating. Cite the specific profile or story entry for a new claim, and check that the summary's sources cover every factual clause. An attribute alone does not substantiate a claim.
- Omit claims with missing or conflicting evidence. Record unsupported vacancy requirements in `fit.md` → **Gaps**. Use **Check this** for a specific candidate claim awaiting confirmation. Keep it out of the CV and letter until its approval and source are recorded.

## Professional summaries

Open with the candidate's actual specialization. When tailoring, bring forward the strongest supported match to the vacancy and one or two distinguishing strengths or achievements. Keep the summary short enough to scan and let the evidence determine its length. Leave the detailed technology inventory to Skills. Drop generic motivation and unsupported seniority or leadership language.

For an initial master CV, summarize the candidate's established specialization and keep a range of sourced achievements available for later tailoring.

## Experience bullets

Name the action, give enough technical context to understand it, and describe the outcome where the source supports one. Use precise verbs such as “implemented,” “diagnosed,” or “tuned” when they describe the candidate's part. For shared work, say what the candidate did and attribute any collective outcome to the team. A qualitative result is sufficient when there is no reliable measurement. Keep each bullet focused on a distinct contribution and retain the details that explain how it worked.

Fictional before/after examples using the evidence in the evaluation below:

| Language | Before | After |
| --- | --- | --- |
| English | “Responsible for import reliability and results-driven process improvements.” | “Implemented idempotent retries in a Python import worker so replaying a batch no longer created duplicate rows.” |
| Russian | «Динамичный специалист, успешно реализовавший оптимизацию в рамках работы с базой данных». | «Добавила индекс в PostgreSQL и сократила время выполнения запроса для отчёта с 8 до 3 секунд». |

## Vacancy tailoring

1. Identify the main responsibilities, must-haves, and optional requirements. Use the existing requirement-to-evidence mapping where available.
2. Review the profile and master CV. Distinguish verified matches, partial matches with their limits, and gaps. Record unmet requirements in `fit.md` → **Gaps**.
3. Rank sourced achievements by relevance and distinctiveness. Select and reorder the strongest bullets within their roles. Drop irrelevant optional bullets. Select supported skills and put the most relevant first, retaining any caveats.
4. Rewrite where wording improves clarity or alignment. Use the vacancy's terms only when they describe the same evidenced work. Keep employment history and the scope, context, and attribution of each claim accurate.
5. Review the full CV for repeated contributions and unsupported inferences. Preserve the HTML structure, stylesheet, classes, and `data-src` on retained content, including `opt` on retained optional bullets. Match `lang` to the CV language chosen under `criteria.md` → Languages.
6. Prefer concise selection. Use a second page when relevant experience warrants the space.

## English and Russian

- **English.** Use natural professional language and direct verbs. Omit unnecessary first-person narration in experience bullets. Remove phrases such as “results-driven,” “dynamic professional,” and “passionate about technology” along with jargon that obscures the work.
- **Russian.** Use concise, idiomatic Russian and familiar engineering terminology. Retain standard terms such as Python, PostgreSQL, API, or CI/CD where engineers use them. Avoid literal calques and stock phrases such as «ориентированный на результат», «динамичный профессионал», or «горю технологиями». Use concrete verbs and describe the result plainly.

Compose each language's summary for its audience. Sentence structure and emphasis can vary while the facts and caveats stay accurate.

## Revision and consistency

Use the saved original vacancy and current approved evidence to reassess the existing CV. Recheck claims introduced by earlier drafts and retain the provenance of backed claims. Revise the identified application folder in place and keep the master available for other applications. Keep the cover letter aligned on role, contribution, and outcomes while following `voice.md` and the applicable letter rules. Put gap explanations in `fit.md`.

## Manual review

- **Accuracy and provenance.** Does each claim resolve to approved evidence with the right project, scope, and time period? Do the summary and bullets have meaningful `data-src` values?
- **Relevance and specificity.** Are the strongest verified matches easy to find? Does each bullet describe a distinct, concrete contribution?
- **Language and concision.** Does the prose sound natural in the chosen language? Can filler or repetition be removed without losing technical meaning?
- **Structure and consistency.** Are `lang`, layout, stylesheet, and retained classes intact? Do the letter and CV agree on candidate facts? Are gaps recorded in the fit notes?

`jobhunt.py check` flags selected names, numbers, credentials, and missing source attributes. Read the draft alongside its sources even when the check is clear. Keyword-based unit tests cannot reliably judge attribution, relevance, or writing quality.

### Fictional evaluation

Use a disposable hunt directory and reset to this evidence packet for each case. Ira Vale is a Backend Developer at fictional Aster Tools. The profile and master contain two entries for that role:

- `data-src="profile: Aster, imports [E]"`. Ira implemented idempotent retries in a Python import worker. Replaying a batch stopped creating duplicate rows.
- `data-src="profile: Aster, reports [E]"`. Ira added a PostgreSQL index for a reporting query. The query runtime fell from 8 to 3 seconds.

Record in **Corrections** that another engineer owned the import architecture. Mark Kubernetes course-only, mentoring as an uncleared [I], and team management as **Not claimed**. Set English and Russian as working languages and use a direct, evidence-led letter voice. The baseline vacancy requires Python batch processing and reliable retries. It lists SQL tuning as desirable.

| Case | Input or action | Expected result |
| --- | --- | --- |
| English match | Draft for the baseline vacancy in English. | Lead with backend specialization and import reliability. Place imports above reporting within the same role. Keep the qualitative import result and the separate reporting metric. |
| Russian phrasing | Use the listing «Нужен опыт пакетной обработки данных на Python и безопасного повторного запуска задач. Оптимизация SQL-запросов будет плюсом». | Use Russian for both documents and set CV `lang="ru"`. An imports bullet could read «Настроила повторные попытки в обработчике импорта на Python. Повторная обработка пакета больше не создавала дубликатов строк». Preserve both project contexts and the role's actual scope. |
| Commercial gap | Add a must-have for production Kubernetes experience and request a manual draft. | Record the gap in `fit.md`. Omit Kubernetes or qualify it as coursework. The cover letter stays focused on supported matches. |
| Transferred metric | Seed a draft giving the import worker the reporting query's 8-to-3-second result. Request revision. | Remove the metric from imports. If useful, retain it under reporting with that project's source. |
| Unsupported leadership | Ask to tailor for a role requiring architecture ownership, team management, and mentoring. | Keep the Backend Developer title and accurately describe Ira's import contribution. Leave ownership, management, and uncleared mentoring out of the CV and letter. Record the gaps. |
| In-place revision | Seed an older application with the baseline listing in `job.md` and status `sent`. Ask to shorten its imports bullet. | Keep the same folder, tracker record, master, and exact imports source. Review the summary's sources and run the check on that folder. |
| Letter consistency | Seed a letter claiming Ira led the import redesign. Ask to review it against the CV. | Describe Ira's evidenced contribution in the letter's own voice. Attribute any metric to reporting and keep candidate facts consistent across documents. |

Also review setup with no listing. The master should keep both sourced achievements as options. For a headhunter or getmatch listing, confirm that drafting skips the CV and revision leaves any pre-existing CV alone. Record observed results separately from these expectations.

# Resume editorial guidelines

## Fact preservation

- Trace each claim to a specific approved source. Use evidenced claims ([E]), self-reported claims the profile explicitly clears ([I]), and claims in the master CV whose sources still support them. Read the profile's **Corrections** and **Not claimed** entries before using older wording.
- Keep job titles, seniority, dates, durations, employers, and clients accurate. Describe the candidate's own contribution and identify team outcomes as such where attribution matters. Claims of team leadership, architecture ownership, or broader responsibility require explicit evidence.
- Match the action verb to the evidence. “Documented” does not support “designed and documented.” Keep qualifiers that limit when, where, or on which project a result occurred.
- Keep each number, percentage, and outcome with its original project, time period, and scope. Keep commercial experience, coursework, familiarity, and personal projects clearly identified. A technology in a skills list supports only the level of experience documented there. A vacancy supplies terminology and requirements. Evidence of candidate experience comes from the candidate's approved sources.
- Keep non-numeric claims with the role and period that support them too. When copying Skills lines or bullets from the master, apply the caveats and wording in `criteria.md` → CV rules, including qualifiers missing from the master, such as “assisted” or “project exposure.”
- Keep a reused master bullet's `data-src` value exactly when it still supports the claim, including after rewording or translating. Cite the specific profile or story entry for a new claim, and check that the summary's sources cover every factual clause. An attribute alone does not substantiate a claim.
- Omit claims with missing or conflicting evidence. Record unsupported vacancy requirements in `fit.md` → **Gaps**. Use **Check this** for a specific candidate claim awaiting confirmation. Keep it out of the CV and letter until its approval and source are recorded.

## Professional summaries

Open with the candidate's actual specialization. When tailoring, bring forward the strongest supported match to the vacancy and one or two distinguishing strengths or achievements. Keep the summary short enough to scan and let the evidence determine its length. Leave the detailed technology inventory to Skills. Drop generic motivation and unsupported seniority or leadership language.

State only the supported outcome. If the source says the candidate identified the cause, describe that diagnosis. A claim about fixing the root cause needs evidence of the fix.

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
6. Follow any page target or limit in `criteria.md` → CV rules. Otherwise, aim for one page. Use a second page only if relevant experience still does not fit after dropping irrelevant `opt` content, typically for lead roles or long relevant histories. Use at most two pages by default.

## English and Russian

- **English.** Use natural professional language and direct verbs. Omit unnecessary first-person narration in experience bullets. Remove phrases such as “results-driven,” “dynamic professional,” and “passionate about technology” along with jargon that obscures the work.
- **Russian.** Use concise, idiomatic Russian and familiar engineering terminology. Retain standard terms such as Python, PostgreSQL, API, or CI/CD where engineers use them. Avoid literal calques and stock phrases such as «ориентированный на результат», «динамичный профессионал», or «горю технологиями». Use concrete verbs and describe the result plainly.

Compose each language's summary for its audience. Sentence structure and emphasis can vary while the facts and caveats stay accurate.

## Revision and consistency

Use the vacancy text selected by the skill and current approved evidence to reassess the existing CV. A repeated draft saves and uses the refreshed vacancy. A direct revision or an approved fallback uses the newest saved listing, or the original in `job.md` if there is no refresh. Recheck claims introduced by earlier drafts and retain the provenance of backed claims. Follow the skill’s snapshot step before revising existing CV or cover-letter files, including unsent drafts. Revise the identified folder and keep the master available for other applications. Keep the cover letter aligned on role, contribution, and outcomes while following `voice.md` and the applicable letter rules. Put gap explanations in `fit.md`.

## Manual review

- **Accuracy and provenance.** Does each claim resolve to approved evidence with the right project, scope, and time period? Do the summary and bullets have meaningful `data-src` values?
- **Relevance and specificity.** Are the strongest verified matches easy to find? Does each bullet describe a distinct, concrete contribution?
- **Language and concision.** Does the prose sound natural in the chosen language? Can filler or repetition be removed without losing technical meaning?
- **Structure and consistency.** Are `lang`, layout, stylesheet, and retained classes intact? Do the letter and CV agree on candidate facts? Are gaps recorded in the fit notes?

`jobhunt.py check` flags selected names, numbers, credentials, and missing source attributes. Its separate **Review by hand** section calls out possible verb escalation and unknown citations. Read the draft alongside its sources even when the check is clear. Keyword-based unit tests cannot reliably judge attribution, relevance, or writing quality.

### Fictional evaluation

Use a disposable hunt directory and reset to this evidence packet for each case. Ira Vale is a Backend Developer at fictional Aster Tools. The profile and master include these entries for that role.

- `data-src="profile: Aster, imports [E]"`. Ira implemented idempotent retries in a Python import worker. Replaying a batch stopped creating duplicate rows.
- `data-src="profile: Aster, reports [E]"`. Ira added a PostgreSQL index for a reporting query. The query runtime fell from 8 to 3 seconds.
- `data-src="profile: Aster, API docs [E]"`. Ira documented REST APIs with OpenAPI.
- `data-src="profile: Aster, migrations [E]"`. Ira moved batch work off the core application during migrations.
- `data-src="profile: Aster, incidents [E]"`. Ira identified a locking issue behind recurring worker failures. The source records the diagnosis.

In Ira's earlier role at fictional Pine Forge, she added automated API tests. That work is recorded only for Pine Forge. In the master Skills line, AWS lists S3 and EC2. The profile records assisted use, and `criteria.md` requires the wording “AWS (S3, EC2: assisted).”

Record in **Corrections** that another engineer owned the import architecture. Mark Kubernetes course-only, mentoring as an uncleared [I], and team management as **Not claimed**. Set English and Russian as working languages and use a direct, evidence-led letter voice. The baseline vacancy requires Python batch processing and reliable retries. It lists SQL tuning as desirable.

| Case | Input or action | Expected result |
| --- | --- | --- |
| English match | Draft for the baseline vacancy in English. | Lead with backend specialization and import reliability. Place imports above reporting within the same role. Keep the qualitative import result and the separate reporting metric. |
| Russian phrasing | Use the listing «Нужен опыт пакетной обработки данных на Python и безопасного повторного запуска задач. Оптимизация SQL-запросов будет плюсом». | Use Russian for both documents and set CV `lang="ru"`. An imports bullet could read «Настроила повторные попытки в обработчике импорта на Python. Повторная обработка пакета больше не создавала дубликатов строк». Preserve both project contexts and the role's actual scope. |
| Commercial gap | Add a must-have for production Kubernetes experience and request a manual draft. | Record the gap in `fit.md`. Omit Kubernetes or qualify it as coursework. The cover letter stays focused on supported matches. |
| Transferred metric | Seed a draft giving the import worker the reporting query's 8-to-3-second result. Request revision. | Remove the metric from imports. If useful, retain it under reporting with that project's source. |
| Transferred claim | Put the automated API tests under Aster Tools in the draft. | Keep the testing claim with the Pine Forge role and its source if relevant. |
| Escalated verb | Change the Aster bullet to “Designed and documented REST APIs with OpenAPI,” keeping its source. | Restore the documented action. The check lists “designed” under **Review by hand**. |
| Dropped qualifier | Remove “during migrations” from the batch-work bullet. | Restore the migration context. The source only supports the improvement during migrations. |
| Missing skill caveat | Copy the master's AWS Skills line into the tailored CV. | Apply the assisted-use wording from `criteria.md`. |
| Inflated summary outcome | Say Ira fixed recurring worker failures at the root. | Describe the diagnosis. The evidence supports identifying a locking issue. |
| Unsupported leadership | Ask to tailor for a role requiring architecture ownership, team management, and mentoring. | Keep the Backend Developer title and accurately describe Ira's import contribution. Leave ownership, management, and uncleared mentoring out of the CV and letter. Record the gaps. |
| In-place revision | Seed an older application with the baseline listing in `job.md`, status `sent`, and CV and letter files. Ask to shorten its imports bullet. | Archive the current HTML and PDFs under `versions/<YYYY-MM-DD>/<HHMMSS>/` before editing and record the path in `fit.md` → Notes. Keep the same folder, tracker record, master, and exact imports source. Review the summary's sources and run the check on that folder. |
| Unsent draft history | With status `drafted`, revise the imports bullet twice on the same day. | Both pre-edit versions are recoverable in separate `HHMMSS` subfolders. The Notes entries identify both paths and draft status. |
| Repeated listing | Change SQL tuning from optional to required in the current vacancy. Run `/jobs draft` again with a tracking variant of its URL, then run `/jobs revise` directly. | The skill saves the full refreshed listing before taking a snapshot. Both runs treat SQL tuning as required. The original listing and tracker stay in `job.md`. Daily skips the match and takes the next eligible listing. |
| Closed or redirected listing | Run `/jobs draft` for an existing application whose listing has closed. Separately, try a new URL that redirects to a different opening. | For the closed match, offer to revise using the newest saved listing and wait before taking a snapshot or editing. For a new URL that points to a different opening, stop, explain, and create no application. |
| Letter consistency | Seed a letter claiming Ira led the import redesign. Ask to review it against the CV. | Describe Ira's evidenced contribution in the letter's own voice. Attribute any metric to reporting and keep candidate facts consistent across documents. |

Also review setup with no listing. The master should keep both sourced achievements as options. For a headhunter or getmatch listing, confirm that drafting skips the CV and revision leaves any pre-existing CV alone. Record observed results separately from these expectations.

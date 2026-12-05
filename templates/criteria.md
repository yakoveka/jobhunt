---
tags:
  - job-hunt
---
# Hunt criteria (scoring rubric)

> `/jobs daily` reads this note to score every new listing. Change your targeting here, not in the skill.
> Facts about you live in your profile notes (`profile/profile.md` by default); this note holds your **preferences and rules**.
> Everything below is an example for a fictional "Alex Example". Replace it with your own (`/jobs setup` does this with you).
> Tip: when you make a decision ("not Germany", "skip anything asking for a video"), add it here with the date, so the agent applies it from then on.

## Goal
- What you want and by when: e.g. "a full-time remote backend role by 2027-03-01". The dashboard deadline lives in the config (`[goal]`)
- **Volume**: how many tailored drafts per day you can realistically review and send (e.g. 3–5)
- **Money**: floor **$4,000/month net**, target **$6,000+/month net**. State the currency and whether it's net or gross
- Net vs gross rules for your situation, so the agent can compare listings (e.g. "contractor pay to my country: gross ≈ net minus 10% tax"; "employment in country X: net ≈ 65% of gross"). Mark anything you haven't verified as unverified

## In scope
| Family | Notes |
|---|---|
| Senior backend (Python / Django) | Strongest evidence. Score these up |
| Platform / DevOps | Docker, Terraform, AWS. No production Kubernetes: K8s-heavy roles = gap |
| Engineering manager | Only with a hands-on component |

**Domains**: which industries are fine and which are not (e.g. "anything legal except gambling and defence").
**Work modes**: e.g. "remote from Lisbon, Portugal (UTC+0), contract or employment; relocation within the EU only with sponsorship"; time-zone overlap limits.
**Languages**: which languages you can work in. Listings in another language you speak → CV and cover letter in that language.

## Hard no (score 0, list under "Skipped")
- Requires citizenship, work authorisation or residence you lack, with no sponsorship
- Seniority you don't want (e.g. junior/intern); stacks you won't work in (e.g. "Java primary")
- Clearly below the floor
- Application processes you refuse (e.g. recorded video, unpaid take-home over 4 hours)

## Must-have gate (cold applications)
Cold applications rarely get past a screener when the CV can't show a stated requirement. A required line your profile can't show is a must-have **not met**: the score caps it at 69, so it is **not drafted**, whatever it would score; the digest lists it under "Stretch (warm intro only)" with the requirement it fails. `/jobs draft <url>` still drafts it when you ask (e.g. you have a contact there).

A listing fails when it states as **required** (not "nice to have" or "a plus") something your profile can't show on paper. Examples:
- **Years in its primary language or framework** above what your role dates evidence. "5+ years of Python" fails at 4 years; "5+ years of backend, Python preferred" passes
- **People management** (Manager, Head of, Director titles, or "2+ years managing people") when you haven't managed people
- **A required technology or domain with no [E] evidence**, e.g. Kubernetes in production, Go as the primary language

A requirement worded as optional doesn't fail the gate; it counts as a nice-to-have in the score.

## Ask first (location near-misses)
- **When**: the listing passes the must-have gate, would score ≥ 75 but for location, and its location is a country or region list that leaves yours out **without** saying "no sponsorship" or "must already have the right to work"
- **Then**: no draft. The digest lists it under "Ask first" with a 3-sentence message for the recruiter: where you're based, how you can be hired (e.g. contract or an employer-of-record), does that work for this role? You send it; ask for the draft after a yes
- An explicit "no sponsorship", "must already have the right to work" or citizenship requirement stays a hard no

## Score (0–100)
The daily run judges each factor below and writes it down; `jobhunt.py score` adds up the points, so the same judgement always gives the same score.
- **Requirements** (weight 45): every requirement the listing states, each met **yes / partial / no** against your profile. A must-have (see Must-have gate) counts 3× a nice-to-have.
- **Role** (20): 3 = one of your In-scope families · 2 = related · 1 = loosely related · 0 = unrelated
- **Location / work mode** (15): **fits** = explicitly allows where you are, or relocation + sponsorship to a place you want · **stretch** = a near-miss (see Ask first) · **cannot** = a location hard no
- **Seniority** (10): **fits** your level · **above** = a stretch up (e.g. Staff at big-tech scale) · **below** = one level down · **far-below / far-above** = junior, or a title you can't show
- **Pay** (10): **above-target** = stated ≥ target · **between** floor and target · **unknown** · **borderline** = near or just under the floor · **below-floor**
- A listing **too thin to judge** is marked so; one that hits a **Hard no** scores 0.

### Adjustments (named rules; each ±10 at most, the total clamped to ±15)
- **Fresh** (posted ≤ 3 days ago): +5
- **Direct company posting** (the employer's ATS or careers page): +5
- **Agency / marketplace**: −5

### Caps and threshold (applied by code)
One must-have not met → at most 69 (two or more → 49); role 0–1, seniority below or far off, or a location near-miss → 69; location cannot, pay below the floor → 49; too thin → 60; hard no → 0. A near-miss that would reach 75 with location counted as fits goes to **Ask first**; one that misses exactly one must-have but would reach 70 goes to **Stretch** (two or more misses never do).

**Draft threshold**: ≥ 70. Draft the top 3–5 per day from today's listings and the backlog (fewer if fewer qualify). The rest stay in `backlog.md` for 21 days; already applied to the same company in the last 60 days → dropped (`fetch` also leaves that company's new listings out until then; a `skipped` application doesn't count).

## Follow-ups
Your policy for applications that went quiet. Example: "follow up once, 7 days after sending; silent 21 days after that = `ghosted`". Or: "no follow-ups on form submissions; silent 21 days = `ghosted`".

## CV rules (non-negotiable)
Rules the agent must follow in every CV and cover letter. Examples:
- Only [E] claims from the profile, plus [I] claims the profile explicitly clears. Follow every item under **Corrections** in the profile
- How to name a confidential employer (e.g. "Fintech scale-up (under NDA)": never the real name)
- Things never to state (e.g. "don't mention the 2024 career break unless the form asks"; "never state hours per week")
- Location line per work mode: remote roles "Lisbon, Portugal (UTC+0) · Remote · Contract or employment"; relocation roles "Open to relocation · Requires EU work sponsorship"
- Skills to downplay honestly (e.g. "Go = personal projects only")

## Ready answers
Answers the agent reuses in fit notes and application forms:
- **Why available now**: one neutral sentence
- **Notice period**: e.g. "available immediately" / "4 weeks"
- **Salary question in forms**: e.g. "ask for the band first; otherwise $6k/month net (contract). Never below the floor"
- **Gaps or unusual history**: the honest one-liner you're comfortable with

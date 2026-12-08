# The Radar

A personal job radar for senior, remote HR leadership roles. Every hour it reads
company job boards directly from their ATS (Greenhouse, Lever, Ashby, Workable,
SmartRecruiters, Recruitee, Personio, Workday) plus HR-heavy remote boards. It
throws out anything she can't or won't do, scores the rest against her resume,
and publishes a ranked dashboard at a private-by-obscurity web link:

**https://blackmanervr.github.io/hr-radar/**

**Cost: zero.** This repo is public so GitHub Actions and Pages are free and unlimited.
Nothing personal lives here: her resume reaches the scorer through the `RESUME_TEXT`
secret, and her contact details stay in `private/` on her Mac (git-ignored). The page
carries `noindex`, so search engines don't list it.

---

## What gets through

| Gate | Rule (all editable in `config/profile.yaml`) |
|---|---|
| Function | HRBP, People Partner, Head/Director/VP of People or HR, People Ops, Total Rewards, ER, L&D/OD, Talent Mgmt, Org Design |
| Never | Talent acquisition, recruiting, sourcing, junior titles, engineering or sales roles that mention "HR" |
| Level | Senior Manager and up. Plain "Manager" and unlevelled titles score low. VP/Chief count fully only at early-stage companies |
| Where | Remote and open to India (Worldwide, APAC, India); remote EMEA (flagged and capped, since it often needs residency); on-site in Japan, Korea, Germany, Denmark or the Netherlands **with** relocation or visa support |
| Dropped | US/Canada/LATAM-only remote, and any "must be authorised to work in the US/UK/EU" |
| Hours | APAC/EMEA hours score full, US hours score low but are still shown |

**Score (0–100):** role 30 · seniority 15 · location 20 · company fit 10 · shift 10 · resume match 15.
Company fit sets her level against the company's size (read from the ad: headcount, funding stage, listing):
she reads strongest at Series A–C, 50–300 people.
Hard ceilings keep a role she may not be eligible for from ever outranking one she is:
EMEA-check ≤ 62, relocation not stated ≤ 52. With a Gemini key, roles scoring 55+
also get a strict AI read: a one-line reason, and a cap at 35 if the AI judges it closed to India.

**Dashboard order:** unapplied first, then new (last 24h), then score.

---

## Setup (one time, about 5 minutes)

1. **Resume secret.** *Settings → Secrets and variables → Actions → New repository secret*:
   name `RESUME_TEXT`, value = her resume pasted as plain text.
2. **Make it public.** *Settings → General → Danger Zone → Change visibility → Public.*
3. **Turn on the web link.** *Settings → Pages → Build and deployment → Deploy from a branch →
   `main` / `/docs` → Save.* The link above goes live within a couple of minutes.
4. **Run it once.** *Actions → radar → Run workflow.* After that it runs every hour by itself.

Optional: a free Gemini key from <https://aistudio.google.com> saved as `GEMINI_API_KEY`
adds a strict one-line AI verdict on every promising role.

### How she uses it

Open the link, on the Mac or the phone, and bookmark it. Two tabs:

**Radar**: every matching role, newest first, with:
- a **score** (0–100) and a **verdict**: *Go* (nothing against it), *Check* (something to confirm first), *Long shot*
  (a serious doubt). Verdicts advise, they never hide: the final call is always hers;
- the **salary**, when the ad states one, on the right: **green** when the top of the range reaches her
  expectation (USD 75,000 / ₹72 LPA), **orange** when it doesn't. Only roles whose whole stated range is
  under ₹50 LPA (~USD 52,000) are left out;
- **6 checks**: open to India · level vs company size · employment model (payroll / EOR / contractor) ·
  scope is HR not recruiting · who it reports to · fresh vs ghost / re-posted.
  Hover any check for the reason;
- a **Stretch** line when the level and company size don't line up (e.g. Director at a 2,000+ company).

**Pipeline**: Shortlisted → Tailoring → Referral asked → Applied → Screen → Interview → Offer
(plus Rejected / Withdrawn / Skipped). Each role keeps a contact/referral, the suggested resume version,
notes and its stage history. Applications surface as **follow-ups due** on day 7 and day 14.

### Sync across her devices (one time)

The pipeline lives in her browser until sync is on. With sync, it's saved in this repo as
`data/pipeline.enc`, encrypted in the browser with a passphrase (AES-256), so the public repo only
ever holds ciphertext.

1. You create the key: <https://github.com/settings/personal-access-tokens/new>, then set
   *Repository access: Only select repositories → hr-radar*, *Permissions → Contents: Read and write*,
   *Expiration: 1 year*, and click *Generate*.
2. Choose a passphrase (8+ characters). If it's lost, the saved pipeline can't be opened.
3. On each of her devices: click **Sync: this device only** under the title, paste the token
   and passphrase, and click **Connect**. Send both to her privately, not in the same message.

### Optional: form prefill on her Mac

```bash
git clone https://github.com/BlackmaneRVR/hr-radar.git && cd hr-radar
./setup_mac.sh
cp private/candidate.example.yaml private/candidate.yaml   # fill in her details
cp ~/Downloads/resume.pdf private/resume.pdf
./radar                                                    # local dashboard with a "Prefill form" button
```

### Email digests (off)

Set `checks.pay_floor_usd_year` / `checks.pay_floor_inr_lpa` in `config/profile.yaml` so the pay check
can fail roles below her minimum.

Set `email.enabled: true` in `config/profile.yaml` and add `SMTP_USER` / `SMTP_PASSWORD`
(a Gmail app password) as secrets to get 3 letters a day.

## Sources, and how they grow

- `config/companies.yaml`: hand-picked company boards.
- `data/discovered.json`: boards the radar finds by itself. Whenever an aggregator lists
  a job whose apply link sits on Greenhouse, Lever, Ashby and the rest, that company's
  whole board joins the hourly poll. Boards that fail twice in a row drop out.
- `config/portals.yaml`: aggregator feeds, plus the manual "Daily sweep" list.
- **Weekly research**: once a week a scheduled Claude session researches new HR-specific
  boards, aggregators, company boards and location phrasings. It verifies each one, adds
  what works, removes what's dead or expired, and commits the change with a summary.

## Daily rhythm (about 20 minutes)

1. Open the link. New roles sit at the top; work down from the highest score.
2. **Apply ↗** opens the employer's own form. Submit, then **Mark applied**.
3. Work through the **Daily sweep** column: the HR-specific boards, VC portfolio boards
   and the 24-hour LinkedIn search. These have no feed or forbid bots, so they're
   one click each rather than automated.

## Tuning

- `config/profile.yaml`: titles, exclusions, regions, weights, email times, thresholds
- `config/companies.yaml`: target employers (`python -m jobradar add https://careers.example.com`)
- `config/portals.yaml`: auto-polled feeds and the manual sweep list
- `RESUME_TEXT` secret: update it when the resume changes; the next run rescores everything

## Commands

```
python -m jobradar run              harvest, score, rebuild dashboard, email if due
python -m jobradar digest --dry-run write the next email to data/last_digest.html
python -m jobradar doctor           test every company board and feed
python -m jobradar add URL          detect a careers page's ATS and add it
python -m jobradar serve            local dashboard (Mac)
python tests/test_radar.py          offline tests
```

## Why it doesn't submit applications on its own

ATS application endpoints only accept the employer's own API key. Bot submissions
through the browser trip CAPTCHAs and fail silently. LinkedIn and Indeed suspend
accounts that automate. And at Director level, a tailored application on day 1 beats
a generic one in minute 15. So the radar removes everything except judgement:
finding, ranking, filling. The final read and the Submit click stay hers.

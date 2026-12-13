# Future updates

BudgetGuard is a finished, working portfolio project, live at [www.budgetguard-ai.com](https://www.budgetguard-ai.com). This is
the plan if it becomes a paid product. Nothing here is built yet. The limits of today's version are in the
[README](README.md#limits-and-future-updates).

## 1. Prove it works first

The demo data is synthetic, and the ad platform connectors have only run against recorded responses. Before adding features:

- Run a **pilot** with one or two people who run real ads and will share their past results.
- **Replay** their past weeks with the [replay harness](code/evaluation/replay.md): would BudgetGuard's plans have done better
  than what they actually did? That result is the strongest case for the product, or it shows what the planner has to change.

## 2. Build before inviting real users

| Update | Why | Today |
| --- | --- | --- |
| **Edit saved plans** | Change the client name, goal, budget or limit without starting over. Earlier approvals and client links keep showing the plan as it was. | The file has to be uploaded and saved again |
| **Email notifications** | Email when a client approves a plan or asks for changes, and when new results break a saved plan. | Alerts go to Slack only |
| **Error monitoring and backups** | Hear about failures before users do, and practice restoring the database. | Not set up in this repository |

Also raise the sign-in email limit in Supabase, and try *Plan vs. actual* with real results.

## 3. Later

| Update | Why |
| --- | --- |
| **Live ad account connections** | Test the existing Meta and Google Ads connectors on real accounts, so results arrive without uploading CSVs. Check each platform's access rules early. |
| **Agency branding** | An agency's own logo and colors on client pages and PDFs. A natural paid feature. |
| **Profit per product** | Each ad carries its own profit per order, so pricier products are judged on profit, not only on cost per order. |
| **Payments** | A free plan and a paid one. Wait until a pilot user says they would pay. |

## Before selling

- Check that the BudgetGuard name is free to use as a trademark.
- Have the privacy policy and terms reviewed by someone qualified.
- Move the hosting, database and email accounts to business accounts with backups and billing alerts.

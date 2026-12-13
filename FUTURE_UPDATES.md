# BudgetGuard: future updates

BudgetGuard is a working portfolio project. Nothing here is being built right now. This is the order I'd follow to turn it
into a product that agencies pay for. Known limits of today's version are in the [README](README.md#limits-and-future-updates).

## First: a pilot with real ad data

All demo data is synthetic, and the Meta and Google Ads connections haven't run on a live ad account. Before adding features,
work with one or two people who run real ads and will share past results, then test whether the plans would have done better
than what they actually did. The replay harness for this is ready: [`code/evaluation/replay.md`](code/evaluation/replay.md).
The result may also show that the planner needs changes.

## Then, in this order

| # | Update | Why it matters | Today |
| --- | --- | --- | --- |
| 1 | **Edit saved plans** | Fix a client name, goal, budget or limit without starting over. Earlier approvals and client links should keep showing the plan as it was. | The file has to be uploaded and saved again |
| 2 | **Email notifications** | Tell the team when a client approves a plan or asks for changes, and send alerts by email. | Alerts go to Slack only |
| 3 | **Error monitoring and backups** | Hear about failures before users do, and practice restoring the database. | Not set up in this repository |
| 4 | **Agency branding** | Put an agency's own logo and name on client pages and PDFs. | Client pages carry the BudgetGuard name |
| 5 | **Payments** | A free plan and a paid one, once pilot users say they would pay. | Everything is free |

Updates 1 to 3 should come before inviting real users.

## Before inviting users

- Raise the sign-in email limit in Supabase.
- Try *Plan vs. actual* with real results.
- Have the privacy policy and terms reviewed by someone qualified.

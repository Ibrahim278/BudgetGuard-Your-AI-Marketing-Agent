# Future updates

BudgetGuard is a portfolio project today. This is the plan if it becomes a paid product. Nothing here is built yet.

**Live now** at [www.budgetguard-ai.com](https://www.budgetguard-ai.com): sign-in with Google, GitHub or email; Meta and
Google Ads exports matched by column; plans checked by the evaluator; approvals and history; private client links; and
plan vs. actual.

## 1. Prove it works first

The demo data is synthetic, and the ad platform connectors have only run against recorded responses. Before adding more
features:

- Run a **pilot** with one or two people who run real ads and will share their past results.
- **Replay** their past weeks with `code/evaluation/replay.py`: would BudgetGuard's plans have done better than what they
  actually spent? That result is the strongest case for the product, or it shows what the planner has to change.

## 2. Build before inviting real users

| Update | Why |
| --- | --- |
| **Edit saved plans** | Change the goal, client name or budget without uploading the file again. |
| **Email notifications** | Email when a client approves a plan or asks for changes, and a weekly re-check of saved plans (returns over the limit, or a better ad appears). Alerts go only to Slack today. |
| **Error monitoring and backups** | Hear about crashes before users do (for example Sentry's free tier), and be able to restore lost data. |

## 3. Later

| Update | Why |
| --- | --- |
| **Live ad account connections** | Pull results straight from the Meta Marketing API and Google Ads API on real accounts, instead of uploading CSVs. Apply for developer access early, since approval can take weeks. |
| **Agency branding** | An agency's own logo and colours on client pages and PDFs. A natural paid feature. |
| **Profit per product** | Each ad carries its own profit per order, so pricier products are judged on profit, not only cost per order. |
| **Payments** | A free plan and a paid plan through Stripe, starting in test mode. Wait until a pilot user says they would pay. |

## Before selling

- Check that the BudgetGuard name is free to use as a trademark.
- Move the hosting, database and email accounts to business accounts with backups and billing alerts.

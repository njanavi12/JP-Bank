# JP Bank – Django banking project

Full-stack banking web app: customer net banking plus role-based staff consoles.

## Run it
```
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo      # roles, staff, offers, cards, rewards, FD/RD schemes, demo customers
python manage.py runserver      # http://127.0.0.1:8000/
python manage.py test           # automated tests
```
(`run.bat` / `run.sh` do all of this in one go.)

## Demo logins
| Role | Username | Password |
|---|---|---|
| Bank admin (full access) | admin | Admin@123 |
| Support staff | support1 | Staff@123 |
| Loan officer | loan1 | Staff@123 |
| Card manager | card1 | Staff@123 |
| Customer | janavi (also pragi, arjun) | Customer@123 |

## Roles (RBAC – Django groups, see `djangoapp/rbac.py`)
- **Admin** (also runs the branch cash counter: cash deposit and withdrawal): customers, staff and roles, accounts, transactions, offers, card catalogue, deposit schemes and approvals, reward rules and redemptions, reports (CSV export).
- **Support**: inbox only – view complaints, reply, set In progress / Resolved. Cannot approve loans or cards.
- **Loan officer**: loan queue – view documents, mark verified, approve/reject with remarks (approval blocked until an uploaded document is verified).
- **Card manager**: card applications – automatic eligibility checks, mark under review, approve/reject with remarks.
- **Customer**: own accounts only – transfers (cash is deposited and withdrawn at the branch by bank staff), loans, cards, FD/RD, rewards, tracking of every application.

## Modules
Offers (banner upload + expiry) · Card catalogue and applications · Rewards and loyalty (rules, tiers, redemptions) · FD/RD (calculator, apply, approve, pay instalments, mature/close) · Loan EMI calculator (Loans page and Home) · Support tickets · Reports.

## Layout
`djangoapp/` – `models.py`, `services.py` (all money logic, atomic), `rbac.py`, `calculators.py`, `views*.py`, `templates/`, `static/`, `tests.py`, `management/commands/seed_demo.py`. `database/` – SQL schema and queries.

Rates, fees and offers are illustrative demo data.

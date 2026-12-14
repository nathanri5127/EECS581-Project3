# Runway Financial
 
A financial planner that uses Monte Carlo simulation to give budgeting advice for people with unpredictable pay (gig work, freelance, seasonal income).
 
**Live demo:** https://drive.google.com/file/d/1UH345Hpo0sEtBCQkieJoQSxi3j5LG7jN/view?usp=sharing
 
### Project 3 Team
**Project Lead:** Nathan Richardson

**Development Team:** Aidan Prather, Dillon Figueredo, Fabrizio Gonzalez, Maxwell Phachanla

**Testing:** Warren Tan

**Documentation:** Cyn Tran
 
## What it does
 
Runway Financial analyzes the income and expesnes of bank CSV files uploaded by users. Based off the data, the application determines the spending patterns of the user on the shot-term and monthly level. Monte Carlo is also used to project the future balance of the user as a framkework for budgeting.
 
Main features:
 
- Account registration and login
- Transaction import / entry and categorization
- Dashboard summarizing income, spending and categories
- Monte Carlo projection and budgeting recommendations
 
 
## Tech stack
 
- Python, Flask, Flask-Login, Flask-SQLAlchemy, Flask-Migrate (Alembic)
- PostgreSQL
- pandas and NumPy for analysis and simulation
- cryptography (Fernet) for field-level encryption
- gunicorn for production serving, Render for hosting
- pytest for tests
 
## Project structure
 
```
app.py            Application entry point and app factory
config.py         Loads environment variables and Flask settings
extensions.py     Shared Flask extensions (database, login, migrate)
models/           Database models
routes/           Request handlers (pages and endpoints)
services/         Business logic (analysis, Monte Carlo, encryption)
templates/        HTML templates (Jinja2)
static/css/       Stylesheets
migrations/       Database migration scripts
tests/            Automated tests
Documentation/    Project documentation
Procfile          Tells the host how to start the app
start.sh          Runs migrations, then starts gunicorn
.env.example      Template for required environment variables
```
 
## Running it locally
 
You need Python 3 and a PostgreSQL database you can connect to.
 
```bash
# 1. Clone and enter the project
git clone https://github.com/nathanri5127/EECS581-Project3.git
cd EECS581-Project3
 
# 2. Create a virtual environment and install dependencies
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
 
# 3. Configure environment variables
cp .env.example .env
# Edit .env and set SECRET_KEY, FERNET_KEY and DATABASE_URL (see below)
 
# 4. Create the database tables
python -m flask db upgrade
 
# 5. Run the app (debug mode is for local use only)
python app.py
```
 
### Environment variables
 
| Variable       | Purpose                                                                 |
| -------------- | ----------------------------------------------------------------------- |
| `SECRET_KEY`   | Signs session cookies. Use a unique random value.                       |
| `FERNET_KEY`   | Encrypts transaction data. Keep a protected backup; if it is lost, encrypted data cannot be recovered. |
| `DATABASE_URL` | PostgreSQL connection string, e.g. `postgresql+psycopg2://user:password@host/dbname` |
 
Generate keys with:
 
```bash
python -c "from secrets import token_urlsafe; print(token_urlsafe(32))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
 
 
## Deployment
 
The app is deployed on Render (https://eecs581-project3.onrender.com/) and redeploys automatically on every push to `main`.
 
- **Build command:** `pip install -r requirements.txt`
- **Start command:** `sh start.sh` (applies migrations, then starts gunicorn on `$PORT`)
- **Environment variables:** `SECRET_KEY`, `FERNET_KEY` and `DATABASE_URL` are set in the Render dashboard
- **Database:** a managed PostgreSQL instance. Free instances may expire, so check its status in Render.
 

## Security
 
- Passwords are stored as Werkzeug password hashes
- Transaction date, description, amount and category are encrypted with Fernet before they are written to the database.
- Debug mode is always off in the deployed app.
- Session cookies are secure, HTTP-only and SameSite=Lax.
- The database connection requires TLS for PostgreSQL.
 
If you change `FERNET_KEY`, existing encrypted transactions become unreadable.
 
## Documentation
 
See the `Documentation/` folder for test cases, test csv files, and design details of each feature.

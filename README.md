# ICEBACK FOOTBALL AI

Worldwide football analytics dashboard with free signals and a VIP member view. This project estimates match-market probabilities from stored results; it does **not** identify or promise fixed matches, guaranteed wins, or risk-free bets.

## Stack
- FastAPI + Jinja2 responsive dashboard
- PostgreSQL on Render (SQLite locally)
- API-Football / API-Sports fixture feed
- Poisson goal model based on recent stored team results
- Free signal filter and shared-code VIP beta access

## Local setup
1. Install Python 3.11+.
2. Create a virtual environment and install dependencies:
   `python -m venv .venv`
   `# Windows: .venv\\Scripts\\Activate.ps1`
   `pip install -r requirements.txt`
3. Copy `.env.example` to `.env` and set a long random SECRET_KEY, ADMIN_API_KEY, and VIP_ACCESS_CODE.
4. Add an API-Football key as API_FOOTBALL_KEY. Without it, the dashboard stays in an honest empty state.
5. Run `uvicorn app:app --reload`.

## Populate fixtures
Call the protected sync endpoint after setting the provider key:
`curl -X POST http://localhost:8000/api/sync -H "X-Admin-Key: YOUR_ADMIN_API_KEY"`
The sync collects recent completed fixtures and upcoming fixtures. API provider quotas and plan limits apply. The initial sync can take time because it requests each date in the configured range.

## Render deployment
1. Push this repository to GitHub.
2. Open https://dashboard.render.com/blueprint/new?repo=https://github.com/icebackm-max/iceback-betting-bot
3. Review the Blueprint resources and costs before applying. It provisions a web service and PostgreSQL database.
4. Set API_FOOTBALL_KEY and VIP_ACCESS_CODE in the Render service environment. Never commit secrets.
5. After deploy, open the app's `/health` endpoint.
6. Copy ADMIN_API_KEY from the Render service environment (do not share it) and call `POST /api/sync` with header `X-Admin-Key`.

## Environment variables
- `DATABASE_URL`: automatically connected by Render; SQLite by default locally
- `SECRET_KEY`: signed VIP cookie secret
- `ADMIN_API_KEY`: protects fixture sync
- `VIP_ACCESS_CODE`: shared beta code for VIP access
- `API_FOOTBALL_KEY`: API-Sports key, required for real fixtures/results
- `DATA_LOOKBACK_DAYS`: historical fixture window (default 30)
- `DATA_LOOKAHEAD_DAYS`: future fixture window (default 7)
- `MIN_SIGNAL_PROBABILITY`: minimum probability for free signal display (default 0.60)

## API
- `GET /`: dashboard
- `GET /health`: health check
- `GET /api/stats`: data coverage
- `GET /api/signals`: current estimates (free filter unless VIP cookie)
- `POST /api/sync`: fetch fixtures; requires `X-Admin-Key`
- `POST /vip/activate`: activate VIP beta code

## Model limitations
The first version uses a simple Poisson model and rolling team scoring/conceding averages. It does not yet account for lineups, injuries, weather, bookmaker odds, market movement, or calibrated league-specific priors. Small samples are flagged and filtered. Probabilities are estimates, not confidence guarantees. Bet-builder legs are not assumed independent and are not marketed as certain.

## Next milestones
1. Add scheduled fixture ingestion and retries.
2. Add team/league-aware model calibration and walk-forward backtesting.
3. Add settled prediction ledger, Brier score, ROI and transparent accuracy reporting.
4. Add individual user accounts and payment-provider integration before selling VIP subscriptions.
5. Add odds feeds and correlation-aware bet-builder probability calculations.

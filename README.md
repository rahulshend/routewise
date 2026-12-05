# RouteWise – Weather-Aware Truck Routing

A truck driver enters an origin, destination, departure time and load weight. The app builds up to 3 routes,
samples weather at every 10 / 25 / 50 miles using the truck's **estimated arrival time at each checkpoint**,
classifies the weather risk with the assignment's thresholds and load rules, and recommends the best route.

**Stack:** React (Vite) + Leaflet · Django (no database) · OSRM (routing) · Nominatim/OpenStreetMap (geocoding) · Open-Meteo (weather)

## Run locally

```bash
# 1. Backend (http://localhost:8000)
cd backend
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py test          # 16 unit tests for the risk and recommendation logic
python manage.py runserver

# 2. Frontend (http://localhost:5173), in a second terminal
cd frontend
npm install
npm run dev                    # /api is proxied to Django
```

## How it works

1. `POST /api/plan/` with `origin, destination, departure (ISO), load_lb, interval_mi (10|25|50)`.
2. **Geocode** both places (Nominatim), then ask **OSRM** for up to 3 alternative routes.
3. **Checkpoints** are placed at mile 0, every interval, and the destination, interpolated along the route geometry.
   Each checkpoint represents the road halfway to its neighbours (`segment_miles`), so "miles" in the stats are real road miles.
4. **ETA** at a checkpoint = departure + (mile / route length) x truck travel time. Truck time = OSRM car time x 1.15.
5. **Weather** (Open-Meteo hourly: gusts, rain + showers, snowfall) is read for the hour of each ETA.
6. **Risk** per checkpoint = worst of wind / rain / snow level, then the load rules are applied (`backend/routing/risk.py`).
7. **Recommendation** sorts routes by, in order: Severe miles, High miles, average risk, travel time (`planner.py`).
8. **Heatmap**: every checkpoint also gets risk for each of the 48 hours after departure. The slider recolours a
   corridor drawn along all routes; the checkbox switches back to "risk at truck ETA".

### Risk rules (as implemented)

| Condition | Low | Moderate | High | Severe | No Travel |
|---|---|---|---|---|---|
| Wind (mph) | <25 | 25-34 | 35-44 | 45-54 | >=55 |
| Rain (in/hr) | <0.10 | 0.10-0.25 | 0.25-0.50 | 0.50-1.00 | >1.00 |
| Snow (in/hr) | <0.5 | 0.5-1.0 | 1.0-2.0 | 2.0-3.0 | >3.0 |

Load rules: wind >=55 -> No Travel (any load) · wind 45-54 and load >30,000 lb -> No Travel · wind 35-44 and load >40,000 lb -> Severe.
Load rules can only raise a level, never lower it.

### Assumptions (decisions where the brief was open)

- **Shared boundary values** (e.g. exactly 0.25 in/hr) go to the lower level; the table's upper edge is inclusive.
- **Wind = gusts** (`wind_gusts_10m`), the safer choice for a loaded trailer. Change `WIND_FIELD` in `services.py` for sustained wind.
- **No Travel miles are ranked first.** A route you cannot legally drive is worse than any Severe route, so No Travel miles are compared before Severe miles. "Severe miles" counts only Severe level.
- **Average risk** is mile-weighted on the 0-4 scale (Low=0 ... No Travel=4).
- Departure must be within 7 days (forecast range). OSRM sometimes returns fewer than 3 routes; the app then shows what it got and says so.
- Public demo servers (OSRM, Nominatim) are used; for production traffic use your own instances or a paid provider.

## Deploy

**Backend (Render / Railway / Fly):** root `backend`, build `pip install -r requirements.txt`, start
`gunicorn config.wsgi`. Environment: `DJANGO_DEBUG=0`, `DJANGO_SECRET_KEY=<random>`,
`DJANGO_ALLOWED_HOSTS=<your-backend-host>`, `CORS_ORIGINS=https://<your-frontend-host>`.

**Frontend (Vercel / Netlify):** root `frontend`, build `npm run build`, output `dist`.
Environment: `VITE_API_URL=https://<your-backend-host>/api`.

## Project layout

```
backend/routing/risk.py       risk thresholds + load rules
backend/routing/planner.py    checkpoints, ETAs, route summary, ranking
backend/routing/services.py   OSRM / Nominatim / Open-Meteo clients
backend/routing/tests.py      unit + pipeline tests (no network needed)
frontend/src/App.jsx          form, route cards, slider, checkpoint table
frontend/src/MapView.jsx      Leaflet map, route lines, checkpoints, heat corridor
```

## Loom walkthrough outline (5-10 min)

1. Demo: enter a trip, show 3 routes, the recommendation and why it won (1.5 min)
2. Map: checkpoints, ETAs, risk colours, route comparison (1.5 min)
3. Heatmap: drag the 0-48 h slider, then switch back to ETA mode (1.5 min)
4. Code: `risk.py` thresholds and load rules, `planner.py` ranking, tests (3 min)
5. Assumptions and what you would improve (1 min)

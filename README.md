# Bay Area rentals map

A one-page map of places for rent from San Francisco out to Santa Rosa, Sacramento, Modesto and Monterey, for an April or May move on a 6 to 12 month lease. Click a dot for the listing's details, or switch to "Typical rent by town" to compare 24 towns.

## How it updates

`.github/workflows/refresh.yml` runs every day at about 6 AM Pacific.

- **Listings (`refresh.py`):** twice a month (the 14th and 28th) it does a full sweep: every active listing in all 7 areas, 500 per request, up to 4 requests (2,000 listings) per area. When the sweep finishes, it replaces the map's listings, so places that came off the market drop off. A sweep only starts when the month has enough requests left for a whole one (plus 3 for town rents); otherwise it waits for the 1st. If an error or the budget stops it partway, it resumes on the next run and the map keeps the previous sweep until then. It never uses more than 48 of RentCast's 50 free monthly requests.
- **Typical rent:** requests left over after the two sweeps refresh up to two towns a day, oldest first, each at most every 180 days. RentCast's free plan has 50 requests per billing period, which runs from the 13th to the 13th (the sign-up day), and requests past that are charged. The refresh counts by that period, keeps 2 spare, and both sweep days sit inside one period. Two sweeps use about 46 of the 48, so after the first fill town rents update only a few times a year.
- **Crime rates (`fetch_crime.py`):** when crime.json is missing or over 120 days old, it pulls each town's police department's reported violent and property offenses for the latest full year from the FBI Crime Data Explorer and shows them per 1,000 residents on the town card. Town averages, not a safety score.

## Setup

1. RentCast key (free Developer plan) saved as the repository secret `RENTCAST_API_KEY`.
2. FBI key: a free api.data.gov key saved as the repository secret `FBI_API_KEY`.
3. Settings > Pages > Source: GitHub Actions.
4. Actions > "Refresh listings and publish" > Run workflow to refresh now.

## Files

- `index.html`: the page (Leaflet map, OpenStreetMap street tiles).
- `refresh.py`, `config.json`: the daily fetch; areas, towns and budget live in `config.json`.
- `listings.json`: the data the page reads.
- `fetch_crime.py`: the yearly FBI crime-rate fetch.
- `tests/`: `python3 tests/test_sweep.py .` simulates two months of sweeps against a fake RentCast (budget, resume after errors, per-area cap); `python3 tests/test_schedule.py .` replays the real Dec 2026 state through March and checks each billing period stays at or under 48; `python3 tests/test_crime.py .` checks the crime math against a fake FBI response.

Map data © OpenStreetMap contributors. Listings and rents from RentCast. Crime counts from the FBI Crime Data Explorer.

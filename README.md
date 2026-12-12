# Bay Area rentals map

A one-page map of places for rent from San Francisco out to Santa Rosa, Sacramento, Modesto and Monterey, for an April or May move on a 6 to 12 month lease. Click a dot for the listing's details, or switch to "Typical rent by town" to compare 24 towns.

## How it updates

`.github/workflows/refresh.yml` runs every day at about 6 AM Pacific. It runs `refresh.py`, which:

- pulls the newest listings for one of 7 areas (a different area each day, so all 7 refresh every week),
- refreshes typical rent for one town when the monthly budget allows,
- stays inside RentCast's free plan of 50 requests a month (it stops at 48),
- drops listings not seen for 9 days.

Then it saves `listings.json` back to the repository and republishes the page.

## Setup

1. Get a free RentCast API key (Developer plan, $0 for 50 requests a month).
2. In this repository: Settings > Secrets and variables > Actions > New repository secret, name `RENTCAST_API_KEY`, paste the key. The key never goes in the code.
3. Settings > Pages > Build and deployment > Source: GitHub Actions.
4. Actions > "Refresh listings and publish" > Run workflow, to fill the map now.

Until a key is set, the page shows clearly labeled sample places.

## Files

- `index.html`: the page (Leaflet map, OpenStreetMap street tiles).
- `refresh.py`, `config.json`: the daily fetch; areas, towns and budget live in `config.json`.
- `listings.json`: the data the page reads.
- `test_refresh_month.py`: simulates a month of daily runs against a fake RentCast to check the request budget.

Map data © OpenStreetMap contributors. Listings and rents from RentCast.

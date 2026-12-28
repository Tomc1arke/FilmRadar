import os
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv

load_dotenv()
API_KEY = os.getenv("STREAMING_API_KEY")
if not API_KEY:
    raise SystemExit("STREAMING_API_KEY was not found in your .env file")

URL = "https://api.movieofthenight.com/v4/changes"
MAX_PAGES = 5  # protects your 1,000 free requests a month


def get_changes(country, change_type):
    """Return (movies, more_available) for Netflix in one country."""
    params = {
        "country": country,
        "catalogs": "netflix",
        "change_type": change_type,  # "expiring" or "upcoming"
        "item_type": "show",
        "show_type": "movie",
        "include_unknown_dates": "true",
    }
    movies = []
    for _ in range(MAX_PAGES):
        response = requests.get(
            URL, headers={"X-API-Key": API_KEY}, params=params, timeout=30
        )
        if not response.ok:
            raise SystemExit(f"API error {response.status_code}: {response.text}")
        data = response.json()

        for change in data["changes"]:
            show = data["shows"][change["showId"]]
            timestamp = change.get("timestamp")
            date = (
                datetime.fromtimestamp(timestamp, timezone.utc).strftime("%Y-%m-%d")
                if timestamp
                else "date unknown"
            )
            movies.append((date, show["title"], show.get("releaseYear")))

        if not data["hasMore"]:
            return movies, False
        params["cursor"] = data["nextCursor"]
    return movies, True


checks = [
    ("Coming to Netflix Ireland", "ie", "upcoming"),
    ("Leaving Netflix Ireland", "ie", "expiring"),
    ("Leaving Netflix US (for comparison)", "us", "expiring"),
]

for label, country, change_type in checks:
    movies, more = get_changes(country, change_type)
    print(f"\n{label}: {len(movies)}{'+' if more else ''} movies")
    for date, title, year in movies[:10]:
        print(f"  {date}  {title} ({year})")
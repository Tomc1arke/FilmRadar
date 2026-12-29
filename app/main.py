import sqlite3
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "filmradar.db"
STATIC_DIR = Path(__file__).resolve().parent / "static"

# Movies from the newest snapshot. Dates that have already passed are left out,
# in case the daily update has not run for a while.
MOVIES_SQL = """
SELECT m.id, m.title, m.release_year, c.change_type, c.change_date,
       d.overview, d.runtime, d.poster_path, d.tmdb_rating, d.tmdb_votes,
       (SELECT GROUP_CONCAT(genre, ', ') FROM movie_genres g
        WHERE g.movie_id = m.id) AS genres
FROM changes c
JOIN movies m ON m.id = c.movie_id
LEFT JOIN movie_details d ON d.movie_id = m.id
WHERE c.country = ? AND c.service = ? AND c.snapshot_date = ?
  AND (c.change_date IS NULL OR c.change_date >= ?)
ORDER BY c.change_date IS NULL, c.change_date, m.title
"""

app = FastAPI(title="FilmRadar")


@app.get("/api/movies")
def get_movies(country: str = "ie", service: str = "netflix"):
    """Movies leaving and coming to one service in one country."""
    if not DB_PATH.exists():
        raise HTTPException(503, "No database yet. Run scripts/daily_update.py")

    # mode=ro opens the database read-only, so the website can never change it
    db = sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        snapshot = db.execute(
            "SELECT MAX(snapshot_date) FROM changes WHERE country = ? AND service = ?",
            (country, service),
        ).fetchone()[0]
        if snapshot is None:
            raise HTTPException(404, f"No data for {service} in {country}")
        rows = db.execute(
            MOVIES_SQL, (country, service, snapshot, date.today().isoformat())
        ).fetchall()
    finally:
        db.close()

    movies = [dict(row) for row in rows]
    return {
        "updated": snapshot,
        "leaving": [m for m in movies if m["change_type"] == "expiring"],
        "coming": [m for m in movies if m["change_type"] == "upcoming"],
    }


# Serves index.html, style.css and app.js. Keep this last, because it catches
# every address that no function above has claimed.
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
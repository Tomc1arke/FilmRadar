const POSTER_URL = "https://image.tmdb.org/t/p/w342";
const MIN_VOTES = 100; // a rating from fewer people than this is not reliable

const list = document.querySelector("#movies");
const message = document.querySelector("#message");
const sortMenu = document.querySelector("#sort");
const buttons = document.querySelectorAll("button[data-list]");

let data = null;
let current = "leaving"; // or "coming"

function formatDate(day) {
  // "2027-01-09" becomes "Sat 9 Jan 2027"
  return new Date(day + "T00:00:00").toLocaleDateString("en-IE", {
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

function dateText(movie) {
  const word = current === "leaving" ? "Leaves" : "Arrives";
  return movie.change_date
    ? `${word} ${formatDate(movie.change_date)}`
    : `${word}: date to be confirmed`;
}

function ratingText(movie) {
  if (!movie.tmdb_votes) return "No TMDB rating yet";
  const votes = movie.tmdb_votes.toLocaleString("en-IE");
  const word = movie.tmdb_votes === 1 ? "vote" : "votes";
  return `TMDB ${movie.tmdb_rating.toFixed(1)}/10 (${votes} ${word})`;
}

// textContent shows text exactly as it is, so a title can never run as code
function addText(parent, tag, className, text) {
  if (!text) return;
  const element = document.createElement(tag);
  element.className = className;
  element.textContent = text;
  parent.append(element);
}

function makeCard(movie) {
  const card = document.createElement("li");
  card.className = "movie";

  const poster = document.createElement(movie.poster_path ? "img" : "div");
  poster.className = "poster";
  if (movie.poster_path) {
    poster.loading = "lazy"; // only download posters as they scroll into view
    poster.alt = "";
    poster.src = POSTER_URL + movie.poster_path;
  }

  const info = document.createElement("div");
  const runtime = movie.runtime ? `${movie.runtime} min` : null;
  addText(info, "p", "date", dateText(movie));
  addText(info, "h2", "", movie.title);
  addText(info, "p", "facts",
    [movie.release_year, runtime, movie.genres].filter(Boolean).join(" · "));
  addText(info, "p", "rating", ratingText(movie));
  addText(info, "p", "overview", movie.overview);

  card.append(poster, info);
  return card;
}

function sortValue(movie) {
  return movie.tmdb_votes >= MIN_VOTES ? movie.tmdb_rating : -1;
}

function show() {
  if (!data) return;
  const movies = [...data[current]]; // already in date order
  const byRating = sortMenu.value === "rating";
  if (byRating) movies.sort((a, b) => sortValue(b) - sortValue(a));

  message.textContent = `${movies.length} movies ${current}`
    + (byRating ? `. Movies with fewer than ${MIN_VOTES} votes are at the end.` : "");
  list.replaceChildren(...movies.map(makeCard));
  for (const button of buttons) {
    button.setAttribute("aria-pressed", String(button.dataset.list === current));
  }
}

async function load() {
  try {
    const response = await fetch("/api/movies?country=ie&service=netflix");
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail);
    data = body;
    document.querySelector("#updated").textContent =
      `Updated ${formatDate(data.updated)}.`;
    show();
  } catch (error) {
    message.textContent = `Could not load movies: ${error.message}`;
  }
}

for (const button of buttons) {
  button.addEventListener("click", () => {
    current = button.dataset.list;
    show();
  });
}
sortMenu.addEventListener("change", show);
load();
const POSTER_URL = "https://image.tmdb.org/t/p/w342";
const SERVICE = { country: "ie", service: "netflix" };

// The sort choices for each list. The first one is used to begin with.
const SORTS = {
  all: { popular: "Most popular", rating: "TMDB rating", newest: "Newest", title: "Title A to Z" },
  leaving: { date: "Date", rating: "TMDB rating", title: "Title A to Z" },
  coming: { date: "Date", rating: "TMDB rating", title: "Title A to Z" },
};

const list = document.querySelector("#movies");
const message = document.querySelector("#message");
const searchBox = document.querySelector("#search");
const genreMenu = document.querySelector("#genre");
const sortMenu = document.querySelector("#sort");
const moreButton = document.querySelector("#more");
const buttons = document.querySelectorAll("button[data-list]");

let current = "all"; // or "leaving" or "coming"
let page = 1;
let latestRequest = 0;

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
  if (!movie.change_type) return null; // not leaving or coming
  const word = movie.change_type === "expiring" ? "Leaves" : "Arrives";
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

function countText(total) {
  const count = `${total.toLocaleString("en-IE")} ${total === 1 ? "movie" : "movies"}`;
  const where = { all: "on Netflix Ireland", leaving: "leaving", coming: "coming" }[current];
  const search = searchBox.value.trim();
  return `${count} ${where}`
    + (genreMenu.value ? ` in ${genreMenu.value}` : "")
    + (search ? ` matching “${search}”` : "")
    + (sortMenu.value === "rating" ? ". Movies with fewer than 100 votes are at the end." : "");
}

async function getJson(path, params) {
  const response = await fetch(`${path}?${new URLSearchParams({ ...SERVICE, ...params })}`);
  const body = await response.json();
  if (!response.ok) throw new Error(body.detail);
  return body;
}

async function load(nextPage = 1) {
  // If you type quickly, an old answer can arrive after a newer one. Ignore it.
  const request = ++latestRequest;
  try {
    const data = await getJson("/api/movies", {
      show: current,
      search: searchBox.value,
      genre: genreMenu.value,
      sort: sortMenu.value,
      page: nextPage,
    });
    if (request !== latestRequest) return;

    page = nextPage;
    if (page === 1) list.replaceChildren();
    list.append(...data.movies.map(makeCard));
    message.textContent = countText(data.total);
    moreButton.hidden = !data.has_more;
    document.querySelector("#updated").textContent = `Updated ${formatDate(data.updated)}.`;
  } catch (error) {
    if (request !== latestRequest) return;
    message.textContent = `Could not load movies: ${error.message}`;
  }
}

function chooseList(name) {
  current = name;
  for (const button of buttons) {
    button.setAttribute("aria-pressed", String(button.dataset.list === name));
  }
  const options = Object.entries(SORTS[name]);
  sortMenu.replaceChildren(...options.map(([value, text]) => new Option(text, value)));
  load();
}

async function fillGenres() {
  try {
    const genres = await getJson("/api/genres");
    genreMenu.append(...genres.map((genre) => new Option(genre, genre)));
  } catch (error) {
    console.error("Could not load genres:", error);
  }
}

for (const button of buttons) {
  button.addEventListener("click", () => chooseList(button.dataset.list));
}
let typing;
searchBox.addEventListener("input", () => {
  clearTimeout(typing);
  typing = setTimeout(() => load(), 250); // wait for a pause in the typing
});
genreMenu.addEventListener("change", () => load());
sortMenu.addEventListener("change", () => load());
moreButton.addEventListener("click", () => load(page + 1));

fillGenres();
chooseList("all");

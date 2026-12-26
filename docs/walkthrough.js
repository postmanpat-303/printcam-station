"use strict";

const film = document.getElementById("film");
const notice = document.getElementById("notice");
const chapters = Array.from(document.querySelectorAll("[data-seconds]"));
function mark() {
  let selected = chapters[0];
  for (const link of chapters) {
    link.removeAttribute("aria-current");
    if (Number(link.dataset.seconds) <= film.currentTime) selected = link;
  }
  selected.setAttribute("aria-current","true");
}
function seek(link, play) {
  const at = Number(link.dataset.seconds);
  if (!Number.isFinite(at) || at < 0 || at >= 48) return;
  film.currentTime = at;
  notice.textContent = "";
  if (play) {
    if (film.getBoundingClientRect().top < 0) film.scrollIntoView({block:"start"});
    film.play().catch(error => {
      if (error.name !== "AbortError") {
        notice.textContent = "If the player is unavailable, save the MP4 or follow the written steps.";
      }
    });
  } else if (film.readyState === 0) {
    film.preload = "metadata";
  }
}
function goToLink() {
  const link = chapters.find(item => item.hash === location.hash);
  if (link) seek(link, false);
}
for (const link of chapters) {
  link.addEventListener("click", event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    history.replaceState(null, "", link.hash);
    seek(link, true);
  });
}
film.addEventListener("timeupdate", mark);
film.addEventListener("loadedmetadata", mark);
window.addEventListener("hashchange", goToLink);
goToLink();
mark();

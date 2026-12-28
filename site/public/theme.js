// Runs before the page is drawn, so a saved theme never flashes.
try {
  const saved = localStorage.getItem("theme");
  if (saved === "dark" || saved === "light") document.documentElement.dataset.theme = saved;
} catch {
  // Storage can be switched off. The system theme is used then.
}
document.documentElement.classList.add("js");

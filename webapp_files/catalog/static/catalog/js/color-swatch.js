// Color square next to the route color dropdown (route import page).
// Each <select data-color-swatch="<swatch id>"> has options with
// data-hex="#FF0000" (see ColorSelect in forms.py). This fills the square
// with the chosen option's color, and hides it when no color is chosen.
// The square is decorative (aria-hidden): the option text already says
// the color name and hex code.
document.querySelectorAll("select[data-color-swatch]").forEach(function (select) {
  const swatch = document.getElementById(select.dataset.colorSwatch);
  if (!swatch) return;
  function update() {
    const hex = select.selectedOptions[0]?.dataset.hex;
    swatch.hidden = !hex;
    swatch.style.backgroundColor = hex || "";
  }
  select.addEventListener("change", update);
  update();
});

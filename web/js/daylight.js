/* The first page has two lights: a sunny morning by day, candlelight in the evening.
   It is a script of the old kind in the head, so that the page is never drawn in
   the wrong light first. The game itself keeps the look that the player chose. */
{
  const hour = new Date().getHours();
  const isDay = hour >= 7 && hour < 18;
  document.documentElement.dataset.light = isDay ? "day" : "evening";
  if (isDay) document.querySelector('meta[name="theme-color"]').content = "#EFE3CD";
}

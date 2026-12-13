window.__ruojingReady = false;
fetch('tuning.json').then(response => response.json()).then(config => {
  const tuning = Object.fromEntries(config.parameters.map(item => [item.id, item.value]));
  startTide(tuning);
  window.__ruojingReady = true;
});

// Run only the last action in a burst. Explicit actions can cancel the timer.
export function debounce(action, delay) {
  let timer;
  const schedule = () => {
    clearTimeout(timer);
    timer = setTimeout(action, delay);
  };
  schedule.cancel = () => clearTimeout(timer);
  return schedule;
}

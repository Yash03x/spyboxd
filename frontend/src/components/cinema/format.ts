export function count(n: number, noun: string, plural = noun + 's') {
  return `${n.toLocaleString('en-US')} ${n === 1 ? noun : plural}`;
}

export function dayLabel(date: string, year = false) {
  return new Date(date + 'T00:00:00Z').toLocaleDateString('en-US', {
    day: 'numeric', month: 'short', year: year ? 'numeric' : undefined, timeZone: 'UTC',
  });
}

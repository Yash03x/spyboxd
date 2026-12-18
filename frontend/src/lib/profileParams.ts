/** Preserve the requested order; never add a profile outside the current scope. */
export function requestedProfiles(values: string[], available: string[]) {
  const names = new Map(available.map(name => [name.toLowerCase(), name]));
  const result = new Set<string>();
  for (const raw of values.flatMap(value => value.split(','))) {
    const name = names.get(raw.trim().toLowerCase());
    if (name) result.add(name);
  }
  return [...result];
}

/** No profiles parameter means "use defaults"; profiles= means "none available". */
export function explicitGroup(profiles: string[]) {
  return profiles.length ? profiles : [''];
}

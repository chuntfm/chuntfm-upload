// Reading the field for the hosts on Mixcloud. Pure function, no DOM.
const MAX_HOSTS = 2;
const USERNAME = /^[A-Za-z0-9_-]{1,50}$/;
const PROFILE = /^(?:https?:\/\/)?(?:(?:www|m)\.)?mixcloud\.com\/([^/?#]+)/i;

// Usernames separated by commas. "@name" and the address of a profile count as the name.
// Returns the usernames and the first problem as a sentence, or null.
export function parseHosts(text) {
  const hosts = String(text ?? "").split(",").map((entry) => {
    const name = entry.trim();
    return (PROFILE.exec(name)?.[1] ?? name).replace(/^[\s@]+/, "");
  }).filter(Boolean);
  const wrong = hosts.find((name) => !USERNAME.test(name));
  const names = hosts.map((name) => name.toLowerCase());
  const twice = hosts.find((name, index) => names.indexOf(names[index]) < index);
  let problem = null;
  if (wrong) problem = `"${wrong}" is not a Mixcloud username. Use up to 50 letters from a to z, numbers, hyphens and underscores. Separate two usernames with a comma.`;
  else if (twice) problem = `You entered "${twice}" twice. Remove one of them.`;
  else if (hosts.length > MAX_HOSTS) problem = `You entered ${hosts.length} usernames. Remove some, so that at most ${MAX_HOSTS} are left.`;
  return { hosts, problem };
}

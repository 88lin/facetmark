/** Where an omnibox Enter goes: an explicit URL, or the full workbench search page. */
export function omniboxTargetUrl(input: string, endpoint: string): string {
  const trimmed = input.trim();
  if (/^https?:\/\//i.test(trimmed)) return trimmed;
  const base = endpoint.replace(/\/+$/, "");
  if (!trimmed) return `${base}/app`;
  return `${base}/app?q=${encodeURIComponent(trimmed)}`;
}

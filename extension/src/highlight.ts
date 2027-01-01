export type HighlightSegment = { text: string; mark: boolean };

export function highlightSegments(text: string, terms: readonly string[]): HighlightSegment[] {
  if (!text) return [];
  const chosen: string[] = [];
  const seen = new Set<string>();
  for (const raw of terms) {
    const term = raw.trim();
    const key = term.toLowerCase();
    if (!term || seen.has(key)) continue;
    seen.add(key);
    chosen.push(term);
  }
  chosen.sort((a, b) => b.length - a.length);
  const limited = chosen.slice(0, 12);
  if (!limited.length) return [{ text, mark: false }];
  const escaped = limited.map((term) => term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const pattern = new RegExp(`(${escaped.join("|")})`, "gi");
  return text
    .split(pattern)
    .map((part, index) => ({ text: part, mark: index % 2 === 1 }))
    .filter((part) => part.text.length > 0);
}

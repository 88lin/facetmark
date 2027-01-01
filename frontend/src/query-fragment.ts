export function querySuggestionContext(text: string): { fragment: string; prefix: string } {
  const matched = text.match(/(?:^|\s)(-?\w+:(?:"[^"]*"|[^\s]*)|[^\s]+)$/)?.[1] || "";
  const fieldToken = /^-?\w+:/.test(matched);
  if (!fieldToken && matched.endsWith('"')) {
    const prefix = !text || /\s$/.test(text) ? text : text + " ";
    return { fragment: "", prefix };
  }
  return { fragment: matched, prefix: text.slice(0, text.length - matched.length) };
}

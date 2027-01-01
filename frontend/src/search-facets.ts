export type FacetTranslator = (zh: string, en: string) => string;

const FACET_TEXT: Record<string, { zh: string; en: string }> = {
  lex_seg: { zh: "分词关键词", en: "Keyword tokens" },
  lex_tri: { zh: "子串匹配", en: "Substring match" },
  content: { zh: "正文语义向量", en: "Content vector" },
  intent: { zh: "问题向量", en: "Intent vector" },
  url: { zh: "网址匹配", en: "URL match" },
};

export function facetLabel(name: string, t: FacetTranslator): string {
  const entry = FACET_TEXT[name];
  return entry ? t(entry.zh, entry.en) : name;
}

export function facetLabels(names: readonly string[], t: FacetTranslator): string {
  return names.map((name) => facetLabel(name, t)).join(" · ");
}

import { CapsuleButton } from "./ui/controls";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { flushSync } from "react-dom";
import {
  ArrowDown,
  ArrowLeft,
  ArrowUp,
  ArrowUpRight,
  BookOpen,
  ChevronDown,
  FileText,
  Folder,
  Maximize2,
  MessageCircle,
  Minimize2,
  Minus,
  PanelRightClose,
  Pencil,
  Plus,
  Sparkles,
  SlidersHorizontal,
  Tags,
  Trash2,
} from "lucide-react";
import { type Bookmark, post, safeUrl } from "./api";
import { useText, type Language } from "./locale";
import { SearchExplanation } from "./SearchTools";
import { RelationGraph } from "./RelationGraph";
import { ScrollProgress } from "./components/ui/scroll-progress";
import { ReaderOutline } from "./components/ui/reader-outline";
import { scrollToReaderSection } from "./components/ui/reader-section";
import { useTabIndicator } from "./motion";
import { type LibraryAction } from "./LibraryTools";
import ReaderNotes from "./ReaderNotes";
import { useReducedMotion } from "./useReducedMotion";
import { useMediaQuery } from "./useMediaQuery";

export function Skeleton({ rows = false }: { rows?: boolean }) {
  return (
    <div className={rows ? "skeleton-list" : "skeleton-article"} aria-hidden="true">
      {Array.from({ length: rows ? 6 : 4 }, (_, i) => (
        <div className="skeleton-group" key={i}>
          <span />
          <span />
          <span />
        </div>
      ))}
    </div>
  );
}

function SourceTextInput({ record, disabled, onSaved }: { record: Bookmark; disabled: boolean; onSaved: () => void }) {
  const t = useText();
  const [body, setBody] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  return <details className="reader-source-input">
    <summary>{t("粘贴网页正文", "Paste source text")}</summary>
    <form onSubmit={async event => {
      event.preventDefault();
      if (saving || disabled || !body.trim()) return;
      setSaving(true);
      setError("");
      try {
        await post(`/admin/library/bookmarks/${record.bookmark_id}/source`, { url: record.url, body });
        onSaved();
      } catch (failure) {
        setError(String(failure));
      } finally {
        setSaving(false);
      }
    }}>
      <textarea aria-label={t("网页正文", "Page source text")} maxLength={250000} rows={5} required
        value={body} onChange={event => setBody(event.target.value)} disabled={saving}/>
      <CapsuleButton type="submit" className="secondary" disabled={disabled || saving || !body.trim()}>
        {saving ? t("正在保存…", "Saving…") : t("保存正文", "Save source text")}
      </CapsuleButton>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  </details>;
}

export default function Reader({
  record,
  selected,
  pending,
  error,
  related,
  relatedLoading,
  relatedError,
  tab,
  setTab,
  hit,
  search,
  language,
  onClose,
  onRetry,
  onSelect,
  onQuery,
  onTag,
  focus,
  onFocus,
  canFocus,
  position,
  total,
  onPrevious,
  onNext,
  onAction,
  onSourceSaved,
  onChat,
  running,
  processingDisabled = false,
}: {
  record: Bookmark | null;
  selected: number | null;
  pending: boolean;
  error: string;
  related: Bookmark[];
  relatedLoading: boolean;
  relatedError: string;
  tab: string;
  setTab: (tab: string) => void;
  hit?: Bookmark;
  search: string;
  language: Language;
  onClose: () => void;
  onRetry: () => void;
  onSelect: (id: number) => void;
  onQuery: (query: string) => void;
  onTag: (tag: string) => void;
  focus: boolean;
  onFocus: () => void;
  canFocus: boolean;
  position: number;
  total: number;
  onPrevious?: () => void;
  onNext?: () => void;
  onAction?: (action: LibraryAction) => void;
  onSourceSaved?: () => void;
  onChat?: (record: Bookmark) => void;
  running: boolean;
  processingDisabled?: boolean;
}) {
  const t = useText();
  const reduced = useReducedMotion();
  const compact = useMediaQuery("(max-width: 719px)");
  const readingMenu = useRef<HTMLDetailsElement>(null);
  const [noteToolbar, setNoteToolbar] = useState<HTMLDivElement | null>(null);
  const [quoteSlot, setQuoteSlot] = useState<HTMLSpanElement | null>(null);
  const sourceBody = useRef<HTMLDivElement>(null);
  const scales = [.88, 1, 1.12, 1.24, 1.36];
  const [readingSize, setReadingSize] = useState(() => {
    try {
      const saved = Number(localStorage.getItem("fm-reading-size") ?? 1);
      return Number.isInteger(saved) && saved >= 0 && saved < scales.length ? saved : 1;
    } catch { return 1; }
  });
  const resizeText = (size: number) => {
    setReadingSize(size);
    try { localStorage.setItem("fm-reading-size", String(size)); } catch { /* Reading remains usable without storage. */ }
  };
  const readingAction = (action: LibraryAction) => {
    if (readingMenu.current) { readingMenu.current.open = false; readingMenu.current.querySelector("summary")?.focus(); }
    onAction?.(action);
  };
  useEffect(() => {
    const dismiss = (event: PointerEvent) => {
      if (event.target instanceof Node && readingMenu.current && !readingMenu.current.contains(event.target)) readingMenu.current.open = false;
    };
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, []);
  useLayoutEffect(() => { if (readingMenu.current) readingMenu.current.open = false; }, [selected, tab, compact]);
  const scroller = useRef<HTMLDivElement>(null);
  const sourceDetails = useRef<HTMLDetailsElement>(null);
  const sourceMatch = useRef<HTMLElement>(null);
  const [sourceExpanded, setSourceExpanded] = useState(false);
  const scrollPositions = useRef<Record<string, number>>({});
  const tabs = useTabIndicator(`${tab}-${language}`);
  const titleOnly = record?.indexed?.summary_basis === "title";
  const hasSummary = Boolean(record?.summary);
  const longSource = (record?.body_text?.length ?? 0) > 8_000;
  const paragraphs = useMemo(
    () =>
      (record?.body_text || "")
        .split(/\n\s*\n/)
        .filter((p, i) => p.trim() && (i !== 0 || p.trim() !== record?.title)),
    [record?.body_text, record?.title],
  );
  const bodyMatch = hit?.match?.source === "body" ? hit.match : undefined;
  const clue = bodyMatch?.text ?? "";
  const matchSpan = useMemo(() => {
    const body = record?.body_text || "";
    if (!body || !bodyMatch || !clue) return null;
    const exactStart = bodyMatch.start;
    const exactEnd = bodyMatch.end;
    let cursor = 0;
    let fallback: { index: number; localStart: number; length: number } | null = null;
    for (let i = 0; i < paragraphs.length; i++) {
      const raw = paragraphs[i];
      const at = body.indexOf(raw, cursor);
      if (at < 0) continue;
      cursor = at + raw.length;
      const prefix = raw.length - raw.replace(/^#{1,3}\s+/, "").length;
      const stripped = raw.slice(prefix);
      if (typeof exactStart === "number") {
        const endPos = typeof exactEnd === "number" ? exactEnd : exactStart + clue.length;
        if (exactStart >= at + prefix && endPos <= at + raw.length) {
          const localStart = exactStart - at - prefix;
          const length = endPos - exactStart;
          if (length > 0 && stripped.slice(localStart, localStart + length) === bodyMatch.text) {
            return { index: i, localStart, length };
          }
        }
      }
      if (!fallback) {
        const pos = stripped.indexOf(clue);
        if (pos >= 0) fallback = { index: i, localStart: pos, length: clue.length };
      }
    }
    return fallback;
  }, [record?.body_text, paragraphs, bodyMatch, clue]);
  const matchIndex = matchSpan?.index ?? -1;
  const markSource = (text: string, index: number) => {
    if (!matchSpan || index !== matchSpan.index) return text;
    const { localStart, length } = matchSpan;
    return <>{text.slice(0, localStart)}<mark ref={sourceMatch} tabIndex={-1}>{text.slice(localStart, localStart + length)}</mark>{text.slice(localStart + length)}</>;
  };
  // Only explicit Markdown headings become sections. Plain source text is never
  // reinterpreted as a heading merely because it happens to be short.
  const sections = useMemo(
    () => [
      { id: "reader-start", label: t("阅读开头", "Start of reading") },
      ...paragraphs.flatMap((p, i) =>
        /^#{1,3}\s+[^\n]+$/.test(p.trim())
          ? [{ id: `reader-section-${i}`, label: p.replace(/^#{1,3}\s+/, "") }]
          : [],
      ),
    ],
    [paragraphs, language],
  );
  useLayoutEffect(() => {
    scrollPositions.current = {};
    if (scroller.current) scroller.current.scrollTop = 0;
  }, [selected]);
  useLayoutEffect(() => {
    setSourceExpanded(!longSource);
  }, [selected, longSource]);
  useLayoutEffect(() => {
    if (scroller.current) scroller.current.scrollTop = scrollPositions.current[tab] || 0;
  }, [tab]);
  const changeTab = (value: string) => {
    if (scroller.current) scrollPositions.current[tab] = scroller.current.scrollTop;
    setTab(value);
  };
  const outlineSections = useMemo(() => sections.slice(1), [sections]);
  const showOutline = focus && sourceExpanded && tab === "body" && !pending && !error && outlineSections.length > 1;
  const visibleRecord = record || hit;
  const managed = Boolean(record?.managed_externally || record?.source === "karakeep");
  const canProcess = Boolean(record && !record.privacy_skipped && onAction);
  const fetchError = record?.indexed?.error || "";
  const summaryError = record?.summary_error || "";
  const noSource = summaryError.endsWith("No source text available to summarize");
  const summaryFeedback = noSource
    ? !record?.body_text && !fetchError ? t("取得正文后才能生成摘要。", "Source text is required to generate a summary.") : ""
    : summaryError.includes("translation review ") ? t("模型返回的译句无法与保存的原文对应。", "The model’s translation could not be matched to the saved source.")
    : summaryError.includes("reply must include a generated title and summary") ? t("聊天模型没有返回完整的标题和摘要。", "The chat model returned an incomplete title or summary.")
    : summaryError;
  const fakeIp = fetchError.startsWith("DNS lookup returned a Fake-IP");
  const verification = ["Website verification required", "Website sign-in or verification required"].includes(fetchError);
  const fetchReasons: Record<string, string> = {
    "Page returned application configuration": t("网页返回了应用配置，未取得可读正文。", "The page returned application configuration instead of readable text."),
    "empty": t("网页响应里没有可提取的正文。", "The response contains no readable text."),
    "Rendered page contained no readable text": t("已在后台加载网页，仍未读到正文。", "The page loaded in the background reader without readable text."),
    "Background browser unavailable": t("后台浏览器未能启动。", "The background browser could not start."),
    "Background browser sandbox unavailable": t("当前环境无法启动 Chromium 沙箱。", "This host cannot start the Chromium sandbox."),
    "Background page timed out": t("等待网页加载正文超时。", "Timed out waiting for the page text to load."),
    "Background browser could not load the page": t("后台浏览器未能加载此页。", "The background browser could not load this page."),
    "HTTP 404": t("网页不存在（HTTP 404）。", "Page not found (HTTP 404)."),
    "HTTP 410": t("网站已移除这个网页（HTTP 410）。", "The site removed this page (HTTP 410)."),
    "HTTP 403": t("网站拒绝了读取请求（HTTP 403）。", "The site refused the request (HTTP 403)."),
    "HTTP 429": t("网站暂时限制了请求频率（HTTP 429）。", "The site is limiting requests (HTTP 429)."),
    "Public-page fetch blocked a non-public destination": t("该网址解析到了非公网地址。", "This URL resolved to a non-public address."),
    "Browser redirected to another site": t("浏览器跳转到了另一个网站，请核对收藏的网址。", "The browser opened another site. Check the saved URL."),
  };
  const browserPending = Boolean(record?.indexed?.browser_pending);
  const sourceInput = record && !record.body_text && canProcess && !managed && onSourceSaved &&
    <SourceTextInput key={record.bookmark_id} record={record} disabled={running || processingDisabled} onSaved={onSourceSaved}/>;
  const fetchFeedback = fetchError && <div className="reader-fetch-feedback" role="status">
    <div><p>{record?.body_text ? t("最近一次提取失败，已保留保存的正文。", "The last fetch failed. Your saved source text is retained.")
      : verification ? t("请在原网站完成登录或验证。", "Sign in or complete verification on the original site.")
        : t("未取得网页正文。", "Source text could not be fetched.")}</p>
      {!verification && <p className="reader-fetch-reason">{fakeIp ? t(
        "本机 DNS 返回了代理分配的虚拟地址。请开启系统 HTTP 代理，再到「设置 → 正文抓取」启用系统代理并重试。",
        "Local DNS returned a synthetic address. Enable your system HTTP proxy and turn on system proxy fetching in Settings before retrying.",
      ) : fetchError.includes("CERTIFICATE_VERIFY_FAILED") ? t("当前网络连接的 HTTPS 证书未通过验证。", "The HTTPS certificate for this connection could not be verified.")
        : fetchReasons[fetchError] || fetchError}</p>}
      {!record?.body_text && canProcess && verification && <p>{t(
        "在浏览器打开原网页，看到正文后，在 Facetmark 扩展中点「保存当前页正文」。",
        "Open the original page in your browser. Once its content is visible, select Save page text in the Facetmark extension.",
      )}</p>}
      {!record?.body_text && canProcess && browserPending && !verification && <p>{t(
        "已进入批量读取队列。在扩展设置中启用浏览器读取后，扩展会自动处理排队页面。",
        "This page is queued. Enable browser reading in the extension to process queued pages automatically.",
      )}</p>}
    </div>
    {!record?.body_text && canProcess && <CapsuleButton type="button" className="secondary" onClick={onRetry}>
      {t("刷新已保存的正文", "Reload saved text")}</CapsuleButton>}
    {canProcess && !verification && <CapsuleButton type="button" className="secondary" disabled={running || processingDisabled}
      onClick={() => onAction?.({ kind: "process", mode: "fetch", ids: [record!.bookmark_id] })}>{t("重试提取正文", "Retry fetching text")}</CapsuleButton>}
  </div>;
  const original = safeUrl(visibleRecord?.url || "");
  let content: ReactNode;
  if (pending)
    content = (
      <>
        <span className="sr-only" role="status">
          {t("正在读取…", "Loading page…")}
        </span>
        <Skeleton />
      </>
    );
  else if (error)
    content = (
      <div className="reading-empty">
        <h3>{t("暂时无法读取这条收藏", "This page could not be loaded")}</h3>
        <p className="error" role="alert">
          {error}
        </p>
        <CapsuleButton className="secondary" onClick={onRetry}>
          {t("重试", "Retry")}
        </CapsuleButton>
      </div>
    );
  else if (tab === "body")
    content = record?.body_text || record?.source_description || hasSummary ? (
      <>
      {matchIndex >= 0 && <CapsuleButton type="button" className="reader-match-jump"
        aria-label={t("定位到原文中的匹配内容", "Jump to match in saved text")}
        onClick={() => {
          flushSync(() => setSourceExpanded(true));
          if (!scroller.current || !sourceMatch.current) return;
          sourceMatch.current.focus({ preventScroll: true });
          scrollToReaderSection(scroller.current, sourceMatch.current, reduced ? "instant" : "smooth");
        }}>
        <ArrowDown size={16}/>{t("定位原文", "Jump to match")}<span>{clue}</span>
      </CapsuleButton>}
      {hasSummary ? <section id="reader-summary" className="reader-summary" aria-label={t("AI 概览", "AI overview")}>
        <div className="reader-section-heading">
          <h2><Sparkles size={16}/>{t("AI 概览", "AI overview")}</h2>
          <div className="reader-section-actions">
          {record?.body_text && <CapsuleButton type="button" className="text-button reader-source-jump"
            aria-label={t("跳到保存的原文", "Jump to saved source text")} onClick={() => {
              const container = scroller.current;
              const heading = container?.querySelector<HTMLElement>(".reader-source h2");
              if (!container || !heading) return;
              if (sourceDetails.current) sourceDetails.current.open = true;
              heading.focus({ preventScroll: true });
              scrollToReaderSection(container, heading, reduced ? "instant" : "smooth");
            }}><FileText size={15}/>{t("原文", "Source")}</CapsuleButton>}
          {canProcess && !compact && <CapsuleButton className="text-button" disabled={running || processingDisabled}
            aria-label={t("重新生成这篇摘要", "Regenerate this summary")}
            onClick={() => onAction?.({ kind: "process", mode: "summarize", ids: [selected!] })}>
            {t("重新生成", "Regenerate")}
          </CapsuleButton>}
          </div>
        </div>
        <p className="reader-summary-basis">{titleOnly ? t("历史标题推断 · 当时未读取正文", "Earlier title inference · Source text was unavailable")
          : record?.indexed?.summary_basis === "karakeep" ? t("来自 Karakeep 的摘要", "Summary from Karakeep")
            : record?.summary_stale ? t("上次保存的摘要 · 正文已变化", "Previous summary · Source text has changed")
              : record?.indexed?.summary_basis === "description" ? t("基于网页提供的简介", "Based on the publisher’s page description")
                : t("基于保存的原文生成", "Generated from saved source text")}</p>
        <p className="reader-summary-text">{record?.summary}</p>
        {!!record?.key_points?.length && <ul>{record.key_points.map((point, i) => <li key={i}>{point}</li>)}</ul>}
      </section> : canProcess && <div className="reader-summary-invitation">
        <span>{t("为这篇收藏生成标题、摘要和要点", "Generate a title, summary and key points for this page")}</span>
        <CapsuleButton className="secondary" disabled={running || processingDisabled}
          onClick={() => onAction?.({ kind: "process", mode: "summarize", ids: [selected!] })}>
          <Sparkles size={15}/>{t("生成这篇摘要", "Summarize this page")}
        </CapsuleButton>
      </div>}
      {summaryFeedback && <p className="reader-summary-error" role="status">
        {hasSummary ? t("最近一次生成失败，已保留上次摘要。", "The last generation failed. The previous summary is retained.")
          : t("摘要生成失败。", "Summary generation failed.")} {summaryFeedback}
      </p>}
      <section id="reader-source" className="reader-source" aria-label={t("保存的原文", "Saved source text")}>
      <div className="reader-section-heading"><h2 tabIndex={-1}><FileText size={16}/>{t("保存的原文", "Saved source text")}</h2></div>
      {fetchFeedback}
      {record?.body_text ? <details className="reader-original" key={selected} ref={sourceDetails} open={sourceExpanded}
        onToggle={event => setSourceExpanded(event.currentTarget.open)}>
        <summary>{sourceExpanded ? t("收起全文", "Hide full text") : t("展开全文", "Show full text")}</summary>
        <div className="body-text" ref={sourceBody}>
        {paragraphs.map((p, i) =>
          /^#{1,3}\s+[^\n]+$/.test(p.trim()) ? (
            <h2 id={`reader-section-${i}`} key={i}>
              {markSource(p.replace(/^#{1,3}\s+/, ""), i)}
            </h2>
          ) : (
            <p key={i}>{markSource(p, i)}</p>
          ),
        )}
      </div></details> : <div className="reader-source-missing">
        {record?.source_description ? <details className="reader-original"><summary>{t("查看网页简介", "View page description")}</summary>
          <p>{record.source_description}</p></details>
          : !fetchError && <p>{t("正文尚未保存，提取后可在这里接着读。", "Source text has not been saved. Fetch it to continue reading here.")}</p>}
        {canProcess && !fetchError && <CapsuleButton className="secondary" disabled={running || processingDisabled}
          onClick={() => onAction?.({ kind: "process", mode: "fetch", ids: [selected!] })}>
          <FileText size={15}/>{t("提取这篇正文", "Fetch this page")}
        </CapsuleButton>}
        {sourceInput}
      </div>}
      </section>
      </>
    ) : (
      <div className="reading-empty">
        <h3><FileText size={21} aria-hidden="true"/>{t("还没有阅读内容", "No reading content yet")}</h3>
        <p>
          {t(
            "生成摘要时会先尝试提取正文。也可以只提取正文，在这里阅读。",
            "Generating a summary fetches the source text first. You can also fetch it for reading here.",
          )}
        </p>
        {fetchFeedback}
        {summaryFeedback && <p className="error" role="status">{summaryFeedback}</p>}
        {canProcess && <div className="reader-empty-actions">
          {!fetchError && <CapsuleButton className="primary" disabled={running || processingDisabled} onClick={() => onAction?.({ kind: "process", mode: "fetch", ids: [selected!] })}><FileText size={15}/>{t("提取这篇正文", "Fetch this page")}</CapsuleButton>}
          <CapsuleButton className="secondary" disabled={running || processingDisabled} onClick={() => onAction?.({ kind: "process", mode: "summarize", ids: [selected!] })}><Sparkles size={15}/>{t("生成这篇摘要", "Summarize this page")}</CapsuleButton>
        </div>}
        {sourceInput}
      </div>
    );
  else
    content = relatedLoading ? (
      <>
        <p role="status">{t("正在读取相关书签…", "Loading related pages…")}</p>
        <Skeleton />
      </>
    ) : relatedError ? (
      <div role="alert">
        <h3>{t("暂时无法读取相关书签", "Related pages could not be loaded")}</h3>
        <p className="error">{relatedError}</p>
        <CapsuleButton className="secondary" onClick={onRetry}>
          {t("重试相关书签", "Retry related pages")}
        </CapsuleButton>
      </div>
    ) : related.length ? (
      <>
        <RelationGraph
          centerTitle={record?.ai_title || record?.title || record?.domain || "F"}
          related={related}
          onSelect={onSelect}
        />
        <div className="related-list">
        {related.map((r) => {
          const edgeKind = (r as { kind?: string }).kind;
          const edgeLabel = edgeKind === "session" ? t("同次保存", "Same session")
            : edgeKind === "semantic" ? t("语义关联", "Semantic")
            : edgeKind === "supersession" ? t("新旧版本", "Supersession")
            : edgeKind === "same_domain" ? t("同域名", "Same domain")
            : edgeKind === "anchor_sibling" ? t("同页线索", "Sibling")
            : "";
          return (
          <button type="button"
            className="related-item"
            key={r.bookmark_id}
            onClick={() => onSelect(r.bookmark_id)}
          >
            <small>{r.domain}{edgeLabel ? ` · ${edgeLabel}` : ""}</small>
            <span>{r.ai_title || r.title || r.url}</span>
            <ArrowUpRight size={14} />
          </button>
          );
        })}
      </div>
      </>
    ) : (
      <div className="reading-empty">
        <BookOpen size={24} />
        <h3>{t("线索会在这里相遇", "Connections start here")}</h3>
        <p>
          {t(
            "暂无相关书签。完成索引后，关联会在这里出现。",
            "No related pages yet. Connections appear here after indexing.",
          )}
        </p>
      </div>
    );
  return (
    <>
      <header className="preview-heading">
        {selected !== null && (
          <CapsuleButton className="reader-back" onClick={onClose}
            aria-label={t("返回收藏", "Back to collection")} title={t("返回收藏", "Back to collection")}>
            <ArrowLeft size={17} />
            <span className="reader-back-label">{t("返回收藏", "Back to collection")}</span>
            <span className="reader-back-compact" aria-hidden="true">{t("返回", "Back")}</span>
          </CapsuleButton>
        )}
        <div className="reader-actions">
          {position >= 0 && (
            <span className="reader-count">
              {position + 1} / {total}
            </span>
          )}
          {selected !== null && (
            <>
              <CapsuleButton
                className="icon-button"
                title={t("上一条收藏", "Previous bookmark")}
                aria-label={t("上一条收藏", "Previous bookmark")}
                disabled={!onPrevious}
                onClick={onPrevious}
              >
                <ArrowUp />
              </CapsuleButton>
              <CapsuleButton
                className="icon-button"
                title={t("下一条收藏", "Next bookmark")}
                aria-label={t("下一条收藏", "Next bookmark")}
                disabled={!onNext}
                onClick={onNext}
              >
                <ArrowDown />
              </CapsuleButton>
              <span className="toolbar-divider" />
              {record && onChat && !record.privacy_skipped && <CapsuleButton type="button"
                className="icon-button reader-chat" title={t("聊这篇", "Chat about this page")}
                aria-label={t("聊这篇", "Chat about this page")} onClick={() => onChat(record)}>
                <MessageCircle />
              </CapsuleButton>}
              {canFocus && (
                <CapsuleButton
                  className="icon-button focus-reading"
                  title={
                    focus ? t("收起阅读", "Restore split view") : t("展开阅读", "Expand reading")
                  }
                  aria-label={
                    focus ? t("收起阅读", "Restore split view") : t("展开阅读", "Expand reading")
                  }
                  aria-pressed={focus}
                  onClick={onFocus}
                >
                  {focus ? <Minimize2 /> : <Maximize2 />}
                  <span>{focus ? t("收起", "Restore") : t("专注阅读", "Focus")}</span>
                </CapsuleButton>
              )}
              {canFocus && (
                <CapsuleButton
                  className="icon-button"
                  title={t("关闭预览", "Close preview")}
                  aria-label={t("关闭预览", "Close preview")}
                  onClick={onClose}
                >
                  <PanelRightClose />
                </CapsuleButton>
              )}
            </>
          )}
        </div>
      </header>
      {selected === null ? (
        <div className="reader-welcome">
          <BookOpen size={34} strokeWidth={1.25} />
          <h2>{t("让收藏，重新有用。", "A place to return to your ideas.")}</h2>
          <p>
            {t(
              "找到一条线索，打开一段思考。\n选择收藏，在这里接着读。",
              "Find a clue. Follow a thought.\nChoose a saved page and keep reading here.",
            )}
          </p>
          <div>
            <kbd>↑</kbd>
            <kbd>↓</kbd>
            <span>{t("浏览收藏", "Browse results")}</span>
            <kbd>Esc</kbd>
            <span>{t("返回列表", "Back to results")}</span>
          </div>
        </div>
      ) : (
        <>
          <div
            className="preview-tabs"
            ref={tabs}
            role="tablist"
            aria-label={t("预览内容", "Preview content")}
          >
            {[
              ["body", t("阅读", "Read")],
              ["related", t("相关书签", "Related")],
            ].map(([id, label]) => (
              <CapsuleButton
                role="tab"
                id={`preview-tab-${id}`}
                aria-controls="preview-tabpanel"
                tabIndex={tab === id ? 0 : -1}
                aria-selected={tab === id}
                key={id}
                onClick={() => changeTab(id)}
                onKeyDown={(e) => {
                  if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(e.key)) return;
                  e.preventDefault();
                  const ids = ["body", "related"];
                  const next =
                    e.key === "Home"
                      ? "body"
                      : e.key === "End"
                        ? "related"
                        : ids[(ids.indexOf(id) + (e.key === "ArrowRight" ? 1 : ids.length - 1)) % ids.length];
                  changeTab(next);
                  document.getElementById(`preview-tab-${next}`)?.focus();
                }}
              >
                {id === "body" ? (
                  <FileText size={14} aria-hidden="true" />
                ) : (
                  <BookOpen size={14} aria-hidden="true" />
                )}
                {label}
              </CapsuleButton>
            ))}
            <span className="tab-indicator" aria-hidden="true" />
          </div>
          <div className="preview-scroll" ref={scroller} aria-busy={pending}>
            <div className={`reader-layout ${showOutline ? "with-outline" : ""}`}>
              <article id="reader-start" className="reader-article" style={{ "--reader-font-scale": scales[readingSize] } as CSSProperties}>
                <div className="preview-title">
                  <div className="article-source">
                    {original ? (
                      <a
                        className="source-link"
                        href={original}
                        target="_blank"
                        rel="noreferrer"
                        title={t("打开原网页", "Open original")}
                        onClick={() => {
                          post("/open", { bookmark_id: selected, query: search }).catch(() => {});
                        }}
                      >
                        {visibleRecord?.domain}
                        <ArrowUpRight size={13} />
                      </a>
                    ) : (
                      <span>{visibleRecord?.domain || t("正在读取来源…", "Loading source…")}</span>
                    )}
                    {visibleRecord?.date_added ? <>
                      <span className="source-rule" aria-hidden="true" />
                      <span>{new Date(visibleRecord.date_added * 1000).toLocaleDateString(
                        language === "zh" ? "zh-CN" : "en",
                        { year: "numeric", month: "short", day: "numeric" },
                      )}</span>
                    </> : null}
                  </div>
                  <h1>
                    {(!titleOnly && visibleRecord?.ai_title) || visibleRecord?.title ||
                      visibleRecord?.url ||
                      t("正在读取收藏…", "Loading bookmark…")}
                  </h1>
                  <div className="article-options" ref={setNoteToolbar}>
                  <details className="article-details">
                    <summary aria-label={t("收藏信息与检索线索", "Saved details & search context")}>
                      {compact ? t("收藏信息", "Saved details") : t("收藏信息与检索线索", "Saved details & search context")}
                      <ChevronDown size={13} aria-hidden="true" />
                    </summary>
                    {!titleOnly && record?.ai_title && record.title && record.ai_title !== record.title && <p className="reader-original-title">
                      <span>{t("原始标题", "Original title")}</span>{record.title}
                    </p>}
                    <div className="article-context">
                      <span>
                        <Folder size={13} />
                        {visibleRecord?.folder || t("未分类", "Unfiled")}
                      </span>
                      {!!record?.tags?.length && (
                        <div className="preview-tags">
                          {record.tags.map((tag) => (
                            <CapsuleButton key={tag} onClick={() => onTag(tag)}>
                              <Tags size={11} />
                              {tag}
                            </CapsuleButton>
                          ))}
                        </div>
                      )}
                    </div>
                    {search.trim() && <SearchExplanation hit={hit} />}
                    {!!record?.intent_queries?.length && <div className="reader-context-queries">
                      <h3>{t("这些问题也能找到它", "Questions that lead here")}</h3>
                      {record.intent_queries.map((query, i) => <CapsuleButton className="suggested-query" key={i}
                        onClick={() => onQuery(query)}>{query}<ArrowUpRight size={14}/></CapsuleButton>)}
                    </div>}
                    {record && onAction && <div className="reader-manage-actions">
                      {canProcess && <>
                        <CapsuleButton className="secondary" disabled={running || processingDisabled} onClick={() => onAction({ kind: "process", mode: "fetch", ids: [record.bookmark_id] })}><FileText size={14}/>{t("提取正文", "Fetch text")}</CapsuleButton>
                        <CapsuleButton className="secondary" disabled={running || processingDisabled} onClick={() => onAction({ kind: "process", mode: "summarize", ids: [record.bookmark_id] })}><Sparkles size={14}/>{t("生成摘要", "Summarize")}</CapsuleButton>
                      </>}
                      {!managed && <CapsuleButton className="text-button delete-bookmark" disabled={running} onClick={() => onAction({ kind: "delete", ids: [record.bookmark_id] })}><Trash2 size={14}/>{t("删除收藏", "Delete bookmark")}</CapsuleButton>}
                      {managed && <p className="hint">{t("这条收藏由 Karakeep 管理，请在来源端编辑或删除。", "This bookmark is managed by Karakeep. Edit or delete it there.")}</p>}
                    </div>}
                  </details>
                  {compact && <details ref={readingMenu} className="reader-options-menu"
                    onBlur={event => { if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false; }}
                    onKeyDown={event => { if (event.key === "Escape" && event.currentTarget.open) { event.preventDefault(); event.stopPropagation(); event.currentTarget.open = false; event.currentTarget.querySelector("summary")?.focus(); } }}>
                    <summary aria-label={t("阅读设置", "Reading tools")}><SlidersHorizontal size={15}/>{t("阅读设置", "Reading")}<ChevronDown size={13} aria-hidden="true"/></summary>
                    <div className="reader-options-panel">
                      {tab === "body" && <div className="reader-type-controls" role="group" aria-label={t("阅读字号", "Reading text size")}>
                        <CapsuleButton type="button" className="reader-type-step" disabled={readingSize === 0} aria-label={t("减小阅读字号", "Decrease reading text size")} onClick={() => resizeText(readingSize - 1)}><Minus size={14}/></CapsuleButton>
                        <CapsuleButton type="button" className="reader-type-reset" aria-label={t("恢复默认阅读字号", "Reset reading text size")} title={t("点击恢复默认字号", "Reset text size")} onClick={() => resizeText(1)}>{Math.round(scales[readingSize] * 100)}%</CapsuleButton>
                        <CapsuleButton type="button" className="reader-type-step" disabled={readingSize === scales.length - 1} aria-label={t("增大阅读字号", "Increase reading text size")} onClick={() => resizeText(readingSize + 1)}><Plus size={14}/></CapsuleButton>
                      </div>}
                      {record && onAction && !managed && <CapsuleButton type="button" className="secondary reader-edit" disabled={running} onClick={() => readingAction({ kind: "edit", record })}><Pencil size={14}/>{t("编辑", "Edit")}</CapsuleButton>}
                      {tab === "body" && hasSummary && canProcess && <CapsuleButton type="button" className="text-button reader-regenerate" disabled={running || processingDisabled}
                        aria-label={t("重新生成这篇摘要", "Regenerate this summary")} onClick={() => readingAction({ kind: "process", mode: "summarize", ids: [selected!] })}><Sparkles size={14}/>{t("重新生成", "Regenerate")}</CapsuleButton>}
                    </div>
                  </details>}
                  {!compact && tab === "body" && <div className="reader-type-controls" role="group" aria-label={t("阅读字号", "Reading text size")}>
                    <CapsuleButton type="button" className="reader-type-step" disabled={readingSize === 0} aria-label={t("减小阅读字号", "Decrease reading text size")} onClick={() => resizeText(readingSize - 1)}><Minus size={14}/></CapsuleButton>
                    <CapsuleButton type="button" className="reader-type-reset" aria-label={t("恢复默认阅读字号", "Reset reading text size")} title={t("点击恢复默认字号", "Reset text size")} onClick={() => resizeText(1)}>{Math.round(scales[readingSize] * 100)}%</CapsuleButton>
                    <CapsuleButton type="button" className="reader-type-step" disabled={readingSize === scales.length - 1} aria-label={t("增大阅读字号", "Increase reading text size")} onClick={() => resizeText(readingSize + 1)}><Plus size={14}/></CapsuleButton>
                  </div>}
                  {!compact && record && onAction && !managed && <CapsuleButton className="secondary reader-edit" disabled={running} onClick={() => onAction({ kind: "edit", record })}><Pencil size={14}/>{t("编辑", "Edit")}</CapsuleButton>}
                  </div>
                </div>
                <div
                  className="reading"
                  role="tabpanel"
                  id="preview-tabpanel"
                  aria-labelledby={`preview-tab-${tab}`}
                  tabIndex={0}
                >
                  {tab === "body" && !pending && !error && record && <ReaderNotes key={record.bookmark_id} record={record} emptyToolbar={noteToolbar}
                    clue={hit?.note_match ? search : undefined} sourceBody={sourceBody} quoteSlot={quoteSlot}/>}
                  {content}
                </div>
                {record?.privacy_skipped && (
                  <p className="notice">
                    {t(
                      "此书签已从云端处理和正文抓取中排除。",
                      "This bookmark is excluded from model processing and fetching.",
                    )}
                  </p>
                )}
              </article>
              {showOutline && (
                <ReaderOutline
                  containerRef={scroller}
                  sections={outlineSections}
                  contentKey={`${selected}-${tab}`}
                />
              )}
            </div>
          </div>
          {!pending && !error && tab === "body" && sourceExpanded && record?.body_text && <ScrollProgress
            containerRef={scroller}
            quoteSlot={setQuoteSlot}
            sections={tab === "body" ? sections : []}
            contentKey={`${selected}-${tab}`}
          />}
        </>
      )}
    </>
  );
}

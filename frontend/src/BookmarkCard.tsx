import { CapsuleButton as Button } from "./ui/controls";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { AlertCircle, ArrowUpRight, Check, CheckCircle2, ChevronDown, Clock3, Eye, Pencil, Sparkles } from "lucide-react";
import { post, safeUrl, type Bookmark } from "./api";
import { useText } from "./locale";
import { highlightSegments } from "./highlight";

function renderTerms(text: string, terms: readonly string[]) {
  return highlightSegments(text, terms).map((seg, i) => seg.mark ? <mark key={i}>{seg.text}</mark> : seg.text);
}
import { motion } from "motion/react";
import { useReducedMotion } from "./useReducedMotion";
import { CollectionFolderIcon } from "./CollectionFolderIcon";
import "./bookmark-card.css";

export function BookmarkCard({ record, selected, indexVisible, checked, disabled, processingDisabled = false, display, entranceOrder = 0, onCheck, onPreview, onSummarize, onEdit }: {
  record: Bookmark; selected: boolean; checked: boolean; disabled: boolean;
  indexVisible: boolean;
  processingDisabled?: boolean;
  entranceOrder?: number;
  display: "match" | "summary" | "original"; onCheck: () => void;
  onPreview: (button: HTMLButtonElement) => void; onSummarize?: () => void; onEdit?: () => void;
}) {
  const t = useText();
  const reduced = useReducedMotion();
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const [expandedTags, setExpandedTags] = useState(false);
  const [clippedTags, setClippedTags] = useState(false);
  const [clipped, setClipped] = useState(false);
  const summary = useRef<HTMLParagraphElement>(null);
  const tagList = useRef<HTMLUListElement>(null);
  const previewControl = useRef<HTMLButtonElement>(null);
  const row = useRef<HTMLElement>(null);
  const previewSelected = useRef(selected && indexVisible);
  previewSelected.current = selected && indexVisible;
  const revealPreview = useCallback(() => {
    const element = row.current;
    if (!previewSelected.current || !element?.closest(".main-workspace.has-reader-index")) return;
    const list = element.closest<HTMLElement>(".result-list");
    if (!list || list.closest('[inert], [hidden], [aria-hidden="true"]')) return;
    const card = element.getBoundingClientRect(), viewport = list.getBoundingClientRect();
    const shift = card.top < viewport.top ? card.top - viewport.top
      : card.bottom > viewport.bottom ? (card.height > viewport.height ? card.top - viewport.top : card.bottom - viewport.bottom) : 0;
    if (Math.abs(shift) > 1) list.scrollBy({ top: shift, behavior: "instant" });
  }, []);
  useEffect(() => {
    if (!selected || !indexVisible) return;
    // Covers selection changes with no layout motion, including reduced motion.
    // A layout completion also corrects the final, unprojected card bounds.
    const frame = requestAnimationFrame(revealPreview);
    return () => cancelAnimationFrame(frame);
  }, [selected, indexVisible, reduced, revealPreview]);
  const href = safeUrl(record.url);
  const title = record.ai_title || record.title || record.url;
  const trackOpen = (event?: { button: number }) => {
    // Native auxiliary activation is counted separately from the primary click.
    if (event && event.button !== 0) return;
    post("/open", { bookmark_id: record.bookmark_id }).catch(() => {});
  };
  const excerpt = record.body_excerpt ?? record.snippet;
  const match = display === "match" ? record.match : undefined;
  const terms = match ? (match.terms?.length ? match.terms : [match.text]) : [];
  const heading = match ? renderTerms(title, terms) : title;
  const passage = match && match.source !== "title" && match.source !== "ai_title" ? match : undefined;
  const text = passage ? passage.before + passage.text + passage.after
    : display === "original" ? excerpt : record.summary || excerpt;
  const tags = record.tags || [];
  const discloseTags = tags.length > 2 || clippedTags;
  useEffect(() => {
    const element = tagList.current;
    if (!element || expandedTags) return;
    const measure = () => setClippedTags(Array.from(element.querySelectorAll<HTMLElement>("li:not(.bookmark-tags-more)"))
      .some(tag => tag.scrollWidth > tag.clientWidth + 1));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [record.tags, expandedTags]);
  const label = passage?.source === "body" ? t("原文匹配", "Source match")
    : passage?.source === "summary" ? t("摘要匹配", "Summary match")
    : display !== "original" && record.summary
    ? record.summary_basis === "title" ? t("历史标题推断", "Earlier title inference") : t("AI 摘要", "AI summary")
    : t("正文摘录", "Page excerpt");
  useEffect(() => { setExpanded(false); setClipped(false); }, [record.bookmark_id, display, text]);
  useEffect(() => {
    const element = summary.current;
    if (!element || expanded) return;
    const measure = () => setClipped(element.scrollHeight > element.clientHeight + 1);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [text, expanded, display, record.bookmark_id, label]);
  const status = record.summary_status || (record.summary_error ? "failed" : record.summary ? "done" : "pending");
  const StatusIcon = status === "failed" ? AlertCircle : status === "done" ? CheckCircle2 : Clock3;
  const statusLabel = record.privacy_skipped ? t("已跳过摘要", "Summary skipped")
    : status === "failed" ? t("上次生成失败", "Last attempt failed")
      : status === "done" ? t("摘要已生成", "Summary ready") : t("待生成摘要", "Awaiting summary");
  const compactStatusLabel = record.privacy_skipped ? t("已跳过", "Skipped")
    : status === "failed" ? t("生成失败", "Failed")
      : status === "done" ? t("已生成", "Ready") : t("待生成", "Pending");

  const sourceLetter = (record.domain || "F").replace(/^www\./, "").slice(0, 1).toUpperCase();
  const sourceTone = [...(record.domain || "")].reduce((sum, letter) => sum + letter.charCodeAt(0), 0) % 4;
  const savedDate = record.date_added ? new Intl.DateTimeFormat(t("zh-CN", "en"), { month: "numeric", day: "numeric" })
    .format(new Date(record.date_added * 1000)) : "";

  return <motion.article ref={row} data-bookmark-id={record.bookmark_id} data-source-tone={sourceTone} aria-labelledby={`${id}-title`}
    layout={reduced ? false : "position"}
    onLayoutAnimationComplete={revealPreview}
    initial={reduced ? false : { opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }}
    transition={{ opacity: { duration: reduced ? 0 : 0.26, delay: reduced ? 0 : Math.min(entranceOrder, 5) * 0.025 },
      y: { duration: reduced ? 0 : 0.38, ease: [0.22, 1, 0.36, 1] }, layout: { type: "spring", stiffness: 340, damping: 32 } }}
    onClick={event => {
      if (disabled || event.defaultPrevented || event.button !== 0 ||
          event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
      const target = event.target;
      if (!(target instanceof Element) ||
          target.closest("a, button, input, label, select, textarea, summary, details, [role=button]")) return;
      const selection = event.currentTarget.ownerDocument.getSelection();
      if (selection && !selection.isCollapsed && event.currentTarget.contains(selection.anchorNode)) return;
      if (previewControl.current) onPreview(previewControl.current);
    }}
    onPointerMove={event => {
      if (reduced || event.pointerType !== "mouse") return;
      const bounds = event.currentTarget.getBoundingClientRect();
      event.currentTarget.style.setProperty("--glint-x", `${event.clientX - bounds.left}px`);
      event.currentTarget.style.setProperty("--glint-y", `${event.clientY - bounds.top}px`);
    }}
    onPointerLeave={event => {
      event.currentTarget.style.removeProperty("--glint-x");
      event.currentTarget.style.removeProperty("--glint-y");
    }}
    className={`result-row ${selected ? "selected" : ""} ${checked ? "batch-selected" : ""}`}>
    <header className="result-source">
      <span className="source-symbol" aria-hidden="true">{sourceLetter}</span>
      <span className="source-domain" title={record.domain || record.url}>{record.domain || t("已存网页", "Saved page")}</span>
      {savedDate && <time className="bookmark-date" dateTime={new Date(record.date_added! * 1000).toISOString()}>{savedDate}</time>}
      {href && <a className="bookmark-external" href={href} target="_blank" rel="noreferrer" onClick={trackOpen}
        onAuxClick={event => { if (event.button === 1) trackOpen(); }}
        title={t("打开原网页", "Open original")}
        aria-label={t(`打开原网页：${title}`, `Open original: ${title}`)}><ArrowUpRight size={17}/></a>}
      <label className="bookmark-select" title={t("选择收藏", "Select bookmark")}>
        <input type="checkbox" className="bookmark-check" checked={checked} disabled={disabled}
          aria-label={t(`选择 ${title}`, `Select ${title}`)} onChange={onCheck}
          onKeyDown={event => {
            if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
            event.preventDefault();
            const controls = [...(event.currentTarget.closest(".result-list")?.querySelectorAll<HTMLInputElement>(".bookmark-check:not(:disabled)") || [])];
            controls[controls.indexOf(event.currentTarget) + (event.key === "ArrowDown" ? 1 : -1)]?.focus();
          }}/>
        <span className="bookmark-check-frame" aria-hidden="true">
          {reduced ? <span className="bookmark-check-fill" style={{ transform: checked ? "scale(1)" : "scale(0)" }}/> :
            <motion.span className="bookmark-check-fill" initial={false} animate={{ scale: checked ? 1 : 0 }}
              transition={{ duration: 0.16, ease: [0.2, 0.7, 0.3, 1] }}/>}
          <Check size={15} className={checked ? "is-checked" : ""}/>
        </span>
      </label>
    </header>

    <h3 id={`${id}-title`} className="bookmark-heading">
      {href ? <a className="result-title" href={href} target="_blank" rel="noreferrer" title={title}
        onClick={trackOpen} onAuxClick={event => { if (event.button === 1) trackOpen(); }}>{heading}</a>
        : <span className="result-title">{heading}</span>}
    </h3>

    {text && <div className={`bookmark-description ${expanded ? "expanded" : ""}`}>
      <div className="bookmark-description-heading">
        {(clipped || expanded) && <Button type="button" className="summary-expand" aria-expanded={expanded}
          aria-controls={`${id}-summary`} aria-label={expanded ? t("收起", "Collapse") : t("展开全文", "Show full text")}
          title={expanded ? t("收起", "Collapse") : t("展开全文", "Show full text")}
          onClick={() => setExpanded(value => !value)}>
          <span>{expanded ? t("收起", "Less") : t("展开", "More")}</span><ChevronDown size={14}/>
        </Button>}
      </div>
      <p id={`${id}-summary`} ref={summary} className="result-summary">
        <span className="summary-basis">{label}</span>{" "}{passage
          ? <>{renderTerms(passage.before, terms)}<mark>{passage.text}</mark>{renderTerms(passage.after, terms)}</> : text}
      </p>
    </div>}

    <div className="bookmark-metadata">
      <div title={statusLabel} className={`bookmark-status ${status === "failed" ? "summary-failure" : ""}`} data-summary-status={status}>
        <StatusIcon size={14} aria-hidden="true"/><span className="bookmark-status-full">{statusLabel}</span>
        <span className="bookmark-status-short" aria-hidden="true">{compactStatusLabel}</span>
        {status === "failed" && onSummarize && <Button type="button" className="bookmark-retry" disabled={disabled || processingDisabled}
          onClick={onSummarize}>{t("重试", "Retry")}</Button>}
      </div>
      {!!tags.length && <ul ref={tagList} id={`${id}-tags`} className={`bookmark-tags${expandedTags ? " expanded" : ""}`} aria-label={t("标签", "Tags")}>
        {(expandedTags ? tags : tags.slice(0, 3)).map((tag, index) => <li key={`${tag}-${index}`} title={tag}>{tag}</li>)}
        {discloseTags && <li className={`bookmark-tags-more${tags.length === 3 && !clippedTags && !expandedTags ? " is-mobile-disclosure" : ""}`}><Button type="button" className="text-button"
          aria-expanded={expandedTags} aria-controls={`${id}-tags`}
          aria-label={expandedTags ? t("收起标签", "Collapse tags") : t("展开全部标签", "Show all tags")}
          onClick={() => setExpandedTags(value => !value)}>{expandedTags ? t("收起", "Less") : <>
            <span className="bookmark-tags-label-long" aria-hidden="true">{tags.length > 3
              ? t("+" + (tags.length - 3) + " 个标签", "+" + (tags.length - 3) + " tags") : t("全部标签", "Full tags")}</span>
            <span className="bookmark-tags-label-short" aria-hidden="true">{tags.length > 2 ? "+" + (tags.length - 2) : t("全部标签", "Full tags")}</span>
          </>}</Button></li>}
      </ul>}
    </div>

    <footer className="result-meta">
      <span className="result-folder" title={record.folder || t("未分类", "Unfiled")}>
        <CollectionFolderIcon size={15}/><span>{record.folder || t("未分类", "Unfiled")}</span>
      </span>
      <div className="bookmark-actions">
        {onEdit && <Button type="button" className="bookmark-action" disabled={disabled} onClick={onEdit}
          aria-label={t(`编辑：${title}`, `Edit: ${title}`)} title={t("编辑收藏", "Edit bookmark")}><Pencil size={16}/></Button>}
        {onSummarize && <Button type="button" className="bookmark-action" disabled={disabled || processingDisabled} onClick={onSummarize}
          aria-label={t("生成此条摘要", "Summarize this bookmark")} title={t("生成摘要", "Summarize")}><Sparkles size={16}/></Button>}
        <Button ref={previewControl} type="button" className="bookmark-preview" disabled={disabled} onClick={event => onPreview(event.currentTarget)}
          onKeyDown={event => {
            if (!["ArrowDown", "ArrowUp"].includes(event.key)) return;
            event.preventDefault();
            const controls = [...(event.currentTarget.closest(".result-list")?.querySelectorAll<HTMLButtonElement>(".bookmark-preview:not(:disabled)") || [])];
            controls[controls.indexOf(event.currentTarget) + (event.key === "ArrowDown" ? 1 : -1)]?.focus();
          }}
          aria-label={t(`预览：${title}`, `Preview: ${title}`)} aria-pressed={selected}>
          <Eye size={16}/><span>{t("预览", "Preview")}</span>
        </Button>
      </div>
    </footer>
  </motion.article>;
}

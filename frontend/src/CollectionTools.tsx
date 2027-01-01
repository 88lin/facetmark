import { CapsuleButton } from "./ui/controls";
import { useEffect, useId, useRef, useState } from "react";
import { ArrowDownWideNarrow, ChevronDown, SlidersHorizontal, Pause, Play, TriangleAlert } from "lucide-react";
import type { CollectionScope, Job, Page } from "./api";
import type { TaskChange } from "./task-local-state";
import { useText } from "./locale";
import { SelectionPill } from "./InteractionMotion";
import { useMediaQuery } from "./useMediaQuery";

export function CollectionTools({ scope, page, display, onDisplay, sort, onSort, onStatus, disabled, layout, onLayout,
  job, onTask, taskBusy, admin }: {
  scope: CollectionScope; page: Page | null; display: "match" | "summary" | "original";
  onDisplay: (value: "match" | "summary" | "original") => void; sort: string; onSort: (value: string) => void;
  onStatus: (value: CollectionScope["status"]) => void; disabled: boolean;
  layout: string; onLayout: (value: "grid" | "list") => void;
  job: Job; onTask: (change: TaskChange) => Promise<boolean>; taskBusy: boolean; admin: boolean;
}) {
  const t = useText();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const gate = useRef(false);
  const jobStatusId = useId();
  const displayMenu = useRef<HTMLDetailsElement>(null);
  const statusMenu = useRef<HTMLDetailsElement>(null);
  const compact = useMediaQuery("(max-width: 719px)");
  const compactStatus = useMediaQuery("(max-width: 1119px)");
  useEffect(() => {
    const dismiss = (event: PointerEvent) => {
      if (!(event.target instanceof Node)) return;
      for (const menu of [displayMenu.current, statusMenu.current])
        if (menu && !menu.contains(event.target)) menu.open = false;
    };
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, []);
  const counts = page?.summary_counts;
  const currentStatus = scope.status || "all";
  const statusLabels = { all: t("全部", "All"), pending: t("待生成", "Pending"), done: t("有摘要", "Summarized"), failed: t("失败", "Failed") };
  const statusCount = (status: keyof typeof statusLabels) => disabled || !counts ? "…" : counts[status === "all" ? "total" : status].toLocaleString();
  const statusControls = <div className="collection-status" role="group" aria-label={t("摘要状态", "Summary status")}>
    {(["all", "pending", "done", "failed"] as const).map(status => <CapsuleButton key={status} data-status={status} aria-pressed={currentStatus === status}
      onClick={() => {
        onStatus(status);
        if (statusMenu.current) { statusMenu.current.open = false; statusMenu.current.querySelector("summary")?.focus(); }
      }}><SelectionPill active={currentStatus === status} group="summary-status" />{statusLabels[status]}
      <span>{statusCount(status)}</span></CapsuleButton>)}
  </div>;
  const extraSort = sort && !["relevance", "newest", "oldest", "title"].includes(sort) ? sort : "";
  const extraSortLabels: Record<string, string> = {
    domain: t("网站", "Site"), "-domain": t("网站倒序", "Site reverse"),
    "-title": t("标题倒序", "Title reverse"), url: "URL", "-url": "URL Z–A",
    opened: t("最常打开", "Most opened"), "-opened": t("最少打开", "Least opened"),
  };
  const sortControl = <label className="collection-sort"><ArrowDownWideNarrow size={16} aria-hidden="true"/><span className="sr-only">{t("排序", "Sort")}</span><select aria-label={t("排序", "Sort")} value={sort} onChange={e => onSort(e.target.value)}>
    {((scope.q?.trim() && page?.relevance_available !== false) || sort === "relevance") && <option value="relevance">{t("相关度", "Relevance")}</option>}
    <option value="newest">{t("最近收藏", "Newest saved")}</option><option value="oldest">{t("最早收藏", "Oldest saved")}</option>
    <option value="title">{t("标题顺序", "Title")}</option>
    {extraSort && <option value={extraSort}>{extraSortLabels[extraSort] || extraSort}</option>}
  </select></label>;
  const jobRunning = job.state === "running";
  const showJob = admin && job.params?.mode !== "index" && (jobRunning || job.resumable);
  const jobAction = job.pause_requested ? t("正在暂停…", "Pausing…") : jobRunning ? t("暂停", "Pause") : t("继续任务", "Resume task");
  const jobProgress = job.items && `${job.items.done.toLocaleString()}/${job.items.total.toLocaleString()}`;
  const jobFailures = job.items?.failed || 0;
  const largeTask = compact && job.items && job.items.total >= 10000;
  const visibleProgress = largeTask && job.items ? `${Math.floor(100 * job.items.done / job.items.total)}%` : jobProgress;
  const jobStatus = [jobRunning ? t("正在处理", "Processing") : t("任务已保存", "Task saved"), jobProgress,
    jobFailures ? t(`${jobFailures.toLocaleString()} 条失败`, `${jobFailures.toLocaleString()} failed`) : null].filter(Boolean).join(" · ");
  async function taskAction() {
    if (gate.current || taskBusy || !job.id || (jobRunning && !job.run_id)) return;
    gate.current = true;
    setBusy(true); setError("");
    try {
      const ok = await onTask(jobRunning ? { kind: "pause", jobId: job.id, runId: job.run_id! }
        : { kind: "resume", jobId: job.id, ...(job.run_id ? { runId: job.run_id } : {}) });
      if (ok === false) {
        setError(t("任务操作未执行：有未确认的任务需要处理，或当前状态拒绝了请求。",
          "Task action was not run: an unconfirmed task needs attention, or the request was refused."));
      }
    } catch (e) { setError(String(e)); } finally { gate.current = false; setBusy(false); }
  }
  const statusDisplay = compactStatus ? <details ref={statusMenu} className="collection-status-menu"
      onBlur={event => { if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false; }}
      onKeyDown={event => { if (event.key === "Escape") { event.stopPropagation(); event.currentTarget.open = false; event.currentTarget.querySelector("summary")?.focus(); } }}>
      <summary aria-label={`${t("摘要状态", "Summary status")}: ${statusLabels[currentStatus]} ${statusCount(currentStatus)}`}>
        <span className="collection-status-indicator">
          <span>{currentStatus === "done" ? t("有摘要", "Ready") : statusLabels[currentStatus]}</span>
          <span className="collection-status-count">{statusCount(currentStatus)}</span>
        </span>
        <ChevronDown size={14} aria-hidden="true"/>
      </summary>{statusControls}
    </details> : statusControls;
  return <div className="collection-tools">
    <div className="collection-state">
      {statusDisplay}
      {showJob && <div className="collection-job-control">
        <CapsuleButton type="button" title={jobStatus} aria-label={jobAction} aria-describedby={jobStatusId}
          disabled={busy || taskBusy || job.pause_requested || job.cancel_requested || !job.id || (jobRunning && !job.run_id)} onClick={taskAction}>
          {jobRunning ? <Pause size={15} aria-hidden="true"/> : <Play size={15} aria-hidden="true"/>}
          <span className="collection-job-label">{jobAction}</span>
          {visibleProgress && <span className="collection-job-progress">{visibleProgress}</span>}
          {!!jobFailures && <span className="collection-job-failures"><TriangleAlert size={12} aria-hidden="true"/>{largeTask
            ? jobFailures.toLocaleString(t("zh-CN", "en"), { notation: "compact", maximumFractionDigits: 1 }) : jobFailures.toLocaleString()}</span>}
        </CapsuleButton>
        <span id={jobStatusId} className="sr-only">{jobStatus}</span>
      </div>}
    </div>
    {!compact && sortControl}
    <details ref={displayMenu} className="collection-options-menu"
      onBlur={event => { if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false; }}
      onKeyDown={event => { if (event.key === "Escape") { event.stopPropagation(); event.currentTarget.open = false; event.currentTarget.querySelector("summary")?.focus(); } }}>
      <summary aria-label={t("显示内容", "Display content")}><SlidersHorizontal size={15}/><span>{t("显示", "Display")}</span><ChevronDown className="disclosure-chevron" size={14} aria-hidden="true"/></summary>
      <div className="collection-options">
      {compact && sortControl}
      <div className="summary-display" role="group" aria-label={t("列表内容", "Collection content")}>
        {scope.q?.trim() && <CapsuleButton aria-pressed={display === "match"} onClick={() => onDisplay("match")}>{t("匹配", "Matches")}</CapsuleButton>}
        <CapsuleButton aria-pressed={display === "summary"} onClick={() => onDisplay("summary")}>{t("摘要", "Summaries")}</CapsuleButton>
        <CapsuleButton aria-pressed={display === "original"} onClick={() => onDisplay("original")}>{t("原文摘录", "Excerpts")}</CapsuleButton>
      </div>
      {compact && <div className="summary-display" role="group" aria-label={t("收藏显示方式", "Collection layout")}>
        {(["grid", "list"] as const).map(value => <CapsuleButton key={value} type="button" aria-pressed={layout === value} onClick={() => {
          onLayout(value);
          if (displayMenu.current) { displayMenu.current.open = false; displayMenu.current.querySelector("summary")?.focus(); }
        }}>{value === "grid" ? t("卡片视图", "Card view") : t("列表视图", "List view")}</CapsuleButton>)}
      </div>}
      </div>
    </details>
    {error && <p className="error" role="alert">{error}</p>}
  </div>;
}

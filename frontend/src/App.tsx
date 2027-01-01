import { CapsuleButton } from "./ui/controls";
import { useCallback, useEffect, useRef, useState, type MouseEvent as ReactMouseEvent } from "react";
import { flushSync } from "react-dom";
import * as Dialog from "@radix-ui/react-dialog";
import {
  ArrowLeft,
  ArrowRight,
  Bookmark as BookmarkIcon,
  Check,
  CircleAlert,
  Clock3,
  Command as CommandIcon,
  Folder,
  Import,
  Layers3,
  LayoutGrid,
  List,
  LoaderCircle,
  Menu,
  MessageCircle,
  Moon,
  Search,
  Settings2,
  Sun,
  WifiOff,
  X,
} from "lucide-react";
import {
  api,
  getToken,
  ApiError,
  post,
  query,
  setToken,
  type Bookmark,
  type Job,
  type Page,
  type Setup,
} from "./api";
import { Locale, useText, type Language } from "./locale";
import SetupFlow from "./Setup";
import { SettingsWorkspace } from "./SettingsWorkspace";
import { sectionFromHash, viewFromHash, viewHash, type SettingsSection, type View } from "./navigation";
import { Tasks } from "./Tasks";
import { BookmarkCard } from "./BookmarkCard";
import { CollectionTools } from "./CollectionTools";
import type { CollectionScope } from "./api";
import { LibraryDialog, LibraryRecoveryBanner, LibraryToolbar, type LibraryAction } from "./LibraryTools";
import { clearLibraryOperation, libraryStoragePrefix, loadLibraryOperations, saveLibraryOperation, type LibraryOperation } from "./library-local-state";
import { useSummaryGeneration } from "./useSummaryGeneration";
import { useTaskOperations } from "./useTaskOperations";
import { TaskRecovery } from "./TaskRecovery";
import { ChatWorkspace } from "./ChatWorkspace";
import type { ChatLaunch } from "./chat-types";
import { HealthTools } from "./HealthTools";
import { SavingSessions } from "./SavingSessions";
import { FacetBrowser } from "./FacetBrowser";
import { FacetmarkMark } from "./FacetmarkMark";
import { QuerySuggestions, SearchAnswer } from "./SearchTools";
import { CommandPalette } from "./CommandPalette";
import Reader, { Skeleton } from "./Reader";
import { gsap } from "gsap";
import { useGSAP } from "@gsap/react";
import { motionTiming } from "./motion";
import { AnimatePresence, motion } from "motion/react";
import { useReducedMotion } from "./useReducedMotion";
import { SelectionPill, useContentMotion } from "./InteractionMotion";
import "./startup.css";

type Facet = { value: string; count: number };
type Filters = { folder?: string; tag?: string; domain?: string; session?: number };
const remember = (key: string, value?: string) => {
  try {
    if (value !== undefined) localStorage.setItem(key, value);
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};

export default function App() {
  const [language, setLanguage] = useState<Language>(() =>
    remember("fm-language") === "en" ? "en" : "zh",
  );
  const [theme, setTheme] = useState(() => remember("fm-theme") || "light");
  useEffect(() => {
    document.documentElement.lang = language === "zh" ? "zh-CN" : "en";
    remember("fm-language", language);
  }, [language]);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    remember("fm-theme", theme);
  }, [theme]);
  return (
    <Locale.Provider value={language}>
      <Workbench language={language} theme={theme} setLanguage={setLanguage} setTheme={setTheme} />
    </Locale.Provider>
  );
}

function Workbench({
  language,
  theme,
  setLanguage,
  setTheme,
}: {
  language: Language;
  theme: string;
  setLanguage: (l: Language) => void;
  setTheme: (t: string) => void;
}) {
  const t = useText();
  const reduceMotion = useReducedMotion();
  const themeTransition = useRef<ViewTransition | null>(null);
  const changeTheme = (control: HTMLElement) => {
    const next = theme === "light" ? "dark" : "light";
    themeTransition.current?.skipTransition();
    if (reduceMotion || !document.startViewTransition) { setTheme(next); return; }
    const box = control.getBoundingClientRect();
    const x = box.left + box.width / 2;
    const y = box.top + box.height / 2;
    const radius = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
    const transition = document.startViewTransition(() => flushSync(() => setTheme(next)));
    themeTransition.current = transition;
    transition.ready.then(() => {
      if (themeTransition.current !== transition || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      document.documentElement.animate({ clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
        { duration: 460, easing: "cubic-bezier(.16,1,.3,1)", pseudoElement: "::view-transition-new(root)" });
    }).catch(() => {});
  };
  useEffect(() => { if (reduceMotion) themeTransition.current?.skipTransition(); }, [reduceMotion]);
  const [paired, setPaired] = useState(false);
  const [pairingRequired, setPairingRequired] = useState(false);
  const [manualToken, setManualToken] = useState("");
  const [pairingBusy, setPairingBusy] = useState(false);
  const [pairingError, setPairingError] = useState("");
  const pairingInFlight = useRef(false);
  const pairingInput = useRef<HTMLInputElement>(null);
  const bootInFlight = useRef(false);
  const connectionRetry = useRef<HTMLButtonElement>(null);
  const [bootBusy, setBootBusy] = useState(false);
  const [view, setView] = useState<View>(() => viewFromHash(location.hash));
  const importVisible = view === "setup" || view === "import";
  const [importOpened, setImportOpened] = useState(importVisible);
  useEffect(() => { if (importVisible) setImportOpened(true); }, [importVisible]);
  const [settingsSection, setSettingsSection] = useState(() => sectionFromHash(location.hash));
  const [settingsOpened, setSettingsOpened] = useState(() => viewFromHash(location.hash) === "settings");
  const [chatLaunch, setChatLaunch] = useState<ChatLaunch | null>(null);
  const [chatSelectionBusy, setChatSelectionBusy] = useState(false);
  const chatSelectionRequest = useRef<AbortController | null>(null);
  const chatSelectionGate = useRef(false);
  const [navOpen, setNavOpen] = useState(false);
  const navOpener = useRef<HTMLButtonElement | null>(null);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [job, setJob] = useState<Job>({ state: "idle" });
  const [adminAvailable, setAdminAvailable] = useState(true);
  const [facets, setFacets] = useState<Record<string, Facet[]>>({});
  const [filters, setFilters] = useState<Filters>({});
  const [folderPath, setFolderPath] = useState<{ value: string; parts: string[] } | null>(null);
  const selectedFolderParts = folderPath && folderPath.value === filters.folder ? folderPath.parts : undefined;
  const [input, setInput] = useState(() => new URLSearchParams(window.location.search).get("q") || "");
  const [search, setSearch] = useState(() => new URLSearchParams(window.location.search).get("q") || "");
  const [offset, setOffset] = useState(0);
  const [pageInput, setPageInput] = useState("1");
  const [depth, setDepth] = useState<number>();
  const [loadedPage, setPage] = useState<Page | null>(null);
  const [loadedContext, setLoadedContext] = useState("");
  const [loadedScope, setLoadedScope] = useState("");
  const [lastSearchGroup, setLastSearchGroup] = useState("");
  const [preferredLayout, setCollectionLayout] = useState(() => remember("fm-collection-layout") || "");
  const searching = Boolean(search.trim());
  const collectionLayout = preferredLayout === "grid" || preferredLayout === "list" ? preferredLayout : searching ? "list" : "grid";
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [ranking, setRanking] = useState(false);
  const [rankingError, setRankingError] = useState("");
  const [connectionError, setConnectionError] = useState("");
  const [selected, setSelected] = useState<number | null>(null);
  const [libraryAction, setLibraryAction] = useState<LibraryAction | null>(null);
  const [libraryOperations, setLibraryOperations] = useState(loadLibraryOperations);
  useEffect(() => {
    const update = (event: StorageEvent) => { if (event.key === null || event.key.startsWith(libraryStoragePrefix)) setLibraryOperations(loadLibraryOperations()); };
    window.addEventListener("storage", update);
    return () => window.removeEventListener("storage", update);
  }, []);
  const updateLibraryOperation = (value: LibraryOperation | null, requestId: string) => {
    const saved = value ? saveLibraryOperation(value) : clearLibraryOperation(requestId);
    if (value || saved) setLibraryOperations(previous => [...(value ? [value] : []), ...previous.filter(item => item.requestId !== requestId)]);
    return saved;
  };
  const [batchMode, setBatchMode] = useState(false);
  const [summaryStatus, setSummaryStatus] = useState<CollectionScope["status"]>("all");
  const [searchMode, setSearchMode] = useState("keyword");
  const [browseSort, setBrowseSort] = useState(() => {
    const saved = remember("fm-collection-sort");
    return saved === "oldest" || saved === "title" ? saved : "newest";
  });
  const [searchSort, setSearchSort] = useState("relevance");
  const collectionSort = searching ? searchSort : browseSort;
  const [searchDisplay, setSearchDisplay] = useState<"match" | "summary" | "original">("match");
  const [summaryDisplay, setSummaryDisplay] = useState<"summary" | "original">(() =>
    remember("fm-summary-display") === "original" ? "original" : "summary",
  );
  const [commandOpen, setCommandOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(() => remember("fm-sidebar-collapsed") === "1");
  const toggleSidebar = useCallback(() => {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      remember("fm-sidebar-collapsed", next ? "1" : "0");
      return next;
    });
  }, []);
  const [allMatching, setAllMatching] = useState(false);
  const [excludedIds, setExcludedIds] = useState<number[]>([]);
  const collectionScope: CollectionScope = { ...filters, q: search, status: summaryStatus, exclude_ids: excludedIds };
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [libraryNotice, setLibraryNotice] = useState("");
  useEffect(() => () => chatSelectionRequest.current?.abort(), [view, allMatching, JSON.stringify(collectionScope), selectedIds.join(",")]);
  const libraryRevision = useRef<string | undefined>(undefined);
  const refreshId = useRef(0);
  const [preview, setPreview] = useState<Bookmark | null>(null);
  const [previewError, setPreviewError] = useState("");
  const [related, setRelated] = useState<Bookmark[]>([]);
  const [drawer, setDrawer] = useState(() => matchMedia("(max-width: 1119px)").matches);
  const [previewTab, setPreviewTab] = useState("body");
  const [focusReading, setFocusReading] = useState(false);
  const workspace = useRef<HTMLElement>(null);
  const readerPane = useRef<HTMLElement>(null);
  const readerCache = useRef(new Map<number, Bookmark>());
  const focusTimeline = useRef<gsap.core.Timeline | null>(null);
  const focusFrame = useRef<number | null>(null);
  const splitScroll = useRef(0);
  const { contextSafe } = useGSAP({ scope: workspace });
  const toggleFocus = contextSafe(() => {
    const pane = readerPane.current;
    if (!pane) return;
    const before = pane.getBoundingClientRect();
    if (!focusReading)
      splitScroll.current = pane.querySelector<HTMLElement>(".preview-scroll")?.scrollTop ?? 0;
    if (focusFrame.current !== null) cancelAnimationFrame(focusFrame.current);
    const next = !focusReading;
    setFocusReading(next);
    // React commits layout before the next frame; do not queue a delayed entrance.
    focusFrame.current = requestAnimationFrame(
      contextSafe(() => {
        if (!readerPane.current) return;
        focusTimeline.current?.kill();
        gsap.set(readerPane.current, { x: 0, y: 0 });
        const after = readerPane.current.getBoundingClientRect();
        if (!next)
          readerPane.current
            .querySelector<HTMLElement>(".preview-scroll")
            ?.scrollTo({ top: splitScroll.current });
        if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
          gsap.set(readerPane.current, { clearProps: "transform" });
          return;
        }
        focusTimeline.current = gsap
          .timeline({ defaults: motionTiming })
          .fromTo(
            readerPane.current,
            { x: before.left - after.left, y: before.top - after.top },
            { x: 0, y: 0, clearProps: "transform" },
          );
      }),
    );
  });
  useEffect(
    () => () => {
      if (focusFrame.current !== null) cancelAnimationFrame(focusFrame.current);
    },
    [],
  );
  const [relatedLoading, setRelatedLoading] = useState(false);
  const [relatedError, setRelatedError] = useState("");
  const [previewRevision, setPreviewRevision] = useState(0);
  const [sessionsRevision, setSessionsRevision] = useState(0);
  const sidebar = useRef<HTMLElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  // Drawer teardown and reader exit must honor the user's deliberate search
  // destination instead of restoring the control that opened the overlay.
  const searchFocusIntent = useRef(false);
  const composing = useRef(false);
  const firstRefresh = useRef(true);
  const list = useRef<HTMLDivElement>(null);
  useContentMotion(workspace, view, view === "library" ? ".results-column" : ".page-scroll:not([hidden])", "x");
  useContentMotion(list, loadedContext);
  const browseScroll = useRef(0);
  const previewOpener = useRef<HTMLButtonElement | null>(null);
  const [requestRevision, setRequestRevision] = useState(0);
  useEffect(() => {
    const folder = filters.folder;
    if (!paired || !folder) { setFolderPath(null); return; }
    const controller = new AbortController();
    api<{ value: string; parts: string[] }>(`/bookmarks/folders/path?${query({ folder })}`, { signal: controller.signal })
      .then(path => { if (!controller.signal.aborted) setFolderPath(path); })
      .catch(() => {
        // Path metadata is supplemental. Keep exact filtering and the complete
        // saved name usable even if its hierarchy could not be read.
        if (!controller.signal.aborted) setFolderPath({ value: folder, parts: [folder] });
      });
    return () => controller.abort();
  }, [paired, filters.folder, requestRevision]);
  const requestId = useRef(0);
  const previewId = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const openView = useCallback((next: View, section?: SettingsSection) => {
    const hash = viewHash(next, section || settingsSection);
    if (location.hash !== hash)
      history.pushState(history.state, "", location.pathname + location.search + hash);
    if (next === "settings") {
      setSettingsOpened(true);
      if (section) setSettingsSection(section);
    }
    setView(next);
    setNavOpen(false);
  }, [settingsSection]);
  const homeLink = (event: ReactMouseEvent<HTMLAnchorElement>) => {
    if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
    event.preventDefault();
    setFilters({});
    setSummaryStatus("all");
    changeQuery("", true);
    openView("library");
  };
  const chatWithBookmark = (record: Bookmark) => {
    setChatLaunch({ nonce: Date.now(), bookmark_ids: [record.bookmark_id], title: record.ai_title || record.title });
    setSelected(null); setFocusReading(false);
    openView("chat");
  };
  const chatWithSelection = async () => {
    if (chatSelectionGate.current || scopePending) return;
    chatSelectionGate.current = true; setChatSelectionBusy(true);
    const request = new AbortController(); chatSelectionRequest.current = request;
    try {
      const ids = allMatching ? (await post<{ bookmark_ids: number[] }>("/chat/scopes/resolve", { scope: collectionScope }, request.signal)).bookmark_ids : selectedIds;
      if (request.signal.aborted) return;
      if (!ids.length || ids.length > 12) throw new Error(t("请选择 1–12 篇收藏一起讨论。", "Select 1–12 saved pages to discuss together."));
      setChatLaunch({ nonce: Date.now(), bookmark_ids: [...ids], title: t(`讨论所选 ${ids.length} 篇收藏`, `Discuss ${ids.length} selected pages`) });
      setSelected(null); setFocusReading(false); openView("chat");
    } catch (failure) { if (!request.signal.aborted) setLibraryNotice(String(failure)); }
    finally { chatSelectionGate.current = false; setChatSelectionBusy(false); }
  };
  const restorePreviewFocus = useCallback(() => {
    const opener = previewOpener.current;
    if (!searchFocusIntent.current && opener?.isConnected && opener.getClientRects().length) {
      opener.focus({ preventScroll: true });
    } else searchInput.current?.focus({ preventScroll: true });
  }, []);
  const closePreview = useCallback(() => {
    setSelected(null);
    setFocusReading(false);
    requestAnimationFrame(() => {
      if (list.current) list.current.scrollTop = browseScroll.current;
      restorePreviewFocus();
    });
  }, [restorePreviewFocus]);
  const invalidateLibrary = useCallback(() => {
    readerCache.current.clear();
    setRequestRevision((value) => value + 1);
    setPreviewRevision((value) => value + 1);
    setSessionsRevision((value) => value + 1);
    setDepth(undefined);
  }, []);
  const refresh = useCallback(async (reportFailure = false) => {
    const id = ++refreshId.current;
    try {
      const data = await api<Record<string, Facet[]>>("/bookmarks/facets");
      if (id !== refreshId.current && !reportFailure) return;
      if (id === refreshId.current) setFacets(data);
      try {
        const [status, task] = await Promise.all([
          api<Setup>("/admin/setup-status"),
          api<Job>("/admin/job"),
        ]);
        if (id === refreshId.current) {
          setSetup(status);
          setJob(task);
          setConnectionError("");
          if (libraryRevision.current === undefined) {
            libraryRevision.current = status.library_revision;
          } else if (status.library_revision !== libraryRevision.current) {
            invalidateLibrary();
            libraryRevision.current = status.library_revision;
          }
          setAdminAvailable(true);
          if (firstRefresh.current) {
            firstRefresh.current = false;
            if (!status.bookmarks && !remember("fm-setup-skipped") && !location.hash) {
              history.replaceState(history.state, "", location.pathname + location.search + "#setup");
              setView("setup");
            }
          }
        }
      } catch (e) {
        if (id !== refreshId.current && !reportFailure) return;
        if (id === refreshId.current && e instanceof ApiError && e.status === 403) {
          setAdminAvailable(false);
          if (!reportFailure) setConnectionError("");
        }
        if (reportFailure || !(e instanceof ApiError && e.status === 403)) throw e;
      }
    } catch (e) {
      if (id !== refreshId.current && !reportFailure) return;
      if (id === refreshId.current) setConnectionError(String(e));
      if (reportFailure) throw e;
    }
  }, [invalidateLibrary]);
  const refreshImportedCollection = useCallback(() => refresh(true), [refresh]);
  const refreshSettingsState = useCallback(() => refresh(true), [refresh]);
  const taskOperations = useTaskOperations({ enabled: paired && adminAvailable, language,
    onAccepted: async change => {
      if (change.kind === "start" || change.kind === "resume") {
        setSelectedIds([]); setAllMatching(false); setExcludedIds([]); setBatchMode(false);
        invalidateLibrary();
      }
      await refresh(true);
    },
  });
  const taskBusy = taskOperations.busy || taskOperations.operations.length > 0;
  const processingBusy = taskBusy || Boolean(job.health_check_running);
  const taskCancelBusy = taskOperations.busy || taskOperations.operations.some(value => value.change.kind === "cancel"
    && value.change.jobId === job.id && value.change.runId === job.run_id);
  const summaryGeneration = useSummaryGeneration({ setup, running: job.state === "running" || processingBusy, language,
    onTask: taskOperations.run });
  function handleLibraryAction(action: LibraryAction) {
    if (action.kind === "process" && action.mode === "summarize") void summaryGeneration.generate(action);
    else if (action.kind !== "export" && action.kind !== "process" && action.kind !== "recover" && libraryOperations.length)
      setLibraryAction({ kind: "recover", operation: libraryOperations[0] });
    else setLibraryAction(action);
  }
  async function libraryChanged(deleted?: number[]) {
    if (selected !== null && deleted?.includes(selected)) closePreview();
    setSelectedIds([]);
    setBatchMode(false);
    setAllMatching(false);
    setExcludedIds([]);
    invalidateLibrary();
    await refresh(true);
    setLibraryNotice(t("收藏已更新", "Collection updated"));
  }
  useEffect(() => {
    if (!libraryNotice) return;
    const timer = setTimeout(() => setLibraryNotice(""), 5000);
    return () => clearTimeout(timer);
  }, [libraryNotice]);
  const boot = useCallback(async () => {
    if (bootInFlight.current) return;
    bootInFlight.current = true;
    setBootBusy(true);
    setConnectionError("");
    try {
      const data = await api<{ paired: boolean; token: string }>("/app/boot");
      if (data.paired) {
        setToken(data.token);
        setPaired(true);
        setPairingRequired(false);
      } else if (getToken()) {
        try {
          await api("/stats");
          setPaired(true); setPairingRequired(false); setConnectionError("");
        } catch (error) {
          if (!(error instanceof ApiError) || ![401, 403].includes(error.status)) throw error;
          setToken(""); setPairingRequired(true);
        }
      } else setPairingRequired(true);
      setConnectionError("");
    } catch (e) {
      setConnectionError(String(e));
      requestAnimationFrame(() => connectionRetry.current?.focus({ preventScroll: true }));
    } finally {
      bootInFlight.current = false;
      setBootBusy(false);
    }
  }, []);
  useEffect(() => {
    boot();
  }, [boot]);
  useEffect(() => {
    const route = () => {
      const next = viewFromHash(location.hash);
      if (next === "settings") {
        setSettingsOpened(true);
        setSettingsSection(sectionFromHash(location.hash));
      }
      setView(next);
      setNavOpen(false);
    };
    route();
    window.addEventListener("hashchange", route);
    window.addEventListener("popstate", route);
    return () => {
      window.removeEventListener("hashchange", route);
      window.removeEventListener("popstate", route);
    };
  }, []);
  useEffect(() => {
    if (!paired) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      await refresh();
      if (!cancelled) timer = setTimeout(poll, 4000);
    };
    void poll();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [paired, refresh]);
  useEffect(() => {
    const media = matchMedia("(max-width: 1119px)");
    const update = () => {
      setDrawer(media.matches);
      if (media.matches) setFocusReading(false);
    };
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.isComposing || libraryAction) return;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        searchFocusIntent.current = true;
        setSelected(null);
        setFocusReading(false);
        openView("library");
        requestAnimationFrame(() => {
          searchInput.current?.focus({ preventScroll: true });
          searchInput.current?.select();
        });
      }
      if (event.key === "Escape" && selected !== null && !drawer && !event.defaultPrevented &&
          !document.querySelector(".task-recovery:popover-open")) {
        event.preventDefault();
        if (focusReading) {
          setFocusReading(false);
          requestAnimationFrame(() =>
            readerPane.current
              ?.querySelector<HTMLElement>(".preview-scroll")
              ?.scrollTo({ top: splitScroll.current }),
          );
        } else closePreview();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [selected, drawer, closePreview, focusReading, libraryAction, openView]);
  useEffect(() => {
    if (!navOpen) return;
    const previous = navOpener.current || document.activeElement as HTMLElement | null;
    const focusables = () =>
      Array.from(
        sidebar.current?.querySelectorAll<HTMLElement>(
          'a[href],button:not(:disabled),summary,input:not(:disabled),[tabindex="0"]',
        ) || [],
      ).filter((el) => el.offsetParent !== null);
    focusables()[0]?.focus();
    const trap = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setNavOpen(false);
      } else if (e.key === "Tab") {
        const elements = focusables();
        const index = elements.indexOf(document.activeElement as HTMLElement);
        if (!elements.length) {
          e.preventDefault();
          return;
        }
        if (e.shiftKey && index <= 0) {
          e.preventDefault();
          elements.at(-1)?.focus();
        } else if (!e.shiftKey && (index < 0 || index === elements.length - 1)) {
          e.preventDefault();
          elements[0]?.focus();
        }
      }
    };
    document.addEventListener("keydown", trap, true);
    return () => {
      document.removeEventListener("keydown", trap, true);
      requestAnimationFrame(() => {
        if (searchFocusIntent.current) searchInput.current?.focus({ preventScroll: true });
        else if (previous?.isConnected && previous.getClientRects().length) previous.focus({ preventScroll: true });
        else searchInput.current?.focus({ preventScroll: true });
      });
    };
  }, [navOpen]);
  function commitQuery(value: string, force: boolean) {
    if (!force && value === search && offset === 0) return;
    browseScroll.current = 0;
    list.current?.scrollTo({ top: 0 });
    setSelected(null);
    setFocusReading(false);
    abortRef.current?.abort();
    requestId.current++;
    setSearch(value);
    if (!value.trim()) {
      setSearchSort("relevance");
      setSearchDisplay("match");
    }
    setOffset(0);
    setDepth(undefined);
    if (force) setRequestRevision(revision => revision + 1);
  }
  function changeQuery(value: string, force = false) {
    setInput(value);
    if (composing.current) return;
    commitQuery(value, force);
  }
  const filterKey = JSON.stringify(filters);
  const resultScope = JSON.stringify([search, filterKey, summaryStatus, collectionSort, searchMode]);
  const resultContext = JSON.stringify([search, offset, filterKey, summaryStatus, collectionSort, searchMode]);
  // While refining a query, keep the last view out of the actionable page.
  // Selection, pagination, keyboard navigation and synthesis all read page.
  const searchGroup = searching ? JSON.stringify([filterKey, summaryStatus, collectionSort, searchMode]) : "";
  const page =
    loadedContext === resultContext || (loadedScope === resultScope && loadedPage)
      ? loadedPage
      : null;
  const scopePending = loading || !page || Boolean(error);
  const pagingPending = scopePending || ranking;
  const activeFilters = Object.entries(filters).filter(([, value]) => value !== undefined);
  const pageSize = page?.limit || 30;
  const currentPage = Math.floor(offset / pageSize) + 1;
  const paginationPage = page;
  const pageCount = Math.max(1, Math.ceil((paginationPage?.total || 0) / pageSize));
  useEffect(() => setPageInput(String(currentPage)), [currentPage, filterKey, search]);
  useEffect(() => {
    setSelectedIds([]);
    setBatchMode(false);
    setAllMatching(false);
    setExcludedIds([]);
  }, [search, filterKey, summaryStatus, searchMode]);
  const hasSearchContext = Boolean(
    search.trim() ||
      Object.values(filters).some((value) => value !== undefined) ||
      (setup?.bookmarks || 0) > 0,
  );
  const semantic = Boolean(
    setup &&
      !setup.demo &&
      setup.channels.embed.configured &&
      setup.has_vectors &&
      setup.vector_compatible &&
      !setup.pending_apply,
  );
  useEffect(() => {
    if (!paired || view !== "library") return;
    const id = ++requestId.current;
    const abort = new AbortController();
    abortRef.current = abort;
    const update = (data: Page, provisional = false) => {
      if (id === requestId.current && !abort.signal.aborted) {
        if (!provisional && offset > 0 && offset >= data.total) {
          setOffset(Math.max(0, Math.ceil(data.total / data.limit) - 1) * data.limit);
          return;
        }
        setPage(data);
        setLoadedContext(resultContext);
        setLoadedScope(resultScope);
        setLastSearchGroup(searchGroup);
        if (data.depth) setDepth(data.depth);
        setLoading(false);
      }
    };
    setLoading(true);
    setError("");
    setRankingError("");
    const wantsRanking = Boolean(search.trim() && searchMode === "semantic" && semantic);
    setRanking(wantsRanking);
    const timer = setTimeout(
      async () => {
        try {
          if (wantsRanking) {
            let fast: Page | undefined;
            try {
              fast = await api<Page>(`/quick?${query({ ...filters, q: search, offset, limit: 30, depth })}`, { signal: abort.signal });
              update(fast, true);
            } catch {
              if (abort.signal.aborted || id !== requestId.current) return;
            }
            try {
              update(await post<Page>("/search", { q: search, offset, limit: 30, depth: depth ?? fast?.depth,
                filters: activeFilters.length ? filters : undefined }, abort.signal));
            } catch (failure) {
              if (!fast) throw failure;
              if (id === requestId.current && !abort.signal.aborted) setRankingError(String(failure));
            }
            return;
          }
          update(await api<Page>(`/bookmarks?${query({ ...filters, q: search, status: summaryStatus, sort: collectionSort, offset, limit: 30 })}`, {
            signal: abort.signal,
          }));
        } catch (e) {
          if (id === requestId.current && !abort.signal.aborted) {
            setError(String(e));
            setLoading(false);
          }
        } finally {
          if (id === requestId.current && !abort.signal.aborted) setRanking(false);
        }
      },
      search ? 240 : 0,
    );
    return () => {
      clearTimeout(timer);
      abort.abort();
    };
    // Depth is the returned ranking snapshot; updating it must not restart page one.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [paired, view, search, offset, filterKey, summaryStatus, collectionSort, searchMode, semantic, requestRevision]);
  useEffect(() => {
    if (selected === null) {
      setPreview(null);
      return;
    }
    const id = ++previewId.current;
    const abort = new AbortController();
    setPreview(readerCache.current.get(selected) || null);
    setRelated([]);
    setPreviewError("");
    setRelatedError("");
    setRelatedLoading(true);
    api<Bookmark>(`/bookmark/${selected}?body=true`, { signal: abort.signal })
      .then((record) => {
        if (id === previewId.current && !abort.signal.aborted) {
          readerCache.current.set(record.bookmark_id, record);
          if (readerCache.current.size > 24)
            readerCache.current.delete(readerCache.current.keys().next().value!);
          setPreview(record);
        }
      })
      .catch((e) => {
        if (!abort.signal.aborted && e instanceof ApiError && e.status === 404) {
          closePreview();
          setLibraryNotice(t("这条收藏已被移除", "This bookmark was removed"));
          return;
        }
        if (!abort.signal.aborted) setPreviewError(String(e));
      });
    api<Bookmark[]>(`/bookmark/${selected}/related`, { signal: abort.signal })
      .then((records) => {
        if (id === previewId.current) setRelated(records);
      })
      .catch((e) => {
        if (!abort.signal.aborted) setRelatedError(String(e));
      })
      .finally(() => {
        if (!abort.signal.aborted) setRelatedLoading(false);
      });
    return () => abort.abort();
  }, [selected, previewRevision]);
  const items = page?.items || page?.hits || [];
  const retaining = Boolean(!page && !error && searchGroup && searchGroup === lastSearchGroup && loadedPage);
  const visibleItems = retaining ? loadedPage?.items || loadedPage?.hits || [] : items;
  const expandedItems = searching && page?.expanded ? page.expanded : [];
  const semanticSelection = Boolean(search.trim() && searchMode === "semantic" && semantic);
  const display = semanticSelection ? "match" : searching ? searchDisplay : summaryDisplay;
  // At a pinned ranking depth, has_more can indicate candidates beyond the
  // ranked pool. Only request pages that can be read at the same depth.
  const moreRankedRows = page && page.offset + page.limit < page.total;
  const canPageForward = page?.has_more && (!semanticSelection || moreRankedRows);
  const rankingLimitReached = semanticSelection && page?.has_more && !moreRankedRows;
  // The modal reader covers the collection. Retain the underlying controls so
  // its nested scroll ranges stay unchanged until the drawer closes.
  const showCollectionControls = selected === null || drawer;
  function selectFilter(key: keyof Filters, value: string | number | undefined) {
    openView("library");
    setSelected(null);
    setFocusReading(false);
    // Re-selecting a category must not abort the request already loading it.
    if (filters[key] === value && offset === 0) return;
    browseScroll.current = 0;
    list.current?.scrollTo({ top: 0 });
    abortRef.current?.abort();
    requestId.current++;
    setFilters((old) => ({ ...old, [key]: value }));
    setOffset(0);
    setDepth(undefined);
  }
  function paginate(next: number) {
    if (next === offset || pagingPending) return;
    abortRef.current?.abort();
    requestId.current++;
    setSelected(null);
    setFocusReading(false);
    browseScroll.current = 0;
    setOffset(next);
    list.current?.scrollTo({ top: 0 });
  }
  function clearFilters() {
    if (!activeFilters.length) return;
    abortRef.current?.abort();
    requestId.current++;
    setSelected(null);
    setFocusReading(false);
    setFilters({});
    setOffset(0);
    setDepth(undefined);
    browseScroll.current = 0;
    list.current?.scrollTo({ top: 0 });
  }
  function filterName(key: string) {
    return key === "folder" ? t("文件夹", "Folder") : key === "tag" ? t("标签", "Tag") :
      key === "domain" ? t("站点", "Site") : t("批次", "Session");
  }
  const select = (id: number, button?: HTMLButtonElement) => {
    searchFocusIntent.current = false;
    if (selected === null) browseScroll.current = list.current?.scrollTop ?? 0;
    if (button || selected === null) previewOpener.current = button ?? null;
    setPreview(readerCache.current.get(id) || null);
    setPreviewError("");
    setPreviewTab("body");
    setSelected(id);
  };
  const selectedPosition = items.findIndex((item) => item.bookmark_id === selected);
  const moveSelection = (step: number) => {
    const next = items[selectedPosition + step];
    const button =
      list.current?.querySelectorAll<HTMLButtonElement>(".bookmark-preview")[selectedPosition + step];
    if (next) {
      select(next.bookmark_id, button);
    }
  };
  useEffect(() => {
    const onCommandKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.shiftKey && event.key.toLowerCase() === "p") {
        event.preventDefault();
        setCommandOpen((open) => !open);
        return;
      }
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === "b") {
        if (view === "library" && paired) {
          event.preventDefault();
          toggleSidebar();
        }
      }
    };
    window.addEventListener("keydown", onCommandKey);
    return () => window.removeEventListener("keydown", onCommandKey);
  }, [view, paired, toggleSidebar]);
  useEffect(() => {
    const onStepKey = (event: KeyboardEvent) => {
      if (view !== "library" || libraryAction || navOpen || event.defaultPrevented ||
          event.isComposing || event.ctrlKey || event.metaKey || event.shiftKey) return;
      if (document.querySelector('[role="dialog"], .task-recovery:popover-open')) return;
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" ||
          target.tagName === "SELECT" || target.isContentEditable)) {
        return;
      }
      const key = event.key.toLowerCase();
      const nextStep = (key === "j" && !event.altKey) || (event.altKey && event.key === "ArrowDown");
      const prevStep = (key === "k" && !event.altKey) || (event.altKey && event.key === "ArrowUp");
      if (!nextStep && !prevStep) return;
      if (!items.length) return;
      event.preventDefault();
      if (selectedPosition < 0) {
        select(items[0].bookmark_id);
        list.current?.querySelector<HTMLElement>(".result-row")?.scrollIntoView({ block: "nearest" });
      } else {
        const nextIndex = selectedPosition + (nextStep ? 1 : -1);
        if (nextIndex < 0 || nextIndex >= items.length) return;
        moveSelection(nextStep ? 1 : -1);
        list.current?.querySelectorAll<HTMLElement>(".result-row")[nextIndex]?.scrollIntoView({ block: "nearest" });
      }
    };
    window.addEventListener("keydown", onStepKey);
    return () => window.removeEventListener("keydown", onStepKey);
  }, [view, libraryAction, navOpen, items, selectedPosition]);
  const previewContent = (
    <Reader
      record={preview}
      selected={selected}
      pending={selected !== null && !preview && !previewError}
      error={previewError}
      related={related}
      relatedLoading={relatedLoading}
      relatedError={relatedError}
      tab={previewTab}
      setTab={setPreviewTab}
      hit={items.find((item) => item.bookmark_id === selected)}
      search={search}
      language={language}
      onClose={closePreview}
      onRetry={() => setPreviewRevision((v) => v + 1)}
      onSelect={(id) => select(id)}
      onAction={adminAvailable ? handleLibraryAction : undefined}
      onSourceSaved={adminAvailable ? invalidateLibrary : undefined}
      onChat={adminAvailable ? chatWithBookmark : undefined}
      running={job.state === "running"}
      processingDisabled={processingBusy}
      onQuery={(q) => {
        changeQuery(q, true);
        if (drawer) closePreview();
      }}
      onTag={(tag) => {
        selectFilter("tag", tag);
        if (drawer) closePreview();
      }}
      focus={focusReading}
      onFocus={toggleFocus}
      canFocus={!drawer}
      position={selectedPosition}
      total={items.length}
      onPrevious={selectedPosition > 0 ? () => moveSelection(-1) : undefined}
      onNext={
        selectedPosition >= 0 && selectedPosition < items.length - 1
          ? () => moveSelection(1)
          : undefined
      }
    />
  );
  return (
    <div className={`app-shell ${paired && view === "library" ? "has-collection" : ""} ${focusReading ? "is-reading-focused" : ""} ${sidebarCollapsed ? "is-sidebar-collapsed" : ""}`}>
      <header className="app-header" inert={navOpen} aria-hidden={navOpen}>
        <CapsuleButton
          className="icon-button nav-trigger"
          aria-label={t("打开导航", "Open navigation")}
          onClick={event => { searchFocusIntent.current = false; navOpener.current = event.currentTarget; setNavOpen(true); }}
        >
          <Menu />
        </CapsuleButton>
        <a
          className="brand app-brand"
          href="/app"
          onClick={homeLink}
        >
          <FacetmarkMark />
          <span>Facetmark</span>
        </a>
        <nav className="header-navigation" aria-label={t("主要导航", "Main navigation")}>
          <CapsuleButton
            className={view === "library" ? "active" : ""}
            aria-label={t("全部书签", "All bookmarks")}
            aria-current={view === "library" ? "page" : undefined}
            onClick={() => {
              openView("library");
              setFilters({});
              setSummaryStatus("all");
              changeQuery("", true);
            }}
          >
            <SelectionPill active={view === "library"} group="app-navigation" />
            <BookmarkIcon size={22} aria-hidden="true" />
            <span>{t("全部书签", "All bookmarks")}</span>
          </CapsuleButton>
          <CapsuleButton
            className={view === "sessions" ? "active" : ""}
            aria-label={t("浏览批次", "Saving sessions")}
            aria-current={view === "sessions" ? "page" : undefined}
            onClick={() => openView("sessions")}
          >
            <SelectionPill active={view === "sessions"} group="app-navigation" />
            <Clock3 size={22} aria-hidden="true" />
            <span>{t("浏览批次", "Saving sessions")}</span>
          </CapsuleButton>
          <CapsuleButton className={`chat-nav-button ${view === "chat" ? "active" : ""}`}
            aria-label={t("AI 对话", "AI chat")} aria-current={view === "chat" ? "page" : undefined}
            onClick={() => { setFocusReading(false); openView("chat"); }}>
            <SelectionPill active={view === "chat"} group="app-navigation" />
            <MessageCircle size={22} aria-hidden="true"/><span className="chat-nav-label">{t("AI 对话", "AI chat")}</span>
          </CapsuleButton>
        </nav>
        {paired && view === "library" && <div className="workspace-search">
          <div className="search-box">
            <Search size={19} aria-hidden="true" />
            <input
              ref={searchInput}
              aria-label={t("搜索书签", "Search bookmarks")}
              placeholder={t("搜标题、标签或记得的一句话", "Search titles, tags or a phrase you remember")}
              value={input}
              onChange={event => changeQuery(event.target.value)}
              onCompositionStart={() => {
                composing.current = true;
                abortRef.current?.abort();
                requestId.current++;
              }}
              onCompositionEnd={event => {
                composing.current = false;
                changeQuery(event.currentTarget.value, true);
              }}
              onBlur={event => {
                if (!composing.current) return;
                composing.current = false;
                changeQuery(event.currentTarget.value, true);
              }}
              onKeyDown={event => {
                if (event.nativeEvent.isComposing || composing.current || event.nativeEvent.keyCode === 229) return;
                if (event.key === "Enter") changeQuery(input, true);
                if (event.key === "ArrowDown" && !pagingPending && !event.altKey && !event.shiftKey &&
                    !event.ctrlKey && !event.metaKey && input === search) {
                  const first = list.current?.querySelector<HTMLButtonElement>(".bookmark-preview:not(:disabled)");
                  if (first) { event.preventDefault(); first.focus(); }
                }
              }}
            />
            {input ? <CapsuleButton className="icon-button" aria-label={t("清空搜索", "Clear search")}
              onClick={() => changeQuery("", true)}><X size={16} /></CapsuleButton> : <kbd>Ctrl K</kbd>}
          </div>
          <div className="query-tool">
            <QuerySuggestions text={input} onSelect={value => {
              changeQuery(value, true);
              searchInput.current?.focus();
            }} />
          </div>
          <CapsuleButton className="filter-trigger" onClick={event => { searchFocusIntent.current = false; navOpener.current = event.currentTarget; setNavOpen(true); }}
            aria-label={t("筛选收藏", "Filter collection")}
            aria-describedby={activeFilters.length ? "active-filter-count" : undefined}>
            <Folder size={17} /><span>{t("分类", "Categories")}</span>
            {activeFilters.length > 0 && <>
              <span className="filter-indicator" aria-hidden="true">{activeFilters.length}</span>
              <span id="active-filter-count" className="sr-only">
                {t(`已启用 ${activeFilters.length} 项筛选`, `${activeFilters.length} active filters`)}
              </span>
            </>}
          </CapsuleButton>
        </div>}
        <div className="header-utilities">
          {setup?.demo && <span className="demo-label">{t("合成演示数据", "Synthetic demo")}</span>}
          <div className="utility-cluster">
            {paired && adminAvailable && taskOperations.showRecovery && <TaskRecovery operations={taskOperations.operations} busy={taskOperations.busy} error={taskOperations.error}
              onCheck={id => { void taskOperations.check(id); }} onRetry={id => { void taskOperations.check(id, true); }} onEdit={async id => {
                const change = await taskOperations.abandon(id);
                if (!change) return;
                if (change.kind === "start" && change.values.mode !== "index") {
                  setLibraryAction({ kind: "process", mode: change.values.mode, ids: change.values.bookmark_ids,
                    scope: change.values.scope ?? undefined, reprocess: change.values.force });
                } else openView("tasks");
              }}/>}
            {adminAvailable && (
              <>
                <CapsuleButton
                  className="icon-button utility-label"
                  aria-label={t("任务", "Tasks")}
                  aria-pressed={view === "tasks"}
                  title={t("任务", "Tasks")}
                  onClick={() => openView("tasks")}
                >
                  <SelectionPill active={view === "tasks"} group="app-navigation" />
                  {job.state === "running" ? <LoaderCircle className="spin" /> : <Layers3 />}
                  <span>{t("任务", "Tasks")}</span>
                </CapsuleButton>
                <CapsuleButton
                  className="icon-button utility-label"
                  aria-label={t("设置", "Settings")}
                  aria-pressed={view === "settings"}
                  title={t("设置", "Settings")}
                  onClick={() => openView("settings")}
                >
                  <SelectionPill active={view === "settings"} group="app-navigation" />
                  <Settings2 />
                  <span>{t("设置", "Settings")}</span>
                </CapsuleButton>
              </>
            )}
            <CapsuleButton
              className="icon-button"
              aria-label={t("快捷命令中心", "Command palette")}
              title={t("快捷命令 (Ctrl+Shift+P · Ctrl+B 收放侧栏)", "Command palette (Ctrl+Shift+P · Ctrl+B sidebar)")}
              onClick={() => setCommandOpen(true)}
            >
              <CommandIcon />
            </CapsuleButton>
            <CapsuleButton
              className="icon-button"
              aria-label={t("切换主题", "Toggle theme")}
              onClick={event => changeTheme(event.currentTarget)}
            >
              {theme === "light" ? <Moon /> : <Sun />}
            </CapsuleButton>
            <CapsuleButton
              className="language"
              aria-label={t("切换语言", "Switch language")}
              onClick={() => setLanguage(language === "zh" ? "en" : "zh")}
            >
              {language === "zh" ? "EN" : "中文"}
            </CapsuleButton>
          </div>
          {adminAvailable && (
            <CapsuleButton className="header-import" onClick={() => openView("import")}>
              <Import size={16} />
              <span>{t("导入书签", "Import bookmarks")}</span>
            </CapsuleButton>
          )}
        </div>
      </header>
      <aside
        ref={sidebar}
        inert={!navOpen}
        aria-hidden={!navOpen}
        role={navOpen ? "dialog" : undefined}
        aria-modal={navOpen ? true : undefined}
        aria-label={t("导航", "Navigation")}
        className={`sidebar ${navOpen ? "is-open" : ""}`}
      >
        <a
          className="brand"
          href="/app"
          onClick={homeLink}
        >
          <FacetmarkMark />
          <span>Facetmark</span>
        </a>
        <div className="nav-section-label">{t("书库与筛选", "Library & filters")}</div>
        <nav className="main-nav" aria-label={t("工作区", "Workspace")}>
          <CapsuleButton
            className={
              view === "library" && !Object.values(filters).some((v) => v !== undefined)
                ? "active"
                : ""
            }
            onClick={() => {
              openView("library");
              setFilters({});
              setSummaryStatus("all");
              changeQuery("", true);
            }}
          >
            <BookmarkIcon />
            {t("全部书签", "All bookmarks")}
            <span className="count">{setup?.bookmarks ?? "—"}</span>
          </CapsuleButton>
          <CapsuleButton
            className={view === "sessions" ? "active" : ""}
            onClick={() => openView("sessions")}
          >
            <Clock3 />
            {t("浏览批次", "Saving sessions")}
          </CapsuleButton>
          <CapsuleButton className={`chat-nav-button ${view === "chat" ? "active" : ""}`}
            onClick={() => { setFocusReading(false); openView("chat"); }}>
            <MessageCircle />{t("AI 对话", "AI chat")}
          </CapsuleButton>
        </nav>
        <div className="facet-nav">
          {/* The collection sidebar below repeats this directory at ≥960px.
              Mount only while the drawer is open so both copies do not fetch. */}
          {navOpen && <FacetBrowser filters={filters} folderPath={selectedFolderParts} enabled={paired && navOpen} revision={requestRevision} onSelect={selectFilter}
            onManage={adminAvailable && job.state !== "running" ? () => { setNavOpen(false); setLibraryAction({ kind: "taxonomy" }); } : undefined} />}
        </div>
        <div className="sidebar-bottom">
          {adminAvailable && (
            <>
              <CapsuleButton
                className={view === "import" ? "active" : ""}
                onClick={() => openView("import")}
              >
                <Import />
                {t("导入书签", "Import bookmarks")}
              </CapsuleButton>
              <CapsuleButton
                className={view === "tasks" ? "active" : ""}
                onClick={() => openView("tasks")}
              >
                {job.state === "running" ? <LoaderCircle className="spin" /> : <Layers3 />}
                {t("任务", "Tasks")}
                {job.state === "running" && <span className="activity-dot" />}
              </CapsuleButton>
              <CapsuleButton
                className={view === "settings" ? "active" : ""}
                onClick={() => openView("settings")}
              >
                <Settings2 />
                {t("设置", "Settings")}
              </CapsuleButton>
            </>
          )}
          <div className="appearance">
            <CapsuleButton
              className="icon-button"
              aria-label={t("快捷命令中心", "Command palette")}
              title={t("快捷命令 (Ctrl+Shift+P · Ctrl+B 收放侧栏)", "Command palette (Ctrl+Shift+P · Ctrl+B sidebar)")}
              onClick={() => setCommandOpen(true)}
            >
              <CommandIcon />
            </CapsuleButton>
            <CapsuleButton
              className="icon-button"
              aria-label={t("切换主题", "Toggle theme")}
              onClick={event => changeTheme(event.currentTarget)}
            >
              {theme === "light" ? <Moon /> : <Sun />}
            </CapsuleButton>
            <CapsuleButton
              className="language"
              aria-label={t("切换语言", "Switch language")}
              onClick={() => setLanguage(language === "zh" ? "en" : "zh")}
            >
              {language === "zh" ? "EN" : "中文"}
            </CapsuleButton>
            <span className="local-status">
              {connectionError ? (
                paired ? <CircleAlert size={13} /> : <WifiOff size={13} />
              ) : paired ? (
                <Check size={13} />
              ) : (
                <LoaderCircle size={13} className="spin" />
              )}
              {connectionError
                ? paired ? t("状态待更新", "Status unavailable") : t("连接中断", "Disconnected")
                : paired
                  ? t("书库已连接", "Connected")
                  : t("连接中", "Connecting")}
            </span>
          </div>
        </div>
      </aside>
      {navOpen && (
        <button
          className="nav-scrim"
          data-no-ink
          aria-label={t("关闭导航", "Close navigation")}
          onClick={() => setNavOpen(false)}
        />
      )}
      {paired && view === "library" && <aside className="collection-sidebar" inert={navOpen || focusReading}
        aria-hidden={navOpen || focusReading} aria-label={t("收藏目录", "Collection directory")}>
        <FacetBrowser filters={filters} folderPath={selectedFolderParts} enabled={!navOpen} revision={requestRevision} onSelect={selectFilter}
          onManage={adminAvailable && job.state !== "running" ? () => setLibraryAction({ kind: "taxonomy" }) : undefined} />
      </aside>}
      <main
        ref={workspace}
        inert={navOpen}
        aria-hidden={navOpen}
        className={`main-workspace ${paired && view === "library" ? "with-preview" : ""} ${connectionError ? "has-connection-error" : ""} ${selected !== null ? "has-selection" : "browse-mode"} ${selected !== null && !drawer ? "has-reader-index" : ""} ${collectionLayout === "list" ? "list-mode" : ""} ${focusReading && view === "library" ? "focus-mode" : ""}`}
      >
        {connectionError && (
          <div className="connection-error" role="alert">
            {paired ? <CircleAlert size={16} /> : <WifiOff size={16} />}
            <span>
              {paired ? t(
                "应用状态暂时无法读取，请重新读取。",
                "App status is temporarily unavailable. Please reload it.",
              ) : t(
                "服务连接中断。请确认 Facetmark 正在运行。",
                "Connection lost. Check that Facetmark is running.",
              )}{" "}
              <small>{connectionError}</small>
            </span>
            <CapsuleButton
              ref={connectionRetry}
              className="secondary"
              aria-label={paired ? t("重新读取应用状态", "Reload app status") : t("重新连接", "Reconnect")}
              title={paired ? t("重新读取应用状态", "Reload app status") : t("重新连接", "Reconnect")}
              disabled={!paired && bootBusy}
              onClick={() => {
                if (paired) {
                  refresh();
                  setRequestRevision((v) => v + 1);
                } else boot();
              }}
            >
              {paired ? t("重新读取", "Reload") : t("重新连接", "Reconnect")}
            </CapsuleButton>
          </div>
        )}
        {pairingRequired && !paired ? (
          <form className="pairing-screen startup-screen" onSubmit={async event => {
            event.preventDefault();
            if (pairingInFlight.current || !manualToken.trim()) return;
            pairingInFlight.current = true;
            setPairingBusy(true); setPairingError("");
            setToken(manualToken.trim());
            try {
              await api("/stats");
              setPaired(true); setPairingRequired(false); setManualToken(""); setConnectionError("");
            } catch (error) {
              setToken(""); setPairingError(String(error));
              requestAnimationFrame(() => pairingInput.current?.focus({ preventScroll: true }));
            } finally { pairingInFlight.current = false; setPairingBusy(false); }
          }}>
            <div className="startup-identity"><FacetmarkMark /></div>
            <h1>{t("连接你的书库", "Connect your library")}</h1>
            <p id="pairing-description">
              {t(
                "请输入服务生成的配对令牌。远程访问不会自动提供令牌。",
                "Enter the pairing token generated by your service. Remote access does not disclose it automatically.",
              )}
            </p>
            <label className="field">
              {t("配对令牌", "Pairing token")}
              <input
                ref={pairingInput}
                type="password"
                required
                autoComplete="off"
                spellCheck={false}
                maxLength={4096}
                aria-describedby={`pairing-description${pairingError ? " pairing-error" : ""}`}
                aria-invalid={Boolean(pairingError)}
                value={manualToken}
                disabled={pairingBusy}
                onChange={(e) => setManualToken(e.target.value)}
              />
            </label>
            <CapsuleButton
              type="submit"
              className="primary"
              disabled={pairingBusy || !manualToken.trim()}
            >
              {pairingBusy && <LoaderCircle size={16} className="spin" />}
              {pairingBusy ? t("正在连接…", "Connecting…") : t("连接", "Connect")}
            </CapsuleButton>
            {pairingError && <p id="pairing-error" className="pairing-error" role="alert">{pairingError}</p>}
          </form>
        ) : !paired ? (
          <section className="startup-screen" data-phase={connectionError ? "error" : "connecting"}>
            <div className="startup-identity"><FacetmarkMark /></div>
            <h1>{connectionError ? t("暂时无法打开书库", "Your library is unavailable") : t("正在打开你的书库", "Opening your library")}</h1>
            <p role="status">{connectionError ? t("请确认服务正在运行，再重新连接。", "Check that the service is running, then reconnect.") :
              t("让收藏回到眼前，接着上次的思考。", "Bring your saved pages back into view.")}</p>
            {!connectionError && <div className="startup-track" aria-hidden="true"><span /></div>}
          </section>
        ) : view === "library" ? (
          <>
            <section className="results-column" inert={focusReading}>
              <header className="search-header">
                <div className="workspace-toolbar">
                  <h1 title={filters.folder || filters.tag || filters.domain}>
                    {search.trim() ? t("搜索结果", "Search results") :
                      filters.folder !== undefined ? selectedFolderParts?.at(-1) || filters.folder || t("未分类", "Unfiled") :
                      filters.tag || filters.domain || (filters.session !== undefined ? t("浏览批次", "Saving session") : t("我的收藏", "Your collection"))}
                  </h1>
                </div>
                {adminAvailable && showCollectionControls && <LibraryRecoveryBanner operations={libraryOperations}
                  onOpen={operation => setLibraryAction({ kind: "recover", operation })}/>}
                {adminAvailable && showCollectionControls && <LibraryToolbar
                  batch={batchMode && !allMatching} ids={selectedIds} pageIds={items.map(item => item.bookmark_id)}
                  disabled={job.state === "running" || summaryGeneration.busy || taskBusy} pending={scopePending || summaryGeneration.busy || taskBusy || chatSelectionBusy}
                  processingDisabled={processingBusy}
                  onBatch={value => { setBatchMode(value); if (!value || allMatching) { setSelectedIds([]); setAllMatching(false); setExcludedIds([]); } }}
                  onIds={setSelectedIds} onAction={handleLibraryAction} onChat={() => void chatWithSelection()}
                  selectedCount={allMatching ? Math.max(0, (page?.total || 0) - excludedIds.length) : selectedIds.length}
                  total={semanticSelection ? items.length : page?.total || 0} crossPage={!semanticSelection}
                  allSelected={allMatching ? !excludedIds.length : semanticSelection
                    ? items.length > 0 && items.every(item => selectedIds.includes(item.bookmark_id))
                    : selectedIds.length > 0 && selectedIds.length === page?.total}
                  onAll={() => {
                    setBatchMode(false); setExcludedIds([]);
                    if (semanticSelection) {
                      setAllMatching(false); setSelectedIds(ids => [...new Set([...ids, ...items.map(item => item.bookmark_id)])].slice(0, 1000));
                    } else { setAllMatching(true); setSelectedIds([]); }
                  }}
                  onClear={() => { setAllMatching(false); setBatchMode(false); setExcludedIds([]); setSelectedIds([]); }}
                  onSummarize={() => handleLibraryAction({ kind: "process", mode: "summarize",
                    ...(allMatching ? { scope: collectionScope, reprocess: true }
                      : selectedIds.length ? { ids: selectedIds }
                        : semanticSelection ? { ids: items.map(item => item.bookmark_id), reprocess: false }
                          : { scope: collectionScope }) })}
                />}
                {showCollectionControls && !semanticSelection && <CollectionTools scope={collectionScope} page={page} display={display} onDisplay={value => {
                  if (searching) setSearchDisplay(value);
                  else if (value !== "match") { setSummaryDisplay(value); remember("fm-summary-display", value); }
                }}
                  sort={page?.sort || collectionSort} onSort={value => {
                    if (searching) setSearchSort(value);
                    else { setBrowseSort(value); remember("fm-collection-sort", value); }
                    setOffset(0);
                  }}
                  onStatus={value => { setSummaryStatus(value); setOffset(0); }} disabled={scopePending}
                  layout={collectionLayout === "list" ? "list" : "grid"} onLayout={value => { setCollectionLayout(value); remember("fm-collection-layout", value); }}
                  job={job} onTask={taskOperations.run} taskBusy={processingBusy} admin={adminAvailable}/>}
                <div className="search-controls">
                  <div className="search-meta">
                    {semantic && <select className="search-mode-select" aria-label={t("检索方式", "Search mode")} value={searchMode}
                      onChange={event => { setSearchMode(event.target.value); setOffset(0); setDepth(undefined); }}>
                      <option value="keyword">{t("关键词", "Keyword")}</option>
                      <option value="semantic" disabled={!semantic}>{t("语义检索", "Semantic search")}</option>
                    </select>}
                    <span className="collection-hint" role="status">
                      {search
                        ? searchMode === "semantic" && semantic
                          ? ranking ? t("正在语义检索，先显示关键词结果", "Ranking; showing keyword matches first")
                            : rankingError || page?.degraded_from ? t("当前显示关键词结果", "Showing keyword matches")
                              : t("语义检索结果", "Semantic results")
                          : t("全部关键词匹配", "All keyword matches")
                        : t("直接打开原网页 · 摘要就地浏览", "Open original pages · Read summaries here")}
                    </span>
                    {showCollectionControls && <div className={`collection-view-switch${semanticSelection ? " has-semantic-results" : ""}`} role="group" aria-label={t("收藏显示方式", "Collection layout")}>
                      {[{ value: "grid", label: t("卡片视图", "Card view"), Icon: LayoutGrid },
                        { value: "list", label: t("列表视图", "List view"), Icon: List }].map(({ value, label, Icon }) =>
                        <CapsuleButton key={value} type="button" aria-label={label} title={label} aria-pressed={collectionLayout === value}
                          onClick={() => { setCollectionLayout(value); remember("fm-collection-layout", value); }}><SelectionPill active={collectionLayout === value} group="collection-layout" /><Icon size={16} /></CapsuleButton>)}
                      {semanticSelection && <CapsuleButton className="collection-view-toggle" type="button"
                        aria-label={collectionLayout === "grid" ? t("列表视图", "List view") : t("卡片视图", "Card view")}
                        title={collectionLayout === "grid" ? t("列表视图", "List view") : t("卡片视图", "Card view")}
                        onClick={() => {
                          const value = collectionLayout === "grid" ? "list" : "grid";
                          setCollectionLayout(value); remember("fm-collection-layout", value);
                        }}>{collectionLayout === "grid" ? <List size={16} /> : <LayoutGrid size={16} />}</CapsuleButton>}
                    </div>}
                  </div>
                </div>
                {activeFilters.length > 0 && (
                  <div className="filter-chips" aria-label={t("当前筛选", "Active filters")}>
                    {activeFilters.map(([key, value]) => (
                        <CapsuleButton
                          key={key}
                          title={`${filterName(key)}: ${value === "" ? t("未分类", "Unfiled") : value}`}
                          aria-label={t(`移除${filterName(key)}筛选：${value === "" ? "未分类" : value}`, `Remove ${filterName(key)} filter: ${value === "" ? "Unfiled" : value}`)}
                          onClick={() => selectFilter(key as keyof Filters, undefined)}
                        >
                          <span className="filter-kind">{filterName(key)}</span>
                          <span className="filter-value">{value === "" ? t("未分类", "Unfiled") : value}</span>
                          <X size={14} aria-hidden="true" />
                        </CapsuleButton>
                      ))}
                    <CapsuleButton className="clear-filters" onClick={clearFilters}>{t("清除筛选", "Clear filters")}</CapsuleButton>
                  </div>
                )}
              </header>
              {page?.ignored?.length ? (
              <p className="search-ignored-note" role="status">{t(`已忽略无法识别的条件：${page.ignored.join("、")}`, `Ignored unrecognized filters: ${page.ignored.join(", ")}`)}</p>
              ) : null}
              {semanticSelection && summaryStatus !== "all" ? (
              <div className="semantic-status-note" role="status">
              <span>{t("关键词模式仍保留摘要状态筛选；当前语义结果未按它过滤。", "Keyword mode keeps a summary-status filter that semantic results do not apply.")}</span>
              <CapsuleButton type="button" className="text-button" onClick={() => { setSummaryStatus("all"); setOffset(0); }}>{t("清除状态筛选", "Clear status filter")}</CapsuleButton>
              </div>
              ) : null}


                            {rankingError && (
                <div className="search-ranking-recovery" role="status">
                  <p>{t("语义检索未完成，关键词结果仍可使用。", "Semantic search did not finish. Keyword matches remain available.")}</p>
                  <div className="search-ranking-actions">
                    <CapsuleButton type="button" className="secondary" onClick={() => setRequestRevision(value => value + 1)}>
                      {t("重试语义检索", "Retry semantic search")}
                    </CapsuleButton>
                    <CapsuleButton type="button" className="text-button" onClick={() => { setSearchMode("keyword"); setOffset(0); setDepth(undefined); }}>
                      {t("使用关键词检索", "Use keyword search")}
                    </CapsuleButton>
                    <details><summary>{t("查看原因", "View reason")}</summary><p>{rankingError}</p></details>
                  </div>
                </div>
              )}
              {error && (
                <div className="error search-error" role="alert">
                  <strong>
                    {t(
                      "搜索暂时不可用，请稍后重试。",
                      "Search is temporarily unavailable. Please retry.",
                    )}
                  </strong>
                  <p className="error-detail">{error}</p>
                  <CapsuleButton className="text-button" onClick={() => setRequestRevision((v) => v + 1)}>
                    {t("重试", "Retry")}
                  </CapsuleButton>
                </div>
              )}
              <div
                className="result-list"
                ref={list}
                aria-label={t("书签列表", "Bookmark results")}
                inert={retaining}
                aria-busy={loading || ranking || retaining}
              >
                {search.trim() && (
                  <SearchAnswer
                    key={resultContext}
                    terms={search}
                    bookmarkIds={items.filter(item => !item.privacy_skipped).slice(0, 8).map(item => item.bookmark_id)}
                    pending={pagingPending}
                    available={Boolean(setup?.demo || setup?.channels.chat.tested)}
                    onSelect={select}
                  />
                )}
                {error && !items.length ? null : (loading || ranking || !page) && !visibleItems.length ? (
                  <>
                    <span role="status" className="sr-only">
                      {t("正在检索…", "Searching…")}
                    </span>
                    <Skeleton rows />
                  </>
                ) : !visibleItems.length ? (
                  <div className="empty collection-empty">
                    <BookmarkIcon size={36} />
                    <h2>
                      {hasSearchContext
                        ? t("换一点线索试试", "Try another clue")
                        : t("收藏，从这里汇合", "Your collection starts here")}
                    </h2>
                    <p>
                      {hasSearchContext
                        ? t(
                            "试试标题、标签或保存过的原文。只记得网站的话，可以输入 domain:github.com。",
                            "Try a title, tag or saved passage. For a site, try domain:github.com.",
                          )
                        : t(
                            "导入书签或保存第一条链接。搜索和整理都可以直接使用，无需配置 AI。",
                            "Import bookmarks or save your first link. Search and organize without setting up AI.",
                          )}
                    </p>
                    {searching && summaryStatus !== "all" && !semanticSelection &&
                      <CapsuleButton className="primary" onClick={() => {
                        setSummaryStatus("all"); setOffset(0);
                      }}>{t("显示全部摘要状态", "Show all summary statuses")}</CapsuleButton>}
                    {searching && semantic && !semanticSelection &&
                      <CapsuleButton className="secondary" onClick={() => {
                        setSearchMode("semantic"); setOffset(0); setDepth(undefined);
                      }}>{t("试试语义检索", "Try semantic search")}</CapsuleButton>}
                    {hasSearchContext && (
                      <CapsuleButton
                        className="secondary"
                        onClick={() => {
                          setFilters({});
                          setSummaryStatus("all");
                          changeQuery("", true);
                          setOffset(0);
                        }}
                      >
                        {t("清除条件，查看全部", "Clear filters and show all")}
                      </CapsuleButton>
                    )}
                    {!hasSearchContext && adminAvailable && (
                      <CapsuleButton className="primary" onClick={() => openView("import")}>
                        <Import />
                        {t("导入书签", "Import bookmarks")}
                      </CapsuleButton>
                    )}
                  </div>
                ) : (
                  visibleItems.map((record, index) => <BookmarkCard key={record.bookmark_id} record={record} entranceOrder={index}
                    selected={selected === record.bookmark_id}
                    indexVisible={!drawer && !focusReading}
                    checked={allMatching ? !excludedIds.includes(record.bookmark_id) : selectedIds.includes(record.bookmark_id)}
                    disabled={scopePending || summaryGeneration.busy || taskBusy} display={display}
                    processingDisabled={processingBusy}
                    onEdit={adminAvailable && job.state !== "running" && !taskBusy ? () => setLibraryAction({ kind: "edit", record }) : undefined}
                    onCheck={() => {
                      if (allMatching) setExcludedIds(ids => ids.includes(record.bookmark_id) ? ids.filter(id => id !== record.bookmark_id) : [...ids, record.bookmark_id].slice(0, 10000));
                      else { setSelectedIds(ids => ids.includes(record.bookmark_id) ? ids.filter(id => id !== record.bookmark_id) : [...ids, record.bookmark_id].slice(0, 1000)); }
                    }}
                    onPreview={button => select(record.bookmark_id, button)}
                    onSummarize={adminAvailable ? () => handleLibraryAction({ kind: "process", mode: "summarize", ids: [record.bookmark_id] }) : undefined}
                  />)
                )}
              </div>
              <footer className="results-footer">
                <div className="collection-subtitle">
                  {page && items.length > 0 && <span className="result-range">
                    {`${page.offset + 1}–${page.offset + items.length}`}<span aria-hidden="true"> / </span>
                  </span>}
                  <span className="result-count" aria-live="polite">
                    {loading || !page ? "…" : page.total}{page?.depth_capped || rankingLimitReached ? "+" : ""}
                  </span>
                  <span className="collection-count-label">{t("条收藏", "saved pages")}</span>
                  {rankingLimitReached && !pagingPending && <span className="result-window-limit" role="status">
                    {t("已到本次排序末尾，可缩小检索条件查找更多。", "End of this ranking. Narrow the search to find more.")}
                  </span>}
                </div>
                <div>
                  {showCollectionControls && pageCount > 1 && !paginationPage?.depth_capped && <form className="page-jump"
                    onSubmit={event => {
                      event.preventDefault();
                      const target = Number(pageInput);
                      if (!pagingPending && Number.isInteger(target) && target >= 1 && target <= pageCount)
                        paginate((target - 1) * pageSize);
                    }}>
                    <input type="number" min={1} max={pageCount} required inputMode="numeric"
                      aria-label={t("跳转页码", "Page to jump to")} value={pageInput} disabled={pagingPending}
                      onChange={event => setPageInput(event.target.value)} />
                    <span aria-label={t(`共 ${pageCount} 页`, `${pageCount} pages`)}>/ {pageCount}</span>
                    <CapsuleButton type="submit" disabled={pagingPending}>{t("跳转", "Go")}</CapsuleButton>
                  </form>}
                  <CapsuleButton
                    className="icon-button"
                    disabled={!page?.offset || pagingPending}
                    aria-label={t("上一页", "Previous page")}
                    onClick={() => paginate(Math.max(0, (page?.offset || 0) - (page?.limit || 30)))}
                  >
                    <ArrowLeft />
                  </CapsuleButton>
                  <CapsuleButton
                    className="icon-button"
                    disabled={!canPageForward || pagingPending}
                    aria-label={t("下一页", "Next page")}
                    onClick={() => paginate((page?.offset || 0) + (page?.limit || 30))}
                  >
                    <ArrowRight />
                  </CapsuleButton>
                </div>
              </footer>
              {expandedItems.length > 0 && (
                <section className="search-expanded-group" aria-label={t("相关扩展结果", "Related expanded results")}>
                  <h2>{t("相关扩展（一跳链接邻居，单独分组展示）", "Related one-hop results (shown separately)")}</h2>
                  <ul>
                    {expandedItems.map(item => (
                      <li key={item.bookmark_id}>
                        <CapsuleButton type="button" className="text-button search-expanded-item"
                          onClick={event => select(item.bookmark_id, event.currentTarget)}>
                          <span>{item.ai_title || item.title}</span>
                          <small>{item.domain || item.folder}</small>
                        </CapsuleButton>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </section>
            {!drawer && selected !== null && (
              <aside ref={readerPane} className="preview-pane">
                {previewContent}
              </aside>
            )}
            {drawer && (
              <Dialog.Root
                open={selected !== null}
                onOpenChange={(open) => {
                  if (!open && !libraryAction) closePreview();
                }}
              >
                <Dialog.Portal forceMount>
                  <AnimatePresence initial={false}>
                    {selected !== null && (
                      <Dialog.Overlay forceMount asChild key="overlay">
                        <motion.div
                          className="drawer-overlay"
                          initial={{ opacity: 0 }}
                          animate={{ opacity: 1 }}
                          exit={{ opacity: 0 }}
                          transition={{ duration: reduceMotion ? 0 : 0.18 }}
                        />
                      </Dialog.Overlay>
                    )}
                    {selected !== null && (
                      <Dialog.Content
                        forceMount
                        asChild
                        key="reader"
                        aria-describedby={undefined}
                        onEscapeKeyDown={(e) => {
                          // Radix handles Escape in capture, before the reader's
                          // disclosure can close itself and restore its focus.
                          if (e.target instanceof Element && e.target.closest(".reader-options-menu[open]"))
                            e.preventDefault();
                        }}
                        onCloseAutoFocus={(e) => {
                          e.preventDefault();
                          restorePreviewFocus();
                        }}
                      >
                        <motion.div
                          className="preview-drawer"
                          initial={{ x: reduceMotion ? 0 : "100%" }}
                          animate={{ x: 0 }}
                          exit={{ x: reduceMotion ? 0 : "100%" }}
                          transition={{
                            duration: reduceMotion ? 0 : 0.22,
                            ease: [0.22, 1, 0.36, 1],
                          }}
                        >
                          <Dialog.Title className="sr-only">
                            {t("书签预览", "Bookmark preview")}
                          </Dialog.Title>
                          {previewContent}
                        </motion.div>
                      </Dialog.Content>
                    )}
                  </AnimatePresence>
                </Dialog.Portal>
              </Dialog.Root>
            )}
          </>
        ) : view === "chat" || view === "settings" || importVisible ? null : (
          <div className="page-scroll">
            {view === "tasks" ? (
              <>
                <header className="page-heading">
                  <div><h1>{t("任务与诊断", "Tasks and diagnostics")}</h1><p>{t("查看进度，继续处理未完成的收藏。", "Follow progress and resume unfinished work.")}</p></div>
                  <CapsuleButton className="text-button support-back" onClick={() => openView("library")}><ArrowLeft size={16}/>{t("返回收藏", "Back to collection")}</CapsuleButton>
                </header>
                <Tasks job={job} setup={setup} onTask={taskOperations.run} taskBusy={processingBusy} cancelBusy={taskCancelBusy} onBack={() => openView("library")} onProcess={(mode) => handleLibraryAction({ kind: "process", mode })} />
                <HealthTools disabled={job.state === "running" || taskBusy} onChanged={() => { void refresh(); }} onPreview={id => { openView("library"); select(id); }} />
              </>
            ) : (
              <SavingSessions language={language} revision={sessionsRevision} disabled={job.state === "running" || job.state === "pausing"}
                onBack={() => openView("library")} onRebuilt={refresh}
                onSession={id => {
                  setFilters({ session: id }); setSummaryStatus("all"); setSearchMode("keyword");
                  changeQuery("", true); openView("library");
                }} onPeriod={periodQuery => {
                  setFilters({}); setSummaryStatus("all"); setSearchMode("keyword");
                  changeQuery(periodQuery, true); openView("library");
                }}/>
            )}
          </div>
        )}
        {paired && (importVisible || importOpened) && <div className="page-scroll" hidden={!importVisible}>
          <SetupFlow active={importVisible} importOnly={view === "import"} setup={setup} job={job}
            refresh={refreshImportedCollection} onTask={taskOperations.run} taskBusy={processingBusy}
            cancelBusy={taskCancelBusy} onProcess={mode => handleLibraryAction({ kind: "process", mode })}
            onGuide={() => openView("setup")} onDone={() => {
              if (view === "setup") remember("fm-setup-skipped", "1");
              openView("library");
            }} />
        </div>}
        {paired && settingsOpened && <div className="page-scroll settings-page" hidden={view !== "settings"}>
          <SettingsWorkspace active={view === "settings"} section={settingsSection} onSection={section => openView("settings", section)}
            setup={setup} refresh={refreshSettingsState} onChanged={libraryChanged} onBack={() => openView("library")}
            onSummarize={() => handleLibraryAction({ kind: "process", mode: "summarize", scope: collectionScope, scopeLabel: t("当前收藏范围", "Current collection scope") })} />
        </div>}
        {paired && <ChatWorkspace active={view === "chat"} launch={chatLaunch} setup={setup} language={language}
          onPreview={id => { openView("library"); select(id); }}
          onSettings={() => openView("settings", "models")}
          onBack={() => openView("library")} />}
      </main>
      {summaryGeneration.error && <div className="summary-generation-feedback" role="alert">
        <span>{summaryGeneration.error}</span>
        {summaryGeneration.needsConnection && <CapsuleButton className="text-button" onClick={() => {
          openView("settings", "models"); summaryGeneration.clearError();
        }}>{t("打开 AI 连接", "Open AI settings")}</CapsuleButton>}
        <CapsuleButton className="icon-button" aria-label={t("关闭摘要提示", "Dismiss summary message")}
          onClick={summaryGeneration.clearError}><X size={16}/></CapsuleButton>
      </div>}
      {libraryNotice && <div className="library-toast" role="status"><Check size={16}/>{libraryNotice}</div>}
      {libraryAction && <LibraryDialog
        key={`${libraryAction.kind}-${libraryAction.kind === "edit" ? libraryAction.record.bookmark_id : libraryAction.kind === "recover" ? libraryAction.operation.requestId : ""}`}
        action={libraryAction}
        onClose={() => setLibraryAction(null)}
        onChanged={libraryChanged}
        onPending={updateLibraryOperation}
        onRestoreDraft={setLibraryAction}
        onPreview={id => setSelected(id)}
        onTask={taskOperations.run}
        facets={facets}
        setup={setup}
        running={job.state === "running" || libraryAction?.kind === "process" && processingBusy}
        pageIds={items.map((item) => item.bookmark_id)}
        selectedIds={selectedIds}
        filters={filters}
        searching={Boolean(search.trim())}
        currentScope={collectionScope}
        allMatching={allMatching}
        selectedCount={allMatching ? Math.max(0, (page?.total || 0) - excludedIds.length) : selectedIds.length}
        semantic={semanticSelection}
      />}
      <CommandPalette
        open={commandOpen}
        onOpenChange={setCommandOpen}
        theme={theme}
        language={language}
        sidebarCollapsed={sidebarCollapsed}
        layout={collectionLayout === "list" ? "list" : "grid"}
        onNavigate={(nextView, section) => {
          setFocusReading(false);
          openView(nextView, section);
        }}
        onToggleTheme={() => setTheme(theme === "light" ? "dark" : "light")}
        onToggleLanguage={() => setLanguage(language === "zh" ? "en" : "zh")}
        onToggleSidebar={toggleSidebar}
        onToggleLayout={() => {
          const next = collectionLayout === "grid" ? "list" : "grid";
          setCollectionLayout(next);
          remember("fm-collection-layout", next);
        }}
      />
    </div>
  );
}

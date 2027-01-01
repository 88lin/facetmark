import { useEffect, useRef, useState, type RefObject } from "react";
import { List, ArrowUp } from "lucide-react";
import { useText } from "../../locale";
import { CapsuleButton } from "../../ui/controls";
import { useReducedMotion } from "../../useReducedMotion";
import { SECTION_SELECTED, selectReaderSection, scrollToReaderSection } from "./reader-section";

export type ScrollProgressSection = { id: string; label: string };
export function ScrollProgress({
  containerRef,
  sections,
  contentKey,
  quoteSlot,
}: {
  containerRef: RefObject<HTMLDivElement | null>;
  sections: ScrollProgressSection[];
  contentKey: string;
  quoteSlot?: (element: HTMLSpanElement | null) => void;
}) {
  const t = useText();
  const reduceMotion = useReducedMotion();
  const [activeId, setActiveId] = useState(() => sections[0]?.id ?? "");
  const [ratio, setRatio] = useState(0);
  const pinned = useRef<string | null>(null);
  const sectionsRef = useRef(sections);
  sectionsRef.current = sections;
  const idsKey = sections.map((section) => section.id).join("|");
  const percent = Math.round(Math.min(1, Math.max(0, ratio)) * 100);
  const selectedId = sections.some((section) => section.id === activeId)
    ? activeId : sections[0]?.id ?? "";
  const sectionLabel = sections.find(({ id }) => id === selectedId)?.label ?? "";

  useEffect(() => {
    const scroller = containerRef.current;
    if (!scroller) return;
    pinned.current = null;
    setActiveId(sectionsRef.current[0]?.id ?? "");
    const headingFor = (id: string) => {
      const element = scroller.querySelector<HTMLElement>(`#${CSS.escape(id)}`);
      return element && (id === "reader-start" || element.closest(".body-text")) ? element : null;
    };
    const update = () => {
      const extent = scroller.scrollHeight - scroller.clientHeight;
      const atBottom = extent > 0 && scroller.scrollTop >= extent - 1;
      setRatio(extent > 0 ? (atBottom ? 1 : Math.min(1, Math.max(0, scroller.scrollTop / extent))) : 1);
      const current = sectionsRef.current;
      if (pinned.current && current.some((section) => section.id === pinned.current)) {
        setActiveId(pinned.current);
        return;
      }
      pinned.current = null;
      const anchor = scroller.getBoundingClientRect().top + 100;
      const passed = [...current].reverse().find(({ id }) => {
        const top = headingFor(id)?.getBoundingClientRect().top;
        return top !== undefined && top <= anchor;
      });
      setActiveId(atBottom ? current.at(-1)?.id ?? "" : passed?.id ?? current[0]?.id ?? "");
    };
    const release = () => { pinned.current = null; };
    const onSectionSelected = (event: Event) => {
      const id = (event as CustomEvent<string>).detail;
      if (sectionsRef.current.some((section) => section.id === id)) {
        pinned.current = id;
        setActiveId(id);
      }
    };
    const measure = () => {
      const heading = pinned.current ? headingFor(pinned.current) : null;
      if (heading) scrollToReaderSection(scroller, heading, "instant");
      update();
    };
    update();
    scroller.addEventListener("scroll", update, { passive: true });
    scroller.addEventListener(SECTION_SELECTED, onSectionSelected);
    scroller.addEventListener("wheel", release, { passive: true });
    scroller.addEventListener("touchstart", release, { passive: true });
    document.addEventListener("keydown", release);
    document.addEventListener("pointerdown", release);
    const observer = new ResizeObserver(measure);
    observer.observe(scroller);
    if (scroller.firstElementChild) observer.observe(scroller.firstElementChild);
    return () => {
      scroller.removeEventListener("scroll", update);
      scroller.removeEventListener(SECTION_SELECTED, onSectionSelected);
      scroller.removeEventListener("wheel", release);
      scroller.removeEventListener("touchstart", release);
      document.removeEventListener("keydown", release);
      document.removeEventListener("pointerdown", release);
      observer.disconnect();
    };
  }, [containerRef, contentKey, idsKey]);

  return (
    <footer className="reading-position">
      <div className="reading-position-surface">
        <div className="reading-progress-track" aria-hidden="true">
          <div style={{ transform: `scaleX(${Math.min(1, Math.max(0, ratio))})` }} />
        </div>
        {sections.length > 1 ? (
          <label className="section-picker">
            <List size={16} aria-hidden="true" />
            <span className="section-picker-copy" aria-hidden="true">
              <span>{sectionLabel}</span>
            </span>
            <select
              aria-label={t("跳转到章节", "Jump to section")}
              value={selectedId}
              onChange={(event) => {
                const scroller = containerRef.current;
                const id = event.target.value;
                const section = sections.find((item) => item.id === id);
                const heading = scroller && section ? scroller.querySelector<HTMLElement>(`#${CSS.escape(id)}`) : null;
                if (!scroller || !heading || !section || (id !== "reader-start" && !heading.closest(".body-text"))) return;
                selectReaderSection(scroller, id);
                scrollToReaderSection(scroller, heading, reduceMotion ? "instant" : "smooth");
              }}
            >
              {sections.map((section) => (
                <option key={section.id} value={section.id}>
                  {section.label}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <span className="reading-position-label">
            {t("阅读位置", "Reading position")}
          </span>
        )}
        <span className="reader-quote-slot" ref={quoteSlot} />
        <span className="reading-percent" aria-label={t("滚动位置", "Scroll position")}>
          {`${percent}%`}
        </span>
        <CapsuleButton
          type="button" className="icon-button reading-top"
          title={t("回到顶部", "Back to top")}
          aria-label={t("回到顶部", "Back to top")}
          onClick={() => {
            const scroller = containerRef.current;
            if (!scroller) return;
            selectReaderSection(scroller, sections[0]?.id ?? "");
            scroller.scrollTo({ top: 0, behavior: reduceMotion ? "instant" : "smooth" });
          }}
        >
          <ArrowUp size={14} />
        </CapsuleButton>
      </div>
    </footer>
  );
}

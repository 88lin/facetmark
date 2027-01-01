import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from "react";
import { useText } from "../../locale";
import { useReducedMotion } from "../../useReducedMotion";
import { SECTION_SELECTED, selectReaderSection, scrollToReaderSection } from "./reader-section";
import "./reader-outline.css";

export type ReaderOutlineSection = { id: string; label: string };

export function ReaderOutline({
  containerRef,
  sections,
  contentKey,
}: {
  containerRef: RefObject<HTMLDivElement | null>;
  sections: ReaderOutlineSection[];
  contentKey: string;
}) {
  const t = useText();
  const reduceMotion = useReducedMotion();
  const trackRef = useRef<HTMLDivElement>(null);
  const planeRef = useRef<HTMLDivElement>(null);
  const links = useRef(new Map<string, HTMLButtonElement>());
  const pinned = useRef<string | null>(null);
  const sectionsRef = useRef(sections);
  sectionsRef.current = sections;
  const [activeId, setActiveId] = useState(() => sections[0]?.id ?? "");
  const [planeY, setPlaneY] = useState(0);
  const idsKey = sections.map((section) => section.id).join("|");

  useEffect(() => {
    const scroller = containerRef.current;
    if (!scroller) return;
    pinned.current = null;
    setActiveId(sectionsRef.current[0]?.id ?? "");
    const update = () => {
      const current = sectionsRef.current;
      if (!current.length) return;
      if (pinned.current && current.some((section) => section.id === pinned.current)) {
        setActiveId(pinned.current);
        return;
      }
      pinned.current = null;
      const extent = scroller.scrollHeight - scroller.clientHeight;
      const anchor = scroller.getBoundingClientRect().top + 100;
      const passed = [...current].reverse().find(({ id }) => {
        const top = scroller.querySelector<HTMLElement>(`#${CSS.escape(id)}`)?.getBoundingClientRect().top;
        return top !== undefined && top <= anchor;
      });
      const atBottom = extent > 0 && scroller.scrollTop >= extent - 1;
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
    update();
    scroller.addEventListener("scroll", update, { passive: true });
    scroller.addEventListener(SECTION_SELECTED, onSectionSelected);
    scroller.addEventListener("wheel", release, { passive: true });
    scroller.addEventListener("touchstart", release, { passive: true });
    document.addEventListener("keydown", release);
    document.addEventListener("pointerdown", release);
    return () => {
      scroller.removeEventListener("scroll", update);
      scroller.removeEventListener(SECTION_SELECTED, onSectionSelected);
      scroller.removeEventListener("wheel", release);
      scroller.removeEventListener("touchstart", release);
      document.removeEventListener("keydown", release);
      document.removeEventListener("pointerdown", release);
    };
  }, [containerRef, contentKey, idsKey]);

  useLayoutEffect(() => {
    const place = () => {
      const track = trackRef.current;
      const plane = planeRef.current;
      const button = links.current.get(activeId);
      if (!track || !plane || !button) return;
      const trackBox = track.getBoundingClientRect();
      const buttonBox = button.getBoundingClientRect();
      const nav = track.parentElement;
      if (nav && nav.scrollHeight > nav.clientHeight) {
        const box = nav.getBoundingClientRect();
        const delta = buttonBox.top < box.top ? buttonBox.top - box.top - 6
          : buttonBox.bottom > box.bottom ? buttonBox.bottom - box.bottom + 6 : 0;
        if (delta) nav.scrollTop += delta;
      }
      const next = buttonBox.top - trackBox.top + buttonBox.height / 2 - plane.offsetHeight / 2;
      setPlaneY((previous) => (Math.abs(previous - next) < 0.05 ? previous : next));
    };
    place();
    const observer = new ResizeObserver(place);
    if (trackRef.current) observer.observe(trackRef.current);
    const button = links.current.get(activeId);
    if (button) observer.observe(button);
    window.addEventListener("resize", place);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", place);
    };
  }, [activeId, contentKey, idsKey]);

  return (
    <nav className="reader-outline" aria-label={t("文章目录", "Table of contents")}>
      <p className="reader-outline-title">{t("文章目录", "Table of contents")}</p>
      <div className="reader-outline-track" ref={trackRef}>
        <ul className="reader-outline-list" role="list">
          {sections.map((section) => (
            <li className="reader-outline-item" key={section.id}>
              <button
                ref={(element) => {
                  if (element) links.current.set(section.id, element);
                  else links.current.delete(section.id);
                }}
                type="button"
                className="reader-outline-link"
                aria-controls={section.id}
                aria-current={activeId === section.id ? "location" : undefined}
                onClick={() => {
                  const scroller = containerRef.current;
                  const heading = scroller?.querySelector<HTMLElement>(`#${CSS.escape(section.id)}`);
                  if (!scroller || !heading) return;
                  selectReaderSection(scroller, section.id);
                  setActiveId(section.id);
                  scrollToReaderSection(scroller, heading, reduceMotion ? "instant" : "smooth");
                }}
              >
                {section.label}
              </button>
            </li>
          ))}
        </ul>
        <div
          className="reader-outline-plane" aria-hidden="true" ref={planeRef}
          style={{ transform: `translate3d(0, ${planeY}px, 0)` }}
        >
          <span />
        </div>
      </div>
    </nav>
  );
}

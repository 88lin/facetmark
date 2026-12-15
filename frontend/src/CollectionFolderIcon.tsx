import { motion } from "motion/react";
import { useId } from "react";
import { useReducedMotion } from "./useReducedMotion";
import "./collection-folder-icon.css";

/** 3-layer Porcelain & Obsidian folder icon with luminous top bevel and paper slip. */
export function CollectionFolderIcon({
  active = false,
  expanded = false,
  size = 22,
}: {
  active?: boolean;
  expanded?: boolean;
  size?: number;
}) {
  const reduced = useReducedMotion();
  const id = useId().replace(/:/g, "");
  const open = active || expanded;
  const front = open
    ? "M5.4 10.2L20.8 10.2Q22 10.2 21.7 11.4L19.9 18.8Q19.6 20 18.4 20L4.2 20Q3 20 3.3 18.8L4.4 11.4Q4.6 10.2 5.4 10.2Z"
    : "M3.8 9.8L20.2 9.8Q21.4 9.8 21.4 11L21.4 18.8Q21.4 20 20.2 20L3.8 20Q2.6 20 2.6 18.8L2.6 11Q2.6 9.8 3.8 9.8Z";

  return (
    <svg
      className="collection-folder-icon"
      data-open={open}
      data-selected={active}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      focusable="false"
    >
      <defs>
        <linearGradient id={`${id}-back`} x1="3" y1="4" x2="20" y2="20" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="var(--folder-back-light)" />
          <stop offset="100%" stopColor="var(--folder-back-deep)" />
        </linearGradient>
        <linearGradient id={`${id}-front`} x1="12" y1="9.5" x2="12" y2="20.5" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="var(--folder-front-light)" />
          <stop offset="100%" stopColor="var(--folder-front-deep)" />
        </linearGradient>
      </defs>
      <path
        className="collection-folder-back"
        fill={`url(#${id}-back)`}
        d="M2.8 18.2V6.2A2.2 2.2 0 0 1 5 4h3.9a2 2 0 0 1 1.4.6l1.1 1.1a2 2 0 0 0 1.4.6H19a2.2 2.2 0 0 1 2.2 2.2v9.7H2.8Z"
      />
      {reduced ? (
        <>
          <rect
            className="collection-folder-paper"
            x="5.6"
            y={open ? 5.8 : 7.6}
            width="12.8"
            height="7.5"
            rx="1.6"
          />
          <path
            className="collection-folder-front"
            fill={`url(#${id}-front)`}
            d={front}
          />
        </>
      ) : (
        <>
          <motion.rect
            className="collection-folder-paper"
            x="5.6"
            y="7.6"
            width="12.8"
            height="7.5"
            rx="1.6"
            initial={false}
            animate={{ y: open ? -1.8 : 0 }}
            transition={{ duration: 0.26, ease: [0.2, 0.7, 0.3, 1] }}
          />
          <motion.path
            className="collection-folder-front"
            fill={`url(#${id}-front)`}
            initial={false}
            animate={{ d: front }}
            transition={{ duration: 0.26, ease: [0.2, 0.7, 0.3, 1] }}
          />
        </>
      )}
      <path
        className="collection-folder-bevel"
        d={open ? "M6.2 11.1H20.4" : "M4.4 10.7H19.6"}
        strokeLinecap="round"
      />
    </svg>
  );
}

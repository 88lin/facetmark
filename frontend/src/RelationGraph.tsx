import { useState } from "react";
import type { Bookmark } from "./api";
import { useText } from "./locale";
import "./relation-graph.css";

type RelatedNode = Bookmark & { kind?: string };

const EDGE_TONES: Record<string, { zh: string; en: string; tone: string }> = {
  session: { zh: "同次保存", en: "Session", tone: "blue" },
  semantic: { zh: "语义关联", en: "Semantic", tone: "lav" },
  supersession: { zh: "新旧版本", en: "Supersession", tone: "rose" },
  same_domain: { zh: "同域名", en: "Domain", tone: "aqua" },
  anchor_sibling: { zh: "同页线索", en: "Sibling", tone: "blue" },
};

export function RelationGraph({
  centerTitle,
  related,
  onSelect,
}: {
  centerTitle: string;
  related: RelatedNode[];
  onSelect: (id: number) => void;
}) {
  const t = useText();
  const [hoveredId, setHoveredId] = useState<number | null>(null);
  const nodes = related.slice(0, 8);
  if (!nodes.length) return null;

  const cx = 220;
  const cy = 112;
  const rx = 152;
  const ry = 76;

  return (
    <div className="relation-graph-card" aria-label={t("书签关系星图", "Bookmark relation graph")}>
      <div className="relation-graph-head">
        <strong>{t("记忆关系星图", "Memory relation graph")}</strong>
        <span>{t(`已连接 ${nodes.length} 条相关书签`, `${nodes.length} linked bookmarks`)}</span>
      </div>
      <svg className="relation-graph-svg" viewBox="0 0 440 224" role="img" aria-label={t("点击节点跳转关联书签", "Click a node to open a related bookmark")}>
        {nodes.map((node, index) => {
          const angle = (Math.PI * 2 * index) / nodes.length - Math.PI / 2;
          const x = cx + Math.cos(angle) * rx;
          const y = cy + Math.sin(angle) * ry;
          const active = hoveredId === node.bookmark_id;
          const meta = EDGE_TONES[node.kind || ""] || EDGE_TONES.session;
          return (
            <line
              key={`edge-${node.bookmark_id}`}
              x1={cx}
              y1={cy}
              x2={x}
              y2={y}
              className={`rg-edge rg-tone-${meta.tone} ${active ? "is-active" : ""}`}
            />
          );
        })}

        <g className="rg-center">
          <circle cx={cx} cy={cy} r="28" className="rg-center-halo" />
          <circle cx={cx} cy={cy} r="18" className="rg-center-dot" />
          <text x={cx} y={cy + 4} textAnchor="middle" className="rg-center-label">
            {(centerTitle || "F").slice(0, 2)}
          </text>
        </g>

        {nodes.map((node, index) => {
          const angle = (Math.PI * 2 * index) / nodes.length - Math.PI / 2;
          const x = cx + Math.cos(angle) * rx;
          const y = cy + Math.sin(angle) * ry;
          const active = hoveredId === node.bookmark_id;
          const meta = EDGE_TONES[node.kind || ""] || EDGE_TONES.session;
          const label = (node.ai_title || node.title || node.domain || "").slice(0, 10);
          return (
            <g
              key={node.bookmark_id}
              className={`rg-node rg-tone-${meta.tone} ${active ? "is-active" : ""}`}
              onMouseEnter={() => setHoveredId(node.bookmark_id)}
              onMouseLeave={() => setHoveredId(null)}
              onClick={() => onSelect(node.bookmark_id)}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onSelect(node.bookmark_id);
                }
              }}
            >
              <title>{`${node.ai_title || node.title || node.url} (${t(meta.zh, meta.en)})`}</title>
              <circle cx={x} cy={y} r={active ? 11 : 8} className="rg-node-dot" />
              <text
                x={x}
                y={y + (y < cy ? -14 : 21)}
                textAnchor="middle"
                className="rg-node-label"
              >
                {label}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

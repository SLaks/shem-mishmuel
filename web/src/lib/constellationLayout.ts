/**
 * Pure, zero-DOM radial sector constellation layout for `/topics/node`.
 *
 * Groups related concept nodes into typed angular sectors on two concentric rings
 * (inner = strongest direct links, outer = secondary links) so there are zero
 * random hairballs and zero overlapping pills.
 */

import type { GraphNodeRelatedNodeLink } from "./graphNodeDetail.ts";
import type { GraphNodeKind } from "./graphQuery.ts";

export interface ConstellationNodePos {
  readonly node: GraphNodeRelatedNodeLink;
  /** Center X in 0..1000 coordinate space. */
  readonly x: number;
  /** Center Y in 0..560 coordinate space. */
  readonly y: number;
  /** Percent X (0..100) for CSS absolute positioning. */
  readonly leftPct: number;
  /** Percent Y (0..100) for CSS absolute positioning. */
  readonly topPct: number;
  /** Ring index: 1 (inner strong) or 2 (outer secondary). */
  readonly ring: 1 | 2;
  /** Cubic Bezier SVG path from center hub to this node. */
  readonly spokeD: string;
  /** Subtle stroke thickness derived from `sharedCount`. */
  readonly spokeWidth: number;
  /** Angle in radians around the hub. */
  readonly angleRad: number;
}

export interface ConstellationSectorArc {
  readonly kind: GraphNodeKind;
  /** Label anchor X in 0..1000 space. */
  readonly labelX: number;
  /** Label anchor Y in 0..560 space. */
  readonly labelY: number;
  /** Percent X for CSS label pill. */
  readonly leftPct: number;
  /** Percent Y for CSS label pill. */
  readonly topPct: number;
  readonly count: number;
  /** Subtle background wedge arc path in SVG space. */
  readonly arcD: string;
}

export interface ConstellationPeerArc {
  readonly key: string;
  readonly fromNodeId: string;
  readonly toNodeId: string;
  readonly viaLabelHe: string;
  readonly d: string;
}

export interface ConstellationLayoutResult {
  readonly width: number;
  readonly height: number;
  readonly centerX: number;
  readonly centerY: number;
  readonly nodes: readonly ConstellationNodePos[];
  readonly sectors: readonly ConstellationSectorArc[];
  /** Secondary dashed peer links connecting visible nodes sharing a `viaLabelHe`, shown only on hover/focus. */
  readonly peerArcs: readonly ConstellationPeerArc[];
  readonly overflowNodes: readonly GraphNodeRelatedNodeLink[];
}

export const CONSTELLATION_W = 1000;
export const CONSTELLATION_H = 540;
export const CONSTELLATION_CX = 500;
export const CONSTELLATION_CY = 270;

const KIND_ORDER: readonly GraphNodeKind[] = [
  "Topic",
  "Kushya",
  "Mashal",
  "HalachaBridge",
  "Motif",
  "InterpretiveAngle",
];

function polarPt(cx: number, cy: number, rx: number, ry: number, angle: number): readonly [number, number] {
  return [
    Math.round((cx + Math.cos(angle) * rx) * 10) / 10,
    Math.round((cy + Math.sin(angle) * ry) * 10) / 10,
  ];
}

function buildSpokePath(cx: number, cy: number, tx: number, ty: number): string {
  const dx = tx - cx;
  const dy = ty - cy;
  const rawLen = Math.hypot(dx, dy);
  const len = rawLen > 0 ? rawLen : 1;
  // Gentle perpendicular bend creates organic scholarly rays without crossing
  const nx = -dy / len;
  const ny = dx / len;
  const bend = Math.min(26, len * 0.08);
  const c1x = cx + dx * 0.35 + nx * bend;
  const c1y = cy + dy * 0.35 + ny * bend;
  const c2x = cx + dx * 0.7 - nx * bend * 0.4;
  const c2y = cy + dy * 0.7 - ny * bend * 0.4;
  return `M ${cx.toFixed(1)} ${cy.toFixed(1)} C ${c1x.toFixed(1)} ${c1y.toFixed(1)}, ${c2x.toFixed(1)} ${c2y.toFixed(1)}, ${tx.toFixed(1)} ${ty.toFixed(1)}`;
}

function buildArcPath(
  cx: number,
  cy: number,
  rx: number,
  ry: number,
  startAngle: number,
  endAngle: number,
): string {
  const [sx, sy] = polarPt(cx, cy, rx, ry, startAngle);
  const [ex, ey] = polarPt(cx, cy, rx, ry, endAngle);
  const largeArc = endAngle - startAngle > Math.PI ? 1 : 0;
  return `M ${sx.toFixed(1)} ${sy.toFixed(1)} A ${rx.toFixed(1)} ${ry.toFixed(1)} 0 ${String(largeArc)} 1 ${ex.toFixed(1)} ${ey.toFixed(1)}`;
}

/**
 * Compute a balanced, non-overlapping radial sector layout for related concept nodes.
 */
export function computeConstellationLayout(
  relatedNodes: readonly GraphNodeRelatedNodeLink[],
  maxNodes = 12,
): ConstellationLayoutResult {
  const visible = relatedNodes.slice(0, maxNodes);
  const overflowNodes = relatedNodes.slice(maxNodes);

  if (visible.length === 0) {
    return {
      width: CONSTELLATION_W,
      height: CONSTELLATION_H,
      centerX: CONSTELLATION_CX,
      centerY: CONSTELLATION_CY,
      nodes: [],
      sectors: [],
      peerArcs: [],
      overflowNodes,
    };
  }

  // Group visible nodes by GraphNodeKind in canonical order
  const byKind = new Map<GraphNodeKind, GraphNodeRelatedNodeLink[]>();
  for (const node of visible) {
    const list = byKind.get(node.kind) ?? [];
    list.push(node);
    byKind.set(node.kind, list);
  }
  const presentKinds: GraphNodeKind[] = [];
  for (const k of KIND_ORDER) {
    if ((byKind.get(k)?.length ?? 0) > 0) presentKinds.push(k);
  }
  for (const k of byKind.keys()) {
    if (!presentKinds.includes(k)) presentKinds.push(k);
  }

  // Give every sector proportional angular width with breathing gaps between kinds
  const sectorGap = presentKinds.length > 1 ? 0.22 : 0;
  const totalAvailable = Math.PI * 2 - sectorGap * presentKinds.length;
  // Start slightly above horizontal right so single/dual groups look horizontally balanced
  let cursor = -Math.PI * 0.78;

  const nodes: ConstellationNodePos[] = [];
  const sectors: ConstellationSectorArc[] = [];

  for (const kind of presentKinds) {
    const group = byKind.get(kind) ?? [];
    const weight = Math.max(1, group.length);
    const span = (weight / visible.length) * totalAvailable;
    const startAngle = cursor;
    const endAngle = cursor + span;
    const midAngle = (startAngle + endAngle) / 2;
    cursor = endAngle + sectorGap;

    const [lx, ly] = polarPt(CONSTELLATION_CX, CONSTELLATION_CY, 456, 240, midAngle);
    sectors.push({
      kind,
      labelX: lx,
      labelY: ly,
      leftPct: Number(((lx / CONSTELLATION_W) * 100).toFixed(2)),
      topPct: Number(((ly / CONSTELLATION_H) * 100).toFixed(2)),
      count: group.length,
      arcD: buildArcPath(
        CONSTELLATION_CX,
        CONSTELLATION_CY,
        420,
        215,
        startAngle + 0.04,
        endAngle - 0.04,
      ),
    });

    // Distribute nodes cleanly across the sector, alternating inner/outer rings when dense
    const pad = group.length === 1 ? span / 2 : Math.min(0.16, span * 0.14);
    const usableStart = startAngle + pad;
    const usableEnd = endAngle - pad;
    const useTwoRings = visible.length > 6 || group.length >= 3;

    group.forEach((node, idx) => {
      const frac = group.length === 1 ? 0.5 : idx / (group.length - 1);
      const angle =
        group.length === 1 ? midAngle : usableStart + (usableEnd - usableStart) * frac;

      const isInner =
        !useTwoRings ||
        (idx % 2 === 0 && node.sharedCount >= 2) ||
        (idx % 2 === 0 && visible.length <= 8) ||
        (group.length === 1 && node.score >= 2);
      const ring: 1 | 2 = isInner ? 1 : 2;
      const rx = ring === 1 ? 255 : 378;
      const ry = ring === 1 ? 132 : 196;

      // Subtle nudge near top/bottom poles so wide pill labels stay inside canvas
      const [x, y] = polarPt(CONSTELLATION_CX, CONSTELLATION_CY, rx, ry, angle);
      const clampedX = Math.max(96, Math.min(CONSTELLATION_W - 96, x));
      const clampedY = Math.max(54, Math.min(CONSTELLATION_H - 54, y));

      nodes.push({
        node,
        x: clampedX,
        y: clampedY,
        leftPct: Number(((clampedX / CONSTELLATION_W) * 100).toFixed(2)),
        topPct: Number(((clampedY / CONSTELLATION_H) * 100).toFixed(2)),
        ring,
        spokeD: buildSpokePath(CONSTELLATION_CX, CONSTELLATION_CY, clampedX, clampedY),
        spokeWidth: Number(Math.min(3.2, 1.2 + Math.log2(Math.max(1, node.sharedCount)) * 0.7).toFixed(2)),
        angleRad: angle,
      });
    });
  }

  // Precompute hover-only secondary arcs between visible nodes sharing the same `viaLabelHe` discourse
  const peerArcs: ConstellationPeerArc[] = [];
  const byVia = new Map<string, ConstellationNodePos[]>();
  for (const np of nodes) {
    const via = (np.node.viaLabelHe ?? "").trim();
    if (via === "") continue;
    const list = byVia.get(via) ?? [];
    list.push(np);
    byVia.set(via, list);
  }
  for (const [viaLabelHe, peers] of byVia.entries()) {
    if (peers.length < 2) continue;
    // Cap peer arcs per discourse to avoid clutter even on hover
    const capped = peers.slice(0, 4);
    for (let i = 0; i < capped.length; i += 1) {
      const a = capped[i];
      const b = capped[i + 1];
      if (a === undefined || b === undefined) continue;
      const mx = (a.x + b.x) / 2;
      const my = (a.y + b.y) / 2;
      // Pull curve slightly toward hub center so arcs stay tidy inside the orbit
      const cx = mx + (CONSTELLATION_CX - mx) * 0.32;
      const cy = my + (CONSTELLATION_CY - my) * 0.32;
      peerArcs.push({
        key: `${a.node.nodeId}::${b.node.nodeId}`,
        fromNodeId: a.node.nodeId,
        toNodeId: b.node.nodeId,
        viaLabelHe,
        d: `M ${a.x.toFixed(1)} ${a.y.toFixed(1)} Q ${cx.toFixed(1)} ${cy.toFixed(1)}, ${b.x.toFixed(1)} ${b.y.toFixed(1)}`,
      });
    }
  }

  return {
    width: CONSTELLATION_W,
    height: CONSTELLATION_H,
    centerX: CONSTELLATION_CX,
    centerY: CONSTELLATION_CY,
    nodes,
    sectors,
    peerArcs,
    overflowNodes,
  };
}

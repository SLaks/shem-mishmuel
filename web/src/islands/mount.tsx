/**
 * Shared React 19 island mounting helper for incremental strangler-fig migration.
 */

import { StrictMode, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";

const mountedRoots = new WeakMap<Element, Root>();

export function mountIsland(container: Element | null, element: ReactNode): Root | null {
  if (!container) return null;
  let root = mountedRoots.get(container);
  if (!root) {
    root = createRoot(container);
    mountedRoots.set(container, root);
  }
  root.render(<StrictMode>{element}</StrictMode>);
  return root;
}

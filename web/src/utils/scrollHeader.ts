export interface ScrollHeaderInput {
  readonly scrollY: number;
  readonly lastScrollY: number;
  readonly currentlyHidden: boolean;
  readonly suppressHide: boolean;
  readonly topThreshold?: number;
  readonly hideDelta?: number;
  readonly showDelta?: number;
}

export interface ScrollHeaderOutput {
  readonly hidden: boolean;
  readonly nextLastScrollY: number;
}

/**
 * Pure hysteresis state machine for auto-hiding the sticky top bar when scrolling
 * down and revealing it as soon as the user starts scrolling back up.
 */
export function computeNextScrollHeaderHidden({
  scrollY,
  lastScrollY,
  currentlyHidden,
  suppressHide,
  topThreshold = 80,
  hideDelta = 8,
  showDelta = 6,
}: ScrollHeaderInput): ScrollHeaderOutput {
  const safeY = Math.max(0, Number.isFinite(scrollY) ? scrollY : 0);
  const safeLast = Math.max(0, Number.isFinite(lastScrollY) ? lastScrollY : 0);

  if (suppressHide || safeY <= topThreshold) {
    return { hidden: false, nextLastScrollY: safeY };
  }

  const delta = safeY - safeLast;
  if (delta >= hideDelta) {
    return { hidden: true, nextLastScrollY: safeY };
  }
  if (delta <= -showDelta) {
    return { hidden: false, nextLastScrollY: safeY };
  }

  // Keep previous anchor until hysteresis threshold is crossed so slow trackpad
  // micro-scrolls still accumulate into a clear up or down gesture.
  return { hidden: currentlyHidden, nextLastScrollY: safeLast };
}

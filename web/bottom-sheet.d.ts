/**
 * Type declarations for `bottom-sheet.js` (TinyGesture swipe-down-to-dismiss).
 * DOM shapes are structural because the tsconfig omits the DOM lib.
 */

export interface SheetStyle {
  transition: string;
  transform: string;
  opacity: string;
}

export interface SheetElement {
  readonly style: SheetStyle;
  readonly classList: { contains(token: string): boolean };
  readonly offsetHeight?: number;
}

export interface ScrollElement {
  readonly scrollTop: number;
}

export interface BackdropElement {
  readonly style: SheetStyle;
}

export interface GestureEventTarget {
  closest?(selector: string): unknown;
}

export interface GestureLike {
  touchMoveX: number | null;
  touchMoveY: number | null;
  velocityY: number | null;
  on(type: "panstart", listener: (event: { target?: GestureEventTarget | null }) => void): unknown;
  on(type: "panmove" | "panend", listener: () => void): unknown;
  destroy(): void;
}

export type GestureConstructor = new (
  el: SheetElement,
  options: { mouseSupport: boolean; pressThreshold: number },
) => GestureLike;

export interface BottomSheetOptions {
  readonly scrollEl?: ScrollElement | null;
  readonly backdropEl?: BackdropElement | null;
  readonly handleSelector?: string | null;
  readonly onDismiss?: () => void;
  readonly isEnabled?: () => boolean;
  /** Defaults to TinyGesture; injectable for unit tests. */
  readonly GestureClass?: GestureConstructor;
}

export interface BottomSheetHandle {
  /** Cancels pending dismiss / snap-back timers, resets styles, and tears down the gesture. Idempotent. */
  destroy(): void;
  reset(): void;
}

export function attachBottomSheetSwipe(
  sheetEl: SheetElement | null | undefined,
  options?: BottomSheetOptions,
): BottomSheetHandle | null;

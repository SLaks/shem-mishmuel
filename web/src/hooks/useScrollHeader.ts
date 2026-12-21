import { useCallback, useEffect, useRef, useState } from "react";
import { computeNextScrollHeaderHidden } from "../utils/scrollHeader.ts";

export {
  computeNextScrollHeaderHidden,
  type ScrollHeaderInput,
  type ScrollHeaderOutput,
} from "../utils/scrollHeader.ts";

export function useScrollHeader(
  suppressHide: boolean,
  resetKey: string,
): {
  readonly isHidden: boolean;
  readonly reveal: () => void;
} {
  const [isHidden, setIsHidden] = useState(false);
  const [prevResetKey, setPrevResetKey] = useState(resetKey);
  const [prevSuppress, setPrevSuppress] = useState(suppressHide);
  const hiddenRef = useRef(false);
  const lastScrollYRef = useRef(0);

  if (prevResetKey !== resetKey) {
    setPrevResetKey(resetKey);
    if (isHidden) setIsHidden(false);
  }
  if (prevSuppress !== suppressHide) {
    setPrevSuppress(suppressHide);
    if (suppressHide && isHidden) setIsHidden(false);
  }

  const reveal = useCallback((): void => {
    hiddenRef.current = false;
    lastScrollYRef.current = typeof window !== "undefined" ? Math.max(0, window.scrollY) : 0;
    setIsHidden(false);
  }, []);

  useEffect(() => {
    hiddenRef.current = false;
    lastScrollYRef.current = Math.max(0, window.scrollY);
  }, [resetKey]);

  useEffect(() => {
    if (suppressHide) {
      hiddenRef.current = false;
      lastScrollYRef.current = Math.max(0, window.scrollY);
    }
  }, [suppressHide]);

  useEffect(() => {
    let rafId: number | null = null;
    const onScroll = (): void => {
      if (rafId !== null) return;
      rafId = requestAnimationFrame(() => {
        rafId = null;
        const result = computeNextScrollHeaderHidden({
          scrollY: window.scrollY,
          lastScrollY: lastScrollYRef.current,
          currentlyHidden: hiddenRef.current,
          suppressHide,
        });
        lastScrollYRef.current = result.nextLastScrollY;
        if (result.hidden !== hiddenRef.current) {
          hiddenRef.current = result.hidden;
          setIsHidden(result.hidden);
        }
      });
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      if (rafId !== null) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
    };
  }, [suppressHide]);

  return { isHidden: !suppressHide && isHidden, reveal };
}

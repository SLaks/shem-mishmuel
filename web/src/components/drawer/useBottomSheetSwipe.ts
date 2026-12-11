import { useEffect, type RefObject } from "react";
import { attachBottomSheetSwipe } from "../../../bottom-sheet.js";

export interface UseBottomSheetSwipeOptions {
  readonly sheetRef: RefObject<HTMLElement | null>;
  readonly scrollRef: RefObject<HTMLElement | null>;
  readonly backdropRef: RefObject<HTMLElement | null>;
  readonly handleSelector: string;
  readonly onDismiss: () => void;
}

export function useBottomSheetSwipe({
  sheetRef,
  scrollRef,
  backdropRef,
  handleSelector,
  onDismiss,
}: UseBottomSheetSwipeOptions): void {
  useEffect(() => {
    const controller = attachBottomSheetSwipe(sheetRef.current, {
      scrollEl: scrollRef.current,
      backdropEl: backdropRef.current,
      handleSelector,
      onDismiss,
    });
    return () => {
      controller?.destroy();
    };
  }, [sheetRef, scrollRef, backdropRef, handleSelector, onDismiss]);
}

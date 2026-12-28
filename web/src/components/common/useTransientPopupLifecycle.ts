/**
 * Shared accessibility lifecycle for transient floating/modal popups
 * (`EntitySnippetPopup`, `AuthorWorkPopup`, `DynastyMasterPopup`):
 *   - Registers a LIFO Escape pop handler in `popoverStore` keyed strictly to
 *     `popupId` so prop updates on underlying popups never reorder the stack,
 *   - Moves keyboard focus to the dialog container whenever `focusKey` changes,
 *   - Provides a `closeAndRestoreFocus` callback returning focus to `anchorEl`.
 */

import { useCallback, useEffect, useEffectEvent, type RefObject } from "react";
import {
  pushTransientPopupPopHandler,
  unregisterTransientPopupPopHandler,
} from "../../reader/popoverStore.ts";

export interface TransientPopupLifecycleOptions {
  readonly popupId: string;
  readonly dialogRef: RefObject<HTMLElement | null>;
  readonly anchorEl: HTMLElement | null;
  readonly focusKey: string;
  readonly onClose: () => void;
}

export function useTransientPopupLifecycle({
  popupId,
  dialogRef,
  anchorEl,
  focusKey,
  onClose,
}: TransientPopupLifecycleOptions): {
  readonly closeAndRestoreFocus: () => void;
} {
  const closeAndRestoreFocus = useCallback((): void => {
    onClose();
    anchorEl?.focus({ preventScroll: true });
  }, [anchorEl, onClose]);

  const onPopEscape = useEffectEvent((): boolean => {
    onClose();
    anchorEl?.focus({ preventScroll: true });
    return true;
  });

  useEffect(() => {
    pushTransientPopupPopHandler(popupId, () => onPopEscape());
    return () => {
      unregisterTransientPopupPopHandler(popupId);
    };
  }, [popupId]);

  useEffect(() => {
    dialogRef.current?.focus({ preventScroll: true });
  }, [dialogRef, focusKey]);

  return { closeAndRestoreFocus };
}

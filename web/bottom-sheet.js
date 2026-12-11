import TinyGesture from "tinygesture";

/**
 * Attaches swipe-down-to-dismiss behavior to a mobile bottom sheet using TinyGesture.
 * Only activates when `isEnabled()` returns true (e.g. mobile viewport <= 640px)
 * and the drag begins on the header/handle or when the scrollable body is at scrollTop === 0.
 *
 * Race safety: the dismiss (195 ms) and snap-back (230 ms) animation timers are tracked so that
 * `destroy()` cancels a pending dismiss (no `onDismiss` after teardown), a new drag cannot start
 * while a dismiss is already committed, and a re-grab during snap-back cancels the stale
 * `resetStyles` timer instead of letting it wipe the new drag's transform mid-gesture.
 * `GestureClass` is injectable for unit tests.
 */
export function attachBottomSheetSwipe(
  sheetEl,
  {
    scrollEl = null,
    backdropEl = null,
    handleSelector = ".drawer-header, .modal-header",
    onDismiss,
    isEnabled = () => window.innerWidth <= 640,
    GestureClass = TinyGesture,
  } = {}
) {
  if (!sheetEl || typeof onDismiss !== "function") return null;

  const gesture = new GestureClass(sheetEl, {
    mouseSupport: false,
    pressThreshold: 6,
  });

  let dragging = false;
  let startedOnHandle = false;
  let currentDy = 0;
  let destroyed = false;
  let dismissTimer = null;
  let snapBackTimer = null;

  const clearSnapBack = () => {
    if (snapBackTimer !== null) {
      clearTimeout(snapBackTimer);
      snapBackTimer = null;
    }
  };

  const resetStyles = () => {
    sheetEl.style.transition = "";
    sheetEl.style.transform = "";
    if (backdropEl) {
      backdropEl.style.transition = "";
      backdropEl.style.opacity = "";
    }
  };

  gesture.on("panstart", (e) => {
    dragging = false;
    currentDy = 0;
    if (destroyed || dismissTimer !== null) return;
    if (!isEnabled() || sheetEl.classList.contains("hidden")) return;

    const target = e?.target;
    startedOnHandle = Boolean(handleSelector && target?.closest?.(handleSelector));
    const scrollTop = scrollEl ? scrollEl.scrollTop : 0;
    if (startedOnHandle || scrollTop <= 2) {
      dragging = true;
      clearSnapBack();
    }
  });

  gesture.on("panmove", () => {
    if (!dragging) return;
    const dy = gesture.touchMoveY ?? 0;
    const dx = Math.abs(gesture.touchMoveX ?? 0);

    // Cancel if user is primarily swiping horizontally or scrolling up into content
    if (!startedOnHandle && (dy < 0 || dx > Math.abs(dy) * 1.2)) {
      if (currentDy === 0) {
        dragging = false;
        return;
      }
    }

    if (dy > 0) {
      currentDy = dy;
      sheetEl.style.transition = "none";
      sheetEl.style.transform = `translateY(${dy}px)`;
      if (backdropEl) {
        backdropEl.style.transition = "none";
        const ratio = Math.max(0.15, 1 - dy / Math.max(240, sheetEl.offsetHeight || 400));
        backdropEl.style.opacity = String(ratio);
      }
    }
  });

  const finishDrag = (shouldDismiss) => {
    if (!dragging) return;
    dragging = false;

    if (shouldDismiss && currentDy > 16) {
      sheetEl.style.transition = "transform 0.2s ease-out";
      sheetEl.style.transform = "translateY(100%)";
      if (backdropEl) {
        backdropEl.style.transition = "opacity 0.2s ease-out";
        backdropEl.style.opacity = "0";
      }
      clearSnapBack();
      dismissTimer = setTimeout(() => {
        dismissTimer = null;
        resetStyles();
        if (!destroyed) onDismiss();
      }, 195);
    } else {
      sheetEl.style.transition = "transform 0.22s cubic-bezier(0.2, 0.8, 0.2, 1)";
      sheetEl.style.transform = "";
      if (backdropEl) {
        backdropEl.style.transition = "opacity 0.22s ease-out";
        backdropEl.style.opacity = "";
      }
      clearSnapBack();
      snapBackTimer = setTimeout(() => {
        snapBackTimer = null;
        resetStyles();
      }, 230);
    }
    currentDy = 0;
  };

  gesture.on("panend", () => {
    if (!dragging) return;
    const height = sheetEl.offsetHeight || 400;
    const fastSwipe = (gesture.velocityY ?? 0) > 8;
    const farSwipe = currentDy > Math.min(120, height * 0.28);
    finishDrag(fastSwipe || farSwipe);
  });

  return {
    destroy: () => {
      if (destroyed) return;
      destroyed = true;
      dragging = false;
      if (dismissTimer !== null) {
        clearTimeout(dismissTimer);
        dismissTimer = null;
      }
      clearSnapBack();
      resetStyles();
      gesture.destroy();
    },
    reset: resetStyles,
  };
}

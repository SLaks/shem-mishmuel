import assert from "node:assert/strict";
import { afterEach, beforeEach, describe, it, mock } from "node:test";

import { attachBottomSheetSwipe } from "../../web/bottom-sheet.js";
import type {
  BottomSheetOptions,
  GestureEventTarget,
  GestureLike,
  SheetElement,
  SheetStyle,
} from "../../web/bottom-sheet.js";

type PanStartListener = (event: { target?: GestureEventTarget | null }) => void;

/** Records listeners so tests can drive panstart / panmove / panend deterministically. */
class FakeGesture implements GestureLike {
  static last: FakeGesture | null = null;
  touchMoveX: number | null = 0;
  touchMoveY: number | null = 0;
  velocityY: number | null = 0;
  destroyed = 0;
  readonly options: { mouseSupport: boolean; pressThreshold: number };
  readonly listeners = new Map<string, ((event?: unknown) => void)[]>();

  constructor(_el: SheetElement, options: { mouseSupport: boolean; pressThreshold: number }) {
    this.options = options;
    FakeGesture.last = this;
  }

  on(type: "panstart", listener: PanStartListener): unknown;
  on(type: "panmove" | "panend", listener: () => void): unknown;
  on(type: string, listener: (event: never) => void): unknown {
    const list = this.listeners.get(type) ?? [];
    list.push(listener as (event?: unknown) => void);
    this.listeners.set(type, list);
    return undefined;
  }

  destroy(): void {
    this.destroyed++;
  }

  emit(type: string, event?: unknown): void {
    for (const fn of this.listeners.get(type) ?? []) fn(event);
  }

  start(target: GestureEventTarget | null = null): void {
    this.emit("panstart", { target });
  }

  move(dy: number, dx = 0): void {
    this.touchMoveY = dy;
    this.touchMoveX = dx;
    this.emit("panmove");
  }

  end(velocityY = 0): void {
    this.velocityY = velocityY;
    this.emit("panend");
  }
}

function makeStyle(): SheetStyle {
  return { transition: "", transform: "", opacity: "" };
}

interface FakeSheet extends SheetElement {
  hidden: boolean;
  offsetHeight: number;
}

function makeSheet(offsetHeight = 400): FakeSheet {
  const sheet: FakeSheet = {
    style: makeStyle(),
    hidden: false,
    offsetHeight,
    classList: { contains: (token: string) => token === "hidden" && sheet.hidden },
  };
  return sheet;
}

const handleTarget: GestureEventTarget = { closest: (sel: string) => (sel.includes(".drawer-header") ? {} : null) };
const bodyTarget: GestureEventTarget = { closest: () => null };

interface Harness {
  sheet: FakeSheet;
  backdrop: { style: SheetStyle };
  scroll: { scrollTop: number };
  gesture: FakeGesture;
  dismissals: number;
  enabled: boolean;
  handle: NonNullable<ReturnType<typeof attachBottomSheetSwipe>>;
}

function setup(overrides: Partial<BottomSheetOptions> = {}, offsetHeight = 400): Harness {
  const h = {
    sheet: makeSheet(offsetHeight),
    backdrop: { style: makeStyle() },
    scroll: { scrollTop: 0 },
    dismissals: 0,
    enabled: true,
  } as Harness;
  const handle = attachBottomSheetSwipe(h.sheet, {
    scrollEl: h.scroll,
    backdropEl: h.backdrop,
    handleSelector: ".drawer-header",
    onDismiss: () => {
      h.dismissals++;
    },
    isEnabled: () => h.enabled,
    GestureClass: FakeGesture,
    ...overrides,
  });
  assert.ok(handle);
  assert.ok(FakeGesture.last);
  h.handle = handle;
  h.gesture = FakeGesture.last;
  return h;
}

beforeEach(() => {
  mock.timers.enable({ apis: ["setTimeout"] });
  FakeGesture.last = null;
});

afterEach(() => {
  mock.timers.reset();
});

describe("attachBottomSheetSwipe setup", () => {
  it("returns null without a sheet or onDismiss callback", () => {
    assert.equal(attachBottomSheetSwipe(null, { onDismiss: () => undefined, GestureClass: FakeGesture }), null);
    assert.equal(attachBottomSheetSwipe(makeSheet(), { GestureClass: FakeGesture }), null);
    assert.equal(FakeGesture.last, null, "no gesture is constructed for invalid input");
  });

  it("creates a touch-only gesture with a small press threshold", () => {
    const h = setup();
    assert.deepEqual(h.gesture.options, { mouseSupport: false, pressThreshold: 6 });
  });
});

describe("drag-to-dismiss", () => {
  it("translates the sheet and fades the backdrop while dragging down, clamping opacity at 0.15", () => {
    const h = setup();
    h.gesture.start(bodyTarget);
    h.gesture.move(100);
    assert.equal(h.sheet.style.transform, "translateY(100px)");
    assert.equal(h.sheet.style.transition, "none");
    assert.equal(h.backdrop.style.opacity, String(1 - 100 / 400));
    h.gesture.move(5000);
    assert.equal(h.backdrop.style.opacity, "0.15");
  });

  it("uses a minimum 240px denominator for short sheets", () => {
    const h = setup({}, 100);
    h.gesture.start(bodyTarget);
    h.gesture.move(60);
    assert.equal(h.backdrop.style.opacity, String(1 - 60 / 240));
  });

  it("dismisses after a far swipe once the 195ms exit animation completes, then resets styles", () => {
    const h = setup();
    h.gesture.start(bodyTarget);
    h.gesture.move(150);
    h.gesture.end();
    assert.equal(h.sheet.style.transform, "translateY(100%)");
    assert.equal(h.backdrop.style.opacity, "0");
    mock.timers.tick(194);
    assert.equal(h.dismissals, 0);
    mock.timers.tick(1);
    assert.equal(h.dismissals, 1);
    assert.equal(h.sheet.style.transform, "");
    assert.equal(h.backdrop.style.opacity, "");
  });

  it("dismisses on a fast flick even when the distance is short (but > 16px)", () => {
    const h = setup();
    h.gesture.start(bodyTarget);
    h.gesture.move(30);
    h.gesture.end(9);
    mock.timers.tick(195);
    assert.equal(h.dismissals, 1);
  });

  it("never dismisses a fast flick of 16px or less", () => {
    const h = setup();
    h.gesture.start(bodyTarget);
    h.gesture.move(16);
    h.gesture.end(50);
    mock.timers.tick(1000);
    assert.equal(h.dismissals, 0);
  });

  it("uses min(120px, 28% of height) as the distance threshold", () => {
    const short = setup({}, 200); // threshold = 56px
    short.gesture.start(bodyTarget);
    short.gesture.move(57);
    short.gesture.end();
    mock.timers.tick(195);
    assert.equal(short.dismissals, 1);

    const tall = setup({}, 2000); // threshold = 120px
    tall.gesture.start(bodyTarget);
    tall.gesture.move(119);
    tall.gesture.end();
    mock.timers.tick(1000);
    assert.equal(tall.dismissals, 0);
  });

  it("snaps back below the threshold and clears inline styles after 230ms", () => {
    const h = setup();
    h.gesture.start(bodyTarget);
    h.gesture.move(40);
    h.gesture.end();
    assert.equal(h.sheet.style.transform, "");
    assert.match(h.sheet.style.transition, /cubic-bezier/);
    mock.timers.tick(229);
    assert.notEqual(h.sheet.style.transition, "");
    mock.timers.tick(1);
    assert.equal(h.sheet.style.transition, "");
    assert.equal(h.dismissals, 0);
  });

  it("ignores panend / panmove without an active drag", () => {
    const h = setup();
    h.gesture.move(200);
    h.gesture.end(50);
    mock.timers.tick(1000);
    assert.equal(h.sheet.style.transform, "");
    assert.equal(h.dismissals, 0);
  });
});

describe("drag start gating", () => {
  it("does not start when disabled (desktop), when the sheet is hidden, or when the body is scrolled", () => {
    const h = setup();
    h.enabled = false;
    h.gesture.start(bodyTarget);
    h.gesture.move(200);
    assert.equal(h.sheet.style.transform, "");

    h.enabled = true;
    h.sheet.hidden = true;
    h.gesture.start(handleTarget);
    h.gesture.move(200);
    assert.equal(h.sheet.style.transform, "");

    h.sheet.hidden = false;
    h.scroll.scrollTop = 50;
    h.gesture.start(bodyTarget);
    h.gesture.move(200);
    assert.equal(h.sheet.style.transform, "");
  });

  it("allows a scrolled body when the drag starts on the handle, and tolerates scrollTop <= 2", () => {
    const h = setup();
    h.scroll.scrollTop = 500;
    h.gesture.start(handleTarget);
    h.gesture.move(80);
    assert.equal(h.sheet.style.transform, "translateY(80px)");
    h.gesture.end();
    mock.timers.tick(300);

    h.scroll.scrollTop = 2;
    h.gesture.start(bodyTarget);
    h.gesture.move(20);
    assert.equal(h.sheet.style.transform, "translateY(20px)");
  });

  it("works without scroll / backdrop elements and with a null event target", () => {
    const h = setup({ scrollEl: null, backdropEl: null, handleSelector: null });
    h.gesture.start(null);
    h.gesture.move(200);
    h.gesture.end();
    mock.timers.tick(195);
    assert.equal(h.dismissals, 1);
    assert.equal(h.backdrop.style.opacity, "", "unattached backdrop is never touched");
  });
});

describe("direction cancellation", () => {
  it("cancels a body drag that begins upward or mostly horizontal", () => {
    const h = setup();
    h.gesture.start(bodyTarget);
    h.gesture.move(-30);
    h.gesture.move(200);
    assert.equal(h.sheet.style.transform, "", "upward start hands control to content scrolling");

    h.gesture.start(bodyTarget);
    h.gesture.move(10, 50);
    h.gesture.move(200);
    assert.equal(h.sheet.style.transform, "", "horizontal swipe is not a dismiss");
  });

  it("keeps an in-progress drag alive when the finger wobbles back up", () => {
    const h = setup();
    h.gesture.start(bodyTarget);
    h.gesture.move(80);
    h.gesture.move(-5);
    assert.equal(h.sheet.style.transform, "translateY(80px)", "negative dy does not move the sheet");
    h.gesture.move(150);
    h.gesture.end();
    mock.timers.tick(195);
    assert.equal(h.dismissals, 1);
  });

  it("never cancels a handle drag for direction", () => {
    const h = setup();
    h.gesture.start(handleTarget);
    h.gesture.move(-20, 100);
    h.gesture.move(150);
    assert.equal(h.sheet.style.transform, "translateY(150px)");
  });
});

describe("race conditions", () => {
  it("destroy() during the dismiss animation cancels onDismiss and resets styles", () => {
    const h = setup();
    h.gesture.start(bodyTarget);
    h.gesture.move(200);
    h.gesture.end();
    mock.timers.tick(100);
    h.handle.destroy();
    mock.timers.tick(1000);
    assert.equal(h.dismissals, 0, "onDismiss must not fire after teardown");
    assert.equal(h.sheet.style.transform, "");
    assert.equal(h.gesture.destroyed, 1);
  });

  it("destroy() is idempotent and blocks later gestures", () => {
    const h = setup();
    h.handle.destroy();
    h.handle.destroy();
    assert.equal(h.gesture.destroyed, 1);
    h.gesture.start(handleTarget);
    h.gesture.move(200);
    assert.equal(h.sheet.style.transform, "");
  });

  it("ignores a re-grab while a dismiss is already committed (single onDismiss)", () => {
    const h = setup();
    h.gesture.start(bodyTarget);
    h.gesture.move(200);
    h.gesture.end();
    mock.timers.tick(50);

    h.gesture.start(handleTarget);
    h.gesture.move(30);
    assert.equal(h.sheet.style.transform, "translateY(100%)", "exit animation is not hijacked");
    h.gesture.end(50);
    mock.timers.tick(1000);
    assert.equal(h.dismissals, 1);
  });

  it("a re-grab during snap-back cancels the stale reset so it cannot wipe the new drag", () => {
    const h = setup();
    h.gesture.start(bodyTarget);
    h.gesture.move(40);
    h.gesture.end(); // schedules the 230ms snap-back reset
    mock.timers.tick(100);

    h.gesture.start(bodyTarget);
    h.gesture.move(90);
    mock.timers.tick(200); // past the original 230ms deadline
    assert.equal(h.sheet.style.transform, "translateY(90px)");
    assert.equal(h.sheet.style.transition, "none");
  });

  it("back-to-back snap-backs only leave one pending reset", () => {
    const h = setup();
    for (let i = 0; i < 3; i++) {
      h.gesture.start(bodyTarget);
      h.gesture.move(20);
      h.gesture.end();
      mock.timers.tick(50);
    }
    mock.timers.tick(229 - 50);
    assert.notEqual(h.sheet.style.transition, "", "latest snap-back animation still running");
    mock.timers.tick(1);
    assert.equal(h.sheet.style.transition, "");
  });

  it("dismiss after a cancelled snap-back still fires exactly once", () => {
    const h = setup();
    h.gesture.start(bodyTarget);
    h.gesture.move(30);
    h.gesture.end();
    mock.timers.tick(10);
    h.gesture.start(bodyTarget);
    h.gesture.move(250);
    h.gesture.end();
    mock.timers.tick(1000);
    assert.equal(h.dismissals, 1);
  });

  it("reset() clears inline styles on demand", () => {
    const h = setup();
    h.gesture.start(bodyTarget);
    h.gesture.move(100);
    h.handle.reset();
    assert.equal(h.sheet.style.transform, "");
    assert.equal(h.backdrop.style.opacity, "");
  });
});

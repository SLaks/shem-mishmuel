/**
 * Lightweight, typed `useSyncExternalStore` store factory for zero-rerender
 * external UI state (`appBridge`, `entityPopupStore`, `blueprintStore`,
 * `popoverStore`).
 *
 * Eliminates duplicated `Set<() => void>` subscriber registries, emit loops,
 * `Object.is` shallow-patch checks, and `useSyncExternalStore` selector hooks.
 */

import { useSyncExternalStore } from "react";

export interface ExternalStore<S extends object> {
  readonly getSnapshot: () => S;
  readonly setSnapshot: (next: S) => void;
  readonly patchSnapshot: (patch: Partial<S>) => boolean;
  readonly subscribe: (listener: () => void) => () => void;
  readonly useSnapshot: () => S;
  /**
   * Subscribe to a derived slice of `S`. Like `useSyncExternalStore`, `selector`
   * MUST return an `Object.is`-stable value (primitive or existing reference) for
   * unchanged snapshots (never allocate a fresh `{...}` or `[...]` inside `selector`).
   */
  readonly useSelector: <T>(selector: (state: S) => T) => T;
}

function shallowChanged<S extends object>(current: S, patch: Partial<S>): boolean {
  const keys = Object.keys(patch) as (keyof S)[];
  for (const key of keys) {
    if (!Object.is(current[key], patch[key])) {
      return true;
    }
  }
  return false;
}

export function createExternalStore<S extends object>(initialSnapshot: S): ExternalStore<S> {
  let state: S = initialSnapshot;
  const listeners = new Set<() => void>();

  const emit = (): void => {
    for (const listener of listeners) {
      listener();
    }
  };

  const subscribe = (listener: () => void): (() => void) => {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  };

  const getSnapshot = (): S => state;

  const setSnapshot = (next: S): void => {
    if (Object.is(state, next)) return;
    state = next;
    emit();
  };

  const patchSnapshot = (patch: Partial<S>): boolean => {
    if (!shallowChanged(state, patch)) return false;
    state = { ...state, ...patch };
    emit();
    return true;
  };

  const useSnapshot = (): S =>
    useSyncExternalStore(subscribe, getSnapshot, getSnapshot);

  const useSelector = <T>(selector: (s: S) => T): T =>
    useSyncExternalStore(
      subscribe,
      () => selector(state),
      () => selector(state),
    );

  return {
    getSnapshot,
    setSnapshot,
    patchSnapshot,
    subscribe,
    useSnapshot,
    useSelector,
  };
}

import { useEffect, useMemo, useRef } from "react";
import {
  createRouter,
  type NavigateOptions,
  type ParsedRoute,
  type RouteContext,
  type RouteInput,
  type Router,
} from "../../router.ts";

export type AppRouteHandler = (route: ParsedRoute, ctx: RouteContext) => void | Promise<void>;

export interface AppRouterController {
  readonly router: Router;
  readonly buildUrl: (route: RouteInput) => string;
  readonly navigate: (routeOrUrl: RouteInput | string, options?: NavigateOptions) => Promise<unknown>;
  readonly getCurrentRoute: () => ParsedRoute;
  readonly start: (handler: AppRouteHandler) => Promise<void>;
  readonly canonicalizeLegacyHash: (isValidMaamarId: (id: string) => boolean) => void;
  readonly scheduleSearchUrlSync: (getRoute: () => RouteInput) => void;
  readonly flushSearchUrlSync: (getRoute: () => RouteInput) => void;
  readonly syncScrollRoute: (getRoute: () => RouteInput) => void;
}

export function useAppRouter(): AppRouterController {
  const router = useMemo(() => {
    const basePath = import.meta.env.BASE_URL.replace(/\/+$/, "");
    return createRouter({ basePath });
  }, []);

  const searchNavTimerRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  useEffect(() => {
    return () => {
      if (searchNavTimerRef.current !== undefined) {
        clearTimeout(searchNavTimerRef.current);
        searchNavTimerRef.current = undefined;
      }
      router.stop();
    };
  }, [router]);

  return useMemo<AppRouterController>(
    () => ({
      router,
      buildUrl: (route) => router.buildUrl(route),
      navigate: (routeOrUrl, options) => router.navigate(routeOrUrl, options),
      getCurrentRoute: () => router.getCurrentRoute(),
      start: async (handler) => {
        router.start((route, ctx) => {
          void handler(route, ctx);
        });
        await handler(router.getCurrentRoute(), {
          navigationType: "initial",
          info: { isInitial: true },
          signal: new AbortController().signal,
          url: typeof window !== "undefined" ? window.location.href : "",
        });
      },
      canonicalizeLegacyHash: (isValidMaamarId) => {
        const initialParsed = router.getCurrentRoute();
        const legacyHash = window.location.hash.replace(/^#/, "");
        if (
          initialParsed.view === "reader" &&
          initialParsed.maamarId === null &&
          !initialParsed.isUnknownPath &&
          legacyHash !== "" &&
          isValidMaamarId(legacyHash)
        ) {
          const canonical = router.buildUrl({
            view: "reader",
            maamarId: legacyHash,
          });
          window.history.replaceState(null, "", canonical);
        }
      },
      scheduleSearchUrlSync: (getRoute) => {
        if (searchNavTimerRef.current !== undefined) {
          clearTimeout(searchNavTimerRef.current);
        }
        searchNavTimerRef.current = setTimeout(() => {
          void router.navigate(getRoute(), {
            replace: true,
            info: { source: "search-input", preserveFocus: true },
          });
        }, 150);
      },
      flushSearchUrlSync: (getRoute) => {
        if (searchNavTimerRef.current !== undefined) {
          clearTimeout(searchNavTimerRef.current);
          searchNavTimerRef.current = undefined;
        }
        void router.navigate(getRoute(), {
          replace: true,
          info: { source: "search-input", preserveFocus: true },
        });
      },
      syncScrollRoute: (getRoute) => {
        void router.navigate(getRoute(), {
          replace: true,
          info: { source: "scroll-sync", preserveFocus: true },
        });
      },
    }),
    [router],
  );
}

import { DisplayPrefsPopover } from "../components/common/DisplayPrefsPopover.tsx";
import { ToastBanner } from "../components/common/ToastBanner.tsx";
import { SourceDrawerRoot } from "../components/drawer/SourceDrawerRoot.tsx";
import { TopBar } from "../components/layout/TopBar.tsx";
import { ModalRoot } from "../components/modals/ModalRoot.tsx";
import { TocSidebar } from "../components/toc/TocSidebar.tsx";
import { SourcesView } from "../components/views/SourcesView.tsx";
import { ThemesView } from "../components/views/ThemesView.tsx";
import { TopicsView } from "../components/views/TopicsView.tsx";
import { mountIsland } from "./mount.tsx";

export function mountReactIslands(): void {
  const topBarEl = document.querySelector(".top-bar");
  const tocSidebarEl = document.getElementById("toc-sidebar");
  const topicsContainerEl = document.querySelector(
    "#view-topics > .index-page-container",
  );
  const sourcesContainerEl = document.querySelector(
    "#view-sources > .index-page-container",
  );
  const themesContainerEl = document.querySelector(
    "#view-themes > .index-page-container",
  );

  const modalBodyEl = document.getElementById("modal-body");
  const prefsEl = document.getElementById("display-prefs-popover");
  const toastEl = document.getElementById("toast-banner");
  const drawerBodyEl = document.getElementById("drawer-body");

  mountIsland(topBarEl, <TopBar />);
  mountIsland(tocSidebarEl, <TocSidebar />);
  mountIsland(topicsContainerEl, <TopicsView />);
  mountIsland(sourcesContainerEl, <SourcesView />);
  mountIsland(themesContainerEl, <ThemesView />);
  mountIsland(modalBodyEl, <ModalRoot />);
  mountIsland(prefsEl, <DisplayPrefsPopover />);
  mountIsland(toastEl, <ToastBanner container={toastEl} />);
  mountIsland(drawerBodyEl, <SourceDrawerRoot />);
}

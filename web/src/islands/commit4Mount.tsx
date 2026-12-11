import { DisplayPrefsPopover } from "../components/common/DisplayPrefsPopover.tsx";
import { ToastBanner } from "../components/common/ToastBanner.tsx";
import { SourceDrawerRoot } from "../components/drawer/SourceDrawerRoot.tsx";
import { ModalRoot } from "../components/modals/ModalRoot.tsx";
import { mountIsland } from "./mount.tsx";

export function mountReactIslands(): void {
  const modalBodyEl = document.getElementById("modal-body");
  const prefsEl = document.getElementById("display-prefs-popover");
  const toastEl = document.getElementById("toast-banner");
  const drawerBodyEl = document.getElementById("drawer-body");

  mountIsland(modalBodyEl, <ModalRoot />);
  mountIsland(prefsEl, <DisplayPrefsPopover />);
  mountIsland(toastEl, <ToastBanner container={toastEl} />);
  mountIsland(drawerBodyEl, <SourceDrawerRoot />);
}

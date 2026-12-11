import { DisplayPrefsPopover } from "../components/common/DisplayPrefsPopover.tsx";
import { ToastBanner } from "../components/common/ToastBanner.tsx";
import { ModalRoot } from "../components/modals/ModalRoot.tsx";
import { mountIsland } from "./mount.tsx";

export function mountCommit3Islands(): void {
  const modalBodyEl = document.getElementById("modal-body");
  const prefsEl = document.getElementById("display-prefs-popover");
  const toastEl = document.getElementById("toast-banner");

  mountIsland(modalBodyEl, <ModalRoot />);
  mountIsland(prefsEl, <DisplayPrefsPopover />);
  mountIsland(toastEl, <ToastBanner container={toastEl} />);
}

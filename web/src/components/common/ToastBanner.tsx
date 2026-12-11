import type { ReactNode } from "react";
import { useAppSelector } from "../../state/appBridge.ts";

export function ToastBanner(): ReactNode {
  const toast = useAppSelector((s) => s.toast);

  return (
    <div
      id="toast-banner"
      className={`toast-banner no-print${toast.visible ? "" : " hidden"}`}
      role="status"
      aria-live="polite"
      dir={toast.dir}
    >
      {toast.message}
    </div>
  );
}

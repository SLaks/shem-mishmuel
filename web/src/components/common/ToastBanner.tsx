import { memo, type ReactNode } from "react";
import { useAppSelector } from "../../state/appBridge.ts";
import styles from "./ToastBanner.module.css";

export const ToastBanner = memo(function ToastBanner(): ReactNode {
  const toast = useAppSelector((s) => s.toast);

  return (
    <div
      id="toast-banner"
      className={`${styles["banner"] ?? ""} no-print${toast.visible ? "" : " hidden"}`}
      role="status"
      aria-live="polite"
      dir={toast.dir}
    >
      {toast.message}
    </div>
  );
});

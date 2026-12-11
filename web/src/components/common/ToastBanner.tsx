import { useEffect, type ReactNode } from "react";
import { useAppSelector } from "../../state/appBridge.ts";

export function ToastBanner({ container }: { readonly container: Element | null }): ReactNode {
  const toast = useAppSelector((s) => s.toast);

  useEffect(() => {
    if (!container) return;
    container.setAttribute("dir", toast.dir);
    container.classList.toggle("hidden", !toast.visible);
  }, [container, toast]);

  return toast.message;
}

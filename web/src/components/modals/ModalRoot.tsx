import { memo, type ReactNode } from "react";
import { useAppSelector } from "../../state/appBridge.ts";
import { MistakeModal } from "./MistakeModal.tsx";
import { PrintModal } from "./PrintModal.tsx";
import { ProvenanceModal } from "./ProvenanceModal.tsx";
import { SearchModal } from "./SearchModal.tsx";
import { ShortcutsModal } from "./ShortcutsModal.tsx";
import { StudyHubModal } from "./StudyHubModal.tsx";

export const ModalRoot = memo(function ModalRoot(): ReactNode {
  const activeModalType = useAppSelector((s) => s.activeModalType);

  switch (activeModalType) {
    case "provenance":
      return <ProvenanceModal />;
    case "search":
      return <SearchModal />;
    case "print":
      return <PrintModal />;
    case "shortcuts":
      return <ShortcutsModal />;
    case "study":
      return <StudyHubModal />;
    case "mistakes":
      return <MistakeModal />;
    case null:
      return null;
  }
});

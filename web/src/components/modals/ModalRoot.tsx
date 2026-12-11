import { useEffect, type ReactNode } from "react";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import { useAppSelector } from "../../state/appBridge.ts";
import { MistakeModal } from "./MistakeModal.tsx";
import { PrintModal } from "./PrintModal.tsx";
import { ProvenanceModal } from "./ProvenanceModal.tsx";
import { SearchModal } from "./SearchModal.tsx";
import { ShortcutsModal } from "./ShortcutsModal.tsx";
import { StudyHubModal } from "./StudyHubModal.tsx";

export function ModalRoot(): ReactNode {
  const activeModalType = useAppSelector((s) => s.activeModalType);
  const uiLang = useAppSelector((s) => s.uiLang);

  useEffect(() => {
    if (!activeModalType) return;
    const heading = document.getElementById("modal-heading");
    if (!heading) return;
    const dict = getUiStrings(uiLang);
    const titleMap = {
      provenance: dict.modalHeading,
      search: dict.searchModalTitle,
      print: dict.printModalTitle,
      study: dict.studyHubTitle,
      shortcuts: dict.shortcutsModalTitle,
      mistakes: dict.mistakesModalTitle,
    } as const;
    heading.textContent = titleMap[activeModalType];
    heading.setAttribute("dir", getUiDir(uiLang));
  }, [activeModalType, uiLang]);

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
}

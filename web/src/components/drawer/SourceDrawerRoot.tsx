import { useEffect, type ReactNode } from "react";
import { formatRefUi, getUiDir, getUiStrings, seferTitleUi } from "../../i18n/strings.ts";
import { useAppSelector } from "../../state/appBridge.ts";
import { isSourceTextUnavailable } from "../../utils/format.ts";
import { AuditDrawerContent } from "./AuditDrawerContent.tsx";
import { CitationDrawerContent } from "./CitationDrawerContent.tsx";
import { ParallelDrawerContent } from "./ParallelDrawerContent.tsx";
import { SelfRefDrawerContent } from "./SelfRefDrawerContent.tsx";
import { UnavailableCitationContent } from "./UnavailableCitationContent.tsx";

export function SourceDrawerRoot(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const cit = useAppSelector((s) => s.activeDrawerCit);
  const anchorIdx = useAppSelector((s) => s.activeDrawerAnchorIdx);
  const par = useAppSelector((s) => s.activeDrawerParallel);
  const auditId = useAppSelector((s) => s.activeDrawerAuditId);
  const sr = useAppSelector((s) => s.activeDrawerSelfRef);
  const unresolvedById = useAppSelector((s) => s.unresolvedById);
  const unresolvedByCitId = useAppSelector((s) => s.unresolvedByCitId);

  const isUnavailable = Boolean(cit && isSourceTextUnavailable(cit));

  useEffect(() => {
    const dict = getUiStrings(uiLang);
    const dir = getUiDir(uiLang);
    const drawer = document.getElementById("source-drawer");
    const titleEl = document.getElementById("drawer-title");

    if (drawer) {
      drawer.classList.toggle("is-unavailable", isUnavailable);
    }
    if (!titleEl) return;

    let titleText: string | null = null;
    if (cit) {
      const refUi = formatRefUi(cit.sefaria_ref, cit.display_ref_he);
      titleText = isUnavailable ? dict.drawerUnavailTitle(refUi) : dict.drawerCitTitle(refUi);
    } else if (par) {
      titleText = dict.drawerParTitle(seferTitleUi(par.target_work.sefer_he));
    } else if (auditId) {
      titleText = dict.drawerAuditTitle;
    } else if (sr) {
      titleText = dict.selfRefDrawerTitle(sr.display_ref_he || sr.target_unit_ref || "");
    }

    if (titleText !== null) {
      titleEl.setAttribute("dir", dir);
      titleEl.textContent = titleText;
    }
  }, [uiLang, cit, par, auditId, sr, isUnavailable]);

  if (cit) {
    if (isUnavailable) {
      const unres =
        (cit.unresolved_source_id ? unresolvedById[cit.unresolved_source_id] : undefined) ??
        unresolvedByCitId[cit.citation_id] ??
        null;
      return <UnavailableCitationContent cit={cit} unres={unres} />;
    }
    return <CitationDrawerContent cit={cit} anchorIdx={anchorIdx ?? 0} />;
  }

  if (par) {
    return <ParallelDrawerContent par={par} />;
  }

  if (auditId) {
    return <AuditDrawerContent auditId={auditId} />;
  }

  if (sr) {
    return <SelfRefDrawerContent sr={sr} />;
  }

  return null;
}

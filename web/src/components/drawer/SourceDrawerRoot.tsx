import { memo, type ReactNode } from "react";
import { useAppSelector } from "../../state/appBridge.ts";
import { isSourceTextUnavailable } from "../../utils/format.ts";
import { AuditDrawerContent } from "./AuditDrawerContent.tsx";
import { CitationDrawerContent } from "./CitationDrawerContent.tsx";
import { ParallelDrawerContent } from "./ParallelDrawerContent.tsx";
import { SelfRefDrawerContent } from "./SelfRefDrawerContent.tsx";
import { UnavailableCitationContent } from "./UnavailableCitationContent.tsx";

export const SourceDrawerRoot = memo(function SourceDrawerRoot(): ReactNode {
  const cit = useAppSelector((s) => s.activeDrawerCit);
  const anchorIdx = useAppSelector((s) => s.activeDrawerAnchorIdx);
  const par = useAppSelector((s) => s.activeDrawerParallel);
  const auditId = useAppSelector((s) => s.activeDrawerAuditId);
  const sr = useAppSelector((s) => s.activeDrawerSelfRef);
  const unresolvedById = useAppSelector((s) => s.unresolvedById);
  const unresolvedByCitId = useAppSelector((s) => s.unresolvedByCitId);

  const isUnavailable = Boolean(cit && isSourceTextUnavailable(cit));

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
});

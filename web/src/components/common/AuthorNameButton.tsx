import { memo, type ReactNode } from "react";
import type { AuthorWorkEntityKind } from "../../lib/authorWorkLookup.ts";
import { resolveMasterIdForText } from "../../lib/masterLookup.ts";
import {
  openAuthorWorkPopup,
  openDynastyMasterPopup,
} from "../../state/entityPopupStore.ts";
import type { UiLang } from "../../types/corpus.ts";

export interface AuthorNameButtonProps {
  readonly text: string;
  readonly matchText?: string | undefined;
  readonly kind?: AuthorWorkEntityKind | undefined;
  readonly nodeId?: string | undefined;
  readonly workLabelHe?: string | undefined;
  readonly sefariaRef?: string | undefined;
  readonly noteHe?: string | undefined;
  readonly uiLang: UiLang;
  readonly dir?: "ltr" | "rtl" | "auto" | undefined;
  readonly className?: string | undefined;
}

/**
 * Interactive button for known author/work slots (e.g. `/topics/lineage`,
 * Citation Genealogy Tree, Shortest-Path Bridge):
 * - Single matched dynasty master -> opens `DynastyMasterPopup` (`.master-name-link`).
 * - Any other author/work/compound attribution -> opens `AuthorWorkPopup` (`.author-profile-link`).
 * Ensures zero inert author labels in lineage views while keeping `.master-name-link`
 * strictly reserved for dynasty master cards.
 */
export const AuthorNameButton = memo(function AuthorNameButton({
  text,
  matchText,
  kind = "Author",
  nodeId,
  workLabelHe,
  sefariaRef,
  noteHe,
  uiLang,
  dir,
  className,
}: AuthorNameButtonProps): ReactNode {
  const lookup = matchText ?? text;
  const masterId = resolveMasterIdForText(lookup);
  const title =
    masterId !== null
      ? uiLang === "en"
        ? `View biography & dynasty card: ${text}`
        : `צפה בכרטיס השושלת של ${text}`
      : uiLang === "en"
        ? `View profile & corpus works: ${text}`
        : `צפה בפרטי ${kind === "Work" ? "החיבור" : "המחבר"}: ${text}`;

  const cls =
    masterId !== null
      ? className
        ? `master-name-link ${className}`
        : "master-name-link"
      : className
        ? `author-profile-link ${className}`
        : "author-profile-link";

  return (
    <button
      type="button"
      className={cls}
      data-master-id={masterId ?? undefined}
      data-author-popup={masterId === null ? "1" : undefined}
      aria-haspopup="dialog"
      title={title}
      dir={dir}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        if (masterId !== null) {
          openDynastyMasterPopup(masterId, e.currentTarget);
          return;
        }
        openAuthorWorkPopup(
          {
            id: `aw:${nodeId ?? `${kind}:${lookup}`}`,
            kind,
            nodeId,
            labelHe: lookup,
            workLabelHe,
            sefariaRef,
            noteHe,
          },
          e.currentTarget,
        );
      }}
    >
      {text}
    </button>
  );
});

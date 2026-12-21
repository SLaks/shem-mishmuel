import { memo, type ReactNode } from "react";
import { resolveMasterIdForText } from "../../lib/masterLookup.ts";
import { openDynastyMasterPopup } from "../../state/entityPopupStore.ts";
import type { UiLang } from "../../types/corpus.ts";

export interface MasterNameButtonProps {
  readonly text: string;
  readonly matchText?: string | undefined;
  readonly uiLang: UiLang;
  readonly dir?: "ltr" | "rtl" | "auto" | undefined;
  readonly className?: string | undefined;
}

/**
 * Renders a master/author name as an interactive button opening `DynastyMasterPopup`
 * ONLY when it resolves cleanly to a canonical master in `era_and_lineage.json`.
 * Unmatched labels render as inert plain text (zero fake clickability).
 */
export const MasterNameButton = memo(function MasterNameButton({
  text,
  matchText,
  uiLang,
  dir,
  className,
}: MasterNameButtonProps): ReactNode {
  const masterId = resolveMasterIdForText(matchText ?? text);
  if (masterId === null) {
    return (
      <span className={className} dir={dir}>
        {text}
      </span>
    );
  }
  const title =
    uiLang === "en" ? `View biography & dynasty card: ${text}` : `צפה בכרטיס השושלת של ${text}`;
  return (
    <button
      type="button"
      className={className ? `master-name-link ${className}` : "master-name-link"}
      data-master-id={masterId}
      aria-haspopup="dialog"
      title={title}
      dir={dir}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        openDynastyMasterPopup(masterId, e.currentTarget);
      }}
    >
      {text}
    </button>
  );
});

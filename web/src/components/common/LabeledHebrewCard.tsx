import { memo, type ReactNode } from "react";
import type { UiLang } from "../../types/corpus.ts";

export interface LabeledHebrewCardProps {
  readonly cardClass: string;
  readonly labelText: string;
  readonly uiLang: UiLang;
  readonly children: ReactNode;
}

export const LabeledHebrewCard = memo(function LabeledHebrewCard({
  cardClass,
  labelText,
  uiLang,
  children,
}: LabeledHebrewCardProps): ReactNode {
  if (uiLang === "en") {
    return (
      <div className={cardClass}>
        <div className="card-label-head" dir="ltr">
          {labelText}
        </div>
        <div dir="rtl">{children}</div>
      </div>
    );
  }
  return (
    <div className={cardClass} dir="rtl">
      <span className="card-inline-label" dir="rtl">
        {labelText}
      </span>
      <span>{children}</span>
    </div>
  );
});

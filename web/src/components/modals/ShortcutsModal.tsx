import type { ReactNode } from "react";
import { getUiDir } from "../../i18n/strings.ts";
import { useAppSelector } from "../../state/appBridge.ts";

const SHORTCUTS_EN: readonly (readonly [string, string])[] = [
  ["Ctrl/Cmd + K", "Full-Text Corpus Search"],
  ["/", "Focus Table of Contents Search"],
  ["F", "Toggle Focus Mode (Collapse ToC)"],
  ["J / K", "Next / Previous Segment"],
  ["Shift + ← / →", "Next / Previous Maamar"],
  ["[ / ]", "Previous / Next Citation"],
  ["V", "Reveal Next Segment (Kinyan Mode)"],
  ["N / P", "Toggle Nikud / Punctuation"],
  ["T / L", "Cycle Theme / Switch UI Language"],
  ["R", "Report a Mistake / Review Queue"],
  ["?", "Show Keyboard Shortcuts"],
];

const SHORTCUTS_HE: readonly (readonly [string, string])[] = [
  ["Ctrl/Cmd + K", "חיפוש מלא בגוף הספר"],
  ["/", "מיקוד בחיפוש תוכן העניינים"],
  ["F", "מצב מיקוד (הסתרת תוכן העניינים)"],
  ["J / K", "קטע הבא / קטע קודם"],
  ["Shift + ← / →", "מאמר הבא / מאמר קודם"],
  ["[ / ]", "מראה מקום קודם / הבא"],
  ["V", "חשיפת הקטע הבא (מצב קנין)"],
  ["N / P", "הצג/הסתר ניקוד / פיסוק"],
  ["T / L", "החלף ערכת צבעים / שפת ממשק"],
  ["R", "דיווח על שגיאה / רשימת תיקונים"],
  ["?", "הצג קיצורי מקלדת"],
];

export function ShortcutsModal(): ReactNode {
  const uiLang = useAppSelector((s) => s.uiLang);
  const dir = getUiDir(uiLang);
  const rows = uiLang === "en" ? SHORTCUTS_EN : SHORTCUTS_HE;

  return (
    <div className="shortcuts-grid" dir={dir}>
      {rows.map(([k, lbl]) => (
        <div key={k} className="shortcut-row">
          <span>{lbl}</span>
          <kbd className="shortcut-kbd" dir="ltr">
            {k}
          </kbd>
        </div>
      ))}
    </div>
  );
}

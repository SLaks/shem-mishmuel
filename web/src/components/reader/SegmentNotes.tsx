import { memo, useEffect, useRef, useState, type ReactNode } from "react";
import type { Highlight, SegmentNote } from "../../../study-store.js";
import { getUiDir, getUiStrings } from "../../i18n/strings.ts";
import type { UiLang } from "../../types/corpus.ts";
import { CloseIcon, NoteIcon } from "../common/Icons.tsx";

export interface SegmentNotesProps {
  readonly segIndex: number;
  readonly uiLang: UiLang;
  readonly highlights: readonly Highlight[];
  readonly note: SegmentNote | null;
  readonly isNoteOpen: boolean;
  readonly onRemoveHighlight: (segIndex: number, text: string) => void;
  readonly onToggleNoteOpen: (segIndex: number) => void;
  readonly onSaveNote: (segIndex: number, text: string) => void;
  readonly onDeleteNote: (segIndex: number) => void;
  readonly onCancelNote: (segIndex: number) => void;
}

interface SegmentNoteEditorProps {
  readonly segIndex: number;
  readonly uiLang: UiLang;
  readonly note: SegmentNote | null;
  readonly onSaveNote: (segIndex: number, text: string) => void;
  readonly onDeleteNote: (segIndex: number) => void;
  readonly onCancelNote: (segIndex: number) => void;
}

function SegmentNoteEditor({
  segIndex,
  uiLang,
  note,
  onSaveNote,
  onDeleteNote,
  onCancelNote,
}: SegmentNoteEditorProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const [draft, setDraft] = useState(note?.text ?? "");

  useEffect(() => {
    textareaRef.current?.focus();
  }, []);

  return (
    <>
      <textarea
        ref={textareaRef}
        className="seg-personal-note-textarea"
        dir="rtl"
        data-note-input-seg={segIndex}
        placeholder={dict.personalNotePlaceholder}
        value={draft}
        onChange={(e) => {
          setDraft(e.target.value);
        }}
      />
      <div className="seg-personal-note-actions">
        {note !== null && (
          <button
            type="button"
            className="subtle-btn"
            data-delete-note-seg={segIndex}
            onClick={() => {
              onDeleteNote(segIndex);
            }}
          >
            {dict.deleteBtn}
          </button>
        )}
        <button
          type="button"
          className="subtle-btn"
          data-cancel-note-seg={segIndex}
          onClick={() => {
            onCancelNote(segIndex);
          }}
        >
          {dict.cancelBtn}
        </button>
        <button
          type="button"
          className="kinyan-reveal-btn"
          data-save-note-seg={segIndex}
          onClick={() => {
            onSaveNote(segIndex, draft);
          }}
        >
          {dict.saveBtn}
        </button>
      </div>
    </>
  );
}

export const SegmentNotes = memo(function SegmentNotes({
  segIndex,
  uiLang,
  highlights,
  note,
  isNoteOpen,
  onRemoveHighlight,
  onToggleNoteOpen,
  onSaveNote,
  onDeleteNote,
  onCancelNote,
}: SegmentNotesProps): ReactNode {
  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);

  return (
    <>
      {highlights.length > 0 && (
        <div className="seg-highlights-strip no-print" dir="rtl">
          {highlights.map((h, idx) => (
            <span
              key={`${h.text}-${String(idx)}`}
              className="seg-highlight-chip"
            >
              “{h.text}”
                <button
                type="button"
                className="seg-highlight-del"
                data-del-highlight-seg={segIndex}
                data-highlight-text={h.text}
                title={dict.deleteBtn}
                aria-label={dict.deleteBtn}
                onClick={() => {
                  onRemoveHighlight(segIndex, h.text);
                }}
              >
                <CloseIcon size={12} />
              </button>
            </span>
          ))}
        </div>
      )}

      {(isNoteOpen || note !== null) && (
        <div
          className="seg-personal-note-box"
          data-note-seg={segIndex}
          dir={dir}
        >
          <div className="seg-personal-note-header" dir={dir}>
            <span style={{ display: "inline-flex", alignItems: "center", gap: "0.35rem" }}>
              <NoteIcon size={14} />
              {dict.personalNoteTitle}
            </span>
            {!isNoteOpen && note !== null && (
              <button
                type="button"
                className="seg-tool-btn"
                data-toggle-note-seg={segIndex}
                onClick={() => {
                  onToggleNoteOpen(segIndex);
                }}
              >
                {uiLang === "en" ? "Edit" : "ערוך"}
              </button>
            )}
          </div>

          {isNoteOpen ? (
            <SegmentNoteEditor
              key={`${String(segIndex)}-${note?.text ?? ""}`}
              segIndex={segIndex}
              uiLang={uiLang}
              note={note}
              onSaveNote={onSaveNote}
              onDeleteNote={onDeleteNote}
              onCancelNote={onCancelNote}
            />
          ) : (
            note !== null && (
              <div className="seg-personal-note-saved" dir="rtl">
                {note.text}
              </div>
            )
          )}
        </div>
      )}
    </>
  );
});

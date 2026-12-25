import { memo, type ReactNode } from "react";
import { getUiDir, getUiStrings, providerLabelUi } from "../../i18n/strings.ts";
import type { UiLang } from "../../types/corpus.ts";
import { normalizeExternalUrl } from "../../utils/format.ts";

export interface SourceLicenseFields {
  readonly source_provider?: string | null;
  readonly source_license?: string;
  readonly source_license_url?: string;
  readonly source_version_title?: string;
  readonly source_version_url?: string;
}

export interface SourceLicenseBarProps {
  readonly item: SourceLicenseFields | null | undefined;
  readonly uiLang: UiLang;
  readonly compact?: boolean;
}

export const SourceLicenseBar = memo(function SourceLicenseBar({
  item,
  uiLang,
  compact = false,
}: SourceLicenseBarProps): ReactNode {
  if (!item) return null;
  const prov = item.source_provider || "sefaria";
  if (prov === "unavailable") return null;

  const lic = (item.source_license || "").trim();
  const verTitle = (item.source_version_title || "").trim();
  const verUrl = normalizeExternalUrl(item.source_version_url);
  const rawLicUrl = normalizeExternalUrl(item.source_license_url);
  const licUrl =
    lic === "See Sefaria Source Edition" &&
    (rawLicUrl === "" || rawLicUrl === "https://www.sefaria.org/terms") &&
    verUrl.startsWith("https://www.sefaria.org/")
      ? verUrl
      : rawLicUrl;
  if (!lic && !verTitle) return null;

  const dict = getUiStrings(uiLang);
  const dir = getUiDir(uiLang);
  const provLbl = providerLabelUi(uiLang, prov);

  const verNode = verTitle ? (
    verUrl ? (
      <a className="source-license-link" dir="auto" href={verUrl} target="_blank" rel="noopener noreferrer">
        {verTitle}
      </a>
    ) : (
      <span dir="auto">{verTitle}</span>
    )
  ) : null;

  const licNode = lic ? (
    licUrl ? (
      <a className="source-license-chip" dir="ltr" href={licUrl} target="_blank" rel="noopener noreferrer">
        {lic}
      </a>
    ) : (
      <span className="source-license-chip" dir="ltr">
        {lic}
      </span>
    )
  ) : null;

  if (compact) {
    return (
      <div className="parallel-license-line" dir={dir}>
        <span className="source-license-prefix">{dict.sourceLicensePrefix}</span>
        <span className="heara-provider-tag" dir={dir}>
          {provLbl}
        </span>
        {verNode && (
          <>
            <span className="source-license-sep">·</span>
            <span className="source-license-edition">{verNode}</span>
          </>
        )}
        {licNode && (
          <>
            <span className="source-license-sep">·</span>
            {licNode}
          </>
        )}
      </div>
    );
  }

  return (
    <div className="source-license-bar" dir={dir}>
      <div className="source-license-row">
        <span className="source-license-prefix">{dict.sourceLicensePrefix}</span>
        <span className="heara-provider-tag" dir={dir}>
          {provLbl}
        </span>
        {licNode}
      </div>
      {verNode && (
        <div className="source-license-row">
          <span className="source-license-prefix">{dict.editionPrefix}</span>{" "}
          <span className="source-license-edition">{verNode}</span>
        </div>
      )}
    </div>
  );
});

import { memo, useId, type ReactNode } from "react";
import type { SealStatus } from "../../utils/sealStatus.ts";

export type { SealStatus };

export interface IconProps {
  readonly size?: number;
  readonly className?: string;
}

export interface VerificationSealProps {
  readonly status: SealStatus;
  readonly size?: number;
  readonly title?: string;
  readonly className?: string;
}

function baseProps(size: number, className?: string): {
  readonly width: number;
  readonly height: number;
  readonly viewBox: string;
  readonly fill: string;
  readonly stroke: string;
  readonly strokeWidth: number;
  readonly strokeLinecap: "round";
  readonly strokeLinejoin: "round";
  readonly className: string;
  readonly "aria-hidden": true;
} {
  return {
    width: size,
    height: size,
    viewBox: "0 0 20 20",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.5,
    strokeLinecap: "round",
    strokeLinejoin: "round",
    className: className ? `sm-icon ${className}` : "sm-icon",
    "aria-hidden": true,
  };
}

export const VerificationSeal = memo(function VerificationSeal({
  status,
  size = 14,
  title,
  className,
}: VerificationSealProps): ReactNode {
  const cls = ["sm-seal", `sm-seal-${status}`, className ?? ""].filter(Boolean).join(" ");
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 14 14"
      className={cls}
      aria-hidden={title ? undefined : true}
      role={title ? "img" : undefined}
      aria-label={title}
    >
      {title ? <title>{title}</title> : null}
      {status === "deterministic" && <circle cx="7" cy="7" r="4.5" fill="currentColor" />}
      {status === "blind" && (
        <>
          <circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" strokeWidth="1.5" />
          <circle cx="7" cy="7" r="2" fill="currentColor" />
        </>
      )}
      {status === "unconfirmed" && (
        <circle
          cx="7"
          cy="7"
          r="5"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
          strokeDasharray="2.5 2"
        />
      )}
      {status === "unavailable" && (
        <>
          <circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" strokeWidth="1.5" />
          <line
            x1="3.4"
            y1="10.6"
            x2="10.6"
            y2="3.4"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
          />
        </>
      )}
    </svg>
  );
});

export const TocIcon = memo(function TocIcon({ size = 18, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <line x1="3.5" y1="5.5" x2="16.5" y2="5.5" />
      <line x1="6.5" y1="10" x2="16.5" y2="10" />
      <line x1="9" y1="14.5" x2="16.5" y2="14.5" />
    </svg>
  );
});

export const SearchIcon = memo(function SearchIcon({ size = 18, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <circle cx="8.75" cy="8.75" r="5.25" />
      <line x1="12.7" y1="12.7" x2="16.75" y2="16.75" />
    </svg>
  );
});

export const BookmarkIcon = memo(function BookmarkIcon({
  size = 18,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M5.5 3.5h9v13l-4.5-3-4.5 3z" />
    </svg>
  );
});

export const NoteIcon = memo(function NoteIcon({ size = 18, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M12.5 3.75l3.75 3.75-8.5 8.5H4v-3.75z" />
      <line x1="10.75" y1="5.5" x2="14.5" y2="9.25" />
    </svg>
  );
});

export const CopyIcon = memo(function CopyIcon({ size = 18, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <rect x="7" y="7" width="9" height="10" rx="1.5" />
      <path d="M13 7V4.5A1.5 1.5 0 0 0 11.5 3h-6A1.5 1.5 0 0 0 4 4.5v8A1.5 1.5 0 0 0 5.5 14H7" />
    </svg>
  );
});

export const FlagIcon = memo(function FlagIcon({ size = 18, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <line x1="4.5" y1="3.5" x2="4.5" y2="17" />
      <path d="M4.5 4h10.5l-2 3.25 2 3.25H4.5" />
    </svg>
  );
});

export const DisplayPrefsIcon = memo(function DisplayPrefsIcon({
  size = 18,
  className,
}: IconProps): ReactNode {
  return (
    <span
      className={className ? `sm-type-glyph ${className}` : "sm-type-glyph"}
      style={{ fontSize: `${String(Math.round(size * 0.84))}px` }}
      aria-hidden="true"
    >
      אa
    </span>
  );
});

export const SunIcon = memo(function SunIcon({ size = 18, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <circle cx="10" cy="10" r="3.5" />
      <line x1="10" y1="2.5" x2="10" y2="4.2" />
      <line x1="10" y1="15.8" x2="10" y2="17.5" />
      <line x1="2.5" y1="10" x2="4.2" y2="10" />
      <line x1="15.8" y1="10" x2="17.5" y2="10" />
      <line x1="4.7" y1="4.7" x2="5.9" y2="5.9" />
      <line x1="14.1" y1="14.1" x2="15.3" y2="15.3" />
      <line x1="15.3" y1="4.7" x2="14.1" y2="5.9" />
      <line x1="5.9" y1="14.1" x2="4.7" y2="15.3" />
    </svg>
  );
});

export const MoonIcon = memo(function MoonIcon({ size = 18, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M15.8 12.2A6 6 0 0 1 7.8 4.2a6.2 6.2 0 1 0 8 8z" />
    </svg>
  );
});

export const HalfMoonIcon = memo(function HalfMoonIcon({
  size = 18,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <circle cx="10" cy="10" r="6.25" />
      <path d="M10 3.75a6.25 6.25 0 0 1 0 12.5z" fill="currentColor" stroke="none" />
    </svg>
  );
});

export const PinBesideIcon = memo(function PinBesideIcon({
  size = 18,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <rect x="3" y="4" width="14" height="12" rx="1.5" />
      <line x1="10" y1="4" x2="10" y2="16" />
    </svg>
  );
});

export const ExternalLinkIcon = memo(function ExternalLinkIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M11 4h5v5" />
      <line x1="9" y1="11" x2="16" y2="4" />
      <path d="M15 11.5v3a1.5 1.5 0 0 1-1.5 1.5h-8A1.5 1.5 0 0 1 4 14.5v-8A1.5 1.5 0 0 1 5.5 5h3" />
    </svg>
  );
});

export const ChevronStartIcon = memo(function ChevronStartIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  const cls = ["icon-directional", className ?? ""].filter(Boolean).join(" ");
  return (
    <svg {...baseProps(size, cls)}>
      <polyline points="12,5 7,10 12,15" />
    </svg>
  );
});

export const ChevronEndIcon = memo(function ChevronEndIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  const cls = ["icon-directional", className ?? ""].filter(Boolean).join(" ");
  return (
    <svg {...baseProps(size, cls)}>
      <polyline points="8,5 13,10 8,15" />
    </svg>
  );
});

export const MoreIcon = memo(function MoreIcon({ size = 18, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <circle cx="5" cy="10" r="1" fill="currentColor" stroke="none" />
      <circle cx="10" cy="10" r="1" fill="currentColor" stroke="none" />
      <circle cx="15" cy="10" r="1" fill="currentColor" stroke="none" />
    </svg>
  );
});

export const CloseIcon = memo(function CloseIcon({ size = 16, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <line x1="5" y1="5" x2="15" y2="15" />
      <line x1="15" y1="5" x2="5" y2="15" />
    </svg>
  );
});

export const CheckIcon = memo(function CheckIcon({ size = 16, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <polyline points="4.5,10.5 8.25,14 15.5,6" />
    </svg>
  );
});

export const ReturnTrailIcon = memo(function ReturnTrailIcon({
  size = 14,
  className,
}: IconProps): ReactNode {
  const cls = ["icon-directional", className ?? ""].filter(Boolean).join(" ");
  return (
    <svg {...baseProps(size, cls)}>
      <polyline points="7,7 4,10 7,13" />
      <path d="M4.5 10H13a3 3 0 0 0 0-6h-1.5" />
    </svg>
  );
});

export const PrintIcon = memo(function PrintIcon({ size = 16, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M6 7V3.5h8V7" />
      <rect x="3.5" y="7" width="13" height="6.5" rx="1.5" />
      <path d="M6 11.5h8v5H6z" fill="var(--paper-1, #fff)" />
    </svg>
  );
});

export const DownloadIcon = memo(function DownloadIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <line x1="10" y1="3.5" x2="10" y2="12.5" />
      <polyline points="6.5,9.5 10,13 13.5,9.5" />
      <path d="M4 14.5v1.5a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1v-1.5" />
    </svg>
  );
});

export const UploadIcon = memo(function UploadIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <line x1="10" y1="13" x2="10" y2="4" />
      <polyline points="6.5,7 10,3.5 13.5,7" />
      <path d="M4 14.5v1.5a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1v-1.5" />
    </svg>
  );
});

export const TrashIcon = memo(function TrashIcon({ size = 16, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <line x1="4" y1="5.5" x2="16" y2="5.5" />
      <path d="M7.5 5.5V4h5v1.5" />
      <path d="M5.5 5.5l.75 10.5a1 1 0 0 0 1 .9h5.5a1 1 0 0 0 1-.9l.75-10.5" />
    </svg>
  );
});

export const HighlightIcon = memo(function HighlightIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M12.5 3.5l4 4-6.5 6.5H6l0-4z" />
      <line x1="4" y1="16.5" x2="15" y2="16.5" />
    </svg>
  );
});

export const FocusIcon = memo(function FocusIcon({ size = 16, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <polyline points="7,3.5 3.5,3.5 3.5,7" />
      <polyline points="13,3.5 16.5,3.5 16.5,7" />
      <polyline points="7,16.5 3.5,16.5 3.5,13" />
      <polyline points="13,16.5 16.5,16.5 16.5,13" />
    </svg>
  );
});

export const CompassIcon = memo(function CompassIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <circle cx="10" cy="10" r="6.5" />
      <polygon points="8.2,8.2 13.5,6.5 11.8,11.8 6.5,13.5" />
    </svg>
  );
});

export const WordLookupIcon = memo(function WordLookupIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M4 4.5h6.5a2 2 0 0 1 2 2v9a1.5 1.5 0 0 0-1.5-1.5H4z" />
      <circle cx="14.2" cy="12.2" r="2.6" />
      <line x1="16.1" y1="14.1" x2="18" y2="16" />
    </svg>
  );
});

export const ShareLayerIcon = memo(function ShareLayerIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <circle cx="14.5" cy="5" r="2" />
      <circle cx="5.5" cy="10" r="2" />
      <circle cx="14.5" cy="15" r="2" />
      <line x1="7.3" y1="9" x2="12.7" y2="6" />
      <line x1="7.3" y1="11" x2="12.7" y2="14" />
    </svg>
  );
});

export const ColumnsIcon = memo(function ColumnsIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <rect x="3" y="4" width="14" height="12" rx="1.5" />
      <line x1="8" y1="4" x2="8" y2="16" />
      <line x1="12.5" y1="4" x2="12.5" y2="16" />
    </svg>
  );
});

export const ArrowEndIcon = memo(function ArrowEndIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  const cls = ["icon-directional", className ?? ""].filter(Boolean).join(" ");
  return (
    <svg {...baseProps(size, cls)}>
      <line x1="3.5" y1="10" x2="16" y2="10" />
      <polyline points="11.5,5.5 16,10 11.5,14.5" />
    </svg>
  );
});

export const StudyDeskIcon = memo(function StudyDeskIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <rect x="2.75" y="3.75" width="14.5" height="12.5" rx="1.5" />
      <line x1="7.75" y1="3.75" x2="7.75" y2="16.25" />
      <path d="M7.75 3.75h-3.5a1.5 1.5 0 0 0-1.5 1.5v9.5a1.5 1.5 0 0 0 1.5 1.5h3.5z" fill="currentColor" fillOpacity="0.22" stroke="none" />
      <line x1="10.25" y1="7.25" x2="14.75" y2="7.25" />
      <line x1="10.25" y1="10" x2="14.75" y2="10" />
      <line x1="11.5" y1="12.75" x2="14.75" y2="12.75" />
    </svg>
  );
});

export const PinInlineIcon = memo(function PinInlineIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M7.25 3.75h5.5l-.75 4.25 2 2.25H6L8 8z" />
      <line x1="10" y1="10.25" x2="10" y2="16.5" />
    </svg>
  );
});

export const CollapsePanelIcon = memo(function CollapsePanelIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <rect x="2.75" y="3.75" width="14.5" height="12.5" rx="1.5" />
      <line x1="7.75" y1="3.75" x2="7.75" y2="16.25" />
      <polyline points="13,7.5 10.5,10 13,12.5" />
    </svg>
  );
});

export const WitnessesIcon = memo(function WitnessesIcon({
  size = 14,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M4.5 5.5A1.5 1.5 0 0 1 6 4h8a1.5 1.5 0 0 1 1.5 1.5v10l-5.5-2.5-5.5 2.5z" />
      <line x1="7.25" y1="7.25" x2="12.75" y2="7.25" />
      <line x1="7.25" y1="9.75" x2="11.25" y2="9.75" />
    </svg>
  );
});

export const ExpoundersIcon = memo(function ExpoundersIcon({
  size = 14,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M3.5 5.25c2.2-.8 4.4-.4 6.5.9 2.1-1.3 4.3-1.7 6.5-.9v9.5c-2.2-.8-4.4-.4-6.5.9-2.1-1.3-4.3-1.7-6.5-.9z" />
      <line x1="10" y1="6.15" x2="10" y2="15.65" />
    </svg>
  );
});

export const ParallelsIcon = memo(function ParallelsIcon({
  size = 14,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <rect x="3" y="4.5" width="6" height="11" rx="1" />
      <rect x="11" y="4.5" width="6" height="11" rx="1" />
      <line x1="9" y1="10" x2="11" y2="10" />
    </svg>
  );
});

export const InSeferIcon = memo(function InSeferIcon({
  size = 14,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <circle cx="5.5" cy="10" r="2" />
      <circle cx="14.5" cy="5.5" r="2" />
      <circle cx="14.5" cy="14.5" r="2" />
      <line x1="7.3" y1="9.1" x2="12.7" y2="6.4" />
      <line x1="7.3" y1="10.9" x2="12.7" y2="13.6" />
    </svg>
  );
});

export const VerifyShieldIcon = memo(function VerifyShieldIcon({
  size = 14,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M10 3l5.5 2.2v4.3c0 3.4-2.2 6.1-5.5 7.5-3.3-1.4-5.5-4.1-5.5-7.5V5.2z" />
      <polyline points="7.5,10 9.3,11.8 12.8,8.2" />
    </svg>
  );
});

export const DiffIcon = memo(function DiffIcon({ size = 16, className }: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <rect x="2.75" y="4" width="6" height="12" rx="1" />
      <rect x="11.25" y="4" width="6" height="12" rx="1" />
      <line x1="4.5" y1="8" x2="7" y2="8" />
      <line x1="5.75" y1="6.75" x2="5.75" y2="9.25" />
      <line x1="13" y1="8" x2="15.5" y2="8" />
      <line x1="4.5" y1="12" x2="7" y2="12" />
      <line x1="13" y1="12" x2="15.5" y2="12" />
    </svg>
  );
});

export const BlueprintIcon = memo(function BlueprintIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <rect x="3.5" y="4" width="4.5" height="4" rx="0.8" />
      <rect x="12" y="4" width="4.5" height="4" rx="0.8" />
      <rect x="7.75" y="12" width="4.5" height="4" rx="0.8" />
      <line x1="8" y1="6" x2="12" y2="6" />
      <line x1="14.25" y1="8" x2="10" y2="12" />
    </svg>
  );
});

export const LiturgyIcon = memo(function LiturgyIcon({
  size = 15,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M10 3.2c1.4 1.6 2 2.8 2 4.1a2 2 0 1 1-4 0c0-1.3.6-2.5 2-4.1z" />
      <line x1="10" y1="9.5" x2="10" y2="16.5" />
      <line x1="6.5" y1="16.5" x2="13.5" y2="16.5" />
      <path d="M5.5 11.5c0 1.8 2 2.8 4.5 2.8s4.5-1 4.5-2.8" />
    </svg>
  );
});

export const RiverIcon = memo(function RiverIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <path d="M3 6.5c3.5-2 5.5 2 9 0s3.5 1.5 5 .5" />
      <path d="M3 13.5c3.5-2 5.5 2 9 0s3.5 1.5 5 .5" />
      <circle cx="5.5" cy="10" r="1.4" />
      <circle cx="10" cy="10" r="1.4" />
      <circle cx="14.5" cy="10" r="1.4" />
    </svg>
  );
});

export const CorrespondenceIcon = memo(function CorrespondenceIcon({
  size = 16,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <rect x="3" y="4" width="4" height="4" rx="0.8" />
      <rect x="3" y="12" width="4" height="4" rx="0.8" />
      <rect x="13" y="4" width="4" height="4" rx="0.8" />
      <rect x="13" y="12" width="4" height="4" rx="0.8" />
      <path d="M7 6c2 0 4 0 6 0" />
      <path d="M7 14c2 0 4 0 6 0" />
    </svg>
  );
});

export const BrandLogo = memo(function BrandLogo({
  size = 38,
  className,
}: IconProps): ReactNode {
  const gradId = useId();
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 512 512"
      className={className ? `brand-logo-svg ${className}` : "brand-logo-svg"}
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stopColor="#1b365d" />
          <stop offset="100%" stopColor="#142947" />
        </linearGradient>
      </defs>
      <rect x="0" y="0" width="512" height="512" rx="84" fill={`url(#${gradId})`} />
      <rect
        x="20"
        y="20"
        width="472"
        height="472"
        rx="68"
        fill="none"
        stroke="#d9b872"
        strokeWidth="12"
      />
      <rect
        x="38"
        y="38"
        width="436"
        height="436"
        rx="52"
        fill="none"
        stroke="#9a6f1e"
        strokeWidth="4"
      />
      <path
        d="M414.00,215.69C414.00,222.74 412.71,229.14 410.14,234.88C407.74,242.36 403.29,252.01 396.77,263.82L372.89,307.29L317.73,307.29C310.04,284.61 306.20,268.23 306.20,258.17C306.20,250.37 308.24,240.97 312.31,229.96L311.78,229.96C301.55,229.96 296.44,223.66 296.44,211.08C296.44,206.76 297.49,203.11 299.60,200.11C302.07,196.62 306.16,194.73 311.88,194.45C311.88,199.51 313.26,202.21 316.02,202.56L322.11,203.31C326.11,204.23 328.80,205.58 330.18,207.39C331.57,209.19 332.26,212.14 332.26,216.23C332.26,220.85 331.58,225.43 330.20,229.96L324.88,229.96C322.51,236.75 321.32,243.70 321.32,250.83C321.32,258.39 324.02,267.27 329.41,277.48C330.58,279.76 331.68,280.91 332.72,280.91C341.61,257.93 347.36,240.95 349.96,229.96C341.17,229.96 336.77,223.66 336.77,211.08C336.77,206.76 337.82,203.11 339.93,200.11C342.31,196.62 346.41,194.73 352.22,194.45C352.22,199.51 353.59,202.21 356.35,202.56L362.22,203.28C366.35,203.80 369.11,205.06 370.51,207.05C371.90,209.05 372.60,212.11 372.60,216.23C372.60,221.71 370.93,226.28 367.59,229.96L362.38,229.96C359.49,242.26 353.71,259.35 345.03,281.23C346.25,281.30 347.41,281.27 348.52,281.12C363.48,281.05 375.18,274.12 383.62,260.32C389.57,250.45 392.55,241.36 392.55,233.06C392.55,230.98 392.55,229.94 392.55,229.96L391.90,229.96C381.68,229.96 376.56,223.66 376.56,211.08C376.56,206.76 377.62,203.11 379.72,200.11C382.11,196.62 386.17,194.73 391.90,194.45C391.90,199.51 393.17,202.20 395.70,202.52L402.45,203.34C406.36,203.86 409.08,204.75 410.61,206.00C412.87,207.89 414.00,211.11 414.00,215.69ZM276.49,206.47C276.49,208.60 275.29,211.88 272.89,216.29L255.79,240.96C251.87,246.64 248.72,249.48 246.35,249.48C243.56,249.48 242.16,248.05 242.16,245.19C242.16,244.04 242.99,241.75 244.63,238.32L254.02,206.14C255.84,200.14 259.72,197.13 265.65,197.13C272.88,197.13 276.49,200.25 276.49,206.47ZM243.45,206.47C243.45,208.57 242.26,211.88 239.88,216.40L222.86,240.96C218.86,246.64 215.68,249.48 213.31,249.48C210.59,249.48 209.23,248.05 209.23,245.19C209.23,244.00 210.23,240.28 212.23,234.03L220.39,210.44C222.71,201.57 226.82,197.13 232.72,197.13C239.87,197.13 243.45,200.25 243.45,206.47ZM191.64,250.02C191.64,266.87 186.95,285.96 177.58,307.29L123.85,307.29L132.39,279.73L156.14,279.73C162.30,279.73 167.00,279.25 170.22,278.29C173.42,274.12 175.02,268.11 175.02,260.27C175.02,252.48 172.40,245.95 167.18,240.67C161.96,235.39 155.53,232.75 147.89,232.75C136.19,232.75 127.40,239.67 121.52,253.51C117.35,263.28 115.27,273.59 115.27,284.45C115.27,289.67 115.66,294.51 116.45,298.96L99.86,309.98C98.62,304.65 98.00,299.08 98.00,293.26C98.00,270.40 105.83,249.47 121.49,230.47L121.49,229.83C121.59,229.94 118.37,229.29 111.85,227.89C103.26,225.99 98.97,220.19 98.97,210.49C98.97,201.29 104.15,195.81 114.52,194.02C113.95,199.40 114.48,202.20 116.12,202.42L125.13,203.71C132.29,204.76 135.86,209.07 135.86,216.66L135.86,221.75L135.84,222.13C138.61,220.98 144.94,213.50 154.83,199.71C179.37,209.43 191.64,226.20 191.64,250.02Z"
        fill="#fffdf9"
        fillRule="evenodd"
      />
    </svg>
  );
});

export const DisputationIcon = memo(function DisputationIcon({
  size = 15,
  className,
}: IconProps): ReactNode {
  return (
    <svg {...baseProps(size, className)}>
      <line x1="10" y1="4" x2="10" y2="16" />
      <line x1="4.5" y1="7" x2="15.5" y2="7" />
      <path d="M4.5 7l-1.8 4.2h3.6z" />
      <path d="M15.5 7l-1.8 4.2h3.6z" />
      <line x1="7.2" y1="16" x2="12.8" y2="16" />
    </svg>
  );
});

export const GitHubIcon = memo(function GitHubIcon({
  size = 17,
  className,
}: IconProps): ReactNode {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="currentColor"
      className={className ? `sm-icon ${className}` : "sm-icon"}
      aria-hidden="true"
    >
      <path d="M12 .5C5.65.5.5 5.65.5 12c0 5.08 3.29 9.39 7.86 10.91.58.11.79-.25.79-.55 0-.27-.01-1.17-.02-2.13-3.2.7-3.87-1.36-3.87-1.36-.52-1.33-1.28-1.68-1.28-1.68-1.04-.71.08-.7.08-.7 1.15.08 1.76 1.18 1.76 1.18 1.03 1.76 2.69 1.25 3.35.96.1-.74.4-1.25.73-1.54-2.55-.29-5.24-1.28-5.24-5.68 0-1.25.45-2.28 1.18-3.08-.12-.29-.51-1.46.11-3.04 0 0 .96-.31 3.16 1.18a10.9 10.9 0 0 1 5.76 0c2.2-1.49 3.16-1.18 3.16-1.18.62 1.58.23 2.75.11 3.04.73.8 1.18 1.83 1.18 3.08 0 4.41-2.69 5.39-5.26 5.67.41.36.78 1.06.78 2.14 0 1.54-.01 2.79-.01 3.17 0 .31.21.67.8.55A11.51 11.51 0 0 0 23.5 12C23.5 5.65 18.35.5 12 .5Z" />
    </svg>
  );
});

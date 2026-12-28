import type { Citation } from "../types/corpus.ts";
import { isSourceTextUnavailable } from "./format.ts";

export type SealStatus = "deterministic" | "blind" | "unconfirmed" | "unavailable";

export function getCitationSealStatus(cit: Citation): SealStatus {
  if (isSourceTextUnavailable(cit)) return "unavailable";
  if (
    cit.verification?.status === "unconfirmed" ||
    cit.verification?.status === "unconfirmed_marked_circle"
  ) {
    return "unconfirmed";
  }
  if (cit.verification?.method === "deterministic_ngram") return "deterministic";
  return "blind";
}

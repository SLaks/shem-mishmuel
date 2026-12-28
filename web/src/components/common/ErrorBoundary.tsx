import { Component, type ReactNode } from "react";
import type { UiLang } from "../../types/corpus.ts";
import styles from "./ErrorBoundary.module.css";

export interface ErrorBoundaryProps {
  readonly children: ReactNode;
  readonly uiLang: UiLang;
  readonly resetKey?: string | undefined;
  readonly sectionLabel?: string | undefined;
}

interface ErrorBoundaryState {
  readonly hasError: boolean;
  readonly errorMessage: string;
  readonly prevResetKey: string | undefined;
}

/**
 * View-scoped React error boundary isolating transient render faults in individual
 * workspace panels (`SeferReader`, `TopicsView`, `SourcesView`, `ThemesView`) so the
 * top navigation bar, TOC sidebar, and sibling tabs remain interactive.
 */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  public override state: ErrorBoundaryState = {
    hasError: false,
    errorMessage: "",
    prevResetKey: this.props.resetKey,
  };

  public static getDerivedStateFromProps(
    nextProps: ErrorBoundaryProps,
    prevState: ErrorBoundaryState,
  ): Partial<ErrorBoundaryState> | null {
    if (nextProps.resetKey !== prevState.prevResetKey) {
      return {
        hasError: false,
        errorMessage: "",
        prevResetKey: nextProps.resetKey,
      };
    }
    return null;
  }

  public static getDerivedStateFromError(error: unknown): Partial<ErrorBoundaryState> {
    const msg =
      error instanceof Error
        ? error.message
        : typeof error === "string"
          ? error
          : "";
    return {
      hasError: true,
      errorMessage: msg,
    };
  }

  private readonly handleRetry = (): void => {
    this.setState({ hasError: false, errorMessage: "" });
  };

  public override render(): ReactNode {
    if (!this.state.hasError) {
      return this.props.children;
    }
    const isEn = this.props.uiLang === "en";
    const sectionPrefix = this.props.sectionLabel ? `${this.props.sectionLabel}: ` : "";
    const heading = isEn
      ? `${sectionPrefix}Unable to display this view`
      : `${sectionPrefix}לא ניתן להציג תצוגה זו כעת`;
    const retryLabel = isEn ? "Try again" : "נסה שוב";
    const fallbackDetail = isEn
      ? "Switch tabs or reload the selection to continue studying."
      : "ניתן לעבור לתצוגה אחרת או לנסות לטעון מחדש.";

    return (
      <div
        className={styles["fallbackCard"] ?? ""}
        role="alert"
        dir={isEn ? "ltr" : "rtl"}
      >
        <p className={styles["heading"] ?? ""}>{heading}</p>
        <p className={styles["detail"] ?? ""}>
          {this.state.errorMessage || fallbackDetail}
        </p>
        <button
          type="button"
          className={styles["retryBtn"] ?? ""}
          onClick={this.handleRetry}
        >
          {retryLabel}
        </button>
      </div>
    );
  }
}

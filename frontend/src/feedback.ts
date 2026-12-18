import { ApiError } from "./api";

export const feedbackCategories = ["bug", "suggestion", "question"] as const;
export const feedbackStatuses = ["new", "review", "planned", "done"] as const;
export type FeedbackCategory = typeof feedbackCategories[number];
export type FeedbackStatus = typeof feedbackStatuses[number];

export type FeedbackBlock = { type: "text"; text: string } | { type: "image"; position: number };
export interface FeedbackSummary {
  id: number;
  number: string;
  category: FeedbackCategory;
  status: FeedbackStatus;
  author: string;
  area: string;
  reference: string;
  summary: string;
  created_at: string;
  updated_at: string;
}

export interface FeedbackDetail extends FeedbackSummary {
  blocks: FeedbackBlock[];
  comments: { id: number; author: string; text: string; created_at: string }[];
}

export function feedbackError(error: unknown, tr: (key: string) => string): string {
  if (error instanceof ApiError) {
    try {
      const { code } = JSON.parse(error.detail);
      if (code) {
        const key = `feedback.error.${code}`;
        if (tr(key) !== key) return tr(key);
      }
    } catch {
      // The response can also contain a plain text message.
    }
  }
  return tr("feedback.error.request");
}

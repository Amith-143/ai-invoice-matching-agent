export type UserRole = "Uploader" | "Receiver" | "Reviewer" | "Admin";

export const INVOICE_STATUSES = [
  "Uploaded",
  "Extracting",
  "Extraction Failed",
  "Needs Review",
  "Flagged",
  "Matched",
  "Approved",
  "Rejected",
  "Duplicate",
] as const;

export type InvoiceStatus = (typeof INVOICE_STATUSES)[number];

export type FindingSeverity = "Blocker" | "Warning" | "Info";

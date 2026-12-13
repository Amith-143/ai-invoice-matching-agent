export type InvoiceStatus =
  | "Uploaded"
  | "Extracting"
  | "Extraction Failed"
  | "Needs Review"
  | "Flagged"
  | "Matched"
  | "Approved"
  | "Rejected"
  | "Duplicate";

export type FindingSeverity = "Blocker" | "Warning" | "Info";

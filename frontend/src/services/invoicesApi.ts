import { apiClient, type UploadRequestOptions } from "./apiClient";
import type {
  ApplyCorrectionsPayload,
  CorrectionResponse,
  CreateOverridePayload,
  DecisionResponse,
  InvoiceDetail,
  InvoiceEvidenceResponse,
  InvoiceExtractionStatusResponse,
  InvoiceListParams,
  InvoiceListResponse,
  InvoiceUploadResponse,
  MatchingRunsResponse,
  OverrideResponse,
  ReprocessPayload,
  ReprocessResponse,
} from "@/types/invoice";

function buildInvoiceListQuery(params: InvoiceListParams): string {
  const qs = new URLSearchParams();
  if (params.status) {
    qs.set("status", params.status);
  }
  if (params.date_from) {
    qs.set("date_from", params.date_from);
  }
  if (params.date_to) {
    qs.set("date_to", params.date_to);
  }
  if (params.invoice_number?.trim()) {
    qs.set("invoice_number", params.invoice_number.trim());
  }
  if (params.vendor_id !== undefined && Number.isInteger(params.vendor_id) && params.vendor_id >= 1) {
    qs.set("vendor_id", String(params.vendor_id));
  }
  if (params.page !== undefined) {
    qs.set("page", String(params.page));
  }
  if (params.page_size !== undefined) {
    qs.set("page_size", String(params.page_size));
  }
  const encoded = qs.toString();
  return encoded ? `/invoices?${encoded}` : "/invoices";
}

export const invoicesApi = {
  listInvoices(
    params: InvoiceListParams = {},
    signal?: AbortSignal,
  ): Promise<InvoiceListResponse> {
    return apiClient.get<InvoiceListResponse>(buildInvoiceListQuery(params), {
      signal,
    });
  },

  uploadInvoicePdf(
    file: File,
    options?: Pick<
      UploadRequestOptions,
      "onUploadProgress" | "onTransferComplete" | "signal"
    >,
  ): Promise<{ data: InvoiceUploadResponse; status: number }> {
    const formData = new FormData();
    formData.append("file", file);
    return apiClient.upload<InvoiceUploadResponse>(
      "/invoices/upload",
      formData,
      options,
    );
  },

  getInvoiceDetail(invoiceId: number, signal?: AbortSignal): Promise<InvoiceDetail> {
    return apiClient.get<InvoiceDetail>(`/invoices/${invoiceId}`, { signal });
  },

  getInvoiceEvidence(
    invoiceId: number,
    signal?: AbortSignal,
  ): Promise<InvoiceEvidenceResponse> {
    return apiClient.get<InvoiceEvidenceResponse>(
      `/invoices/${invoiceId}/evidence`,
      { signal },
    );
  },

  getExtractionStatus(
    invoiceId: number,
    signal?: AbortSignal,
  ): Promise<InvoiceExtractionStatusResponse> {
    return apiClient.get<InvoiceExtractionStatusResponse>(
      `/invoices/${invoiceId}/extraction-status`,
      { signal },
    );
  },

  getMatchingRuns(
    invoiceId: number,
    signal?: AbortSignal,
  ): Promise<MatchingRunsResponse> {
    return apiClient.get<MatchingRunsResponse>(
      `/invoices/${invoiceId}/matching-runs`,
      { signal },
    );
  },

  applyCorrections(
    invoiceId: number,
    payload: ApplyCorrectionsPayload,
  ): Promise<CorrectionResponse> {
    return apiClient.post<CorrectionResponse>(
      `/invoices/${invoiceId}/corrections`,
      payload,
    );
  },

  reprocessInvoice(
    invoiceId: number,
    payload: ReprocessPayload,
  ): Promise<ReprocessResponse> {
    return apiClient.post<ReprocessResponse>(
      `/invoices/${invoiceId}/reprocess`,
      payload,
    );
  },

  createOverride(
    invoiceId: number,
    payload: CreateOverridePayload,
  ): Promise<OverrideResponse> {
    return apiClient.post<OverrideResponse>(
      `/invoices/${invoiceId}/overrides`,
      payload,
    );
  },

  approveInvoice(
    invoiceId: number,
    comment?: string | null,
  ): Promise<DecisionResponse> {
    return apiClient.post<DecisionResponse>(
      `/invoices/${invoiceId}/approve`,
      comment?.trim() ? { comment: comment.trim() } : {},
    );
  },

  rejectInvoice(
    invoiceId: number,
    reason: string,
  ): Promise<DecisionResponse> {
    return apiClient.post<DecisionResponse>(
      `/invoices/${invoiceId}/reject`,
      { reason },
    );
  },

  getPdfUrl(invoiceId: number, page = 1, zoom = 100): string {
    return `/api/v1/invoices/${invoiceId}/pdf#page=${Math.max(1, page)}&zoom=${zoom}`;
  },
};

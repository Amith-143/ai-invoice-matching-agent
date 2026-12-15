import { apiClient } from "./apiClient";
import type { AuditListParams, AuditLogListResponse } from "@/types/invoice";

function buildAuditQuery(params: AuditListParams): string {
  const qs = new URLSearchParams();
  if (params.invoice_id !== undefined && Number.isInteger(params.invoice_id) && params.invoice_id >= 1) {
    qs.set("invoice_id", String(params.invoice_id));
  }
  if (params.action?.trim()) {
    qs.set("action", params.action.trim());
  }
  if (params.page !== undefined) {
    qs.set("page", String(params.page));
  }
  if (params.page_size !== undefined) {
    qs.set("page_size", String(params.page_size));
  }
  const encoded = qs.toString();
  return encoded ? `/audit?${encoded}` : "/audit";
}

export const auditApi = {
  listGlobalAuditEvents(
    params: AuditListParams = {},
    signal?: AbortSignal,
  ): Promise<AuditLogListResponse> {
    return apiClient.get<AuditLogListResponse>(buildAuditQuery(params), {
      signal,
    });
  },
};

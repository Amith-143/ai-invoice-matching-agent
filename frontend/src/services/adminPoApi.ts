import { apiClient } from "./apiClient";
import type {
  AdminAssignReceiverRequest,
  AdminPoCreateRequest,
  AdminPoDetailResponse,
  AdminPoListResponse,
  CreateVendorRequest,
  VendorListResponse,
  VendorSummary,
} from "@/types/adminPo";

export const adminPoApi = {
  listVendors(signal?: AbortSignal): Promise<VendorListResponse> {
    return apiClient.get<VendorListResponse>("/admin/vendors", { signal });
  },

  createVendor(payload: CreateVendorRequest): Promise<VendorSummary> {
    return apiClient.post<VendorSummary>("/admin/vendors", payload);
  },

  listPurchaseOrders(signal?: AbortSignal): Promise<AdminPoListResponse> {
    return apiClient.get<AdminPoListResponse>("/admin/purchase-orders", {
      signal,
    });
  },

  getPurchaseOrderDetail(
    poId: number,
    signal?: AbortSignal,
  ): Promise<AdminPoDetailResponse> {
    return apiClient.get<AdminPoDetailResponse>(
      `/admin/purchase-orders/${poId}`,
      { signal },
    );
  },

  createPurchaseOrder(
    payload: AdminPoCreateRequest,
  ): Promise<AdminPoDetailResponse> {
    return apiClient.post<AdminPoDetailResponse>(
      "/admin/purchase-orders",
      payload,
    );
  },

  assignReceiver(
    poId: number,
    payload: AdminAssignReceiverRequest,
  ): Promise<AdminPoDetailResponse> {
    return apiClient.patch<AdminPoDetailResponse>(
      `/admin/purchase-orders/${poId}/assign-receiver`,
      payload,
    );
  },

  updatePoStatus(
    poId: number,
    status: "open" | "partially_billed" | "closed" | "cancelled",
  ): Promise<AdminPoDetailResponse> {
    return apiClient.patch<AdminPoDetailResponse>(
      `/admin/purchase-orders/${poId}/status`,
      { status },
    );
  },
};

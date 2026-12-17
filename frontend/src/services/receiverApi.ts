import { apiClient } from "./apiClient";
import type {
  CreateGrnRequest,
  GrnDetailDto,
  GrnListResponse,
  ReceiverPoDetailResponse,
  ReceiverPoListResponse,
} from "@/types/receiver";

export const receiverApi = {
  listPurchaseOrders(signal?: AbortSignal): Promise<ReceiverPoListResponse> {
    return apiClient.get<ReceiverPoListResponse>("/receiver/purchase-orders", {
      signal,
    });
  },

  getPurchaseOrderDetail(
    poId: number,
    signal?: AbortSignal,
  ): Promise<ReceiverPoDetailResponse> {
    return apiClient.get<ReceiverPoDetailResponse>(
      `/receiver/purchase-orders/${poId}`,
      { signal },
    );
  },

  listGrns(signal?: AbortSignal): Promise<GrnListResponse> {
    return apiClient.get<GrnListResponse>("/receiver/grns", { signal });
  },

  getGrnDetail(grnId: number, signal?: AbortSignal): Promise<GrnDetailDto> {
    return apiClient.get<GrnDetailDto>(`/receiver/grns/${grnId}`, { signal });
  },

  createGrn(payload: CreateGrnRequest): Promise<GrnDetailDto> {
    return apiClient.post<GrnDetailDto>("/receiver/grns", payload);
  },
};

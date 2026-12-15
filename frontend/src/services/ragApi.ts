import { apiClient } from "./apiClient";
import type {
    DocumentListResponse,
    RagHealthResponse,
    RagQueryRequest,
    RagQueryResponse,
} from "@/types/rag";

export const ragApi = {
    getHealth(signal?: AbortSignal): Promise<RagHealthResponse> {
        return apiClient.get<RagHealthResponse>("/rag/health", { signal });
    },

    listDocuments(includeOutdated = false, signal?: AbortSignal): Promise<DocumentListResponse> {
        const query = includeOutdated ? "?include_outdated=true" : "";
        return apiClient.get<DocumentListResponse>(`/rag/documents${query}`, { signal });
    },

    queryKnowledge(payload: RagQueryRequest, signal?: AbortSignal): Promise<RagQueryResponse> {
        return apiClient.post<RagQueryResponse>("/rag/query", payload, { signal });
    },
};

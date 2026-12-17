import type { ApiErrorEnvelope } from "@/types/auth";

const API_PREFIX = "/api/v1";
const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

interface ApiAuthBridge {
  getCsrfToken: () => string | null;
  refreshCsrfToken: () => Promise<string | null>;
  onUnauthorized: () => void;
}

let authBridge: ApiAuthBridge = {
  getCsrfToken: () => null,
  refreshCsrfToken: async () => null,
  onUnauthorized: () => {},
};

export function configureApiAuth(bridge: ApiAuthBridge): void {
  authBridge = bridge;
}

export class ApiError extends Error {
  readonly status: number;
  readonly errorCode: string;
  readonly details?: Record<string, unknown> | unknown[] | null;
  readonly isNetworkError: boolean;

  constructor(params: {
    status: number;
    errorCode: string;
    message: string;
    details?: Record<string, unknown> | unknown[] | null;
    isNetworkError?: boolean;
  }) {
    super(params.message);
    this.name = "ApiError";
    this.status = params.status;
    this.errorCode = params.errorCode;
    this.details = params.details;
    this.isNetworkError = Boolean(params.isNetworkError);
  }
}

interface ApiRequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  skipCsrf?: boolean;
  skipAuthHandling?: boolean;
  retryOnCsrf?: boolean;
}

function resolveApiPath(path: string): string {
  if (path.startsWith("http://") || path.startsWith("https://")) {
    throw new Error("ApiClient accepts relative API paths only.");
  }
  const normalized = path.startsWith("/") ? path : `/${path}`;
  if (normalized === API_PREFIX || normalized.startsWith(`${API_PREFIX}/`)) {
    return normalized;
  }
  return `${API_PREFIX}${normalized}`;
}

function isErrorEnvelope(value: unknown): value is ApiErrorEnvelope {
  if (!value || typeof value !== "object") {
    return false;
  }
  const record = value as Record<string, unknown>;
  return typeof record.error_code === "string" && typeof record.message === "string";
}

function buildApiErrorFromText(
  status: number,
  statusText: string,
  text: string,
): ApiError {
  let payload: unknown = null;
  try {
    payload = text ? JSON.parse(text) : null;
  } catch {
    payload = null;
  }

  if (isErrorEnvelope(payload)) {
    return new ApiError({
      status,
      errorCode: payload.error_code,
      message: payload.message,
      details: payload.details ?? null,
    });
  }

  return new ApiError({
    status,
    errorCode: `HTTP_${status}`,
    message: statusText || `Request failed with status ${status}.`,
  });
}

function parseJsonText<T>(text: string, status: number): T {
  if (!text) {
    return undefined as T;
  }
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new ApiError({
      status,
      errorCode: "INVALID_RESPONSE",
      message: "Server returned malformed JSON.",
    });
  }
}

async function parseErrorResponse(response: Response): Promise<ApiError> {
  const text = await response.text().catch(() => "");
  return buildApiErrorFromText(response.status, response.statusText, text);
}

async function parseSuccessResponse<T>(response: Response): Promise<T> {
  if (response.status === 204) {
    return undefined as T;
  }
  const text = await response.text();
  return parseJsonText<T>(text, response.status);
}

interface AuthRetryFlags {
  skipCsrf?: boolean;
  skipAuthHandling?: boolean;
  retryOnCsrf?: boolean;
}

async function withAuthRetry<T>(
  operation: () => Promise<T>,
  flags: AuthRetryFlags & { isMutation: boolean },
  csrfAttempt = 0,
): Promise<T> {
  try {
    return await operation();
  } catch (err) {
    if (
      err instanceof ApiError &&
      err.status === 403 &&
      err.errorCode === "CSRF_INVALID" &&
      flags.isMutation &&
      !flags.skipCsrf &&
      flags.retryOnCsrf !== false &&
      csrfAttempt === 0
    ) {
      const refreshedToken = await authBridge.refreshCsrfToken();
      if (refreshedToken) {
        return withAuthRetry(operation, flags, 1);
      }
    }
    if (err instanceof ApiError && err.status === 401 && !flags.skipAuthHandling) {
      authBridge.onUnauthorized();
    }
    throw err;
  }
}

async function sendFetchRequest<T>(
  path: string,
  options: ApiRequestOptions,
): Promise<T> {
  const method = (options.method ?? "GET").toUpperCase();
  const isMutation = MUTATING_METHODS.has(method);
  const headers = new Headers(options.headers);

  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }

  let preparedBody: BodyInit | undefined;
  if (options.body !== undefined && options.body !== null) {
    if (options.body instanceof FormData) {
      // Let the browser generate the multipart boundary automatically.
      headers.delete("Content-Type");
      preparedBody = options.body;
    } else {
      if (!headers.has("Content-Type")) {
        headers.set("Content-Type", "application/json");
      }
      preparedBody = JSON.stringify(options.body);
    }
  }

  if (isMutation && !options.skipCsrf) {
    const csrfToken = authBridge.getCsrfToken();
    if (csrfToken) {
      headers.set("X-CSRF-Token", csrfToken);
    }
  }

  const resolvedUrl = resolveApiPath(path);

  let response: Response;
  try {
    response = await fetch(resolvedUrl, {
      method,
      headers,
      body: preparedBody,
      credentials: "include",
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      throw error;
    }
    throw new ApiError({
      status: 0,
      errorCode: "NETWORK_ERROR",
      message: "Unable to reach the server. Check that the local backend is running.",
      isNetworkError: true,
    });
  }

  if (response.ok) {
    return parseSuccessResponse<T>(response);
  }
  throw await parseErrorResponse(response);
}

function executeRequest<T>(
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  const method = (options.method ?? "GET").toUpperCase();
  return withAuthRetry(() => sendFetchRequest<T>(path, options), {
    isMutation: MUTATING_METHODS.has(method),
    skipCsrf: options.skipCsrf,
    skipAuthHandling: options.skipAuthHandling,
    retryOnCsrf: options.retryOnCsrf,
  });
}

export interface UploadRequestOptions {
  signal?: AbortSignal;
  onUploadProgress?: (percent: number) => void;
  onTransferComplete?: () => void;
}

function sendXhrUpload<T>(
  resolvedUrl: string,
  formData: FormData,
  options: UploadRequestOptions,
): Promise<{ data: T; status: number }> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", resolvedUrl, true);
    xhr.withCredentials = true;
    xhr.setRequestHeader("Accept", "application/json");

    const csrfToken = authBridge.getCsrfToken();
    if (csrfToken) {
      xhr.setRequestHeader("X-CSRF-Token", csrfToken);
    }

    const handleAbort = () => {
      xhr.abort();
    };
    if (options.signal) {
      if (options.signal.aborted) {
        reject(new DOMException("Aborted", "AbortError"));
        return;
      }
      options.signal.addEventListener("abort", handleAbort, { once: true });
    }

    if (xhr.upload) {
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable && event.total > 0) {
          options.onUploadProgress?.(
            Math.min(100, Math.round((event.loaded / event.total) * 100)),
          );
        }
      };
      xhr.upload.onload = () => {
        options.onUploadProgress?.(100);
        options.onTransferComplete?.();
      };
    }

    const cleanup = () => {
      options.signal?.removeEventListener("abort", handleAbort);
    };

    xhr.onabort = () => {
      cleanup();
      reject(new DOMException("Aborted", "AbortError"));
    };

    xhr.onerror = () => {
      cleanup();
      reject(
        new ApiError({
          status: 0,
          errorCode: "NETWORK_ERROR",
          message: "Unable to reach the server. Check that the local backend is running.",
          isNetworkError: true,
        }),
      );
    };

    xhr.onload = () => {
      cleanup();
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve({
            data: parseJsonText<T>(xhr.responseText, xhr.status),
            status: xhr.status,
          });
        } catch (err) {
          reject(err);
        }
        return;
      }
      reject(buildApiErrorFromText(xhr.status, xhr.statusText, xhr.responseText));
    };

    xhr.send(formData);
  });
}

function executeUpload<T>(
  path: string,
  formData: FormData,
  options: UploadRequestOptions = {},
): Promise<{ data: T; status: number }> {
  const resolvedUrl = resolveApiPath(path);
  return withAuthRetry(() => sendXhrUpload<T>(resolvedUrl, formData, options), {
    isMutation: true,
  });
}

export const apiClient = {
  get: <T>(path: string, options?: Omit<ApiRequestOptions, "method" | "body">) =>
    executeRequest<T>(path, { ...options, method: "GET" }),
  post: <T>(path: string, body?: unknown, options?: Omit<ApiRequestOptions, "method" | "body">) =>
    executeRequest<T>(path, { ...options, method: "POST", body }),
  patch: <T>(path: string, body?: unknown, options?: Omit<ApiRequestOptions, "method" | "body">) =>
    executeRequest<T>(path, { ...options, method: "PATCH", body }),
  upload: <T>(path: string, formData: FormData, options?: UploadRequestOptions) =>
    executeUpload<T>(path, formData, options),
};

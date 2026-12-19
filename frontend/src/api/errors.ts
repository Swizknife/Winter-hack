import type { ApiErrorBody } from "./types";

export class ApiError extends Error {
  code: string;
  retryable: boolean;
  details?: Record<string, unknown>;
  requestId?: string;
  status: number;
  constructor(init: { code: string; message: string; retryable: boolean; details?: Record<string, unknown>; requestId?: string; status: number }) {
    super(init.message);
    this.name = "ApiError";
    this.code = init.code;
    this.retryable = init.retryable;
    this.details = init.details;
    this.requestId = init.requestId;
    this.status = init.status;
  }
}

export function isApiErrorBody(value: unknown): value is ApiErrorBody {
  if (!value || typeof value !== "object") return false;
  const e = (value as { error?: unknown }).error;
  if (!e || typeof e !== "object") return false;
  const err = e as Record<string, unknown>;
  return typeof err.code === "string" && typeof err.message === "string" && typeof err.retryable === "boolean";
}

export async function parseApiError(response: Response): Promise<ApiError> {
  let body: unknown = null;
  try { body = await response.json(); } catch { /* non-json */ }
  if (isApiErrorBody(body)) {
    return new ApiError({ ...body.error, status: response.status });
  }
  return new ApiError({
    code: response.status === 404 ? "not_found" : "internal_error",
    message: response.statusText || "Request failed",
    retryable: response.status >= 500,
    status: response.status,
  });
}

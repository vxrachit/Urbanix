import type {
  AdminPothole,
  AdminUser,
  AdminUserCreate,
  AdminUserUpdate,
  AuthUser,
  DetectionResponse,
  DetectorHealthResponse,
  HealthStatus,
  NearbyReportsResponse,
  PotholeStatusUpdateResponse,
  PipelineProcessResponse,
  PipelineStreamEvent,
  ReportAssociationResponse,
  ReportCreatePayload,
  ReportItem,
  SystemStats,
  TokenResponse,
  UserReportHistoryResponse,
  VideoSurveyResponse,
} from "./types";

const PROXY_BASE = "/api/proxy";
const TOKEN_STORAGE_KEY = "urbanix_admin_token";

export class ApiError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (typeof window === "undefined") return;
  if (token) {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export function proxyAssetUrl(relativeOrAbsoluteUrl: string | null | undefined): string | null {
  if (!relativeOrAbsoluteUrl) return null;
  if (relativeOrAbsoluteUrl.startsWith("/api/")) {
    return `${PROXY_BASE}${relativeOrAbsoluteUrl}`;
  }
  return relativeOrAbsoluteUrl;
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  tokenOverride?: string | null
): Promise<T> {
  const token = tokenOverride !== undefined ? tokenOverride : getStoredToken();
  const headers = new Headers(options.headers);

  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${PROXY_BASE}${path}`, {
    ...options,
    headers,
  });

  const contentType = res.headers.get("content-type") || "";
  const isJson = contentType.includes("application/json");

  if (!res.ok) {
    let detail = `HTTP ${res.status} ${res.statusText}`;
    if (isJson) {
      try {
        const errData = (await res.json()) as { detail?: unknown; message?: string };
        if (typeof errData.detail === "string") {
          detail = errData.detail;
        } else if (Array.isArray(errData.detail)) {
          detail = errData.detail
            .map((d: { msg?: string; loc?: unknown[] }) => d.msg || JSON.stringify(d))
            .join("; ");
        } else if (errData.message) {
          detail = errData.message;
        }
      } catch {
        // ignore JSON parse failure on error body
      }
    } else {
      const text = await res.text().catch(() => "");
      if (text) detail = text.slice(0, 300);
    }
    throw new ApiError(res.status, detail);
  }

  if (res.status === 204) {
    return undefined as T;
  }

  return (await res.json()) as T;
}

export const urbanixApi = {
  // Public Health
  getHealth: () => request<HealthStatus>("/health", { method: "GET" }, null),
  getDetectorHealth: () =>
    request<DetectorHealthResponse>("/api/v1/detect/health", { method: "GET" }, null),

  // Authentication
  adminLogin: (email: string, password: string) =>
    request<TokenResponse>(
      "/api/v1/admin/login",
      {
        method: "POST",
        body: JSON.stringify({ email, password }),
      },
      null
    ),

  userLogin: (email: string, password: string) =>
    request<TokenResponse>(
      "/api/v1/auth/login",
      {
        method: "POST",
        body: JSON.stringify({ email, password }),
      },
      null
    ),

  getAdminMe: (token?: string) =>
    request<AuthUser>("/api/v1/admin/me", { method: "GET" }, token),

  getAuthMe: (token?: string) =>
    request<AuthUser>("/api/v1/auth/me", { method: "GET" }, token),

  // Admin Analytics & RBAC
  getSystemStats: () => request<SystemStats>("/api/v1/admin/stats"),

  listAdmins: () => request<AdminUser[]>("/api/v1/admin/admins"),

  createAdmin: (payload: AdminUserCreate) =>
    request<AdminUser>("/api/v1/admin/admins", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateAdmin: (adminId: string, payload: AdminUserUpdate) =>
    request<AdminUser>(`/api/v1/admin/admins/${encodeURIComponent(adminId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteAdmin: (adminId: string) =>
    request<{ message: string }>(`/api/v1/admin/admins/${encodeURIComponent(adminId)}`, {
      method: "DELETE",
    }),

  // Pothole Issue Monitoring
  listPotholes: (params: { skip?: number; limit?: number; include_merged?: boolean } = {}) => {
    const sp = new URLSearchParams();
    if (params.skip !== undefined) sp.set("skip", String(params.skip));
    if (params.limit !== undefined) sp.set("limit", String(params.limit));
    if (params.include_merged !== undefined) sp.set("include_merged", String(params.include_merged));
    const qs = sp.toString();
    return request<AdminPothole[]>(`/api/v1/admin/potholes${qs ? `?${qs}` : ""}`);
  },

  updatePotholeStatus: (potholeId: string, status: string) =>
    request<PotholeStatusUpdateResponse>(
      `/api/v1/admin/potholes/${encodeURIComponent(potholeId)}`,
      {
        method: "PATCH",
        body: JSON.stringify({ status }),
      }
    ),

  // Reports & Spatial Queries
  getMyReports: (params: { skip?: number; limit?: number } = {}) => {
    const sp = new URLSearchParams();
    if (params.skip !== undefined) sp.set("skip", String(params.skip));
    if (params.limit !== undefined) sp.set("limit", String(params.limit));
    const qs = sp.toString();
    return request<UserReportHistoryResponse>(`/api/v1/reports/me${qs ? `?${qs}` : ""}`);
  },

  getNearbyReports: (params: {
    latitude: number;
    longitude: number;
    radius_meters?: number;
    exclude_report_id?: string;
    limit?: number;
  }) => {
    const sp = new URLSearchParams({
      latitude: String(params.latitude),
      longitude: String(params.longitude),
    });
    if (params.radius_meters !== undefined) sp.set("radius_meters", String(params.radius_meters));
    if (params.exclude_report_id) sp.set("exclude_report_id", params.exclude_report_id);
    if (params.limit !== undefined) sp.set("limit", String(params.limit));
    return request<NearbyReportsResponse>(`/api/v1/reports/nearby?${sp.toString()}`);
  },

  createReport: (payload: ReportCreatePayload) =>
    request<ReportItem>("/api/v1/reports", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  uploadReportImages: (reportId: string, originalImage: File, croppedImage: File) => {
    const fd = new FormData();
    fd.append("original_image", originalImage);
    fd.append("cropped_image", croppedImage);
    return request<ReportItem>(`/api/v1/reports/${encodeURIComponent(reportId)}/images`, {
      method: "POST",
      body: fd,
    });
  },

  associateReport: (reportId: string) =>
    request<ReportAssociationResponse>(
      `/api/v1/reports/${encodeURIComponent(reportId)}/associate`,
      { method: "POST" }
    ),

  // Detection & Pipeline
  detectImage: (
    file: File,
    params: { conf?: number; iou?: number; imgsz?: number } = {}
  ) => {
    const fd = new FormData();
    fd.append("file", file);
    const sp = new URLSearchParams();
    if (params.conf !== undefined) sp.set("conf", String(params.conf));
    if (params.iou !== undefined) sp.set("iou", String(params.iou));
    if (params.imgsz !== undefined) sp.set("imgsz", String(params.imgsz));
    const qs = sp.toString();
    return request<DetectionResponse>(`/api/v1/detect/image${qs ? `?${qs}` : ""}`, {
      method: "POST",
      body: fd,
    });
  },

  detectUrl: (payload: {
    image_url: string;
    confidence_threshold?: number;
    iou_threshold?: number;
    image_size?: number;
  }) =>
    request<DetectionResponse>("/api/v1/detect/url", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  processImage: (payload: {
    image: File;
    latitude: number;
    longitude: number;
    observed_at?: string;
    heading_degrees?: number;
  }) => {
    const fd = new FormData();
    fd.append("image", payload.image);
    fd.append("latitude", String(payload.latitude));
    fd.append("longitude", String(payload.longitude));
    if (payload.observed_at) fd.append("observed_at", payload.observed_at);
    if (payload.heading_degrees !== undefined) {
      fd.append("heading_degrees", String(payload.heading_degrees));
    }
    return request<PipelineProcessResponse>("/api/v1/pipeline/process-image", {
      method: "POST",
      body: fd,
    });
  },

  async processImageStream(
    payload: {
      image: File;
      latitude: number;
      longitude: number;
      observed_at?: string;
      heading_degrees?: number;
    },
    onEvent: (event: PipelineStreamEvent) => void
  ): Promise<void> {
    const token = getStoredToken();
    const fd = new FormData();
    fd.append("image", payload.image);
    fd.append("latitude", String(payload.latitude));
    fd.append("longitude", String(payload.longitude));
    if (payload.observed_at) fd.append("observed_at", payload.observed_at);
    if (payload.heading_degrees !== undefined) {
      fd.append("heading_degrees", String(payload.heading_degrees));
    }

    const headers = new Headers();
    if (token) headers.set("Authorization", `Bearer ${token}`);

    const res = await fetch(`${PROXY_BASE}/api/v1/pipeline/process-image/stream`, {
      method: "POST",
      headers,
      body: fd,
    });

    if (!res.ok) {
      const text = await res.text().catch(() => res.statusText);
      throw new ApiError(res.status, text || `HTTP ${res.status}`);
    }
    if (!res.body) {
      throw new ApiError(500, "No readable stream returned from pipeline endpoint");
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;
        try {
          const parsed = JSON.parse(trimmed) as PipelineStreamEvent;
          onEvent(parsed);
        } catch {
          // ignore malformed line fragments
        }
      }
    }
    if (buffer.trim()) {
      try {
        onEvent(JSON.parse(buffer.trim()) as PipelineStreamEvent);
      } catch {
        // ignore trailing fragment
      }
    }
  },

  submitVideoSurvey: (payload: {
    video: File;
    telemetry: File;
    user_id?: string;
    sample_fps?: number;
  }) => {
    const fd = new FormData();
    fd.append("video", payload.video);
    fd.append("telemetry", payload.telemetry);
    if (payload.user_id) fd.append("user_id", payload.user_id);
    if (payload.sample_fps !== undefined) fd.append("sample_fps", String(payload.sample_fps));
    return request<VideoSurveyResponse>("/api/v1/reports/video-survey", {
      method: "POST",
      body: fd,
    });
  },
};

export interface HealthStatus {
  status: string;
  service: string;
  version: string;
}

export interface DetectorHealthResponse {
  status: string;
  deployment: string | null;
  model_id: string | null;
  location: string | null;
  endpoint_url: string;
}

export interface AuthUser {
  id: string;
  email: string;
  full_name: string | null;
  is_authenticated: boolean;
  role: string;
  is_admin: boolean;
  admin_role: string | null;
  permissions: string[];
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number | null;
  refresh_token: string | null;
  user: AuthUser | null;
}

export interface AdminUser {
  id: string;
  user_id: string;
  email: string;
  role: "admin" | "superadmin" | "moderator" | string;
  is_active: boolean;
  permissions: string[] | null;
  created_at: string;
  updated_at: string;
}

export interface AdminUserCreate {
  user_id: string;
  email: string;
  role: string;
  permissions?: string[] | null;
}

export interface AdminUserUpdate {
  role?: string | null;
  is_active?: boolean | null;
  permissions?: string[] | null;
}

export interface SystemStats {
  potholes: {
    total: number;
    active: number;
    merged: number;
  };
  reports: {
    total: number;
  };
  associations: {
    total: number;
  };
  admins: {
    active: number;
  };
}

export type PotholeStatus =
  | "active"
  | "verified"
  | "in_progress"
  | "repaired"
  | "rejected";

export interface AdminPothole {
  id: string;
  detection_count: number | null;
  report_count: number;
  first_detected_at: string | null;
  last_seen_at: string | null;
  status: string;
  merged_into_id: string | null;
}

export interface PotholeStatusUpdateResponse {
  id: string;
  status: string;
  updated_at: string | null;
  message: string;
}

export interface BoundingBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface ReportItem {
  id: string;
  user_id?: string | null;
  pothole_id: string | null;
  pothole_status?: string | null;
  source_image_id: string | null;
  detection_index: number | null;
  observed_at: string;
  latitude: number | null;
  longitude: number | null;
  distance_meters?: number;
  heading_degrees: number | null;
  detection_confidence: number | null;
  bounding_box: Record<string, number> | null;
  image_url: string | null;
  crop_url: string | null;
  model_version: string | null;
  created_at: string;
}

export interface NearbyReportsResponse {
  count: number;
  results: ReportItem[];
}

export interface UserReportHistoryResponse {
  total: number;
  skip: number;
  limit: number;
  results: ReportItem[];
}

export interface ReportCreatePayload {
  observed_at: string;
  latitude?: number | null;
  longitude?: number | null;
  heading_degrees?: number | null;
  detection_confidence?: number | null;
  bounding_box?: Record<string, number> | null;
  source_image_id?: string | null;
  detection_index?: number | null;
  image_url?: string | null;
  crop_url?: string | null;
  model_version?: string | null;
}

export interface CandidateEvaluation {
  candidate_report_id: string;
  distance_meters: number;
  time_delta_seconds: number;
  heading_delta_degrees: number | null;
  distance_score: number;
  time_score: number;
  visual_similarity: number | null;
  association_score: number;
  qualifies: boolean;
  decision: "same" | "different" | "uncertain" | string;
  decision_reason: string | null;
  persistence_status: string;
  association_id: string | null;
  pothole_id: string | null;
}

export interface ReportAssociationResponse {
  source_report_id: string;
  canonical_pothole_id: string | null;
  cluster_action: string | null;
  evaluated_candidates_count: number;
  qualifying_candidates_count: number;
  candidates: CandidateEvaluation[];
}

export interface BoxXYXY {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

export interface DetectedPothole {
  class_name: string;
  class_id: number;
  confidence: number;
  bounding_box: BoundingBox;
  box_xyxy: BoxXYXY;
}

export interface DetectionSpeed {
  preprocess_ms: number | null;
  inference_ms: number | null;
  postprocess_ms: number | null;
  total_ms: number | null;
}

export interface DetectionResponse {
  potholes_count: number;
  detections: DetectedPothole[];
  model_version: string;
  image_shape: number[] | null;
  speed: DetectionSpeed | null;
  top_detection: DetectedPothole | null;
}

export interface PipelineDetectionItem {
  detection_index: number;
  confidence: number;
  bounding_box: BoundingBox;
  report_id: string | null;
  image_url: string | null;
  crop_url: string | null;
  association: ReportAssociationResponse | null;
  error: string | null;
}

export interface PipelineProcessResponse {
  status: string;
  detections_count: number;
  reports_created_count: number;
  results: PipelineDetectionItem[];
  errors: string[];
}

export interface PipelineStreamEvent {
  type?: string;
  stage?: string;
  status?: string;
  message?: string;
  progress?: {
    detections_count?: number;
    [key: string]: unknown;
  };
  data?: {
    detections?: Array<{
      detection_index?: number;
      confidence: number;
      bounding_box?: BoundingBox;
      box_xyxy?: BoxXYXY;
    }>;
    detections_count?: number;
    image_shape?: number[];
    qualifying_candidates_count?: number;
    result?: PipelineProcessResponse;
    [key: string]: unknown;
  };
}

export interface FrameDetectionBox {
  pothole_id: string;
  confidence: number;
  severity: "LOW" | "MEDIUM" | "HIGH" | string;
  bounding_box: BoundingBox;
  crop_url: string | null;
}

export interface DetectedFrameItem {
  frame_index: number;
  elapsed_ms: number;
  latitude: number;
  longitude: number;
  detections_count: number;
  frame_url: string;
  annotated_frame_url: string;
  detections: FrameDetectionBox[];
}

export interface CanonicalIncidentItem {
  pothole_id: string;
  latitude: number;
  longitude: number;
  confidence: number;
  severity: "LOW" | "MEDIUM" | "HIGH" | string;
  observation_count: number;
  first_seen_ms: number;
  last_seen_ms: number;
  is_new_incident: boolean;
  bounding_box: BoundingBox | null;
  representative_frame_url: string | null;
  representative_raw_frame_url: string | null;
  representative_crop_url: string | null;
}

export interface LatencyBreakdownMs {
  avg_remote_yolo_ms_per_frame: number;
  avg_association_ms: number;
  total_pipeline_sec: number;
}

export interface VideoSurveyResponse {
  survey_id: string;
  inference_node: string;
  video_duration_sec: number;
  total_frames_sampled: number;
  raw_detections: number;
  unique_canonical_potholes: number;
  duplicate_suppression_rate: number;
  annotated_video_url: string | null;
  latency_breakdown_ms: LatencyBreakdownMs;
  canonical_incidents: CanonicalIncidentItem[];
  detected_frames: DetectedFrameItem[];
}

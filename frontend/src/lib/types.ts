// Mirrors of the API response schemas (backend app/modules/*/schemas.py).
// Money arrives as a decimal string; dates as ISO strings.

export type Role = "seeker" | "owner" | "agent" | "admin";

export interface UserOut {
  id: string;
  email: string | null;
  phone_e164: string | null;
  display_name: string;
  role: Role;
  status: string;
  created_at: string;
}

export interface AuthResponse {
  user: UserOut;
  csrf_token: string;
}

export interface SessionOut {
  id: string;
  created_at: string;
  last_seen_at: string;
  expires_at: string;
  current: boolean;
}

export interface AgentOut {
  id: string;
  user_id: string;
  business_name: string | null;
  identity_status: string;
  business_status: string;
}

export interface ImageOut {
  id: string;
  position: number;
  width: number;
  height: number;
  url: string | null;
  thumbnail_url: string | null;
}

export interface LocationData {
  state: string;
  lga: string;
  city: string;
  neighbourhood: string | null;
}

export interface PropertyOut {
  category: string;
  location: LocationData;
  street_address: string | null;
  latitude: number | null;
  longitude: number | null;
  bedrooms: number | null;
  bathrooms: number | null;
  toilets: number | null;
  parking_spaces: number | null;
  furnishing: string | null;
  condition: string | null;
  amenities: string[];
  id: string;
  images: ImageOut[];
  created_at: string;
  updated_at: string;
}

export interface ListingOut {
  id: string;
  property_id: string;
  provider_id: string;
  authority_status: string;
  title: string;
  description: string;
  transaction_type: string;
  price: string;
  currency: string;
  payment_frequency: string;
  status: string;
  paused: boolean;
  is_public: boolean;
  rejection_reason: string | null;
  version: number;
  published_at: string | null;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentOut {
  id: string;
  kind: string;
  listing_id: string | null;
  mime: string;
  size_bytes: number;
  status: string;
  review_note: string | null;
  created_at: string;
  reviewed_at: string | null;
}

export interface VerificationItem {
  kind: string;
  subject_id: string;
  agent_id: string;
  name: string;
  business_name: string | null;
  documents: DocumentOut[];
}

export interface ReportOut {
  id: string;
  listing_id: string;
  reporter_id: string;
  reason: string;
  details: string | null;
  status: string;
  resolution_note: string | null;
  created_at: string;
  resolved_at: string | null;
}

export interface AuditOut {
  id: string;
  actor_id: string | null;
  action: string;
  entity_type: string;
  entity_id: string;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  reason: string | null;
  created_at: string;
}

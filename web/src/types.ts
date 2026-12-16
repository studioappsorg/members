/** Shapes returned by the Members API (the parts the web app uses). */

export interface User {
  id: string;
  email: string;
  name: string;
  created_at: string;
  last_login_at: string | null;
  is_admin: boolean;
}

export type Role = 'owner' | 'user';

export interface AccountSummary {
  id: string;
  name: string;
  status: 'active' | 'suspended';
  role: Role;
}

export interface Session {
  user: User;
  csrf_token: string;
  accounts: AccountSummary[];
  account: AccountSummary | null;
}

export interface AuthStatus {
  setup_required: boolean;
  /** Behind StudioHub: no setup or login screens here. */
  hub?: boolean;
  user: Session | null;
}

/** Someone on the staff who can open this account. */
export interface Member {
  id: string;
  email: string;
  name: string;
  role: Role;
  created_at: string;
  last_login_at: string | null;
  /** False for someone StudioHub no longer gives Members: their records keep their name. */
  active?: boolean;
}

export interface AdminAccount {
  id: string;
  name: string;
  status: 'active' | 'suspended';
  created_at: string;
  owners: string[];
  logins: number;
  members: number;
  bytes: number;
}

export interface ApiKey {
  id: string;
  name: string;
  prefix: string;
  scopes: string[];
  created_at: string;
  last_used_at: string | null;
}

export interface GeneralSettings {
  timezone: string;
  currency: string;
  week_starts: number;
  date_format: '' | 'dmy' | 'mdy' | 'ymd';
}

export interface AccountSettings {
  general: GeneralSettings;
  role_names: Record<Role, string>;
  /** Fields StudioHub looks after, with where in the hub to change each. */
  locked: Record<string, string>;
  business: Business;
}

export type BusinessType = 'classes' | 'digital' | 'courses' | 'community';

export interface Template {
  key: string; for: BusinessType | ''; name: string; about: string; example: string; type: ProductType; suggested: boolean;
  price: { kind: 'free' | 'one_off' | 'recurring' | 'plan'; access_days?: number; interval?: 'month' | 'year'; payments?: number } | null;
}

/** What the business sells (Settings > Business), and what that brings. */
export interface Business {
  types: BusinessType[]; chosen: boolean;
  choices: Array<{ key: BusinessType; name: string; about: string }>;
  words: { credit: string; credits: string; library: string; lead: string };
  templates: Template[];
}

export interface SmtpSettings {
  host: string;
  port: number;
  username: string;
  security: 'starttls' | 'tls' | 'none';
  from_name: string;
  from_email: string;
  password_set: boolean;
  configured: boolean;
  /** Behind StudioHub: whether the hub sends Members' own email, and from what address. */
  hub: { through_hub: boolean; change_url: string; from_name: string; from_email: string };
}


export type PriceKind = 'free' | 'one_off' | 'recurring' | 'plan';

export interface Price {
  id: string; kind: PriceKind; label: string; amount: number; currency: string;
  access_days: number | null; interval: 'month' | 'year' | null; trial_days: number; payments: number | null; active: boolean;
}

export type ProductType = 'membership' | 'digital' | 'bundle';

export interface Product {
  id: string; name: string; slug: string; type: ProductType; summary: string; description: string; image_url: string;
  status: 'draft' | 'live' | 'archived'; prices: Price[]; members?: number; template: string;
  maker_url: string; max_downloads: number | null; download_days: number | null;
  credits: number | null; credits_unlimited: boolean; credit_kind: string;
}

export interface Holding {
  product_id: string; name: string; type: ProductType; state: 'active' | 'disabled' | 'ended' | 'upcoming'; source: string;
  starts_at: string; ends_at: string | null; permanent: boolean; note: string; billing?: string; included_with?: string; brings?: string[]; subscription?: string;
}

/** A customer (never staff). */
export interface Customer {
  id: string; email: string; name: string; timezone: string; source: string; notes: string;
  created_at: string; last_seen_at: string | null; products?: string[];
}

export interface HistoryEntry { id: string; product: string; action: string; detail: string; by_name: string; at: string }

export interface CustomerDetail extends Customer {
  access: Holding[]; history: HistoryEntry[];
  audit: Array<{ id: string; action: string; user_name: string; at: string }>;
}

export interface PortalSettings { accent: string; logo_url: string; support_email: string; help_url: string; terms_url: string; welcome: string; sections: string[]; url: string }

export interface FileInfo {
  id: string; title: string; filename: string; content_type: string; size: number; updated_at: string | null; versions: number; downloads: number;
}
export interface FileStorage {
  endpoint: string; bucket: string; region: string; access_key: string; secret_set: boolean; configured: boolean; by_server: boolean;
}
export interface PageSummary { id: string; title: string; preview: boolean; status: 'draft' | 'published' }
export interface Collection { id: string; title: string; summary: string; items: PageSummary[] }
export interface PageItem extends PageSummary { collection_id: string; body: string; video_url: string; file_ids: string[] }
export type UnlockKind = 'collection' | 'file' | 'programme' | 'series';
export interface Unlock { kind: UnlockKind; target_id: string; title: string }

export interface Order {
  id: string; member_id: string; product_id: string; amount: number; currency: string; status: 'paid' | 'refunded' | 'part_refunded' | 'disputed'; provider: 'stripe' | 'paypal';
  refunded: number; invoice_url: string; created_at: string; product: string; member: string; can_refund: boolean;
}
export interface DashboardInfo {
  revenue: Array<{ currency: string; amount: number }>; members: number; new_members: number; problems: number; orders: Order[];
  steps: Array<{ key: string; done: boolean }>;
  attention: Array<{ key: string; text: string; count: number; link: string; level: 'normal' | 'urgent' }>;
  coming: Array<{ id: string; series_id: string; starts_at: string; title: string }>;
}
export interface Included { included_id: string; name: string; days: number | null; months: number | null; from_date: string | null; to_date: string | null }
export interface PayPalInfo { connected: boolean; test_mode: boolean; client_id: string; webhook_set: boolean; heard_at: string }
export interface StripeInfo {
  connected: boolean; test_mode: boolean; business: string; webhook_set: boolean; heard_at: string; grace_days: number; ask_terms: boolean;
  webhook_url: string; version: string; events: string[]; hosted?: boolean; can_charge?: boolean;
}

export interface LessonSummary { id: string; title: string; required: boolean; preview: boolean; steps: number }
export interface Programme {
  id: string; title: string; summary: string; pacing: 'open' | 'drip' | 'sequential'; drip_days: number; group_url: string;
  published: boolean; certificate: boolean; cert_line: string; modules: Array<{ id: string; title: string; lessons: LessonSummary[] }>;
}
export type StepKind = 'video' | 'read' | 'pdf' | 'session';
export interface Step { id: string; kind: StepKind; title: string; body: string; url: string; file_id: string | null; series_id: string | null }
export interface LessonInfo { id: string; title: string; required: boolean; preview: boolean; group_post_url: string; programme_id: string; steps: Step[] }
export interface Occurrence { id: string; slot: string; starts_at: string; ends_at: string; join_url: string; cancelled: boolean; moved: boolean; recording_url: string }
export interface Series {
  id: string; title: string; description: string; starts: string; timezone: string; minutes: number; repeats: 'none' | 'weekly' | 'fortnightly' | 'monthly';
  until: string | null; join_url: string; remind_day: boolean; remind_hour: boolean; occurrences: Occurrence[];
}
export interface Announcement { id: string; title: string; body: string; products: string[]; starts_at: string; ends_at: string | null; showing: boolean }
export interface Question { id: string; member_id: string; name: string; email: string; lesson: string; body: string; created_at: string }
export interface Certificate { id: string; name: string; course: string; issued_at: string; revoked_at: string | null; reason: string }
export interface CertTemplate { heading: string; wording: string; signer: string; signature_file: string; logo_file: string }

export interface ImportResult { members: number; products: Record<string, number>; problems: Array<{ line: number; problem: string }>; problem_count: number; added?: number; given?: number }
export interface Webhook { id: string; url: string; events: string[]; last: { status: string; last_error: string } | null; secret?: string }
export interface Delivery { id: string; order_ref: string; title: string; created_at: string; gone_at: string | null; asked_at: string | null }

/** What a member can book with, a line per kind. */
export interface CreditLine {
  kind: string; available: number; unlimited: boolean; unlimited_until?: string | null; held: number;
  next_expiry: string | null; expiring: number;
}

export interface CreditMove {
  at: string; action: 'batch' | 'removed' | 'held' | 'used' | 'returned' | 'restored' | 'given' | 'taken'; kind: string;
  change: number; unlimited: boolean; detail: string; source: string; expires_at: string | null; by: string; note: string; ref: string;
}

export interface Credits { balance: CreditLine[]; history: CreditMove[] }

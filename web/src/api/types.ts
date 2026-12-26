export type Account = { id: number; name: string };

export type Membership = {
  plan: 'free' | 'pro';
  pro_until: number;
  complimentary: boolean;
};

export type Pricing = {
  price_rub: string | number;
  price_stars: number;
  trial_available: boolean;
  payment_bot_username: string;
  web_checkout_enabled: boolean;
};

export type AuthMe = {
  authenticated: boolean;
  actor?: number;
  owner?: number;
  method?: string;
  csrf_token?: string;
  email?: string | null;
  email_verified_at?: number | null;
  membership?: Membership;
  bot_username?: string;
  payment_bot_username?: string;
  telegram_login_enabled?: boolean;
  smtp_configured?: boolean;
  email_login_enabled?: boolean;
};

export type Preferences = {
  paused: boolean;
  edits: boolean;
  deletions: boolean;
  peers: boolean;
  own: boolean;
};

export type ChatRow = {
  account_id: number;
  chat_id: number;
  display_name: string;
  username?: string | null;
  total_messages: number;
  owner_messages: number;
  peer_messages: number;
  last_at?: number | null;
  account_ids?: number[];
  avatar_account_id?: number;
  account_name?: string;
  totals_basis?: string;
  undetailed?: boolean;
  voice?: number;
  voice_seconds?: number;
  voice_missing?: number;
  deleted?: number;
  own_deleted?: number;
};

export type OverviewSummary = {
  messages: number;
  own: number;
  peer: number;
  chats: number;
};

export type Pagination = {
  offset: number;
  limit: number;
  total: number;
  has_more: boolean;
};

export type SeriesDay = {
  day?: number | string;
  date?: number | string;
  own?: number | null;
  peer?: number | null;
  [key: string]: unknown;
};

export type ConnectionState = {
  account_id?: number;
  state?: string;
  [key: string]: unknown;
};

export type OverviewResponse = {
  accounts?: Account[];
  chats?: ChatRow[];
  top_chats?: ChatRow[];
  summary?: OverviewSummary;
  pagination?: Pagination;
  membership?: Membership;
  pricing?: Pricing;
  connection_states?: ConnectionState[];
  days?: SeriesDay[];
  series?: SeriesDay[];
  recommended_period?: string;
  pro_onboarding_needed?: boolean;
  bot_username?: string;
  coverage?: Record<string, unknown>;
  [key: string]: unknown;
};

export type ArchiveChat = {
  account_id?: number;
  chat_id?: number;
  display_name?: string;
  name?: string;
  username?: string | null;
  messages?: number;
  [key: string]: unknown;
};

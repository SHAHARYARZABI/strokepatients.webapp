-- Stroke Patients — initial persistent schema (Supabase PostgreSQL)
-- Apply with: Supabase Dashboard > SQL Editor (paste this file) OR
-- supabase db push (requires Supabase CLI + project link / DB password).
--
-- Design notes:
--  * FastAPI (trusted backend) uses the server-only Supabase secret key via the
--    Data API and performs all authorization checks before writes.
--  * RLS is enabled on every table as a second layer. Browser/mobile clients
--    use only the publishable key for Supabase Auth sign-in, never for tables.
--  * There is no public sign-up flow. Admin accounts are created by a trusted
--    bootstrap script.

create extension if not exists pgcrypto;

-- ---------------------------------------------------------------------------
-- Helpers
-- ---------------------------------------------------------------------------
create or replace function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

-- ---------------------------------------------------------------------------
-- Tables
-- ---------------------------------------------------------------------------
create table if not exists public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  email text not null,
  display_name text not null check (char_length(display_name) between 1 and 100),
  role text not null check (role in ('admin', 'caregiver')),
  is_active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint profiles_email_unique unique (email)
);

create table if not exists public.caregivers (
  id uuid primary key references public.profiles (id) on delete cascade,
  phone text check (phone is null or char_length(phone) <= 30),
  can_create_patients boolean not null default true,
  is_active boolean not null default true,
  created_at timestamptz not null default now()
);

create table if not exists public.patients (
  id uuid primary key default gen_random_uuid(),
  patient_code text not null unique check (patient_code ~ '^SP-[A-Z0-9]{6}$'),
  display_name text not null check (char_length(display_name) between 1 and 100),
  preferred_language text not null default 'en' check (preferred_language in ('en', 'ur')),
  selection_method text not null default 'pointer_dwell'
    check (selection_method in ('pointer_dwell', 'voice', 'key_button', 'blink_scan', 'eye_gaze', 'face_switch')),
  face_gesture text not null default 'smile' check (face_gesture in ('blink', 'brow', 'mouth', 'smile')),
  face_threshold numeric(4, 2) not null default 0.45 check (face_threshold between 0.15 and 0.95),
  blink_long_ms integer not null default 750 check (blink_long_ms between 300 and 1800),
  gaze_dwell_ms integer not null default 1400 check (gaze_dwell_ms between 700 and 3000),
  scan_speed_sec integer not null default 3 check (scan_speed_sec in (2, 3, 4)),
  sound_enabled boolean not null default true,
  vibration_enabled boolean not null default true,
  adaptive_ordering boolean not null default true,
  notes text check (notes is null or char_length(notes) <= 500),
  status text not null default 'pending_assignment'
    check (status in ('pending_assignment', 'active', 'suspended', 'archived')),
  created_by uuid references public.profiles (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint patients_notes_label check (notes is null or char_length(notes) <= 500)
);

create table if not exists public.patient_caregivers (
  id uuid primary key default gen_random_uuid(),
  patient_id uuid not null references public.patients (id) on delete cascade,
  caregiver_id uuid not null references public.caregivers (id) on delete cascade,
  relationship_label text check (relationship_label is null or char_length(relationship_label) <= 60),
  can_receive_requests boolean not null default true,
  can_reply boolean not null default true,
  can_ask boolean not null default true,
  can_manage_devices boolean not null default true,
  is_active boolean not null default true,
  assigned_by uuid references public.profiles (id) on delete set null,
  assigned_at timestamptz not null default now(),
  removed_at timestamptz,
  constraint patient_caregivers_labels check (relationship_label is null or char_length(relationship_label) <= 60)
);

create unique index if not exists patient_caregivers_active_unique
  on public.patient_caregivers (patient_id, caregiver_id) where is_active;

create index if not exists patient_caregivers_caregiver_active_idx
  on public.patient_caregivers (caregiver_id) where is_active;

create table if not exists public.patient_pairing_codes (
  id uuid primary key default gen_random_uuid(),
  patient_id uuid not null references public.patients (id) on delete cascade,
  code_hash text not null unique,
  token_hash text not null unique,
  expires_at timestamptz not null,
  used_at timestamptz,
  created_by uuid references public.profiles (id) on delete set null,
  created_at timestamptz not null default now()
);

create index if not exists patient_pairing_codes_patient_idx
  on public.patient_pairing_codes (patient_id, expires_at desc);

create table if not exists public.patient_devices (
  id uuid primary key default gen_random_uuid(),
  patient_id uuid not null references public.patients (id) on delete cascade,
  device_label text not null default 'Patient device' check (char_length(device_label) between 1 and 80),
  device_token_hash text,
  status text not null default 'active' check (status in ('active', 'revoked')),
  last_seen_at timestamptz,
  revoked_at timestamptz,
  created_at timestamptz not null default now()
);

create index if not exists patient_devices_patient_idx on public.patient_devices (patient_id, status);

create table if not exists public.device_sessions (
  id uuid primary key default gen_random_uuid(),
  patient_device_id uuid not null references public.patient_devices (id) on delete cascade,
  session_token_hash text not null unique,
  user_agent text check (user_agent is null or char_length(user_agent) <= 300),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  last_seen_at timestamptz,
  revoked_at timestamptz
);

create index if not exists device_sessions_device_idx on public.device_sessions (patient_device_id);

create table if not exists public.patient_requests (
  id uuid primary key default gen_random_uuid(),
  patient_id uuid not null references public.patients (id) on delete cascade,
  need_id text,
  level text not null check (level in ('physiological', 'safety', 'belonging', 'esteem', 'self_actualization')),
  need_name_en text not null,
  need_name_ur text not null,
  is_something_else boolean not null default false,
  urgency text not null default 'normal' check (urgency in ('urgent', 'high', 'normal')),
  message_text text not null check (char_length(message_text) between 1 and 500),
  language text not null default 'en' check (language in ('en', 'ur')),
  selection_method text not null default 'pointer_dwell',
  source text not null default 'template' check (char_length(source) <= 40),
  latency_ms integer,
  fallback_reason text check (fallback_reason is null or char_length(fallback_reason) <= 200),
  feedback text check (feedback is null or feedback in ('helpful', 'needs_edit')),
  stage text not null default 'created' check (stage in ('created', 'delivered', 'answered', 'closed', 'cancelled')),
  created_by_device_id uuid references public.patient_devices (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  closed_at timestamptz
);

create index if not exists patient_requests_patient_created_idx
  on public.patient_requests (patient_id, created_at desc);
create index if not exists patient_requests_open_idx
  on public.patient_requests (patient_id, stage) where stage in ('created', 'delivered');

create table if not exists public.request_replies (
  id uuid primary key default gen_random_uuid(),
  request_id uuid not null references public.patient_requests (id) on delete cascade,
  patient_id uuid not null references public.patients (id) on delete cascade,
  caregiver_id uuid not null references public.caregivers (id) on delete cascade,
  reply_text text not null check (char_length(reply_text) between 1 and 220),
  created_at timestamptz not null default now()
);

create index if not exists request_replies_request_idx on public.request_replies (request_id, created_at desc);
create index if not exists request_replies_patient_idx on public.request_replies (patient_id, created_at desc);

create table if not exists public.request_ask_events (
  id uuid primary key default gen_random_uuid(),
  request_id uuid references public.patient_requests (id) on delete set null,
  patient_id uuid not null references public.patients (id) on delete cascade,
  asked_by uuid references public.profiles (id) on delete set null,
  question text not null check (char_length(question) between 1 and 220),
  language text not null default 'en' check (language in ('en', 'ur')),
  answer text check (answer is null or answer in ('yes', 'no')),
  created_at timestamptz not null default now(),
  answered_at timestamptz
);

create index if not exists request_ask_events_patient_idx on public.request_ask_events (patient_id, created_at desc);
create index if not exists request_ask_events_request_idx on public.request_ask_events (request_id, created_at desc);

create table if not exists public.communication_history (
  id bigint generated always as identity primary key,
  patient_id uuid not null references public.patients (id) on delete cascade,
  request_id uuid references public.patient_requests (id) on delete set null,
  actor_type text not null check (actor_type in ('patient', 'caregiver', 'admin', 'system')),
  actor_id uuid,
  event_type text not null check (char_length(event_type) <= 60),
  payload jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists communication_history_patient_idx
  on public.communication_history (patient_id, created_at desc);
create index if not exists communication_history_request_idx
  on public.communication_history (request_id);

create table if not exists public.notifications (
  id uuid primary key default gen_random_uuid(),
  recipient_profile_id uuid not null references public.profiles (id) on delete cascade,
  patient_id uuid not null references public.patients (id) on delete cascade,
  request_id uuid references public.patient_requests (id) on delete cascade,
  title text not null check (char_length(title) <= 120),
  body text not null check (char_length(body) <= 240),
  data jsonb not null default '{}'::jsonb,
  status text not null default 'pending'
    check (status in ('pending', 'sent', 'delivered', 'failed', 'skipped', 'opened')),
  dedupe_key text not null unique,
  fcm_message_id text,
  created_at timestamptz not null default now(),
  sent_at timestamptz,
  opened_at timestamptz
);

create index if not exists notifications_recipient_idx
  on public.notifications (recipient_profile_id, created_at desc);
create index if not exists notifications_patient_idx on public.notifications (patient_id, created_at desc);

create table if not exists public.caregiver_device_tokens (
  id uuid primary key default gen_random_uuid(),
  profile_id uuid not null references public.profiles (id) on delete cascade,
  platform text not null default 'android' check (platform in ('android', 'web')),
  fcm_token text not null unique check (char_length(fcm_token) between 8 and 4096),
  is_active boolean not null default true,
  last_seen_at timestamptz,
  created_at timestamptz not null default now()
);

create index if not exists caregiver_device_tokens_profile_idx
  on public.caregiver_device_tokens (profile_id) where is_active;

create table if not exists public.patient_need_usage (
  patient_id uuid not null references public.patients (id) on delete cascade,
  need_id text not null,
  usage_count integer not null default 0 check (usage_count >= 0),
  feedback_bonus numeric(5, 2) not null default 0,
  updated_at timestamptz not null default now(),
  primary key (patient_id, need_id)
);

create table if not exists public.audit_logs (
  id bigint generated always as identity primary key,
  actor_profile_id uuid references public.profiles (id) on delete set null,
  actor_role text not null check (actor_role in ('admin', 'caregiver', 'patient', 'system')),
  action text not null check (char_length(action) <= 80),
  entity_type text not null check (char_length(entity_type) <= 60),
  entity_id text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists audit_logs_created_idx on public.audit_logs (created_at desc);
create index if not exists audit_logs_actor_idx on public.audit_logs (actor_profile_id, created_at desc);

create table if not exists public.app_settings (
  key text primary key check (char_length(key) <= 80),
  value jsonb not null,
  updated_by uuid references public.profiles (id) on delete set null,
  updated_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- updated_at triggers
-- ---------------------------------------------------------------------------
drop trigger if exists profiles_set_updated_at on public.profiles;
create trigger profiles_set_updated_at before update on public.profiles
  for each row execute function public.set_updated_at();

drop trigger if exists patients_set_updated_at on public.patients;
create trigger patients_set_updated_at before update on public.patients
  for each row execute function public.set_updated_at();

drop trigger if exists patient_requests_set_updated_at on public.patient_requests;
create trigger patient_requests_set_updated_at before update on public.patient_requests
  for each row execute function public.set_updated_at();

drop trigger if exists app_settings_set_updated_at on public.app_settings;
create trigger app_settings_set_updated_at before update on public.app_settings
  for each row execute function public.set_updated_at();

-- ---------------------------------------------------------------------------
-- RPC: increment per-patient need usage (called by the backend)
-- ---------------------------------------------------------------------------
create or replace function public.increment_need_usage(p_patient uuid, p_need text)
returns void
language sql
security definer
set search_path = ''
as $$
  insert into public.patient_need_usage as pnu (patient_id, need_id, usage_count)
  values (p_patient, p_need, 1)
  on conflict (patient_id, need_id)
  do update set usage_count = pnu.usage_count + 1, updated_at = now();
$$;

-- ---------------------------------------------------------------------------
-- RLS helper functions (read caller's profile / assignment)
-- ---------------------------------------------------------------------------
create or replace function public.is_admin()
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1 from public.profiles p
    where p.id = auth.uid() and p.role = 'admin' and p.is_active
  );
$$;

create or replace function public.is_assigned_caregiver(p_patient uuid)
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1
    from public.patient_caregivers pc
    join public.profiles p on p.id = pc.caregiver_id and p.is_active
    where pc.patient_id = p_patient
      and pc.caregiver_id = auth.uid()
      and pc.is_active
  );
$$;

-- ---------------------------------------------------------------------------
-- Row Level Security
-- ---------------------------------------------------------------------------
alter table public.profiles enable row level security;
alter table public.caregivers enable row level security;
alter table public.patients enable row level security;
alter table public.patient_caregivers enable row level security;
alter table public.patient_pairing_codes enable row level security;
alter table public.patient_devices enable row level security;
alter table public.device_sessions enable row level security;
alter table public.patient_requests enable row level security;
alter table public.request_replies enable row level security;
alter table public.request_ask_events enable row level security;
alter table public.communication_history enable row level security;
alter table public.notifications enable row level security;
alter table public.caregiver_device_tokens enable row level security;
alter table public.patient_need_usage enable row level security;
alter table public.audit_logs enable row level security;
alter table public.app_settings enable row level security;

-- Profiles
drop policy if exists profiles_select_self_or_admin on public.profiles;
create policy profiles_select_self_or_admin on public.profiles
  for select to authenticated
  using (id = auth.uid() or public.is_admin());

-- Caregivers
drop policy if exists caregivers_select_self_or_admin on public.caregivers;
create policy caregivers_select_self_or_admin on public.caregivers
  for select to authenticated
  using (id = auth.uid() or public.is_admin());

-- Patients
drop policy if exists patients_select_admin_or_assigned on public.patients;
create policy patients_select_admin_or_assigned on public.patients
  for select to authenticated
  using (public.is_admin() or public.is_assigned_caregiver(id));

-- Assignments
drop policy if exists patient_caregivers_select_admin_or_own on public.patient_caregivers;
create policy patient_caregivers_select_admin_or_own on public.patient_caregivers
  for select to authenticated
  using (public.is_admin() or caregiver_id = auth.uid());

-- Patient devices
drop policy if exists patient_devices_select_admin_or_assigned on public.patient_devices;
create policy patient_devices_select_admin_or_assigned on public.patient_devices
  for select to authenticated
  using (public.is_admin() or public.is_assigned_caregiver(patient_id));

-- Requests
drop policy if exists patient_requests_select_admin_or_assigned on public.patient_requests;
create policy patient_requests_select_admin_or_assigned on public.patient_requests
  for select to authenticated
  using (public.is_admin() or public.is_assigned_caregiver(patient_id));

-- Replies
drop policy if exists request_replies_select_admin_or_assigned on public.request_replies;
create policy request_replies_select_admin_or_assigned on public.request_replies
  for select to authenticated
  using (public.is_admin() or public.is_assigned_caregiver(patient_id));

-- Ask events
drop policy if exists request_ask_events_select_admin_or_assigned on public.request_ask_events;
create policy request_ask_events_select_admin_or_assigned on public.request_ask_events
  for select to authenticated
  using (public.is_admin() or public.is_assigned_caregiver(patient_id));

-- Communication history
drop policy if exists communication_history_select_admin_or_assigned on public.communication_history;
create policy communication_history_select_admin_or_assigned on public.communication_history
  for select to authenticated
  using (public.is_admin() or public.is_assigned_caregiver(patient_id));

-- Notifications (recipient or admin)
drop policy if exists notifications_select_recipient_or_admin on public.notifications;
create policy notifications_select_recipient_or_admin on public.notifications
  for select to authenticated
  using (recipient_profile_id = auth.uid() or public.is_admin());

-- Caregiver device tokens (own or admin)
drop policy if exists caregiver_device_tokens_select_own_or_admin on public.caregiver_device_tokens;
create policy caregiver_device_tokens_select_own_or_admin on public.caregiver_device_tokens
  for select to authenticated
  using (profile_id = auth.uid() or public.is_admin());

-- Audit logs (admin read only)
drop policy if exists audit_logs_select_admin on public.audit_logs;
create policy audit_logs_select_admin on public.audit_logs
  for select to authenticated
  using (public.is_admin());

-- App settings (admin read only)
drop policy if exists app_settings_select_admin on public.app_settings;
create policy app_settings_select_admin on public.app_settings
  for select to authenticated
  using (public.is_admin());

-- Tables with no authenticated policies (server-only):
--   patient_pairing_codes, device_sessions, patient_need_usage
-- All other tables have no INSERT/UPDATE/DELETE policies for authenticated/anon.
-- Writes are performed only by the backend with the server-only secret key.

-- ---------------------------------------------------------------------------
-- Privileges
-- ---------------------------------------------------------------------------
revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;

grant select on
  public.profiles,
  public.caregivers,
  public.patients,
  public.patient_caregivers,
  public.patient_devices,
  public.patient_requests,
  public.request_replies,
  public.request_ask_events,
  public.communication_history,
  public.notifications,
  public.caregiver_device_tokens,
  public.audit_logs,
  public.app_settings
to authenticated;

-- Functions are executable by PUBLIC by default; lock them down explicitly.
revoke all on function public.increment_need_usage(uuid, text) from public, anon, authenticated;
revoke all on function public.is_admin() from public, anon;
revoke all on function public.is_assigned_caregiver(uuid) from public, anon;
revoke all on function public.set_updated_at() from public, anon, authenticated;

grant execute on function public.is_admin() to authenticated;
grant execute on function public.is_assigned_caregiver(uuid) to authenticated;

grant all on all tables in schema public to service_role;
grant all on all sequences in schema public to service_role;
grant execute on function public.increment_need_usage(uuid, text) to service_role;

-- ---------------------------------------------------------------------------
-- Default non-secret settings
-- ---------------------------------------------------------------------------
insert into public.app_settings (key, value)
values
  ('default_language', '"en"'::jsonb),
  ('history_retention_days', '365'::jsonb)
on conflict (key) do nothing;

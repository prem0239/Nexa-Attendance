-- Apply only after verifying that Streamlit uses a backend Supabase secret.
-- This app authenticates in Python. It has no direct browser database client.
alter table public.students enable row level security;
alter table public.teachers enable row level security;
alter table public.subjects enable row level security;
alter table public.subject_students enable row level security;
alter table public.attendance_logs enable row level security;
revoke all privileges on public.students, public.teachers, public.subjects,
    public.subject_students, public.attendance_logs from public, anon, authenticated;
grant select, insert, update on public.students, public.teachers, public.subjects,
    public.subject_students, public.attendance_logs to service_role;
grant delete on public.subject_students to service_role;

-- Additive upgrade. Existing attendance rows and face profiles keep their format.
create table public.attendance_sessions (
    id uuid primary key default gen_random_uuid(),
    subject_id bigint not null references public.subjects(subject_id),
    opened_at timestamptz not null default clock_timestamp(),
    closes_at timestamptz not null,
    closed_at timestamptz,
    cancelled_at timestamptz,
    finalized_at timestamptz,
    revision integer not null default 0,
    check (cancelled_at is null or finalized_at is null)
);
create index attendance_sessions_subject_idx on public.attendance_sessions(subject_id);
-- Expiry stops submissions. It must not silently discard the pending review.
create unique index attendance_sessions_one_pending on public.attendance_sessions(subject_id)
    where finalized_at is null and cancelled_at is null;

create table public.attendance_checkins (
    session_id uuid references public.attendance_sessions(id),
    student_id bigint references public.students(student_id),
    submitted_at timestamptz not null default clock_timestamp(),
    primary key (session_id, student_id)
);
create index attendance_checkins_student_idx on public.attendance_checkins(student_id);
alter table public.attendance_logs add column session_id uuid references public.attendance_sessions(id);
create unique index attendance_logs_session_student on public.attendance_logs(session_id, student_id);

alter table public.attendance_sessions enable row level security;
alter table public.attendance_checkins enable row level security;
revoke all on public.attendance_sessions, public.attendance_checkins from public, anon, authenticated;
grant select, insert, update on public.attendance_sessions to service_role;
grant select, insert on public.attendance_checkins to service_role;

-- Teacher and student IDs are supplied by the signed-in Streamlit server only.
create function public.classroom_start(p_teacher bigint, p_subject bigint, p_minutes integer)
returns text language plpgsql security invoker set search_path = '' as $$
declare t timestamptz;
begin
    if p_minutes is null or p_minutes not between 1 and 180 then return 'duration'; end if;
    perform 1 from public.subjects where subject_id = p_subject and teacher_id = p_teacher for update;
    if not found then return 'denied'; end if;
    if not exists (select 1 from public.subject_students where subject_id = p_subject) then
        return 'empty';
    end if;
    t := clock_timestamp();
    insert into public.attendance_sessions(subject_id, opened_at, closes_at)
    values (p_subject, t, t + make_interval(mins => p_minutes))
    on conflict do nothing;
    if not found then return 'pending'; end if;
    return 'started';
end;
$$;

create function public.classroom_review(p_teacher bigint, p_subject bigint)
returns jsonb language sql stable security invoker set search_path = '' as $$
    select jsonb_build_object('session', (
        select jsonb_build_object(
            'id', s.id, 'opened_at', s.opened_at, 'closes_at', s.closes_at, 'closed_at', s.closed_at,
            'open', s.closed_at is null and s.closes_at > statement_timestamp(),
            'checkins', coalesce((
                select jsonb_agg(c.student_id order by c.student_id)
                from public.attendance_checkins c
                join public.subject_students e on e.student_id = c.student_id and e.subject_id = s.subject_id
                where c.session_id = s.id
            ), '[]'::jsonb)
        )
        from public.attendance_sessions s join public.subjects u using(subject_id)
        where s.subject_id = p_subject and u.teacher_id = p_teacher
          and s.finalized_at is null and s.cancelled_at is null
    ));
$$;

create function public.classroom_student(p_student bigint)
returns jsonb language sql stable security invoker set search_path = '' as $$
    select jsonb_build_object('sessions', coalesce(jsonb_agg(jsonb_build_object(
        'id', s.id, 'subject_id', s.subject_id, 'closes_at', s.closes_at,
        'open', s.closed_at is null and s.closes_at > statement_timestamp(),
        'submitted', c.student_id is not null
    )), '[]'::jsonb))
    from public.attendance_sessions s
    join public.subject_students e on e.subject_id = s.subject_id and e.student_id = p_student
    left join public.attendance_checkins c on c.session_id = s.id and c.student_id = p_student
    where s.finalized_at is null and s.cancelled_at is null;
$$;

create function public.classroom_checkin(p_student bigint, p_session uuid)
returns text language plpgsql security invoker set search_path = '' as $$
declare s public.attendance_sessions%rowtype;
begin
    select * into s from public.attendance_sessions where id = p_session for share;
    if not found or s.closed_at is not null or s.finalized_at is not null
       or s.cancelled_at is not null then return 'closed'; end if;
    perform 1 from public.subject_students
        where subject_id = s.subject_id and student_id = p_student for key share;
    if not found then return 'denied'; end if;
    if clock_timestamp() >= s.closes_at then return 'closed'; end if;
    insert into public.attendance_checkins(session_id, student_id)
        values (s.id, p_student) on conflict do nothing;
    if not found then return 'already'; end if;
    return 'submitted';
end;
$$;

create function public.classroom_close(p_teacher bigint, p_session uuid, p_cancel boolean)
returns text language plpgsql security invoker set search_path = '' as $$
begin
    update public.attendance_sessions s
    set closed_at = coalesce(s.closed_at, clock_timestamp()),
        cancelled_at = case when p_cancel then clock_timestamp() end
    from public.subjects u
    where u.subject_id = s.subject_id and u.teacher_id = p_teacher and s.id = p_session
      and s.finalized_at is null and s.cancelled_at is null;
    if not found then return 'unavailable'; end if;
    return case when p_cancel then 'cancelled' else 'closed_ok' end;
end;
$$;

-- One transaction for the entire roster. A new UUID identifies each one-off
-- review and stays fixed across retries of that dialog. Timed sessions use
-- their existing UUID. Editing a saved roll requires the last seen revision.
create function public.classroom_save(
    p_teacher bigint, p_subject bigint, p_session uuid, p_mode text,
    p_decisions jsonb, p_revision integer default null
)
returns text language plpgsql security invoker set search_path = '' as $$
declare
    s public.attendance_sessions%rowtype;
    roster bigint[];
    submitted bigint[];
    t timestamptz;
begin
    if p_session is null or p_mode is null or p_mode not in ('single','timed','edit')
        then return 'invalid'; end if;
    perform 1 from public.subjects where subject_id = p_subject and teacher_id = p_teacher for update;
    if not found then return 'denied'; end if;
    select * into s from public.attendance_sessions where id = p_session for update;
    if found then
        if s.subject_id <> p_subject or s.cancelled_at is not null then return 'unavailable'; end if;
        if p_mode = 'edit' then
            if s.finalized_at is null or p_revision is distinct from s.revision then return 'stale'; end if;
        elsif s.finalized_at is not null then
            return 'saved_before';
        elsif p_mode <> 'timed' or (s.closed_at is null and clock_timestamp() < s.closes_at) then
            return 'open';
        end if;
    elsif p_mode <> 'single' then
        return 'unavailable';
    elsif exists (select 1 from public.attendance_sessions where subject_id = p_subject
                  and finalized_at is null and cancelled_at is null) then
        return 'pending';
    end if;

    if jsonb_typeof(p_decisions) is distinct from 'array' then return 'invalid'; end if;
    if exists (
        select 1 from jsonb_array_elements(p_decisions) d
        where jsonb_typeof(d->'student_id') is distinct from 'number'
           or (d->>'student_id') !~ '^[0-9]+$'
           or jsonb_typeof(d->'is_present') is distinct from 'boolean'
    ) then return 'invalid'; end if;
    select array_agg((d->>'student_id')::bigint order by (d->>'student_id')::bigint)
      into submitted from jsonb_array_elements(p_decisions) d;
    if p_mode = 'edit' then
        -- Keep the historical cohort even if students later enroll or leave.
        select array_agg(student_id order by student_id) into roster
        from public.attendance_logs where session_id = p_session and subject_id = p_subject;
    else
        select array_agg(student_id order by student_id) into roster
        from (select student_id from public.subject_students
              where subject_id = p_subject for share) e;
    end if;
    if roster is null or roster is distinct from submitted then return 'roster'; end if;

    if p_mode = 'edit' then
        update public.attendance_logs a set is_present = d.is_present
        from jsonb_to_recordset(p_decisions) as d(student_id bigint, is_present boolean)
        where a.session_id = p_session and a.subject_id = p_subject and a.student_id = d.student_id;
        update public.attendance_sessions set revision = revision + 1 where id = p_session;
        return 'corrected';
    end if;
    t := clock_timestamp();
    if p_mode = 'single' then
        insert into public.attendance_sessions(id, subject_id, opened_at, closes_at, closed_at, finalized_at)
        values (p_session, p_subject, t, t, t, t) returning * into s;
    else
        update public.attendance_sessions set closed_at = coalesce(closed_at, closes_at), finalized_at = t
        where id = p_session;
    end if;
    insert into public.attendance_logs(session_id, subject_id, student_id, is_present, "timestamp")
    select p_session, p_subject, d.student_id, d.is_present, s.opened_at
    from jsonb_to_recordset(p_decisions) as d(student_id bigint, is_present boolean);
    return 'saved';
end;
$$;

revoke execute on function
    public.classroom_start(bigint,bigint,integer), public.classroom_review(bigint,bigint),
    public.classroom_student(bigint), public.classroom_checkin(bigint,uuid),
    public.classroom_close(bigint,uuid,boolean), public.classroom_save(bigint,bigint,uuid,text,jsonb,integer)
    from public, anon, authenticated;
grant execute on function
    public.classroom_start(bigint,bigint,integer), public.classroom_review(bigint,bigint),
    public.classroom_student(bigint), public.classroom_checkin(bigint,uuid),
    public.classroom_close(bigint,uuid,boolean), public.classroom_save(bigint,bigint,uuid,text,jsonb,integer)
    to service_role;

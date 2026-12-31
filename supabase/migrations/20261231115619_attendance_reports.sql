-- No changes to prior profiles, attendance decisions or identifiers.
alter table public.students
    add column enrollment_number text check (length(enrollment_number) between 1 and 40),
    add column semester smallint check (semester between 1 and 20),
    add column department text check (length(department) between 1 and 80);

alter table public.attendance_logs add column is_late boolean not null default false,
    add constraint late_requires_attendance check (not is_late or is_present is true);

-- Keep the original signature and grants so existing clients can save as before.
-- Late is a teacher decision and a subset of attendance.
create or replace function public.classroom_save(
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
           or (d ? 'is_late' and jsonb_typeof(d->'is_late') is distinct from 'boolean')
           or (d->>'is_late' = 'true' and d->>'is_present' <> 'true')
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
        update public.attendance_logs a set is_present = d.is_present, is_late = coalesce(d.is_late, false)
        from jsonb_to_recordset(p_decisions) as d(student_id bigint, is_present boolean, is_late boolean)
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
    insert into public.attendance_logs(session_id, subject_id, student_id, is_present, is_late, "timestamp")
    select p_session, p_subject, d.student_id, d.is_present, coalesce(d.is_late, false), s.opened_at
    from jsonb_to_recordset(p_decisions) as d(student_id bigint, is_present boolean, is_late boolean);
    return 'saved';
end;
$$;

-- A pending registration grants no account access. Keep only the subject,
-- enrollment number, expiry and a one-use code. Names stay in the workbook.
create table public.subject_invitations (
    subject_id bigint not null references public.subjects(subject_id) on delete cascade,
    enrollment_number text not null check (length(enrollment_number) between 1 and 40),
    code uuid not null unique default gen_random_uuid(),
    expires_at timestamptz not null default (statement_timestamp() + interval '14 days'),
    primary key (subject_id, enrollment_number)
);
alter table public.subject_invitations enable row level security;
revoke all on public.subject_invitations from public, anon, authenticated;
grant select, insert, update, delete on public.subject_invitations to service_role;

create function public.classroom_invite(p_teacher bigint, p_subject bigint, p_numbers text[])
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare result jsonb;
begin
    perform 1 from public.subjects where subject_id = p_subject and teacher_id = p_teacher for update;
    if not found then return '{"error":"denied"}'::jsonb; end if;
    if p_numbers is null or cardinality(p_numbers) not between 1 and 300
       or (select count(distinct n) from unnest(p_numbers) n) <> cardinality(p_numbers)
       or exists (select from unnest(p_numbers) n where n !~ '^[A-Z0-9][A-Z0-9./_-]{0,39}$')
       then return '{"error":"invalid"}'::jsonb; end if;
    delete from public.subject_invitations
      where subject_id = p_subject and expires_at <= clock_timestamp();
    insert into public.subject_invitations(subject_id,enrollment_number)
        select p_subject, n from unnest(p_numbers) n
        where not exists (select 1 from public.subject_students e
            join public.students s using(student_id)
            where e.subject_id = p_subject and s.enrollment_number = n)
        on conflict (subject_id,enrollment_number) do nothing;
    select coalesce(jsonb_object_agg(i.enrollment_number,
        jsonb_build_object('code',i.code,'expires_at',i.expires_at)), '{}'::jsonb)
        into result from public.subject_invitations i
        where i.subject_id = p_subject and i.enrollment_number = any(p_numbers)
        and not exists (select 1 from public.subject_students e join public.students s using(student_id)
                        where e.subject_id = p_subject and s.enrollment_number = i.enrollment_number);
    return jsonb_build_object('invites',result);
end;
$$;

create function public.classroom_accept(p_student bigint, p_subject bigint, p_code uuid)
returns text language plpgsql security invoker set search_path = '' as $$
declare num text;
begin
    perform 1 from public.subjects where subject_id = p_subject for update;
    if not found then return 'invalid'; end if;
    select enrollment_number into num from public.students where student_id = p_student for share;
    if num is null then return 'profile'; end if;
    delete from public.subject_invitations
      where subject_id = p_subject and enrollment_number = num
        and code = p_code and expires_at > clock_timestamp();
    if not found then return 'invalid'; end if;
    insert into public.subject_students(subject_id,student_id)
        values(p_subject,p_student) on conflict do nothing;
    return 'joined';
end;
$$;
revoke execute on function public.classroom_invite(bigint,bigint,text[]),
    public.classroom_accept(bigint,bigint,uuid) from public, anon, authenticated;
grant execute on function public.classroom_invite(bigint,bigint,text[]),
    public.classroom_accept(bigint,bigint,uuid) to service_role;

-- Report roster changes while the teacher displays the QR.
create or replace function public.classroom_review(p_teacher bigint, p_subject bigint)
returns jsonb language sql stable security invoker set search_path = '' as $$
    select jsonb_build_object('session', (
        select jsonb_build_object(
            'id', s.id, 'opened_at', s.opened_at, 'closes_at', s.closes_at, 'closed_at', s.closed_at,
            'verified', s.verified, 'radius_m', s.radius_m,
            'open', s.closed_at is null and s.closes_at > statement_timestamp(),
            'roster_size', (select count(*) from public.subject_students e where e.subject_id = s.subject_id),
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

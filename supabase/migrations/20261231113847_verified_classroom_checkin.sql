-- Existing sessions keep their original review flow. All checks run through
-- the Streamlit backend, with the original signed-in teacher or student ID.
alter table public.attendance_sessions
    add column verified boolean not null default false,
    add column radius_m integer,
    add column room_lat double precision,
    add column room_lon double precision,
    add column display_token uuid,
    add column token_until timestamptz;

-- Clear short-lived secrets and the opt-in room location on closure, including
-- early closure, cancellation and the finalization of an expired session.
create function public.classroom_clear_private() returns trigger
language plpgsql security invoker set search_path = '' as $$
begin
    if new.closed_at is not null or new.cancelled_at is not null or new.finalized_at is not null then
        new.room_lat := null;
        new.room_lon := null;
        new.display_token := null;
        new.token_until := null;
    end if;
    return new;
end;
$$;
create trigger clear_private_before_close before update of closed_at, cancelled_at, finalized_at
    on public.attendance_sessions for each row execute function public.classroom_clear_private();

create function public.classroom_start_verified(
    p_teacher bigint, p_subject bigint, p_minutes integer,
    p_radius integer, p_lat double precision, p_lon double precision, p_accuracy double precision
)
returns text language plpgsql security invoker set search_path = '' as $$
declare result text;
begin
    if p_radius is not null then
        if p_radius not in (50, 100, 200, 500) or p_lat is null or p_lon is null
           or p_lat not between -90 and 90 or p_lon not between -180 and 180
           or p_accuracy is null or p_accuracy <= 0 or p_accuracy > least(p_radius, 100)
           then return 'location'; end if;
    elsif p_lat is not null or p_lon is not null or p_accuracy is not null then
        return 'location';
    end if;
    result := public.classroom_start(p_teacher, p_subject, p_minutes);
    if result <> 'started' then return result; end if;
    update public.attendance_sessions
    set verified = true, radius_m = p_radius,
        room_lat = round(p_lat::numeric, 4), room_lon = round(p_lon::numeric, 4)
    where subject_id = p_subject and finalized_at is null and cancelled_at is null;
    return 'started';
end;
$$;

-- Only the teacher who owns this class can request a code. Multiple displays
-- share one server deadline. An expired code fails even if nobody refreshed.
create function public.classroom_qr(p_teacher bigint, p_session uuid)
returns jsonb language plpgsql security invoker set search_path = '' as $$
declare s public.attendance_sessions%rowtype; t timestamptz;
begin
    select a.* into s from public.attendance_sessions a
    join public.subjects u on u.subject_id = a.subject_id
    where a.id = p_session and u.teacher_id = p_teacher and a.verified for update of a;
    if not found or s.closed_at is not null or s.cancelled_at is not null
       or s.finalized_at is not null then return '{"open":false}'::jsonb; end if;
    t := clock_timestamp();
    if t >= s.closes_at then
        update public.attendance_sessions set closed_at = closes_at where id = s.id;
        return '{"open":false}'::jsonb;
    end if;
    if s.token_until is null or t >= s.token_until then
        update public.attendance_sessions set display_token = gen_random_uuid(),
            token_until = least(t + interval '30 seconds', s.closes_at)
        where id = s.id returning * into s;
    end if;
    return jsonb_build_object('open', true, 'code', s.display_token,
                              'seconds', extract(epoch from (s.token_until - t)));
end;
$$;

-- A location is compared once, without adding any student coordinates to
-- attendance data. Keep the distance calculation in the database.
create function public.classroom_checkin_verified(
    p_student bigint, p_session uuid, p_code uuid, p_lat double precision,
    p_lon double precision, p_accuracy double precision
)
returns text language plpgsql security invoker set search_path = '' as $$
declare s public.attendance_sessions%rowtype; t timestamptz; h double precision;
begin
    select * into s from public.attendance_sessions where id = p_session for share;
    if not found or not s.verified or s.closed_at is not null or s.cancelled_at is not null
        or s.finalized_at is not null then return 'closed'; end if;
    perform 1 from public.subject_students where student_id = p_student
        and subject_id = s.subject_id for key share;
    if not found then return 'denied'; end if;
    t := clock_timestamp();
    if t >= s.closes_at then return 'closed'; end if;
    if exists(select 1 from public.attendance_checkins where session_id = s.id
            and student_id = p_student) then return 'already'; end if;
    if p_code is null or p_code is distinct from s.display_token
        or s.token_until is null or t >= s.token_until then return 'qr'; end if;
    if s.radius_m is not null then
        if s.room_lat is null or s.room_lon is null or p_lat is null or p_lon is null
           or p_lat not between -90 and 90 or p_lon not between -180 and 180
           or p_accuracy is null or p_accuracy <= 0 or p_accuracy > least(s.radius_m, 100)
           then return 'location'; end if;
        h := sin(radians(p_lat - s.room_lat) / 2)^2 +
             cos(radians(s.room_lat)) * cos(radians(p_lat)) *
             sin(radians(p_lon - s.room_lon) / 2)^2;
        if 12742000 * asin(sqrt(least(1.0, greatest(0.0, h)))) > s.radius_m then
            return 'outside';
        end if;
    end if;
    insert into public.attendance_checkins(session_id, student_id) values(s.id, p_student)
        on conflict do nothing;
    if not found then return 'already'; end if;
    return 'submitted';
end;
$$;

-- Expose requirements, never the code or room coordinates, to the dashboard.
create or replace function public.classroom_review(p_teacher bigint, p_subject bigint)
returns jsonb language sql stable security invoker set search_path = '' as $$
    select jsonb_build_object('session', (
        select jsonb_build_object(
            'id', s.id, 'opened_at', s.opened_at, 'closes_at', s.closes_at, 'closed_at', s.closed_at,
            'verified', s.verified, 'radius_m', s.radius_m,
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

create or replace function public.classroom_student(p_student bigint)
returns jsonb language sql stable security invoker set search_path = '' as $$
    select jsonb_build_object('sessions', coalesce(jsonb_agg(jsonb_build_object(
        'id', s.id, 'subject_id', s.subject_id, 'closes_at', s.closes_at,
        'verified', s.verified, 'radius_m', s.radius_m,
            'open', s.closed_at is null and s.closes_at > statement_timestamp(),
        'submitted', c.student_id is not null
    )), '[]'::jsonb))
    from public.attendance_sessions s
    join public.subject_students e on e.subject_id = s.subject_id and e.student_id = p_student
    left join public.attendance_checkins c on c.session_id = s.id and c.student_id = p_student
    where s.finalized_at is null and s.cancelled_at is null;
$$;

create or replace function public.classroom_checkin(p_student bigint, p_session uuid)
returns text language plpgsql security invoker set search_path = '' as $$
declare s public.attendance_sessions%rowtype;
begin
    select * into s from public.attendance_sessions where id = p_session for share;
    if not found or s.closed_at is not null or s.finalized_at is not null
       or s.cancelled_at is not null then return 'closed'; end if;
    if s.verified then return 'verification'; end if;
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

revoke execute on function public.classroom_clear_private(),
    public.classroom_qr(bigint,uuid),
    public.classroom_start_verified(bigint,bigint,integer,integer,double precision,double precision,double precision),
    public.classroom_checkin_verified(bigint,uuid,uuid,double precision,double precision,double precision)
    from public, anon, authenticated;
grant execute on function
    public.classroom_qr(bigint,uuid),
    public.classroom_start_verified(bigint,bigint,integer,integer,double precision,double precision,double precision),
    public.classroom_checkin_verified(bigint,uuid,uuid,double precision,double precision,double precision)
    to service_role;

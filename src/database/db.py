import bcrypt

from src import report_options
from src.database.config import supabase

from src.subject_codes import SubjectCodeError, clean_code, code_pattern


def hash_pass(password):
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

def check_pass(pwd, hashed):
    return bcrypt.checkpw(pwd.encode(), hashed.encode())

def check_teacher_exists(username):
    # check for unique username, return false when username is already take

    response = supabase.table("teachers").select("username").eq("username",username).execute()
    return len(response.data) > 0




def create_teacher(username, password, name):
    data = {"username" : username, "password" : hash_pass(password), "name": name}
    response = supabase.table("teachers").insert(data).execute()
    return response.data


def teacher_login(username, password):
    response = supabase.table("teachers").select("*").eq("username",username).execute()

    if response.data:
        teacher = response.data[0]
        if check_pass(password,teacher['password']):
            return teacher
    return None


def get_all_students():
    response = supabase.table('students').select("*").execute()
    return response.data


def create_student(new_name, face_embedding=None, voice_embedding=None):
    data = {'name': new_name, 'face_embedding':face_embedding, 'voice_embedding': voice_embedding}
    response = supabase.table('students').insert(data).execute()

    return response.data


def find_subject_by_code(value):
    code = clean_code(value)
    response = (
        supabase.table("subjects")
        .select("subject_id, name, subject_code, section")
        .filter("subject_code", "imatch", code_pattern(code))
        .limit(2)
        .execute()
    )
    if not response.data:
        return None
    if len(response.data) != 1:
        raise SubjectCodeError(
            "More than one subject uses this code. Ask your teacher for a unique code."
        )
    subject = response.data[0]
    if subject["subject_code"].strip().casefold() != code.casefold():
        return None
    return subject


def create_subject(subject_code, name, section, teacher_id):
    code = clean_code(subject_code).upper()
    if find_subject_by_code(code) is not None:
        raise SubjectCodeError(
            "That subject code is already in use. Choose a different code."
        )
    data = {
        "subject_code": code,
        "name": name.strip(),
        "section": section.strip(),
        "teacher_id": teacher_id,
    }
    return supabase.table("subjects").insert(data).execute().data


def get_teacher_subjects(teacher_id):
    response = supabase.table('subjects').select("*, subject_students(count), attendance_logs(timestamp)").eq("teacher_id", teacher_id).execute()

    subjects = response.data

    for sub in subjects:
        sub['total_students'] = sub.get("subject_students", [{}])[0].get('count', 0) if sub.get('subject_students') else 0
        attendance = sub.get('attendance_logs', [])
        unique_sessions = len(set(log['timestamp'] for log in attendance))
        sub['total_classes'] = unique_sessions

        sub.pop('subject_students', None)
        sub.pop('attendance_logs', None)

    return subjects


def is_enrolled(student_id, subject_id):
    result = (
        supabase.table("subject_students")
        .select("student_id")
        .eq("subject_id", subject_id)
        .eq("student_id", student_id)
        .limit(1)
        .execute()
    )
    return bool(result.data)


def enroll_student_to_subject(student_id, subject_id):
    data = {"student_id": student_id, "subject_id": subject_id}
    response = supabase.table('subject_students').insert(data).execute()
    return response.data

def unenroll_student_to_subject(student_id, subject_id):
    response = supabase.table('subject_students').delete().eq('subject_id', subject_id).eq('student_id', student_id).execute()
    return response.data


def get_student_subjects(student_id):
    response = supabase.table('subject_students').select('*, subjects(*)').eq('student_id', student_id).execute()

    return response.data
    
def _attendance_pages(make_query):
    # PostgREST may return fewer than the requested 500 records per page.
    rows = []
    expected = None
    while True:
        page = make_query().order("id").range(len(rows), len(rows) + 499).execute()
        if (
            page.count is None
            or page.data is None
            or (expected is not None and page.count != expected)
        ):
            raise ValueError("Attendance changed while loading")
        expected = page.count
        rows.extend(page.data)
        if len(rows) == expected:
            return rows
        if not page.data or len(rows) > expected:
            raise ValueError("Incomplete attendance")


def _decision_fields():
    return "is_present,is_late" if report_options.EXTENDED else "is_present"


def get_student_attendance(student_id):
    return _attendance_pages(
        lambda: (
            supabase.table("attendance_logs")
            .select(
                f"id,timestamp,subject_id,student_id,session_id,{_decision_fields()},"
                "subjects!inner(name,subject_code,section)",
                count="exact",
            )
            .eq("student_id", student_id)
        )
    )


def get_attendance_for_teacher(teacher_id, *, details=False):
    fields = (
        f"id,timestamp,subject_id,session_id,student_id,{_decision_fields()},"
        "subjects!inner(name,subject_code,section,teacher_id)"
    )
    if details:
        fields += ",students(name,enrollment_number)" if report_options.EXTENDED else ",students(name)"
    return _attendance_pages(
        lambda: (
            supabase.table("attendance_logs")
            .select(fields, count="exact")
            .eq("subjects.teacher_id", teacher_id)
        )
    )


def get_saved_roll(teacher_id, subject_id, session_id):
    return _attendance_pages(
        lambda: (
            supabase.table("attendance_logs")
            .select(
                f"id,student_id,{_decision_fields()},students(name),subjects!inner(teacher_id),"
                "attendance_sessions!inner(revision)",
                count="exact",
            )
            .eq("subjects.teacher_id", teacher_id)
            .eq("subject_id", subject_id)
            .eq("session_id", session_id)
        )
    )


def get_face_roster(subject_id=None, *, include_faces=True):
    """Load the minimum fields for one scan, across Supabase result pages."""
    rows = {}
    offset = 0
    expected = None
    fields = "student_id,name,face_embedding" if include_faces else "student_id,name"
    while True:
        if subject_id is None:
            query = supabase.table("students").select(fields, count="exact")
        else:
            query = (
                supabase.table("subject_students")
                .select(f"student_id,students({fields})", count="exact")
                .eq("subject_id", subject_id)
            )
        page = query.order("student_id").range(offset, offset + 499).execute()
        if page.count is None or page.data is None:
            raise ValueError("Incomplete roster")
        if expected is None:
            expected = page.count
        if page.count != expected:
            raise ValueError("Roster changed during scan")
        for row in page.data:
            student = row if subject_id is None else row["students"]
            if not student or student.get("student_id") is None:
                raise ValueError("Incomplete roster")
            rows[int(student["student_id"])] = student
        offset += len(page.data)
        if offset >= page.count:
            return list(rows.values())
        if not page.data:
            raise ValueError("Incomplete roster")


def get_profile(student_id):
    return (
        supabase.table("students")
        .select("enrollment_number,semester,department")
        .eq("student_id", student_id)
        .single()
        .execute()
        .data
    )


def save_profile(student_id, number, semester, department):
    result = (
        supabase.table("students")
        .update({"enrollment_number": number, "semester": semester, "department": department})
        .eq("student_id", student_id)
        .select("student_id")
        .execute()
    )
    return result.data == [{"student_id": student_id}]


def invite_students(teacher_id, subject_id, numbers):
    return supabase.rpc("classroom_invite", {
        "p_teacher": teacher_id, "p_subject": subject_id, "p_numbers": numbers
    }).execute().data["invites"]


def accept_registration(student_id, subject_id, code):
    return supabase.rpc("classroom_accept", {
        "p_student": student_id, "p_subject": subject_id, "p_code": code
    }).execute().data


def reports_available():
    """Check schema and joins without reading an account. Log IDs are primary keys."""
    fields = f"{_decision_fields()},subjects!inner(teacher_id,subject_code)"
    fields += (
        ",students(enrollment_number,semester,department)"
        if report_options.EXTENDED else ",students(name)"
    )
    response = (
        supabase.table("attendance_logs")
        .select(fields)
        .is_("id", "null")
        .limit(1)
        .execute()
    )
    return response.data == []

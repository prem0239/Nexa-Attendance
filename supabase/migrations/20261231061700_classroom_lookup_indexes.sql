-- Roster lookup starts with the student on the student portal. The existing
-- enrollment primary key covers the opposite direction for a teacher's roster.
create index subject_students_student_subject_idx on public.subject_students(student_id, subject_id);
create index subjects_teacher_subject_idx on public.subjects(teacher_id, subject_id);
create index attendance_logs_student_id_idx on public.attendance_logs(student_id, id);
create index attendance_logs_subject_id_idx on public.attendance_logs(subject_id, id);

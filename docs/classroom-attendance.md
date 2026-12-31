# Classroom attendance

## Phase 3 · Verified check-in

New sessions default to **Require a live face check and rotating QR**. A teacher can turn that off before starting to use the original signed-in check-in. Existing sessions keep their original mode. **Require students to be nearby** starts off. It is available only for verified sessions.

- For a location check, choose 50, 100, 200 or 500 meters and select **Use my location and start session** in the classroom. Allow location access. The room center is rounded to four decimal places. The server clears it when the session closes, is cancelled or is saved. If a teacher leaves before expiry, reopen the session to finish closing it.
- Display the changing QR on the teacher screen. Each code lasts up to 30 seconds, ending earlier if the session closes. Multiple teacher tabs share a code. The subject invitation is only for enrollment.
- After **Mark present**, students select **Start live face check**, look forward, turn slightly and open their mouth in the order shown, then face forward again. Allow about eight seconds and keep others out of the frame. The server checks all four frames against the signed-in student's enrolled profile. Sign-in itself still takes one photo.
- Scan the attendance QR within 90 seconds. If the class requires location, allow one current reading when opening the scanner. Tap **Scan QR** if automatic scanning is unavailable. **Flip camera** changes cameras. A wrong or expired code allows another scan within the remaining time. After a timeout, restart from **Mark present**.
- The app checks location against the radius using the database clock for QR deadlines. A reading must be recent and its reported accuracy must be within the smaller of 100 meters and the selected radius. No student coordinates, camera frames or motion measurements are written to attendance records.
- **How it works → Check connection** checks all three services and reports browser features without asking for device permissions. If a camera, movement or location check fails, ask the teacher for manual review. Missing a check never marks a student absent.

The randomized motion test is a basic liveness check. It can still be fooled by prepared media or virtual cameras. A QR can be relayed and device locations can be inaccurate or manipulated. Teacher review remains necessary. Test with consenting volunteers on real phones before relying on these checks for decisions.

## Run a class

1. The teacher selects **Attendance**, chooses a subject and sets the check-in duration. Select **Start session** or the location option above. The default is ten minutes. The deadline is enforced by PostgreSQL and displayed in Indian Standard Time.
2. Students sign in with one front-facing camera photo. New students still register with five views and join the subject with its code or invitation. Under **My subjects**, select **Refresh sessions** and then **Mark present** on the right subject. A check-in stays pending until the teacher saves the class. Repeated taps count once.
3. The teacher can add up to six photos during the window. Include a closer view of each row if faces at the back look small. Refresh for the latest check-in count. Choose **Close check-in** or refresh after expiry. One unfinished session per subject remains available until saved or cancelled.
4. Select **Review with photos** to combine photos and check-ins, or **Review check-ins** for roll call. Check the numbered boxes and the source for each student. A strong photo match suggests **Present**. A check-in alone, an uncertain face or a missing face needs a teacher decision. When a person is unknown the app does not suggest a name.
5. Set every **Review** cell to **Present** or **Absent** before **Save attendance**. Records use the class start time. A roster change during review requires a fresh review. Cancelling a pending session leaves no attendance records. The cancelled session and its check-ins remain in the database.
6. To fix a saved class, open **Records**, choose the saved session, select **Correct attendance**, edit the status and select **Save corrections**. Corrections update the original class with its historical roster. If another teacher tab saved first, reopen the record. Earlier attendance without session IDs remains visible and read-only.

For classes without a check-in window, choose **Manual attendance**, **Add photos** or **Record voices** directly. Class photos stay in the teacher’s Streamlit session. Signing out or reloading may clear them. Only check-ins and saved decisions persist. A camera photo or check-in cannot prove physical presence. Verify the class in person before saving.

## Deploy to an existing NexaAttend database

- Use the original project containing teachers, students, subjects, subject_students and attendance_logs. Keep the database URL and a private backend key in the Streamlit app settings. The settings are named `SUPABASE_URL` and `SUPABASE_SECRET_KEY`. Never put keys in Git or a browser client.
- Apply [classroom_sessions](../supabase/migrations/20261231061500_classroom_sessions.sql) once. It adds session and check-in tables, a nullable session reference on attendance logs and server-only functions. The Streamlit server authenticates the user and submits the actor ID. Database functions check ownership, membership, expiry, exact roster, duplicates and edit revision. A final save is one transaction.
- Verify that Streamlit uses the service role on the same project. Then apply [server_only_access](../supabase/migrations/20261231061600_server_only_access.sql). This removes anonymous and direct authenticated client access and enables row security on the original tables. Existing clients using public keys need migration to a trusted server first.
- Apply [classroom lookup indexes](../supabase/migrations/20261231061700_classroom_lookup_indexes.sql) for teacher subjects, student memberships and attendance history. These cover the [foreign keys used for lookups](https://supabase.com/docs/guides/database/database-linter?lint=0001_unindexed_foreign_keys).
- Apply [verified classroom check-in](../supabase/migrations/20261231113847_verified_classroom_checkin.sql). Only server calls can start verified sessions or validate codes. The old check-in path rejects verified sessions.
- Deploy the classroom release. From the welcome page, select **How it works → Check connection**. This checks the teacher, student and QR functions with empty IDs and writes no records. Confirm a teacher and an enrolled student can complete the flow using fictional test accounts. Verify the pending check-in does not change totals and a correction does not count twice.
- For an application rollback, use the rollback branch for the preceding classroom release. Keep the schema, permissions and backend credentials in place. Complete or cancel outstanding sessions before a planned rollback. Earlier releases cannot see pending check-ins.

## Database checks

Supabase may flag [row security without policies](https://supabase.com/docs/guides/database/database-linter?lint=0008_rls_enabled_no_policy). This is deliberate. The Streamlit backend uses a private key, and browser clients have no direct table access. New tables may also show [unused indexes](https://supabase.com/docs/guides/database/database-linter?lint=0005_unused_index) until there is representative traffic. Check actual query usage before removing any indexes.

## Test offline

Run `python -m unittest discover -s tests` with the app dependencies. Run `node --test tests/verification.test.mjs` to exercise the browser component with simulated media and location services. The dashboard tests use Streamlit and a local mock HTTP transport. The SQL assertions use fictional records and require an empty disposable PostgreSQL instance with permission to create test roles. Never run the fixture on an existing project.

```sh
sed -e '/^-- APPLY MIGRATION/r supabase/migrations/20261231061500_classroom_sessions.sql' \
    -e '/^-- APPLY MIGRATION/r supabase/migrations/20261231061600_server_only_access.sql' \
    -e '/^-- APPLY MIGRATION/r supabase/migrations/20261231061700_classroom_lookup_indexes.sql' \
    -e '/^-- APPLY MIGRATION/r supabase/migrations/20261231113847_verified_classroom_checkin.sql' \
    tests/classroom_sessions.sql | psql -X -v ON_ERROR_STOP=1 -d nexa_disposable_test
```

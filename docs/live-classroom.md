# Live classroom scan and attendance outlook

Choose **Preview live scan** on the welcome page to explore fictional results. It never opens a camera. For a real scan, sign in as a teacher, open **Attendance**, choose your subject and select **Live video**. Close any open check-in first. Students can continue to sign in with one photo.

## In the classroom

1. Get permission from everyone in the frame. Use manual attendance for anyone who opts out. Select **Start camera** to frame the group. The preview stays in your browser. Flip cameras before scanning if necessary.
2. Select **Begin scan**. Hold the camera steady in good light, then move slowly across the group. The browser sends one JPEG at a time to the app server. It waits for each result before sending the next. Six frames is the maximum. Use **Stop camera** to pause or close the dialog to discard the scan.
3. Check the counters. A strong match for one enrolled student in two different frames suggests **Present**. A single sighting, an unclear face, an unknown face and a check-in alone do not confirm attendance. Repeated copies of the same decoded frame cannot add evidence. Detections can count the same person across frames. The suggested count counts each student once.
4. Select **Review roster**. Verify each suggestion and resolve every remaining row. You can mark students present, late or absent. A missed face never records an absence. Choose **Save attendance** to commit the reviewed roll or **Discard scan** to exit. A timed review uses the existing session. A standalone review reuses its save ID if you retry. Use **Records** for corrections.
5. The camera scan expires after three minutes. Review has a separate 30-minute window. For a failed or timed-out scan, close the dialog and start again. In a large classroom, prefer closer group photos or manual review when six samples do not cover the room.

## Data and limits

The app uses the existing roster-scoped face index, quality filters and match thresholds. It releases camera tracks on stop, completion, timeout, navigation away and dialog dismissal. No microphone is requested. The server processes frames in memory. It does not save video, frame images or fresh descriptors to the database. Frame details and the optional scan-count CSV contain aggregate counts only.

A repeated match is a suggestion. It cannot prove physical presence, detect all replays, or distinguish every lookalike. Test on the intended devices with consenting volunteers and verify suggestions against the class. Use the separate verified check-in for its motion and QR workflow.

## Class attendance outlook

Teachers can open **Reports**, select a single subject and keep **All students** selected. The estimate uses the last 12 to 30 saved group classes within the dates chosen. Each eligible class has at least two students with recorded decisions. Late counts toward attendance. Group rates get equal weight.

For each of the last four classes the app compares a rolling three-class average with ridge regression trained only on earlier three-class windows. It uses regression if it lowers mean absolute error by more than one percentage point. The displayed error comes from those same four comparisons, so it can be optimistic. The estimate helps plan a class and never predicts an individual's behaviour or writes attendance.

## Validation

Run the Python unit tests and both Node suites from the repository root with the app dependencies installed.

```sh
python -m unittest discover -s tests
node --test tests/*.test.mjs
```

Pre-release browser checks exercise a simulated camera and fictional roster on a loopback app. Public checks only use the demo and read-only connection probes. No new database migration, external inference service or credentials are required.

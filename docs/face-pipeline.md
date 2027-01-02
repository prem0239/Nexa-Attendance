# Face detection and attendance review

## Classroom sessions

See [Classroom attendance](classroom-attendance.md) for rotating QR codes, the separate live motion check, optional location, teacher review and deployment.

## What changes for students and teachers

- Existing accounts keep their 128-value Dlib profile. Select **Sign in** and take one front-facing camera photo. A clear, unique match opens your dashboard immediately. A failed attempt resets the camera for a retake.
- New accounts use three photos. Face the camera for the first photo, turn slightly to either side for the second, then turn slightly the other way for the third. Keep both eyes visible. Each accepted photo advances automatically and gives you five minutes for the next step. If your camera stalls, choose **Restart camera** or use **Upload photo** for photos 2 and 3. The upload choice carries over to the next step. A failed photo keeps your accepted views. Use **Retake previous photo** to go back one step.
- After the third photo, add an optional voice recording and select **Create account**. The app saves the average of the three consistent descriptors in the existing profile field. The camera photos stay out of the database. Existing students can continue to sign in with one photo.
- Teachers select a subject, add photos and select **Analyze photos**. Green boxes suggest a match. Orange boxes flag issues. A source like “Photo 2 #3 (0.320)” points to face 3 in photo 2. The number in parentheses is a distance. Smaller distances indicate closer matches.
- Check every suggestion, especially if visitors are in the room. Click any **Status** cell to correct it. Set each **Review** row to **Present**, **Late** or **Absent** after checking the student. A missed face alone cannot record an absence. To retake a group photo, close the dialog and add another photo, or discard the set and start again.
- A student appearing in several photos has one row. If two boxes claim the same ID in one photo, neither box supplies a match from that photo. Separate class sessions still have separate attendance records.

## Model and decisions

The bundled [OpenCV YuNet detector](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet) runs locally using OpenCV 4. Its license is in [YuNet-LICENSE.txt](../src/models/YuNet-LICENSE.txt). The SHA-256 of face_detection_yunet_2023mar.onnx is `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4`.

For group photos the detector checks the full frame and enlarged, overlapping crops. Overlapping boxes are merged before identifying anyone. It checks quality on the original pixels and compares descriptors against the selected roster in batches. Enlarging a crop can reveal a face without providing enough detail to identify it.

The app corrects phone orientation, checks the face crop for size, exposure and sharpness, and uses Dlib landmarks to estimate pose and compute aligned descriptors. A fresh index searches all available profiles for student access, or just the selected roster for classroom photos. The unused SVM training step has been removed.

The initial match distance limit is 0.46. When multiple IDs exist, the next nearest student must be at least 0.065 farther away. Distances above the limit through 0.55 and small margins go to review. Distances beyond 0.55 are unknown. Registration checks all three descriptors and their average for possible duplicates. These starting values need validation on the intended cameras and roster sizes. One-person rosters have no second candidate.

A bad nonempty profile blocks student access until corrected, so a partial search cannot grant access or create a duplicate. A teacher can still confirm attendance manually. One photo cannot prove liveness or rule out a replay using a print or screen. Use an independent authentication factor before relying on face sign-in for sensitive records.

## Test and calibrate

From the repository root, run the regression tests with the app dependencies installed.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests
```

Use consented, single-person photos stored privately outside Git. Choose anonymous IDs. For each evaluation directory, arrange the files like this.

| Path | Contents |
| --- | --- |
| `enroll/001.jpg` | One frontal reference per ID that the legacy detector can enroll |
| `known/001/a.jpg` | A new capture for ID 001 on another occasion |
| `unknown/a.jpg` | A person with no enrollment reference in this set |

Use multiple identities, similar-looking volunteers, different lighting, glasses and camera distances. Keep calibration and final test photos separate. Never use transformations of enrollment photos to estimate accuracy. The tool rejects exact pixel duplicates within a run.

```sh
python -m scripts.evaluate_faces /private/calibration --sweep
python -m scripts.evaluate_faces /private/held-out
```

The first command compares candidate thresholds. Choose the distance and gap on calibration data, prioritizing fewer wrong IDs and unknown acceptances while tracking correct matches and unusable scans. Update the constants in `src/pipelines/face_matching.py` before running the held-out set. The tool prints aggregate counts and does not change app settings, save descriptors or connect to Supabase.

Both runs use the same legacy enrollment profiles. The baseline uses the previous frontal detector and 0.55 nearest-neighbor rule. This comparison measures individual photos. Test full sign-in and classroom attendance separately with volunteers and a staging database. Compare proposed matches against a manually verified class list before corrections. Count missed visible faces, wrong IDs, mistaken visitors, duplicates and manual reviews. Test small and large classes separately.

## Rollback

Classroom sessions require the [database upgrade](classroom-attendance.md). To roll back the UI, redeploy the previous commit with its requirements and keep server-only database credentials. New accounts use the same profile format. Rolling back code leaves saved accounts and attendance records in place.

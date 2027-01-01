# Phase 5 · Attendance assistant

On the welcome page, choose **Try the assistant** for a fictional Database Systems class. In Student view, 7 of 10 marks count as attended. Ask “How many classes do I need?” to see why two more would make 9 of 12, or 75%. In Teacher view, choose **Review patterns** or **Draft reminders**. The sample never queries a roster.

## Use your saved attendance

1. Sign in and open **Assistant** in your student or teacher dashboard. Save at least one attendance decision first.
2. Choose a subject, date range in India and a target. Teachers can select a student. Leave the filters open for a summary across subjects. Use the selectors for names, dates and subjects. Subject numbers distinguish courses with the same name without displaying an invitation code.
3. Read the overview or choose a suggested next step. Ask one short question in English. A percentage in a question overrides the default for that answer. Changing a filter or leaving the tab resets the question. Choose **Refresh attendance** to include corrections. You can export the answer table as CSV. Keep downloaded records private.

| Example | Result |
| --- | --- |
| How am I doing? | Saved totals and the effect of another absence in each subject |
| Help me catch up | Consecutive classes needed and how many can be missed |
| What if I attend 3 and miss 1 at 80%? | The same scenario applied separately to each selected student and subject |
| Is my attendance getting better? | Rates for the last two recorded weeks and earlier weekly totals |
| Who is below 75%? | Below-target student and subject pairs in the current selection |
| Review patterns | Teacher check of the latest three absences or frequent late arrivals |
| Draft reminders | Teacher-only drafts for below-target results, one recipient at a time |

The target is a planning preference. A late arrival counts as attended. A pending check-in does not count. Projections use the specified scenario, not a prediction of anyone’s behaviour. Rates are rounded down for display. The target test uses the exact totals. A selected date range is a separate calculation and may differ from a full-term result.

## How it works

- The portal reads the same saved decisions as Reports and verifies ownership using the signed-in teacher or student ID. Queries with another account’s rows or duplicate decisions fail before analysis.
- Quick actions map directly to tools. A small server-side nearest-neighbour classifier matches English phrases using TF-IDF word and word-pair features. Fixed rules validate operations, role, percentages and counts. Ambiguous or unsupported wording can produce a clarification or an incorrect tool choice. Choose a button to specify the task directly. Use digits for scenarios, with up to 1,000 attended and 1,000 missed classes.
- The overview checks the selected student and subject pairs, calculates recovery or remaining allowance, and simulates one more absence. It checks teacher review criteria when enough records exist. It suggests a next action according to the results. Open **How this was calculated** to inspect the analysis steps.
- Review finds three absences in the latest three recorded classes or at least three late arrivals in the latest five for the same student and subject. Verify the roll before following up. These patterns cannot establish fraud. No message is sent, disciplinary decision taken or attendance changed by the assistant.
- Analysis runs when the page is opened or used. It does not run in the background. The app uses a fixed local example index and arithmetic, with no external AI service, API key, biometric input or new database tables. A question stays in the current session only. When several drafts are available, choose one recipient. The preview follows that student and subject on refresh and closes if the recipient drops off the list. Avoid entering identifying or sensitive information.

## Release checks

Use the existing Phase 4 deployment and dependencies. Run the Python test suite with `python -m unittest discover -s tests` and the browser component suite with `node --test tests/verification.test.mjs`. Use only fictional records for integration tests. Test both preview roles, then use **How it works → Check connection**. No migration or secret change is required. Reverting the application to its pre-Phase 5 commit leaves the existing database intact.

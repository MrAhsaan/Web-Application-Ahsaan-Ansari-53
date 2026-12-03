# SkillBridge API smoke-test checklist

Use the browser while logged in, or a REST client that preserves the session cookie.

1. `GET /api/health` should return `{"ok": true, ...}`.
2. Create a **student** account and choose a target career domain. The first-time student flow should open the baseline assessment.
3. `GET /api/assessment/questions?role=analyst` should return 12 open-ended workplace scenarios: the first 6 are domain cases and the last 6 are soft-skill cases. Repeat for `bi`, `python` and `frontend`.
4. `POST /api/assessment/submit` with `role` and text answers keyed `"1"` through `"12"`. The response should include `score`, `domain_score`, `soft_skills_score` and `skill_scores`. Leaving out an answer should return HTTP 400. These scores are rubric-based coaching estimates, not AI/human grading.
5. `GET /api/dashboard?role=analyst` should reflect that student's saved skill results after the assessment.
6. Upload a project through the assessment-page form, or send multipart form data to `POST /api/project-uploads` with `title`, `project_file`, and optional `description` / `github_url`. The file limit is 20 MB and the selected career domain is stored with the upload.
7. `GET /api/project-uploads` should list the student's upload and provide a download URL.
8. Create a mentor account from the Admin Portal (see the admin setup section below). Mentor Studio's student selector should list only students. Schedule a mentoring session; the student should see it in **Meetings & sessions**.
9. Create a recruiter account from the Admin Portal. The recruiter should see candidates, select **View Skill Passport & reviews**, and inspect that student's skills, project links/files and mentor reviews. Schedule an interview; the student should see it in **Meetings & sessions**.
10. A student must not be able to download another student's uploaded file. Mentor/recruiter candidate detail routes require the appropriate role.

The app stores assessment results and scheduled meetings in SQLite. Project files are stored in `uploads/`. Back up both `skillbridge.db` and `uploads/` to preserve local submissions. Job cards are illustrative demo records, not verified live vacancies.


## Admin Portal checks
1. Create an administrator from the terminal with `python -m flask --app app create-admin`; then log in and confirm the Admin Portal appears.
2. A student/mentor/recruiter account must receive HTTP 403 from `GET /api/admin/summary` and `GET /api/admin/users`.
3. Public `POST /api/auth/signup` with `role: "mentor"`, `"recruiter"`, or `"admin"` must return HTTP 400; student signup should still succeed.
4. As admin, confirm `GET /api/admin/summary` includes counts for active/inactive accounts, students, mentors, recruiters, assessments, submissions, uploads, meetings and reviews.
5. As admin, `POST /api/admin/users` should create a mentor/recruiter with a password of at least 12 characters; duplicate emails and unsupported roles should be rejected.
6. As admin, `PATCH /api/admin/users/<id>` should allow changing a non-admin's role or active status. It must reject self-edits and edits to admin accounts.
7. Deactivate a test student; that account's next API request should return HTTP 401 and login should fail. Reactivate the account from a different admin session and verify login works again.
8. Apply role/search/status filters in the user directory and check that the result matches the filters.

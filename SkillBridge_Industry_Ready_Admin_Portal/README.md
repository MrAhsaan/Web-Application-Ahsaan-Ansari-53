# SkillBridge — Industry-Ready WebApp

A local academic MVP built with Python, Flask, SQLite, HTML, CSS, JavaScript and REST APIs.

## Run on Windows (VS Code)
1. Extract the ZIP and open the folder containing `app.py` and `requirements.txt` in VS Code.
2. Open **Terminal → New Terminal** in that exact folder.
3. Run these commands in order:
   ```powershell
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install --upgrade pip
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   .\.venv\Scripts\python.exe app.py
   ```
4. Open http://127.0.0.1:5000 in your browser. Keep the terminal open while using the site.

PowerShell activation is not required. If `.venv\Scripts\python.exe` is not found, first run `py -m venv .venv` from the folder containing `app.py`. Do not confuse `.venv` with `.ven`.

### If Flask import fails
The import statement in `app.py` is valid. A `ModuleNotFoundError: No module named 'flask'` usually means the packages were not installed into this project's virtual environment. Run:
```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -c "import flask, werkzeug; print('Flask dependencies are installed')"
```
Package installation requires an internet connection. Do not run `python app.py` with a different global Python if you installed packages into `.venv`.


## Admin Portal
- The Admin Portal is visible only to signed-in administrator accounts and includes account/activity metrics, API health, a searchable user directory, role updates, account activation controls, and staff-account creation. The app generates a temporary secret key when `SECRET_KEY` is not configured, so sessions will reset after a server restart; set a stable, private `SECRET_KEY` for ongoing use.
- Public signup allows student, mentor and recruiter accounts. Admin accounts can only be created with the `create-admin` command. Admin accounts cannot be edited or deactivated from the portal.
- Existing databases are migrated automatically to add the account `is_active` field; inactive accounts cannot log in and existing sessions are rejected.

### Create the first administrator (Windows / VS Code)
Run this command from the folder containing `app.py` while using the project's virtual environment:
```powershell
.\.venv\Scripts\python.exe -m flask --app app create-admin
```
Enter the administrator's name, email, and a password with at least 12 characters when prompted. If the email already belongs to an account, the command promotes that account to administrator and resets its password. Keep this account secure. Then start the app normally and log in through the site; the **Admin Portal** entry appears in the sidebar.

For macOS/Linux, use:
```bash
.venv/bin/python -m flask --app app create-admin
```

For a public HTTPS deployment, configure a long random `SECRET_KEY` and set `SESSION_COOKIE_SECURE=1`. Debug mode is off by default; enable `FLASK_DEBUG=1` only during local development.


### Admin Portal regression tests
With dependencies installed, run from the project root:
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
These tests use an isolated temporary SQLite database and do not modify your normal `skillbridge.db`.

## Student experience
- Student signup includes a target career domain: Data Analyst, Business Intelligence Analyst, Python Developer or Frontend Developer.
- New students are directed to a baseline assessment before continuing to the normal dashboard.
- The assessment uses **12 written workplace scenarios**: 6 selected-domain problems and 6 soft-skill situations covering communication, teamwork, problem-solving, time management, adaptability, and ownership/ethics. These are not MCQs.
- Responses are scored using a transparent, deterministic coaching rubric based on response depth, relevant concepts and structure. It is not an AI model or a human evaluation, and is not a certified hiring score.
- The student's own saved assessment results drive the skill dashboard, readiness estimate, skill gaps and skill passport. Changing the career domain asks the student to complete that domain's baseline assessment.
- Students can submit project links from project cards and upload a project file at the end of the assessment. Uploads are associated with the student's selected domain. Maximum upload size is 20 MB.
- Project suggestions are role-specific, with real-world deliverables and review rubrics.

## Mentor and recruiter modules
- **Industry mentor:** review student project submissions, write constructive feedback, rate submitted work, download uploaded project evidence and schedule mentoring sessions.
- **Recruiter:** browse student candidates, open a selected candidate's Skill Passport, view their role-specific skills, submitted/uploaded projects and mentor reviews, and schedule interviews.
- Mentor and recruiter student selectors are populated only from accounts whose role is `student`; options display `Student: name · email` to make the target explicit.
- **Student:** sees scheduled mentoring sessions and recruiter interviews in the Meetings panel.

## Jobs
The app includes India-focused example listings for each domain and cities/remote locations in India. **They are illustrative demo records, not verified live vacancies.** For a production platform, connect a trusted job feed/API and store application URLs and freshness dates rather than presenting static records as live openings.

## Existing database
The app performs lightweight SQLite migrations for `career_track` and upload domain metadata, and inserts newly added sample projects/jobs without duplicating them. Back up `skillbridge.db` before replacing project files. Keep the database and `uploads/` folder if you need existing accounts and uploaded files.

## Important limitations
- The assessment score is a simple rubric estimate, not AI grading.
- The job records are demo data and should not be represented as live job vacancies.
- This is an academic MVP. Use test credentials and configure a strong `SECRET_KEY` before any public deployment.

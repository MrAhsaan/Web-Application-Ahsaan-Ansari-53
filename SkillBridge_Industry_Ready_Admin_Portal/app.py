import os, sqlite3, json, secrets, uuid
import re
import click
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, jsonify, session, redirect, url_for, g, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, os.environ.get("SKILLBRIDGE_DB", "skillbridge.db"))
app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
# Use SESSION_COOKIE_SECURE=1 when the app is served over HTTPS.
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # 20 MB per request
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
ALLOWED_UPLOADS = {"zip", "pdf", "ppt", "pptx", "doc", "docx", "ipynb", "py", "html", "css", "js", "txt", "csv", "xlsx", "pbix", "png", "jpg", "jpeg"}

ROLES = {"student", "mentor", "recruiter", "admin"}

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db

@app.teardown_appcontext
def close_db(error=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS users (
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
      email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
      role TEXT NOT NULL DEFAULT 'student', career_track TEXT NOT NULL DEFAULT 'analyst', created_at TEXT NOT NULL,
      is_active INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS role_skills (
      id INTEGER PRIMARY KEY AUTOINCREMENT, role_key TEXT NOT NULL,
      skill_name TEXT NOT NULL, target INTEGER NOT NULL,
      UNIQUE(role_key, skill_name)
    );
    CREATE TABLE IF NOT EXISTS assessments (
      id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
      role_key TEXT NOT NULL, score INTEGER NOT NULL, answers_json TEXT NOT NULL,
      created_at TEXT NOT NULL, FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS projects (
      id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
      description TEXT NOT NULL, role_key TEXT NOT NULL, skills TEXT NOT NULL,
      difficulty TEXT NOT NULL, deliverable TEXT NOT NULL, rubric TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS submissions (
      id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
      project_id INTEGER NOT NULL, github_url TEXT DEFAULT '', notes TEXT DEFAULT '',
      status TEXT NOT NULL DEFAULT 'submitted', score INTEGER,
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
      FOREIGN KEY(user_id) REFERENCES users(id), FOREIGN KEY(project_id) REFERENCES projects(id)
    );
    CREATE TABLE IF NOT EXISTS reviews (
      id INTEGER PRIMARY KEY AUTOINCREMENT, submission_id INTEGER NOT NULL,
      mentor_id INTEGER NOT NULL, rating INTEGER NOT NULL, feedback TEXT NOT NULL,
      criteria_json TEXT NOT NULL, created_at TEXT NOT NULL,
      FOREIGN KEY(submission_id) REFERENCES submissions(id), FOREIGN KEY(mentor_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS jobs (
      id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, company TEXT NOT NULL,
      role_key TEXT NOT NULL, location TEXT NOT NULL, description TEXT NOT NULL,
      required_skills TEXT NOT NULL, min_score INTEGER NOT NULL DEFAULT 60
    );
    CREATE TABLE IF NOT EXISTS meetings (
      id INTEGER PRIMARY KEY AUTOINCREMENT, student_id INTEGER NOT NULL,
      organizer_id INTEGER NOT NULL, meeting_type TEXT NOT NULL,
      title TEXT NOT NULL, meeting_date TEXT NOT NULL, meeting_time TEXT NOT NULL,
      duration_minutes INTEGER NOT NULL DEFAULT 30, mode TEXT NOT NULL DEFAULT 'Online',
      meeting_link TEXT DEFAULT '', notes TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'scheduled',
      created_at TEXT NOT NULL, FOREIGN KEY(student_id) REFERENCES users(id),
      FOREIGN KEY(organizer_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS project_uploads (
      id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
      title TEXT NOT NULL, description TEXT DEFAULT '', filename TEXT NOT NULL,
      original_filename TEXT NOT NULL, github_url TEXT DEFAULT '', role_key TEXT NOT NULL DEFAULT 'analyst', status TEXT NOT NULL DEFAULT 'submitted',
      created_at TEXT NOT NULL, FOREIGN KEY(user_id) REFERENCES users(id)
    );
    """)
    # Domain skills are kept separate from the six behavioural/soft-skill dimensions.
    skill_data = {
      "analyst":[("Excel",80),("SQL",85),("Power BI",80),("Python",75),("Statistics",75),("Data interpretation",75)],
      "bi":[("Power BI",85),("SQL",85),("Data modelling",80),("DAX",80),("Excel",75),("KPI design",75)],
      "python":[("Python",80),("Functions & OOP",80),("File handling",75),("SQL",75),("Testing",70),("Git",70)],
      "frontend":[("HTML & CSS",80),("JavaScript",80),("Responsive UI",80),("Accessibility",70),("API integration",70),("Git",70)]
    }
    soft_skills = [("Communication",75),("Teamwork",75),("Problem-solving",75),("Time management",70),("Adaptability",70),("Ownership & ethics",70)]
    for role_key, items in skill_data.items():
        # Keep the six original role skills and add five skills measured by the soft-skills section.
        for skill, target in items + soft_skills:
            conn.execute("INSERT OR IGNORE INTO role_skills(role_key,skill_name,target) VALUES(?,?,?)",(role_key,skill,target))
    projects = [
      ("Retail Sales Performance Dashboard","Clean sales data, query revenue and profit, then build an interactive dashboard with actionable business recommendations.","analyst","SQL,Power BI,Excel","Intermediate","SQL scripts, dashboard file or screenshots, and a one-page insight summary.","Data accuracy 25%; analysis 25%; visual clarity 25%; recommendations 25%"),
      ("Customer Churn Investigation","Explore customer behaviour, calculate churn indicators, and explain patterns without overstating causation.","analyst","Statistics,Excel,Python","Intermediate","Notebook or spreadsheet, charts, and a concise findings report.","Data cleaning 20%; analytical reasoning 30%; visuals 20%; explanation 30%"),
      ("Automated Data Quality Audit","Write a Python tool to flag duplicates, missing values, invalid categories, and export a quality summary.","analyst","Python,Data cleaning","Beginner+","Python source, sample input/output, README, and test cases.","Correctness 35%; robustness 25%; readability 20%; documentation 20%"),
      ("Executive KPI Reporting Suite","Create a BI report with a clean model, useful KPIs, drill-through and executive-level recommendations.","bi","Power BI,DAX,Data modelling","Intermediate","Report file or screenshots, model diagram, and KPI definitions.","Model 25%; measures 25%; usability 25%; insights 25%"),
      ("DAX Measures Lab","Build and validate measures for margin, growth, period comparisons and target achievement.","bi","DAX,Power BI","Intermediate","Measure definitions, validation examples, and report screenshots.","Correctness 35%; validation 25%; maintainability 20%; explanation 20%"),
      ("CSV Insight CLI Tool","Build a command-line program that validates a CSV, summarises fields and exports a report.","python","Python,File handling","Beginner+","Source code, sample CSV, tests, and README.","Correctness 30%; errors 20%; code quality 25%; docs 25%"),
      ("Tested REST API","Build a small REST API with validation, clear errors, and automated tests.","python","Python,Testing,API","Intermediate","API source, test suite, example requests, and README.","API design 25%; validation 25%; tests 30%; docs 20%"),
      ("Responsive Analytics Dashboard","Build an accessible, responsive dashboard with filters, loading states and meaningful empty states.","frontend","HTML & CSS,JavaScript,Responsive UI","Intermediate","Source code, screenshots, and accessibility checklist.","Responsive layout 25%; interactions 25%; accessibility 25%; code quality 25%"),
      ("API-powered Search App","Fetch API data, implement loading/error states, and add search and filters.","frontend","JavaScript,API integration","Intermediate","Source code, README, and screenshots of loading/error/success states.","API handling 30%; UX 25%; code quality 25%; docs 20%")
    ]
    if conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0:
        for project in projects:
            conn.execute("INSERT INTO projects(title,description,role_key,skills,difficulty,deliverable,rubric) VALUES(?,?,?,?,?,?,?)",project)
    jobs = [
      ("Junior Data Analyst","Northstar Analytics","analyst","Pune / Hybrid","Support reporting, clean datasets, investigate trends, and communicate findings.","SQL,Excel,Power BI",65),
      ("BI Analyst Intern","MetricWorks","bi","Remote / India","Build KPI reports, maintain semantic models, and support business stakeholders.","Power BI,SQL,DAX",60),
      ("Python Developer Intern","BuildNest","python","Remote / India","Develop small Python services, write tests and document implementation decisions.","Python,Testing,SQL",60),
      ("Frontend Developer Intern","PixelForge","frontend","Pune / Hybrid","Build responsive interfaces, integrate APIs and improve accessibility.","JavaScript,HTML & CSS,API integration",60)
    ]
    if conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0:
        for job in jobs:
            conn.execute("INSERT INTO jobs(title,company,role_key,location,description,required_skills,min_score) VALUES(?,?,?,?,?,?,?)",job)
    # Lightweight migrations keep databases from earlier project versions usable.
    user_cols = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "career_track" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN career_track TEXT NOT NULL DEFAULT 'analyst'")
    if "is_active" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1")
    upload_cols = {row[1] for row in conn.execute("PRAGMA table_info(project_uploads)").fetchall()}
    if "role_key" not in upload_cols:
        conn.execute("ALTER TABLE project_uploads ADD COLUMN role_key TEXT NOT NULL DEFAULT 'analyst'")
    # Backfill any new sample projects/jobs without duplicating existing rows.
    extra_projects = [
      ("Customer Cohort & Retention Analysis","Build monthly cohorts, retention curves and a short action memo for a subscription business.","analyst","SQL,Excel,Statistics","Intermediate","SQL queries, cohort table, chart and recommendations.","Correct cohort logic 30%; reproducibility 25%; insights 25%; communication 20%"),
      ("E-commerce Funnel Drop-off Analysis","Analyse visit-to-purchase funnel data, segment conversion and recommend experiments without claiming causation.","analyst","SQL,Python,Statistics","Intermediate","Funnel analysis notebook, dashboard and experiment proposal.","Funnel accuracy 30%; segmentation 25%; recommendations 25%; caveats 20%"),
      ("Inventory & Demand Exception Report","Identify stockout risk, slow-moving inventory and data anomalies from monthly SKU data.","analyst","Excel,SQL,Power BI","Intermediate","Exception report, dashboard and prioritised action list.","Data quality 25%; metrics 25%; usefulness 30%; documentation 20%"),
      ("Executive Revenue Model","Design a star schema and KPI suite for sales, margin and year-over-year growth.","bi","Power BI,DAX,Data modelling","Advanced","Model diagram, measures, dashboard and validation notes.","Model 25%; DAX correctness 30%; usability 20%; insights 25%"),
      ("Support Operations SLA Dashboard","Model ticket data and show SLA breaches, backlog ageing and team-level trends.","bi","Power BI,DAX,KPI design","Intermediate","PBIX or screenshots, KPI dictionary and operational recommendations.","Metric definitions 25%; model 25%; usability 25%; actionability 25%"),
      ("Data Refresh Reliability Monitor","Create a Python utility that validates input files, logs failures and produces a summary report.","python","Python,File handling,Testing","Intermediate","Source code, tests, example logs and README.","Reliability 30%; tests 25%; error handling 25%; docs 20%"),
      ("API Data Collector with Retry Logic","Consume a public API with timeouts, retries, validation and a clean export format.","python","Python,API integration,Testing","Intermediate","Source, tests, sample output and design notes.","Robustness 30%; API handling 25%; tests 25%; docs 20%"),
      ("Accessible Multi-step Application Form","Build a responsive form with validation, keyboard navigation and clear error messages.","frontend","HTML & CSS,JavaScript,Accessibility","Intermediate","Working app, test checklist and screenshots.","Accessibility 30%; validation 25%; responsive design 25%; code quality 20%"),
      ("Job Search Dashboard using an API","Build a searchable listings interface with filters, loading states and graceful API errors.","frontend","JavaScript,API integration,Responsive UI","Intermediate","Source, README, screenshots and error-state demo.","API handling 25%; UX 25%; accessibility 25%; maintainability 25%")
    ]
    for project in extra_projects:
        if not conn.execute("SELECT 1 FROM projects WHERE title=?", (project[0],)).fetchone():
            conn.execute("INSERT INTO projects(title,description,role_key,skills,difficulty,deliverable,rubric) VALUES(?,?,?,?,?,?,?)", project)
    extra_jobs = [
      ("Graduate Data Analyst","Illustrative India Hiring Feed","analyst","Bengaluru, India","Prepare SQL extracts, investigate KPIs and communicate findings to operations.","SQL,Excel,Statistics",60),
      ("MIS & Reporting Analyst","Illustrative India Hiring Feed","analyst","Mumbai, India","Automate recurring reports and maintain data-quality checks.","Excel,SQL,Power BI",58),
      ("Product Analytics Intern","Illustrative India Hiring Feed","analyst","Remote / India","Analyse product funnels, cohorts and feature engagement.","SQL,Statistics,Python",60),
      ("Power BI Developer Intern","Illustrative India Hiring Feed","bi","Hyderabad, India","Build semantic models, DAX measures and business dashboards.","Power BI,DAX,SQL",60),
      ("Junior BI Reporting Analyst","Illustrative India Hiring Feed","bi","Pune, India","Maintain KPI reports and investigate refresh/data quality issues.","Power BI,Excel,Data modelling",58),
      ("Python Automation Intern","Illustrative India Hiring Feed","python","Remote / India","Automate file workflows and add tests and clear logging.","Python,Testing,Git",58),
      ("Junior Backend Python Developer","Illustrative India Hiring Feed","python","Bengaluru, India","Build API endpoints, validate input and write automated tests.","Python,SQL,Testing",62),
      ("Frontend Developer Intern","Illustrative India Hiring Feed","frontend","Chennai, India","Build accessible responsive UI and integrate REST endpoints.","JavaScript,HTML & CSS,API integration",60),
      ("Junior UI Engineer","Illustrative India Hiring Feed","frontend","Remote / India","Implement component states, form validation and mobile layouts.","JavaScript,Responsive UI,Accessibility",60),
      ("Graduate Software Trainee","Illustrative India Hiring Feed","python","Noida, India","Work on small Python tasks, code review and test automation.","Python,Git,Testing",55),
      ("Data Quality Analyst Intern","Illustrative India Hiring Feed","analyst","Gurugram, India","Investigate data discrepancies, document root causes and build checks.","SQL,Excel,Python",58),
      ("Business Reporting Intern","Illustrative India Hiring Feed","bi","Ahmedabad, India","Support stakeholder reports, KPI definitions and dashboard maintenance.","Excel,Power BI,SQL",55)
    ]
    for job in extra_jobs:
        if not conn.execute("SELECT 1 FROM jobs WHERE title=? AND company=?", (job[0],job[1])).fetchone():
            conn.execute("INSERT INTO jobs(title,company,role_key,location,description,required_skills,min_score) VALUES(?,?,?,?,?,?,?)", job)
    conn.commit()
    conn.close()

init_db()

@app.cli.command("create-admin")
def create_admin_command():
    """Create or promote an account to the platform administrator role."""
    name=click.prompt("Administrator full name").strip()
    email=click.prompt("Administrator email").strip().lower()
    if len(name)<2 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise click.ClickException("Enter a name of at least 2 characters and a valid email address.")
    password=click.prompt("Administrator password (minimum 12 characters)", hide_input=True, confirmation_prompt=True)
    if len(password)<12:
        raise click.ClickException("Administrator password must contain at least 12 characters.")
    conn=sqlite3.connect(DB_PATH)
    try:
        existing=conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
        if existing:
            conn.execute("UPDATE users SET name=?,password_hash=?,role='admin',is_active=1 WHERE id=?",
                          (name, generate_password_hash(password), existing[0]))
            click.echo(f"Existing account {email} has been promoted to administrator and its password reset.")
        else:
            conn.execute("INSERT INTO users(name,email,password_hash,role,career_track,created_at,is_active) VALUES(?,?,?,'admin','analyst',?,1)",
                          (name,email,generate_password_hash(password),now()))
            click.echo(f"Administrator account created for {email}.")
        conn.commit()
    finally:
        conn.close()
    click.echo("Sign in through the SkillBridge login screen. Keep this administrator password private.")

def now():
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"

def current_user():
    uid = session.get("user_id")
    if not uid: return None
    user = db().execute("SELECT id,name,email,role,career_track,created_at,is_active FROM users WHERE id=?",(uid,)).fetchone()
    if user is None or not user["is_active"]:
        session.clear()
        return None
    return user

def api_login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = current_user()
        if not user: return jsonify({"error":"Please log in first."}), 401
        g.user = user
        return fn(*args, **kwargs)
    return wrapper

def role_required(*allowed):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = current_user()
            if not user: return jsonify({"error":"Please log in first."}), 401
            if user["role"] not in allowed: return jsonify({"error":"Your account role cannot access this action."}), 403
            g.user = user
            return fn(*args, **kwargs)
        return wrapper
    return decorator

def user_skills(user_id, role_key):
    rows = db().execute("SELECT skill_name,target FROM role_skills WHERE role_key=?",(role_key,)).fetchall()
    defaults = {"Excel":64,"SQL":58,"Power BI":60,"Python":55,"Statistics":55,"Communication":55,
                "Data modelling":52,"DAX":50,"Functions & OOP":52,"File handling":55,"Testing":48,"Git":55,
                "HTML & CSS":60,"JavaScript":52,"Responsive UI":55,"Accessibility":48,"API integration":50,
                "Teamwork":60,"Problem-solving":55,"Time management":55,"Adaptability":60,
                "Data interpretation":55,"KPI design":55,"Ownership & ethics":55}
    latest = db().execute("SELECT score,answers_json FROM assessments WHERE user_id=? AND role_key=? ORDER BY id DESC LIMIT 1",(user_id,role_key)).fetchone()
    saved_scores = {}
    if latest:
        try:
            saved_scores = json.loads(latest["answers_json"]).get("skill_scores", {})
        except (ValueError, TypeError, AttributeError):
            saved_scores = {}
    result=[]
    for r in rows:
        name=r["skill_name"]
        score=int(saved_scores[name]) if name in saved_scores else defaults.get(name,55)
        result.append({"name":name,"target":r["target"],"score":max(0,min(100,score))})
    return result

@app.route("/")
def index(): return render_template("index.html")

@app.get("/api/health")
def health(): return jsonify({"ok":True,"service":"SkillBridge API","time":now()})

@app.post("/api/auth/signup")
def signup():
    data=request.get_json(silent=True) or {}
    name=str(data.get("name","")).strip()
    email=str(data.get("email","")).strip().lower()
    password=str(data.get("password",""))
    role=str(data.get("role","student")).lower()
    career_track=str(data.get("career_track","analyst")).lower()
    if career_track not in {"analyst","bi","python","frontend"}: career_track="analyst"
    if len(name)<2: return jsonify({"error":"Please enter a name with at least 2 characters."}),400
    if "@" not in email or "." not in email.split("@")[-1]: return jsonify({"error":"Enter a valid email address."}),400
    if len(password)<8: return jsonify({"error":"Password must be at least 8 characters."}),400
    # Public signup allows student, mentor and recruiter. Admin accounts are never self-created.
    if role not in {"student","mentor","recruiter"}:
        return jsonify({"error":"Invalid role."}),400
    try:
        c=db()
        cur=c.execute("INSERT INTO users(name,email,password_hash,role,career_track,created_at) VALUES(?,?,?,?,?,?)",(name,email,generate_password_hash(password),role,career_track,now()))
        c.commit()
        session["user_id"]=cur.lastrowid
        return jsonify({"ok":True,"user":{"id":cur.lastrowid,"name":name,"email":email,"role":role,"career_track":career_track}})
    except sqlite3.IntegrityError:
        return jsonify({"error":"An account with this email already exists. Please log in."}),409

@app.post("/api/auth/login")
def login():
    data=request.get_json(silent=True) or {}
    email=str(data.get("email","")).strip().lower()
    password=str(data.get("password",""))
    row=db().execute("SELECT * FROM users WHERE email=?",(email,)).fetchone()
    if not row or not check_password_hash(row["password_hash"],password) or not row["is_active"]:
        return jsonify({"error":"Incorrect email or password, or this account is inactive."}),401
    session.clear(); session["user_id"]=row["id"]
    return jsonify({"ok":True,"user":{"id":row["id"],"name":row["name"],"email":row["email"],"role":row["role"],"career_track":row["career_track"]}})

@app.post("/api/auth/logout")
def logout():
    session.clear()
    return jsonify({"ok":True})

@app.get("/api/me")
def me():
    u=current_user()
    return jsonify({"user":dict(u) if u else None})

@app.get("/api/roles")
def roles():
    return jsonify([
      {"key":"analyst","title":"Data Analyst","description":"SQL, spreadsheets, BI, statistics and communication."},
      {"key":"bi","title":"Business Intelligence Analyst","description":"Power BI, DAX, data modelling and KPI design."},
      {"key":"python","title":"Python Developer","description":"Python, testing, files, SQL and Git."},
      {"key":"frontend","title":"Frontend Developer","description":"HTML, CSS, JavaScript, accessibility and API integration."}
    ])

@app.get("/api/profile/status")
@role_required("student")
def profile_status():
    role_key=g.user["career_track"] or "analyst"
    row=db().execute("SELECT answers_json,created_at FROM assessments WHERE user_id=? AND role_key=? ORDER BY id DESC LIMIT 1",(g.user["id"],role_key)).fetchone()
    complete=False
    if row:
        try: complete=json.loads(row["answers_json"]).get("assessment_type")=="scenario_written_v2"
        except (ValueError,TypeError,AttributeError): complete=False
    return jsonify({"career_track":role_key,"assessment_completed":complete,"assessment_date":row["created_at"] if row else None})

@app.post("/api/profile/career-track")
@role_required("student")
def update_career_track():
    data=request.get_json(silent=True) or {}
    role_key=str(data.get("career_track","analyst")).lower()
    if role_key not in {"analyst","bi","python","frontend"}:
        return jsonify({"error":"Choose a valid career track."}),400
    c=db();c.execute("UPDATE users SET career_track=? WHERE id=?",(role_key,g.user["id"]));c.commit()
    return jsonify({"ok":True,"career_track":role_key,"message":"Your career track has been saved."})

@app.get("/api/dashboard")
@api_login_required
def dashboard():
    role_key=request.args.get("role",g.user["career_track"] or "analyst")
    if role_key not in {"analyst","bi","python","frontend"}: role_key=g.user["career_track"] or "analyst"
    skills=user_skills(g.user["id"],role_key)
    submissions=db().execute("SELECT s.*,p.title project_title FROM submissions s JOIN projects p ON p.id=s.project_id WHERE s.user_id=? ORDER BY s.id DESC",(g.user["id"],)).fetchall()
    assessments=db().execute("SELECT score,created_at FROM assessments WHERE user_id=? AND role_key=? ORDER BY id DESC LIMIT 1",(g.user["id"],role_key)).fetchone()
    uploads_count=db().execute("SELECT COUNT(*) FROM project_uploads WHERE user_id=?",(g.user["id"],)).fetchone()[0]
    average=round(sum(x["score"] for x in skills)/len(skills)) if skills else 0
    return jsonify({"user":dict(g.user),"role":role_key,"readiness":average,"skills":skills,"projects_count":len(submissions)+uploads_count,"uploads_count":uploads_count,
      "latest_assessment":dict(assessments) if assessments else None,
      "submissions":[dict(s) for s in submissions]})

@app.get("/api/skills")
@api_login_required
def skills_api():
    role_key=request.args.get("role",g.user["career_track"] or "analyst")
    if role_key not in {"analyst","bi","python","frontend"}: return jsonify({"error":"Unknown career role."}),400
    skills=user_skills(g.user["id"],role_key)
    return jsonify({"role":role_key,"skills":skills,"gaps":[{**s,"gap":max(0,s["target"]-s["score"])} for s in skills]})

# Scenario-based assessment: open-ended workplace cases, not multiple-choice questions.
DOMAIN_SCENARIOS = {
 "analyst": [
  ("SQL", "A sales manager says revenue fell last month. You have orders, order_items and customers tables. Describe the SQL analysis you would run, including joins, time filtering and checks against duplicate rows.", ["join","date","group","duplicate","sum","filter"]),
  ("Excel", "A workbook has 30,000 rows, inconsistent region labels and blank order values. Explain how you would clean it and build a reliable summary for a manager.", ["clean","blank","duplicate","pivot","validation","document"]),
  ("Power BI", "Your Power BI dashboard shows total sales correctly, but a region slicer does not change one visual. Walk through how you would diagnose and fix the problem.", ["relationship","interaction","filter","model","test","visual"]),
  ("Statistics", "A campaign's average order value rose sharply, but a few very large orders may be distorting the result. Explain what you would compare before recommending that the campaign worked.", ["median","outlier","segment","compare","sample","caus"]),
  ("Python", "You receive a daily CSV export with missing values and duplicate transaction IDs. Outline a small Python pipeline to validate, clean and report the issues without silently losing data.", ["pandas","missing","duplicate","validate","log","report"]),
  ("Data interpretation", "Revenue is up 12%, but profit is down 8%. Prepare the investigation plan and explain how you would communicate the result to a non-technical stakeholder.", ["cost","discount","mix","margin","segment","recommend"])
 ],
 "bi": [
  ("Power BI", "A sales director wants one report for region, product and month, with drill-down and clear KPI definitions. Describe the report layout and interactions you would design.", ["slicer","drill","kpi","filter","accessibility","audience"]),
  ("DAX", "A year-to-date sales measure changes unexpectedly when a product filter is selected. Explain how you would test filter context and validate the measure.", ["filter context","calendar","measure","total","test","date"]),
  ("Data modelling", "Orders and returns are stored in separate files with different product labels. Propose a model and explain how you would avoid incorrect relationships and double counting.", ["dimension","fact","key","relationship","mapping","grain"]),
  ("SQL", "A dashboard needs monthly revenue and distinct customer counts by region. Describe the query logic and how you would check that joins have not inflated totals.", ["group by","count distinct","join","aggregate","grain","reconcile"]),
  ("Excel", "A stakeholder sends three monthly spreadsheets with inconsistent column names and date formats. Explain how you would combine them into a repeatable reporting process.", ["power query","transform","type","append","validate","refresh"]),
  ("KPI design", "A customer support team asks for a single performance KPI. Explain what questions you would ask and propose a balanced set of measures instead of one misleading number.", ["definition","target","sla","quality","volume","context"])
 ],
 "python": [
  ("Python", "A script that processes a 500 MB CSV runs out of memory. Describe how you would redesign it, including how you would measure whether the fix worked.", ["chunks","memory","profile","stream","test","logging"]),
  ("Functions & OOP", "Your team has copied the same validation logic into four scripts. Explain how you would refactor it into reusable components and keep behaviour consistent.", ["function","class","reuse","single responsibility","test","interface"]),
  ("File handling", "A nightly job reads files from a folder, but some files are empty or malformed. Describe safe file handling, error reporting and how you would prevent partial output being mistaken for success.", ["exception","validate","encoding","log","temporary","atomic"]),
  ("SQL", "A Python service must fetch a user's orders from a database. Explain how you would query safely, handle no results and avoid SQL injection.", ["parameter","query","cursor","exception","commit","injection"]),
  ("Testing", "A bug appears only when an input list is empty or contains duplicate IDs. Describe the tests you would add and how you would make the bug reproducible.", ["unit test","edge case","assert","fixture","reproduce","regression"]),
  ("Git", "You accidentally committed a local secret and your teammate has changes on the same branch. Explain the safe steps you would take before pushing more code.", ["secret","rotate","history","branch","communicate","ignore"])
 ],
 "frontend": [
  ("HTML & CSS", "A product page looks correct on a laptop but overflows on a 360px phone. Explain how you would identify the cause and make the layout responsive.", ["media query","flex","grid","viewport","overflow","test"]),
  ("JavaScript", "A search box sends a request on every keystroke and displays results out of order. Describe how you would improve performance and prevent stale results.", ["debounce","abort","async","race","loading","error"]),
  ("Responsive UI", "A dashboard has a wide table and three filters. Design how it should behave on mobile while preserving the most important information.", ["responsive","stack","scroll","priority","touch","test"]),
  ("Accessibility", "A user who navigates only by keyboard cannot submit a form because the error is only shown in red. Explain the changes you would make.", ["keyboard","label","focus","error message","aria","contrast"]),
  ("API integration", "A REST API sometimes returns 500 errors and sometimes an empty list. Describe the loading, success, empty and error states your UI should handle.", ["status","loading","empty","retry","error","timeout"]),
  ("Git", "Two developers changed the same component and a merge conflict appears before a release. Explain how you would resolve it and verify that neither change was lost.", ["diff","conflict","review","test","commit","communicate"])
 ]
}
SOFT_SCENARIOS = [
 ("Communication", "A stakeholder says, ‘The dashboard is wrong,’ but gives no example. Write what you would ask, how you would confirm the issue and how you would communicate the next steps.", ["clarify","example","expected","confirm","timeline","update"]),
 ("Teamwork", "A teammate is behind schedule and their part blocks your work. Explain how you would help without taking over their responsibility, and how you would keep the team informed.", ["ask","blocker","help","agree","communicate","owner"]),
 ("Problem-solving", "Your analysis conflicts with a report that leadership already trusts. Describe a calm, evidence-based process to find the cause and present the result.", ["reproduce","source","assumption","validate","evidence","explain"]),
 ("Time management", "You have two urgent requests and one promised deliverable due today. Explain how you would prioritise, set expectations and report any risk to the deadline.", ["impact","urgency","estimate","prioritise","communicate","deadline"]),
 ("Adaptability", "Halfway through a project, the client changes the main requirement. Explain how you would clarify the change, assess the impact and adjust the plan.", ["clarify","impact","scope","trade-off","plan","confirm"]),
 ("Ownership & ethics", "You discover that a result in your presentation is incorrect just before a review meeting. Explain what you would do, even if correcting it might make your team's work look less successful.", ["disclose","correct","evidence","notify","accountability","prevent"])
]

def assessment_questions_for(role_key):
    questions=[]
    for idx, (skill, prompt, rubric_terms) in enumerate(DOMAIN_SCENARIOS[role_key] + SOFT_SCENARIOS, start=1):
        questions.append({"id":idx,"section":"Domain scenario" if idx<=6 else "Workplace soft-skill scenario","skill":skill,"question":prompt,"response_type":"long_text","min_words":20})
    return questions

def score_written_response(answer, rubric_terms):
    """Transparent deterministic coaching rubric; this is not an AI or human review."""
    text_answer = str(answer or "").strip().lower()
    words = [w for w in text_answer.split() if w]
    if not words: return 0
    matched = sum(1 for term in rubric_terms if term.lower() in text_answer)
    length_score = min(35, int(len(words) / 80 * 35))
    specificity_score = min(45, int(matched / max(1, len(rubric_terms)) * 45))
    structure_score = 20 if any(token in text_answer for token in ["first", "then", "because", "finally", "step", "for example"]) else 5
    return min(100, length_score + specificity_score + structure_score)

@app.get("/api/assessment/questions")
@role_required("student")
def assessment_questions():
    role_key=request.args.get("role", g.user["career_track"] or "analyst")
    if role_key not in DOMAIN_SCENARIOS: return jsonify({"error":"Unknown career role."}),400
    return jsonify({"questions":assessment_questions_for(role_key),"domain_count":6,"soft_skill_count":6,"notice":"Workplace scenario responses are scored with a transparent keyword/depth coaching rubric, not AI or human grading."})

@app.post("/api/assessment/submit")
@role_required("student")
def assessment_submit():
    data=request.get_json(silent=True) or {}
    role_key=data.get("role", g.user["career_track"] or "analyst")
    if role_key not in DOMAIN_SCENARIOS: return jsonify({"error":"Unknown career role."}),400
    answers=data.get("answers",{})
    if not isinstance(answers,dict): return jsonify({"error":"Answers must be an object."}),400
    all_scenarios=DOMAIN_SCENARIOS[role_key]+SOFT_SCENARIOS
    if any(not str(answers.get(str(i), "")).strip() for i in range(1,13)):
        return jsonify({"error":"Please write a response to all 12 workplace scenarios (6 domain + 6 soft skills)."}),400
    per_skill={}; scores={}
    for qid,(skill,prompt,rubric_terms) in enumerate(all_scenarios,start=1):
        score=score_written_response(answers[str(qid)],rubric_terms)
        scores[str(qid)]=score; per_skill[skill]=score
    domain_score=round(sum(scores[str(i)] for i in range(1,7))/6)
    soft_score=round(sum(scores[str(i)] for i in range(7,13))/6)
    overall=round((domain_score+soft_score)/2)
    payload={"answers":answers,"skill_scores":per_skill,"question_scores":scores,"domain_score":domain_score,"soft_skills_score":soft_score,"assessment_type":"scenario_written_v2"}
    c=db();c.execute("INSERT INTO assessments(user_id,role_key,score,answers_json,created_at) VALUES(?,?,?,?,?)",(g.user["id"],role_key,overall,json.dumps(payload),now()))
    c.execute("UPDATE users SET career_track=? WHERE id=?",(role_key,g.user["id"]))
    c.commit()
    return jsonify({"ok":True,"score":overall,"answered":12,"total":12,"domain_score":domain_score,"soft_skills_score":soft_score,"skill_scores":per_skill,"message":"Scenario assessment saved. Scores are indicative coaching estimates, not certified evaluation."})

@app.get("/api/projects")
@api_login_required
def projects_api():
    role_key=request.args.get("role",g.user["career_track"] or "analyst")
    rows=db().execute("SELECT * FROM projects WHERE role_key=? ORDER BY id",(role_key,)).fetchall()
    skills=user_skills(g.user["id"],role_key if role_key in {"analyst","bi","python","frontend"} else "analyst")
    gaps=sorted(skills,key=lambda x:x["score"]-x["target"])
    focus=gaps[0]["name"] if gaps else "Core skills"
    return jsonify({"projects":[{**dict(r),"recommended_focus":focus} for r in rows]})

@app.post("/api/submissions")
@role_required("student")
def submit_project():
    data=request.get_json(silent=True) or {}
    try: project_id=int(data.get("project_id"))
    except (TypeError,ValueError): return jsonify({"error":"Choose a valid project."}),400
    project=db().execute("SELECT id FROM projects WHERE id=?",(project_id,)).fetchone()
    if not project: return jsonify({"error":"Project not found."}),404
    url=str(data.get("github_url","")).strip()
    if url and not (url.startswith("https://github.com/") or url.startswith("https://gitlab.com/")):
        return jsonify({"error":"Use a valid GitHub or GitLab repository URL."}),400
    notes=str(data.get("notes","")).strip()[:3000]
    c=db();cur=c.execute("INSERT INTO submissions(user_id,project_id,github_url,notes,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",(g.user["id"],project_id,url,notes,"submitted",now(),now()));c.commit()
    return jsonify({"ok":True,"submission_id":cur.lastrowid,"status":"submitted"}),201

@app.get("/api/submissions")
@api_login_required
def submissions_api():
    if g.user["role"]=="mentor":
        rows=db().execute("SELECT s.*,p.title project_title,u.name student_name,u.email student_email FROM submissions s JOIN projects p ON p.id=s.project_id JOIN users u ON u.id=s.user_id ORDER BY s.id DESC").fetchall()
    elif g.user["role"]=="admin":
        rows=db().execute("SELECT s.*,p.title project_title,u.name student_name FROM submissions s JOIN projects p ON p.id=s.project_id JOIN users u ON u.id=s.user_id ORDER BY s.id DESC").fetchall()
    else:
        rows=db().execute("SELECT s.*,p.title project_title FROM submissions s JOIN projects p ON p.id=s.project_id WHERE s.user_id=? ORDER BY s.id DESC",(g.user["id"],)).fetchall()
    return jsonify({"submissions":[dict(r) for r in rows]})

@app.post("/api/mentor/reviews")
@role_required("mentor")
def create_review():
    data=request.get_json(silent=True) or {}
    try: sid=int(data.get("submission_id")); rating=int(data.get("rating"))
    except (TypeError,ValueError): return jsonify({"error":"Submission and rating are required."}),400
    if rating<1 or rating>5: return jsonify({"error":"Rating must be between 1 and 5."}),400
    feedback=str(data.get("feedback","")).strip()
    if len(feedback)<10: return jsonify({"error":"Please provide at least 10 characters of constructive feedback."}),400
    sub=db().execute("SELECT id FROM submissions WHERE id=?",(sid,)).fetchone()
    if not sub: return jsonify({"error":"Submission not found."}),404
    criteria=data.get("criteria",{})
    c=db();c.execute("INSERT INTO reviews(submission_id,mentor_id,rating,feedback,criteria_json,created_at) VALUES(?,?,?,?,?,?)",(sid,g.user["id"],rating,feedback,json.dumps(criteria),now()))
    c.execute("UPDATE submissions SET status='reviewed',score=?,updated_at=? WHERE id=?",(rating*20,now(),sid));c.commit()
    return jsonify({"ok":True,"message":"Review saved and submission updated."}),201

@app.get("/api/mentor/reviews")
@role_required("mentor","admin")
def list_reviews():
    rows=db().execute("SELECT r.*,u.name mentor_name,s.user_id,p.title project_title FROM reviews r JOIN users u ON u.id=r.mentor_id JOIN submissions s ON s.id=r.submission_id JOIN projects p ON p.id=s.project_id ORDER BY r.id DESC").fetchall()
    return jsonify({"reviews":[dict(r) for r in rows]})

@app.get("/api/passport")
@api_login_required
def passport():
    role_key=request.args.get("role",g.user["career_track"] or "analyst")
    skills=user_skills(g.user["id"],role_key if role_key in {"analyst","bi","python","frontend"} else "analyst")
    submissions=db().execute("SELECT s.id,s.status,s.score,s.github_url,s.created_at,p.title FROM submissions s JOIN projects p ON p.id=s.project_id WHERE s.user_id=? ORDER BY s.id DESC",(g.user["id"],)).fetchall()
    reviews=db().execute("SELECT r.rating,r.feedback,r.created_at,p.title project_title FROM reviews r JOIN submissions s ON s.id=r.submission_id JOIN projects p ON p.id=s.project_id WHERE s.user_id=? ORDER BY r.id DESC",(g.user["id"],)).fetchall()
    return jsonify({"user":{"name":g.user["name"],"role":g.user["role"]},"skills":skills,"submissions":[dict(x) for x in submissions],"reviews":[dict(x) for x in reviews],"note":"Demo passport. Skill verification is not independently certified."})

@app.get("/api/jobs")
@api_login_required
def jobs_api():
    role_key=request.args.get("role",g.user["career_track"] or "analyst")
    rows=db().execute("SELECT * FROM jobs WHERE role_key=?",(role_key,)).fetchall()
    return jsonify({"jobs":[dict(x) for x in rows]})

@app.get("/api/recruiter/candidates")
@role_required("recruiter","admin")
def candidates():
    users=db().execute("SELECT id,name,email,created_at,career_track FROM users WHERE role='student' ORDER BY name").fetchall()
    result=[]
    for u in users:
        subs=db().execute("SELECT COUNT(*) n FROM submissions WHERE user_id=?",(u["id"],)).fetchone()["n"]
        ups=db().execute("SELECT COUNT(*) n FROM project_uploads WHERE user_id=?",(u["id"],)).fetchone()["n"]
        latest=db().execute("SELECT score,created_at FROM assessments WHERE user_id=? AND role_key=? ORDER BY id DESC LIMIT 1",(u["id"],u["career_track"])).fetchone()
        result.append({"id":u["id"],"name":u["name"],"email":u["email"],"career_track":u["career_track"],"projects_submitted":subs+ups,"readiness":latest["score"] if latest else None})
    return jsonify({"candidates":result})

@app.get("/api/recruiter/candidates/<int:student_id>")
@role_required("recruiter","admin")
def recruiter_candidate_detail(student_id):
    student=db().execute("SELECT id,name,email,created_at,career_track FROM users WHERE id=? AND role='student'",(student_id,)).fetchone()
    if not student: return jsonify({"error":"Student candidate not found."}),404
    role_key=student["career_track"] or "analyst"
    skills=user_skills(student_id,role_key)
    submissions=db().execute("SELECT s.id,s.status,s.score,s.github_url,s.notes,s.created_at,p.title,p.description,p.skills FROM submissions s JOIN projects p ON p.id=s.project_id WHERE s.user_id=? ORDER BY s.id DESC",(student_id,)).fetchall()
    uploads=db().execute("SELECT id,title,description,original_filename,github_url,role_key,status,created_at FROM project_uploads WHERE user_id=? ORDER BY id DESC",(student_id,)).fetchall()
    reviews=db().execute("SELECT r.rating,r.feedback,r.created_at,r.criteria_json,p.title project_title,m.name mentor_name FROM reviews r JOIN submissions s ON s.id=r.submission_id JOIN projects p ON p.id=s.project_id JOIN users m ON m.id=r.mentor_id WHERE s.user_id=? ORDER BY r.id DESC",(student_id,)).fetchall()
    assessment=db().execute("SELECT score,created_at,answers_json FROM assessments WHERE user_id=? AND role_key=? ORDER BY id DESC LIMIT 1",(student_id,role_key)).fetchone()
    return jsonify({"candidate":dict(student),"skills":skills,"submissions":[dict(x) for x in submissions],"uploads":[dict(x) for x in uploads],"mentor_reviews":[dict(x) for x in reviews],"assessment":{"score":assessment["score"],"created_at":assessment["created_at"],"domain_score":json.loads(assessment["answers_json"]).get("domain_score"),"soft_skills_score":json.loads(assessment["answers_json"]).get("soft_skills_score")} if assessment else None})

@app.get("/api/meetings")
@api_login_required
def meetings_api():
    if g.user["role"] == "student":
        rows=db().execute("SELECT m.*,u.name organizer_name FROM meetings m JOIN users u ON u.id=m.organizer_id WHERE m.student_id=? ORDER BY m.meeting_date,m.meeting_time",(g.user["id"],)).fetchall()
    elif g.user["role"] in {"mentor","recruiter","admin"}:
        rows=db().execute("SELECT m.*,s.name student_name,s.email student_email,u.name organizer_name FROM meetings m JOIN users s ON s.id=m.student_id JOIN users u ON u.id=m.organizer_id WHERE m.organizer_id=? OR ?='admin' ORDER BY m.meeting_date,m.meeting_time",(g.user["id"],g.user["role"])).fetchall()
    else: rows=[]
    return jsonify({"meetings":[dict(r) for r in rows]})

@app.post("/api/meetings")
@role_required("mentor","recruiter","admin")
def schedule_meeting():
    data=request.get_json(silent=True) or {}
    try: student_id=int(data.get("student_id")); duration=int(data.get("duration_minutes",30))
    except (TypeError,ValueError): return jsonify({"error":"Choose a student and a valid duration."}),400
    student=db().execute("SELECT id FROM users WHERE id=? AND role='student'",(student_id,)).fetchone()
    if not student: return jsonify({"error":"Student account not found."}),404
    meeting_date=str(data.get("meeting_date","")).strip(); meeting_time=str(data.get("meeting_time","")).strip()
    title=str(data.get("title","")).strip()[:120]
    if not title or not meeting_date or not meeting_time: return jsonify({"error":"Meeting title, date and time are required."}),400
    try: datetime.strptime(meeting_date,"%Y-%m-%d"); datetime.strptime(meeting_time,"%H:%M")
    except ValueError: return jsonify({"error":"Enter a valid date and time."}),400
    if duration not in {15,30,45,60,90,120}: return jsonify({"error":"Choose a supported meeting duration."}),400
    kind="mentor_session" if g.user["role"]=="mentor" else ("recruiter_interview" if g.user["role"]=="recruiter" else str(data.get("meeting_type","meeting")))
    c=db();cur=c.execute("INSERT INTO meetings(student_id,organizer_id,meeting_type,title,meeting_date,meeting_time,duration_minutes,mode,meeting_link,notes,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",(student_id,g.user["id"],kind,title,meeting_date,meeting_time,duration,str(data.get("mode","Online")),str(data.get("meeting_link","")).strip()[:500],str(data.get("notes","")).strip()[:1000],"scheduled",now()));c.commit()
    return jsonify({"ok":True,"meeting_id":cur.lastrowid,"message":"Meeting scheduled and visible on the student's dashboard."}),201

@app.get("/api/students")
@role_required("mentor","recruiter","admin")
def students_api():
    rows=db().execute("SELECT id,name,email,name AS display_name FROM users WHERE role='student' ORDER BY name").fetchall()
    return jsonify({"students":[dict(r) for r in rows]})

@app.post("/api/project-uploads")
@role_required("student")
def upload_project():
    title=request.form.get("title","").strip()[:150]
    description=request.form.get("description","").strip()[:3000]
    github_url=request.form.get("github_url","").strip()[:500]
    file=request.files.get("project_file")
    if len(title)<3: return jsonify({"error":"Enter a project title with at least 3 characters."}),400
    if not file or not file.filename: return jsonify({"error":"Choose a project file to upload."}),400
    original=secure_filename(file.filename)
    if not original or "." not in original or original.rsplit(".",1)[1].lower() not in ALLOWED_UPLOADS:
        return jsonify({"error":"Unsupported file type. Upload ZIP, PDF, source code, notebook, spreadsheet, PBIX or project documentation."}),400
    if github_url and not (github_url.startswith("https://github.com/") or github_url.startswith("https://gitlab.com/")):
        return jsonify({"error":"Use a valid GitHub or GitLab repository URL."}),400
    stored=f"{uuid.uuid4().hex}_{original}"
    file.save(os.path.join(UPLOAD_DIR,stored))
    c=db();cur=c.execute("INSERT INTO project_uploads(user_id,title,description,filename,original_filename,github_url,role_key,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",(g.user["id"],title,description,stored,original,github_url,g.user["career_track"] or "analyst","submitted",now()));c.commit()
    return jsonify({"ok":True,"upload_id":cur.lastrowid,"message":"Project file uploaded successfully."}),201

@app.get("/api/project-uploads")
@api_login_required
def project_uploads_api():
    if g.user["role"]=="student":
        rows=db().execute("SELECT pu.*,u.name student_name,u.email student_email FROM project_uploads pu JOIN users u ON u.id=pu.user_id WHERE pu.user_id=? ORDER BY pu.id DESC",(g.user["id"],)).fetchall()
    elif g.user["role"] in {"mentor","recruiter","admin"}:
        rows=db().execute("SELECT pu.*,u.name student_name,u.email student_email FROM project_uploads pu JOIN users u ON u.id=pu.user_id ORDER BY pu.id DESC").fetchall()
    else: rows=[]
    result=[]
    for row in rows:
        item=dict(row);item["download_url"]="/api/project-uploads/"+str(item["id"])+"/download";result.append(item)
    return jsonify({"uploads":result})

@app.get("/api/project-uploads/<int:upload_id>/download")
@api_login_required
def download_project_upload(upload_id):
    row=db().execute("SELECT * FROM project_uploads WHERE id=?",(upload_id,)).fetchone()
    if not row: return jsonify({"error":"Project upload not found."}),404
    if g.user["role"]=="student" and row["user_id"]!=g.user["id"]: return jsonify({"error":"You cannot access another student's upload."}),403
    return send_from_directory(UPLOAD_DIR,row["filename"],as_attachment=True,download_name=row["original_filename"])

@app.get("/api/admin/summary")
@role_required("admin")
def admin_summary():
    c=db()
    count = lambda sql: c.execute(sql).fetchone()[0]
    return jsonify({
      "users": count("SELECT COUNT(*) FROM users"),
      "active_users": count("SELECT COUNT(*) FROM users WHERE is_active=1"),
      "inactive_users": count("SELECT COUNT(*) FROM users WHERE is_active=0"),
      "students": count("SELECT COUNT(*) FROM users WHERE role='student'"),
      "mentors": count("SELECT COUNT(*) FROM users WHERE role='mentor'"),
      "recruiters": count("SELECT COUNT(*) FROM users WHERE role='recruiter'"),
      "admins": count("SELECT COUNT(*) FROM users WHERE role='admin' AND is_active=1"),
      "assessments": count("SELECT COUNT(*) FROM assessments"),
      "projects": count("SELECT COUNT(*) FROM projects"),
      "submissions": count("SELECT COUNT(*) FROM submissions"),
      "uploads": count("SELECT COUNT(*) FROM project_uploads"),
      "meetings": count("SELECT COUNT(*) FROM meetings"),
      "reviews": count("SELECT COUNT(*) FROM reviews")
    })

@app.get("/api/admin/users")
@role_required("admin")
def admin_users():
    q = str(request.args.get("q", "")).strip()[:100]
    role_filter = str(request.args.get("role", "all")).lower()
    status_filter = str(request.args.get("status", "all")).lower()
    if role_filter not in {"all", "student", "mentor", "recruiter", "admin"}:
        return jsonify({"error": "Choose a valid role filter."}), 400
    if status_filter not in {"all", "active", "inactive"}:
        return jsonify({"error": "Choose a valid account status filter."}), 400
    clauses=[]; params=[]
    if q:
        clauses.append("(name LIKE ? OR email LIKE ?)")
        params.extend([f"%{q}%", f"%{q}%"])
    if role_filter != "all":
        clauses.append("role=?"); params.append(role_filter)
    if status_filter != "all":
        clauses.append("is_active=?"); params.append(1 if status_filter == "active" else 0)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows=db().execute(f"""
      SELECT u.id,u.name,u.email,u.role,u.career_track,u.created_at,u.is_active,
        (SELECT COUNT(*) FROM assessments a WHERE a.user_id=u.id) AS assessment_count,
        (SELECT COUNT(*) FROM submissions s WHERE s.user_id=u.id) AS submission_count,
        (SELECT COUNT(*) FROM project_uploads pu WHERE pu.user_id=u.id) AS upload_count
      FROM users u{where} ORDER BY u.created_at DESC,u.id DESC LIMIT 250
    """, params).fetchall()
    return jsonify({"users":[dict(row) for row in rows], "count":len(rows), "limit":250})

@app.post("/api/admin/users")
@role_required("admin")
def admin_create_staff_user():
    data=request.get_json(silent=True) or {}
    name=str(data.get("name", "")).strip()[:120]
    email=str(data.get("email", "")).strip().lower()[:254]
    password=str(data.get("password", ""))
    role=str(data.get("role", "")).strip().lower()
    career_track=str(data.get("career_track", "analyst")).strip().lower()
    if len(name)<2:
        return jsonify({"error":"Enter a name with at least 2 characters."}),400
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        return jsonify({"error":"Enter a valid email address."}),400
    if len(password)<12:
        return jsonify({"error":"Staff passwords must contain at least 12 characters."}),400
    if role not in {"mentor", "recruiter"}:
        return jsonify({"error":"This portal can create mentor or recruiter accounts only. Create admin accounts with the command-line setup command."}),400
    if career_track not in {"analyst", "bi", "python", "frontend"}:
        career_track="analyst"
    try:
        c=db()
        cur=c.execute("INSERT INTO users(name,email,password_hash,role,career_track,created_at,is_active) VALUES(?,?,?,?,?,?,1)",
          (name,email,generate_password_hash(password),role,career_track,now()))
        c.commit()
        return jsonify({"ok":True,"user":{"id":cur.lastrowid,"name":name,"email":email,"role":role,"career_track":career_track,"is_active":1},"message":f"{role.title()} account created."}),201
    except sqlite3.IntegrityError:
        return jsonify({"error":"An account with this email already exists."}),409

@app.patch("/api/admin/users/<int:user_id>")
@role_required("admin")
def admin_update_user(user_id):
    data=request.get_json(silent=True) or {}
    if not isinstance(data, dict) or not data:
        return jsonify({"error":"Provide a role and/or account status to update."}),400
    target=db().execute("SELECT id,role,is_active FROM users WHERE id=?",(user_id,)).fetchone()
    if not target:
        return jsonify({"error":"User account not found."}),404
    if user_id == g.user["id"]:
        return jsonify({"error":"You cannot change your own role or deactivate your own account."}),400
    if target["role"] == "admin":
        return jsonify({"error":"Admin accounts are protected from changes in the portal. Use a controlled server-side process instead."}),403
    updates=[]; values=[]
    if "role" in data:
        new_role=str(data.get("role", "")).strip().lower()
        if new_role not in {"student", "mentor", "recruiter"}:
            return jsonify({"error":"Choose student, mentor or recruiter as the account role."}),400
        updates.append("role=?"); values.append(new_role)
    if "is_active" in data:
        if not isinstance(data["is_active"], bool):
            return jsonify({"error":"is_active must be true or false."}),400
        updates.append("is_active=?"); values.append(1 if data["is_active"] else 0)
    if not updates:
        return jsonify({"error":"No supported account changes were provided."}),400
    values.append(user_id)
    c=db();c.execute(f"UPDATE users SET {', '.join(updates)} WHERE id=?", values);c.commit()
    updated=c.execute("SELECT id,name,email,role,career_track,created_at,is_active FROM users WHERE id=?",(user_id,)).fetchone()
    return jsonify({"ok":True,"user":dict(updated),"message":"Account updated successfully."})

@app.errorhandler(413)
def too_large(e):
    if request.path.startswith("/api/"): return jsonify({"error":"File is too large. Maximum upload size is 20 MB."}),413
    return "File is too large. Maximum upload size is 20 MB.",413

@app.errorhandler(404)
def not_found(e):
    if request.path.startswith("/api/"): return jsonify({"error":"API endpoint not found."}),404
    return render_template("index.html"),404

@app.errorhandler(500)
def server_error(e):
    app.logger.exception("Unhandled application error")
    if request.path.startswith("/api/"): return jsonify({"error":"Unexpected server error. Check the terminal logs."}),500
    return "Unexpected server error. Check the terminal logs.",500

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG", "0") == "1")

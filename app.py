from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import sqlite3
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

APP_DIR = Path(__file__).resolve().parent
DATA_DIR = APP_DIR / "data"
UPLOAD_DIR = APP_DIR / "uploads"
DB_PATH = DATA_DIR / "city_guardian.db"
MAX_IMAGE_BYTES = 8 * 1024 * 1024
STATUSES = ["Reported", "Under Review", "Assigned", "Repair Reported", "Verified"]
OPEN_STATUSES = ["Reported", "Under Review", "Assigned", "Repair Reported"]
SEVERITIES = ["Low", "Medium", "High", "Urgent"]

DATA_DIR.mkdir(exist_ok=True)
UPLOAD_DIR.mkdir(exist_ok=True)


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS reports (
            id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            observed_date TEXT NOT NULL,
            location TEXT NOT NULL,
            latitude REAL,
            longitude REAL,
            defect_type TEXT NOT NULL,
            description TEXT NOT NULL,
            severity TEXT NOT NULL,
            status TEXT NOT NULL,
            original_photo TEXT,
            completion_photo TEXT,
            reviewer_decision TEXT,
            reviewer_name TEXT,
            verified_at TEXT,
            ai_label TEXT,
            ai_confidence REAL,
            ai_note TEXT,
            duplicate_of TEXT,
            due_date TEXT,
            FOREIGN KEY(duplicate_of) REFERENCES reports(id)
        );
        CREATE TABLE IF NOT EXISTS history (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            report_id TEXT NOT NULL,
            event_at TEXT NOT NULL,
            actor TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT,
            FOREIGN KEY(report_id) REFERENCES reports(id)
        );
        CREATE INDEX IF NOT EXISTS idx_reports_status ON reports(status);
        CREATE INDEX IF NOT EXISTS idx_reports_created ON reports(created_at);
        CREATE INDEX IF NOT EXISTS idx_history_report ON history(report_id);
        """)


def log_event(report_id: str, actor: str, action: str, details: str = "") -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO history(report_id,event_at,actor,action,details) VALUES(?,?,?,?,?)",
            (report_id, now_iso(), actor.strip() or "Unknown", action, details)
        )


def safe_save(uploaded_file, prefix: str) -> str | None:
    if uploaded_file is None:
        return None
    data = uploaded_file.getvalue()
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("Image is larger than 8 MB. Please choose a smaller image.")
    if not uploaded_file.type or not uploaded_file.type.startswith("image/"):
        raise ValueError("Only image files are allowed.")
    ext = mimetypes.guess_extension(uploaded_file.type) or ".img"
    if ext == ".jpe":
        ext = ".jpg"
    filename = f"{prefix}_{uuid.uuid4().hex}{ext}"
    target = UPLOAD_DIR / filename
    target.write_bytes(data)
    return str(Path("uploads") / filename)


def resolve_upload(relative_path: str | None) -> Path | None:
    if not relative_path:
        return None
    candidate = (APP_DIR / relative_path).resolve()
    try:
        candidate.relative_to(UPLOAD_DIR.resolve())
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def load_reports() -> pd.DataFrame:
    with connect() as conn:
        df = pd.read_sql_query("SELECT * FROM reports ORDER BY created_at DESC", conn)
    if not df.empty:
        df["created_at"] = pd.to_datetime(df["created_at"], errors="coerce")
        df["observed_date"] = pd.to_datetime(df["observed_date"], errors="coerce")
        df["due_date"] = pd.to_datetime(df["due_date"], errors="coerce")
        df["verified_at"] = pd.to_datetime(df["verified_at"], errors="coerce")
    return df


def add_report(values: dict) -> str:
    report_id = "ACG-" + uuid.uuid4().hex[:8].upper()
    created = now_iso()
    # A transparent, conservative location/type check. This is a warning, not proof.
    duplicate_of = None
    lat, lon = values.get("latitude"), values.get("longitude")
    if lat is not None and lon is not None:
        with connect() as conn:
            candidates = conn.execute(
                """SELECT id, latitude, longitude, defect_type FROM reports
                   WHERE status != 'Verified' AND latitude IS NOT NULL AND longitude IS NOT NULL"""
            ).fetchall()
        for row in candidates:
            if row["defect_type"] == values["defect_type"]:
                # Haversine distance; threshold about 50 metres.
                from math import radians, sin, cos, asin, sqrt
                dlat = radians(float(lat) - float(row["latitude"]))
                dlon = radians(float(lon) - float(row["longitude"]))
                a = sin(dlat/2)**2 + cos(radians(float(lat))) * cos(radians(float(row["latitude"]))) * sin(dlon/2)**2
                distance = 6371000 * 2 * asin(min(1, sqrt(a)))
                if distance <= 50:
                    duplicate_of = row["id"]
                    break

    due_days = {"Urgent": 1, "High": 3, "Medium": 7, "Low": 14}[values["severity"]]
    due = (date.today() + timedelta(days=due_days)).isoformat()
    with connect() as conn:
        conn.execute("""
        INSERT INTO reports(
          id,created_at,observed_date,location,latitude,longitude,defect_type,
          description,severity,status,original_photo,ai_label,ai_confidence,ai_note,
          duplicate_of,due_date
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            report_id, created, values["observed_date"].isoformat(), values["location"].strip(),
            lat, lon, values["defect_type"], values["description"].strip(), values["severity"],
            "Reported", values.get("original_photo"), values.get("ai_label"),
            values.get("ai_confidence"), values.get("ai_note"), duplicate_of, due
        ))
    details = f"Created. Severity={values['severity']}; status=Reported."
    if duplicate_of:
        details += f" Possible duplicate of {duplicate_of} (same defect type within about 50 m)."
    log_event(report_id, values.get("reporter", "Reporter"), "Report created", details)
    return report_id


def seed_sample_data() -> int:
    with connect() as conn:
        count = conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
    if count:
        return 0
    examples = [
        ("Campus north gate", 30.3165, 78.0322, "Pothole", "Small pothole near the campus entrance.", "High", "Reported", 4),
        ("Main road near library", 30.3180, 78.0340, "Cracked surface", "Several visible cracks; needs inspection.", "Medium", "Under Review", 2),
        ("Bus stop approach", 30.3148, 78.0308, "Pothole", "Road surface damaged close to the bus stop.", "Urgent", "Assigned", 1),
        ("Residential lane demo", 30.3200, 78.0360, "Broken edge", "Edge damage reported in sample data.", "Low", "Verified", 20),
    ]
    ids = []
    for loc, lat, lon, typ, desc, severity, status, days_ago in examples:
        rid = "ACG-" + uuid.uuid4().hex[:8].upper()
        created_dt = datetime.now() - timedelta(days=days_ago)
        due_days = {"Urgent": 1, "High": 3, "Medium": 7, "Low": 14}[severity]
        with connect() as conn:
            conn.execute("""INSERT INTO reports(
                id,created_at,observed_date,location,latitude,longitude,defect_type,
                description,severity,status,due_date,reviewer_decision,reviewer_name,verified_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
                rid, created_dt.isoformat(timespec="seconds"), (created_dt.date()).isoformat(),
                loc, lat, lon, typ, desc, severity, status,
                (created_dt.date() + timedelta(days=due_days)).isoformat(),
                "Sample verification: demo only" if status == "Verified" else None,
                "Demo Reviewer" if status == "Verified" else None,
                created_dt.isoformat(timespec="seconds") if status == "Verified" else None
            ))
        log_event(rid, "Demo", "Sample report created", "Synthetic sample data; not a real civic report.")
        ids.append(rid)
    return len(ids)


def update_report(report_id: str, status: str, actor: str, details: str,
                  completion_photo: str | None, decision: str, reviewer: str) -> None:
    if status not in STATUSES:
        raise ValueError("Invalid status.")
    if status == "Verified" and (not completion_photo or not decision.strip() or not reviewer.strip()):
        raise ValueError("To verify a report, provide a completion photo, reviewer name and decision.")
    verified_at = now_iso() if status == "Verified" else None
    with connect() as conn:
        conn.execute("""
            UPDATE reports SET status=?,
                completion_photo=COALESCE(?,completion_photo),
                reviewer_decision=CASE WHEN ? != '' THEN ? ELSE reviewer_decision END,
                reviewer_name=CASE WHEN ? != '' THEN ? ELSE reviewer_name END,
                verified_at=CASE WHEN ? IS NOT NULL THEN ? ELSE verified_at END
            WHERE id=?
        """, (status, completion_photo, decision.strip(), decision.strip(),
              reviewer.strip(), reviewer.strip(), verified_at, verified_at, report_id))
    log_event(report_id, actor or "Reviewer", "Status changed", f"New status: {status}. {details.strip()}")
    if status == "Verified":
        log_event(report_id, reviewer, "Repair verified", decision.strip())


def get_history(report_id: str) -> pd.DataFrame:
    with connect() as conn:
        return pd.read_sql_query(
            "SELECT event_at AS Time, actor AS Actor, action AS Action, details AS Details FROM history WHERE report_id=? ORDER BY event_id DESC",
            conn, params=(report_id,)
        )


def status_badge(status: str) -> str:
    return {
        "Reported": "🟠", "Under Review": "🔎", "Assigned": "🛠️",
        "Repair Reported": "📷", "Verified": "✅"
    }.get(status, "•")


init_db()
st.set_page_config(page_title="AI City Guardian", page_icon="🏙️", layout="wide")
st.title("🏙️ AI City Guardian")
st.caption("Civic road-damage reporting and repair verification · Student MVP · Not a certified engineering tool")

with st.sidebar:
    st.header("Navigation")
    page = st.radio("Choose a page", ["Dashboard", "Submit a report", "Manage & verify", "Report history", "About & tests"])
    st.divider()
    st.caption("Local demo data is stored in `data/city_guardian.db`; images are stored in `uploads/`.")
    if st.button("Load sample reports", use_container_width=True):
        added = seed_sample_data()
        if added:
            st.success(f"Added {added} synthetic sample reports.")
        else:
            st.info("The database already contains reports. Sample data was not added.")
        st.rerun()

if page == "Dashboard":
    st.subheader("Infrastructure overview")
    df = load_reports()
    if df.empty:
        st.info("No reports yet. Submit a report or load synthetic sample reports from the sidebar.")
    else:
        today = pd.Timestamp(date.today())
        open_df = df[df["status"].isin(OPEN_STATUSES)]
        overdue = open_df[df["due_date"].notna() & (open_df["due_date"] < today)]
        verified = df[df["status"] == "Verified"]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Total reports", len(df))
        c2.metric("Open cases", len(open_df))
        c3.metric("Overdue open cases", len(overdue))
        c4.metric("Verified repairs", len(verified))
        c5, c6 = st.columns(2)
        with c5:
            st.markdown("**Cases by status**")
            st.bar_chart(df["status"].value_counts().reindex(STATUSES, fill_value=0))
        with c6:
            st.markdown("**Cases by severity**")
            st.bar_chart(df["severity"].value_counts().reindex(SEVERITIES, fill_value=0))
        st.markdown("**Report map**")
        mapped = df.dropna(subset=["latitude", "longitude"]).copy()
        if not mapped.empty:
            mapped = mapped.rename(columns={"latitude": "lat", "longitude": "lon"})
            st.map(mapped[["lat", "lon"]])
            st.caption("Map points are report locations. Sample-data coordinates are illustrative only.")
        else:
            st.info("No coordinates available yet. Add latitude and longitude when submitting a report.")
        st.markdown("**Recent reports**")
        cols = ["id", "created_at", "location", "defect_type", "severity", "status", "due_date", "duplicate_of"]
        st.dataframe(df[cols].head(15), use_container_width=True, hide_index=True)
        if not verified.empty:
            durations = []
            for _, row in verified.iterrows():
                if pd.notna(row["created_at"]) and pd.notna(row["verified_at"]):
                    durations.append((row["verified_at"] - row["created_at"]).total_seconds() / 3600)
            if durations:
                st.metric("Average report-to-verification time (hours)", f"{sum(durations)/len(durations):.1f}")
        st.caption("Overdue means an open report whose proposed due date is before today. Due dates are demo defaults, not official service commitments.")

elif page == "Submit a report":
    st.subheader("Submit road-damage report")
    st.write("Use a location you are permitted to photograph. Do not stand in traffic to take pictures.")
    with st.form("submit_report_form", clear_on_submit=True):
        col1, col2 = st.columns(2)
        with col1:
            location = st.text_input("Location / landmark *", placeholder="e.g., north entrance, near the library")
            observed_date = st.date_input("Date observed", value=date.today())
            defect_type = st.selectbox("Defect type", ["Pothole", "Cracked surface", "Broken edge", "Uneven surface", "Drainage-related road damage", "Other"])
            severity = st.select_slider("Preliminary severity", options=SEVERITIES, value="Medium")
        with col2:
            latitude_text = st.text_input("Latitude (optional)", placeholder="e.g., 30.3165")
            longitude_text = st.text_input("Longitude (optional)", placeholder="e.g., 78.0322")
            reporter = st.text_input("Reporter name / team (optional)", value="Student Team")
            due_note = st.caption("The application proposes a default review deadline based on severity; a human reviewer must confirm priority.")
        description = st.text_area("Describe the issue *", max_chars=1000, placeholder="Describe visible damage and nearby landmark.")
        photo = st.file_uploader("Road photo (JPG, PNG, WEBP; maximum 8 MB)", type=["jpg", "jpeg", "png", "webp"])
        submitted = st.form_submit_button("Create report", type="primary", use_container_width=True)
    if submitted:
        errors = []
        if not location.strip():
            errors.append("Enter a location or landmark.")
        if not description.strip():
            errors.append("Enter a short description.")
        if photo is None:
            errors.append("Upload a road-damage photo.")
        lat = lon = None
        try:
            if latitude_text.strip():
                lat = float(latitude_text.strip())
                if not -90 <= lat <= 90:
                    errors.append("Latitude must be between -90 and 90.")
            if longitude_text.strip():
                lon = float(longitude_text.strip())
                if not -180 <= lon <= 180:
                    errors.append("Longitude must be between -180 and 180.")
            if (lat is None) != (lon is None):
                errors.append("Enter both latitude and longitude, or leave both blank.")
        except ValueError:
            errors.append("Latitude and longitude must be numeric.")
        if errors:
            for error in errors:
                st.error(error)
        else:
            try:
                saved_photo = safe_save(photo, "report")
                # AI is deliberately not fabricated in the MVP; human triage is the honest baseline.
                values = {
                    "observed_date": observed_date, "location": location, "latitude": lat, "longitude": lon,
                    "defect_type": defect_type, "description": description, "severity": severity,
                    "original_photo": saved_photo, "reporter": reporter,
                    "ai_label": None, "ai_confidence": None,
                    "ai_note": "AI detection not enabled in this MVP; human review required."
                }
                rid = add_report(values)
                st.success(f"Report created successfully: {rid}")
                st.info("Save this report ID for follow-up. The current version does not make automatic AI predictions.")
            except (OSError, ValueError) as exc:
                st.error(str(exc))

elif page == "Manage & verify":
    st.subheader("Manage reports and verify repairs")
    df = load_reports()
    if df.empty:
        st.info("No reports to manage yet.")
    else:
        options = df["id"].tolist()
        chosen = st.selectbox("Select report", options, format_func=lambda rid: f"{rid} — {df.loc[df['id']==rid, 'location'].iloc[0]} ({df.loc[df['id']==rid, 'status'].iloc[0]})")
        row = df[df["id"] == chosen].iloc[0]
        st.markdown(f"### {chosen}")
        st.write(f"**Location:** {row['location']}  |  **Type:** {row['defect_type']}  |  **Severity:** {row['severity']}")
        st.write(f"**Description:** {row['description']}")
        original = resolve_upload(row["original_photo"])
        if original:
            st.image(str(original), caption="Original report photo", width=500)
        if row["duplicate_of"]:
            st.warning(f"Possible duplicate of {row['duplicate_of']}. Confirm manually before merging or closing.")
        with st.form("manage_report_form"):
            actor = st.text_input("Your name / team", value="Authorized Reviewer")
            new_status = st.selectbox("New status", STATUSES, index=STATUSES.index(row["status"]))
            details = st.text_area("Update notes", placeholder="What was checked, assigned or completed?")
            completion = st.file_uploader("Completion / after photo (required for verification)", type=["jpg", "jpeg", "png", "webp"])
            reviewer = st.text_input("Reviewer name (required to verify)", value="")
            decision = st.text_area("Verification decision (required to verify)", placeholder="Describe what was checked and the outcome.")
            save_update = st.form_submit_button("Save update", type="primary", use_container_width=True)
        if save_update:
            try:
                completion_path = safe_save(completion, "completion") if completion else None
                update_report(chosen, new_status, actor, details, completion_path, decision, reviewer)
                st.success("Report updated and history recorded.")
                st.rerun()
            except (OSError, ValueError) as exc:
                st.error(str(exc))
        latest = load_reports()
        current = latest[latest["id"] == chosen].iloc[0]
        after = resolve_upload(current["completion_photo"])
        if after:
            st.image(str(after), caption="Completion photo", width=500)
        st.markdown("**Audit history**")
        history = get_history(chosen)
        st.dataframe(history, use_container_width=True, hide_index=True)

elif page == "Report history":
    st.subheader("Search and export reports")
    df = load_reports()
    if df.empty:
        st.info("No reports yet.")
    else:
        c1, c2, c3 = st.columns(3)
        with c1:
            status_filter = st.multiselect("Status", STATUSES, default=STATUSES)
        with c2:
            severity_filter = st.multiselect("Severity", SEVERITIES, default=SEVERITIES)
        with c3:
            search = st.text_input("Search ID, location or description")
        filtered = df[df["status"].isin(status_filter) & df["severity"].isin(severity_filter)]
        if search.strip():
            q = search.strip().lower()
            filtered = filtered[filtered.apply(lambda r: q in " ".join(str(r.get(k, "")) for k in ["id", "location", "description", "defect_type"]).lower(), axis=1)]
        show_cols = ["id", "created_at", "observed_date", "location", "defect_type", "severity", "status", "due_date", "duplicate_of", "reviewer_name", "reviewer_decision"]
        st.dataframe(filtered[show_cols], use_container_width=True, hide_index=True)
        csv = filtered[show_cols].to_csv(index=False).encode("utf-8")
        st.download_button("Download filtered reports (CSV)", csv, "ai_city_guardian_reports.csv", "text/csv")
        selected = st.selectbox("View audit history for report", filtered["id"].tolist() or [""], disabled=filtered.empty)
        if selected:
            st.dataframe(get_history(selected), use_container_width=True, hide_index=True)

else:
    st.subheader("About this MVP")
    st.markdown("""
    **What is included**
    - Local SQLite storage for reports and audit events.
    - Road photo upload and completion-photo verification.
    - Location fields and map display.
    - Status management, due-date indicators, CSV export and basic duplicate warnings.
    - Synthetic sample reports for demonstrations.

    **What is not included yet**
    - A trained or integrated AI road-damage model.
    - User accounts, production authentication or role-based access control.
    - Official municipal integrations, notifications or guaranteed service-level deadlines.
    - Automated engineering severity assessment.

    **Important:** This is a student prototype. It is not a certified road-safety tool. Do not use its predictions or sample data to make safety-critical decisions.
    """)
    st.markdown("### Local setup")
    st.code("""# Windows PowerShell or Command Prompt
    py -m venv .venv
    .venv\\\\Scripts\\\\activate
    pip install -r requirements.txt
    streamlit run app.py""", language="powershell")
    st.markdown("### Testing checklist")
    tests = [
        "Create a report with a valid image and required text.",
        "Reject a report with missing location, description or image.",
        "Reject invalid latitude/longitude and files larger than 8 MB.",
        "Confirm a report persists after restarting the app.",
        "Submit two same-type reports within about 50 m and inspect duplicate warning.",
        "Change status and confirm a history entry is saved.",
        "Attempt verification without a completion photo, reviewer and decision; it should be rejected.",
        "Verify with all required evidence and check the audit history.",
        "Export filtered reports to CSV.",
        "Test blurry, irrelevant and large images; confirm AI is not falsely claimed to be active."
    ]
    for item in tests:
        st.checkbox(item, key="test_" + hashlib.sha1(item.encode()).hexdigest()[:12])
    st.caption("Check these manually during the first MVP test. These checkboxes are a testing checklist, not an automated test report.")

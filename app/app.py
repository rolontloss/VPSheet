import csv
import os
from datetime import datetime
from io import StringIO
from typing import Dict, Optional

from flask import (
    Flask,
    Response,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_sqlalchemy import SQLAlchemy

DEFAULT_SETTINGS = {
    "organization_name": "Timeclock",
    "default_break_type": "unpaid",
    "sso_enabled": "false",
    "sso_provider_name": "",
    "sso_metadata_url": "",
    "sso_client_id": "",
    "sso_client_secret": "",
}

DEFAULT_ADMIN_PASSWORD = "track-admin"

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "timeclock.sqlite")

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key")
database_uri = os.environ.get("DATABASE_URL") or f"sqlite:///{DB_PATH}"
app.config["SQLALCHEMY_DATABASE_URI"] = database_uri
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    badge = db.Column(db.String(120), unique=True, nullable=False)

    shifts = db.relationship("Shift", back_populates="user")


class Job(db.Model):
    __tablename__ = "jobs"

    id = db.Column(db.Integer, primary_key=True)
    label = db.Column(db.String(120), nullable=False, unique=True)

    segments = db.relationship("Segment", back_populates="job")


class Shift(db.Model):
    __tablename__ = "shifts"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    start_ts = db.Column(db.DateTime, nullable=False)
    end_ts = db.Column(db.DateTime)

    user = db.relationship("User", back_populates="shifts")
    segments = db.relationship(
        "Segment", back_populates="shift", order_by="Segment.start_ts"
    )
    breaks = db.relationship(
        "Break", back_populates="shift", order_by="Break.start_ts"
    )


class Segment(db.Model):
    __tablename__ = "segments"

    id = db.Column(db.Integer, primary_key=True)
    shift_id = db.Column(db.Integer, db.ForeignKey("shifts.id"), nullable=False)
    job_id = db.Column(db.Integer, db.ForeignKey("jobs.id"), nullable=False)
    start_ts = db.Column(db.DateTime, nullable=False)
    end_ts = db.Column(db.DateTime)

    shift = db.relationship("Shift", back_populates="segments")
    job = db.relationship("Job", back_populates="segments")


class Break(db.Model):
    __tablename__ = "breaks"

    id = db.Column(db.Integer, primary_key=True)
    shift_id = db.Column(db.Integer, db.ForeignKey("shifts.id"), nullable=False)
    start_ts = db.Column(db.DateTime, nullable=False)
    end_ts = db.Column(db.DateTime)
    break_type = db.Column(db.String(20), nullable=False, default="unpaid")

    shift = db.relationship("Shift", back_populates="breaks")


class AppSetting(db.Model):
    __tablename__ = "app_settings"

    key = db.Column(db.String(120), primary_key=True)
    value = db.Column(db.Text, nullable=False)


def init_db() -> None:
    db.create_all()

    if not User.query.first():
        demo_users = [
            User(name="Ada Lovelace", badge="1001"),
            User(name="Grace Hopper", badge="1002"),
            User(name="Katherine Johnson", badge="1003"),
        ]
        db.session.add_all(demo_users)

    if not Job.query.first():
        demo_jobs = [
            Job(label="Job A"),
            Job(label="Job B"),
            Job(label="Job C"),
        ]
        db.session.add_all(demo_jobs)

    for key, value in DEFAULT_SETTINGS.items():
        if not AppSetting.query.get(key):
            db.session.add(AppSetting(key=key, value=value))

    db.session.commit()


def get_setting(key: str, default: Optional[str] = None) -> str:
    setting = AppSetting.query.get(key)
    if setting:
        return setting.value
    return default if default is not None else ""


def set_setting(key: str, value: str) -> None:
    setting = AppSetting.query.get(key)
    if setting:
        setting.value = value
    else:
        db.session.add(AppSetting(key=key, value=value))


def admin_password() -> str:
    return os.environ.get("ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)


@app.before_first_request
def setup() -> None:
    init_db()


def current_user() -> Optional[User]:
    user_id = session.get("user_id")
    if not user_id:
        return None
    return User.query.get(user_id)


def current_shift(user: User) -> Optional[Shift]:
    return Shift.query.filter(Shift.user_id == user.id, Shift.end_ts.is_(None)).first()


def open_segment(shift: Shift) -> Optional[Segment]:
    return (
        Segment.query.filter(
            Segment.shift_id == shift.id, Segment.end_ts.is_(None)
        )
        .order_by(Segment.start_ts.desc())
        .first()
    )


def open_break(shift: Shift) -> Optional[Break]:
    return (
        Break.query.filter(Break.shift_id == shift.id, Break.end_ts.is_(None))
        .order_by(Break.start_ts.desc())
        .first()
    )


def now_utc() -> datetime:
    return datetime.utcnow()


def ensure_logged_in() -> Optional[User]:
    user = current_user()
    if not user:
        flash("Please log in first.", "warning")
        return None
    return user


@app.route("/", methods=["GET"])
def index():
    user = current_user()
    if user:
        return redirect(url_for("shift_view"))
    users = User.query.order_by(User.name).all()
    return render_template("login.html", users=users)


@app.post("/login")
def login():
    badge = request.form.get("badge")
    name = request.form.get("name")

    if not badge:
        flash("Badge or PIN is required", "danger")
        return redirect(url_for("index"))

    user = User.query.filter_by(badge=badge).first()
    if not user:
        if not name:
            flash("New users must provide a name", "danger")
            return redirect(url_for("index"))
        user = User(name=name, badge=badge)
        db.session.add(user)
        db.session.commit()
        flash("User created and logged in.", "success")
    else:
        flash(f"Welcome back, {user.name}!", "success")

    session["user_id"] = user.id
    return redirect(url_for("shift_view"))


@app.post("/logout")
def logout():
    session.clear()
    flash("Logged out.", "info")
    return redirect(url_for("index"))


@app.post("/start")
def start_shift():
    user = ensure_logged_in()
    if not user:
        return redirect(url_for("index"))

    if current_shift(user):
        flash("You already have an active shift.", "warning")
        return redirect(url_for("shift_view"))

    shift = Shift(user_id=user.id, start_ts=now_utc())
    db.session.add(shift)
    db.session.commit()
    flash("Shift started. Pick your first job.", "success")
    return redirect(url_for("select_job"))


@app.route("/select-job", methods=["GET", "POST"])
def select_job():
    user = ensure_logged_in()
    if not user:
        return redirect(url_for("index"))

    shift = current_shift(user)
    if not shift:
        flash("Start a shift first.", "warning")
        return redirect(url_for("shift_view"))

    if request.method == "POST":
        job_id = request.form.get("job_id")
        job = Job.query.get(job_id)
        if not job:
            flash("Select a valid job.", "danger")
            return redirect(url_for("select_job"))

        if open_break(shift):
            flash("End the break before selecting a job.", "danger")
            return redirect(url_for("shift_view"))

        segment = open_segment(shift)
        now = now_utc()
        if segment:
            segment.end_ts = now

        new_segment = Segment(
            shift_id=shift.id, job_id=job.id, start_ts=now
        )
        db.session.add(new_segment)
        db.session.commit()
        flash(f"Tracking time for {job.label}.", "success")
        return redirect(url_for("shift_view"))

    jobs = Job.query.order_by(Job.label).all()
    active_segment = open_segment(shift)
    recent_job_id = active_segment.job_id if active_segment else None
    return render_template(
        "select_job.html", jobs=jobs, shift=shift, recent_job_id=recent_job_id
    )


@app.post("/start-break")
def start_break():
    user = ensure_logged_in()
    if not user:
        return redirect(url_for("index"))

    shift = current_shift(user)
    if not shift:
        flash("No active shift.", "warning")
        return redirect(url_for("shift_view"))

    if open_break(shift):
        flash("A break is already running.", "warning")
        return redirect(url_for("shift_view"))

    segment = open_segment(shift)
    now = now_utc()
    if segment:
        segment.end_ts = now

    break_type = get_setting("default_break_type", DEFAULT_SETTINGS["default_break_type"])
    if break_type not in {"paid", "unpaid"}:
        break_type = DEFAULT_SETTINGS["default_break_type"]

    new_break = Break(shift_id=shift.id, start_ts=now, break_type=break_type)
    db.session.add(new_break)
    db.session.commit()
    flash("Break started.", "info")
    return redirect(url_for("shift_view"))


@app.post("/end-break")
def end_break():
    user = ensure_logged_in()
    if not user:
        return redirect(url_for("index"))

    shift = current_shift(user)
    if not shift:
        flash("No active shift.", "warning")
        return redirect(url_for("shift_view"))

    brk = open_break(shift)
    if not brk:
        flash("No active break to end.", "warning")
        return redirect(url_for("shift_view"))

    brk.end_ts = now_utc()
    db.session.commit()
    flash("Break ended. Pick a job to resume work.", "success")
    return redirect(url_for("select_job"))


@app.post("/switch-job")
def switch_job():
    user = ensure_logged_in()
    if not user:
        return redirect(url_for("index"))

    shift = current_shift(user)
    if not shift:
        flash("No active shift.", "warning")
        return redirect(url_for("shift_view"))

    if open_break(shift):
        flash("End the break before switching jobs.", "danger")
        return redirect(url_for("shift_view"))

    return redirect(url_for("select_job"))


@app.post("/end")
def end_shift():
    user = ensure_logged_in()
    if not user:
        return redirect(url_for("index"))

    shift = current_shift(user)
    if not shift:
        flash("No active shift.", "warning")
        return redirect(url_for("shift_view"))

    now = now_utc()

    brk = open_break(shift)
    if brk:
        brk.end_ts = now

    segment = open_segment(shift)
    if segment:
        segment.end_ts = now

    shift.end_ts = now
    db.session.commit()
    flash("Shift ended.", "info")
    return redirect(url_for("shift_summary", shift_id=shift.id))


def calculate_shift_totals(shift: Shift) -> Dict:
    segment_hours: Dict[int, float] = {}
    total_segment_hours = 0.0

    for segment in shift.segments:
        if not segment.end_ts:
            continue
        duration = (segment.end_ts - segment.start_ts).total_seconds() / 3600
        total_segment_hours += duration
        segment_hours[segment.job_id] = segment_hours.get(segment.job_id, 0.0) + duration

    break_totals = {"paid": 0.0, "unpaid": 0.0}
    for brk in shift.breaks:
        if not brk.end_ts:
            continue
        duration = (brk.end_ts - brk.start_ts).total_seconds() / 3600
        break_totals[brk.break_type] += duration

    total_break_hours = break_totals["paid"] + break_totals["unpaid"]
    total_work_hours = total_segment_hours - break_totals["unpaid"]

    shift_duration = 0.0
    if shift.end_ts:
        shift_duration = (shift.end_ts - shift.start_ts).total_seconds() / 3600

    return {
        "segment_hours": segment_hours,
        "total_segment_hours": total_segment_hours,
        "break_totals": break_totals,
        "total_break_hours": total_break_hours,
        "total_work_hours": total_work_hours,
        "shift_duration": shift_duration,
    }


@app.route("/shift")
def shift_view():
    user = ensure_logged_in()
    if not user:
        return redirect(url_for("index"))

    shift = current_shift(user)
    if not shift:
        jobs = Job.query.order_by(Job.label).all()
        return render_template("shift_off.html", jobs=jobs, user=user)

    totals = calculate_shift_totals(shift)
    job_totals = []
    for job_id, hours in totals["segment_hours"].items():
        job = Job.query.get(job_id)
        if job:
            job_totals.append((job.label, hours))
    job_totals.sort(key=lambda item: item[0])

    segment = open_segment(shift)
    brk = open_break(shift)

    status_label = "Off Shift"
    if brk:
        status_label = "On Break"
    elif segment:
        status_label = f"On Job: {segment.job.label}"
    else:
        status_label = "Awaiting Job"

    return render_template(
        "shift_on.html",
        shift=shift,
        user=user,
        totals=totals,
        job_totals=job_totals,
        active_segment=segment,
        active_break=brk,
        status_label=status_label,
    )


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        password = request.form.get("password", "")
        if password == admin_password():
            session["is_admin"] = True
            flash("Administrator login successful.", "success")
            return redirect(url_for("admin_settings"))
        flash("Incorrect administrator password.", "danger")
    return render_template("admin_login.html")


@app.post("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)
    flash("Administrator logged out.", "info")
    return redirect(url_for("index"))


@app.route("/admin/settings", methods=["GET", "POST"])
def admin_settings():
    if not session.get("is_admin"):
        return redirect(url_for("admin_login"))

    settings = {key: get_setting(key, default) for key, default in DEFAULT_SETTINGS.items()}

    if request.method == "POST":
        action = request.form.get("action", "update_settings")
        if action == "add_job":
            label = request.form.get("job_label", "").strip()
            if not label:
                flash("Job label is required.", "danger")
                return redirect(url_for("admin_settings"))
            if Job.query.filter_by(label=label).first():
                flash("A job with that label already exists.", "warning")
                return redirect(url_for("admin_settings"))
            db.session.add(Job(label=label))
            db.session.commit()
            flash("Job added.", "success")
            return redirect(url_for("admin_settings"))

        if action == "delete_job":
            job_id = request.form.get("job_id")
            job = Job.query.get(job_id)
            if not job:
                flash("Job not found.", "danger")
                return redirect(url_for("admin_settings"))
            if job.segments:
                flash("Cannot delete a job with recorded segments.", "danger")
                return redirect(url_for("admin_settings"))
            db.session.delete(job)
            db.session.commit()
            flash("Job deleted.", "success")
            return redirect(url_for("admin_settings"))

        organization_name = request.form.get("organization_name", "").strip() or DEFAULT_SETTINGS["organization_name"]
        default_break_type = request.form.get("default_break_type", DEFAULT_SETTINGS["default_break_type"])
        if default_break_type not in {"paid", "unpaid"}:
            default_break_type = DEFAULT_SETTINGS["default_break_type"]

        sso_enabled = "true" if request.form.get("sso_enabled") == "on" else "false"
        sso_provider_name = request.form.get("sso_provider_name", "").strip()
        sso_metadata_url = request.form.get("sso_metadata_url", "").strip()
        sso_client_id = request.form.get("sso_client_id", "").strip()
        sso_client_secret = request.form.get("sso_client_secret", "").strip()

        set_setting("organization_name", organization_name)
        set_setting("default_break_type", default_break_type)
        set_setting("sso_enabled", sso_enabled)
        set_setting("sso_provider_name", sso_provider_name)
        set_setting("sso_metadata_url", sso_metadata_url)
        set_setting("sso_client_id", sso_client_id)
        set_setting("sso_client_secret", sso_client_secret)

        db.session.commit()
        flash("Settings updated.", "success")
        return redirect(url_for("admin_settings"))

    jobs = Job.query.order_by(Job.label).all()
    return render_template("admin_settings.html", settings=settings, jobs=jobs)


@app.context_processor
def inject_settings():
    organization_name = get_setting("organization_name", DEFAULT_SETTINGS["organization_name"])
    sso_enabled = get_setting("sso_enabled", DEFAULT_SETTINGS["sso_enabled"]) == "true"
    sso_provider_name = get_setting("sso_provider_name", DEFAULT_SETTINGS["sso_provider_name"])
    return {
        "organization_name": organization_name,
        "sso_enabled": sso_enabled,
        "sso_provider_name": sso_provider_name,
    }


@app.route("/shift/<int:shift_id>/summary")
def shift_summary(shift_id: int):
    user = ensure_logged_in()
    if not user:
        return redirect(url_for("index"))

    shift = Shift.query.get_or_404(shift_id)
    if shift.user_id != user.id:
        flash("You do not have access to this shift.", "danger")
        return redirect(url_for("shift_view"))

    totals = calculate_shift_totals(shift)
    job_details = []
    for job_id, hours in totals["segment_hours"].items():
        job = Job.query.get(job_id)
        job_details.append((job.label, hours))

    job_details.sort(key=lambda j: j[0])

    return render_template(
        "shift_summary.html",
        shift=shift,
        totals=totals,
        job_details=job_details,
    )


def slugify_job_label(label: str) -> str:
    safe = label.lower().strip().replace(" ", "_")
    return f"job_{''.join(ch for ch in safe if ch.isalnum() or ch == '_')}"


@app.route("/csv/summary")
def csv_summary():
    shifts = Shift.query.filter(Shift.end_ts.isnot(None)).order_by(Shift.start_ts).all()
    all_job_ids = {
        segment.job_id for shift in shifts for segment in shift.segments if segment.end_ts
    }
    job_labels = {
        job_id: Job.query.get(job_id).label for job_id in all_job_ids
    }

    fieldnames = [
        "date",
        "user_id",
        "user_name",
        "shift_start",
        "shift_end",
        "total_work_hours",
        "total_break_hours",
    ]

    for job_id, label in sorted(job_labels.items(), key=lambda item: item[1]):
        fieldnames.append(slugify_job_label(label))

    def generate():
        output = StringIO()
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        yield output.getvalue()
        output.seek(0)
        output.truncate(0)

        for shift in shifts:
            totals = calculate_shift_totals(shift)
            row = {
                "date": shift.start_ts.date().isoformat(),
                "user_id": shift.user_id,
                "user_name": shift.user.name,
                "shift_start": shift.start_ts.isoformat(timespec="seconds"),
                "shift_end": shift.end_ts.isoformat(timespec="seconds")
                if shift.end_ts
                else "",
                "total_work_hours": f"{totals['total_work_hours']:.2f}",
                "total_break_hours": f"{totals['total_break_hours']:.2f}",
            }
            for job_id, label in job_labels.items():
                slug = slugify_job_label(label)
                row[slug] = f"{totals['segment_hours'].get(job_id, 0.0):.2f}"

            writer.writerow(row)
            yield output.getvalue()
            output.seek(0)
            output.truncate(0)

    filename = f"summary_{datetime.utcnow().date().isoformat()}.csv"
    return Response(
        generate(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.route("/csv/detail")
def csv_detail():
    shifts = Shift.query.filter(Shift.end_ts.isnot(None)).order_by(Shift.start_ts).all()

    fieldnames = [
        "date",
        "user_id",
        "user_name",
        "record_type",
        "job_id",
        "job_label",
        "break_type",
        "start_ts",
        "end_ts",
        "duration_hours",
    ]

    def generate():
        output = StringIO()
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        yield output.getvalue()
        output.seek(0)
        output.truncate(0)

        for shift in shifts:
            for segment in shift.segments:
                if not segment.end_ts:
                    continue
                duration = (segment.end_ts - segment.start_ts).total_seconds() / 3600
                row = {
                    "date": shift.start_ts.date().isoformat(),
                    "user_id": shift.user_id,
                    "user_name": shift.user.name,
                    "record_type": "segment",
                    "job_id": segment.job_id,
                    "job_label": segment.job.label,
                    "break_type": "",
                    "start_ts": segment.start_ts.isoformat(timespec="seconds"),
                    "end_ts": segment.end_ts.isoformat(timespec="seconds"),
                    "duration_hours": f"{duration:.2f}",
                }
                writer.writerow(row)
                yield output.getvalue()
                output.seek(0)
                output.truncate(0)

            for brk in shift.breaks:
                if not brk.end_ts:
                    continue
                duration = (brk.end_ts - brk.start_ts).total_seconds() / 3600
                row = {
                    "date": shift.start_ts.date().isoformat(),
                    "user_id": shift.user_id,
                    "user_name": shift.user.name,
                    "record_type": "break",
                    "job_id": "",
                    "job_label": "",
                    "break_type": brk.break_type,
                    "start_ts": brk.start_ts.isoformat(timespec="seconds"),
                    "end_ts": brk.end_ts.isoformat(timespec="seconds"),
                    "duration_hours": f"{duration:.2f}",
                }
                writer.writerow(row)
                yield output.getvalue()
                output.seek(0)
                output.truncate(0)

    filename = f"detail_{datetime.utcnow().date().isoformat()}.csv"
    return Response(
        generate(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", 9845))
    app.run(host="0.0.0.0", port=port, debug=True)

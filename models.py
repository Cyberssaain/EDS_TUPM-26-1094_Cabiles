from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin

db = SQLAlchemy()


class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='viewer')  # 'admin' or 'viewer'
    display_name = db.Column(db.String(100), nullable=True)
    image_filename = db.Column(db.String(255), nullable=True)

    def __repr__(self):
        return f'<User {self.email} ({self.role})>'


class Student(db.Model):
    __tablename__ = 'students'
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)

    def __repr__(self):
        return f'<Student {self.full_name}>'


class AnalysisRun(db.Model):
    __tablename__ = 'analysis_runs'
    id = db.Column(db.Integer, primary_key=True)
    topic_id = db.Column(db.String(20), nullable=False, default='REN-01')
    researcher_name = db.Column(db.String(120), nullable=False, default='Gerald Angelo Q. Cabiles')
    student_id = db.Column(db.String(50), nullable=False, default='TUPM-26-1094')
    github_handle = db.Column(db.String(80), nullable=False, default='Cyberssaain')
    filter_summary = db.Column(db.String(255), nullable=False)
    raw_rows = db.Column(db.Integer, nullable=False, default=0)
    filtered_rows = db.Column(db.Integer, nullable=False, default=0)
    cleaned_rows = db.Column(db.Integer, nullable=False, default=0)
    flagged_outliers = db.Column(db.Integer, nullable=False, default=0)
    triggered_by = db.Column(db.String(150), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f'<AnalysisRun {self.topic_id} #{self.id} ({self.cleaned_rows} rows)>'
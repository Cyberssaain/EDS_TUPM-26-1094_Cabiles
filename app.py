import os
import uuid
from flask import Flask, render_template, redirect, url_for, request, flash, send_from_directory, abort
from flask_login import LoginManager, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

from analysis.pipeline import PROJECT_META, PipelineError, run_full_pipeline
from forms import RegisterForm, LoginForm, RunPipelineForm
from models import db, User, Student, AnalysisRun

app = Flask(__name__, instance_relative_config=True)

app.config['SECRET_KEY'] = os.environ.get('FLASK_SECRET_KEY', 'dev-only-change-in-prod')
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(app.instance_path, 'app.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

UPLOAD_FOLDER = os.path.join(app.root_path, 'static', 'uploads')
DATA_FOLDER = os.path.join(app.root_path, 'data')
OUTPUTS_FOLDER = os.path.join(app.root_path, 'outputs')
ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png'}
ALLOWED_MIME_TYPES = {'image/jpeg', 'image/png'}

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(DATA_FOLDER, exist_ok=True)
os.makedirs(os.path.join(OUTPUTS_FOLDER, 'static'), exist_ok=True)
os.makedirs(os.path.join(OUTPUTS_FOLDER, 'animations'), exist_ok=True)
os.makedirs(os.path.join(OUTPUTS_FOLDER, 'tables'), exist_ok=True)

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['DATA_FOLDER'] = DATA_FOLDER
app.config['OUTPUTS_FOLDER'] = OUTPUTS_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 2 * 1024 * 1024

db.init_app(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Please sign in to access protected research pages.'

_LATEST_PIPELINE_RESULT = None


def allowed_file(filename, mimetype):
    if not filename or '.' not in filename:
        return False
    ext = filename.rsplit('.', 1)[1].lower()
    return ext in ALLOWED_EXTENSIONS and mimetype in ALLOWED_MIME_TYPES


def get_or_run_pipeline(force_refresh=False, triggered_by=None):
    global _LATEST_PIPELINE_RESULT
    if _LATEST_PIPELINE_RESULT is None or force_refresh:
        result = run_full_pipeline(
            data_dir=app.config['DATA_FOLDER'],
            outputs_root=app.config['OUTPUTS_FOLDER'],
            raw_filename='wind_turbine_scada.csv',
        )
        _LATEST_PIPELINE_RESULT = result

        run_record = AnalysisRun(
            topic_id=result['meta']['topic_id'],
            researcher_name=result['meta']['researcher_name'],
            student_id=result['meta']['student_id'],
            github_handle=result['meta']['github_handle'],
            filter_summary=result['meta']['unique_filter'],
            raw_rows=result['raw_row_count'],
            filtered_rows=result['subset_row_count'],
            cleaned_rows=result['cleaning_summary']['final_cleaned_rows'],
            flagged_outliers=result['cleaning_summary']['flagged_outliers_count'],
            triggered_by=triggered_by or (current_user.email if current_user.is_authenticated else 'system'),
        )
        db.session.add(run_record)
        db.session.commit()

    return _LATEST_PIPELINE_RESULT


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


@app.errorhandler(404)
def page_not_found(e):
    return render_template('404.html', meta=PROJECT_META), 404


@app.route('/')
def home():
    return render_template('home.html', meta=PROJECT_META)


@app.route('/about')
def about():
    return render_template('about.html', meta=PROJECT_META)


@app.route('/contact')
def contact():
    return render_template('contact.html', meta=PROJECT_META)


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))

    form = RegisterForm()
    if form.validate_on_submit():
        normalized_email = form.email.data.strip().lower()
        existing_user = User.query.filter_by(email=normalized_email).first()
        if existing_user:
            flash("Email already registered. Please sign in or use another email address.")
            return redirect(url_for('register'))

        hashed_pw = generate_password_hash(form.password.data)
        user = User(
            email=normalized_email,
            password=hashed_pw,
            role=form.role.data,
        )
        db.session.add(user)
        db.session.commit()
        flash("Registration successful! You can now sign in.")
        return redirect(url_for('login'))

    return render_template('register.html', form=form, meta=PROJECT_META)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))

    form = LoginForm()
    if form.validate_on_submit():
        normalized_email = form.email.data.strip().lower()
        user = User.query.filter_by(email=normalized_email).first()
        if user and check_password_hash(user.password, form.password.data):
            login_user(user)
            flash("Signed in successfully.")
            next_page = request.args.get('next')
            if next_page and next_page.startswith('/'):
                return redirect(next_page)
            return redirect(url_for('dashboard'))
        flash("Invalid email or password.")

    return render_template('login.html', form=form, meta=PROJECT_META)


@app.route('/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    return render_template('logout.html', meta=PROJECT_META)


@app.route('/dashboard', methods=['GET', 'POST'])
@login_required
def dashboard():
    refresh_form = RunPipelineForm()
    force_refresh = False

    if refresh_form.validate_on_submit():
        force_refresh = True

    try:
        analysis = get_or_run_pipeline(
            force_refresh=force_refresh,
            triggered_by=current_user.email,
        )
        if force_refresh:
            flash("Pipeline refreshed and outputs regenerated from the approved dataset.")
    except PipelineError as exc:
        flash(f"Pipeline error: {exc}")
        analysis = _LATEST_PIPELINE_RESULT

    recent_runs = AnalysisRun.query.order_by(AnalysisRun.created_at.desc()).limit(5).all()
    return render_template(
        'dashboard.html',
        analysis=analysis,
        refresh_form=refresh_form,
        recent_runs=recent_runs,
        meta=PROJECT_META,
    )


@app.route('/dataset')
@login_required
def dataset_view():
    try:
        analysis = get_or_run_pipeline(force_refresh=False, triggered_by=current_user.email)
    except PipelineError as exc:
        flash(f"Dataset error: {exc}")
        analysis = _LATEST_PIPELINE_RESULT

    return render_template('dataset.html', analysis=analysis, meta=PROJECT_META)


@app.route('/protected-output/<category>/<path:filename>')
@login_required
def protected_output(category, filename):
    allowed_categories = {
        'static': os.path.join(app.config['OUTPUTS_FOLDER'], 'static'),
        'animations': os.path.join(app.config['OUTPUTS_FOLDER'], 'animations'),
        'tables': os.path.join(app.config['OUTPUTS_FOLDER'], 'tables'),
    }
    target_dir = allowed_categories.get(category)
    if not target_dir:
        abort(404)

    safe_file = secure_filename(filename)
    full_path = os.path.join(target_dir, safe_file)
    if not os.path.exists(full_path):
        abort(404)

    return send_from_directory(target_dir, safe_file)


@app.route('/students')
@login_required
def students():
    student_list = Student.query.order_by(Student.full_name).all()
    return render_template('students.html', students=student_list, meta=PROJECT_META)


@app.route('/add-student', methods=['POST'])
@login_required
def add_student():
    if current_user.role != 'admin':
        flash("Permission denied: only admins can add students.")
        return redirect(url_for('students'))

    name = request.form.get('name', '').strip()
    email = request.form.get('email', '').strip()
    if not name or not email:
        flash("Student name and email are required.")
        return redirect(url_for('students'))

    student = Student(full_name=name, email=email)
    db.session.add(student)
    db.session.commit()
    flash("Student added successfully.")
    return redirect(url_for('students'))


@app.route('/delete-student/<int:id>', methods=['POST'])
@login_required
def delete_student(id):
    if current_user.role != 'admin':
        flash("Permission denied: only admins can delete students.")
        return redirect(url_for('students'))

    student = db.get_or_404(Student, id)
    db.session.delete(student)
    db.session.commit()
    flash("Student deleted.")
    return redirect(url_for('students'))


@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    user = db.get_or_404(User, current_user.id)

    if request.method == 'POST':
        display_name = request.form.get('display_name', '').strip()
        file = request.files.get('avatar')

        if display_name:
            user.display_name = display_name

        if file and file.filename:
            if not allowed_file(file.filename, file.mimetype):
                flash("Invalid file. Only .jpg, .jpeg, and .png images are allowed.")
                return redirect(url_for('profile'))

            safe_name = secure_filename(file.filename)
            unique_filename = f"user_{user.id}_{uuid.uuid4().hex[:8]}_{safe_name}"
            save_path = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
            file.save(save_path)
            user.image_filename = unique_filename

        db.session.commit()
        flash("Profile updated successfully!")
        return redirect(url_for('profile'))

    return render_template('profile.html', user=user, meta=PROJECT_META)


if __name__ == '__main__':
    os.makedirs(app.instance_path, exist_ok=True)
    with app.app_context():
        db.create_all()
    app.run(debug=True)
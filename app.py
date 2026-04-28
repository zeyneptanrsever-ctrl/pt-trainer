"""
Replog System - Trainer Management Application
Flask + SQLite/PostgreSQL + Bootstrap 5 + FullCalendar
"""
from flask import (Flask, render_template, redirect, url_for, flash,
                   request, jsonify, abort)
from flask_sqlalchemy import SQLAlchemy
from flask_login import (LoginManager, login_user, logout_user,
                         login_required, current_user, UserMixin)
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, date, time, timedelta
from functools import wraps
import os, secrets

# ─── Configuration ────────────────────────────────────────────────────────────
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
KEY_FILE  = os.path.join(BASE_DIR, '.secret_key')

def _get_secret_key():
    # Railway / production: SECRET_KEY environment variable
    env_key = os.environ.get('SECRET_KEY')
    if env_key:
        return env_key
    # Local: persist to file
    if os.path.exists(KEY_FILE):
        with open(KEY_FILE) as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    try:
        with open(KEY_FILE, 'w') as f:
            f.write(key)
    except OSError:
        pass
    return key

def _get_db_uri():
    # Railway injects DATABASE_URL automatically for PostgreSQL
    db_url = os.environ.get('DATABASE_URL', '')
    if db_url:
        # Railway uses postgres:// but SQLAlchemy requires postgresql://
        if db_url.startswith('postgres://'):
            db_url = db_url.replace('postgres://', 'postgresql://', 1)
        return db_url
    # Local fallback: SQLite
    return f'sqlite:///{os.path.join(BASE_DIR, "trainer.db")}'

app = Flask(__name__)
app.config.update(
    SECRET_KEY               = _get_secret_key(),
    SQLALCHEMY_DATABASE_URI  = _get_db_uri(),
    SQLALCHEMY_TRACK_MODIFICATIONS = False,
    SESSION_COOKIE_HTTPONLY  = True,
    SESSION_COOKIE_SAMESITE  = 'Lax',
    SESSION_COOKIE_SECURE    = bool(os.environ.get('DATABASE_URL')),  # HTTPS only on prod
)

db           = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view         = 'login'
login_manager.login_message      = 'Bu sayfaya erişmek için giriş yapmalısınız.'
login_manager.login_message_category = 'warning'

# ─── Models ───────────────────────────────────────────────────────────────────
DAYS_TR = ['Pazartesi', 'Salı', 'Çarşamba', 'Perşembe', 'Cuma', 'Cumartesi', 'Pazar']

# Her PT'ye id'sine göre deterministik renk — scheduled / completed / kardiyo
_PT_PALETTE = [
    ('#3b82f6', '#1d4ed8'),  # mavi
    ('#10b981', '#047857'),  # yeşil
    ('#8b5cf6', '#6d28d9'),  # mor
    ('#f59e0b', '#b45309'),  # amber
    ('#0ea5e9', '#0369a1'),  # sky
    ('#ec4899', '#be185d'),  # pembe
    ('#14b8a6', '#0f766e'),  # teal
    ('#ef4444', '#b91c1c'),  # kırmızı
]

def pt_color(pt_id, status='scheduled', session_type='normal'):
    if status == 'cancelled':
        return '#94a3b8'
    base, dark = _PT_PALETTE[(pt_id - 1) % len(_PT_PALETTE)]
    if session_type == 'kardiyo':
        return '#e67e22' if status == 'scheduled' else '#d35400'
    return dark if status == 'completed' else base

class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id            = db.Column(db.Integer, primary_key=True)
    username      = db.Column(db.String(80),  unique=True, nullable=False)
    full_name     = db.Column(db.String(120), nullable=False)
    email         = db.Column(db.String(120), unique=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role          = db.Column(db.String(20),  default='pt')   # admin / pt
    is_active     = db.Column(db.Boolean,     default=True)
    created_at    = db.Column(db.DateTime,    default=datetime.utcnow)

    pt_sessions    = db.relationship('Session',      foreign_keys='Session.pt_id',
                                     backref='pt',   lazy='dynamic')
    availabilities = db.relationship('Availability', backref='pt',
                                     lazy='dynamic', cascade='all, delete-orphan')

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return check_password_hash(self.password_hash, pw)

    @property
    def is_admin(self):
        return self.role == 'admin'

    @property
    def is_manager(self):
        return self.role in ('admin', 'yonetici')


class Member(db.Model):
    __tablename__ = 'members'
    id               = db.Column(db.Integer,  primary_key=True)
    first_name       = db.Column(db.String(80),  nullable=False)
    last_name        = db.Column(db.String(80),  nullable=False)
    phone            = db.Column(db.String(20))
    email            = db.Column(db.String(120))
    birth_date       = db.Column(db.Date)
    membership_start   = db.Column(db.Date,    nullable=False)
    membership_end     = db.Column(db.Date)
    agreed_sessions    = db.Column(db.Integer, nullable=False, default=0)
    is_active          = db.Column(db.Boolean, default=True)
    notes            = db.Column(db.Text)
    created_at       = db.Column(db.DateTime, default=datetime.utcnow)
    created_by_id    = db.Column(db.Integer,  db.ForeignKey('users.id'))

    sessions = db.relationship('Session', backref='member',
                                lazy='dynamic', cascade='all, delete-orphan')

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def membership_active(self):
        if self.membership_end is None:
            return True
        return self.membership_end >= date.today()


class Session(db.Model):
    __tablename__ = 'sessions'
    id             = db.Column(db.Integer, primary_key=True)
    member_id      = db.Column(db.Integer, db.ForeignKey('members.id'), nullable=False)
    pt_id          = db.Column(db.Integer, db.ForeignKey('users.id'),   nullable=False)
    date           = db.Column(db.Date,    nullable=False)
    start_time     = db.Column(db.Time,    nullable=False)
    end_time       = db.Column(db.Time,    nullable=False)
    status         = db.Column(db.String(20), default='scheduled')  # scheduled/completed/cancelled
    session_type   = db.Column(db.String(20), default='normal')     # normal / kardiyo
    package_id     = db.Column(db.Integer,  db.ForeignKey('session_packages.id'), nullable=True)
    session_number = db.Column(db.Integer,  nullable=True)   # 1,2,3… within package
    burns_credit   = db.Column(db.Boolean,  default=False)   # True = ders hakki yakildi
    notes          = db.Column(db.Text)
    created_at     = db.Column(db.DateTime, default=datetime.utcnow)
    created_by_id  = db.Column(db.Integer,  db.ForeignKey('users.id'))

    @property
    def status_label(self):
        return {'scheduled': 'Planlandı', 'completed': 'Tamamlandı',
                'cancelled': 'İptal'}.get(self.status, self.status)

    @property
    def status_color(self):
        # Kardiyo sessions get a distinct orange color
        if self.session_type == 'kardiyo':
            return {'scheduled': '#e67e22', 'completed': '#d35400',
                    'cancelled': '#95a5a6'}.get(self.status, '#e67e22')
        return {'scheduled': '#3498db', 'completed': '#27ae60',
                'cancelled': '#95a5a6'}.get(self.status, '#3498db')

    @property
    def type_label(self):
        return 'Kardiyo' if self.session_type == 'kardiyo' else 'Normal'


class SessionPackage(db.Model):
    __tablename__ = 'session_packages'
    id             = db.Column(db.Integer, primary_key=True)
    member_id      = db.Column(db.Integer, db.ForeignKey('members.id'), nullable=False)
    pt_id          = db.Column(db.Integer, db.ForeignKey('users.id'),   nullable=False)
    day_of_week    = db.Column(db.Integer, nullable=False)   # 0=Pzt…6=Pzr
    session_time   = db.Column(db.Time,    nullable=False)
    duration_min   = db.Column(db.Integer, default=60)
    total_sessions = db.Column(db.Integer, nullable=False)
    start_date     = db.Column(db.Date,    nullable=False)
    is_active      = db.Column(db.Boolean, default=True)
    notes          = db.Column(db.Text)
    created_at     = db.Column(db.DateTime, default=datetime.utcnow)
    created_by_id  = db.Column(db.Integer,  db.ForeignKey('users.id'))

    pkg_sessions = db.relationship('Session', foreign_keys='Session.package_id',
                                    backref='package', lazy='dynamic',
                                    order_by='Session.date')

    @property
    def used_count(self):
        return Session.query.filter(
            Session.package_id == self.id,
            db.or_(
                Session.status == 'completed',
                db.and_(Session.status == 'cancelled', Session.burns_credit == True)
            )
        ).count()

    @property
    def remaining_count(self):
        return self.total_sessions - self.used_count

    @property
    def scheduled_count(self):
        return Session.query.filter_by(package_id=self.id, status='scheduled').count()

    @property
    def day_name(self):
        return DAYS_TR[self.day_of_week]


class MemberSchedule(db.Model):
    """Üyenin haftalık tekrarlayan gün/saat programı."""
    __tablename__ = 'member_schedules'
    id           = db.Column(db.Integer, primary_key=True)
    member_id    = db.Column(db.Integer, db.ForeignKey('members.id'), nullable=False)
    pt_id        = db.Column(db.Integer, db.ForeignKey('users.id'),   nullable=False)
    day_of_week  = db.Column(db.Integer, nullable=False)  # 0=Pzt … 6=Pzr
    session_time = db.Column(db.Time,    nullable=False)
    duration_min = db.Column(db.Integer, default=60)
    created_at   = db.Column(db.DateTime, default=datetime.utcnow)


class Availability(db.Model):
    __tablename__ = 'availabilities'
    id           = db.Column(db.Integer, primary_key=True)
    pt_id        = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    day_of_week  = db.Column(db.Integer, nullable=False)  # 0=Pzt … 6=Pzr
    start_time   = db.Column(db.Time,    nullable=False)
    end_time     = db.Column(db.Time,    nullable=False)

    @property
    def day_name(self):
        return DAYS_TR[self.day_of_week]


# ─── Helpers ──────────────────────────────────────────────────────────────────
@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash('Bu işlem için süper admin yetkisi gereklidir.', 'danger')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated


def manager_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_manager:
            flash('Bu işlem için yönetici yetkisi gereklidir.', 'danger')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated


def check_slot_conflict(pt_id, session_date, start, end, exclude_id=None, session_type='normal'):
    """Return conflicting session or None.

    Kardiyo seansları PT'nin zamanını meşgul etmez:
    - Kardiyo eklenirken hiçbir çakışma kontrolü yapılmaz.
    - Normal seans eklenirken yalnızca diğer normal seanslarla çakışma kontrol edilir.
    """
    if session_type == 'kardiyo':
        return None  # Kardiyo hiçbir şeyle çakışmaz

    q = Session.query.filter(
        Session.pt_id        == pt_id,
        Session.date         == session_date,
        Session.status       != 'cancelled',
        Session.session_type != 'kardiyo'   # Kardiyo seanslar normal seansı bloklamaz
    )
    if exclude_id:
        q = q.filter(Session.id != exclude_id)
    for s in q.all():
        if start < s.end_time and end > s.start_time:
            return s
    return None


def is_within_availability(pt_id, session_date, start, end):
    """Check if time falls within PT's availability for that day."""
    avails = Availability.query.filter_by(
        pt_id=pt_id, day_of_week=session_date.weekday()
    ).all()
    for a in avails:
        if a.start_time <= start and a.end_time >= end:
            return True
    return False


def parse_time(s):
    """Parse HH:MM string to time object."""
    h, m = map(int, s.split(':'))
    return time(h, m)


def add_minutes(t, minutes):
    """Add minutes to a time object."""
    total = t.hour * 60 + t.minute + minutes
    return time(total // 60 % 24, total % 60)


def generate_from_schedule(member_id, pt_id, start_date, total, day_schedules):
    """
    day_schedules: list of dicts {day_of_week, session_time, duration_min}
    Returns (created_count, skipped_messages).
    If ANY conflict is found, returns (0, skipped_messages) without adding anything.
    """
    day_schedules = sorted(day_schedules, key=lambda x: x['day_of_week'])
    week_monday   = start_date - timedelta(days=start_date.weekday())

    # --- Pass 1: collect all planned dates and check for conflicts ---
    planned, skipped, needed, week = [], [], total, 0
    while needed > 0 and week < 500:
        for sd in day_schedules:
            if needed <= 0:
                break
            session_date = week_monday + timedelta(days=sd['day_of_week'])
            if session_date < start_date:
                continue
            s_time = sd['session_time']
            e_time = add_minutes(s_time, sd['duration_min'])
            conflict = check_slot_conflict(pt_id, session_date, s_time, e_time)
            if conflict:
                skipped.append(
                    f"{session_date.strftime('%d.%m.%Y')} {s_time.strftime('%H:%M')} "
                    f"({conflict.member.full_name} ile çakışıyor)"
                )
            else:
                planned.append((session_date, s_time, e_time))
                needed -= 1
        week_monday += timedelta(days=7)
        week += 1

    if skipped:
        return 0, skipped

    # --- Pass 2: no conflicts — add all sessions ---
    for session_date, s_time, e_time in planned:
        db.session.add(Session(
            member_id=member_id, pt_id=pt_id,
            date=session_date, start_time=s_time, end_time=e_time,
            session_type='normal', created_by_id=current_user.id
        ))
    return len(planned), []


def capitalize_name(s):
    return ' '.join(w[0].upper() + w[1:].lower() if w else '' for w in s.strip().split())


def first_occurrence(start_date, day_of_week):
    """Return the first date >= start_date that falls on day_of_week."""
    days_ahead = day_of_week - start_date.weekday()
    if days_ahead < 0:
        days_ahead += 7
    return start_date + timedelta(days=days_ahead)


# ─── Auth Routes ──────────────────────────────────────────────────────────────
@app.route('/giris', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    error = None
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user = User.query.filter_by(username=username).first()
        if user and user.is_active and user.check_password(password):
            login_user(user, remember=False)
            return redirect(request.args.get('next') or url_for('dashboard'))
        error = 'Kullanıcı adı veya şifre hatalı.'
    return render_template('login.html', error=error)


@app.route('/cikis')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))


# ─── Dashboard ────────────────────────────────────────────────────────────────
@app.route('/')
@login_required
def dashboard():
    today = date.today()
    # Today's sessions for this PT (or all for admin)
    q = Session.query.filter(Session.date == today, Session.status != 'cancelled')
    if not current_user.is_manager:
        q = q.filter(Session.pt_id == current_user.id)
    today_sessions = q.order_by(Session.start_time).all()

    # Stats
    total_members = Member.query.filter_by(is_active=True).count()
    week_start    = today - timedelta(days=today.weekday())
    week_end      = week_start + timedelta(days=6)
    wq = Session.query.filter(
        Session.date.between(week_start, week_end),
        Session.status != 'cancelled'
    )
    if not current_user.is_manager:
        wq = wq.filter(Session.pt_id == current_user.id)
    week_sessions = wq.count()

    session_seqs = {}
    for s in today_sessions:
        seq = Session.query.filter(
            Session.member_id    == s.member_id,
            Session.status       != 'cancelled',
            Session.session_type != 'kardiyo',
            db.or_(
                Session.date < s.date,
                db.and_(Session.date == s.date, Session.start_time <= s.start_time)
            )
        ).count()
        session_seqs[s.id] = (seq, s.member.agreed_sessions or 0)

    pt_list = User.query.filter_by(is_active=True).filter(User.role.in_(['pt', 'yonetici'])).all() if current_user.is_manager else []
    return render_template('dashboard.html',
        today=today, today_sessions=today_sessions,
        total_members=total_members, week_sessions=week_sessions,
        pt_list=pt_list, days_tr=DAYS_TR, session_seqs=session_seqs)


# ─── Calendar API ─────────────────────────────────────────────────────────────
@app.route('/api/seanslar')
@login_required
def api_sessions():
    start_str = request.args.get('start', '')[:10]
    end_str   = request.args.get('end',   '')[:10]
    pt_filter = request.args.get('pt_id', '')

    try:
        start_date = datetime.strptime(start_str, '%Y-%m-%d').date()
        end_date   = datetime.strptime(end_str,   '%Y-%m-%d').date()
    except ValueError:
        return jsonify([])

    q = Session.query.filter(Session.date.between(start_date, end_date))
    if not current_user.is_manager:
        q = q.filter(Session.pt_id == current_user.id)
    elif pt_filter:
        q = q.filter(Session.pt_id == int(pt_filter))

    events = []
    for s in q.all():
        kardiyo = s.session_type == 'kardiyo'
        seq = Session.query.filter(
            Session.member_id    == s.member_id,
            Session.status       != 'cancelled',
            Session.session_type != 'kardiyo',
            db.or_(
                Session.date < s.date,
                db.and_(Session.date == s.date, Session.start_time <= s.start_time)
            )
        ).count()
        agreed  = 0 if kardiyo else (s.member.agreed_sessions or 0)
        progress = f' ({seq}/{agreed})' if agreed else ''
        title   = ('🏃 ' if kardiyo else '') + s.member.full_name + progress
        color   = pt_color(s.pt_id, s.status, s.session_type)
        events.append({
            'id':              s.id,
            'title':           title,
            'start':           f"{s.date}T{s.start_time.strftime('%H:%M')}",
            'end':             f"{s.date}T{s.end_time.strftime('%H:%M')}",
            'backgroundColor': color,
            'borderColor':     color,
            'textColor':       '#ffffff',
            'classNames':      ['ev-kardiyo'] if kardiyo else ['ev-normal'],
            'extendedProps': {
                'status':         s.status,
                'status_label':   s.status_label,
                'session_type':   s.session_type,
                'type_label':     s.type_label,
                'pt_name':        s.pt.full_name,
                'notes':          s.notes or '',
                'member_id':      s.member_id,
                'pt_id':          s.pt_id,
                'package_id':     s.package_id,
                'session_number': s.session_number,
                'burns_credit':   s.burns_credit,
                'session_seq':    seq,
                'agreed_sessions': agreed,
            }
        })
    return jsonify(events)


@app.route('/api/slot-kontrol')
@login_required
def api_check_slot():
    pt_id      = int(request.args.get('pt_id', current_user.id))
    date_str   = request.args.get('date', '')
    start_str  = request.args.get('start', '')
    end_str    = request.args.get('end', '')
    exclude_id = request.args.get('exclude')

    try:
        s_date  = datetime.strptime(date_str, '%Y-%m-%d').date()
        s_start = parse_time(start_str)
        s_end   = parse_time(end_str)
    except (ValueError, AttributeError):
        return jsonify({'ok': False, 'message': 'Geçersiz tarih/saat.'})

    s_type      = request.args.get('session_type', 'normal')
    recur_weeks = int(request.args.get('recur_weeks', 1))
    exc         = int(exclude_id) if exclude_id else None

    for week in range(recur_weeks):
        check_date = s_date + timedelta(days=7 * week)
        conflict   = check_slot_conflict(pt_id, check_date, s_start, s_end, exc, session_type=s_type)
        if conflict:
            return jsonify({
                'ok': False,
                'message': (f"{check_date.strftime('%d.%m.%Y')} tarihinde "
                            f"{conflict.member.full_name} ile dolu "
                            f"({conflict.start_time.strftime('%H:%M')}-{conflict.end_time.strftime('%H:%M')})")
            })

    if s_type != 'kardiyo':
        avails = Availability.query.filter_by(pt_id=pt_id, day_of_week=s_date.weekday()).all()
        if avails and not is_within_availability(pt_id, s_date, s_start, s_end):
            return jsonify({'ok': False, 'message': "Seçilen saat PT'nin müsaitlik saatleri dışında."})

    return jsonify({'ok': True})


@app.route('/api/uyeler-ara')
@login_required
def api_members_search():
    q = request.args.get('q', '').strip()
    members = Member.query.filter(
        Member.is_active == True,
        (Member.first_name + ' ' + Member.last_name).ilike(f'%{q}%')
    ).limit(20).all()
    return jsonify([{'id': m.id, 'text': m.full_name, 'phone': m.phone or ''} for m in members])


@app.route('/api/pt-gunluk/<int:pt_id>')
@login_required
def api_pt_daily(pt_id):
    """Return booked time slots for a PT grouped by day-of-week (next 8 weeks)."""
    today   = date.today()
    future  = today + timedelta(days=56)
    sessions = Session.query.filter(
        Session.pt_id  == pt_id,
        Session.date.between(today, future),
        Session.status != 'cancelled',
        Session.session_type != 'kardiyo'
    ).order_by(Session.date, Session.start_time).all()

    # Unique slots per day; keep first member name encountered
    by_dow = {i: [] for i in range(7)}
    seen   = {i: set() for i in range(7)}
    for s in sessions:
        dow  = s.date.weekday()
        slot = f"{s.start_time.strftime('%H:%M')}-{s.end_time.strftime('%H:%M')}"
        if slot not in seen[dow]:
            seen[dow].add(slot)
            by_dow[dow].append({'slot': slot, 'member': s.member.full_name})

    return jsonify({str(k): v for k, v in by_dow.items()})


@app.route('/api/uye-program/<int:mid>')
@login_required
def api_member_schedule(mid):
    """Return member info + saved weekly schedule."""
    member = db.session.get(Member, mid) or abort(404)
    scheds = MemberSchedule.query.filter_by(member_id=mid).order_by(
        MemberSchedule.day_of_week).all()
    scheduled_count = Session.query.filter(
        Session.member_id    == mid,
        Session.status       != 'cancelled',
        Session.session_type != 'kardiyo'
    ).count()
    return jsonify({
        'membership_start':  member.membership_start.strftime('%Y-%m-%d') if member.membership_start else '',
        'agreed_sessions':   member.agreed_sessions or 0,
        'scheduled_count':   scheduled_count,
        'schedule': [
            {'day_of_week':  s.day_of_week,
             'session_time': s.session_time.strftime('%H:%M'),
             'duration_min': s.duration_min}
            for s in scheds
        ]
    })


# ─── Calendar Page ────────────────────────────────────────────────────────────
@app.route('/takvim')
@login_required
def calendar():
    pt_list = User.query.filter_by(is_active=True).filter(User.role.in_(['pt', 'yonetici'])).all() if current_user.is_manager else []
    pt_colors_map = {p.id: pt_color(p.id) for p in pt_list}
    return render_template('calendar.html', pt_list=pt_list, pt_colors_map=pt_colors_map)


# ─── Sessions (CRUD) ──────────────────────────────────────────────────────────
@app.route('/seans/ekle', methods=['GET', 'POST'])
@login_required
@manager_required
def session_add():
    pt_list = User.query.filter_by(is_active=True).filter(User.role.in_(['pt', 'yonetici'])).all()
    members = Member.query.filter_by(is_active=True).order_by(Member.last_name).all()

    if request.method == 'POST':
        mode      = request.form.get('mode', 'manual')
        pt_id     = int(request.form['pt_id'])
        member_id = int(request.form['member_id'])

        # ── Haftalık Program Modu ──────────────────────────────────
        if mode == 'weekly':
            start_str = request.form.get('start_date', '').strip()
            total_str = request.form.get('total_sessions', '').strip()

            if not start_str:
                flash('Başlangıç tarihi zorunludur.', 'danger')
                return redirect(url_for('session_add'))
            if not total_str or not total_str.isdigit() or int(total_str) < 1:
                flash('Geçerli bir ders sayısı giriniz.', 'danger')
                return redirect(url_for('session_add'))

            start_date = datetime.strptime(start_str, '%Y-%m-%d').date()
            total      = int(total_str)

            day_schedules = []
            for i in range(7):
                if request.form.get(f'day_{i}'):
                    t_str = request.form.get(f'day_time_{i}', '').strip()
                    dur   = int(request.form.get(f'day_dur_{i}', 60))
                    if t_str:
                        day_schedules.append({
                            'day_of_week':  i,
                            'session_time': parse_time(t_str),
                            'duration_min': dur
                        })

            if not day_schedules:
                flash('En az bir gün ve saat seçmelisiniz.', 'danger')
                return redirect(url_for('session_add'))

            # Üyenin programını kaydet (upsert)
            MemberSchedule.query.filter_by(member_id=member_id).delete()
            for sd in day_schedules:
                db.session.add(MemberSchedule(
                    member_id=member_id, pt_id=pt_id,
                    day_of_week=sd['day_of_week'],
                    session_time=sd['session_time'],
                    duration_min=sd['duration_min']
                ))

            # start_date'ten itibaren planlı normal seansları sil, yeniden üret
            deleted = Session.query.filter(
                Session.member_id    == member_id,
                Session.pt_id        == pt_id,
                Session.status       == 'scheduled',
                Session.session_type != 'kardiyo',
                Session.date         >= start_date
            ).delete()

            # Geçmişteki tamamlanmış/yakılmış seanslar kredi kullanmış sayılır
            past_used = Session.query.filter(
                Session.member_id    == member_id,
                Session.pt_id        == pt_id,
                Session.status       != 'cancelled',
                Session.session_type != 'kardiyo',
                Session.date         < start_date
            ).count()

            to_generate = max(0, total - past_used)

            if to_generate == 0:
                db.session.commit()
                flash('Geçmişteki tüm dersler tamamlanmış, eklenecek ders kalmadı.', 'info')
                return redirect(url_for('calendar'))

            created, skipped = generate_from_schedule(
                member_id, pt_id, start_date, to_generate, day_schedules)
            db.session.commit()

            if skipped:
                db.session.rollback()
                conflict_detail = "; ".join(skipped[:5])
                suffix = f" (+{len(skipped)-5} daha)" if len(skipped) > 5 else ""
                flash(f"Çakışma nedeniyle hiçbir seans eklenmedi. "
                      f"{len(skipped)} çakışan tarih: {conflict_detail}{suffix}.", 'danger')
                return redirect(url_for('session_add'))

            db.session.commit()
            msg_parts = []
            if deleted:
                msg_parts.append(f"{deleted} eski seans kaldırıldı")
            msg_parts.append(f"{created} seans takvime eklendi")
            flash(", ".join(msg_parts) + ".", 'success')
            return redirect(url_for('calendar'))

        # ── Manuel (tek tek satır) Modu ───────────────────────────
        row_count = int(request.form.get('row_count', 1))

        errors        = []
        sessions_ok   = []

        for i in range(row_count):
            date_str  = request.form.get(f'date_{i}', '').strip()
            start_str = request.form.get(f'start_{i}', '').strip()
            end_str   = request.form.get(f'end_{i}', '').strip()
            kardiyo   = request.form.get(f'kardiyo_{i}') == 'on'
            notes     = request.form.get(f'notes_{i}', '').strip()

            if not date_str or not start_str or not end_str:
                errors.append(f"Satır {i+1}: Tarih ve saat zorunludur.")
                continue
            try:
                s_date  = datetime.strptime(date_str, '%Y-%m-%d').date()
                s_start = parse_time(start_str)
                s_end   = parse_time(end_str)
            except ValueError:
                errors.append(f"Satır {i+1}: Geçersiz tarih/saat.")
                continue

            if s_end <= s_start:
                errors.append(f"Satır {i+1} ({date_str}): Bitiş saati başlangıçtan sonra olmalıdır.")
                continue

            s_type = 'kardiyo' if kardiyo else 'normal'

            # Batch içi çakışma: aynı tipte seanslar arasında kontrol et
            batch_conflict = False
            if s_type == 'normal':
                for prev in sessions_ok:
                    if (prev['kardiyo'] is False and prev['date'] == s_date
                            and s_start < prev['end'] and s_end > prev['start']):
                        errors.append(f"Satır {i+1}: Bu listedeki başka bir normal seans ile çakışıyor.")
                        batch_conflict = True
                        break

            if not batch_conflict:
                conflict = check_slot_conflict(pt_id, s_date, s_start, s_end, session_type=s_type)
                if conflict:
                    errors.append(
                        f"Satır {i+1} ({s_date.strftime('%d.%m.%Y')} {s_start.strftime('%H:%M')}): "
                        f"{conflict.member.full_name} ile çakışıyor "
                        f"({conflict.start_time.strftime('%H:%M')}-{conflict.end_time.strftime('%H:%M')})."
                    )
                    continue

                sessions_ok.append({
                    'date': s_date, 'start': s_start, 'end': s_end,
                    'kardiyo': kardiyo, 'notes': notes
                })

        if errors:
            for err in errors:
                flash(err, 'danger')
        elif not sessions_ok:
            flash('Eklenecek seans bulunamadı.', 'warning')
        else:
            for sd in sessions_ok:
                sess = Session(
                    member_id    = member_id,
                    pt_id        = pt_id,
                    date         = sd['date'],
                    start_time   = sd['start'],
                    end_time     = sd['end'],
                    session_type = 'kardiyo' if sd['kardiyo'] else 'normal',
                    notes        = sd['notes'],
                    created_by_id= current_user.id
                )
                db.session.add(sess)
            db.session.commit()
            flash(f"{len(sessions_ok)} seans başarıyla eklendi.", 'success')
            return redirect(url_for('calendar'))

    prefill_date   = request.args.get('date', date.today().strftime('%Y-%m-%d'))
    prefill_pt     = int(request.args.get('pt_id', current_user.id))
    prefill_member = int(request.args.get('member_id', 0))
    return render_template('session_form.html', action='add', session=None,
                           pt_list=pt_list, members=members,
                           prefill_date=prefill_date, prefill_pt=prefill_pt,
                           prefill_member=prefill_member, days_tr=DAYS_TR)


@app.route('/seans/<int:sid>/duzenle', methods=['GET', 'POST'])
@login_required
@manager_required
def session_edit(sid):
    sess = db.session.get(Session, sid) or abort(404)
    if not current_user.is_manager and sess.pt_id != current_user.id:
        abort(403)

    pt_list = User.query.filter_by(is_active=True).filter(User.role.in_(['pt', 'yonetici'])).all()
    members = Member.query.filter_by(is_active=True).order_by(Member.last_name).all()

    if request.method == 'POST':
        pt_id     = int(request.form['pt_id'])
        member_id = int(request.form['member_id'])
        s_date    = datetime.strptime(request.form['date'], '%Y-%m-%d').date()
        s_start   = parse_time(request.form['start_time'])
        s_end     = parse_time(request.form['end_time'])
        status    = request.form.get('status', sess.status)
        notes     = request.form.get('notes', '').strip()

        kardiyo  = request.form.get('kardiyo') == 'on'
        s_type   = 'kardiyo' if kardiyo else 'normal'
        if s_end <= s_start:
            flash('Bitiş saati başlangıç saatinden sonra olmalıdır.', 'danger')
        else:
            conflict = check_slot_conflict(pt_id, s_date, s_start, s_end,
                                           exclude_id=sid, session_type=s_type)
            if conflict:
                flash(f"Çakışma: {conflict.member.full_name} ile dolu seans mevcut.", 'danger')
            else:
                sess.pt_id        = pt_id
                sess.member_id    = member_id
                sess.date         = s_date
                sess.start_time   = s_start
                sess.end_time     = s_end
                sess.status       = status
                sess.session_type = 'kardiyo' if kardiyo else 'normal'
                sess.notes        = notes
                db.session.commit()
                flash('Seans güncellendi.', 'success')
                return redirect(url_for('calendar'))

    return render_template('session_form.html', action='edit', session=sess,
                           pt_list=pt_list, members=members,
                           prefill_date=sess.date.strftime('%Y-%m-%d'),
                           prefill_pt=sess.pt_id)


@app.route('/seans/<int:sid>/sil', methods=['POST'])
@login_required
@manager_required
def session_delete(sid):
    sess = db.session.get(Session, sid) or abort(404)
    if not current_user.is_manager and sess.pt_id != current_user.id:
        abort(403)
    db.session.delete(sess)
    db.session.commit()
    flash('Seans silindi.', 'success')
    return redirect(url_for('calendar'))


@app.route('/seans/<int:sid>/durum', methods=['POST'])
@login_required
@manager_required
def session_status(sid):
    sess = db.session.get(Session, sid) or abort(404)
    if not current_user.is_manager and sess.pt_id != current_user.id:
        abort(403)
    new_status = request.form.get('status')
    if new_status in ('scheduled', 'completed', 'cancelled'):
        sess.status = new_status
        db.session.commit()
    return redirect(request.referrer or url_for('calendar'))


# ─── Members ──────────────────────────────────────────────────────────────────
@app.route('/uyeler')
@login_required
@manager_required
def members():
    show_inactive = request.args.get('inactive') == '1'
    q = Member.query
    if not show_inactive:
        q = q.filter_by(is_active=True)
    members_list = q.order_by(Member.last_name, Member.first_name).all()
    return render_template('members.html', members=members_list,
                           show_inactive=show_inactive, today=date.today())


@app.route('/uye/ekle', methods=['GET', 'POST'])
@login_required
@manager_required
def member_add():
    if request.method == 'POST':
        ms = request.form.get('membership_start', '').strip()
        agreed = request.form.get('agreed_sessions', '').strip()
        if not ms:
            flash('Başlangıç tarihi zorunludur.', 'danger')
            return render_template('member_form.html', action='add', member=None)
        if not agreed or not agreed.isdigit() or int(agreed) < 1:
            flash('Anlaşılan ders sayısı zorunludur (en az 1).', 'danger')
            return render_template('member_form.html', action='add', member=None)
        m = Member(
            first_name       = capitalize_name(request.form['first_name']),
            last_name        = capitalize_name(request.form['last_name']),
            phone            = request.form.get('phone', '').strip() or None,
            email            = request.form.get('email', '').strip() or None,
            notes            = request.form.get('notes', '').strip() or None,
            membership_start = datetime.strptime(ms, '%Y-%m-%d').date(),
            agreed_sessions  = int(agreed),
            created_by_id    = current_user.id,
            is_active        = True,
        )
        bd = request.form.get('birth_date', '')
        me = request.form.get('membership_end', '')
        if bd:  m.birth_date     = datetime.strptime(bd, '%Y-%m-%d').date()
        if me:  m.membership_end = datetime.strptime(me, '%Y-%m-%d').date()
        db.session.add(m)
        db.session.commit()
        flash(f'{m.full_name} üye olarak eklendi.', 'success')
        return redirect(url_for('members'))
    return render_template('member_form.html', action='add', member=None)


@app.route('/uye/<int:mid>/duzenle', methods=['GET', 'POST'])
@login_required
@manager_required
def member_edit(mid):
    m = db.session.get(Member, mid) or abort(404)
    if request.method == 'POST':
        ms     = request.form.get('membership_start', '').strip()
        agreed = request.form.get('agreed_sessions', '').strip()
        if not ms:
            flash('Başlangıç tarihi zorunludur.', 'danger')
            return render_template('member_form.html', action='edit', member=m)
        if not agreed or not agreed.isdigit() or int(agreed) < 1:
            flash('Anlaşılan ders sayısı zorunludur (en az 1).', 'danger')
            return render_template('member_form.html', action='edit', member=m)
        m.first_name       = capitalize_name(request.form['first_name'])
        m.last_name        = capitalize_name(request.form['last_name'])
        m.phone            = request.form.get('phone', '').strip() or None
        m.email            = request.form.get('email', '').strip() or None
        m.notes            = request.form.get('notes', '').strip() or None
        m.is_active        = 'is_active' in request.form
        m.membership_start = datetime.strptime(ms, '%Y-%m-%d').date()
        m.agreed_sessions  = int(agreed)
        bd = request.form.get('birth_date', '')
        me = request.form.get('membership_end', '')
        m.birth_date     = datetime.strptime(bd, '%Y-%m-%d').date() if bd else None
        m.membership_end = datetime.strptime(me, '%Y-%m-%d').date() if me else None
        db.session.commit()
        flash(f'{m.full_name} güncellendi.', 'success')
        return redirect(url_for('members'))
    return render_template('member_form.html', action='edit', member=m)


@app.route('/uye/<int:mid>/sil', methods=['POST'])
@login_required
@manager_required
def member_delete(mid):
    m = db.session.get(Member, mid) or abort(404)
    m.is_active = False
    db.session.commit()
    flash(f'{m.full_name} pasif yapıldı.', 'info')
    return redirect(url_for('members'))


@app.route('/uye/<int:mid>/kalici-sil', methods=['POST'])
@login_required
@manager_required
def member_hard_delete(mid):
    m = db.session.get(Member, mid) or abort(404)
    name = m.full_name
    db.session.delete(m)
    db.session.commit()
    flash(f'{name} ve tüm seansları kalıcı olarak silindi.', 'success')
    return redirect(url_for('members'))


# ─── Availability ─────────────────────────────────────────────────────────────
@app.route('/musaitlik', methods=['GET', 'POST'])
@login_required
def availability():
    # Admin can manage any PT's availability via ?pt_id=X
    pt_id = request.args.get('pt_id', current_user.id, type=int)
    if not current_user.is_admin and pt_id != current_user.id:
        abort(403)
    pt = db.session.get(User, pt_id) or abort(404)

    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'add':
            dow   = int(request.form['day_of_week'])
            start = parse_time(request.form['start_time'])
            end   = parse_time(request.form['end_time'])
            if end <= start:
                flash('Bitiş saati başlangıç saatinden sonra olmalıdır.', 'danger')
            else:
                db.session.add(Availability(pt_id=pt_id, day_of_week=dow,
                                            start_time=start, end_time=end))
                db.session.commit()
                flash('Müsaitlik eklendi.', 'success')
        elif action == 'delete':
            avail_id = int(request.form['avail_id'])
            a = db.session.get(Availability, avail_id)
            if a and (current_user.is_admin or a.pt_id == current_user.id):
                db.session.delete(a)
                db.session.commit()
                flash('Müsaitlik silindi.', 'info')
        return redirect(url_for('availability', pt_id=pt_id))

    avails = Availability.query.filter_by(pt_id=pt_id).order_by(
        Availability.day_of_week, Availability.start_time).all()
    grouped = {i: [] for i in range(7)}
    for a in avails:
        grouped[a.day_of_week].append(a)

    pt_list = User.query.filter_by(is_active=True).filter(User.role.in_(['pt', 'yonetici'])).all() if current_user.is_manager else []
    return render_template('availability.html', pt=pt, grouped=grouped,
                           days_tr=DAYS_TR, pt_list=pt_list)


# ─── Admin: User Management ───────────────────────────────────────────────────
@app.route('/admin/kullanicilar')
@login_required
@manager_required
def admin_users():
    users = User.query.order_by(User.role.desc(), User.full_name).all()
    return render_template('admin/users.html', users=users)


@app.route('/admin/kullanici/ekle', methods=['GET', 'POST'])
@login_required
@manager_required
def admin_user_add():
    if request.method == 'POST':
        username = request.form['username'].strip()
        if User.query.filter_by(username=username).first():
            flash('Bu kullanıcı adı zaten kullanılıyor.', 'danger')
        else:
            role = request.form.get('role', 'pt')
            if role == 'admin' and not current_user.is_admin:
                role = 'yonetici'
            first = capitalize_name(request.form.get('first_name', ''))
            last  = capitalize_name(request.form.get('last_name', ''))
            u = User(
                username  = username,
                full_name = f"{first} {last}".strip(),
                role      = role,
                is_active = True,
            )
            u.set_password(request.form['password'])
            db.session.add(u)
            db.session.commit()
            flash(f'{u.full_name} kullanıcısı oluşturuldu.', 'success')
            return redirect(url_for('admin_users'))
    return render_template('admin/user_form.html', action='add', user=None)


@app.route('/admin/kullanici/<int:uid>/duzenle', methods=['GET', 'POST'])
@login_required
@manager_required
def admin_user_edit(uid):
    u = db.session.get(User, uid) or abort(404)
    if not current_user.is_admin and u.role == 'admin':
        flash('Admin hesaplarını düzenlemek için süper admin yetkisi gereklidir.', 'danger')
        return redirect(url_for('admin_users'))
    if request.method == 'POST':
        new_username = request.form['username'].strip()
        existing = User.query.filter_by(username=new_username).first()
        if existing and existing.id != uid:
            flash('Bu kullanıcı adı zaten kullanılıyor.', 'danger')
        else:
            role = request.form.get('role', 'pt')
            if role == 'admin' and not current_user.is_admin:
                role = 'yonetici'
            first = capitalize_name(request.form.get('first_name', ''))
            last  = capitalize_name(request.form.get('last_name', ''))
            u.username  = new_username
            u.full_name = f"{first} {last}".strip()
            u.role      = role
            u.is_active = 'is_active' in request.form
            new_pw = request.form.get('password', '').strip()
            if new_pw:
                u.set_password(new_pw)
            db.session.commit()
            flash(f'{u.full_name} güncellendi.', 'success')
            return redirect(url_for('admin_users'))
    return render_template('admin/user_form.html', action='edit', user=u)


@app.route('/admin/kullanici/<int:uid>/sil', methods=['POST'])
@login_required
@manager_required
def admin_user_delete(uid):
    u = db.session.get(User, uid) or abort(404)
    if u.id == current_user.id:
        flash('Kendi hesabınızı silemezsiniz.', 'danger')
        return redirect(url_for('admin_users'))
    if not current_user.is_admin and u.role == 'admin':
        flash('Admin hesaplarını devre dışı bırakmak için süper admin yetkisi gereklidir.', 'danger')
        return redirect(url_for('admin_users'))
    u.is_active = False
    db.session.commit()
    flash(f'{u.full_name} hesabı devre dışı bırakıldı.', 'info')
    return redirect(url_for('admin_users'))


@app.route('/admin/kullanici/<int:uid>/kalici-sil', methods=['POST'])
@login_required
@manager_required
def admin_user_hard_delete(uid):
    u = db.session.get(User, uid) or abort(404)
    if u.id == current_user.id:
        flash('Kendi hesabınızı silemezsiniz.', 'danger')
        return redirect(url_for('admin_users'))
    if not current_user.is_admin and u.role == 'admin':
        flash('Admin hesaplarını silmek için süper admin yetkisi gereklidir.', 'danger')
        return redirect(url_for('admin_users'))
    session_count = Session.query.filter_by(pt_id=uid).count()
    if session_count and not current_user.is_admin:
        flash(f'{u.full_name} kullanıcısı silinemez — {session_count} seansı mevcut. '
              f'Bunun yerine devre dışı bırakabilirsiniz.', 'danger')
        return redirect(url_for('admin_users'))
    name = u.full_name
    # Bağlı kayıtları temizle
    MemberSchedule.query.filter_by(pt_id=uid).delete()
    SessionPackage.query.filter_by(pt_id=uid).delete()
    Session.query.filter_by(pt_id=uid).delete()
    db.session.delete(u)
    db.session.commit()
    flash(f'{name} kalıcı olarak silindi.', 'success')
    return redirect(url_for('admin_users'))


# ─── Session Packages ────────────────────────────────────────────────────────
@app.route('/paketler')
@login_required
@manager_required
def packages():
    q = SessionPackage.query.filter_by(is_active=True)
    if not current_user.is_manager:
        q = q.filter_by(pt_id=current_user.id)
    pkg_list = q.order_by(SessionPackage.created_at.desc()).all()
    return render_template('packages.html', packages=pkg_list)


@app.route('/paket/olustur', methods=['GET', 'POST'])
@login_required
@manager_required
def package_create():
    pt_list = User.query.filter_by(is_active=True).filter(User.role.in_(['pt', 'yonetici'])).all()
    members = Member.query.filter_by(is_active=True).order_by(Member.last_name).all()

    if request.method == 'POST':
        pt_id      = int(request.form['pt_id'])
        member_id  = int(request.form['member_id'])
        dow        = int(request.form['day_of_week'])
        sess_time  = parse_time(request.form['session_time'])
        dur        = int(request.form.get('duration_min', 60))
        total      = int(request.form['total_sessions'])
        start_str  = request.form['start_date']
        notes      = request.form.get('notes', '').strip()

        start_date = datetime.strptime(start_str, '%Y-%m-%d').date()
        end_time   = add_minutes(sess_time, dur)

        pkg = SessionPackage(
            member_id=member_id, pt_id=pt_id,
            day_of_week=dow, session_time=sess_time,
            duration_min=dur, total_sessions=total,
            start_date=start_date, notes=notes,
            created_by_id=current_user.id
        )
        db.session.add(pkg)
        db.session.flush()  # get pkg.id

        first_date = first_occurrence(start_date, dow)
        skipped = []
        created = 0
        session_date = first_date

        while created < total:
            conflict = check_slot_conflict(pt_id, session_date, sess_time, end_time)
            if conflict:
                skipped.append(
                    f"{session_date.strftime('%d.%m.%Y')} — "
                    f"{conflict.member.full_name} ile çakışıyor"
                )
            else:
                s = Session(
                    member_id=member_id, pt_id=pt_id,
                    date=session_date, start_time=sess_time, end_time=end_time,
                    session_type='normal', package_id=pkg.id,
                    session_number=created + 1,
                    created_by_id=current_user.id
                )
                db.session.add(s)
                created += 1
            session_date += timedelta(days=7)

        db.session.commit()

        if skipped:
            flash(f"{created} seans oluşturuldu. Şu tarihler çakışma nedeniyle atlandı: "
                  + " | ".join(skipped), 'warning')
        else:
            flash(f"{created} seans başarıyla takvime eklendi.", 'success')
        return redirect(url_for('package_detail', pid=pkg.id))

    prefill_pt = int(request.args.get('pt_id', current_user.id))
    return render_template('package_form.html',
                           pt_list=pt_list, members=members,
                           days_tr=DAYS_TR, prefill_pt=prefill_pt,
                           today=date.today())


@app.route('/paket/<int:pid>')
@login_required
@manager_required
def package_detail(pid):
    pkg = db.session.get(SessionPackage, pid) or abort(404)
    if not current_user.is_manager and pkg.pt_id != current_user.id:
        abort(403)
    sessions = pkg.pkg_sessions.order_by(Session.date, Session.start_time).all()
    return render_template('package_detail.html', pkg=pkg, sessions=sessions)


@app.route('/paket/<int:pid>/sil', methods=['POST'])
@login_required
@manager_required
def package_delete(pid):
    pkg = db.session.get(SessionPackage, pid) or abort(404)
    if not current_user.is_manager and pkg.pt_id != current_user.id:
        abort(403)
    pkg.is_active = False
    db.session.commit()
    flash('Paket pasif yapıldı.', 'info')
    return redirect(url_for('packages'))


@app.route('/seans/<int:sid>/iptal', methods=['POST'])
@login_required
@manager_required
def session_cancel(sid):
    """Cancel a session with burn/keep credit choice (package or weekly schedule)."""
    sess = db.session.get(Session, sid) or abort(404)
    if not current_user.is_manager and sess.pt_id != current_user.id:
        abort(403)

    burn = request.form.get('burn') == '1'
    sess.status       = 'cancelled'
    sess.burns_credit = burn

    if not burn:
        # ── Paket seansı ──────────────────────────────────────────
        if sess.package_id:
            pkg      = sess.package
            last     = Session.query.filter(
                Session.package_id == pkg.id,
                Session.status     == 'scheduled'
            ).order_by(Session.date.desc()).first()
            base_date = (last.date if last else sess.date)
            new_date  = base_date + timedelta(days=7)
            end_time  = add_minutes(pkg.session_time, pkg.duration_min)
            max_num   = db.session.query(db.func.max(Session.session_number)).filter(
                Session.package_id == pkg.id
            ).scalar() or 0
            new_sess = Session(
                member_id=pkg.member_id, pt_id=pkg.pt_id,
                date=new_date, start_time=pkg.session_time, end_time=end_time,
                session_type='normal', package_id=pkg.id,
                session_number=max_num + 1,
                created_by_id=current_user.id
            )
            db.session.add(new_sess)
            db.session.commit()
            flash(f'Seans iptal edildi. Hak korundu — {new_date.strftime("%d.%m.%Y")} tarihine eklendi.', 'info')

        # ── Haftalık programa bağlı normal seans ──────────────────
        else:
            scheds = MemberSchedule.query.filter_by(
                member_id=sess.member_id, pt_id=sess.pt_id
            ).order_by(MemberSchedule.day_of_week).all()

            new_sess = None
            if scheds:
                # Son planlanmış seans tarihini bul
                last = Session.query.filter(
                    Session.member_id == sess.member_id,
                    Session.pt_id     == sess.pt_id,
                    Session.status    == 'scheduled',
                    Session.id        != sid
                ).order_by(Session.date.desc()).first()

                base_date = (last.date if last else sess.date) + timedelta(days=1)

                # Sonraki 4 haftada programdaki ilk uygun günü bul
                for offset in range(28):
                    check_date = base_date + timedelta(days=offset)
                    check_dow  = check_date.weekday()
                    for sched in scheds:
                        if sched.day_of_week == check_dow:
                            s_time   = sched.session_time
                            e_time   = add_minutes(s_time, sched.duration_min)
                            conflict = check_slot_conflict(sess.pt_id, check_date, s_time, e_time)
                            if not conflict:
                                new_sess = Session(
                                    member_id=sess.member_id, pt_id=sess.pt_id,
                                    date=check_date, start_time=s_time, end_time=e_time,
                                    session_type='normal',
                                    created_by_id=current_user.id
                                )
                                db.session.add(new_sess)
                                break
                    if new_sess:
                        break

            db.session.commit()
            if new_sess:
                flash(f'Seans iptal edildi. Hak korundu — '
                      f'{new_sess.date.strftime("%d.%m.%Y")} tarihine eklendi.', 'info')
            elif not scheds:
                flash('Seans iptal edildi. Üyenin kayıtlı haftalık programı olmadığı için '
                      'ek ders eklenemedi.', 'warning')
            else:
                flash('Seans iptal edildi. Sonraki 4 haftada uygun slot bulunamadı.', 'warning')
    else:
        db.session.commit()
        if sess.package_id:
            flash(f'Seans iptal edildi. Ders hakkı yakıldı '
                  f'(kalan: {sess.package.remaining_count}).', 'warning')
        else:
            flash('Seans iptal edildi. Ders hakkı yakıldı.', 'warning')

    return redirect(request.referrer or url_for('package_detail', pid=pkg.id))


# ─── Şifre Değiştir ───────────────────────────────────────────────────────────
@app.route('/sifre-degistir', methods=['GET', 'POST'])
@login_required
def change_password():
    if request.method == 'POST':
        old_pw  = request.form.get('old_password', '')
        new_pw  = request.form.get('new_password', '')
        new_pw2 = request.form.get('new_password2', '')
        if not current_user.check_password(old_pw):
            flash('Mevcut şifre hatalı.', 'danger')
        elif len(new_pw) < 8:
            flash('Yeni şifre en az 8 karakter olmalıdır.', 'danger')
        elif new_pw != new_pw2:
            flash('Yeni şifreler eşleşmiyor.', 'danger')
        else:
            current_user.set_password(new_pw)
            db.session.commit()
            flash('Şifreniz başarıyla değiştirildi.', 'success')
            return redirect(url_for('dashboard'))
    return render_template('change_password.html')


# ─── Init DB & Default Admin ──────────────────────────────────────────────────
def init_db():
    db.create_all()

    # SQLite için kolon migration'ları (PostgreSQL'de create_all zaten tam şema yapar)
    from sqlalchemy import text, inspect
    is_sqlite = 'sqlite' in str(db.engine.url)
    if is_sqlite:
        insp = inspect(db.engine)
        sess_cols = [c['name'] for c in insp.get_columns('sessions')]
        with db.engine.connect() as conn:
            if 'session_type' not in sess_cols:
                conn.execute(text("ALTER TABLE sessions ADD COLUMN session_type VARCHAR(20) DEFAULT 'normal'"))
            if 'package_id' not in sess_cols:
                conn.execute(text("ALTER TABLE sessions ADD COLUMN package_id INTEGER REFERENCES session_packages(id)"))
            if 'session_number' not in sess_cols:
                conn.execute(text("ALTER TABLE sessions ADD COLUMN session_number INTEGER"))
            if 'burns_credit' not in sess_cols:
                conn.execute(text("ALTER TABLE sessions ADD COLUMN burns_credit BOOLEAN DEFAULT 0"))
            conn.execute(text("UPDATE sessions SET session_type = 'normal' WHERE session_type IS NULL"))
            mem_cols = [c['name'] for c in insp.get_columns('members')]
            if 'agreed_sessions' not in mem_cols:
                conn.execute(text("ALTER TABLE members ADD COLUMN agreed_sessions INTEGER DEFAULT 0"))
            conn.commit()

    # İlk admin kullanıcısı
    if not User.query.filter_by(username='admin').first():
        default_pw = secrets.token_urlsafe(12)
        admin = User(username='admin', full_name='Yonetici', role='admin', is_active=True)
        admin.set_password(default_pw)
        db.session.add(admin)
        db.session.commit()
        print("=" * 60)
        print("  ILK KURULUM - VARSAYILAN YONETICI BILGILERI")
        print("=" * 60)
        print(f"  Kullanici adi : admin")
        print(f"  Sifre         : {default_pw}")
        print("  Giris yaptiktan sonra sifrenizi degistirin!")
        print("=" * 60)
        # Lokal kurulumda dosyaya da yaz
        try:
            cred_file = os.path.join(BASE_DIR, 'ILK_KURULUM_SIFRE.txt')
            with open(cred_file, 'w') as f:
                f.write(f"Kullanici adi : admin\nSifre         : {default_pw}\n")
        except OSError:
            pass


# Railway / gunicorn bu bloğu çalıştırmaz — init_db() ayrıca çağrılmalı
with app.app_context():
    init_db()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    print(f"\n  Uygulama calisiyor: http://localhost:{port}")
    print("  Durdurmak icin Ctrl+C\n")
    app.run(host='0.0.0.0', port=port, debug=True)

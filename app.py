import os
import io
from datetime import datetime, date, timedelta
from functools import wraps
from urllib.parse import urlparse

from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, send_file, Response
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash
from sqlalchemy import func, or_, and_, extract
from sqlalchemy.orm import joinedload
import pandas as pd
from docx import Document
from docx.shared import Pt, Inches
from docx.enum.text import WD_ALIGN_PARAGRAPH
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.units import inch

from models import db, User, Tingkatan, Kelas, Murid, CategoryAlasan, KehadiranLewat, Denda, ActivityLog, SuratAmaran

app = Flask(__name__)
app.secret_key = os.environ.get("SESSION_SECRET") or os.environ.get("FLASK_SECRET_KEY") or "sistem-kehadiran-lewat-secret-key-2024"
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get("DATABASE_URL")
if app.config["SQLALCHEMY_DATABASE_URI"] and app.config["SQLALCHEMY_DATABASE_URI"].startswith("postgres://"):
    app.config["SQLALCHEMY_DATABASE_URI"] = app.config["SQLALCHEMY_DATABASE_URI"].replace("postgres://", "postgresql://", 1)

app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
    "pool_recycle": 300,
    "pool_pre_ping": True,
}
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)

db.init_app(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'index'
login_manager.login_message = 'Sila log masuk untuk mengakses halaman ini.'
login_manager.login_message_category = 'warning'

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'admin':
            flash('Anda tidak mempunyai akses ke halaman ini.', 'danger')
            return redirect(url_for('dashboard_overview'))
        return f(*args, **kwargs)
    return decorated_function

def is_safe_url(target):
    """Validate that the target URL is safe for redirect (same host or relative)."""
    if not target:
        return False
    ref_url = urlparse(request.host_url)
    test_url = urlparse(target)
    return test_url.scheme in ('', 'http', 'https') and ref_url.netloc == test_url.netloc

def get_safe_referrer(fallback_endpoint):
    """Get the referrer URL if safe, otherwise return the fallback endpoint URL."""
    referrer = request.referrer
    if referrer and is_safe_url(referrer):
        return referrer
    return url_for(fallback_endpoint)

def log_activity(action, description=None):
    if current_user.is_authenticated:
        log = ActivityLog(
            user_id=current_user.id,
            action=action,
            description=description
        )
        db.session.add(log)
        db.session.commit()

def get_category_by_reason(reason):
    if not reason:
        return None

    reason_lower = reason.lower()

    cuaca_keywords = ['hujan', 'panas', 'ribut', 'banjir', 'kilat', 'petir', 'sejuk', 'lebat', 'cuaca']
    keluarga_keywords = ['sakit', 'hospital', 'kecemasan', 'emergency', 'ibu', 'bapa', 'adik', 'kakak', 
                         'nenek', 'datuk', 'hantar', 'penghantar', 'keluarga', 'rumah']
    transport_keywords = ['jalan', 'sesak', 'jam', 'traffic', 'kereta', 'motor', 'motosikal', 'bas', 
                          'rosak', 'pancit', 'tayar', 'minyak', 'kemalangan', 'accident', 'kenderaan']

    category = CategoryAlasan.query.filter_by(nama='Lain-lain').first()

    if any(k in reason_lower for k in cuaca_keywords):
        category = CategoryAlasan.query.filter_by(nama='Iklim/Cuaca').first()
    elif any(k in reason_lower for k in keluarga_keywords):
        category = CategoryAlasan.query.filter_by(nama='Masalah Keluarga').first()
    elif any(k in reason_lower for k in transport_keywords):
        category = CategoryAlasan.query.filter_by(nama='Masalah Transport').first()

    return category

def get_weekly_stats():
    today = date.today()
    start_of_week = today - timedelta(days=today.weekday())

    total = KehadiranLewat.query.filter(
        KehadiranLewat.tarikh >= start_of_week,
        KehadiranLewat.tarikh <= today
    ).count()

    lelaki = db.session.query(KehadiranLewat).join(Murid).filter(
        KehadiranLewat.tarikh >= start_of_week,
        KehadiranLewat.tarikh <= today,
        Murid.jantina == 'Lelaki'
    ).count()

    perempuan = db.session.query(KehadiranLewat).join(Murid).filter(
        KehadiranLewat.tarikh >= start_of_week,
        KehadiranLewat.tarikh <= today,
        Murid.jantina == 'Perempuan'
    ).count()

    return {'total': total, 'lelaki': lelaki, 'perempuan': perempuan}

def get_murid_with_warnings(month=None, year=None):
    if month is None:
        month = date.today().month
    if year is None:
        year = date.today().year

    subquery = db.session.query(
        KehadiranLewat.murid_id,
        func.count(KehadiranLewat.id).label('count')
    ).filter(
        extract('month', KehadiranLewat.tarikh) == month,
        extract('year', KehadiranLewat.tarikh) == year
    ).group_by(KehadiranLewat.murid_id).having(func.count(KehadiranLewat.id) >= 3).subquery()

    murid_list = db.session.query(Murid, subquery.c.count).join(
        subquery, Murid.id == subquery.c.murid_id
    ).options(joinedload(Murid.kelas)).all()

    result = []
    for murid, count in murid_list:
        kehadiran = KehadiranLewat.query.filter(
            KehadiranLewat.murid_id == murid.id,
            extract('month', KehadiranLewat.tarikh) == month,
            extract('year', KehadiranLewat.tarikh) == year
        ).order_by(KehadiranLewat.tarikh).all()

        result.append({
            'murid': murid,
            'count': count,
            'kehadiran': kehadiran
        })

    return result

def init_database():
    db.create_all()

    if User.query.count() == 0:
        admin = User(
            username='admin',
            role='admin',
            nama_guru='Pengetua'
        )
        admin.set_password('skuses7620')
        db.session.add(admin)

        guru = User(
            username='guru',
            role='guru',
            nama_guru='Guru Bertugas'
        )
        guru.set_password('smkserikundang7620')
        db.session.add(guru)

        db.session.commit()

    if Tingkatan.query.count() == 0:
        for i in range(1, 6):
            tingkatan = Tingkatan(nama=f'Tingkatan {i}')
            db.session.add(tingkatan)
        db.session.commit()

    if CategoryAlasan.query.count() == 0:
        categories = [
            CategoryAlasan(nama='Iklim/Cuaca', keywords='hujan,panas,ribut,banjir,kilat,petir,sejuk'),
            CategoryAlasan(nama='Masalah Keluarga', keywords='sakit,hospital,ibu,bapa,keluarga,emergency'),
            CategoryAlasan(nama='Masalah Transport', keywords='jalan,sesak,kereta,motor,pancit,rosak,traffic'),
            CategoryAlasan(nama='Lain-lain', keywords='')
        ]
        for cat in categories:
            db.session.add(cat)
        db.session.commit()

with app.app_context():
    init_database()

@app.route('/')
def index():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard_overview'))
    stats = get_weekly_stats()
    return render_template('index.html', stats=stats)

@app.route('/login', methods=['POST'])
def login():
    username = request.form.get('username', '').strip()
    password = request.form.get('password', '')

    user = User.query.filter_by(username=username).first()

    if user and user.check_password(password):
        login_user(user, remember=True)
        log_activity('login', f'Pengguna {username} log masuk')
        flash(f'Selamat datang, {user.nama_guru or user.username}!', 'success')
        return redirect(url_for('dashboard_overview'))

    flash('Nama pengguna atau kata laluan tidak sah.', 'danger')
    return redirect(url_for('index'))

@app.route('/logout')
@login_required
def logout():
    log_activity('logout', f'Pengguna {current_user.username} log keluar')
    logout_user()
    flash('Anda telah berjaya log keluar.', 'info')
    return redirect(url_for('index'))

@app.route('/dashboard')
@login_required
def dashboard_overview():
    stats = get_weekly_stats()

    today = date.today()
    month = today.month
    year = today.year

    monthly_stats = db.session.query(
        extract('day', KehadiranLewat.tarikh).label('day'),
        func.count(KehadiranLewat.id).label('count')
    ).filter(
        extract('month', KehadiranLewat.tarikh) == month,
        extract('year', KehadiranLewat.tarikh) == year
    ).group_by(extract('day', KehadiranLewat.tarikh)).all()

    category_stats = db.session.query(
        CategoryAlasan.nama,
        func.count(KehadiranLewat.id).label('count')
    ).outerjoin(KehadiranLewat, CategoryAlasan.id == KehadiranLewat.category_id).filter(
        or_(
            and_(
                extract('month', KehadiranLewat.tarikh) == month,
                extract('year', KehadiranLewat.tarikh) == year
            ),
            KehadiranLewat.id == None
        )
    ).group_by(CategoryAlasan.nama).all()

    # Filter out categories with 0 count to make chart cleaner if desired, 
    # or keep them if you want to show all categories. 
    # Let's keep only those with count > 0 for the pie chart.
    category_stats = [stat for stat in category_stats if stat[1] > 0]

    top_kelas = db.session.query(
        Kelas.nama_kelas,
        func.count(KehadiranLewat.id).label('count')
    ).join(Murid, Kelas.id == Murid.kelas_id).join(
        KehadiranLewat, Murid.id == KehadiranLewat.murid_id
    ).filter(
        extract('month', KehadiranLewat.tarikh) == month,
        extract('year', KehadiranLewat.tarikh) == year
    ).group_by(Kelas.nama_kelas).order_by(func.count(KehadiranLewat.id).desc()).limit(5).all()

    warnings_count = len(get_murid_with_warnings())

    recent_checkins = KehadiranLewat.query.options(
        joinedload(KehadiranLewat.murid)
    ).order_by(KehadiranLewat.created_at.desc()).limit(10).all()

    # Percentage Change Stats
    last_month_date = today.replace(day=1) - timedelta(days=1)
    prev_month = last_month_date.month
    prev_year = last_month_date.year

    current_count = KehadiranLewat.query.filter(
        extract('month', KehadiranLewat.tarikh) == month,
        extract('year', KehadiranLewat.tarikh) == year
    ).count()

    prev_count = KehadiranLewat.query.filter(
        extract('month', KehadiranLewat.tarikh) == prev_month,
        extract('year', KehadiranLewat.tarikh) == prev_year
    ).count()

    # Formula: (Bulan Kedua - Bulan Sebelumnya) / Bulan Kedua * 100%
    if current_count > 0:
        percent_change = ((current_count - prev_count) / current_count) * 100
    else:
        percent_change = 0

    tingkatan_id = request.args.get('tingkatan_id', type=int)
    
    # Class stats with filtering
    class_query = db.session.query(
        Kelas.nama_kelas,
        func.count(KehadiranLewat.id).label('count')
    ).join(Murid, Kelas.id == Murid.kelas_id).join(
        KehadiranLewat, Murid.id == KehadiranLewat.murid_id
    ).filter(
        extract('month', KehadiranLewat.tarikh) == month,
        extract('year', KehadiranLewat.tarikh) == year
    )

    if tingkatan_id:
        class_query = class_query.filter(Kelas.tingkatan_id == tingkatan_id)
    
    class_stats = class_query.group_by(Kelas.nama_kelas).order_by(func.count(KehadiranLewat.id).desc()).all()
    
    tingkatan_list = Tingkatan.query.all()

    return render_template('dashboard_overview.html',
                         stats=stats,
                         monthly_stats=monthly_stats,
                         category_stats=category_stats,
                         top_kelas=top_kelas,
                         warnings_count=warnings_count,
                         recent_checkins=recent_checkins,
                         percent_change=percent_change,
                         class_stats=class_stats,
                         tingkatan_list=tingkatan_list,
                         selected_tingkatan=tingkatan_id,
                         current_month=today.strftime('%B %Y'))

@app.route('/dashboard/amaran')
@login_required
def dashboard_amaran():
    month = request.args.get('month', date.today().month, type=int)
    year = request.args.get('year', date.today().year, type=int)

    warnings = get_murid_with_warnings(month, year)

    return render_template('dashboard_amaran.html',
                         warnings=warnings,
                         month=month,
                         year=year)

@app.route('/dashboard/checkin', methods=['GET', 'POST'])
@login_required
def dashboard_checkin():
    if request.method == 'POST':
        murid_id = request.form.get('murid_id')
        nama_penuh = request.form.get('nama_penuh', '').strip()
        ic = request.form.get('ic', '').strip()
        jantina = request.form.get('jantina', '').strip()
        kelas_id = request.form.get('kelas_id')
        alasan = request.form.get('alasan', '').strip()
        nota = request.form.get('nota', '').strip()
        minit_lewat = request.form.get('minit_lewat', 0, type=int)
        masa_semasa_str = request.form.get('masa_semasa', '')

        now = datetime.now()
        
        # Use client-provided time if available, otherwise use server time
        if masa_semasa_str:
            try:
                masa_parts = masa_semasa_str.split(':')
                if len(masa_parts) == 3:
                    jam = int(masa_parts[0])
                    minit = int(masa_parts[1])
                    saat = int(masa_parts[2])
                    now = now.replace(hour=jam, minute=minit, second=saat)
            except (ValueError, IndexError):
                pass  # Use default server time if parsing fails

        if murid_id:
            murid = Murid.query.get(murid_id)
        else:
            existing = Murid.query.filter(
                func.lower(Murid.ic) == ic.lower()
            ).first()

            if existing:
                murid = existing
            else:
                murid = Murid(
                    nama_penuh=nama_penuh,
                    ic=ic,
                    jantina=jantina,
                    kelas_id=kelas_id
                )
                db.session.add(murid)
                db.session.flush()

        category_id = request.form.get('category_id')
        category = None
        if category_id:
            category = CategoryAlasan.query.get(category_id)
        
        if not category:
            category = get_category_by_reason(alasan)

        time_mode = request.form.get('time_mode', 'current')
        manual_time_str = request.form.get('manual_time')

        if time_mode == 'manual' and manual_time_str:
            try:
                masa_obj = datetime.strptime(manual_time_str, '%H:%M').time()
            except ValueError:
                masa_obj = now.time()
        else:
            masa_obj = now.time()

        kehadiran = KehadiranLewat(
            murid_id=murid.id,
            tarikh=now.date(),
            masa_sampai=masa_obj,
            minit_lewat=minit_lewat,
            alasan=alasan,
            category_id=category.id if category else None,
            nota=nota,
            checked_by=current_user.id
        )
        db.session.add(kehadiran)
        db.session.commit()

        log_activity('checkin', f'Check-in murid: {murid.nama_penuh}')

        count_this_month = KehadiranLewat.query.filter(
            KehadiranLewat.murid_id == murid.id,
            extract('month', KehadiranLewat.tarikh) == now.month,
            extract('year', KehadiranLewat.tarikh) == now.year
        ).count()

        if count_this_month == 3:
            flash(f'(Amaran Pertama, tindakan diperlukan)', 'amaran1')
        elif count_this_month == 6:
            flash(f'(Amaran Kedua, tindakan diperlukan)', 'amaran2')
        elif count_this_month == 9:
            flash(f'Murid telah mendapat amaran ketiga, guru diminta mengambil tindakan', 'amaran3')
        else:
            flash(f'Check-in berjaya untuk {murid.nama_penuh}. (Lewat kali ke-{count_this_month} bulan ini)', 'success')

        return redirect(url_for('dashboard_checkin'))

    tingkatan_list = Tingkatan.query.all()
    kelas_list = Kelas.query.all()
    categories = CategoryAlasan.query.all()

    return render_template('dashboard_checkin.html',
                         tingkatan_list=tingkatan_list,
                         kelas_list=kelas_list,
                         categories=categories)

@app.route('/dashboard/history')
@login_required
def dashboard_history():
    filter_type = request.args.get('filter', 'weekly')
    filter_date = request.args.get('date')
    filter_month = request.args.get('month', type=int)
    filter_year = request.args.get('year', type=int)
    filter_kelas = request.args.get('kelas')
    filter_jantina = request.args.get('jantina')
    filter_nama = request.args.get('nama', '').strip()

    today = date.today()
    query = KehadiranLewat.query.options(
        joinedload(KehadiranLewat.murid).joinedload(Murid.kelas),
        joinedload(KehadiranLewat.category)
    )

    if filter_type == 'weekly':
        start_of_week = today - timedelta(days=today.weekday())
        query = query.filter(KehadiranLewat.tarikh >= start_of_week)
        date_range = f"{start_of_week.strftime('%d/%m/%Y')} - {today.strftime('%d/%m/%Y')}"
    elif filter_type == 'monthly':
        if filter_month and filter_year:
            query = query.filter(
                extract('month', KehadiranLewat.tarikh) == filter_month,
                extract('year', KehadiranLewat.tarikh) == filter_year
            )
            date_range = f"{filter_month}/{filter_year}"
        else:
            query = query.filter(
                extract('month', KehadiranLewat.tarikh) == today.month,
                extract('year', KehadiranLewat.tarikh) == today.year
            )
            date_range = today.strftime('%B %Y')
    elif filter_type == 'date' and filter_date:
        try:
            specific_date = datetime.strptime(filter_date, '%Y-%m-%d').date()
            query = query.filter(KehadiranLewat.tarikh == specific_date)
            date_range = specific_date.strftime('%d/%m/%Y')
        except:
            date_range = "Tarikh tidak sah"
    else:
        date_range = "Semua rekod"

    if filter_kelas:
        query = query.join(Murid).join(Kelas).filter(Kelas.nama_kelas == filter_kelas)

    if filter_jantina:
        if not filter_kelas:
            query = query.join(Murid)
        query = query.filter(Murid.jantina == filter_jantina)

    if filter_nama:
        if not filter_kelas and not filter_jantina:
            query = query.join(Murid)
        query = query.filter(func.lower(Murid.nama_penuh).contains(filter_nama.lower()))

    records = query.order_by(KehadiranLewat.tarikh.desc(), KehadiranLewat.masa_sampai.desc()).all()

    total = len(records)
    lelaki = sum(1 for r in records if r.murid.jantina == 'Lelaki')
    perempuan = sum(1 for r in records if r.murid.jantina == 'Perempuan')

    kelas_list = Kelas.query.all()

    return render_template('dashboard_history.html',
                         records=records,
                         filter_type=filter_type,
                         date_range=date_range,
                         total=total,
                         lelaki=lelaki,
                         perempuan=perempuan,
                         kelas_list=kelas_list,
                         filter_kelas=filter_kelas,
                         filter_jantina=filter_jantina,
                         filter_nama=filter_nama)

@app.route('/dashboard/murid')
@login_required
def dashboard_murid():
    tingkatan_list = Tingkatan.query.options(
        joinedload(Tingkatan.kelas)
    ).all()
    
    is_admin = current_user.role == 'admin'
    return render_template('dashboard_murid.html', tingkatan_list=tingkatan_list, is_admin=is_admin)

@app.route('/dashboard/murid/tingkatan/<int:tingkatan_id>')
@login_required
def view_tingkatan(tingkatan_id):
    if current_user.role not in ['admin', 'guru']:
        flash('Anda tidak mempunyai akses ke halaman ini.', 'danger')
        return redirect(url_for('dashboard_overview'))
    
    tingkatan = Tingkatan.query.get_or_404(tingkatan_id)
    kelas_list = Kelas.query.filter_by(tingkatan_id=tingkatan_id).all()
    is_admin = current_user.role == 'admin'

    return render_template('dashboard_tingkatan.html',
                         tingkatan=tingkatan,
                         kelas_list=kelas_list,
                         is_admin=is_admin)

@app.route('/dashboard/murid/kelas/<int:kelas_id>')
@login_required
def view_kelas(kelas_id):
    if current_user.role not in ['admin', 'guru']:
        flash('Anda tidak mempunyai akses ke halaman ini.', 'danger')
        return redirect(url_for('dashboard_overview'))
    
    kelas = Kelas.query.get_or_404(kelas_id)
    murid_list = Murid.query.filter_by(kelas_id=kelas_id, is_deleted=False).all()
    all_kelas = Kelas.query.filter(Kelas.id != kelas_id).all()
    is_admin = current_user.role == 'admin'

    return render_template('dashboard_kelas.html',
                         kelas=kelas,
                         murid_list=murid_list,
                         all_kelas=all_kelas,
                         is_admin=is_admin)

@app.route('/dashboard/murid/kelas/add', methods=['POST'])
@login_required
@admin_required
def add_kelas():
    nama_kelas = request.form.get('nama_kelas', '').strip()
    nama_guru_kelas = request.form.get('nama_guru_kelas', '').strip()
    tingkatan_id = request.form.get('tingkatan_id', type=int)

    if not nama_kelas or not tingkatan_id:
        flash('Sila isi semua maklumat yang diperlukan.', 'danger')
        next_url = request.referrer if is_safe_url(request.referrer) else None
        return redirect(next_url or url_for('dashboard_murid'))

    kelas = Kelas(
        nama_kelas=nama_kelas,
        nama_guru_kelas=nama_guru_kelas,
        tingkatan_id=tingkatan_id
    )
    db.session.add(kelas)
    db.session.commit()

    log_activity('add_kelas', f'Tambah kelas: {nama_kelas}')
    flash(f'Kelas {nama_kelas} berjaya ditambah.', 'success')
    return redirect(url_for('view_tingkatan', tingkatan_id=tingkatan_id))

@app.route('/dashboard/murid/kelas/<int:kelas_id>/delete')
@login_required
@admin_required
def delete_kelas(kelas_id):
    kelas = Kelas.query.get_or_404(kelas_id)
    tingkatan_id = kelas.tingkatan_id
    nama = kelas.nama_kelas

    # Check if class has students
    has_students = Murid.query.filter_by(kelas_id=kelas_id, is_deleted=False).first()
    if has_students:
        flash(f'Kelas {nama} tidak boleh dipadam kerana masih mempunyai murid. Sila pindahkan atau padam murid terlebih dahulu.', 'danger')
        return redirect(url_for('view_tingkatan', tingkatan_id=tingkatan_id))

    db.session.delete(kelas)
    db.session.commit()

    log_activity('delete_kelas', f'Padam kelas: {nama}')
    flash(f'Kelas {nama} berjaya dipadam.', 'success')
    return redirect(url_for('view_tingkatan', tingkatan_id=tingkatan_id))

@app.route('/dashboard/murid/kelas/<int:kelas_id>/edit', methods=['POST'])
@login_required
@admin_required
def edit_kelas(kelas_id):
    kelas = Kelas.query.get_or_404(kelas_id)
    kelas.nama_kelas = request.form.get('nama_kelas', kelas.nama_kelas).strip()
    kelas.nama_guru_kelas = request.form.get('nama_guru_kelas', kelas.nama_guru_kelas).strip()
    
    db.session.commit()
    
    log_activity('edit_kelas', f'Edit kelas: {kelas.nama_kelas}')
    flash(f'Maklumat kelas {kelas.nama_kelas} berjaya dikemaskini.', 'success')
    return redirect(url_for('view_tingkatan', tingkatan_id=kelas.tingkatan_id))

@app.route('/dashboard/murid/add', methods=['POST'])
@login_required
@admin_required
def add_murid():
    nama_penuh = request.form.get('nama_penuh', '').strip()
    ic = request.form.get('ic', '').strip()
    jantina = request.form.get('jantina', '').strip()
    no_ibu_bapa = request.form.get('no_ibu_bapa', '').strip()
    kelas_id = request.form.get('kelas_id', type=int)

    if not nama_penuh or not ic or not jantina or not kelas_id:
        flash('Sila isi semua maklumat yang diperlukan.', 'danger')
        next_url = request.referrer if is_safe_url(request.referrer) else None
        return redirect(next_url or url_for('dashboard_murid'))

    existing = Murid.query.filter(func.lower(Murid.ic) == ic.lower()).first()
    if existing:
        flash(f'Murid dengan IC {ic} sudah wujud dalam sistem.', 'warning')
        next_url = request.referrer if is_safe_url(request.referrer) else None
        return redirect(next_url or url_for('dashboard_murid'))

    try:
        murid = Murid(
            nama_penuh=nama_penuh,
            ic=ic,
            jantina=jantina,
            no_ibu_bapa=no_ibu_bapa,
            kelas_id=kelas_id
        )
        db.session.add(murid)
        db.session.commit()

        log_activity('add_murid', f'Tambah murid: {nama_penuh}')
        flash(f'Murid {nama_penuh} berjaya ditambah.', 'success')
    except Exception as e:
        db.session.rollback()
        print(f"Error adding student: {e}")
        flash('Ralat sistem berlaku semasa menambah murid. Sila cuba lagi.', 'danger')
        return safe_redirect_back(url_for('dashboard_murid'))

    return redirect(url_for('view_kelas', kelas_id=kelas_id))

@app.route('/dashboard/murid/<int:murid_id>/edit', methods=['POST'])
@login_required
@admin_required
def edit_murid(murid_id):
    murid = Murid.query.get_or_404(murid_id)

    murid.nama_penuh = request.form.get('nama_penuh', murid.nama_penuh).strip()
    murid.ic = request.form.get('ic', murid.ic).strip()
    murid.jantina = request.form.get('jantina', murid.jantina).strip()
    murid.no_ibu_bapa = request.form.get('no_ibu_bapa', '').strip()

    db.session.commit()

    log_activity('edit_murid', f'Edit murid: {murid.nama_penuh}')
    flash(f'Maklumat {murid.nama_penuh} berjaya dikemaskini.', 'success')
    return redirect(url_for('view_kelas', kelas_id=murid.kelas_id))

@app.route('/dashboard/murid/<int:murid_id>/delete')
@login_required
@admin_required
def delete_murid(murid_id):
    murid = Murid.query.get_or_404(murid_id)
    kelas_id = murid.kelas_id
    nama = murid.nama_penuh

    murid.is_deleted = True
    db.session.commit()

    log_activity('delete_murid', f'Padam murid: {nama}')
    flash(f'Murid {nama} berjaya dipadam.', 'success')
    return redirect(url_for('view_kelas', kelas_id=kelas_id))

@app.route('/dashboard/murid/<int:murid_id>/pindah', methods=['POST'])
@login_required
@admin_required
def pindah_murid(murid_id):
    murid = Murid.query.get_or_404(murid_id)
    action = request.form.get('action')

    if action == 'pindah_sekolah':
        nama = murid.nama_penuh
        murid.is_deleted = True
        db.session.commit()
        log_activity('pindah_sekolah', f'Murid pindah sekolah: {nama}')
        flash(f'Murid {nama} telah dipindahkan ke sekolah lain.', 'success')
    elif action == 'pindah_kelas':
        new_kelas_id = request.form.get('new_kelas_id', type=int)
        if new_kelas_id:
            old_kelas = murid.kelas.nama_kelas
            murid.kelas_id = new_kelas_id
            db.session.commit()
            new_kelas = Kelas.query.get(new_kelas_id)
            log_activity('pindah_kelas', f'Murid {murid.nama_penuh} pindah dari {old_kelas} ke {new_kelas.nama_kelas}')
            flash(f'{murid.nama_penuh} berjaya dipindahkan ke {new_kelas.nama_kelas}.', 'success')

    return safe_redirect_back(url_for('dashboard_murid'))

@app.route('/dashboard/murid/bulk-action', methods=['POST'])
@login_required
@admin_required
def bulk_action_murid():
    murid_ids_str = request.form.get('murid_ids', '')
    action = request.form.get('action')
    
    if not murid_ids_str or not action:
        flash('Tiada murid yang dipilih atau tindakan tidak sah.', 'warning')
        return safe_redirect_back(url_for('dashboard_murid'))
        
    murid_ids = [int(mid) for mid in murid_ids_str.split(',') if mid.strip()]
    
    if action == 'pindah_sekolah':
        Murid.query.filter(Murid.id.in_(murid_ids)).update({Murid.is_deleted: True}, synchronize_session=False)
        db.session.commit()
        log_activity('bulk_pindah_sekolah', f'Padam pukal {len(murid_ids)} murid')
        flash(f'{len(murid_ids)} murid berjaya dipadam/pindah sekolah.', 'success')
    elif action == 'pindah_kelas':
        new_kelas_id = request.form.get('new_kelas_id', type=int)
        if new_kelas_id:
            Murid.query.filter(Murid.id.in_(murid_ids)).update({Murid.kelas_id: new_kelas_id}, synchronize_session=False)
            db.session.commit()
            new_kelas = Kelas.query.get(new_kelas_id)
            log_activity('bulk_pindah_kelas', f'Pindah pukal {len(murid_ids)} murid ke {new_kelas.nama_kelas}')
            flash(f'{len(murid_ids)} murid berjaya dipindahkan ke {new_kelas.nama_kelas}.', 'success')
            
    return safe_redirect_back(url_for('dashboard_murid'))

@app.route('/dashboard/profile', methods=['GET', 'POST'])
@login_required
def dashboard_profile():
    if request.method == 'POST':
        action = request.form.get('action')

        if action == 'update_profile':
            current_user.nama_guru = request.form.get('nama_guru', '').strip()
            bertugas_dari = request.form.get('bertugas_dari')
            bertugas_hingga = request.form.get('bertugas_hingga')

            if bertugas_dari:
                current_user.bertugas_dari = datetime.strptime(bertugas_dari, '%Y-%m-%d').date()
            if bertugas_hingga:
                current_user.bertugas_hingga = datetime.strptime(bertugas_hingga, '%Y-%m-%d').date()

            db.session.commit()
            log_activity('update_profile', 'Kemaskini profil')
            flash('Profil berjaya dikemaskini.', 'success')

        elif action == 'change_password':
            current_password = request.form.get('current_password')
            new_password = request.form.get('new_password')
            confirm_password = request.form.get('confirm_password')

            if not current_user.check_password(current_password):
                flash('Kata laluan semasa tidak betul.', 'danger')
            elif new_password != confirm_password:
                flash('Kata laluan baru tidak sepadan.', 'danger')
            elif len(new_password) < 6:
                flash('Kata laluan baru mesti sekurang-kurangnya 6 aksara.', 'danger')
            else:
                current_user.set_password(new_password)
                db.session.commit()
                log_activity('change_password', 'Tukar kata laluan')
                flash('Kata laluan berjaya ditukar.', 'success')

        return redirect(url_for('dashboard_profile'))

    return render_template('dashboard_profile.html')

@app.route('/api/search-murid')
@login_required
def api_search_murid():
    query = request.args.get('q', '').strip()

    if len(query) < 2:
        return jsonify([])

    murid_list = Murid.query.join(Kelas).filter(
        Murid.is_deleted == False,
        or_(
            func.lower(Murid.nama_penuh).contains(query.lower()),
            func.lower(Murid.ic).contains(query.lower())
        )
    ).limit(10).all()

    result = []
    for murid in murid_list:
        result.append({
            'id': murid.id,
            'nama_penuh': murid.nama_penuh,
            'ic': murid.ic,
            'kelas': murid.kelas.nama_kelas,
            'jantina': murid.jantina
        })

    return jsonify(result)

@app.route('/generate-surat/<int:murid_id>')
@login_required
def generate_surat(murid_id):
    level = request.args.get('level', type=int)
    month = request.args.get('month', date.today().month, type=int)
    year = request.args.get('year', date.today().year, type=int)

    murid = Murid.query.get_or_404(murid_id)
    kehadiran = KehadiranLewat.query.filter(
        KehadiranLewat.murid_id == murid_id,
        extract('month', KehadiranLewat.tarikh) == month,
        extract('year', KehadiranLewat.tarikh) == year
    ).order_by(KehadiranLewat.tarikh).all()

    if level is None:
        count = len(kehadiran)
        if count >= 9: level = 3
        elif count >= 6: level = 2
        else: level = 1

    template_map = {
        1: 'attached_assets/Format_Surat_Amaran_Datang_Lewat_-_Pertama_1767922464291.docx',
        2: 'attached_assets/Format_Surat_Amaran_Datang_Lewat_-_Kedua_1767922464278.docx',
        3: 'attached_assets/Format_Surat_Amaran_Datang_Lewat_-_Ketiga_1767922464269.docx'
    }

    template_path = template_map.get(level, template_map[1])
    doc = Document(template_path)

    formatted_date = date.today().strftime('%d/%m/%Y')
    nama_murid = murid.nama_penuh
    tingkatan = murid.kelas.nama_kelas

    def replace_text_preserve_format(paragraph, old_text, new_text):
        if old_text in paragraph.text:
            for run in paragraph.runs:
                if old_text in run.text:
                    run.text = run.text.replace(old_text, new_text)

    # Fill Date
    for p in doc.paragraphs:
        if 'Tarikh :' in p.text and len(p.text.strip()) <= 15:
            replace_text_preserve_format(p, 'Tarikh :', f'Tarikh : {formatted_date}')
        
        # Ruj. Kami
        if 'Ruj. Kami :' in p.text:
            replace_text_preserve_format(p, '700-7/1/8', '700-7/1/2/1')

    # Fill Name and Class only
    for p in doc.paragraphs:
        # Clear specific weird formatting like 3k13k1__________
        if '3k13k1__________' in p.text:
            replace_text_preserve_format(p, '3k13k1__________', '____________________')
        
        # Remove class name from signature lines (keep only line)
        if '3k1' in p.text and '_______' in p.text and ('Pengetua' in p.text or p.alignment == WD_ALIGN_PARAGRAPH.CENTER):
             replace_text_preserve_format(p, tingkatan, '')

        # Fix spacing: bernamaadamdari -> bernama adam dari
        if 'bernama' in p.text and 'dari tingkatan' in p.text:
            replace_text_preserve_format(p, 'bernama' + nama_murid, f'bernama {nama_murid} ')
            replace_text_preserve_format(p, 'dari tingkatan' + tingkatan, f' dari tingkatan {tingkatan} ')
            # Fallback for the placeholder logic
            replace_text_preserve_format(p, '__________________________________________', f' {nama_murid} ')
            replace_text_preserve_format(p, '____________', f' {tingkatan} ')

    # Determine which slice of attendance records to show based on level
    # Level 1: Records 0-2 (1st, 2nd, 3rd)
    # Level 2: Records 3-5 (4th, 5th, 6th)
    # Level 3: Records 6-8 (7th, 8th, 9th)
    start_idx = (level - 1) * 3
    attendance_slice = kehadiran[start_idx : start_idx + 3]

    # Fill Attendance rows (2.1, 2.2, 2.3) ONLY
    target_rows = ['2.1.', '2.2.', '2.3.']
    for i, prefix in enumerate(target_rows):
        for p in doc.paragraphs:
            if prefix in p.text:
                # Clean up existing placeholders like 3k1____
                if '3k1____' in p.text:
                    p.text = p.text.replace('3k1____', '________________')
                
                if i < len(attendance_slice):
                    k = attendance_slice[i]
                    dt = k.tarikh.strftime('%d/%m/%Y')
                    tm = k.masa_sampai.strftime('%I:%M %p').lower() # Use 12h format with am/pm
                    
                    # Force replace underscores in the whole paragraph text
                    # We only do this if replace_text_preserve_format hasn't already handled it or as a fallback
                    # But the "double type" happened because we did BOTH direct p.text replacement AND replace_text_preserve_format
                    # Let's stick to ONE method. replace_text_preserve_format is safer for docx styles.
                    
                    # Corrected logic to ensure Tarikh is Tarikh and Waktu is Waktu
                    if 'Tarikh' in p.text and 'Waktu' in p.text:
                        # We need to replace specifically. 
                        # replace_text_preserve_format replaces ALL occurrences of the old_text.
                        # If the paragraph has multiple "________________", the first call replaces all of them.
                        # That's why the second call (for time) had nothing to replace or replaced the same thing.
                        
                        # Let's use a more precise replacement by targeting the whole run content if possible
                        # or by splitting the replacement logic.
                        
                        # First, let's restore the underscores if they were partially replaced or use a cleaner approach
                        p_text = p.text
                        if 'Tarikh :' in p_text and 'Waktu lewat :' in p_text:
                            # We will rebuild the paragraph text for these specific lines to be absolutely sure
                            # This is safer than relying on multiple replace calls on the same placeholder string
                            new_p_text = f"    {prefix}\tTarikh :{dt}\t\t             Waktu lewat : {tm}"
                            p.text = new_p_text
                    else:
                        replace_text_preserve_format(p, 'Tarikh :', f'Tarikh : {dt}')
                        replace_text_preserve_format(p, 'Waktu lewat :', f'Waktu lewat : {tm}')

    f = io.BytesIO()
    doc.save(f)
    f.seek(0)

    surat_record = SuratAmaran(
        murid_id=murid_id,
        bulan=month,
        tahun=year,
        printed_by=current_user.id
    )
    db.session.add(surat_record)
    db.session.commit()
    log_activity('print_surat', f'Print surat amaran {level} untuk {nama_murid}')

    filename = f'Surat_Amaran_{level}_{nama_murid.replace(" ", "_")}.docx'
    return send_file(f, as_attachment=True, download_name=filename)

    jenis_denda = request.form.get('jenis_denda', '').strip()
    nota = request.form.get('nota', '').strip()

    if not jenis_denda:
        flash('Sila masukkan jenis denda.', 'danger')
        return redirect(request.referrer)

    denda = Denda(
        murid_id=murid_id,
        jenis_denda=jenis_denda,
        tarikh=date.today(),
        nota=nota,
        assigned_by=current_user.id
    )
    db.session.add(denda)
    db.session.commit()

    log_activity('add_denda', f'Tambah denda untuk {murid.nama_penuh}: {jenis_denda}')
    flash(f'Denda berjaya ditambah untuk {murid.nama_penuh}.', 'success')

    return redirect(request.referrer or url_for('dashboard_amaran'))

@app.route('/export/csv')
@login_required
def export_csv():
    filter_type = request.args.get('filter', 'weekly')
    filter_month = request.args.get('month', type=int)
    filter_year = request.args.get('year', type=int)
    filter_date = request.args.get('date')
    filter_kelas = request.args.get('kelas', '').strip()
    filter_jantina = request.args.get('jantina', '').strip()
    filter_nama = request.args.get('nama', '').strip()

    today = date.today()
    query = KehadiranLewat.query.options(
        joinedload(KehadiranLewat.murid).joinedload(Murid.kelas),
        joinedload(KehadiranLewat.category)
    )

    if filter_type == 'weekly':
        start_of_week = today - timedelta(days=today.weekday())
        query = query.filter(KehadiranLewat.tarikh >= start_of_week)
        title = f"Mingguan_{start_of_week.strftime('%d%m%Y')}_{today.strftime('%d%m%Y')}"
    elif filter_type == 'monthly' and filter_month and filter_year:
        query = query.filter(
            extract('month', KehadiranLewat.tarikh) == filter_month,
            extract('year', KehadiranLewat.tarikh) == filter_year
        )
        title = f"Bulanan_{filter_month}_{filter_year}"
    elif filter_type == 'date' and filter_date:
        try:
            specific_date = datetime.strptime(filter_date, '%Y-%m-%d').date()
            query = query.filter(KehadiranLewat.tarikh == specific_date)
            title = f"Tarikh_{filter_date}"
        except:
            title = "Semua_Rekod"
    else:
        title = "Semua_Rekod"

    if filter_kelas:
        query = query.join(Murid).join(Kelas).filter(Kelas.nama_kelas == filter_kelas)

    if filter_jantina:
        if not filter_kelas:
            query = query.join(Murid)
        query = query.filter(Murid.jantina == filter_jantina)

    if filter_nama:
        if not filter_kelas and not filter_jantina:
            query = query.join(Murid)
        query = query.filter(func.lower(Murid.nama_penuh).contains(filter_nama.lower()))

    records = query.order_by(KehadiranLewat.tarikh.desc()).all()

    data = []
    for r in records:
        data.append({
            'Tarikh': r.tarikh.strftime('%d/%m/%Y'),
            'Masa Sampai': r.masa_sampai.strftime('%H:%M'),
            'Minit Lewat': r.minit_lewat or 0,
            'Nama Murid': r.murid.nama_penuh,
            'IC': r.murid.ic,
            'Kelas': r.murid.kelas.nama_kelas,
            'Jantina': r.murid.jantina,
            'Kategori Alasan': r.category.nama if r.category else '',
            'Alasan': r.alasan or '',
            'Nota': r.nota or ''
        })

    df = pd.DataFrame(data)

    total = len(data)
    lelaki = sum(1 for d in data if d['Jantina'] == 'Lelaki')
    perempuan = sum(1 for d in data if d['Jantina'] == 'Perempuan')

    csv_output = io.StringIO()
    df.to_csv(csv_output, index=False, encoding='utf-8')
    csv_output.seek(0)

    return Response(
        csv_output.getvalue(),
        mimetype='text/csv; charset=utf-8',
        headers={'Content-Disposition': f'attachment; filename="Laporan_Kehadiran_Lewat_{title}.csv"'}
    )

@app.route('/export/pdf')
@login_required
def export_pdf():
    filter_type = request.args.get('filter', 'monthly')
    filter_month = request.args.get('month', date.today().month, type=int)
    filter_year = request.args.get('year', date.today().year, type=int)

    query = KehadiranLewat.query.options(
        joinedload(KehadiranLewat.murid).joinedload(Murid.kelas),
        joinedload(KehadiranLewat.category)
    ).filter(
        extract('month', KehadiranLewat.tarikh) == filter_month,
        extract('year', KehadiranLewat.tarikh) == filter_year
    )

    records = query.order_by(KehadiranLewat.tarikh).all()

    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4

    p.setFont("Helvetica-Bold", 16)
    p.drawCentredString(width/2, height - 50, "Laporan Kehadiran Lewat")

    bulan_names = ['', 'Januari', 'Februari', 'Mac', 'April', 'Mei', 'Jun', 
                   'Julai', 'Ogos', 'September', 'Oktober', 'November', 'Disember']
    p.setFont("Helvetica", 12)
    p.drawCentredString(width/2, height - 70, f"Bulan: {bulan_names[filter_month]} {filter_year}")

    total = len(records)
    lelaki = sum(1 for r in records if r.murid.jantina == 'Lelaki')
    perempuan = sum(1 for r in records if r.murid.jantina == 'Perempuan')

    y = height - 110
    p.setFont("Helvetica-Bold", 12)
    p.drawString(50, y, f"Jumlah Keseluruhan: {total}")
    p.drawString(250, y, f"Lelaki: {lelaki}")
    p.drawString(350, y, f"Perempuan: {perempuan}")

    y -= 40
    p.setFont("Helvetica-Bold", 10)
    headers = ['Tarikh', 'Masa', 'Nama', 'Kelas', 'Jantina']
    x_positions = [50, 120, 180, 380, 480]

    for i, header in enumerate(headers):
        p.drawString(x_positions[i], y, header)

    y -= 20
    p.setFont("Helvetica", 9)

    for record in records:
        if y < 50:
            p.showPage()
            y = height - 50
            p.setFont("Helvetica", 9)

        p.drawString(50, y, record.tarikh.strftime('%d/%m/%Y'))
        p.drawString(120, y, record.masa_sampai.strftime('%H:%M'))

        nama = record.murid.nama_penuh[:30]
        p.drawString(180, y, nama)
        p.drawString(380, y, record.murid.kelas.nama_kelas)
        p.drawString(480, y, record.murid.jantina)

        y -= 15

    p.save()
    buffer.seek(0)

    filename = f"Laporan_Kehadiran_Lewat_{filter_month}_{filter_year}.pdf"

    return send_file(
        buffer,
        as_attachment=True,
        download_name=filename,
        mimetype='application/pdf'
    )

@app.route('/student/<int:murid_id>')
@login_required
def student_profile(murid_id):
    murid = Murid.query.get_or_404(murid_id)
    
    kehadiran_lewat = KehadiranLewat.query.filter(
        KehadiranLewat.murid_id == murid_id,
        extract('year', KehadiranLewat.tarikh) == 2025
    ).order_by(KehadiranLewat.tarikh.desc()).all()
    
    total_lewat = len(kehadiran_lewat)
    total_minit = sum(k.minit_lewat for k in kehadiran_lewat if k.minit_lewat)
    avg_minit = (total_minit // total_lewat) if total_lewat > 0 else 0
    
    category_summary = {}
    for k in kehadiran_lewat:
        if k.category:
            category_summary[k.category.nama] = category_summary.get(k.category.nama, 0) + 1
        else:
            category_summary['Tidak Dikategorikan'] = category_summary.get('Tidak Dikategorikan', 0) + 1
    
    day_names = ['Isnin', 'Selasa', 'Rabu', 'Khamis', 'Jumaat', 'Sabtu', 'Ahad']
    
    return render_template('student_profile.html',
                         murid=murid,
                         kehadiran_lewat=kehadiran_lewat,
                         total_lewat=total_lewat,
                         total_minit=total_minit,
                         avg_minit=avg_minit,
                         category_summary=category_summary,
                         day_names=day_names)

@app.route('/student/<int:murid_id>/download-report')
@login_required
def download_student_report(murid_id):
    murid = Murid.query.get_or_404(murid_id)
    
    kehadiran_lewat = KehadiranLewat.query.filter(
        KehadiranLewat.murid_id == murid_id,
        extract('year', KehadiranLewat.tarikh) == 2025
    ).order_by(KehadiranLewat.tarikh).all()
    
    if not kehadiran_lewat:
        flash('Tiada rekod kehadiran lewat untuk dimuatkan.', 'warning')
        return redirect(url_for('student_profile', murid_id=murid_id))
    
    doc = Document()
    
    style = doc.styles['Normal']
    style.font.name = 'Times New Roman'
    style.font.size = Pt(12)
    
    header = doc.add_paragraph()
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    header.add_run(f"Tarikh: {date.today().strftime('%d/%m/%Y')}")
    
    doc.add_paragraph()
    
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title.add_run("Laporan Analisis Peribadi - Kehadiran Lewat")
    title_run.bold = True
    title_run.font.size = Pt(14)
    
    doc.add_paragraph()
    
    doc.add_paragraph("Maklumat Murid:")
    doc.add_paragraph(f"Nama Penuh: {murid.nama_penuh}")
    doc.add_paragraph(f"No. IC: {murid.ic}")
    doc.add_paragraph(f"Tingkatan: {murid.kelas.tingkatan.nama}")
    doc.add_paragraph(f"Kelas: {murid.kelas.nama_kelas}")
    doc.add_paragraph(f"Nama Guru Kelas: {murid.kelas.nama_guru_kelas or '---'}")
    
    doc.add_paragraph()
    
    doc.add_paragraph("Ringkasan Kehadiran Lewat (Tahun 2025):")
    
    total_lewat = len(kehadiran_lewat)
    total_minit = sum(k.minit_lewat for k in kehadiran_lewat if k.minit_lewat)
    avg_minit = (total_minit // total_lewat) if total_lewat > 0 else 0
    
    summary_text = doc.add_paragraph()
    summary_text.add_run(
        f"{murid.nama_penuh} telah tercatat kehadiran lewat sebanyak {total_lewat} kali sepanjang tahun 2025. "
        f"Beliau telah mengalami keterlambatan dengan jumlah total {total_minit} minit, "
        f"dengan purata {avg_minit} minit bagi setiap kehadiran lewat. "
    )
    
    category_summary = {}
    hari_names = ['Isnin', 'Selasa', 'Rabu', 'Khamis', 'Jumaat', 'Sabtu', 'Ahad']
    
    for k in kehadiran_lewat:
        if k.category:
            category_summary[k.category.nama] = category_summary.get(k.category.nama, 0) + 1
    
    if category_summary:
        summary_text.add_run(f"Sebab utama kelewatan adalah: ")
        reasons = [f"{cat} ({count} kali)" for cat, count in category_summary.items()]
        summary_text.add_run(", ".join(reasons))
        summary_text.add_run(".")
    
    doc.add_paragraph()
    
    doc.add_paragraph("Butiran Kehadiran Lewat:")
    doc.add_paragraph()
    
    for k in kehadiran_lewat:
        hari = hari_names[k.tarikh.weekday()]
        tarikh = k.tarikh.strftime('%d/%m/%Y')
        masa = k.masa_sampai.strftime('%H:%M')
        minit = f"{k.minit_lewat} minit" if k.minit_lewat else "---"
        alasan = k.alasan if k.alasan else "---"
        
        entry = doc.add_paragraph(
            f"• {hari}, {tarikh}, {masa} ({minit}) - {alasan}"
        )
    
    doc.add_paragraph()
    
    doc.add_paragraph("Catatan:")
    doc.add_paragraph(
        "Laporan ini menunjukkan analisis peribadi kehadiran lewat yang telah direkodkan oleh guru bertugas "
        "mingguan sepanjang tahun 2025. Maklumat ini dapat digunakan untuk tujuan pemantauan prestasi disiplin murid."
    )
    
    doc.add_paragraph()
    doc.add_paragraph()
    
    signature = doc.add_paragraph()
    signature.add_run("Disediakan oleh:")
    doc.add_paragraph()
    doc.add_paragraph()
    
    guru_name = current_user.nama_guru or current_user.username
    guru_para = doc.add_paragraph()
    guru_run = guru_para.add_run(f"({guru_name})")
    guru_run.bold = True
    doc.add_paragraph(f"Tarikh: {date.today().strftime('%d/%m/%Y')}")
    
    log_activity('download_report', f'Muat turun laporan murid: {murid.nama_penuh}')
    
    file_stream = io.BytesIO()
    doc.save(file_stream)
    file_stream.seek(0)
    
    filename = f"Laporan_{murid.nama_penuh.replace(' ', '_')}_2025.docx"
    
    return send_file(
        file_stream,
        as_attachment=True,
        download_name=filename,
        mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    )

@app.route('/dashboard/students')
@login_required
def dashboard_students():
    today = date.today()
    start_of_week = today - timedelta(days=today.weekday())
    
    tingkatan_list = Tingkatan.query.all()
    tingkatan_stats = {}
    
    for tingkatan in tingkatan_list:
        lewat_count = db.session.query(func.count(KehadiranLewat.id)).join(Murid).join(Kelas).filter(
            Kelas.tingkatan_id == tingkatan.id,
            KehadiranLewat.tarikh >= start_of_week,
            KehadiranLewat.tarikh <= today
        ).scalar() or 0
        
        kelas_count = Kelas.query.filter_by(tingkatan_id=tingkatan.id).count()
        
        tingkatan_stats[tingkatan.id] = {
            'total_lewat': lewat_count,
            'total_kelas': kelas_count
        }
    
    return render_template('dashboard_students.html',
                         tingkatan_list=tingkatan_list,
                         tingkatan_stats=tingkatan_stats,
                         week_start=start_of_week,
                         week_end=today)

@app.route('/dashboard/students/tingkatan/<int:tingkatan_id>')
@login_required
def view_tingkatan_stats(tingkatan_id):
    tingkatan = Tingkatan.query.get_or_404(tingkatan_id)
    kelas_list = Kelas.query.filter_by(tingkatan_id=tingkatan_id).all()
    
    today = date.today()
    start_of_week = today - timedelta(days=today.weekday())
    
    kelas_stats = {}
    total_lewat = 0
    murid_lewat = set()
    avg_minit = 0
    total_minit = 0
    
    for kelas in kelas_list:
        lewat = KehadiranLewat.query.join(Murid).filter(
            Murid.kelas_id == kelas.id,
            KehadiranLewat.tarikh >= start_of_week,
            KehadiranLewat.tarikh <= today
        ).all()
        
        lewat_count = len(lewat)
        minit_sum = sum(k.minit_lewat for k in lewat if k.minit_lewat) or 0
        
        kelas_stats[kelas.id] = {
            'lewat_count': lewat_count,
            'total_minit': minit_sum
        }
        
        total_lewat += lewat_count
        total_minit += minit_sum
        for k in lewat:
            murid_lewat.add(k.murid_id)
    
    if total_lewat > 0:
        avg_minit = total_minit // total_lewat
    
    return render_template('dashboard_tingkatan_stats.html',
                         tingkatan=tingkatan,
                         kelas_list=kelas_list,
                         kelas_stats=kelas_stats,
                         total_lewat=total_lewat,
                         murid_lewat=list(murid_lewat),
                         avg_minit=avg_minit,
                         week_start=start_of_week,
                         week_end=today)

@app.route('/dashboard/students/kelas/<int:kelas_id>')
@login_required
def view_kelas_stats(kelas_id):
    kelas = Kelas.query.get_or_404(kelas_id)
    
    today = date.today()
    start_of_week = today - timedelta(days=today.weekday())
    
    kehadiran_lewat = KehadiranLewat.query.join(Murid).filter(
        Murid.kelas_id == kelas_id,
        KehadiranLewat.tarikh >= start_of_week,
        KehadiranLewat.tarikh <= today
    ).order_by(KehadiranLewat.tarikh.desc()).all()
    
    total_lewat = len(kehadiran_lewat)
    murid_lewat = list(set([k.murid_id for k in kehadiran_lewat]))
    total_minit = sum(k.minit_lewat for k in kehadiran_lewat if k.minit_lewat) or 0
    avg_minit = (total_minit // total_lewat) if total_lewat > 0 else 0
    
    return render_template('dashboard_kelas_stats.html',
                         kelas=kelas,
                         kehadiran_lewat=kehadiran_lewat,
                         total_lewat=total_lewat,
                         murid_lewat=murid_lewat,
                         total_minit=total_minit,
                         avg_minit=avg_minit,
                         week_start=start_of_week,
                         week_end=today)

@app.route('/api/stats')
def api_stats():
    stats = get_weekly_stats()
    return jsonify(stats)

@app.errorhandler(404)
def not_found(e):
    return render_template('error.html', error='Halaman tidak dijumpai'), 404

@app.errorhandler(500)
def server_error(e):
    return render_template('error.html', error='Ralat pelayan'), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)

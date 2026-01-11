# Sistem Kehadiran Lewat Sekolah

## Overview
Sistem web untuk merekodkan kehadiran murid yang datang lewat ke sekolah. Dibangunkan menggunakan Python Flask dengan PostgreSQL database.

## Features Utama
1. **Dashboard Amaran** - List murid yang lewat 3+ kali sebulan dengan auto-generate surat amaran Word
2. **Dashboard Check-In** - Rekod murid lewat dengan auto-suggest search dan smart reason categorization
3. **Dashboard History** - Filter rekod by mingguan/bulanan/tarikh dengan export CSV/PDF
4. **Dashboard Pengurusan Murid** - Manage Tingkatan 1-5, kelas, dan murid (Admin sahaja)
5. **Dashboard Profil** - Kemaskini profil dan tukar kata laluan

## User Accounts
- **Admin**: username `admin`, password `skuses7620` (akses penuh)
- **Guru**: username `guru`, password `smkserikundang7620` (tanpa akses pengurusan murid)

## Tech Stack
- Backend: Python Flask 2.x
- Database: PostgreSQL dengan Flask-SQLAlchemy
- Frontend: Bootstrap 5, jQuery, Chart.js
- Exports: python-docx (Word), ReportLab (PDF), Pandas (CSV)

## File Structure
```
├── app.py              # Main Flask application
├── models.py           # Database models
├── templates/          # HTML templates
│   ├── base.html
│   ├── index.html      # Landing page
│   ├── dashboard_*.html
│   └── error.html
├── static/
│   ├── css/style.css
│   └── js/main.js
└── replit.md
```

## Database Tables
- users - User accounts
- tingkatan - Tingkatan 1-5
- kelas - Classes
- murid - Students
- kehadiran_lewat - Late attendance records
- category_alasan - Reason categories (Iklim/Cuaca, Keluarga, Transport, Lain-lain)
- denda - Penalties
- activity_log - Admin activity log
- surat_amaran - Warning letter records

## Smart Features
- Case-insensitive search (ADAM = adam = Adam)
- Auto-categorize reasons based on keywords
- Real-time timestamp recording
- Multi-user concurrent access support

## Running the Application
```bash
python app.py
```
Server runs on port 5000.

## Recent Changes
- December 2024: Initial build with all core features

## Theme
- Color scheme: Grey and white (professional theme)
- Responsive design for desktop, tablet, and mobile
- Smooth animations throughout

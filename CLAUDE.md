# PT Yönetim Sistemi — Proje Rehberi

## Proje Özeti
Kişisel antrenör (PT) stüdyoları için üye ve seans yönetim uygulaması.
Flask + SQLite + Bootstrap 5 + FullCalendar.js ile yazılmış, tek dosya Python uygulaması.

## Çalıştırma
```
cd C:\Users\zer07tr\trainer_app
calistir.bat          # venv aktif edip python app.py çalıştırır
# → http://localhost:5000
```

İlk çalıştırmada admin şifresi `ILK_KURULUM_SIFRE.txt` dosyasına yazılır.

**Önemli:** `app.run(debug=True)` olarak ayarlıdır. Template değişiklikleri sunucuyu yeniden başlatmadan yansır, yalnızca tarayıcıda Ctrl+Shift+R (hard refresh) gerekir. Sunucu değişikliklerinde (app.py) Flask otomatik yeniden başlar.

## Teknoloji Yığını
- **Backend:** Python 3, Flask 3.0, SQLAlchemy, Flask-Login, Werkzeug
- **Veritabanı:** SQLite (`trainer.db`) — tüm veriler bu tek dosyada
- **Frontend:** Bootstrap 5.3, Font Awesome 6, FullCalendar.js v6, DataTables
- **Şifreleme:** Werkzeug pbkdf2 password hashing
- **Secret key:** `.secret_key` dosyasında kalıcı olarak saklanır

## Dosya Yapısı
```
trainer_app/
├── app.py                  # Tüm backend (modeller, route'lar, helper'lar)
├── trainer.db              # SQLite veritabanı
├── requirements.txt
├── calistir.bat            # Windows başlatma scripti
├── kur.bat                 # İlk kurulum scripti
├── venv/                   # Python sanal ortamı
├── static/
│   └── css/style.css       # Tüm custom stiller
└── templates/
    ├── base.html           # Ana layout, navbar
    ├── dashboard.html      # Anasayfa, stat kartları
    ├── calendar.html       # FullCalendar, PT seçici, seans modal
    ├── session_form.html   # Seans ekle/düzenle (2 sekme: Haftalık/Manuel)
    ├── members.html        # Üye listesi (DataTables)
    ├── member_form.html    # Üye ekle/düzenle
    ├── packages.html       # Paket listesi
    ├── package_form.html   # Paket oluştur
    ├── package_detail.html # Paket detayı, seans listesi
    ├── availability.html   # PT müsaitlik saatleri
    ├── change_password.html
    └── admin/
        ├── users.html
        └── user_form.html
```

## Veritabanı Modelleri

### User (users)
PT ve admin kullanıcıları. `role`: `admin`, `yonetici` veya `pt`.
- `is_manager` property: `admin` veya `yonetici` rolü için True döner.
- `pt_list` sorgusu: `role IN ('pt', 'yonetici')` — her iki rol de seans alabilir.

### Member (members)
Üyeler. Zorunlu alanlar: `first_name`, `last_name`, `membership_start`, `agreed_sessions`.

### Session (sessions)
Bireysel seanslar. `session_type`: `normal` veya `kardiyo`.
- Kardiyo seanslar çakışma kontrolüne dahil edilmez.
- `package_id`: pakete bağlıysa dolu, değilse NULL.
- `burns_credit`: iptal edildiğinde hak yandıysa True.

### SessionPackage (session_packages)
Sabit gün/saat tekrarlayan paketler. `day_of_week`: 0=Pzt … 6=Pzr.

### MemberSchedule (member_schedules)
Üyenin haftalık tekrarlayan programı. Seans üretiminde ve iptal sonrası ek ders eklemede kullanılır.
**Not:** Seans ekle formunda üye seçildiğinde MemberSchedule'dan gün/saat otomatik doldurulmaz — kullanıcı elle seçer. Yalnızca `membership_start` ve `agreed_sessions` otomatik gelir.

### Availability (availabilities)
PT'nin müsait olduğu gün/saat aralıkları.

## Önemli Helper Fonksiyonlar (app.py)

```python
check_slot_conflict(pt_id, date, start, end, exclude_id, session_type)
# Kardiyo ise her zaman None döner (çakışmaz).
# Normal seanslar için sadece diğer normal seanslarla çakışmayı kontrol eder.

generate_from_schedule(member_id, pt_id, start_date, total, day_schedules)
# day_schedules: [{day_of_week, session_time, duration_min}, ...]
# ÖNCE tüm tarihleri kontrol eder. HERHANGİ BİR çakışma varsa hiçbir seans eklemez.
# Returns (created_count, skipped_messages)
# skipped_messages doluysa created_count=0 garantilidir.

add_minutes(time_obj, minutes) → time_obj
parse_time("HH:MM") → time_obj
first_occurrence(start_date, day_of_week) → date
```

## API Endpoint'leri

| Endpoint | Açıklama |
|---|---|
| `GET /api/seanslar` | FullCalendar için seans listesi (start, end, pt_id parametreleri) |
| `GET /api/slot-kontrol` | Çakışma kontrolü (pt_id, date, start, end, session_type, recur_weeks) |
| `GET /api/uye-program/<mid>` | Üyenin kayıtlı haftalık programı + membership_start + agreed_sessions |
| `GET /api/pt-gunluk/<pt_id>` | PT'nin önümüzdeki 8 haftadaki dolu saatleri (gün bazında) |
| `GET /api/uyeler-ara` | Üye arama (autocomplete için) |

## Seans İptal Mantığı (`/seans/<id>/iptal` POST)
- `burn=1` → Seans iptal, hak yanar
- `burn=0` + paketli seans → Paketin sonuna +1 seans eklenir (aynı gün/saat, +7 gün)
- `burn=0` + normal seans → MemberSchedule'a bakılır, son seanstan sonraki ilk uygun güne seans eklenir

## Seans Ekleme Modları (session_form.html)

### Haftalık Program sekmesi (`mode=weekly`)
1. Üye seçilir → AJAX ile `/api/uye-program/<mid>` çağrılır
2. `membership_start` ve `agreed_sessions` otomatik doldurulur, gün/saat seçimi elle yapılır
3. Her gün satırında saat seçildiği an canlı çakışma kontrolü yapılır (`checkDayConflict`)
4. Çakışma varsa durum sütununda kırmızı badge + "Çakışma var / [üye adı] ile dolu" mesajı
5. Çakışmalı satır varken "Takvime Yerleştir" butonu devre dışı kalır
6. Submit anında da tüm günler tekrar kontrol edilir (ikinci güvenlik katmanı)
7. PT meşguliyet paneli (`/api/pt-gunluk/<id>`) gösterilir
8. Submit → MemberSchedule güncellenir + seanslar üretilir

**Çakışma davranışı:** `generate_from_schedule` önce tüm tarihleri tarar. Herhangi bir çakışma varsa **hiçbir seans eklenmez**, flash mesajıyla çakışan tarihler gösterilir.

### Manuel sekme (`mode=manual`)
- Satır satır tarih/saat girişi
- Her satırda AJAX çakışma kontrolü + kırmızı uyarı
- Kardiyo checkbox'ı

## Çakışma Kontrolü — Frontend Detayları (session_form.html)

### `checkDayConflict(i)` fonksiyonu
- Saat veya süre değiştiğinde, checkbox işaretlendiğinde, PT değiştiğinde, başlangıç tarihi değiştiğinde tetiklenir
- `baseDate = max(startDateW, bugün)` — geçmiş tarihlerle kontrol yapılmaz
- `recur_weeks = ceil(totalSessions / seçiliGünSayısı)` — gerçek hafta sayısı hesaplanır
- `_pendingChecks` sayacı: fetch devam ederken buton devre dışı kalır
- **Timezone fix:** `localDateStr()` fonksiyonu kullanılır, `toISOString()` değil (UTC kayması engellenir)

### `api_check_slot` backend
- `recur_weeks` hafta boyunca aynı gün/saatte çakışma tarar
- İlk çakışmada `{ok: false, message: "DD.MM.YYYY tarihinde X ile dolu (HH:MM-HH:MM)"}` döner
- `session_type=kardiyo` ise her zaman `{ok: true}` döner

## Renk Paleti (style.css)
```css
--brand-primary:  #4f46e5  /* indigo */
--brand-accent:   #10b981  /* emerald */
--brand-warning:  #f59e0b  /* amber */
--brand-danger:   #ef4444  /* rose */
--brand-info:     #0ea5e9  /* sky */
--bg-page:        #f1f5f9  /* slate-100 */
```

## Roller ve Erişim
- **admin**: Her şeyi görebilir/düzenleyebilir, PT filtresi aktif, kullanıcı yönetimi
- **yonetici**: admin gibi davranır (is_manager=True), seans ekleyebilir, pt_list'te görünür
- **pt**: Sadece kendi seanslarını görür, kendi üyelerini ekler

## Bilinen Kısıtlamalar
- SQLite eş zamanlı yazma için sınırlı (küçük stüdyo için yeterli)
- Seans silme kalıcıdır (soft delete yok)
- Üye silme soft delete (pasif yapma)

## Deployment (Planlanan)
Hetzner CX11 VPS (AB/Almanya) — nginx + gunicorn + systemd
KVKK uyumu için AB sunucusu tercih edildi.

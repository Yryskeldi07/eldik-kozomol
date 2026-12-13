import secrets, string, os, uuid, hashlib, hmac, base64, json, mimetypes, asyncio, urllib.request, urllib.error
from urllib.parse import quote
from datetime import datetime, timezone, timedelta
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException, Query, Header, UploadFile, File, Request
from fastapi.responses import FileResponse, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from sqlalchemy import select, func, text, or_, delete
from .config import settings
from .db import Base, engine, get_db, SessionLocal
from .models import Report, Status, Staff, AuditEvent, InternalNote, AdminUser, Attachment, InteragencyTransfer, ApplicantUpdate, ApplicantMessage
from .schemas import (ReportCreate, ReportCreated, StatusUpdate, StaffCreate, AssignmentUpdate, NoteCreate, ApplicantUpdateCreate, ApplicantUpdatePublish, ApplicantMessageCreate)

app=FastAPI(title='ИШЕНИМ API',version='3.1.0',description='ИШЕНИМ — система учёта обращений и внутреннего контроля. Не является государственной приёмной.')

@app.middleware("http")
async def security_response_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store, private"
    return response

MAX_PUBLIC_ATTACHMENTS = 10
MAX_PUBLIC_ATTACHMENT_TOTAL_BYTES = 50 * 1024 * 1024
origins=[x.strip() for x in settings.cors_origins.split(',') if x.strip()]
app.add_middleware(CORSMiddleware,allow_origins=origins,allow_methods=['GET','POST','PATCH','DELETE'],allow_headers=['Authorization','Content-Type','X-Actor-Name','X-Applicant-Token'])
security=HTTPBearer(auto_error=False)
ROLES={'superadmin':6,'admin':5,'manager':4,'operator':3,'viewer':1,'department_user':2}
ROLE_LABELS={'superadmin':'Суперадминистратор','admin':'Администратор','manager':'Руководитель','operator':'Оператор','viewer':'Наблюдатель','department_user':'Сотрудник подразделения'}
# В рабочей системе оставлены только два принимающих подразделения.
ALLOWED_RECIPIENTS = frozenset({'ГУУР', 'СВР'})
ALLOWED_PRIORITIES = frozenset({'low', 'normal', 'high', 'critical'})
ACTIVE_TRANSFER_STATUSES = ('pending', 'accepted')
UPLOAD_DIR=Path(settings.upload_dir)

def _detect_file_type(data: bytes) -> str | None:
    """Detect supported file formats from their signatures, not browser MIME metadata."""
    if data.startswith(b"\xff\xd8\xff"): return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"): return "image/png"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP": return "image/webp"
    if data.startswith(b"%PDF-"): return "application/pdf"
    if data.startswith(b"PK\x03\x04"):
        # DOCX is a ZIP container; require the standard Word document entry.
        import zipfile, io
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names=set(z.namelist())
                if "[Content_Types].xml" in names and "word/document.xml" in names:
                    return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        except Exception:
            return None
    # Legacy DOC compound-file signature.
    if data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"): return "application/msword"
    if len(data) >= 12 and data[4:8] == b"ftyp": return "video/mp4"
    if data.startswith(b"\x1a\x45\xdf\xa3"): return "video/webm"
    return None

ALLOWED_UPLOAD_TYPES={
    "image/jpeg","image/png","image/webp","application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "video/mp4","video/webm",
}

def validate_upload(data: bytes, claimed_type: str, max_bytes: int) -> str:
    if not data: raise HTTPException(400, "Файл пустой")
    if len(data)>max_bytes: raise HTTPException(413, f"Максимальный размер файла: {settings.max_upload_mb} МБ")
    detected=_detect_file_type(data)
    if detected not in ALLOWED_UPLOAD_TYPES:
        raise HTTPException(415, "Формат файла не поддерживается или содержимое не соответствует формату")
    if claimed_type and claimed_type.split(';',1)[0].strip().lower() not in ALLOWED_UPLOAD_TYPES:
        raise HTTPException(415, "Тип файла не разрешён")
    return detected

def now(): return datetime.now(timezone.utc)
def iso(v): return v.isoformat() if v else None
def as_utc(v):
    if v is None:
        return None
    return v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v.astimezone(timezone.utc)
def hash_password(password:str)->str:
    salt=secrets.token_bytes(16); rounds=310000
    digest=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,rounds)
    return f"pbkdf2_sha256${rounds}${base64.urlsafe_b64encode(salt).decode()}${base64.urlsafe_b64encode(digest).decode()}"
def verify_password(password:str,encoded:str)->bool:
    try:
        _,rounds,salt,digest=encoded.split('$')
        got=hashlib.pbkdf2_hmac('sha256',password.encode(),base64.urlsafe_b64decode(salt),int(rounds))
        return hmac.compare_digest(base64.urlsafe_b64encode(got).decode(),digest)
    except Exception:return False
def make_token(user:AdminUser)->str:
    payload={'sub':user.id,'role':user.role,'exp':int((now()+timedelta(hours=8)).timestamp())}
    raw=base64.urlsafe_b64encode(json.dumps(payload,separators=(',',':')).encode()).decode().rstrip('=')
    sig=hmac.new(settings.app_secret.encode(),raw.encode(),hashlib.sha256).digest()
    return raw+'.'+base64.urlsafe_b64encode(sig).decode().rstrip('=')
def decode_token(token:str):
    try:
        raw,sig=token.split('.',1)
        expected=base64.urlsafe_b64encode(hmac.new(settings.app_secret.encode(),raw.encode(),hashlib.sha256).digest()).decode().rstrip('=')
        if not hmac.compare_digest(sig,expected): raise ValueError()
        payload=json.loads(base64.urlsafe_b64decode(raw+'='*((4-len(raw)%4)%4)))
        if int(payload['exp'])<int(now().timestamp()):raise ValueError()
        return payload
    except Exception: raise HTTPException(401,'Сеанс истёк. Войдите снова.')

def current_user(credentials:HTTPAuthorizationCredentials|None=Depends(security),db:Session=Depends(get_db)):
    if not credentials: raise HTTPException(401,'Войдите в систему')
    payload=decode_token(credentials.credentials)
    user=db.get(AdminUser,payload.get('sub'))
    if not user or not user.active: raise HTTPException(401,'Учётная запись отключена')
    return user
def require_roles(*roles):
    def dep(user:AdminUser=Depends(current_user)):
        # Department accounts are isolated from the global admin API. Conversely,
        # department endpoints are reserved for department_user accounts only.
        if 'department_user' in roles:
            if user.role != 'department_user':
                raise HTTPException(403, 'Этот раздел предназначен только для сотрудников подразделений')
            if not user.department_code:
                raise HTTPException(403, 'Учётная запись не привязана к подразделению')
            if user.department_code not in ALLOWED_RECIPIENTS:
                raise HTTPException(403, 'Доступ к кабинету оставлен только для подразделений ГУУР и СВР. Обратитесь к суперадминистратору.')
            return user
        if user.role == 'department_user':
            raise HTTPException(403,'Доступ разрешён только через кабинет подразделения')
        if ROLES.get(user.role,0)<min(ROLES[r] for r in roles): raise HTTPException(403,'Недостаточно прав')
        return user
    return dep
def make_code(): return 'EK-'+''.join(secrets.choice(string.ascii_uppercase+string.digits) for _ in range(10))
def find_report(db,code):
    r=db.scalar(select(Report).where(Report.public_code==code))
    if not r: raise HTTPException(404,'Обращение не найдено')
    return r
def audit(db,r,who,action,details):
    db.add(AuditEvent(report_id=r.id,actor=who,action=action,details=details))
def report_dict(r,detail=False):
    d={'public_code':r.public_code,'status':r.status.value,'language':r.language,'category':r.category,'region':r.region,'district':r.district,'created_at':iso(r.created_at),'updated_at':iso(r.updated_at),'assigned_staff_id':r.assigned_staff_id,'priority':r.priority,'due_at':iso(r.due_at)}
    return d|({'description':r.description} if detail else {})
def user_dict(u):
    return {'id':u.id,'username':u.username,'email':u.email,'full_name':u.full_name,'role':u.role,'role_label':ROLE_LABELS.get(u.role,u.role),'department_code':u.department_code,'active':u.active,'created_at':iso(u.created_at),'last_login_at':iso(u.last_login_at)}
@app.on_event('startup')
def startup():
    Base.metadata.create_all(bind=engine)
    with engine.begin() as c:
        c.execute(text("ALTER TABLE reports ADD COLUMN IF NOT EXISTS assigned_staff_id VARCHAR(36) REFERENCES staff(id)"))
        c.execute(text("ALTER TABLE reports ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ DEFAULT NOW()"))
        c.execute(text("ALTER TABLE reports ADD COLUMN IF NOT EXISTS priority VARCHAR(20) DEFAULT 'normal'"))
        c.execute(text("ALTER TABLE reports ADD COLUMN IF NOT EXISTS due_at TIMESTAMPTZ"))
        c.execute(text("ALTER TABLE reports ADD COLUMN IF NOT EXISTS archived_at TIMESTAMPTZ"))
        c.execute(text("ALTER TABLE admin_users ADD COLUMN IF NOT EXISTS department_code VARCHAR(160)"))
        # Telegram ownership is stored separately so existing report records remain compatible.
        c.execute(text("""
            CREATE TABLE IF NOT EXISTS report_telegram_owners (
                report_id VARCHAR(36) PRIMARY KEY REFERENCES reports(id) ON DELETE CASCADE,
                telegram_user_id VARCHAR(32) NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """))
        c.execute(text("CREATE INDEX IF NOT EXISTS ix_report_telegram_owners_user ON report_telegram_owners (telegram_user_id)"))
        # Additive compatibility migrations for databases created by earlier releases.
        c.execute(text("ALTER TABLE interagency_transfers ADD COLUMN IF NOT EXISTS recipient_staff_id VARCHAR(36) REFERENCES staff(id) ON DELETE SET NULL"))
        c.execute(text("ALTER TABLE interagency_transfers ADD COLUMN IF NOT EXISTS receiving_unit VARCHAR(160) NOT NULL DEFAULT ''"))
        c.execute(text("ALTER TABLE interagency_transfers ADD COLUMN IF NOT EXISTS last_comment TEXT DEFAULT ''"))
        c.execute(text("CREATE INDEX IF NOT EXISTS ix_reports_archived_at ON reports (archived_at)"))
        c.execute(text("CREATE INDEX IF NOT EXISTS ix_interagency_transfers_recipient_department ON interagency_transfers (recipient_department)"))
        # Safe additive migration: existing reports remain active until a superadmin archives them.
        Base.metadata.create_all(bind=engine)
    # Bootstrap one immutable owner account. Change the initial password immediately after first login.
    if settings.superadmin_password and len(settings.superadmin_password)>=14:
        from sqlalchemy import select
        with SessionLocal() as db:
            existing=db.scalar(select(AdminUser).where(AdminUser.role=='superadmin'))
            if not existing:
                db.add(AdminUser(username=settings.superadmin_username,email=settings.superadmin_email,full_name='\u0412\u043b\u0430\u0434\u0435\u043b\u0435\u0446 \u0441\u0438\u0441\u0442\u0435\u043c\u044b',password_hash=hash_password(settings.superadmin_password),role='superadmin',active=True))
                db.commit()

@app.get('/',include_in_schema=False)
def public_site(request:Request):
    html=(Path(__file__).parents[1]/'web'/'index.html').read_text(encoding='utf-8')
    base=str(request.base_url).rstrip('/')
    html=html.replace('__SITE_URL__',base)
    return Response(html,media_type='text/html; charset=utf-8')

@app.get('/assets/{filename}', include_in_schema=False)
def public_assets(filename: str):
    allowed_files = {
        'eldik-emblem.svg',
    }
    if filename not in allowed_files:
        raise HTTPException(404, 'Файл не найден')

    asset_path = Path(__file__).parents[1] / 'web' / 'assets' / filename
    if not asset_path.is_file():
        raise HTTPException(404, 'Файл не найден')

    return FileResponse(asset_path)


@app.get('/robots.txt',include_in_schema=True)
def robots(request:Request):
    base=str(request.base_url).rstrip('/')
    return Response(f'User-agent: *\nAllow: /\nDisallow: /admin/\nDisallow: /api/\nSitemap: {base}/sitemap.xml\n',media_type='text/plain')

@app.get('/sitemap.xml',include_in_schema=True)
def sitemap(request:Request):
    base=str(request.base_url).rstrip('/')
    xml=f'''<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{base}/</loc><changefreq>weekly</changefreq><priority>1.0</priority></url></urlset>'''
    return Response(xml,media_type='application/xml')
@app.get('/config.js',include_in_schema=False)
def public_config(): return Response("window.ISHENIM_API_BASE = window.location.origin; window.ELDIK_API_BASE = window.ISHENIM_API_BASE;",media_type='application/javascript')
@app.get('/admin/',include_in_schema=False)
def admin_page(): return FileResponse(Path(__file__).with_name('admin.html'))
@app.get('/department/',include_in_schema=False)
def department_page(): return FileResponse(Path(__file__).with_name('department.html'))
@app.get('/health')
def health(): return {'status':'ok','service':'ishenim-api','version':'3.1.0'}
@app.post('/api/v1/auth/login')
def login(p:dict,db:Session=Depends(get_db)):
    ident=str(p.get('username','')).strip().lower(); password=str(p.get('password',''))
    user=db.scalar(select(AdminUser).where(or_(func.lower(AdminUser.username)==ident,func.lower(AdminUser.email)==ident)))
    if not user or not user.active or not verify_password(password,user.password_hash): raise HTTPException(401,'Неверный логин или пароль')
    user.last_login_at=now();db.commit()
    return {'access_token':make_token(user),'token_type':'bearer','user':user_dict(user)}
@app.get('/api/v1/auth/me')
def me(user:AdminUser=Depends(current_user)): return user_dict(user)
@app.post('/api/v1/auth/change-password')
def change_password(p:dict,user:AdminUser=Depends(current_user),db:Session=Depends(get_db)):
    old=str(p.get('old_password',''));new=str(p.get('new_password',''))
    if not verify_password(old,user.password_hash):raise HTTPException(400,'Текущий пароль неверен')
    if len(new)<14:raise HTTPException(400,'Новый пароль должен содержать не менее 14 символов')
    user.password_hash=hash_password(new);db.commit();return {'ok':True}
def public_upload_token(code:str)->str:
    # Token is scoped to one public report code and signed with the server secret.
    message=('eldik-public-upload:'+code).encode('utf-8')
    return hmac.new(settings.app_secret.encode('utf-8'),message,hashlib.sha256).hexdigest()


def verify_telegram_bot_secret(secret: str | None):
    expected = os.getenv('BOT_API_SECRET', '').strip()
    if not expected:
        raise HTTPException(503, 'Telegram-интеграция не настроена на сервере')
    if not secret or not hmac.compare_digest(secret, expected):
        raise HTTPException(403, 'Доступ Telegram-бота запрещён')


@app.post('/api/v1/reports',status_code=201)
def create_report(
    p: ReportCreate,
    telegram_user_id: str | None = Header(default=None, alias='X-Telegram-User-Id'),
    bot_secret: str | None = Header(default=None, alias='X-Bot-Secret'),
    db: Session = Depends(get_db)
):
    r=Report(public_code=make_code(),**p.model_dump(),status=Status.new)
    db.add(r)
    db.flush()
    # Only a request authenticated with the private bot secret can bind a Telegram account.
    if telegram_user_id is not None:
        verify_telegram_bot_secret(bot_secret)
        telegram_id = str(telegram_user_id).strip()
        if not telegram_id.isdigit() or len(telegram_id) > 32:
            raise HTTPException(400, 'Некорректный Telegram ID')
        db.execute(text("""
            INSERT INTO report_telegram_owners (report_id, telegram_user_id)
            VALUES (:report_id, :telegram_user_id)
        """), {'report_id': r.id, 'telegram_user_id': telegram_id})
    db.commit()
    db.refresh(r)
    return {'public_code':r.public_code,'status':'new','message':'Обращение зарегистрировано. Сохраните номер для проверки статуса.','upload_token':public_upload_token(r.public_code)}
@app.get('/api/v1/reports/{public_code}')
def public_status(public_code: str, db: Session = Depends(get_db)):
    # Публичный endpoint возвращает только сведения, предназначенные заявителю.
    # Внутренние заметки, ФИО сотрудников, аудит и вложения здесь не раскрываются.
    r = find_report(db, public_code)

    updates = db.scalars(
        select(ApplicantUpdate)
        .where(
            ApplicantUpdate.report_id == r.id,
            ApplicantUpdate.is_published == True,  # noqa: E712
        )
        .order_by(ApplicantUpdate.created_at.asc())
    ).all()

    public_updates = [
        {
            'id': item.id,
            'update_type': item.update_type,
            'message': item.message,
            'created_at': iso(item.created_at),
        }
        for item in updates
    ]

    final_update = next(
        (item for item in reversed(updates) if item.update_type == 'final'),
        None,
    )

    # Показываем заявителю только подразделение, подтвердившее получение передачи.
    accepted_transfer = db.scalar(
        select(InteragencyTransfer)
        .where(
            InteragencyTransfer.report_id == r.id,
            InteragencyTransfer.status == 'accepted',
        )
        .order_by(InteragencyTransfer.updated_at.desc())
        .limit(1)
    )

    return {
        'public_code': r.public_code,
        'status': r.status.value,
        'created_at': iso(r.created_at),
        'updated_at': iso(r.updated_at),
        'updates': public_updates,
        'final_response': final_update.message if final_update else None,
        'final_response_at': iso(final_update.created_at) if final_update else None,
        'department': accepted_transfer.recipient_department if accepted_transfer else None,
    }
def verify_applicant_access(code: str, token: str) -> Report:
    expected = public_upload_token(code)
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(403, 'Неверный секретный код доступа. Проверьте его и повторите попытку.')
    # DB lookup is done by caller after signature check.
    return True

@app.get('/api/v1/reports/{public_code}/messages')
def applicant_messages(public_code: str, access_token: str = Header(..., alias='X-Applicant-Token', min_length=32, max_length=128), db: Session = Depends(get_db)):
    verify_applicant_access(public_code, access_token)
    report = find_report(db, public_code)
    rows = db.scalars(select(ApplicantMessage).where(ApplicantMessage.report_id == report.id).order_by(ApplicantMessage.created_at.asc())).all()
    # Opening the thread marks staff replies as read by applicant.
    for row in rows:
        if row.sender_type == 'staff' and row.read_by_applicant_at is None:
            row.read_by_applicant_at = now()
    db.commit()
    return {'public_code': public_code, 'messages': [{'id':m.id,'sender_type':m.sender_type,'message':m.body,'created_at':iso(m.created_at)} for m in rows]}

@app.post('/api/v1/reports/{public_code}/messages', status_code=201)
def applicant_send_message(public_code: str, p: ApplicantMessageCreate, access_token: str = Header(..., alias='X-Applicant-Token', min_length=32, max_length=128), db: Session = Depends(get_db)):
    verify_applicant_access(public_code, access_token)
    report = find_report(db, public_code)
    body = p.message.strip()
    if len(body) < 2: raise HTTPException(400, 'Сообщение слишком короткое')
    if report.archived_at is not None: raise HTTPException(409, 'Обращение находится в архиве. Свяжитесь с администратором для восстановления переписки.')
    item = ApplicantMessage(report_id=report.id, sender_type='applicant', body=body, author='Заявитель')
    db.add(item); report.updated_at = now(); audit(db, report, 'applicant', 'Дополнение заявителя', 'Получено новое сообщение по номеру обращения')
    db.commit(); db.refresh(item)
    return {'ok': True, 'id': item.id, 'created_at': iso(item.created_at)}

def verify_telegram_report_owner(public_code: str, telegram_user_id: str, bot_secret: str | None, db: Session) -> Report:
    verify_telegram_bot_secret(bot_secret)
    telegram_id = str(telegram_user_id or '').strip()
    if not telegram_id.isdigit() or len(telegram_id) > 32:
        raise HTTPException(400, 'Некорректный Telegram ID')
    report = find_report(db, public_code)
    owner = db.execute(text("""
        SELECT telegram_user_id FROM report_telegram_owners WHERE report_id = :report_id
    """), {'report_id': report.id}).scalar_one_or_none()
    if owner is None or not hmac.compare_digest(str(owner), telegram_id):
        # Do not reveal whether the code exists or belongs to another Telegram account.
        raise HTTPException(404, 'Обращение не найдено или не привязано к этому Telegram-аккаунту')
    return report


@app.get('/api/v1/telegram/reports/{public_code}/messages')
def telegram_applicant_messages(
    public_code: str,
    telegram_user_id: str = Header(..., alias='X-Telegram-User-Id'),
    bot_secret: str | None = Header(default=None, alias='X-Bot-Secret'),
    db: Session = Depends(get_db)
):
    report = verify_telegram_report_owner(public_code, telegram_user_id, bot_secret, db)
    rows = db.scalars(select(ApplicantMessage).where(
        ApplicantMessage.report_id == report.id
    ).order_by(ApplicantMessage.created_at.asc())).all()
    for row in rows:
        if row.sender_type == 'staff' and row.read_by_applicant_at is None:
            row.read_by_applicant_at = now()
    db.commit()
    return {'public_code': public_code, 'messages': [
        {'id': m.id, 'sender_type': m.sender_type, 'message': m.body, 'created_at': iso(m.created_at)}
        for m in rows
    ]}


@app.post('/api/v1/telegram/reports/{public_code}/messages', status_code=201)
def telegram_applicant_send_message(
    public_code: str,
    p: ApplicantMessageCreate,
    telegram_user_id: str = Header(..., alias='X-Telegram-User-Id'),
    bot_secret: str | None = Header(default=None, alias='X-Bot-Secret'),
    db: Session = Depends(get_db)
):
    report = verify_telegram_report_owner(public_code, telegram_user_id, bot_secret, db)
    body = p.message.strip()
    if len(body) < 2 or len(body) > 5000:
        raise HTTPException(400, 'Сообщение должно содержать 2–5000 символов')
    if report.archived_at is not None:
        raise HTTPException(409, 'Обращение находится в архиве. Переписка временно недоступна.')
    item = ApplicantMessage(report_id=report.id, sender_type='applicant', body=body, author='Заявитель')
    db.add(item)
    report.updated_at = now()
    audit(db, report, 'telegram', 'Сообщение заявителя через Telegram', 'Получено сообщение от привязанного Telegram-аккаунта')
    db.commit()
    db.refresh(item)
    return {'ok': True, 'id': item.id, 'created_at': iso(item.created_at)}


@app.post('/api/v1/reports/{public_code}/attachments')
async def public_upload_attachment(
    public_code:str,
    upload_token:str=Query(...),
    file:UploadFile=File(...),
    db:Session=Depends(get_db),
):
    report=find_report(db,public_code)
    expected=public_upload_token(public_code)
    if not hmac.compare_digest(upload_token,expected):
        raise HTTPException(403,'Недействительный ключ загрузки файлов')

    allowed={
        'image/jpeg','image/png','image/webp',
        'application/pdf','application/msword',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'video/mp4','video/webm',
    }
    public_count = db.scalar(
        select(func.count()).select_from(Attachment).where(
            Attachment.report_id == report.id,
            Attachment.uploaded_by == 'public',
        )
    ) or 0
    if public_count >= MAX_PUBLIC_ATTACHMENTS:
        raise HTTPException(413, f'Можно прикрепить не более {MAX_PUBLIC_ATTACHMENTS} файлов')

    public_total = db.scalar(
        select(func.coalesce(func.sum(Attachment.size), 0)).where(
            Attachment.report_id == report.id,
            Attachment.uploaded_by == 'public',
        )
    ) or 0
    claimed_type=(file.content_type or '').lower().split(';',1)[0].strip()
    limit=settings.max_upload_mb*1024*1024
    data=await file.read(limit+1)
    content_type=validate_upload(data, claimed_type, limit)
    if public_total + len(data) > MAX_PUBLIC_ATTACHMENT_TOTAL_BYTES:
        raise HTTPException(413, 'Общий размер вложений не должен превышать 50 МБ')

    original_name=Path(file.filename or 'evidence').name[:255] or 'evidence'
    suffix=Path(original_name).suffix.lower()[:10]
    stored=f'{uuid.uuid4().hex}{suffix}'
    await asyncio.to_thread(_supabase_upload,data,stored,content_type)
    try:
        attachment=Attachment(
            report_id=report.id,original_name=original_name,stored_name=stored,
            content_type=content_type,size=len(data),uploaded_by='public',
        )
        db.add(attachment)
        audit(db,report,'public','Доказательство',f'Загружен файл: {original_name}')
        db.commit()
        db.refresh(attachment)
    except Exception:
        db.rollback()
        try:
            supabase_url,service_key,bucket=_supabase_storage_config()
            delete_request=urllib.request.Request(
                _storage_object_url(supabase_url,bucket,stored),
                headers={'apikey':service_key,'Authorization':f'Bearer {service_key}'},
                method='DELETE',
            )
            await asyncio.to_thread(lambda: urllib.request.urlopen(delete_request,timeout=30).read())
        except Exception:
            pass
        raise
    return {'id':attachment.id,'name':attachment.original_name,'size':attachment.size,'content_type':attachment.content_type}


@app.get('/api/v1/admin/stats')
def stats(user:AdminUser=Depends(require_roles('viewer')),db:Session=Depends(get_db)):
    total=db.scalar(select(func.count()).select_from(Report).where(Report.archived_at.is_(None))) or 0
    statuses={s.value:db.scalar(select(func.count()).select_from(Report).where(Report.status==s, Report.archived_at.is_(None))) or 0 for s in Status}
    overdue=db.scalar(select(func.count()).select_from(Report).where(Report.due_at<now(),Report.status!=Status.closed,Report.archived_at.is_(None))) or 0
    return {'total':total,'statuses':statuses,'overdue':overdue}
@app.get('/api/v1/admin/reports')
def reports(status:str|None=None,category:str|None=None,region:str|None=None,search:str|None=Query(default=None,max_length=100),assigned_staff_id:str|None=None,priority:str|None=None,limit:int=Query(100,ge=1,le=200),offset:int=Query(0,ge=0),user:AdminUser=Depends(require_roles('viewer')),db:Session=Depends(get_db)):
    q=select(Report).where(Report.archived_at.is_(None))
    if status:
        try:q=q.where(Report.status==Status(status))
        except ValueError:raise HTTPException(400,'Неизвестный статус')
    if category:q=q.where(Report.category==category)
    if region:q=q.where(Report.region.ilike(f'%{region}%'))
    if assigned_staff_id:q=q.where(Report.assigned_staff_id==assigned_staff_id)
    if priority:q=q.where(Report.priority==priority)
    if search:q=q.where(Report.public_code.ilike(f'%{search}%')|Report.description.ilike(f'%{search}%')|Report.district.ilike(f'%{search}%'))
    total=db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows=db.scalars(q.order_by(Report.created_at.desc()).offset(offset).limit(limit)).all()
    staff={s.id:s.full_name for s in db.scalars(select(Staff)).all()}
    items=[]
    for r in rows:
        d=report_dict(r);d['assigned_staff_name']=staff.get(r.assigned_staff_id);items.append(d)
    return {'items':items,'total':total,'limit':limit,'offset':offset}
@app.get('/api/v1/admin/reports/deletion-summary')
def report_deletion_summary(
    user: AdminUser = Depends(require_roles('superadmin')),
    db: Session = Depends(get_db),
):
    """Counts all reports, including archived ones, for the irreversible-delete dialog."""
    total = db.scalar(select(func.count()).select_from(Report)) or 0
    archived = db.scalar(
        select(func.count()).select_from(Report).where(Report.archived_at.is_not(None))
    ) or 0
    attachments = db.scalar(select(func.count()).select_from(Attachment)) or 0
    return {
        'total_reports': total,
        'active_reports': total - archived,
        'archived_reports': archived,
        'attachments': attachments,
    }


def _report_ids_query(report_id: str | None):
    query = select(Report.id)
    if report_id is not None:
        query = query.where(Report.id == report_id)
    return query


def _delete_report_database_rows(db: Session, report_id: str | None = None) -> int:
    """Delete report-linked rows explicitly, but preserve users and staff."""
    report_ids = _report_ids_query(report_id)

    # Explicit deletion keeps this safe even if an older database constraint was
    # created without ON DELETE CASCADE. The Telegram ownership mapping is a
    # small auxiliary table created by startup() and is removed separately.
    for model in (
        ApplicantMessage,
        ApplicantUpdate,
        InteragencyTransfer,
        InternalNote,
        AuditEvent,
        Attachment,
    ):
        db.execute(delete(model).where(model.report_id.in_(report_ids)))

    if report_id is None:
        db.execute(text(
            'DELETE FROM report_telegram_owners '
            'WHERE report_id IN (SELECT id FROM reports)'
        ))
        result = db.execute(delete(Report))
    else:
        db.execute(
            text('DELETE FROM report_telegram_owners WHERE report_id = :report_id'),
            {'report_id': report_id},
        )
        result = db.execute(delete(Report).where(Report.id == report_id))

    return int(result.rowcount or 0)


@app.delete('/api/v1/admin/reports/{code}')
async def delete_single_report(
    code: str,
    p: dict,
    user: AdminUser = Depends(require_roles('superadmin')),
    db: Session = Depends(get_db),
):
    """Permanently delete one report and all data/files linked to it."""
    if p.get('confirmed') is not True:
        raise HTTPException(400, 'Удаление не подтверждено')

    report = find_report(db, code)
    stored_names = db.scalars(
        select(Attachment.stored_name).where(Attachment.report_id == report.id)
    ).all()

    # Remove external file objects first. If Storage is unavailable, the database
    # record remains intact and the superadmin can safely retry the operation.
    await _delete_supabase_objects(stored_names)

    try:
        deleted = _delete_report_database_rows(db, report.id)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            500,
            'Файлы обработаны, но удалить запись из базы не удалось. '
            'Обратитесь к администратору базы данных.',
        ) from exc

    return {
        'ok': True,
        'deleted': deleted,
        'public_code': code,
        'message': f'Обращение {code} и связанные с ним данные удалены.',
    }


@app.delete('/api/v1/admin/reports')
async def delete_all_reports(
    p: dict,
    user: AdminUser = Depends(require_roles('superadmin')),
    db: Session = Depends(get_db),
):
    """Permanently delete every report (active and archived), but not users/staff."""
    if p.get('confirmed') is not True:
        raise HTTPException(400, 'Полная очистка не подтверждена')

    total = db.scalar(select(func.count()).select_from(Report)) or 0
    if total == 0:
        return {'ok': True, 'deleted': 0, 'message': 'В базе уже нет обращений.'}

    stored_names = db.scalars(select(Attachment.stored_name)).all()
    await _delete_supabase_objects(stored_names)

    try:
        deleted = _delete_report_database_rows(db)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            500,
            'Файлы обработаны, но очистить записи базы не удалось. '
            'Обратитесь к администратору базы данных.',
        ) from exc

    return {
        'ok': True,
        'deleted': deleted,
        'attachments_processed': len(stored_names),
        'message': f'Удалено обращений: {deleted}. Связанные сообщения, история, передачи и вложения удалены.',
    }


@app.get('/api/v1/admin/reports/{code}')
def detail(code:str,user:AdminUser=Depends(require_roles('viewer')),db:Session=Depends(get_db)):
    r=find_report(db,code);d=report_dict(r,True)
    s=db.get(Staff,r.assigned_staff_id) if r.assigned_staff_id else None;d['assigned_staff_name']=s.full_name if s else None
    d['notes']=[{'author':n.author,'body':n.body,'created_at':iso(n.created_at)} for n in db.scalars(select(InternalNote).where(InternalNote.report_id==r.id).order_by(InternalNote.created_at.desc())).all()]
    d['history']=[{'actor':e.actor,'action':e.action,'details':e.details,'created_at':iso(e.created_at)} for e in db.scalars(select(AuditEvent).where(AuditEvent.report_id==r.id).order_by(AuditEvent.created_at.desc())).all()]
    d['attachments']=[{'id':a.id,'name':a.original_name,'size':a.size,'content_type':a.content_type,'created_at':iso(a.created_at)} for a in db.scalars(select(Attachment).where(Attachment.report_id==r.id).order_by(Attachment.created_at.desc())).all()]
    transfers=db.scalars(select(InteragencyTransfer).where(InteragencyTransfer.report_id==r.id).order_by(InteragencyTransfer.created_at.desc())).all()
    d['transfer_history']=[transfer_dict(t) for t in transfers]
    d['transfers']=d['transfer_history']
    return d
@app.patch('/api/v1/admin/reports/{code}/status')
def change_status(code: str, p: StatusUpdate, user: AdminUser = Depends(require_roles('operator')), db: Session = Depends(get_db)):
    r = find_report(db, code)
    if p.status == 'closed':
        final_exists = db.scalar(
            select(ApplicantUpdate.id).where(
                ApplicantUpdate.report_id == r.id,
                ApplicantUpdate.update_type == 'final',
                ApplicantUpdate.is_published == True,  # noqa: E712
            ).limit(1)
        )
        if not final_exists:
            raise HTTPException(
                409,
                'Нельзя закрыть обращение: сначала опубликуйте заявителю итоговый ответ.',
            )

    old = r.status.value
    r.status = Status(p.status)
    r.updated_at = now()
    audit(db, r, user.username, 'Изменение статуса', f'{old} → {p.status}')
    db.commit()
    return {'public_code': code, 'status': r.status.value}
@app.patch('/api/v1/admin/reports/{code}/workflow')
def workflow(code:str,p:dict,user:AdminUser=Depends(require_roles('manager')),db:Session=Depends(get_db)):
    r=find_report(db,code)
    priority=p.get('priority',r.priority)
    if priority not in ALLOWED_PRIORITIES:raise HTTPException(400,'Некорректный приоритет')
    r.priority=priority
    due=p.get('due_at')
    if due:
        try:r.due_at=datetime.fromisoformat(due.replace('Z','+00:00'))
        except Exception:raise HTTPException(400,'Некорректная дата срока')
    elif 'due_at' in p:r.due_at=None
    audit(db,r,user.username,'Изменение контроля',f'Приоритет: {priority}; срок: {iso(r.due_at)}');db.commit();return {'ok':True}
@app.get('/api/v1/admin/staff')
def staff_list(user:AdminUser=Depends(require_roles('viewer')),db:Session=Depends(get_db)):
    # Return only active staff in the management list and assignment selectors.
    # Inactive rows remain in the database so historical report assignments survive.
    rows=db.scalars(
        select(Staff)
        .where(Staff.active.is_(True))
        .order_by(Staff.full_name)
    ).all()
    return [
        {'id':s.id,'full_name':s.full_name,'position':s.position,
         'department':s.department,'active':s.active}
        for s in rows
    ]
@app.post('/api/v1/admin/staff')
def staff_create(p:StaffCreate,user:AdminUser=Depends(require_roles('manager')),db:Session=Depends(get_db)):
    s=Staff(**p.model_dump());db.add(s);db.commit();db.refresh(s);return {'id':s.id,'full_name':s.full_name,'position':s.position,'department':s.department,'active':s.active}
@app.delete('/api/v1/admin/staff/{staff_id}')
def staff_deactivate(staff_id:str,user:AdminUser=Depends(require_roles('manager')),db:Session=Depends(get_db)):
    s=db.get(Staff,staff_id)
    if not s:
        raise HTTPException(404,'Исполнитель не найден')
    if not s.active:
        return {'ok':True,'active':False,'message':'Исполнитель уже деактивирован'}
    # Soft-deactivation preserves historical assignments and report records.
    s.active=False
    db.commit()
    return {'ok':True,'active':False,'message':'Исполнитель деактивирован'}
@app.patch('/api/v1/admin/reports/{code}/assignment')
def assign(code:str,p:AssignmentUpdate,user:AdminUser=Depends(require_roles('manager')),db:Session=Depends(get_db)):
    r=find_report(db,code)
    if p.staff_id:
        s=db.get(Staff,p.staff_id)
        if not s or not s.active:raise HTTPException(400,'Сотрудник не найден или неактивен')
        r.assigned_staff_id=s.id;desc=f'Назначен исполнитель: {s.full_name}'
    else:r.assigned_staff_id=None;desc='Ответственный сотрудник снят'
    audit(db,r,user.username,'Назначение исполнителя',desc);db.commit();return {'assigned_staff_id':r.assigned_staff_id}
@app.post('/api/v1/admin/reports/{code}/updates', status_code=201)
def add_applicant_update(
    code: str,
    p: ApplicantUpdateCreate,
    user: AdminUser = Depends(require_roles('operator')),
    db: Session = Depends(get_db),
):
    report = find_report(db, code)
    message = p.message.strip()
    if len(message) < 3:
        raise HTTPException(400, 'Сообщение должно содержать не менее 3 символов')

    # Оператор может публиковать ход работы. Итоговый ответ — полномочие руководителя.
    if p.update_type == 'final' and ROLES.get(user.role, 0) < ROLES['manager']:
        raise HTTPException(403, 'Публиковать итоговый ответ может руководитель или администратор')

    if p.update_type == 'final':
        existing_final = db.scalar(
            select(ApplicantUpdate.id).where(
                ApplicantUpdate.report_id == report.id,
                ApplicantUpdate.update_type == 'final',
                ApplicantUpdate.is_published == True,  # noqa: E712
            ).limit(1)
        )
        if existing_final:
            raise HTTPException(
                409,
                'Опубликованный итоговый ответ уже существует. Снимите его с публикации перед заменой.',
            )

    update = ApplicantUpdate(
        report_id=report.id,
        update_type=p.update_type,
        message=message,
        author=user.username,
        is_published=True,
    )
    db.add(update)
    report.updated_at = now()
    audit(
        db,
        report,
        user.username,
        'Публикация ответа заявителю' if p.update_type == 'final' else 'Обновление для заявителя',
        f'Тип: {p.update_type}; опубликовано',
    )
    db.commit()
    db.refresh(update)
    return {
        'id': update.id,
        'update_type': update.update_type,
        'message': update.message,
        'is_published': update.is_published,
        'created_at': iso(update.created_at),
    }


@app.patch('/api/v1/admin/reports/{code}/updates/{update_id}/publish')
def publish_applicant_update(
    code: str,
    update_id: str,
    p: ApplicantUpdatePublish,
    user: AdminUser = Depends(require_roles('manager')),
    db: Session = Depends(get_db),
):
    report = find_report(db, code)
    update = db.scalar(
        select(ApplicantUpdate).where(
            ApplicantUpdate.id == update_id,
            ApplicantUpdate.report_id == report.id,
        )
    )
    if not update:
        raise HTTPException(404, 'Обновление не найдено')

    if not p.is_published and update.update_type == 'final' and report.status == Status.closed:
        raise HTTPException(
            409,
            'Нельзя скрыть итоговый ответ, пока обращение закрыто. Сначала измените статус обращения.',
        )

    update.is_published = p.is_published
    report.updated_at = now()
    audit(
        db,
        report,
        user.username,
        'Изменение публикации ответа',
        f'{update.update_type}: {"опубликовано" if p.is_published else "снято с публикации"}',
    )
    db.commit()
    return {'ok': True, 'id': update.id, 'is_published': update.is_published}


@app.get('/api/v1/admin/reports/{code}/messages')
def admin_applicant_messages(code: str, user: AdminUser = Depends(require_roles('viewer')), db: Session = Depends(get_db)):
    report = find_report(db, code)
    rows = db.scalars(select(ApplicantMessage).where(ApplicantMessage.report_id == report.id).order_by(ApplicantMessage.created_at.asc())).all()
    for row in rows:
        if row.sender_type == 'applicant' and row.read_by_staff_at is None: row.read_by_staff_at = now()
    db.commit()
    return {'messages':[{'id':m.id,'sender_type':m.sender_type,'message':m.body,'author':m.author if m.sender_type=='staff' else 'Заявитель','created_at':iso(m.created_at)} for m in rows]}

@app.post('/api/v1/admin/reports/{code}/messages', status_code=201)
def admin_send_applicant_message(code: str, p: ApplicantMessageCreate, user: AdminUser = Depends(require_roles('operator')), db: Session = Depends(get_db)):
    report = find_report(db, code); body = p.message.strip()
    if len(body) < 2: raise HTTPException(400, 'Сообщение слишком короткое')
    if report.archived_at is not None: raise HTTPException(409, 'Нельзя отправлять сообщения по архивному обращению')
    item = ApplicantMessage(report_id=report.id, sender_type='staff', body=body, author=user.username)
    db.add(item); report.updated_at = now(); audit(db, report, user.username, 'Сообщение заявителю', 'Отправлено сообщение в двусторонней переписке')
    db.commit(); db.refresh(item)
    return {'ok':True,'id':item.id,'created_at':iso(item.created_at)}

@app.post('/api/v1/admin/reports/archive-existing')
def archive_existing_reports(user: AdminUser = Depends(require_roles('superadmin')), db: Session = Depends(get_db)):
    # Explicit, reversible archive operation. Never deletes reports or attachments.
    rows = db.scalars(select(Report).where(Report.archived_at.is_(None))).all()
    stamp = now()
    for report in rows:
        report.archived_at = stamp
        audit(db, report, user.username, 'Архивирование', 'Обращение перенесено в архив для начала нового рабочего периода')
    db.commit()
    return {'archived':len(rows),'archived_at':iso(stamp),'message':'Обращения архивированы, данные и вложения сохранены.'}

@app.post('/api/v1/admin/reports/restore-archive')
def restore_archived_reports(user: AdminUser = Depends(require_roles('superadmin')), db: Session = Depends(get_db)):
    rows = db.scalars(select(Report).where(Report.archived_at.is_not(None))).all()
    for report in rows:
        report.archived_at = None
        audit(db, report, user.username, 'Восстановление из архива', 'Обращение возвращено в активный список')
    db.commit()
    return {'restored':len(rows),'message':'Архивированные обращения восстановлены.'}

@app.post('/api/v1/admin/reports/{code}/notes')
def add_note(code:str,p:dict,user:AdminUser=Depends(require_roles('operator')),db:Session=Depends(get_db)):
    body=str(p.get('body','')).strip()
    if not body or len(body)>5000:raise HTTPException(400,'Заметка должна содержать 1–5000 символов')
    r=find_report(db,code);db.add(InternalNote(report_id=r.id,author=user.username,body=body));audit(db,r,user.username,'Внутренняя заметка','Добавлена внутренняя заметка');db.commit();return {'ok':True}
def _supabase_storage_config():
    supabase_url = os.getenv('SUPABASE_URL', '').strip().rstrip('/')
    service_key = os.getenv('SUPABASE_SERVICE_ROLE_KEY', '').strip()
    bucket = os.getenv('SUPABASE_BUCKET', 'eldik-uploads').strip()
    if not supabase_url or not service_key:
        raise HTTPException(503, 'Supabase Storage не настроен: проверьте SUPABASE_URL и SUPABASE_SERVICE_ROLE_KEY')
    return supabase_url, service_key, bucket


def _storage_object_url(supabase_url: str, bucket: str, stored_name: str) -> str:
    safe_bucket = quote(bucket, safe='')
    safe_path = '/'.join(quote(part, safe='') for part in stored_name.split('/'))
    return f'{supabase_url}/storage/v1/object/{safe_bucket}/{safe_path}'



def _delete_supabase_object_sync(
    supabase_url: str,
    service_key: str,
    bucket: str,
    stored_name: str,
) -> None:
    request = urllib.request.Request(
        _storage_object_url(supabase_url, bucket, stored_name),
        headers={'apikey': service_key, 'Authorization': f'Bearer {service_key}'},
        method='DELETE',
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            response.read()
    except urllib.error.HTTPError as exc:
        # An already-missing object is treated as successfully cleaned up.
        if exc.code == 404:
            return
        details = exc.read().decode('utf-8', errors='replace')[:500]
        raise RuntimeError(f'Storage вернул HTTP {exc.code}: {details}') from exc
    except Exception as exc:
        raise RuntimeError(f'Не удалось связаться с Supabase Storage: {str(exc)[:250]}') from exc


async def _delete_supabase_objects(stored_names: list[str]) -> int:
    """Delete attached objects from Supabase in small concurrent batches."""
    unique_names = list(dict.fromkeys(name for name in stored_names if name))
    if not unique_names:
        return 0

    supabase_url, service_key, bucket = _supabase_storage_config()
    failures: list[tuple[str, str]] = []

    for offset in range(0, len(unique_names), 8):
        batch = unique_names[offset:offset + 8]
        results = await asyncio.gather(*[
            asyncio.to_thread(
                _delete_supabase_object_sync,
                supabase_url,
                service_key,
                bucket,
                name,
            )
            for name in batch
        ], return_exceptions=True)
        for name, result in zip(batch, results):
            if isinstance(result, BaseException):
                failures.append((name, str(result)))

    if failures:
        first_name, first_error = failures[0]
        raise HTTPException(
            502,
            f'Не удалось удалить {len(failures)} из {len(unique_names)} файлов из хранилища '
            f'(пример: {first_name}). Обращения в базе не удалены; повторите операцию. '
            f'Причина: {first_error[:250]}',
        )
    return len(unique_names)


def _supabase_upload(data: bytes, stored_name: str, content_type: str) -> None:
    supabase_url, service_key, bucket = _supabase_storage_config()
    request = urllib.request.Request(
        _storage_object_url(supabase_url, bucket, stored_name),
        data=data,
        headers={
            'apikey': service_key,
            'Authorization': f'Bearer {service_key}',
            'Content-Type': content_type or 'application/octet-stream',
            'x-upsert': 'false',
        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            response.read()
    except urllib.error.HTTPError as exc:
        details = exc.read().decode('utf-8', errors='replace')[:1000]
        raise HTTPException(502, f'Ошибка Supabase Storage при загрузке: {details}') from exc
    except Exception as exc:
        raise HTTPException(502, f'Не удалось связаться с Supabase Storage: {str(exc)[:300]}') from exc


def _supabase_download(stored_name: str) -> bytes:
    supabase_url, service_key, bucket = _supabase_storage_config()
    request = urllib.request.Request(
        _storage_object_url(supabase_url, bucket, stored_name),
        headers={
            'apikey': service_key,
            'Authorization': f'Bearer {service_key}',
        },
        method='GET',
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise HTTPException(404, 'Файл отсутствует в Supabase Storage') from exc
        details = exc.read().decode('utf-8', errors='replace')[:1000]
        raise HTTPException(502, f'Ошибка Supabase Storage при скачивании: {details}') from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f'Не удалось связаться с Supabase Storage: {str(exc)[:300]}') from exc


@app.post('/api/v1/admin/reports/{code}/attachments')
async def upload_attachment(code:str,file:UploadFile=File(...),user:AdminUser=Depends(require_roles('operator')),db:Session=Depends(get_db)):
    r=find_report(db,code)
    claimed_type=(file.content_type or '').lower().split(';',1)[0].strip()
    data=await file.read(settings.max_upload_mb*1024*1024+1)
    detected_type=validate_upload(data, claimed_type, settings.max_upload_mb*1024*1024)
    original_name=Path(file.filename or 'file').name[:255]
    stored=f'{uuid.uuid4().hex}{Path(original_name).suffix.lower()[:10]}'
    await asyncio.to_thread(_supabase_upload, data, stored, file.content_type or 'application/octet-stream')
    try:
        a=Attachment(report_id=r.id,original_name=original_name,stored_name=stored,content_type=detected_type,size=len(data),uploaded_by=user.username)
        db.add(a)
        audit(db,r,user.username,'Вложение',f'Загружен файл: {a.original_name}')
        db.commit()
        db.refresh(a)
    except Exception:
        db.rollback()
        # Do not leave an orphaned object if the database write fails.
        try:
            supabase_url, service_key, bucket = _supabase_storage_config()
            delete_request = urllib.request.Request(
                _storage_object_url(supabase_url, bucket, stored),
                headers={'apikey': service_key, 'Authorization': f'Bearer {service_key}'},
                method='DELETE',
            )
            await asyncio.to_thread(lambda: urllib.request.urlopen(delete_request, timeout=30).read())
        except Exception:
            pass
        raise
    return {'id':a.id,'name':a.original_name}


@app.get('/api/v1/admin/attachments/{attachment_id}')
async def download_attachment(attachment_id:str,user:AdminUser=Depends(require_roles('viewer')),db:Session=Depends(get_db)):
    a=db.get(Attachment,attachment_id)
    if not a:
        raise HTTPException(404,'Файл не найден')
    data=await asyncio.to_thread(_supabase_download, a.stored_name)
    return Response(
        content=data,
        media_type=a.content_type or 'application/octet-stream',
        headers={'Content-Disposition': f'attachment; filename="{quote(a.original_name)}"'}
    )
@app.delete('/api/v1/admin/attachments/{attachment_id}')
async def delete_attachment(
    attachment_id: str,
    user: AdminUser = Depends(require_roles('operator')),
    db: Session = Depends(get_db),
):
    attachment = db.get(Attachment, attachment_id)
    if not attachment:
        raise HTTPException(404, 'Файл не найден')
    report = db.get(Report, attachment.report_id)
    if not report:
        raise HTTPException(404, 'Обращение, к которому прикреплён файл, не найдено')

    supabase_url, service_key, bucket = _supabase_storage_config()
    request = urllib.request.Request(
        _storage_object_url(supabase_url, bucket, attachment.stored_name),
        headers={'apikey': service_key, 'Authorization': f'Bearer {service_key}'},
        method='DELETE',
    )
    try:
        await asyncio.to_thread(lambda: urllib.request.urlopen(request, timeout=60).read())
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            details = exc.read().decode('utf-8', errors='replace')[:1000]
            raise HTTPException(502, f'Ошибка Supabase Storage при удалении: {details}') from exc
    except Exception as exc:
        raise HTTPException(502, f'Не удалось удалить файл из Supabase Storage: {str(exc)[:300]}') from exc

    original_name = attachment.original_name
    try:
        audit(db, report, user.username, 'Удаление вложения', f'Удалён файл: {original_name}')
        db.delete(attachment)
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(500, 'Объект удалён из хранилища, но запись базы не обновлена. Обратитесь к администратору.') from exc
    return {'ok': True, 'message': 'Файл удалён'}



# -------------------- Межведомственная маршрутизация --------------------
# Единственные доступные получатели новых передач: ГУУР и СВР.
TRANSFER_TYPES={"execution","review","assistance","joint","information"}
TRANSFER_STATUSES={"pending","accepted","rejected","completed"}

@app.post('/api/v1/admin/reports/{code}/transfers', status_code=201)
def create_transfer(code:str,p:dict,user:AdminUser=Depends(require_roles('manager')),db:Session=Depends(get_db)):
    report=find_report(db,code)

    # The admin panel sends to_department/destination_department and due_at.
    recipient=str(p.get('recipient_department') or p.get('to_department') or p.get('destination_department') or '').strip()
    if not recipient or len(recipient)>160:
        raise HTTPException(400,'Укажите корректное подразделение-получателя')
    selected_department = str(p.get('department_code') or '').strip()
    if recipient not in ALLOWED_RECIPIENTS:
        raise HTTPException(400,'Доступные подразделения-получатели: ГУУР и СВР')
    if selected_department and selected_department not in ALLOWED_RECIPIENTS:
        raise HTTPException(400,'Передачи разрешено направлять только в ГУУР или СВР')
    if selected_department and selected_department != recipient:
        raise HTTPException(400,'Код подразделения не совпадает с выбранным получателем')

    transfer_type=str(p.get('transfer_type','review'))
    if transfer_type not in TRANSFER_TYPES:
        raise HTTPException(400,'Некорректный тип передачи')

    reason=str(p.get('reason','')).strip()
    legal_basis=str(p.get('legal_basis') or reason).strip()
    if len(reason)<5 or len(reason)>5000:
        raise HTTPException(400,'Основание передачи должно содержать 5–5000 символов')
    if len(legal_basis)<5 or len(legal_basis)>5000:
        raise HTTPException(400,'Укажите правовое основание передачи (5–5000 символов)')

    deadline_value=p.get('deadline') or p.get('due_at')
    deadline=None
    if deadline_value:
        try:
            deadline=datetime.fromisoformat(str(deadline_value).replace('Z','+00:00'))
            if deadline.tzinfo is None:
                deadline=deadline.replace(tzinfo=timezone.utc)
        except Exception:
            raise HTTPException(400,'Некорректная дата срока')
        if deadline < now()-timedelta(minutes=1):
            raise HTTPException(400,'Срок передачи не может быть в прошлом')

    priority=str(p.get('priority','normal'))
    if priority not in ALLOWED_PRIORITIES:
        raise HTTPException(400,'Некорректный приоритет')

    staff_id=p.get('to_staff_id') or p.get('destination_staff_id')
    recipient_person=str(p.get('recipient_person') or '').strip()
    staff_obj=None
    if staff_id:
        staff_obj=db.get(Staff,str(staff_id))
        if not staff_obj or not staff_obj.active:
            raise HTTPException(400,'Сотрудник-получатель не найден или неактивен')
        recipient_person=staff_obj.full_name

    receiving_unit=str(p.get('receiving_unit') or '').strip()
    if len(receiving_unit)>160:
        raise HTTPException(400,'Название внутреннего подразделения не должно превышать 160 символов')

    transfer=InteragencyTransfer(
        report_id=report.id,
        recipient_department=recipient,
        recipient_person=recipient_person[:160],
        recipient_staff_id=staff_obj.id if staff_obj else None,
        receiving_unit=receiving_unit,
        transfer_type=transfer_type,
        legal_basis=legal_basis,
        reason=reason,
        priority=priority,
        deadline=deadline,
        created_by=user.username,
        status='pending'
    )
    db.add(transfer)
    audit(db,report,user.username,'Межведомственная передача',
          f'{recipient}; тип: {transfer_type}; срок: {iso(deadline)}')
    db.commit()
    db.refresh(transfer)
    return transfer_dict(transfer)

@app.get('/api/v1/admin/reports/{code}/transfers')
def list_transfers(code:str,user:AdminUser=Depends(require_roles('viewer')),db:Session=Depends(get_db)):
    report=find_report(db,code)
    rows=db.scalars(select(InteragencyTransfer).where(
        InteragencyTransfer.report_id==report.id
    ).order_by(InteragencyTransfer.created_at.desc())).all()
    return [transfer_dict(x) for x in rows]

def _set_transfer_decision(transfer_id:str,decision:str,user:AdminUser,db:Session):
    transfer=db.get(InteragencyTransfer,transfer_id)
    if not transfer:
        raise HTTPException(404,'Передача не найдена')
    if transfer.status!='pending':
        raise HTTPException(409,'Решение по этой передаче уже принято')
    transfer.status=decision
    transfer.updated_at=now()
    report=db.get(Report,transfer.report_id)
    label='Приём межведомственной передачи подтверждён' if decision=='accepted' else 'Межведомственная передача отклонена'
    audit(db,report,user.username,label,transfer.recipient_department)
    db.commit()
    db.refresh(transfer)
    return transfer_dict(transfer)

@app.post('/api/v1/admin/transfers/{transfer_id}/accept')
def accept_transfer(transfer_id:str,user:AdminUser=Depends(require_roles('manager')),db:Session=Depends(get_db)):
    return _set_transfer_decision(transfer_id,'accepted',user,db)

@app.post('/api/v1/admin/transfers/{transfer_id}/reject')
def reject_transfer(transfer_id:str,user:AdminUser=Depends(require_roles('manager')),db:Session=Depends(get_db)):
    return _set_transfer_decision(transfer_id,'rejected',user,db)

@app.patch('/api/v1/admin/transfers/{transfer_id}')
def update_transfer(transfer_id:str,p:dict,user:AdminUser=Depends(require_roles('manager')),db:Session=Depends(get_db)):
    transfer=db.get(InteragencyTransfer,transfer_id)
    if not transfer:
        raise HTTPException(404,'Передача не найдена')
    status=str(p.get('status',transfer.status))
    if status not in TRANSFER_STATUSES:
        raise HTTPException(400,'Некорректный статус передачи')
    comment=str(p.get('comment','')).strip()
    if len(comment)>2000:
        raise HTTPException(400,'Комментарий слишком длинный')
    transfer.status=status
    if comment:
        transfer.last_comment=comment
    transfer.updated_at=now()
    report=db.get(Report,transfer.report_id)
    audit(db,report,user.username,'Изменение статуса передачи',
          f'{transfer.recipient_department}: {status}; {comment}')
    db.commit()
    db.refresh(transfer)
    return transfer_dict(transfer)

def transfer_dict(t):
    return {
        'id':t.id,
        'report_id':t.report_id,
        'recipient_department':t.recipient_department,
        'to_department':t.recipient_department,
        'destination_department':t.recipient_department,
        'recipient_person':t.recipient_person,
        'to_staff_name':t.recipient_person or None,
        'destination_staff_name':t.recipient_person or None,
        'to_staff_id':t.recipient_staff_id,
        'destination_staff_id':t.recipient_staff_id,
        'transfer_type':t.transfer_type,
        'legal_basis':t.legal_basis,
        'reason':t.reason,
        'priority':t.priority,
        'deadline':iso(t.deadline),
        'due_at':iso(t.deadline),
        'receiving_unit':t.receiving_unit or '',
        'recipient_staff_id':t.recipient_staff_id,
        'status':t.status,
        'created_by':t.created_by,
        'last_comment':t.last_comment,
        'response_note':t.last_comment,
        'created_at':iso(t.created_at),
        'updated_at':iso(t.updated_at),
        'is_overdue': bool(as_utc(t.deadline) and as_utc(t.deadline) < now() and t.status in ACTIVE_TRANSFER_STATUSES),
        'is_urgent': t.priority in ('high', 'critical'),
    }

# -------------------- Изолированный кабинет принимающего подразделения --------------------
def _ensure_department_user(user: AdminUser) -> str:
    department = (user.department_code or '').strip()
    if user.role != 'department_user' or department not in ALLOWED_RECIPIENTS:
        raise HTTPException(403, 'Кабинет доступен только сотрудникам подразделений ГУУР и СВР')
    return department


def department_transfer_or_404(transfer_id: str, user: AdminUser, db: Session):
    department = _ensure_department_user(user)
    transfer = db.scalar(select(InteragencyTransfer).where(
        InteragencyTransfer.id == transfer_id,
        InteragencyTransfer.recipient_department == department,
    ))
    if not transfer:
        raise HTTPException(404, 'Передача не найдена или не принадлежит вашему подразделению')
    return transfer


@app.get('/api/v1/department/me')
def department_me(user: AdminUser = Depends(require_roles('department_user'))):
    department = _ensure_department_user(user)
    return {
        'username': user.username,
        'full_name': user.full_name,
        'department': department,
        'department_label': department,
        'role': user.role,
        'permissions': {
            'view_transfers': True,
            'accept_transfers': True,
            'reject_transfers': True,
            'assign_staff': True,
            'internal_notes': True,
            'reply_to_applicant': True,
            'complete_transfer': True,
            'upload_attachments': True,
        },
    }


@app.get('/api/v1/department/dashboard')
def department_dashboard(
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    """Сводные показатели только по передачам текущего подразделения."""
    department = _ensure_department_user(user)
    base = select(InteragencyTransfer).join(
        Report, Report.id == InteragencyTransfer.report_id
    ).where(
        InteragencyTransfer.recipient_department == department,
        Report.archived_at.is_(None),
    )
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    counts = {}
    for transfer_status in TRANSFER_STATUSES:
        counts[transfer_status] = db.scalar(
            select(func.count()).select_from(InteragencyTransfer).join(
                Report, Report.id == InteragencyTransfer.report_id
            ).where(
                InteragencyTransfer.recipient_department == department,
                InteragencyTransfer.status == transfer_status,
                Report.archived_at.is_(None),
            )
        ) or 0

    current_time = now()
    overdue = db.scalar(
        select(func.count()).select_from(InteragencyTransfer).join(
            Report, Report.id == InteragencyTransfer.report_id
        ).where(
            InteragencyTransfer.recipient_department == department,
            InteragencyTransfer.status.in_(ACTIVE_TRANSFER_STATUSES),
            InteragencyTransfer.deadline.is_not(None),
            InteragencyTransfer.deadline < current_time,
            Report.archived_at.is_(None),
        )
    ) or 0
    due_soon = db.scalar(
        select(func.count()).select_from(InteragencyTransfer).join(
            Report, Report.id == InteragencyTransfer.report_id
        ).where(
            InteragencyTransfer.recipient_department == department,
            InteragencyTransfer.status.in_(ACTIVE_TRANSFER_STATUSES),
            InteragencyTransfer.deadline >= current_time,
            InteragencyTransfer.deadline <= current_time + timedelta(hours=48),
            Report.archived_at.is_(None),
        )
    ) or 0
    urgent = db.scalar(
        select(func.count()).select_from(InteragencyTransfer).join(
            Report, Report.id == InteragencyTransfer.report_id
        ).where(
            InteragencyTransfer.recipient_department == department,
            InteragencyTransfer.status.in_(ACTIVE_TRANSFER_STATUSES),
            InteragencyTransfer.priority.in_(('high', 'critical')),
            Report.archived_at.is_(None),
        )
    ) or 0
    unread_messages = db.scalar(
        select(func.count(func.distinct(ApplicantMessage.id))).join(
            InteragencyTransfer,
            InteragencyTransfer.report_id == ApplicantMessage.report_id,
        ).join(Report, Report.id == InteragencyTransfer.report_id).where(
            InteragencyTransfer.recipient_department == department,
            ApplicantMessage.sender_type == 'applicant',
            ApplicantMessage.read_by_staff_at.is_(None),
            Report.archived_at.is_(None),
        )
    ) or 0

    return {
        'department': department,
        'total': total,
        'counts': counts,
        'pending': counts.get('pending', 0),
        'accepted': counts.get('accepted', 0),
        'rejected': counts.get('rejected', 0),
        'completed': counts.get('completed', 0),
        'overdue': overdue,
        'due_soon': due_soon,
        'urgent': urgent,
        'unread_messages': unread_messages,
        'generated_at': iso(current_time),
    }


@app.get('/api/v1/department/staff')
def department_staff(
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    department = _ensure_department_user(user)
    rows = db.scalars(
        select(Staff).where(
            Staff.active == True,  # noqa: E712
            Staff.department == department,
        ).order_by(Staff.full_name)
    ).all()
    return [
        {'id': row.id, 'full_name': row.full_name, 'position': row.position,
         'department': row.department, 'active': row.active}
        for row in rows
    ]


@app.get('/api/v1/department/transfers')
def department_transfers(
    status: str | None = None,
    priority: str | None = None,
    search: str | None = Query(default=None, max_length=100),
    overdue: bool = False,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    department = _ensure_department_user(user)
    q = select(InteragencyTransfer).join(
        Report, Report.id == InteragencyTransfer.report_id
    ).where(
        InteragencyTransfer.recipient_department == department,
        Report.archived_at.is_(None),
    )
    if status:
        if status not in TRANSFER_STATUSES:
            raise HTTPException(400, 'Некорректный статус')
        q = q.where(InteragencyTransfer.status == status)
    if priority:
        if priority not in ALLOWED_PRIORITIES:
            raise HTTPException(400, 'Некорректный приоритет')
        q = q.where(InteragencyTransfer.priority == priority)
    if overdue:
        q = q.where(
            InteragencyTransfer.status.in_(ACTIVE_TRANSFER_STATUSES),
            InteragencyTransfer.deadline.is_not(None),
            InteragencyTransfer.deadline < now(),
        )
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.where(or_(
            Report.public_code.ilike(term),
            Report.description.ilike(term),
            Report.category.ilike(term),
            Report.region.ilike(term),
            Report.district.ilike(term),
            InteragencyTransfer.reason.ilike(term),
            InteragencyTransfer.receiving_unit.ilike(term),
            InteragencyTransfer.recipient_person.ilike(term),
        ))

    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(
        q.order_by(
            InteragencyTransfer.deadline.asc().nulls_last(),
            InteragencyTransfer.created_at.desc(),
        ).offset(offset).limit(limit)
    ).all()
    result = []
    for transfer in rows:
        report = db.get(Report, transfer.report_id)
        if report is None:
            continue
        result.append({
            'transfer': transfer_dict(transfer),
            'report': {
                'public_code': report.public_code,
                'status': report.status.value,
                'category': report.category,
                'region': report.region,
                'district': report.district,
                'description': report.description,
                'created_at': iso(report.created_at),
                'priority': report.priority,
                'due_at': iso(report.due_at),
            },
        })
    return {
        'department': department,
        'items': result,
        'total': total,
        'limit': limit,
        'offset': offset,
    }


@app.get('/api/v1/department/transfers/{transfer_id}')
def department_transfer_detail(
    transfer_id: str,
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    transfer = department_transfer_or_404(transfer_id, user, db)
    report = db.get(Report, transfer.report_id)
    if report is None:
        raise HTTPException(404, 'Обращение не найдено')
    attachments = db.scalars(
        select(Attachment).where(Attachment.report_id == report.id)
        .order_by(Attachment.created_at.desc())
    ).all()
    author_prefix = f'[{user.department_code}] '
    notes = db.scalars(
        select(InternalNote).where(
            InternalNote.report_id == report.id,
            InternalNote.author.like(author_prefix + '%'),
        ).order_by(InternalNote.created_at.desc())
    ).all()
    messages = db.scalars(
        select(ApplicantMessage).where(
            ApplicantMessage.report_id == report.id
        ).order_by(ApplicantMessage.created_at.asc())
    ).all()
    return {
        'transfer': transfer_dict(transfer),
        'report': {
            'public_code': report.public_code,
            'status': report.status.value,
            'category': report.category,
            'region': report.region,
            'district': report.district,
            'description': report.description,
            'created_at': iso(report.created_at),
            'priority': report.priority,
            'due_at': iso(report.due_at),
        },
        'attachments': [
            {
                'id': item.id, 'name': item.original_name, 'size': item.size,
                'content_type': item.content_type, 'created_at': iso(item.created_at),
                'url': f'/api/v1/department/attachments/{item.id}',
                'download_url': f'/api/v1/department/attachments/{item.id}',
                'is_image': bool((item.content_type or '').lower().startswith('image/')),
            }
            for item in attachments
        ],
        'notes': [
            {'id': item.id, 'author': item.author, 'body': item.body,
             'created_at': iso(item.created_at)}
            for item in notes
        ],
        'messages': [
            {'id': item.id, 'sender_type': item.sender_type,
             'message': item.body, 'author': item.author,
             'created_at': iso(item.created_at),
             'read_by_staff_at': iso(item.read_by_staff_at),
             'read_by_applicant_at': iso(item.read_by_applicant_at)}
            for item in messages
        ],
    }


@app.patch('/api/v1/department/transfers/{transfer_id}/assignment')
def department_assign_staff(
    transfer_id: str,
    p: dict,
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    transfer = department_transfer_or_404(transfer_id, user, db)
    staff_id = str(p.get('staff_id') or '').strip()
    if not staff_id:
        transfer.recipient_staff_id = None
        transfer.recipient_person = ''
        description = 'Ответственный сотрудник снят'
    else:
        staff_member = db.get(Staff, staff_id)
        if (
            not staff_member
            or not staff_member.active
            or staff_member.department != user.department_code
        ):
            raise HTTPException(400, 'Можно назначить только активного сотрудника своего подразделения')
        transfer.recipient_staff_id = staff_member.id
        transfer.recipient_person = staff_member.full_name
        description = f'Назначен ответственный: {staff_member.full_name}'
    transfer.updated_at = now()
    report = db.get(Report, transfer.report_id)
    audit(db, report, user.username, 'Назначение ответственного в подразделении', description)
    db.commit()
    db.refresh(transfer)
    return transfer_dict(transfer)


@app.post('/api/v1/department/transfers/{transfer_id}/notes', status_code=201)
def department_add_note(
    transfer_id: str,
    p: dict,
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    transfer = department_transfer_or_404(transfer_id, user, db)
    body = str(p.get('body') or '').strip()
    if not body or len(body) > 5000:
        raise HTTPException(400, 'Внутренняя заметка должна содержать 1–5000 символов')
    report = db.get(Report, transfer.report_id)
    author = f'[{user.department_code}] {user.username}'
    note = InternalNote(report_id=report.id, author=author, body=body)
    db.add(note)
    report.updated_at = now()
    audit(db, report, user.username, 'Внутренняя заметка подразделения', user.department_code)
    db.commit()
    db.refresh(note)
    return {'ok': True, 'id': note.id, 'created_at': iso(note.created_at)}


@app.get('/api/v1/department/transfers/{transfer_id}/messages')
def department_messages(
    transfer_id: str,
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    transfer = department_transfer_or_404(transfer_id, user, db)
    rows = db.scalars(
        select(ApplicantMessage).where(
            ApplicantMessage.report_id == transfer.report_id
        ).order_by(ApplicantMessage.created_at.asc())
    ).all()
    for row in rows:
        if row.sender_type == 'applicant' and row.read_by_staff_at is None:
            row.read_by_staff_at = now()
    db.commit()
    return {'messages': [
        {'id': row.id, 'sender_type': row.sender_type, 'message': row.body,
         'author': row.author if row.sender_type == 'staff' else 'Заявитель',
         'created_at': iso(row.created_at)}
        for row in rows
    ]}


@app.post('/api/v1/department/transfers/{transfer_id}/messages', status_code=201)
def department_send_message(
    transfer_id: str,
    p: dict,
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    transfer = department_transfer_or_404(transfer_id, user, db)
    if transfer.status not in ('accepted', 'completed'):
        raise HTTPException(409, 'Сначала подтвердите получение передачи')
    body = str(p.get('message') or '').strip()
    if len(body) < 2 or len(body) > 5000:
        raise HTTPException(400, 'Сообщение должно содержать 2–5000 символов')
    report = db.get(Report, transfer.report_id)
    if report.archived_at is not None:
        raise HTTPException(409, 'Нельзя отправлять сообщения по архивному обращению')
    item = ApplicantMessage(
        report_id=report.id, sender_type='staff', body=body,
        author=f'{user.department_code}: {user.username}',
    )
    db.add(item)
    transfer.last_comment = body
    transfer.updated_at = now()
    report.updated_at = now()
    audit(db, report, user.username, 'Сообщение заявителю от подразделения', user.department_code)
    db.commit()
    db.refresh(item)
    return {'ok': True, 'message_id': item.id, 'created_at': iso(item.created_at)}


@app.get('/api/v1/department/attachments/{attachment_id}')
async def department_download_attachment(
    attachment_id: str,
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    _ensure_department_user(user)
    attachment = db.get(Attachment, attachment_id)
    if not attachment:
        raise HTTPException(404, 'Файл не найден')
    # Require an exact transfer to the signed-in department for the attachment's report.
    transfer = db.scalar(select(InteragencyTransfer).where(
        InteragencyTransfer.report_id == attachment.report_id,
        InteragencyTransfer.recipient_department == user.department_code,
    ).limit(1))
    if not transfer:
        raise HTTPException(404, 'Файл не найден или недоступен вашему подразделению')
    data = await asyncio.to_thread(_supabase_download, attachment.stored_name)
    content_type = attachment.content_type or 'application/octet-stream'
    disposition = 'inline' if content_type.lower().startswith('image/') or content_type.lower() == 'application/pdf' else 'attachment'
    return Response(
        content=data,
        media_type=content_type,
        headers={
            'Content-Disposition': f'{disposition}; filename="{quote(attachment.original_name)}"',
            'Cache-Control': 'no-store, private',
            'X-Content-Type-Options': 'nosniff',
        },
    )


@app.post('/api/v1/department/transfers/{transfer_id}/attachments', status_code=201)
async def department_upload_attachment(
    transfer_id: str,
    file: UploadFile = File(...),
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    transfer = department_transfer_or_404(transfer_id, user, db)
    report = db.get(Report, transfer.report_id)
    if report is None:
        raise HTTPException(404, 'Обращение не найдено')
    claimed_type = (file.content_type or '').lower().split(';', 1)[0].strip()
    data = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    detected_type = validate_upload(data, claimed_type, settings.max_upload_mb * 1024 * 1024)
    original_name = Path(file.filename or 'file').name[:255]
    stored = f'{uuid.uuid4().hex}{Path(original_name).suffix.lower()[:10]}'
    await asyncio.to_thread(_supabase_upload, data, stored, detected_type)
    try:
        attachment = Attachment(
            report_id=report.id, original_name=original_name,
            stored_name=stored, content_type=detected_type,
            size=len(data), uploaded_by=user.username,
        )
        db.add(attachment)
        audit(db, report, user.username, 'Вложение подразделения', f'Добавлен файл: {original_name}')
        db.commit()
        db.refresh(attachment)
    except Exception:
        db.rollback()
        try:
            supabase_url, service_key, bucket = _supabase_storage_config()
            req = urllib.request.Request(
                _storage_object_url(supabase_url, bucket, stored),
                headers={'apikey': service_key, 'Authorization': f'Bearer {service_key}'},
                method='DELETE',
            )
            await asyncio.to_thread(lambda: urllib.request.urlopen(req, timeout=30).read())
        except Exception:
            pass
        raise HTTPException(500, 'Не удалось сохранить вложение в базе данных')
    return {'ok': True, 'attachment': {
        'id': attachment.id, 'name': attachment.original_name,
        'size': attachment.size, 'content_type': attachment.content_type,
        'is_image': bool((attachment.content_type or '').startswith('image/')),
        'url': f'/api/v1/department/attachments/{attachment.id}',
    }}


@app.post('/api/v1/department/transfers/{transfer_id}/accept')
def department_accept_transfer(
    transfer_id: str,
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    transfer = department_transfer_or_404(transfer_id, user, db)
    if transfer.status != 'pending':
        raise HTTPException(409, 'Передача уже обработана')
    transfer.status = 'accepted'
    transfer.updated_at = now()
    report = db.get(Report, transfer.report_id)
    audit(db, report, user.username, 'Подразделение подтвердило приём', user.department_code)
    db.commit()
    db.refresh(transfer)
    return transfer_dict(transfer)


@app.post('/api/v1/department/transfers/{transfer_id}/reject')
def department_reject_transfer(
    transfer_id: str,
    p: dict,
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    transfer = department_transfer_or_404(transfer_id, user, db)
    if transfer.status != 'pending':
        raise HTTPException(409, 'Передача уже обработана')
    comment = str(p.get('comment') or '').strip()
    if len(comment) < 5 or len(comment) > 2000:
        raise HTTPException(400, 'Укажите причину отказа (5–2000 символов)')
    transfer.status = 'rejected'
    transfer.last_comment = comment
    transfer.updated_at = now()
    report = db.get(Report, transfer.report_id)
    audit(db, report, user.username, 'Подразделение отклонило передачу', comment)
    db.commit()
    db.refresh(transfer)
    return transfer_dict(transfer)


@app.post('/api/v1/department/transfers/{transfer_id}/complete')
def department_complete_transfer(
    transfer_id: str,
    p: dict,
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    transfer = department_transfer_or_404(transfer_id, user, db)
    if transfer.status != 'accepted':
        raise HTTPException(409, 'Завершить можно только принятую передачу')
    comment = str(p.get('comment') or p.get('message') or '').strip()
    if len(comment) < 5 or len(comment) > 3000:
        raise HTTPException(400, 'Укажите итог выполнения (5–3000 символов)')
    transfer.status = 'completed'
    transfer.last_comment = comment
    transfer.updated_at = now()
    report = db.get(Report, transfer.report_id)
    audit(db, report, user.username, 'Подразделение завершило обработку передачи', comment)
    db.commit()
    db.refresh(transfer)
    return transfer_dict(transfer)


@app.post('/api/v1/department/transfers/{transfer_id}/response')
def department_response(
    transfer_id: str,
    p: dict,
    user: AdminUser = Depends(require_roles('department_user')),
    db: Session = Depends(get_db),
):
    # Backward-compatible alias retained for the existing department.html client.
    return department_send_message(transfer_id, p, user, db)

@app.get('/api/v1/admin/analytics/summary')
def analytics_summary(user:AdminUser=Depends(require_roles('manager')),db:Session=Depends(get_db)):
    total=db.scalar(select(func.count()).select_from(Report).where(Report.archived_at.is_(None))) or 0
    active_reports = Report.archived_at.is_(None)
    by_region=db.execute(select(Report.region,func.count()).where(active_reports).group_by(Report.region).order_by(func.count().desc())).all()
    by_category=db.execute(select(Report.category,func.count()).where(active_reports).group_by(Report.category).order_by(func.count().desc())).all()
    by_priority=db.execute(select(Report.priority,func.count()).where(active_reports).group_by(Report.priority)).all()
    by_status=db.execute(select(Report.status,func.count()).where(active_reports).group_by(Report.status)).all()
    overdue=db.scalar(select(func.count()).select_from(Report).where(Report.due_at<now(),Report.status!=Status.closed,Report.archived_at.is_(None))) or 0
    return {'total':total,'overdue':overdue,'regions':[{'name':n or 'Не указан', 'count':c} for n,c in by_region],'categories':[{'name':n or 'Не указана','count':c} for n,c in by_category],'priorities':[{'name':n,'count':c} for n,c in by_priority],'statuses':[{'name':n.value if hasattr(n,'value') else str(n),'count':c} for n,c in by_status]}

@app.get('/api/v1/admin/security/overview')
def security_overview(user:AdminUser=Depends(require_roles('superadmin')),db:Session=Depends(get_db)):
    active=db.scalar(select(func.count()).select_from(AdminUser).where(AdminUser.active==True)) or 0
    inactive=db.scalar(select(func.count()).select_from(AdminUser).where(AdminUser.active==False)) or 0
    recent=db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(50)).all()
    return {'active_users':active,'inactive_users':inactive,'recent_admin_actions':[{'actor':e.actor,'action':e.action,'details':e.details,'created_at':iso(e.created_at)} for e in recent]}

@app.get('/api/v1/admin/users')
def users_list(user:AdminUser=Depends(require_roles('superadmin')),db:Session=Depends(get_db)):
    # Disabled accounts are hidden from the active account list; their rows remain
    # stored so historical audit attribution is not lost.
    rows=db.scalars(
        select(AdminUser)
        .where(AdminUser.active.is_(True))
        .order_by(AdminUser.created_at)
    ).all()
    return [user_dict(u) for u in rows]
@app.post('/api/v1/admin/users')
def user_create(p:dict,user:AdminUser=Depends(require_roles('superadmin')),db:Session=Depends(get_db)):
    username=str(p.get('username','')).strip();email=str(p.get('email','')).strip().lower();password=str(p.get('password',''));role=str(p.get('role','operator'))
    if not username or len(username)>80 or '@' in username:raise HTTPException(400,'Укажите корректный логин')
    if '@' not in email or len(email)>254:raise HTTPException(400,'Укажите корректный email')
    if role not in ('admin','manager','operator','viewer','department_user'):raise HTTPException(400,'Недопустимая роль. SUPERADMIN нельзя назначить через панель.')
    department_code=str(p.get('department_code') or '').strip() if role=='department_user' else None
    if role=='department_user' and department_code not in ALLOWED_RECIPIENTS:
        raise HTTPException(400,'Учётные записи подразделений разрешены только для ГУУР и СВР')
    if len(password)<14:raise HTTPException(400,'Пароль должен содержать не менее 14 символов')
    if db.scalar(select(AdminUser).where(or_(func.lower(AdminUser.username)==username.lower(),func.lower(AdminUser.email)==email.lower()))):raise HTTPException(409,'Логин или email уже занят')
    u=AdminUser(username=username,email=email,full_name=str(p.get('full_name',''))[:160],password_hash=hash_password(password),role=role,department_code=department_code,active=True);db.add(u);db.commit();db.refresh(u);return user_dict(u)
@app.patch('/api/v1/admin/users/{user_id}')
def user_update(user_id:str,p:dict,user:AdminUser=Depends(require_roles('superadmin')),db:Session=Depends(get_db)):
    target=db.get(AdminUser,user_id)
    if not target:raise HTTPException(404,'Пользователь не найден')
    if target.role=='superadmin':raise HTTPException(403,'Учётную запись SUPERADMIN нельзя менять через панель')
    if 'active' in p:target.active=bool(p['active'])
    if 'username' in p:
        username=str(p['username']).strip()
        if not username or len(username)>80 or '@' in username:raise HTTPException(400,'Укажите корректный логин')
        duplicate=db.scalar(select(AdminUser).where(func.lower(AdminUser.username)==username.lower(),AdminUser.id!=target.id))
        if duplicate:raise HTTPException(409,'Этот логин уже занят')
        target.username=username
    if 'email' in p:
        email=str(p['email']).strip().lower()
        if '@' not in email or len(email)>254:raise HTTPException(400,'Укажите корректный email')
        duplicate=db.scalar(select(AdminUser).where(func.lower(AdminUser.email)==email.lower(),AdminUser.id!=target.id))
        if duplicate:raise HTTPException(409,'Этот email уже занят')
        target.email=email
    if 'full_name' in p:target.full_name=str(p['full_name']).strip()[:160]
    if 'role' in p:
        if p['role'] not in ('admin','manager','operator','viewer','department_user'):
            raise HTTPException(400,'Недопустимая роль')
        target.role=p['role']
        if target.role != 'department_user':
            target.department_code=None
    if 'department_code' in p:
        department_code=str(p.get('department_code') or '').strip()
        if target.role == 'department_user' and department_code not in ALLOWED_RECIPIENTS:
            raise HTTPException(400,'Подразделение должно быть ГУУР или СВР')
        target.department_code=department_code if target.role == 'department_user' else None
    if target.role == 'department_user' and not target.department_code:
        raise HTTPException(400,'Для сотрудника подразделения выберите ГУУР или СВР')
    if p.get('new_password'):
        new_password=str(p['new_password'])
        if len(new_password)<14:raise HTTPException(400,'Пароль не менее 14 символов')
        target.password_hash=hash_password(new_password)
    db.commit();return user_dict(target)

@app.delete('/api/v1/admin/users/{user_id}')
def user_deactivate(
    user_id:str,
    user:AdminUser=Depends(require_roles('superadmin')),
    db:Session=Depends(get_db),
):
    target=db.get(AdminUser,user_id)
    if not target:
        raise HTTPException(404,'Пользователь не найден')
    # The owner account is immutable: nobody, including another superadmin,
    # can deactivate or delete it through the management API.
    if target.role=='superadmin':
        raise HTTPException(403,'Учётную запись SUPERADMIN нельзя удалить или отключить')
    if target.id==user.id:
        raise HTTPException(400,'Нельзя удалить собственную учётную запись во время текущего сеанса')
    if not target.active:
        return {'ok':True,'active':False,'message':'Учётная запись уже отключена'}
    target.active=False
    db.commit()
    return {'ok':True,'active':False,'message':'Учётная запись отключена. История действий сохранена.'}

@app.get('/api/v1/admin/audit')
def global_audit(limit:int=Query(100,ge=1,le=500),user:AdminUser=Depends(require_roles('superadmin')),db:Session=Depends(get_db)):
    rows=db.scalars(select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(limit)).all()
    return [{'report_id':e.report_id,'actor':e.actor,'action':e.action,'details':e.details,'created_at':iso(e.created_at)} for e in rows]



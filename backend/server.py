from fastapi import FastAPI, APIRouter, HTTPException, Depends, status, Form, File, UploadFile
from pydantic import BaseModel, Field
from typing import Optional
from datetime import datetime, timezone
import os
import uuid
import bcrypt
from jose import JWTError, jwt
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from dotenv import load_dotenv
from pathlib import Path
from supabase import create_client, Client
from better_profanity import profanity
from datetime import timedelta
import re, secrets, hashlib, logging, ipaddress, httpx
from html import escape
from html.parser import HTMLParser
from urllib.parse import urlparse
logger = logging.getLogger(__name__)

# Initialize profanity filter with custom words (English + Russian/Belarusian)
profanity.load_censor_words()
CUSTOM_BAD_WORDS = [
    # Russian common
    "хуй", "хуя", "хуе", "пизд", "ебал", "ебан", "ебать", "блять", "блядь",
    "сука", "сучка", "пидор", "пидар", "залупа", "мудак", "уебок", "ебло",
    "ебуч", "наебал", "выебал", "охуе", "пиздец", "пиздос",
    # Hate slurs (extend as needed)
    "хач", "чурк",
]
profanity.add_censor_words(CUSTOM_BAD_WORDS)




# Load env
ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# Config
SECRET_KEY = os.environ["SECRET_KEY"]
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30000
SPOT_COST = 1.0  # DFQ cost to add a spot

# Supabase Setup
SUPABASE_URL = os.environ.get('SUPABASE_URL', '')
SUPABASE_KEY = os.environ.get('SUPABASE_KEY', '')
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# Auth Tools
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/auth/login")
oauth2_optional = OAuth2PasswordBearer(tokenUrl="api/auth/login", auto_error=False)

# Email sign-up codes (Resend). Sign-up stays CLOSED until RESEND_API_KEY and EMAIL_FROM are set.
RESEND_API_KEY = os.environ.get('RESEND_API_KEY', '')
RESEND_API_URL = os.environ.get('RESEND_API_URL', 'https://api.resend.com')
EMAIL_FROM = os.environ.get('EMAIL_FROM', '')  # e.g. "SOLRIDE <noreply@yourdomain.com>"
EMAIL_FROM_NAME = 'SOLRIDE'
EMAIL_REPLY_TO = os.environ.get('EMAIL_REPLY_TO', '')
EMAIL_ENABLED = bool(RESEND_API_KEY and EMAIL_FROM)
if not EMAIL_ENABLED:
    logger.warning("RESEND_API_KEY / EMAIL_FROM missing: new sign-ups are blocked until they are set")


app = FastAPI()
api = APIRouter(prefix="/api")

# --- Models ---
class User(BaseModel):
    username: str
    self_comment: Optional[str] = None
    full_name: Optional[str] = None
    birth_date: Optional[str] = None
    deck_size: Optional[str] = None
    deck_company: Optional[str] = None
    fav_trick: Optional[str] = None
    fav_spot: Optional[str] = None
    wallet_balance: float = 0.0
    wallet_address: Optional[str] = None
    has_card_bonus: bool = False
    photo_url: Optional[str] = None
    is_admin: bool = False 
    has_first_ride: bool = False
    has_profile_bonus: bool = False

class UserCreate(BaseModel):
    username: str
    password: str
    email: str
    code: str = ""
    accepted_terms: bool = False

class SendCode(BaseModel):
    email: str

class PasswordResetConfirm(BaseModel):
    email: str
    code: str
    new_password: str

class DeleteAccount(BaseModel):
    password: str

class ContentReport(BaseModel):
    content_type: str          # "trick" | "spot"
    content_id: str
    reason: Optional[str] = "inappropriate"

class ResolveReport(BaseModel):
    action: str                # "remove" | "dismiss"
        
class Token(BaseModel):
    access_token: str
    token_type: str

class Ride(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    user_id: str
    start_time: datetime
    end_time: Optional[datetime] = None
    distance_meters: float = 0.0
    coins_earned: float = 0.0
    status: str = "active"

class RideFinish(BaseModel):
    distance_meters: float

class TransferRequest(BaseModel):
    receiver_username: str
    amount: float

class WithdrawRequest(BaseModel):
    amount: float
    wallet_address: str

class WalletLogin(BaseModel):
    wallet_address: str
    signature: str
    message: str

class WalletLink(BaseModel):
    wallet_address: str
    signature: str
    message: str

class SpotCreate(BaseModel):
    name: str
    description: str = ""
    lat: float
    lng: float
    spot_type: str = "street"
    photos: list = []

# --- Helpers ---
def verify_password(plain_password: str, hashed_password: str) -> bool:
    if hashed_password == 'WALLET_USER':
        return False
    return bcrypt.checkpw(
        plain_password.encode('utf-8')[:72],
        hashed_password.encode('utf-8')
    )

def get_password_hash(password: str) -> str:
    return bcrypt.hashpw(
        password.encode('utf-8')[:72],
        bcrypt.gensalt()
    ).decode('utf-8')

def create_access_token(data: dict):
    to_encode = data.copy()
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

async def get_current_user(token: str = Depends(oauth2_scheme)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception

    result = supabase.table('users').select('*').eq('username', username).execute()
    if not result.data:
        raise credentials_exception

    user = result.data[0]
    user.pop('hashed_password', None)
    return user

async def get_optional_user(token: Optional[str] = Depends(oauth2_optional)):
    if not token:
        return None
    try:
        return await get_current_user(token)
    except HTTPException:
        return None

def _blocked_set(username):
    if not username:
        return set()
    me = username.lower()
    r = supabase.table('blocks').select('blocker, blocked').or_(f"blocker.eq.{me},blocked.eq.{me}").execute()
    return {b['blocked'] if b['blocker'] == me else b['blocker'] for b in (r.data or [])}

def _visible(rows, blocked, owner_key='user_id'):
    return [r for r in rows if not r.get('hidden') and r.get(owner_key) not in blocked]

def _storage_key(url, bucket):
    marker = f"/{bucket}/"
    if url and marker in url:
        return url.split(marker, 1)[1].split('?')[0]
    return None

def _safe(fn):
    try:
        return fn()
    except Exception as e:
        logger.warning(f"cleanup step failed: {e}")
        return None

# --- Email safety check (from the Emergent email playbook: blocks phishing-style emails) ---
_SHORTENERS = ("bit.ly", "tinyurl.com", "t.co", "is.gd", "cutt.ly", "goo.gl", "rebrand.ly")
_CRED_ASK = ("reply with your password", "reply with the code", "send your password", "cvv",
             "send us your password", "enter your password below", "confirm your card number",
             "your full card number", "seed phrase", "recovery phrase", "verify your card",
             "social security number", "confirm your bank details")
_HOSTISH = re.compile(r"\b(?:https?://)?((?:[a-z0-9-]+\.)+[a-z]{2,})", re.I)

def _host_ok(host):
    if not host or "xn--" in host:
        return False
    try:
        ipaddress.ip_address(host); return False
    except ValueError:
        pass
    return not any(host == s or host.endswith("." + s) for s in _SHORTENERS)

def _same_site(shown, real):
    return shown == real or real.endswith("." + shown) or shown.endswith("." + real)

class _EmailScan(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.urls, self.anchors = set(), [], []
        self._href, self._text = None, []
    def handle_starttag(self, tag, attrs):
        self.tags.add(tag.lower())
        self.urls += [v for k, v in attrs if k.lower() in ("href", "src") and v]
        if tag.lower() == "a":
            self._href = dict((k.lower(), v) for k, v in attrs).get("href"); self._text = []
    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)
    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._href is not None:
            self.anchors.append((self._href, "".join(self._text))); self._href, self._text = None, []

def _assert_safe_email(subject, html):
    scan = _EmailScan(); scan.feed(html)
    if scan.tags & {"form", "input", "textarea", "select"}:
        raise ValueError("No forms in email")
    body = f"{subject}\n{html}".lower()
    for p in _CRED_ASK:
        if p in body:
            raise ValueError(f"Email asks for credentials: {p!r}")
    for url in scan.urls:
        low = url.strip().lower()
        if low.startswith(("mailto:", "tel:", "cid:", "#")):
            continue
        if not low.startswith("https://"):
            raise ValueError("Links must be https")
        host = urlparse(low).hostname or ""
        if not _host_ok(host) or urlparse(low).username is not None:
            raise ValueError("Bad link host")
    for href, text in scan.anchors:
        real = urlparse(href.strip().lower()).hostname or ""
        if real:
            for m in _HOSTISH.finditer(text):
                if not _same_site(m.group(1).lower(), real):
                    raise ValueError("Anchor text host mismatch")

async def send_email(*, to, subject, html):
    _assert_safe_email(subject, html)
    payload = {"from": EMAIL_FROM, "to": [to], "subject": subject, "html": html}
    if EMAIL_REPLY_TO:
        payload["reply_to"] = EMAIL_REPLY_TO
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(f"{RESEND_API_URL}/emails",
                                     headers={"Authorization": f"Bearer {RESEND_API_KEY}"}, json=payload)
    except httpx.HTTPError as e:
        logger.error(f"Resend unreachable: {e}")
        raise HTTPException(502, "Couldn't send the email, try again in a minute")
    if resp.status_code >= 400:
        logger.error(f"Resend failed: {resp.status_code} {resp.text[:300]}")
        raise HTTPException(502, "Couldn't send the email, try again in a minute")
    return resp.json().get("id")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[a-z0-9_.]{3,20}$")
CODE_TTL_MINUTES, CODE_RESEND_SECONDS, CODE_MAX_ATTEMPTS = 10, 60, 5

def _code_hash(email, code):
    return hashlib.sha256(f"{email}:{code}:{SECRET_KEY}".encode()).hexdigest()

def _email_taken(email):
    return bool(supabase.table('users').select('id').eq('email', email).execute().data)

# --- Routes ---

# Initialize profanity filter with custom words (English + Russian/Belarusian)
profanity.load_censor_words()
CUSTOM_BAD_WORDS = [
    # Russian common
    "хуй", "хуя", "хуе", "пизд", "ебал", "ебан", "ебать", "блять", "блядь",
    "сука", "сучка", "пидор", "пидар", "залупа", "мудак", "уебок", "ебло",
    "ебуч", "наебал", "выебал", "охуе", "пиздец", "пиздос",
    # Hate slurs (extend as needed)
    "нигер", "нигга", "хач", "чурк",
]
profanity.add_censor_words(CUSTOM_BAD_WORDS)

# --- Chat Configuration ---
BAN_DURATIONS = [
    None,                        # Strike 1: warning only
    timedelta(hours=1),          # Strike 2: 1 hour
    timedelta(days=1),           # Strike 3: 1 day
    timedelta(weeks=1),          # Strike 4: 1 week
    timedelta(days=30),          # Strike 5: 1 month
]
CHAT_COOLDOWN_SECONDS = 10
MAX_MESSAGE_LENGTH = 500

def get_ban_status(user_id: str):
    res = supabase.table('chat_bans').select('*').eq('user_id', user_id).execute()
    if not res.data:
        return None
    ban = res.data[0]
    if ban.get('banned_until'):
        banned_until = datetime.fromisoformat(ban['banned_until'].replace('Z', '+00:00'))
        if banned_until > datetime.now(timezone.utc):
            return ban
    return None

def escalate_ban(user_id: str, reason: str):
    existing = supabase.table('chat_bans').select('*').eq('user_id', user_id).execute()
    new_count = (existing.data[0]['strike_count'] + 1) if existing.data else 1
    idx = min(new_count - 1, len(BAN_DURATIONS) - 1)
    duration = BAN_DURATIONS[idx]
    banned_until = (datetime.now(timezone.utc) + duration).isoformat() if duration else None

    data = {
        'user_id': user_id,
        'strike_count': new_count,
        'banned_until': banned_until,
        'last_offense': reason,
        'updated_at': datetime.now(timezone.utc).isoformat()
    }
    supabase.table('chat_bans').upsert(data).execute()
    return new_count, banned_until


@api.get("/chat/messages")
async def get_messages(current_user: dict = Depends(get_current_user)):
    res = supabase.table('messages').select('*').eq(
        'hidden', False
    ).order('created_at', desc=True).limit(100).execute()
    # return oldest first for chat display
    blocked = _blocked_set(current_user['username'])
    rows = [m for m in (res.data or []) if (m.get('username') or '').lower() not in blocked]
    return list(reversed(rows))


@api.get("/chat/ban-status")
async def get_my_ban_status(current_user: dict = Depends(get_current_user)):
    ban = get_ban_status(current_user['id'])
    if ban:
        return {
            "banned": True,
            "banned_until": ban['banned_until'],
            "strike_count": ban['strike_count'],
            "reason": ban.get('last_offense', 'rules violation')
        }
    return {"banned": False, "strike_count": 0}


class ChatSend(BaseModel):
    content: str
    reply_to: Optional[str] = None


@api.post("/chat/send")
async def send_message(msg: ChatSend, current_user: dict = Depends(get_current_user)):
    # 1. Length check
    content = msg.content.strip()
    if not content:
        raise HTTPException(400, "Message is empty")
    if len(content) > MAX_MESSAGE_LENGTH:
        raise HTTPException(400, f"Max {MAX_MESSAGE_LENGTH} characters")

    # 2. Ban check
    ban = get_ban_status(current_user['id'])
    if ban:
        raise HTTPException(403, {
            "type": "banned",
            "banned_until": ban['banned_until'],
            "strike_count": ban['strike_count']
        })

    # 3. Cooldown check
    last = supabase.table('messages').select('created_at').eq(
        'user_id', current_user['id']
    ).order('created_at', desc=True).limit(1).execute()

    if last.data:
        last_time = datetime.fromisoformat(last.data[0]['created_at'].replace('Z', '+00:00'))
        seconds_since = (datetime.now(timezone.utc) - last_time).total_seconds()
        if seconds_since < CHAT_COOLDOWN_SECONDS:
            wait = int(CHAT_COOLDOWN_SECONDS - seconds_since)
            raise HTTPException(429, {
                "type": "cooldown",
                "wait_seconds": wait
            })

    # 4. Profanity check
    if profanity.contains_profanity(content.lower()):
        strikes, banned_until = escalate_ban(current_user['id'], 'profanity')
        raise HTTPException(400, {
            "type": "profanity",
            "strikes": strikes,
            "banned_until": banned_until
        })

    # 5. Resolve reply_to (fetch original for snapshot)
    reply_username = None
    reply_content = None
    if msg.reply_to:
        orig = supabase.table('messages').select('username, content').eq('id', msg.reply_to).execute()
        if orig.data:
            reply_username = orig.data[0]['username']
            reply_content = orig.data[0]['content'][:80]

    # 6. Insert
    new_msg = {
        'id': str(uuid.uuid4()),
        'user_id': current_user['id'],
        'username': current_user['username'],
        'content': content,
        'reply_to': msg.reply_to,
        'reply_to_username': reply_username,
        'reply_to_content': reply_content,
        'created_at': datetime.now(timezone.utc).isoformat()
    }
    supabase.table('messages').insert(new_msg).execute()
    return {"ok": True, "message": new_msg}


class ReportMessage(BaseModel):
    message_id: str
    reason: Optional[str] = "inappropriate"


@api.post("/chat/report")
async def report_message(data: ReportMessage, current_user: dict = Depends(get_current_user)):
    try:
        supabase.table('message_reports').insert({
            'id': str(uuid.uuid4()),
            'message_id': data.message_id,
            'reporter_id': current_user['id'],
            'reason': data.reason,
            'created_at': datetime.now(timezone.utc).isoformat()
        }).execute()
    except Exception:
        raise HTTPException(400, "Already reported")

    # Auto-hide if 3+ unique reports
    reports = supabase.table('message_reports').select('id').eq('message_id', data.message_id).execute()
    if len(reports.data) >= 3:
        supabase.table('messages').update({'hidden': True, 'flagged': True}).eq('id', data.message_id).execute()

    return {"ok": True}

@api.post("/auth/send-code")
async def send_signup_code(data: SendCode):
    email = data.email.lower().strip()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise HTTPException(400, "Enter a valid email")
    if not EMAIL_ENABLED:
        raise HTTPException(503, "Sign-up is paused right now, try again later")
    if _email_taken(email):
        raise HTTPException(400, "This email is already linked to an account")
    now = datetime.now(timezone.utc)
    existing = supabase.table('email_codes').select('created_at').eq('email', email).execute()
    if existing.data:
        last = datetime.fromisoformat(existing.data[0]['created_at'].replace('Z', '+00:00'))
        wait = CODE_RESEND_SECONDS - (now - last).total_seconds()
        if wait > 0:
            raise HTTPException(429, f"Wait {int(wait) + 1}s before requesting a new code")
    code = f"{secrets.randbelow(1_000_000):06d}"
    supabase.table('email_codes').upsert({
        'email': email, 'code_hash': _code_hash(email, code),
        'expires_at': (now + timedelta(minutes=CODE_TTL_MINUTES)).isoformat(),
        'attempts': 0, 'created_at': now.isoformat(),
    }).execute()
    brand = escape(EMAIL_FROM_NAME)
    html = ('<table role="presentation" width="100%" style="background:#09090b"><tr>'
            '<td style="padding:32px;font-family:Arial,sans-serif;color:#EDEDED">'
            f'<p style="font-size:22px;font-weight:900;font-style:italic;color:#D2FF00">{brand}</p>'
            '<p>Your sign-up code is:</p>'
            f'<p style="font-size:32px;font-weight:900;letter-spacing:8px;color:#fff">{code}</p>'
            f'<p style="color:#a1a1aa">Type it in the app to finish creating your account. It expires in {CODE_TTL_MINUTES} minutes.</p>'
            f'<p style="font-size:12px;color:#71717a">If you did not try to join {brand}, ignore this email. '
            'We never ask for your password by email.</p></td></tr></table>')
    try:
        await send_email(to=email, subject=f"{EMAIL_FROM_NAME} code: {code}", html=html)
    except HTTPException:
        supabase.table('email_codes').delete().eq('email', email).execute()
        raise
    return {"sent": True, "resend_in": CODE_RESEND_SECONDS, "expires_in_minutes": CODE_TTL_MINUTES}


@api.post("/auth/register")
async def register(user: UserCreate):
    if not EMAIL_ENABLED:
        raise HTTPException(503, "Sign-up is paused right now, try again later")
    user.username = user.username.lower().strip()
    email = user.email.lower().strip()
    code = user.code.strip()
    if not USERNAME_RE.match(user.username):
        raise HTTPException(400, "Username: 3-20 chars, letters, numbers, _ or .")
    if len(user.password) < 6:
        raise HTTPException(400, "Password must be at least 6 characters")
    if not user.accepted_terms:
        raise HTTPException(400, "You must accept the Terms to join")
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise HTTPException(400, "Enter a valid email")
    if not re.fullmatch(r"\d{6}", code):
        raise HTTPException(400, "Enter the 6-digit code from your email")
    if supabase.table('users').select('id').eq('username', user.username).execute().data:
        raise HTTPException(400, "Username already registered")
    if _email_taken(email):
        raise HTTPException(400, "This email is already linked to an account")

    row = supabase.table('email_codes').select('*').eq('email', email).execute()
    if not row.data:
        raise HTTPException(400, "Request a code first")
    rec = row.data[0]
    attempts = rec.get('attempts') or 0
    expires = datetime.fromisoformat(rec['expires_at'].replace('Z', '+00:00'))
    if expires < datetime.now(timezone.utc) or attempts >= CODE_MAX_ATTEMPTS:
        raise HTTPException(400, "Code expired, request a new one")
    if not secrets.compare_digest(rec['code_hash'], _code_hash(email, code)):
        supabase.table('email_codes').update({'attempts': attempts + 1}).eq('email', email).execute()
        left = CODE_MAX_ATTEMPTS - attempts - 1
        raise HTTPException(400, f"Wrong code, {left} tries left" if left > 0 else "Too many tries, request a new code")

    now = datetime.now(timezone.utc).isoformat()
    try:
        supabase.table('users').insert({
            'id': str(uuid.uuid4()), 'username': user.username,
            'hashed_password': get_password_hash(user.password),
            'email': email, 'email_verified': True, 'terms_accepted_at': now,
            'wallet_balance': 0.0, 'created_at': now,
        }).execute()
    except Exception as e:
        logger.warning(f"register insert failed: {e}")
        raise HTTPException(400, "Username or email already registered")
    supabase.table('email_codes').delete().eq('email', email).execute()
    return {"message": "User created successfully"}

@api.post("/auth/login", response_model=Token)
async def login(form_data: OAuth2PasswordRequestForm = Depends()):
    form_data.username = form_data.username.lower().strip()
    result = supabase.table('users').select('username, hashed_password').eq('username', form_data.username).execute()
    if not result.data:
        raise HTTPException(status_code=400, detail="Incorrect username or password")

    user = result.data[0]
    if not verify_password(form_data.password, user['hashed_password']):
        raise HTTPException(status_code=400, detail="Incorrect username or password")

    access_token = create_access_token(data={"sub": user['username']})
    return {"access_token": access_token, "token_type": "bearer"}


@api.post("/auth/forgot-password/send-code")
async def send_reset_code(data: SendCode):
    email = data.email.lower().strip()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise HTTPException(400, "Enter a valid email")
    if not EMAIL_ENABLED:
        raise HTTPException(503, "Email is paused right now, try again later")

    user_res = supabase.table('users').select('username').eq('email', email).execute()
    if not user_res.data:
        return {"sent": True, "resend_in": CODE_RESEND_SECONDS, "expires_in_minutes": CODE_TTL_MINUTES}

    username = user_res.data[0]['username']
    code_key = f"reset:{email}"
    now = datetime.now(timezone.utc)
    existing = supabase.table('email_codes').select('created_at').eq('email', code_key).execute()
    if existing.data:
        last = datetime.fromisoformat(existing.data[0]['created_at'].replace('Z', '+00:00'))
        wait = CODE_RESEND_SECONDS - (now - last).total_seconds()
        if wait > 0:
            raise HTTPException(429, f"Wait {int(wait) + 1}s before requesting a new code")

    code = f"{secrets.randbelow(1_000_000):06d}"
    supabase.table('email_codes').upsert({
        'email': code_key,
        'code_hash': _code_hash(code_key, code),
        'expires_at': (now + timedelta(minutes=CODE_TTL_MINUTES)).isoformat(),
        'attempts': 0,
        'created_at': now.isoformat(),
    }).execute()

    brand = escape(EMAIL_FROM_NAME)
    safe_user = escape(username)
    html = (
        '<table role="presentation" width="100%" style="background:#09090b"><tr>'
        '<td style="padding:32px;font-family:Arial,sans-serif;color:#EDEDED">'
        f'<p style="font-size:22px;font-weight:900;font-style:italic;color:#D2FF00">{brand}</p>'
        f'<p>Password reset code for <strong>@{safe_user}</strong>:</p>'
        f'<p style="font-size:32px;font-weight:900;letter-spacing:8px;color:#fff">{code}</p>'
        f'<p style="color:#a1a1aa">Enter this code in the app to set a new password. Expires in {CODE_TTL_MINUTES} minutes.</p>'
        '<p style="font-size:12px;color:#71717a">If you did not request a password reset, ignore this email.</p>'
        '</td></tr></table>'
    )
    try:
        await send_email(to=email, subject=f"{EMAIL_FROM_NAME} password reset: {code}", html=html)
    except HTTPException:
        supabase.table('email_codes').delete().eq('email', code_key).execute()
        raise
    return {"sent": True, "resend_in": CODE_RESEND_SECONDS, "expires_in_minutes": CODE_TTL_MINUTES}


@api.post("/auth/forgot-password/confirm")
async def confirm_reset_password(data: PasswordResetConfirm):
    email = data.email.lower().strip()
    code = data.code.strip()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Enter a valid email")
    if not re.fullmatch(r"\d{6}", code):
        raise HTTPException(400, "Enter the 6-digit code from your email")
    if len(data.new_password) < 6:
        raise HTTPException(400, "Password must be at least 6 characters")

    code_key = f"reset:{email}"
    row = supabase.table('email_codes').select('*').eq('email', code_key).execute()
    if not row.data:
        raise HTTPException(400, "Request a reset code first")

    rec = row.data[0]
    attempts = rec.get('attempts') or 0
    expires = datetime.fromisoformat(rec['expires_at'].replace('Z', '+00:00'))
    if expires < datetime.now(timezone.utc) or attempts >= CODE_MAX_ATTEMPTS:
        raise HTTPException(400, "Code expired, request a new one")
    if not secrets.compare_digest(rec['code_hash'], _code_hash(code_key, code)):
        supabase.table('email_codes').update({'attempts': attempts + 1}).eq('email', code_key).execute()
        left = CODE_MAX_ATTEMPTS - attempts - 1
        raise HTTPException(400, f"Wrong code, {left} tries left" if left > 0 else "Too many tries, request a new code")

    user_res = supabase.table('users').select('username').eq('email', email).execute()
    if not user_res.data:
        raise HTTPException(400, "No account found for this email")

    supabase.table('users').update({
        'hashed_password': get_password_hash(data.new_password)
    }).eq('email', email).execute()
    supabase.table('email_codes').delete().eq('email', code_key).execute()
    return {"ok": True}

@api.post("/auth/wallet-login", response_model=Token)
async def wallet_login(data: WalletLogin):
    data.wallet_address = data.wallet_address.strip()
    result = supabase.table('users').select('*').eq('wallet_address', data.wallet_address).execute()

    if not result.data:
        username = f"wallet_{data.wallet_address[:6]}"
        check = supabase.table('users').select('id').eq('username', username).execute()
        while check.data:
            username = f"wallet_{data.wallet_address[:6]}_{uuid.uuid4().hex[:4]}"
            check = supabase.table('users').select('id').eq('username', username).execute()

        user_data = {
            'id': str(uuid.uuid4()),
            'username': username,
            'hashed_password': 'WALLET_USER',
            'wallet_balance': 0.0,
            'wallet_address': data.wallet_address,
            'created_at': datetime.now(timezone.utc).isoformat()
        }
        supabase.table('users').insert(user_data).execute()
        result = supabase.table('users').select('*').eq('wallet_address', data.wallet_address).execute()

    user = result.data[0]
    access_token = create_access_token(data={"sub": user['username']})
    return {"access_token": access_token, "token_type": "bearer"}

# --- bonus ---

@api.post("/users/claim-card-bonus")
async def claim_card_bonus(current_user: dict = Depends(get_current_user)):
    if current_user.get('has_card_bonus'):
        raise HTTPException(status_code=400, detail="Bonus already claimed")

    required = ['deck_size', 'deck_company', 'fav_trick', 'fav_spot', 'birth_date']
    missing = [f for f in required if not current_user.get(f) or str(current_user.get(f)).strip() == '']
    if missing:
        raise HTTPException(status_code=400, detail=f"Still missing: {', '.join(missing)}")

    bonus = 5.0
    new_balance = (current_user.get('wallet_balance') or 0) + bonus

    supabase.table('users').update({
        'has_card_bonus': True,
        'wallet_balance': new_balance
    }).eq('username', current_user['username']).execute()

    supabase.table('transactions').insert({
        'id': str(uuid.uuid4()),
        'sender_id': 'SOLRIDE_BONUS',
        'receiver_id': current_user['username'],
        'amount': bonus,
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'type': 'card_bonus'
    }).execute()

    return {"success": True, "bonus": bonus, "new_balance": new_balance}

@api.post("/users/link-wallet")
async def link_wallet(data: WalletLink, current_user: dict = Depends(get_current_user)):
    result = supabase.table('users').select('username').eq('wallet_address', data.wallet_address).execute()
    if result.data and result.data[0]['username'] != current_user['username']:
        raise HTTPException(status_code=400, detail="Wallet linked to another account")
    supabase.table('users').update({'wallet_address': data.wallet_address}).eq('username', current_user['username']).execute()
    return {"message": "Wallet linked"}

@api.get("/users/me", response_model=User)
async def read_users_me(current_user: dict = Depends(get_current_user)):
    return current_user

@api.put("/users/me")
async def update_profile(profile_data: dict, current_user: dict = Depends(get_current_user)):
    allowed = ["full_name", "birth_date", "deck_size", "deck_company", "fav_trick", "fav_spot", "self_comment"]
    update_data = {k: v for k, v in profile_data.items() if k in allowed}

    if update_data:
        supabase.table('users').update(update_data).eq('username', current_user['username']).execute()

    return {"message": "Profile updated"}

@api.post("/rides/start", response_model=Ride)
async def start_ride(current_user: dict = Depends(get_current_user)):
    result = supabase.table('rides').select('*').eq('user_id', current_user['username']).eq('status', 'active').execute()
    if result.data:
        ride = result.data[0]
        return Ride(
            id=ride['id'],
            user_id=ride['user_id'],
            start_time=datetime.fromisoformat(ride['start_time'].replace('Z', '+00:00')) if isinstance(ride['start_time'], str) else ride['start_time'],
            end_time=None,
            distance_meters=ride.get('distance_meters', 0.0),
            coins_earned=ride.get('coins_earned', 0.0),
            status=ride['status']
        )

    ride_id = str(uuid.uuid4())
    start_time = datetime.now(timezone.utc)

    ride_data = {
        'id': ride_id,
        'user_id': current_user['username'],
        'start_time': start_time.isoformat(),
        'distance_meters': 0.0,
        'coins_earned': 0.0,
        'status': 'active'
    }
    supabase.table('rides').insert(ride_data).execute()

    return Ride(
        id=ride_id,
        user_id=current_user['username'],
        start_time=start_time
    )

@api.get("/rides")
async def get_rides(current_user: dict = Depends(get_current_user)):
    result = supabase.table('rides').select('*').eq('user_id', current_user['username']).order('start_time', desc=True).limit(20).execute()
    return result.data
    
# DFQ earning rate: 1 DFQ per 100 meters
DFQ_PER_METER = 0.01
FIRST_RIDE_BONUS = 10.0

# --- Public Skater Profile ---
@api.get("/users/{username}/public")
async def get_public_profile(username: str):
    username = username.lower().strip()

    res = supabase.table('users').select(
        'username, deck_size, deck_company, fav_trick, fav_spot, '
        'self_comment, birth_date, has_first_ride, created_at, photo_url'
    ).eq('username', username).execute()

    if not res.data:
        raise HTTPException(status_code=404, detail="Skater not found")

    user = res.data[0]

    # Stats — spots created + rides finished
    try:
        spots_res = supabase.table('spots').select(
            'id', count='exact'
        ).eq('user_id', username).execute()
        spot_count = spots_res.count or 0
    except Exception:
        spot_count = 0

    try:
        # NOTE: stop_ride writes status='finished', NOT 'completed'
        rides_res = supabase.table('rides').select(
            'id', count='exact'
        ).eq('user_id', username).eq('status', 'finished').execute()
        ride_count = rides_res.count or 0
    except Exception:
        ride_count = 0

    user['spot_count'] = spot_count
    user['ride_count'] = ride_count
    return user

@api.post("/rides/{ride_id}/stop")
async def stop_ride(ride_id: str, payload: RideFinish, current_user: dict = Depends(get_current_user)):
    result = supabase.table('rides').select('*').eq('id', ride_id).eq('user_id', current_user['username']).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Ride not found")

    ride = result.data[0]

    # Idempotent: already finished → return last result, no double-credit
    if ride.get('status') == 'finished':
        return {
            "earned": float(ride.get('coins_earned') or 0.0),
            "is_first_ride": False,
            "first_ride_bonus": 0.0,
            "distance_meters": float(ride.get('distance_meters') or 0.0)
        }

    distance = max(0.0, float(payload.distance_meters or 0.0))
    base_earn = round(distance * DFQ_PER_METER, 2)

    finished = supabase.table('rides').select('id').eq('user_id', current_user['username']).eq('status', 'finished').limit(1).execute()
    is_first_ride = len(finished.data) == 0
    first_ride_bonus = FIRST_RIDE_BONUS if is_first_ride else 0.0
    earned = round(base_earn + first_ride_bonus, 2)

    end_time = datetime.now(timezone.utc).isoformat()
    supabase.table('rides').update({
        'status': 'finished',
        'end_time': end_time,
        'distance_meters': distance,
        'coins_earned': earned
    }).eq('id', ride_id).eq('status', 'active').execute()

    new_balance = (current_user.get('wallet_balance') or 0) + earned
    supabase.table('users').update({'wallet_balance': new_balance}).eq('username', current_user['username']).execute()

    if earned > 0:
        supabase.table('transactions').insert({
            'id': str(uuid.uuid4()),
            'sender_id': 'SOLRIDE_RIDE',
            'receiver_id': current_user['username'],
            'amount': earned,
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'type': 'ride_earning'
        }).execute()

    return {
        "earned": earned,
        "is_first_ride": is_first_ride,
        "first_ride_bonus": first_ride_bonus,
        "distance_meters": distance
    }

@api.post("/wallet/transfer")
async def transfer_coins(req: TransferRequest, current_user: dict = Depends(get_current_user)):
    
    
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be positive")

    # Normalize usernames as stored during registration
    # (lowercase, trimmed, no leading @) to avoid "Receiver not found" errors
    receiver_username = req.receiver_username.lower().strip().lstrip('@')

    if receiver_username == current_user['username']:
        raise HTTPException(status_code=400, detail="Cannot send to yourself")

    sender_balance = current_user.get('wallet_balance') or 0
    if sender_balance < req.amount:
        raise HTTPException(status_code=400, detail="Insufficient funds")

    receiver_result = supabase.table('users').select('username, wallet_balance').eq('username', receiver_username).execute()
    if not receiver_result.data:
        raise HTTPException(status_code=404, detail="Receiver not found")

    receiver = receiver_result.data[0]
    supabase.table('users').update({'wallet_balance': sender_balance - req.amount}).eq('username', current_user['username']).execute()

    receiver_balance = receiver.get('wallet_balance') or 0
    supabase.table('users').update({'wallet_balance': receiver_balance + req.amount}).eq('username', receiver_username).execute()

    tx_data = {
        'id': str(uuid.uuid4()),
        'sender_id': current_user['username'],
        'receiver_id': receiver_username,
        'amount': req.amount,
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'type': 'transfer'
    }
    supabase.table('transactions').insert(tx_data).execute()
    return {"message": "Transfer successful"}

@api.get("/wallet/history")
async def get_history(current_user: dict = Depends(get_current_user)):
    result = supabase.table('transactions').select('*').or_(f"sender_id.eq.{current_user['username']},receiver_id.eq.{current_user['username']}").order('timestamp', desc=True).limit(20).execute()
    return result.data

@api.post("/wallet/withdraw")
async def withdraw_coins(req: WithdrawRequest, current_user: dict = Depends(get_current_user)):
    if req.amount <= 0:
        raise HTTPException(status_code=400, detail="Amount must be positive")

    sender_balance = current_user.get('wallet_balance') or 0
    if sender_balance < req.amount:
        raise HTTPException(status_code=400, detail="Insufficient funds")

    supabase.table('users').update({'wallet_balance': sender_balance - req.amount}).eq('username', current_user['username']).execute()

    signature = f"MOCK_SIG_{uuid.uuid4().hex[:16]}"

    tx_data = {
        'id': str(uuid.uuid4()),
        'sender_id': current_user['username'],
        'receiver_id': req.wallet_address,
        'amount': req.amount,
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'type': 'withdraw',
        'signature': signature
    }
    supabase.table('transactions').insert(tx_data).execute()
    return {"message": "Withdraw successful", "signature": signature}

# --- Spots ---

@api.post("/spots")
async def create_spot(spot: SpotCreate, current_user: dict = Depends(get_current_user)):
    balance = current_user.get('wallet_balance') or 0
    if balance < SPOT_COST:
        raise HTTPException(status_code=400, detail=f"Need {SPOT_COST} DFQ to add a spot. You have {balance:.2f} DFQ.")

    photo_urls = []
    for i, photo in enumerate(spot.photos[:5]):
        if photo.startswith("data:"):
            import base64
            try:
                header, data = photo.split(",", 1)
                ext = "jpg"
                if "png" in header:
                    ext = "png"
                file_bytes = base64.b64decode(data)
                file_name = f"spots/{uuid.uuid4().hex}.{ext}"
                supabase.storage.from_("spot-photos").upload(file_name, file_bytes, {"content-type": f"image/{ext}"})
                url = supabase.storage.from_("spot-photos").get_public_url(file_name)
                photo_urls.append(url)
            except Exception as e:
                print(f"Storage upload failed, saving as data URL: {e}")
                photo_urls.append(photo)
        elif photo.startswith("http"):
            photo_urls.append(photo)

    spot_data = {
        'id': str(uuid.uuid4()),
        'user_id': current_user['username'],
        'name': spot.name,
        'description': spot.description,
        'lat': spot.lat,
        'lng': spot.lng,
        'spot_type': spot.spot_type,
        'photos': photo_urls,
        'status': 'approved',
        'created_at': datetime.now(timezone.utc).isoformat()
    }
    supabase.table('spots').insert(spot_data).execute()

    new_balance = balance - SPOT_COST
    supabase.table('users').update({'wallet_balance': new_balance}).eq('username', current_user['username']).execute()
    supabase.table('transactions').insert({
        'id': str(uuid.uuid4()),
        'sender_id': current_user['username'],
        'receiver_id': 'SOLRIDE_SPOTS',
        'amount': SPOT_COST,
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'type': 'spot_purchase'
    }).execute()

    return {"message": "Spot added!", "id": spot_data['id'], "cost": SPOT_COST}

@api.get("/spots")
async def get_spots():
    try:
        result = supabase.table('spots').select('*').eq('status', 'approved').order('created_at', desc=True).execute()
        return result.data
    except Exception:
        return []

@api.get("/spots/{spot_id}")
async def get_spot_detail(spot_id: str):
    res = supabase.table('spots').select('*').eq('id', spot_id).execute()
    if not res.data:
        raise HTTPException(404, "Spot not found")
    return res.data[0]        

@api.delete("/spots/{spot_id}")
async def delete_spot(spot_id: str, current_user: dict = Depends(get_current_user)):
    result = supabase.table('spots').select('user_id').eq('id', spot_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="Spot not found")
    if result.data[0]['user_id'] != current_user['username']:
        raise HTTPException(status_code=403, detail="Not authorized")
    supabase.table('tricks').update({'spot_status': 'removed'}).eq('spot_id', spot_id).execute()
    supabase.table('spots').delete().eq('id', spot_id).execute()
    return {"message": "Spot removed"}

# --- Active Riders ---

@api.post("/riders/location")
async def update_rider_location(location: dict, current_user: dict = Depends(get_current_user)):
    lat = location.get('lat')
    lng = location.get('lng')
    if lat is None or lng is None:
        raise HTTPException(status_code=400, detail="lat and lng required")

    rider_data = {
        'username': current_user['username'],
        'lat': lat,
        'lng': lng,
        'updated_at': datetime.now(timezone.utc).isoformat()
    }
    existing = supabase.table('rider_locations').select('username').eq('username', current_user['username']).execute()
    if existing.data:
        supabase.table('rider_locations').update(rider_data).eq('username', current_user['username']).execute()
    else:
        supabase.table('rider_locations').insert(rider_data).execute()
    return {"message": "Location updated"}

@api.get("/riders/active")
async def get_active_riders(current_user: dict = Depends(get_current_user)):
    try:
        from datetime import timedelta
        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        result = supabase.table('rider_locations').select('username, lat, lng, updated_at').gte('updated_at', cutoff).execute()
        return result.data
    except Exception:
        return []

@api.delete("/riders/location")
async def remove_rider_location(current_user: dict = Depends(get_current_user)):
    supabase.table('rider_locations').delete().eq('username', current_user['username']).execute()
    return {"message": "Location removed"}

# --- Presence (online count) ---
# Lightweight heartbeat used to compute "X RIDERS ONLINE" across the app.
# Reuses the existing rider_locations table (no schema change). The lat/lng
# are not displayed; they just keep updated_at fresh so the user counts
# as online. Real GPS pins remain a future DFQ-paid feature.

@api.post("/presence/ping")
async def presence_ping(current_user: dict = Depends(get_current_user)):
    now = datetime.now(timezone.utc).isoformat()
    existing = supabase.table('rider_locations').select('username').eq(
        'username', current_user['username']
    ).execute()
    if existing.data:
        supabase.table('rider_locations').update(
            {'updated_at': now}
        ).eq('username', current_user['username']).execute()
    else:
        supabase.table('rider_locations').insert({
            'username': current_user['username'],
            'lat': 0.0,
            'lng': 0.0,
            'updated_at': now,
        }).execute()
    return {"ok": True}


@api.get("/presence/count")
async def presence_count(current_user: dict = Depends(get_current_user)):
    """
    Online = anyone who matches AT LEAST ONE of:
      - has a ride with status='active' (riding right now), OR
      - has pinged in the last 2 minutes (app is open on any page).
    Returns a single integer; no locations leak out.
    """
    try:
        from datetime import timedelta
        online = set()

        rides = supabase.table('rides').select('user_id').eq(
            'status', 'active'
        ).execute()
        for r in (rides.data or []):
            online.add(r['user_id'])

        cutoff = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
        recent = supabase.table('rider_locations').select('username').gte(
            'updated_at', cutoff
        ).execute()
        for r in (recent.data or []):
            online.add(r['username'])

        return {"online": len(online)}
    except Exception:
        return {"online": 0}
    
    # --- Tricks (short skate clips tied to a spot) ---
TRICK_REWARD = 5.0            # DFQ granted on trick upload
TRICK_FREESTYLE_REWARD = 2.0  # DFQ granted on trick upload without spot
TIP_AMOUNT = 1.0              # DFQ tipped per tap
DAILY_TRICK_LIMIT = 5         # max tricks per user per 24h
MAX_VIDEO_BYTES = 50 * 1024 * 1024  # 50 MB safety cap
MIN_TRICK_SECONDS = 1
MAX_TRICK_SECONDS = 15


import subprocess
import tempfile
import shutil


def transcode_to_mp4_h264(
    input_bytes: bytes,
    crop_x: int = 50,
    crop_y: int = 50,
    crop_zoom: float = 1.0,
    crop_fit: bool = False,
) -> bytes:
    """
    Re-encode any uploaded video to a browser-universal H.264 + AAC MP4,
    cropped to a 1:1 square (`crop_x`/`crop_y` pan 0-100, `crop_zoom` 1.0-3.0)
    or padded to fit full uncropped frame inside 1:1 when `crop_fit` is True.
    """
    if not shutil.which("ffmpeg"):
        return input_bytes

    crop_x = max(0, min(100, int(crop_x)))
    crop_y = max(0, min(100, int(crop_y)))
    crop_zoom = max(1.0, min(3.0, float(crop_zoom or 1.0)))

    with tempfile.NamedTemporaryFile(suffix=".src", delete=False) as src, \
         tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as dst:
        src_path, dst_path = src.name, dst.name
        src.write(input_bytes)

    try:
        if crop_fit:
            vf = (
                "scale=720:720:force_original_aspect_ratio=decrease,"
                "setsar=1,"
                "pad=720:720:(ow-iw)/2:(oh-ih)/2:color=0x09090b,"
                "scale=trunc(iw/2)*2:trunc(ih/2)*2"
            )
        else:
            vf = (
                f"crop='trunc(min(iw,ih)/{crop_zoom:.4f}/2)*2':'trunc(min(iw,ih)/{crop_zoom:.4f}/2)*2':"
                f"'(iw-ow)*{crop_x}/100':'(ih-oh)*{crop_y}/100',"
                f"setsar=1,"
                f"scale='min(720,iw)':'min(720,ih)',"
                f"scale=trunc(iw/2)*2:trunc(ih/2)*2"
            )

        cmd = [
            "ffmpeg", "-y", "-i", src_path,
            "-vcodec", "libx264",
            "-profile:v", "baseline", "-level", "3.1",
            "-preset", "veryfast",
            "-crf", "24",
            "-pix_fmt", "yuv420p",
            "-vf", vf,
            "-acodec", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            "-max_muxing_queue_size", "1024",
            dst_path,
        ]
        proc = subprocess.run(cmd, capture_output=True, timeout=120)
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="ignore")[-400:]
            raise HTTPException(400, f"Video conversion failed: {err}")

        with open(dst_path, "rb") as f:
            return f.read()
    finally:
        for p in (src_path, dst_path):
            try:
                os.unlink(p)
            except Exception:
                pass


@api.get("/tricks/feed")
async def tricks_feed(limit: int = 20, offset: int = 0):
    """Global feed — newest tricks across every spot & rider."""
    res = supabase.table('tricks').select('*').order(
        'created_at', desc=True
    ).range(offset, offset + limit - 1).execute()
    tricks = res.data or []
        # Attach uploader photo_url
    unames = list({t['user_id'] for t in tricks if t.get('user_id')})
    user_map = {}
    if unames:
        urs = supabase.table('users').select('username, photo_url').in_('username', unames).execute()
        user_map = {u['username']: u.get('photo_url') for u in (urs.data or [])}
    for t in tricks:
        t['user_photo_url'] = user_map.get(t.get('user_id'))

    

    # Attach spot name for each trick (single roundtrip)
    spot_ids = list({t['spot_id'] for t in tricks if t.get('spot_id')})
    spot_map = {}
    if spot_ids:
        srs = supabase.table('spots').select('id, name').in_('id', spot_ids).execute()
        spot_map = {s['id']: s['name'] for s in (srs.data or [])}
        # In tricks_feed (replace lines 1130-1139):
    for t in tricks:
        if not t.get('spot_id'):
            t['spot_removed'] = False
            t['spot_name'] = t.get('spot_name') or 'Street / Freestyle'
        else:
            live_name = spot_map.get(t.get('spot_id'))
            if live_name:
                t['spot_name'] = live_name
                t['spot_removed'] = False
            else:
                t['spot_removed'] = True
                t['spot_name'] = t.get('spot_name') or 'Unknown spot'

    return _attach_comment_counts(tricks)


@api.get("/tricks/my-tips")
async def my_tipped_tricks(current_user: dict = Depends(get_current_user)):
    """Which tricks the current user has already tipped (so the UI can grey the button)."""
    res = supabase.table('trick_tips').select('trick_id').eq(
        'tipper_id', current_user['username']
    ).execute()
    return {"tipped_trick_ids": [t['trick_id'] for t in (res.data or [])]}


@api.get("/tricks/spot/{spot_id}")
async def tricks_at_spot(spot_id: str, current_user: Optional[dict] = Depends(get_optional_user)):
    res = supabase.table('tricks').select('*').eq(
        'spot_id', spot_id
    ).order('created_at', desc=True).execute()
    blocked = _blocked_set(current_user['username'] if current_user else None)
    tricks = _visible(res.data or [], blocked)
    unames = list({t['user_id'] for t in tricks if t.get('user_id')})
    user_map = {}
    if unames:
        urs = supabase.table('users').select('username, photo_url').in_('username', unames).execute()
        user_map = {u['username']: u.get('photo_url') for u in (urs.data or [])}
    for t in tricks:
        t['user_photo_url'] = user_map.get(t.get('user_id'))
    return _attach_comment_counts(_attach_spot_names(tricks), blocked)


@api.get("/tricks/user/{username}")
async def tricks_by_user(username: str):
    username = username.lower().strip()
    res = supabase.table('tricks').select('*').eq(
        'user_id', username
    ).order('created_at', desc=True).execute()
    tricks = res.data or []
        # Attach uploader photo_url
    unames = list({t['user_id'] for t in tricks if t.get('user_id')})
    user_map = {}
    if unames:
        urs = supabase.table('users').select('username, photo_url').in_('username', unames).execute()
        user_map = {u['username']: u.get('photo_url') for u in (urs.data or [])}
    for t in tricks:
        t['user_photo_url'] = user_map.get(t.get('user_id'))
    # Attach spot name for the profile page
    spot_ids = list({t['spot_id'] for t in tricks if t.get('spot_id')})
    spot_map = {}
    if spot_ids:
        srs = supabase.table('spots').select('id, name').in_('id', spot_ids).execute()
        spot_map = {s['id']: s['name'] for s in (srs.data or [])}
    for t in tricks:
        t['spot_name'] = spot_map.get(t.get('spot_id'), 'Unknown spot')
    return tricks


@api.post("/tricks")
async def create_trick(
    trick_name: str = Form(...),
    caption: str = Form(""),
    spot_id: Optional[str] = Form(None),
    tagged_users: str = Form(""),
    duration_seconds: float = Form(...),
    crop_x: int = Form(50),
    crop_y: int = Form(50),
    crop_zoom: float = Form(1.0),
    crop_fit: bool = Form(False),
    video: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
):
    trick_name = trick_name.strip()[:60]
    if not trick_name:
        raise HTTPException(400, "Trick name required")
    if duration_seconds < MIN_TRICK_SECONDS or duration_seconds > MAX_TRICK_SECONDS:
        raise HTTPException(400, f"Video must be {MIN_TRICK_SECONDS}-{MAX_TRICK_SECONDS} seconds")

    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    recent = supabase.table('tricks').select('id', count='exact').eq(
        'user_id', current_user['username']
    ).gte('created_at', cutoff).execute()
    if (recent.count or 0) >= DAILY_TRICK_LIMIT:
        raise HTTPException(429, f"Daily limit reached ({DAILY_TRICK_LIMIT} tricks/24h). Come back tomorrow.")

    clean_spot_id = (spot_id or '').strip() or None
    spot_info = {}
    if clean_spot_id:
        spot_res = supabase.table('spots').select('id, name, lat, lng').eq('id', clean_spot_id).execute()
        if not spot_res.data:
            raise HTTPException(404, "Spot not found")
        spot_info = spot_res.data[0]

    video_bytes = await video.read()
    if len(video_bytes) > MAX_VIDEO_BYTES:
        raise HTTPException(400, f"Video too big (max {MAX_VIDEO_BYTES // (1024*1024)}MB)")
    if len(video_bytes) < 1024:
        raise HTTPException(400, "Video is empty or corrupt")

    try:
        video_bytes = transcode_to_mp4_h264(
            video_bytes,
            crop_x=crop_x,
            crop_y=crop_y,
            crop_zoom=crop_zoom,
            crop_fit=crop_fit,
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, f"Could not process video: {e}")

    if len(video_bytes) < 1024:
        raise HTTPException(400, "Video is empty after conversion")

    video_key = f"{current_user['username']}/{uuid.uuid4().hex}.mp4"
    try:
        supabase.storage.from_("tricks").upload(
            video_key, video_bytes, {"content-type": "video/mp4"},
        )
    except Exception as e:
        raise HTTPException(500, f"Upload failed: {e}")
    video_url = supabase.storage.from_("tricks").get_public_url(video_key)

    tag_list = [u.strip().lstrip('@').lower() for u in tagged_users.split(',') if u.strip()]
    tag_list = list({t for t in tag_list if t and t != current_user['username']})[:10]
    if tag_list:
        existing = supabase.table('users').select('username').in_('username', tag_list).execute()
        tag_list = [u['username'] for u in (existing.data or [])]

    reward = TRICK_REWARD if clean_spot_id else TRICK_FREESTYLE_REWARD
    trick_id = str(uuid.uuid4())
    trick_data = {
        'id': trick_id,
        'user_id': current_user['username'],
        'spot_id': clean_spot_id,
        'trick_name': trick_name,
        'caption': (caption or '').strip()[:280] or None,
        'video_url': video_url,
        'duration_seconds': float(duration_seconds),
        'tagged_users': tag_list,
        'tips_received': 0,
        'created_at': datetime.now(timezone.utc).isoformat(),
        'spot_name': spot_info.get('name') or 'Street / Freestyle',
        'spot_lat': spot_info.get('lat'),
        'spot_lng': spot_info.get('lng'),
        'spot_status': 'active' if clean_spot_id else 'none',
    }
    supabase.table('tricks').insert(trick_data).execute()

    new_balance = (current_user.get('wallet_balance') or 0) + reward
    supabase.table('users').update({'wallet_balance': new_balance}).eq(
        'username', current_user['username']
    ).execute()
    supabase.table('transactions').insert({
        'id': str(uuid.uuid4()),
        'sender_id': 'SOLRIDE_TRICKS',
        'receiver_id': current_user['username'],
        'amount': reward,
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'type': 'trick_reward',
    }).execute()

    return {"trick": trick_data, "earned": reward, "new_balance": new_balance}

@api.post("/tricks/{trick_id}/tip")
async def tip_trick(trick_id: str, current_user: dict = Depends(get_current_user)):
    """Send 1 DFQ to the trick creator. One tip per user per trick."""
    trick_res = supabase.table('tricks').select('*').eq('id', trick_id).execute()
    if not trick_res.data:
        raise HTTPException(404, "Trick not found")
    trick = trick_res.data[0]

    if trick['user_id'] == current_user['username']:
        raise HTTPException(400, "Can't tip your own trick")

    balance = current_user.get('wallet_balance') or 0
    if balance < TIP_AMOUNT:
        raise HTTPException(400, f"Need {TIP_AMOUNT} DFQ to tip")

    # Already tipped?
    dup = supabase.table('trick_tips').select('id').eq(
        'trick_id', trick_id
    ).eq('tipper_id', current_user['username']).execute()
    if dup.data:
        raise HTTPException(400, "Already tipped this trick")

    # Insert tip
    supabase.table('trick_tips').insert({
        'id': str(uuid.uuid4()),
        'trick_id': trick_id,
        'tipper_id': current_user['username'],
        'amount': TIP_AMOUNT,
        'created_at': datetime.now(timezone.utc).isoformat(),
    }).execute()

    # Move DFQ tipper → creator
    supabase.table('users').update({'wallet_balance': balance - TIP_AMOUNT}).eq(
        'username', current_user['username']
    ).execute()
    creator_res = supabase.table('users').select('wallet_balance').eq(
        'username', trick['user_id']
    ).execute()
    if creator_res.data:
        creator_balance = creator_res.data[0].get('wallet_balance') or 0
        supabase.table('users').update({
            'wallet_balance': creator_balance + TIP_AMOUNT
        }).eq('username', trick['user_id']).execute()

    # Bump aggregate on trick
    new_tips = (trick.get('tips_received') or 0) + TIP_AMOUNT
    supabase.table('tricks').update({'tips_received': new_tips}).eq('id', trick_id).execute()

    # Log tx
    supabase.table('transactions').insert({
        'id': str(uuid.uuid4()),
        'sender_id': current_user['username'],
        'receiver_id': trick['user_id'],
        'amount': TIP_AMOUNT,
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'type': 'trick_tip',
    }).execute()

    return {"tipped": TIP_AMOUNT, "new_tips_total": new_tips}


@api.delete("/tricks/{trick_id}")
async def delete_trick(trick_id: str, current_user: dict = Depends(get_current_user)):
    res = supabase.table('tricks').select('user_id, video_url').eq('id', trick_id).execute()
    if not res.data:
        raise HTTPException(404, "Trick not found")
    owner = (res.data[0].get('user_id') or '').lower()
    if owner != current_user['username'].lower():
        raise HTTPException(403, "Not your trick")
    try:
        vurl = res.data[0].get('video_url', '')
        if '/tricks/' in vurl:
            key = vurl.split('/tricks/', 1)[1].split('?')[0]
            supabase.storage.from_("tricks").remove([key])
    except Exception:
        pass
    supabase.table('trick_comments').delete().eq('trick_id', trick_id).execute()
    supabase.table('trick_saves').delete().eq('trick_id', trick_id).execute()
    supabase.table('tricks').delete().eq('id', trick_id).execute()
    return {"message": "Trick removed"}

# ============ TRICK SOCIAL: comments, saves, top hype ============
MAX_COMMENT_LENGTH = 300


class TrickCommentIn(BaseModel):
    content: str


def _attach_spot_names(tricks):
    spot_ids = list({t['spot_id'] for t in tricks if t.get('spot_id')})
    names = {}
    if spot_ids:
        srs = supabase.table('spots').select('id, name').in_('id', spot_ids).execute()
        names = {s['id']: s['name'] for s in (srs.data or [])}
    for t in tricks:
        if not t.get('spot_id'):
            t['spot_removed'] = False
            t['spot_name'] = t.get('spot_name') or 'Street / Freestyle'
        else:
            t['spot_removed'] = t.get('spot_id') not in names
            t['spot_name'] = names.get(t.get('spot_id')) or t.get('spot_name') or 'Unknown spot'
    return tricks


def _attach_comment_counts(tricks, blocked=frozenset()):
    ids = [t['id'] for t in tricks]
    counts = {}
    if ids:
        r = supabase.table('trick_comments').select('trick_id, username').in_('trick_id', ids).execute()
        for c in (r.data or []):
            if c.get('username') in blocked:
                continue
            counts[c['trick_id']] = counts.get(c['trick_id'], 0) + 1
    for t in tricks:
        t['comments_count'] = counts.get(t['id'], 0)
    return tricks


@api.get("/tricks/top")
async def top_tricks(period: str = "day", limit: int = 20, current_user: Optional[dict] = Depends(get_optional_user)):
    """Most DFQ-hyped tricks in the last 24h ('day') or 7 days ('week')."""
    if period not in ("day", "week"):
        raise HTTPException(400, "period must be 'day' or 'week'")
    hours = 24 * 7 if period == "week" else 24
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    tips = supabase.table('trick_tips').select('trick_id, amount').gte('created_at', cutoff).execute()
    totals = {}
    for tip in (tips.data or []):
        totals[tip['trick_id']] = totals.get(tip['trick_id'], 0) + float(tip.get('amount') or 0)
    blocked = _blocked_set(current_user['username'] if current_user else None)
    if not totals:
        # No tips in period — fall back to most-tipped overall
        res = supabase.table('tricks').select('*').order('tips_received', desc=True).limit(limit).execute()
        tricks = _visible(res.data or [], blocked)
        unames = list({t['user_id'] for t in tricks if t.get('user_id')})
        user_map = {}
        if unames:
            urs = supabase.table('users').select('username, photo_url').in_('username', unames).execute()
            user_map = {u['username']: u.get('photo_url') for u in (urs.data or [])}
        for t in tricks:
            t['user_photo_url'] = user_map.get(t.get('user_id'))
        return _attach_comment_counts(_attach_spot_names(tricks), blocked)
    top_ids = sorted(totals, key=totals.get, reverse=True)[:max(1, min(limit, 50))]
    tricks = _visible(supabase.table('tricks').select('*').in_('id', top_ids).execute().data or [], blocked)
    for t in tricks:
        t['period_tips'] = totals.get(t['id'], 0)
    tricks.sort(key=lambda t: t['period_tips'], reverse=True)
    # Attach uploader avatars
    unames = list({t['user_id'] for t in tricks if t.get('user_id')})
    user_map = {}
    if unames:
        urs = supabase.table('users').select('username, photo_url').in_('username', unames).execute()
        user_map = {u['username']: u.get('photo_url') for u in (urs.data or [])}
    for t in tricks:
        t['user_photo_url'] = user_map.get(t.get('user_id'))
    return _attach_comment_counts(_attach_spot_names(tricks), blocked)


@api.get("/tricks/my-saves")
async def my_saved_tricks(current_user: dict = Depends(get_current_user)):
    res = supabase.table('trick_saves').select('trick_id').eq('username', current_user['username']).execute()
    return {"saved_trick_ids": [s['trick_id'] for s in (res.data or [])]}


@api.get("/tricks/saved/list")
async def list_saved_tricks(current_user: dict = Depends(get_current_user)):
    res = supabase.table('trick_saves').select('trick_id, created_at').eq('username', current_user['username']).order('created_at', desc=True).execute()
    trick_ids = [s['trick_id'] for s in (res.data or []) if s.get('trick_id')]
    if not trick_ids:
        return []
    tres = supabase.table('tricks').select('*').in_('id', trick_ids).execute()
    tricks = tres.data or []
    id_order = {tid: i for i, tid in enumerate(trick_ids)}
    tricks.sort(key=lambda t: id_order.get(t.get('id'), 9999))
    unames = list({t['user_id'] for t in tricks if t.get('user_id')})
    user_map = {}
    if unames:
        urs = supabase.table('users').select('username, photo_url').in_('username', unames).execute()
        user_map = {u['username']: u.get('photo_url') for u in (urs.data or [])}
    for t in tricks:
        t['user_photo_url'] = user_map.get(t.get('user_id'))
    blocked = _blocked_set(current_user['username'])
    return _attach_comment_counts(_attach_spot_names(tricks), blocked)


@api.post("/tricks/{trick_id}/save")
async def toggle_save_trick(trick_id: str, current_user: dict = Depends(get_current_user)):
    me = current_user['username']
    if not supabase.table('tricks').select('id').eq('id', trick_id).execute().data:
        raise HTTPException(404, "Trick not found")
    existing = supabase.table('trick_saves').select('id').eq('trick_id', trick_id).eq('username', me).execute()
    if existing.data:
        supabase.table('trick_saves').delete().eq('id', existing.data[0]['id']).execute()
        return {"saved": False}
    supabase.table('trick_saves').insert({
        'id': str(uuid.uuid4()),
        'trick_id': trick_id,
        'username': me,
        'created_at': datetime.now(timezone.utc).isoformat(),
    }).execute()
    return {"saved": True}


@api.get("/tricks/{trick_id}/comments")
async def get_trick_comments(trick_id: str, current_user: Optional[dict] = Depends(get_optional_user)):
    res = supabase.table('trick_comments').select('*').eq('trick_id', trick_id).order('created_at').limit(200).execute()
    blocked = _blocked_set(current_user['username'] if current_user else None)
    return [c for c in (res.data or []) if c.get('username') not in blocked]


@api.post("/tricks/{trick_id}/comments")
async def add_trick_comment(trick_id: str, body: TrickCommentIn, current_user: dict = Depends(get_current_user)):
    content = body.content.strip()
    if not content:
        raise HTTPException(400, "Comment is empty")
    if len(content) > MAX_COMMENT_LENGTH:
        raise HTTPException(400, f"Max {MAX_COMMENT_LENGTH} characters")
    if profanity.contains_profanity(content.lower()):
        raise HTTPException(400, "Keep it clean, that comment has blocked words")
    trick = supabase.table('tricks').select('user_id').eq('id', trick_id).execute()
    if not trick.data:
        raise HTTPException(404, "Trick not found")
    me = current_user['username']
    if _is_blocked(me, trick.data[0]['user_id']):
        raise HTTPException(403, "You can't comment on this trick")
    row = {
        'id': str(uuid.uuid4()),
        'trick_id': trick_id,
        'username': me,
        'content': content,
        'created_at': datetime.now(timezone.utc).isoformat(),
    }
    supabase.table('trick_comments').insert(row).execute()
    return row


@api.delete("/tricks/comments/{comment_id}")
async def delete_trick_comment(comment_id: str, current_user: dict = Depends(get_current_user)):
    res = supabase.table('trick_comments').select('id, username, trick_id').eq('id', comment_id).execute()
    if not res.data:
        raise HTTPException(404, "Comment not found")
    c = res.data[0]
    me = current_user['username']
    if c['username'] != me:
        owner = supabase.table('tricks').select('user_id').eq('id', c['trick_id']).execute()
        if not owner.data or owner.data[0]['user_id'] != me:
            raise HTTPException(403, "Not your comment")
    supabase.table('trick_comments').delete().eq('id', comment_id).execute()
    return {"ok": True}

            
            
      # ============ PROFILES + DIRECT MESSAGES ============

@api.post("/users/me/photo")
async def upload_avatar(photo: UploadFile = File(...), current_user: dict = Depends(get_current_user)):
    data = await photo.read()
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(400, "Image too large (max 5MB)")
    ext = (photo.filename or "jpg").split(".")[-1].lower()
    if ext not in ("jpg", "jpeg", "png", "webp"):
        ext = "jpg"
    key = f"{current_user['username']}/{uuid.uuid4().hex}.{ext}"
    try:
        supabase.storage.from_("avatars").upload(key, data, {"content-type": photo.content_type or f"image/{ext}"})
    except Exception as e:
        raise HTTPException(500, f"Upload failed: {e}")
    url = supabase.storage.from_("avatars").get_public_url(key)
    supabase.table('users').update({'photo_url': url}).eq('username', current_user['username']).execute()
    return {"photo_url": url}


@api.get("/users/search")
async def search_users(q: str = "", current_user: dict = Depends(get_current_user)):
    q = (q or "").strip().lower()
    if len(q) < 2:
        return []
    res = supabase.table('users').select('username, photo_url, deck_company').ilike('username', f"%{q}%").limit(10).execute()
    return [u for u in (res.data or []) if u['username'] != current_user['username']]


def _pair(a: str, b: str):
    a, b = a.lower(), b.lower()
    return (a, b) if a < b else (b, a)

def _is_blocked(u1: str, u2: str) -> bool:
    r = supabase.table('blocks').select('id').or_(
        f"and(blocker.eq.{u1},blocked.eq.{u2}),and(blocker.eq.{u2},blocked.eq.{u1})"
    ).execute()
    return bool(r.data)

def _in_convo(cid: str, me: str) -> dict:
    c = supabase.table('conversations').select('*').eq('id', cid).execute()
    if not c.data:
        raise HTTPException(404, "Conversation not found")
    convo = c.data[0]
    if me not in (convo['user_lo'], convo['user_hi']):
        raise HTTPException(403, "Not your conversation")
    return convo


@api.get("/conversations")
async def list_conversations(current_user: dict = Depends(get_current_user)):
    me = current_user['username'].lower()
    res = supabase.table('conversations').select('*').or_(
        f"user_lo.eq.{me},user_hi.eq.{me}"
    ).order('last_message_at', desc=True).execute()
    out = []
    for c in (res.data or []):
        other = c['user_hi'] if c['user_lo'] == me else c['user_lo']
        last = supabase.table('dm_messages').select('body, created_at')\
            .eq('conversation_id', c['id']).order('created_at', desc=True).limit(1).execute()
        u = supabase.table('users').select('photo_url').eq('username', other).execute()
        out.append({
            'id': c['id'],
            'other_user': other,
            'other_photo': (u.data[0]['photo_url'] if u.data else None),
            'last_message': (last.data[0]['body'] if last.data else None),
            'last_at': (last.data[0]['created_at'] if last.data else c['created_at']),
        })
    return out


class StartConversation(BaseModel):
    username: str

@api.post("/conversations")
async def start_conversation(data: StartConversation, current_user: dict = Depends(get_current_user)):
    me = current_user['username'].lower()
    other = data.username.lower().strip().lstrip('@')
    if other == me:
        raise HTTPException(400, "Can't message yourself")
    if not supabase.table('users').select('username').eq('username', other).execute().data:
        raise HTTPException(404, "User not found")
    if _is_blocked(me, other):
        raise HTTPException(403, "Messaging unavailable")
    lo, hi = _pair(me, other)
    found = supabase.table('conversations').select('*').eq('user_lo', lo).eq('user_hi', hi).execute()
    if found.data:
        return {"id": found.data[0]['id'], "other_user": other}
    cid = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    supabase.table('conversations').insert({
        'id': cid, 'user_lo': lo, 'user_hi': hi, 'created_at': now, 'last_message_at': now,
    }).execute()
    return {"id": cid, "other_user": other}


@api.get("/conversations/{cid}/messages")
async def get_dm_messages(cid: str, limit: int = 50, current_user: dict = Depends(get_current_user)):
    me = current_user['username'].lower()
    _in_convo(cid, me)
    res = supabase.table('dm_messages').select('*').eq('conversation_id', cid)\
        .order('created_at', desc=False).limit(limit).execute()
    supabase.table('dm_messages').update({'read_at': datetime.now(timezone.utc).isoformat()})\
        .eq('conversation_id', cid).neq('sender_id', me).is_('read_at', 'null').execute()
    return res.data or []


class SendMessage(BaseModel):
    body: str

@api.post("/conversations/{cid}/messages")
async def send_dm_message(cid: str, data: SendMessage, current_user: dict = Depends(get_current_user)):
    me = current_user['username'].lower()
    convo = _in_convo(cid, me)
    other = convo['user_hi'] if convo['user_lo'] == me else convo['user_lo']
    if _is_blocked(me, other):
        raise HTTPException(403, "Messaging unavailable")
    body = (data.body or "").strip()
    if not body:
        raise HTTPException(400, "Empty message")
    body = body[:1000]
    mid = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    supabase.table('dm_messages').insert({
        'id': mid, 'conversation_id': cid, 'sender_id': me, 'body': body, 'created_at': now,
    }).execute()
    supabase.table('conversations').update({'last_message_at': now}).eq('id', cid).execute()
    return {"id": mid, "sender_id": me, "body": body, "created_at": now}


class BlockUser(BaseModel):
    username: str

@api.post("/blocks")
async def block_user(data: BlockUser, current_user: dict = Depends(get_current_user)):
    me = current_user['username'].lower()
    other = data.username.lower().strip().lstrip('@')
    if other == me:
        raise HTTPException(400, "Can't block yourself")
    try:
        supabase.table('blocks').insert({
            'id': str(uuid.uuid4()), 'blocker': me, 'blocked': other,
            'created_at': datetime.now(timezone.utc).isoformat(),
        }).execute()
    except Exception:
        pass
    return {"ok": True}


class ReportDM(BaseModel):
    reported_user: Optional[str] = None
    message_id: Optional[str] = None
    reason: Optional[str] = "inappropriate"

@api.post("/dm/report")
async def report_dm(data: ReportDM, current_user: dict = Depends(get_current_user)):
    supabase.table('dm_reports').insert({
        'id': str(uuid.uuid4()),
        'reporter': current_user['username'].lower(),
        'reported_user': (data.reported_user or '').lower() or None,
        'message_id': data.message_id,
        'reason': data.reason,
        'created_at': datetime.now(timezone.utc).isoformat(),
    }).execute()
    return {"ok": True}  

REPORTABLE = {"trick": "tricks", "spot": "spots"}
AUTO_HIDE_REPORTS = 3

@api.post("/reports")
async def report_content(data: ContentReport, current_user: dict = Depends(get_current_user)):
    table = REPORTABLE.get(data.content_type)
    if not table:
        raise HTTPException(400, "Unknown content type")
    if not supabase.table(table).select('id').eq('id', data.content_id).execute().data:
        raise HTTPException(404, "Content not found")
    try:
        supabase.table('content_reports').insert({
            'id': str(uuid.uuid4()), 'content_type': data.content_type, 'content_id': data.content_id,
            'reporter': current_user['username'], 'reason': (data.reason or 'inappropriate')[:200],
            'status': 'open', 'created_at': datetime.now(timezone.utc).isoformat(),
        }).execute()
    except Exception:
        raise HTTPException(400, "Already reported")
    count = supabase.table('content_reports').select('id', count='exact').eq('content_type', data.content_type)\
        .eq('content_id', data.content_id).eq('status', 'open').execute()
    if (count.count or 0) >= AUTO_HIDE_REPORTS:
        supabase.table(table).update({'hidden': True}).eq('id', data.content_id).execute()
    return {"ok": True}

def _delete_trick_fully(trick_id):
    res = supabase.table('tricks').select('video_url').eq('id', trick_id).execute()
    if res.data:
        key = _storage_key(res.data[0].get('video_url', ''), 'tricks')
        if key:
            _safe(lambda: supabase.storage.from_("tricks").remove([key]))
    _safe(lambda: supabase.table('trick_tips').delete().eq('trick_id', trick_id).execute())
    _safe(lambda: supabase.table('trick_comments').delete().eq('trick_id', trick_id).execute())
    _safe(lambda: supabase.table('trick_saves').delete().eq('trick_id', trick_id).execute())
    supabase.table('tricks').delete().eq('id', trick_id).execute()

def _delete_spot_fully(spot_id):
    res = supabase.table('spots').select('photos').eq('id', spot_id).execute()
    if res.data:
        keys = [k for k in (_storage_key(p, 'spot-photos') for p in (res.data[0].get('photos') or [])) if k]
        if keys:
            _safe(lambda: supabase.storage.from_("spot-photos").remove(keys))
    _safe(lambda: supabase.table('tricks').update({'spot_status': 'removed'}).eq('spot_id', spot_id).execute())
    supabase.table('spots').delete().eq('id', spot_id).execute()

@api.delete("/users/me")
async def delete_my_account(data: DeleteAccount, current_user: dict = Depends(get_current_user)):
    me, uid = current_user['username'], current_user['id']
    row = supabase.table('users').select('hashed_password').eq('username', me).execute()
    if not row.data or not verify_password(data.password, row.data[0]['hashed_password']):
        raise HTTPException(400, "Wrong password")
    t = _safe(lambda: supabase.table('tricks').select('id').eq('user_id', me).execute())
    for x in ((t and t.data) or []):
        _safe(lambda tid=x['id']: _delete_trick_fully(tid))
    _safe(lambda: supabase.table('trick_tips').delete().eq('tipper_id', me).execute())
    _safe(lambda: supabase.table('trick_comments').delete().eq('username', me).execute())
    _safe(lambda: supabase.table('trick_saves').delete().eq('username', me).execute())
    s = _safe(lambda: supabase.table('spots').select('id').eq('user_id', me).execute())
    for x in ((s and s.data) or []):
        _safe(lambda sid=x['id']: _delete_spot_fully(sid))
    for bucket in ("tricks", "avatars"):
        files = _safe(lambda b=bucket: supabase.storage.from_(b).list(me)) or []
        keys = [f"{me}/{f['name']}" for f in files if f.get('name')]
        if keys:
            _safe(lambda b=bucket, k=keys: supabase.storage.from_(b).remove(k))
    _safe(lambda: supabase.table('message_reports').delete().eq('reporter_id', uid).execute())
    _safe(lambda: supabase.table('messages').delete().eq('user_id', uid).execute())
    c = _safe(lambda: supabase.table('conversations').select('id').or_(f"user_lo.eq.{me},user_hi.eq.{me}").execute())
    cids = [x['id'] for x in ((c and c.data) or [])]
    if cids:
        _safe(lambda: supabase.table('dm_messages').delete().in_('conversation_id', cids).execute())
        _safe(lambda: supabase.table('conversations').delete().in_('id', cids).execute())
    _safe(lambda: supabase.table('dm_reports').delete().eq('reporter', me).execute())
    _safe(lambda: supabase.table('blocks').delete().or_(f"blocker.eq.{me},blocked.eq.{me}").execute())
    _safe(lambda: supabase.table('content_reports').delete().eq('reporter', me).execute())
    _safe(lambda: supabase.table('rides').delete().eq('user_id', me).execute())
    _safe(lambda: supabase.table('rider_locations').delete().eq('username', me).execute())
    _safe(lambda: supabase.table('chat_bans').delete().eq('user_id', uid).execute())
    _safe(lambda: supabase.table('transactions').delete().or_(f"sender_id.eq.{me},receiver_id.eq.{me}").execute())
    supabase.table('users').delete().eq('username', me).execute()
    return {"deleted": True}
        
            
async def get_admin_user(current_user: dict = Depends(get_current_user)):
    if not current_user.get('is_admin'):
        raise HTTPException(status_code=403, detail="Admin only")
    return current_user

@api.get("/admin/stats")
async def admin_stats(admin: dict = Depends(get_admin_user)):
    users = supabase.table('users').select('id', count='exact').execute()
    spots = supabase.table('spots').select('id', count='exact').execute()
    rides = supabase.table('rides').select('id', count='exact').eq('status', 'completed').execute()
    messages = supabase.table('messages').select('id', count='exact').execute()
    reports = supabase.table('message_reports').select('id', count='exact').execute()
    content_reports = supabase.table('content_reports').select('id', count='exact').eq('status', 'open').execute()

    total_dfq_row = supabase.table('users').select('wallet_balance').execute()
    total_dfq = sum([(r.get('wallet_balance') or 0) for r in total_dfq_row.data])

    return {
        "users": users.count or 0,
        "spots": spots.count or 0,
        "rides": rides.count or 0,
        "messages": messages.count or 0,
        "reports": (reports.count or 0) + (content_reports.count or 0),
        "total_dfq": round(total_dfq, 2)
    }


@api.get("/admin/users")
async def admin_list_users(admin: dict = Depends(get_admin_user)):
    res = supabase.table('users').select(
        'id, username, wallet_balance, is_admin, deck_size, deck_company, fav_trick, fav_spot, self_comment, birth_date, created_at'
    ).order('created_at', desc=True).limit(200).execute()
    return res.data

class AdminGrantDFQ(BaseModel):
    amount: float
    reason: Optional[str] = "admin grant"


@api.post("/admin/users/{username}/grant-dfq")
async def admin_grant_dfq(username: str, data: AdminGrantDFQ, admin: dict = Depends(get_admin_user)):
    username = username.lower().strip()
    res = supabase.table('users').select('wallet_balance').eq('username', username).execute()
    if not res.data:
        raise HTTPException(404, "User not found")

    new_balance = (res.data[0]['wallet_balance'] or 0) + data.amount
    supabase.table('users').update({'wallet_balance': new_balance}).eq('username', username).execute()

    supabase.table('transactions').insert({
        'id': str(uuid.uuid4()),
        'sender_id': 'SOLRIDE_ADMIN',
        'receiver_id': username,
        'amount': data.amount,
        'timestamp': datetime.now(timezone.utc).isoformat(),
        'type': 'admin_grant'
    }).execute()

    return {"success": True, "new_balance": new_balance}


class AdminBan(BaseModel):
    hours: int = 24
    reason: Optional[str] = "admin action"


@api.post("/admin/users/{username}/ban-chat")
async def admin_ban_chat(username: str, data: AdminBan, admin: dict = Depends(get_admin_user)):
    username = username.lower().strip()
    user_res = supabase.table('users').select('id').eq('username', username).execute()
    if not user_res.data:
        raise HTTPException(404, "User not found")

    user_id = user_res.data[0]['id']
    banned_until = (datetime.now(timezone.utc) + timedelta(hours=data.hours)).isoformat()

    supabase.table('chat_bans').upsert({
        'user_id': user_id,
        'strike_count': 99,  # marks it as admin-issued
        'banned_until': banned_until,
        'last_offense': data.reason,
        'updated_at': datetime.now(timezone.utc).isoformat()
    }).execute()

    return {"success": True, "banned_until": banned_until}


@api.post("/admin/users/{username}/unban-chat")
async def admin_unban_chat(username: str, admin: dict = Depends(get_admin_user)):
    username = username.lower().strip()
    user_res = supabase.table('users').select('id').eq('username', username).execute()
    if not user_res.data:
        raise HTTPException(404, "User not found")
    user_id = user_res.data[0]['id']
    supabase.table('chat_bans').delete().eq('user_id', user_id).execute()
    return {"success": True}


@api.delete("/admin/spots/{spot_id}")
async def admin_delete_spot(spot_id: str, admin: dict = Depends(get_admin_user)):
    _delete_spot_fully(spot_id)
    return {"success": True}


@api.delete("/admin/tricks/{trick_id}")
async def admin_delete_trick(trick_id: str, admin: dict = Depends(get_admin_user)):
    _delete_trick_fully(trick_id)
    return {"success": True}


@api.delete("/admin/messages/{message_id}")
async def admin_delete_message(message_id: str, admin: dict = Depends(get_admin_user)):
    supabase.table('messages').update({'hidden': True, 'flagged': True}).eq('id', message_id).execute()
    return {"success": True}


@api.get("/admin/reports")
async def admin_list_reports(admin: dict = Depends(get_admin_user)):
    reports = supabase.table('message_reports').select('*').order('created_at', desc=True).limit(100).execute()
    # Enrich with message content
    enriched = []
    for r in reports.data:
        msg_res = supabase.table('messages').select('id, username, content, hidden, flagged, created_at').eq('id', r['message_id']).execute()
        r['message'] = msg_res.data[0] if msg_res.data else None
        enriched.append(r)
    return enriched

@api.get("/admin/content-reports")
async def admin_content_reports(admin: dict = Depends(get_admin_user)):
    reps = supabase.table('content_reports').select('*').eq('status', 'open').order('created_at', desc=True).limit(100).execute()
    out = []
    for r in (reps.data or []):
        if r['content_type'] == 'trick':
            c = supabase.table('tricks').select('id, user_id, trick_name, video_url, hidden').eq('id', r['content_id']).execute()
        else:
            c = supabase.table('spots').select('id, user_id, name, hidden').eq('id', r['content_id']).execute()
        r['content'] = c.data[0] if c.data else None
        out.append(r)
    return out

@api.post("/admin/content-reports/{report_id}/resolve")
async def admin_resolve_content_report(report_id: str, data: ResolveReport, admin: dict = Depends(get_admin_user)):
    rep = supabase.table('content_reports').select('*').eq('id', report_id).execute()
    if not rep.data:
        raise HTTPException(404, "Report not found")
    r = rep.data[0]
    if data.action == 'remove':
        (_delete_trick_fully if r['content_type'] == 'trick' else _delete_spot_fully)(r['content_id'])
    elif data.action == 'dismiss':
        _safe(lambda: supabase.table(REPORTABLE[r['content_type']]).update({'hidden': False}).eq('id', r['content_id']).execute())
    else:
        raise HTTPException(400, "action must be remove or dismiss")
    supabase.table('content_reports').update({'status': 'resolved'}).eq('content_type', r['content_type'])\
        .eq('content_id', r['content_id']).execute()
    return {"ok": True}
       
@api.get("/notifications")
async def get_notifications(current_user: dict = Depends(get_current_user)):
    me = current_user['username'].lower()
    items = []

    my_tricks_res = _safe(lambda: supabase.table('tricks').select('id, trick_name').eq('user_id', me).execute())
    my_tricks = {t['id']: t.get('trick_name') or 'your trick' for t in ((my_tricks_res and my_tricks_res.data) or [])}
    my_trick_ids = list(my_tricks.keys())

    if my_trick_ids:
        tips_res = _safe(lambda: supabase.table('trick_tips').select('id, trick_id, tipper_id, amount, created_at')
            .in_('trick_id', my_trick_ids).order('created_at', desc=True).limit(20).execute())
        for tip in ((tips_res and tips_res.data) or []):
            if tip.get('tipper_id') == me:
                continue
            items.append({
                'id': f"tip-{tip['id']}",
                'type': 'hype',
                'actor': tip.get('tipper_id'),
                'text': f"hyped your {my_tricks.get(tip.get('trick_id'), 'trick')} (+{int(tip.get('amount') or 1)} DFQ)",
                'link': '/tricks',
                'created_at': tip.get('created_at'),
            })

        comm_res = _safe(lambda: supabase.table('trick_comments').select('id, trick_id, username, content, created_at')
            .in_('trick_id', my_trick_ids).order('created_at', desc=True).limit(20).execute())
        for c in ((comm_res and comm_res.data) or []):
            if c.get('username') == me:
                continue
            snippet = (c.get('content') or '')[:45]
            items.append({
                'id': f"comment-{c['id']}",
                'type': 'comment',
                'actor': c.get('username'),
                'text': f"commented on {my_tricks.get(c.get('trick_id'), 'your trick')}: \"{snippet}\"",
                'link': '/tricks',
                'created_at': c.get('created_at'),
            })

    my_spots_res = _safe(lambda: supabase.table('spots').select('id, name').eq('user_id', me).execute())
    my_spots = {s['id']: s.get('name') or 'your spot' for s in ((my_spots_res and my_spots_res.data) or [])}
    my_spot_ids = list(my_spots.keys())
    if my_spot_ids:
        spot_tricks_res = _safe(lambda: supabase.table('tricks').select('id, user_id, trick_name, spot_id, created_at')
            .in_('spot_id', my_spot_ids).order('created_at', desc=True).limit(20).execute())
        for st in ((spot_tricks_res and spot_tricks_res.data) or []):
            if st.get('user_id') == me:
                continue
            items.append({
                'id': f"spot-trick-{st['id']}",
                'type': 'spot_trick',
                'actor': st.get('user_id'),
                'text': f"landed {st.get('trick_name')} at {my_spots.get(st.get('spot_id'), 'your spot')}",
                'link': f"/spots/{st.get('spot_id')}",
                'created_at': st.get('created_at'),
            })

    conv_res = _safe(lambda: supabase.table('conversations').select('id, user_lo, user_hi')
        .or_(f"user_lo.eq.{me},user_hi.eq.{me}").execute())
    cids = [c['id'] for c in ((conv_res and conv_res.data) or [])]
    if cids:
        dm_res = _safe(lambda: supabase.table('dm_messages').select('id, conversation_id, sender_id, body, read_at, created_at')
            .in_('conversation_id', cids).neq('sender_id', me).order('created_at', desc=True).limit(15).execute())
        for dm in ((dm_res and dm_res.data) or []):
            items.append({
                'id': f"dm-{dm['id']}",
                'type': 'dm',
                'actor': dm.get('sender_id'),
                'text': f"sent a message: \"{(dm.get('body') or '')[:45]}\"",
                'link': f"/messages/{dm.get('conversation_id')}",
                'created_at': dm.get('created_at'),
                'unread': dm.get('read_at') is None,
            })

    items.sort(key=lambda x: x.get('created_at') or '', reverse=True)
    return items[:40]

SHOP_ITEMS = [
    {
        "id": "solride-skate-tool",
        "name": "SOLRIDE 3D Skate Tool",
        "subtitle": "All-in-one T-tool · Sockets, Allen key & Phillips",
        "description": "Custom SOLRIDE metal skate tool. Redeem with earned DFQ hype points — leave your IG, Telegram, or city so we can arrange handoff/shipping.",
        "price": 100.0,
        "image": "/tool.mp4",
        "badge": "Limited Drop",
        "in_stock": True,
    }
]


class ShopBuyRequest(BaseModel):
    item_id: str
    contact_note: str = ""


@api.get("/shop/items")
async def get_shop_items():
    return SHOP_ITEMS


@api.get("/shop/orders")
async def get_my_shop_orders(current_user: dict = Depends(get_current_user)):
    res = _safe(lambda: supabase.table('shop_orders').select('*')
        .eq('username', current_user['username'])
        .order('created_at', desc=True).limit(50).execute())
    return (res and res.data) or []


@api.post("/shop/buy")
async def buy_shop_item(data: ShopBuyRequest, current_user: dict = Depends(get_current_user)):
    item = next((i for i in SHOP_ITEMS if i["id"] == data.item_id), None)
    if not item:
        raise HTTPException(404, "Item not found")
    if not item.get("in_stock", True):
        raise HTTPException(400, "Out of stock")

    contact = (data.contact_note or "").strip()[:300]
    if len(contact) < 3:
        raise HTTPException(400, "Add your IG, email, or delivery details so we can send your tool")

    price = float(item["price"])
    balance = float(current_user.get("wallet_balance") or 0)
    if balance < price:
        raise HTTPException(400, f"Need {price:g} DFQ (you have {balance:.2f} DFQ)")

    new_balance = round(balance - price, 4)
    now = datetime.now(timezone.utc).isoformat()
    order_id = str(uuid.uuid4())

    supabase.table('users').update({'wallet_balance': new_balance}).eq(
        'username', current_user['username']
    ).execute()

    supabase.table('transactions').insert({
        'id': str(uuid.uuid4()),
        'sender_id': current_user['username'],
        'receiver_id': 'SOLRIDE_SHOP',
        'amount': price,
        'timestamp': now,
        'type': 'shop_purchase',
    }).execute()

    order = {
        'id': order_id,
        'username': current_user['username'],
        'item_id': item['id'],
        'item_name': item['name'],
        'price_dfq': price,
        'contact_note': contact,
        'status': 'pending',
        'created_at': now,
    }
    supabase.table('shop_orders').insert(order).execute()
    return {"ok": True, "order": order, "new_balance": new_balance}

    NEWS_ITEMS = [
    {
        "id": "news-shop-drop-1",
        "tag": "Drop",
        "title": "SOLRIDE 3D Skate Tool Now in the Shop",
        "date": "2026-12-18",
        "summary": "Stack DFQ by riding, pinning spots, and landing clips — then redeem your first real SOLRIDE T-Tool straight from the Shop.",
        "cta_label": "Open Shop",
        "cta_to": "/shop",
    },
    {
        "id": "news-pro-card",
        "tag": "Flow",
        "title": "Road to Level 10: Unlock Your SOLRIDE Pro Card",
        "date": "2026-12-15",
        "summary": "Log 100 clips to reach Level 10, unlock your signed digital Pro Card, and get featured for upcoming IRL flow interviews and physical card drops.",
        "cta_label": "View Profile",
        "cta_to": "/profile",
    },
    {
        "id": "news-freestyle-tricks",
        "tag": "Update",
        "title": "Post Freestyle Clips & Dedicated Spot Pages",
        "date": "2026-12-10",
        "summary": "You can now post clips directly from the Tricks feed with interactive 1:1 crop & zoom, or open any spot page to see every trick landed there.",
        "cta_label": "Watch Tricks",
        "cta_to": "/tricks",
    },
]


@api.get("/news")
async def get_news():
    return NEWS_ITEMS

    # Everything under this line is unvisible to an app.
app.include_router(api)

from starlette.middleware.cors import CORSMiddleware
app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve static frontend files (for Railway deployment)
import os
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

static_folder = os.path.join(os.path.dirname(__file__), "static")
if os.path.exists(static_folder):
    nested_static = os.path.join(static_folder, "static")
    if os.path.exists(nested_static):
        app.mount("/static", StaticFiles(directory=nested_static), name="static")

    @app.get("/{full_path:path}")
    async def serve_frontend(full_path: str):
        file_path = os.path.join(static_folder, full_path)
        if os.path.exists(file_path) and os.path.isfile(file_path):
            return FileResponse(file_path)
        return FileResponse(os.path.join(static_folder, "index.html"))

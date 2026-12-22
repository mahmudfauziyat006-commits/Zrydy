import os
import json
import hashlib
import hmac
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, abort, flash, g, jsonify, redirect, render_template, render_template_string, request, send_from_directory, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix

from zrydy.services.settings import DEFAULT_SETTINGS, dump_user_settings, load_user_settings
from zrydy_storage import MediaStorageError, media_storage

try:
    import psycopg
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool
except ImportError:
    psycopg = None
    dict_row = None
    ConnectionPool = None

app = Flask(__name__)
LEGAL_TERMS_VERSION = '2026-12-21-v2'
LEGAL_PRIVACY_VERSION = '2026-12-21-v2'
_postgres_pool = None
_postgres_pool_pid = None
_postgres_pool_lock = threading.Lock()
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
APP_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = Path(os.environ.get('UPLOAD_PATH', str(APP_DIR / 'uploads')))
UPLOAD_FOLDER.mkdir(exist_ok=True)
PRIVATE_UPLOAD_FOLDER = Path(os.environ.get('PRIVATE_UPLOAD_PATH', str(APP_DIR / 'private_uploads')))

PRIVATE_UPLOAD_FOLDER.mkdir(exist_ok=True)


def save_media_upload(upload, scope, local_directory):
    """Store uploads remotely when configured, otherwise use legacy local storage."""
    safe_name = secure_filename(upload.filename or 'upload')
    if not safe_name:
        raise ValueError('Choose a valid file name.')
    if media_storage.enabled:
        stream = upload.stream
        position = stream.tell()
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(position)
        if size > 50 * 1024 * 1024:
            raise ValueError('This free Supabase bucket currently accepts files up to 50 MB. Choose a smaller file.')
        key = media_storage.make_key(scope, safe_name)
        media_storage.upload(scope, key, stream, upload.mimetype or 'application/octet-stream')
        return key
    target_directory = PRIVATE_UPLOAD_FOLDER if scope == 'private' else local_directory
    target_directory.mkdir(parents=True, exist_ok=True)
    local_name = f"{secrets.token_hex(12)}{Path(safe_name).suffix.lower()}"
    upload.save(target_directory / local_name)
    return local_name


def delete_stored_media(scope, key, local_directory):
    if not key:
        return
    if media_storage.enabled and is_storage_key(key, scope):
        media_storage.delete(scope, key)
        return
    try:
        target_directory = PRIVATE_UPLOAD_FOLDER if scope == 'private' else local_directory
        (target_directory / Path(key).name).unlink(missing_ok=True)
    except OSError:
        app.logger.warning('Could not remove legacy media file: %s', key)


def is_storage_key(value, scope):
    parts = Path(value).parts
    return len(parts) == 2 and parts[0] == scope and parts[1] not in {'', '.', '..'}



app.config['DATABASE'] = os.environ.get('DATABASE_PATH', str(APP_DIR / 'social_media.db'))
app.config['DATABASE_URL'] = os.environ.get('DATABASE_URL', '').strip()
secret_key = os.environ.get('SECRET_KEY', '').strip()
production_mode = os.environ.get('APP_ENV', '').lower() == 'production' or os.environ.get('RENDER', '').lower() in {'1', 'true', 'yes'}
if production_mode and not secret_key:
    raise RuntimeError('SECRET_KEY must be configured in production.')
app.config['SECRET_KEY'] = secret_key or 'local-development-secret-key'
app.config['SESSION_COOKIE_SECURE'] = production_mode
app.config['SESSION_COOKIE_NAME'] = 'zrydy_session'
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(hours=12)
app.config['CSRF_ENABLED'] = True
app.config['AUTH_RATE_LIMITS_ENABLED'] = True
app.config['UPLOAD_FOLDER'] = str(UPLOAD_FOLDER)
app.config['MAX_CONTENT_LENGTH'] = 200 * 1024 * 1024
app.config['MAX_VIDEO_MINUTES'] = 10


def csrf_token():
    token = session.get('_csrf_token')
    if not token:
        token = secrets.token_urlsafe(32)
        session['_csrf_token'] = token
    return token


def rate_limit_subject_hash(value):
    return hmac.new(
        app.config['SECRET_KEY'].encode('utf-8'),
        value.encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()


def inspect_message_media(upload):
    filename = secure_filename(upload.filename or '')
    extension = Path(filename).suffix.lower()
    stream = upload.stream
    original_position = stream.tell()
    header = stream.read(32)
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(original_position)
    if size > 50 * 1024 * 1024:
        raise ValueError('Message attachments must be 50 MB or smaller.')

    signatures = {
        '.jpg': ('image', header.startswith(b'\xff\xd8\xff')),
        '.jpeg': ('image', header.startswith(b'\xff\xd8\xff')),
        '.png': ('image', header.startswith(b'\x89PNG\r\n\x1a\n')),
        '.gif': ('image', header.startswith((b'GIF87a', b'GIF89a'))),
        '.webp': ('image', header.startswith(b'RIFF') and header[8:12] == b'WEBP'),
        '.mp4': ('video', len(header) >= 12 and header[4:8] == b'ftyp'),
        '.m4v': ('video', len(header) >= 12 and header[4:8] == b'ftyp'),
        '.mov': ('video', len(header) >= 12 and header[4:8] == b'ftyp'),
        '.avi': ('video', header.startswith(b'RIFF') and header[8:12] == b'AVI '),
        '.webm': ('video', header.startswith(b'\x1aE\xdf\xa3')),
        '.mp3': ('audio', header.startswith(b'ID3') or (len(header) > 1 and header[0] == 0xff and header[1] & 0xe0 == 0xe0)),
        '.wav': ('audio', header.startswith(b'RIFF') and header[8:12] == b'WAVE'),
        '.ogg': ('audio', header.startswith(b'OggS')),
        '.m4a': ('audio', len(header) >= 12 and header[4:8] == b'ftyp'),
    }
    detected = signatures.get(extension)
    if extension == '.webm' and (upload.mimetype or '').startswith('audio/'):
        detected = ('audio', header.startswith(b'\x1aE\xdf\xa3'))
    if not filename or detected is None or not detected[1]:
        raise ValueError('That file type is not supported or does not match its contents.')
    return detected[0], f'{secrets.token_hex(16)}{extension}'


def rate_limit_exceeded(scope, subjects, limit, window_seconds):
    db = get_db()
    now = datetime.utcnow()
    cutoff = (now - timedelta(seconds=window_seconds)).isoformat(timespec='seconds')
    retention_cutoff = (now - timedelta(days=1)).isoformat(timespec='seconds')
    db.execute('DELETE FROM auth_rate_events WHERE occurred_at < ?', (retention_cutoff,))
    for subject in set(subjects):
        subject_hash = rate_limit_subject_hash(subject)
        attempts = fetch_scalar(
            'SELECT COUNT(*) FROM auth_rate_events WHERE scope = ? AND subject_hash = ? AND occurred_at >= ?',
            (scope, subject_hash, cutoff),
        ) or 0
        if attempts >= limit:
            return True
    return False


def record_rate_limit_events(scope, subjects):
    now = datetime.utcnow().isoformat(timespec='seconds')
    get_db().executemany(
        'INSERT INTO auth_rate_events (scope, subject_hash, occurred_at) VALUES (?, ?, ?)',
        [(scope, rate_limit_subject_hash(subject), now) for subject in set(subjects)],
    )
    get_db().commit()


app.jinja_env.globals['csrf_token'] = csrf_token


@app.before_request
def protect_state_changing_requests():
    if request.path == '/submit-data':
        return None
    if app.testing or not app.config['CSRF_ENABLED'] or request.method in {'GET', 'HEAD', 'OPTIONS', 'TRACE'}:
        return None
    expected = session.get('_csrf_token', '')
    if not expected:
        expected = request.cookies.get('zrydy_csrf', '')
    supplied = request.form.get('csrf_token') or request.headers.get('X-CSRFToken', '')
    if not expected or not supplied or not hmac.compare_digest(str(expected), str(supplied)):
        return 'CSRF validation failed.', 400
    return None


@app.before_request
def require_current_legal_acceptance():
    if app.testing or not session.get('user_id'):
        return None
    if request.endpoint in {
        'static', 'login', 'signup', 'logout', 'health',
        'terms_page', 'privacy_page', 'legal_accept_page',
    }:
        return None
    try:
        accepted = get_db().execute(
            '''SELECT terms_version, privacy_version FROM user_legal_acceptances
               WHERE user_id = ?''',
            (session['user_id'],),
        ).fetchone()
    except Exception:
        app.logger.exception('Could not verify legal acceptance')
        return redirect(url_for('legal_accept_page'))
    if (
        accepted is None
        or accepted['terms_version'] != LEGAL_TERMS_VERSION
        or accepted['privacy_version'] != LEGAL_PRIVACY_VERSION
    ):
        return redirect(url_for('legal_accept_page'))
    return None


@app.after_request
def add_security_headers(response):
    csrf_value = session.get('_csrf_token', '')
    if csrf_value:
        response.set_cookie(
            'zrydy_csrf',
            csrf_value,
            httponly=True,
            secure=production_mode,
            samesite='Lax',
            max_age=60 * 60 * 12,
        )
    if response.is_streamed:
        response.headers.setdefault('Cache-Control', 'no-store')
    elif response.mimetype in {'text/html', 'application/xhtml+xml'}:
        response.headers.setdefault('Cache-Control', 'no-store, max-age=0, must-revalidate')
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    response.headers.setdefault('X-Frame-Options', 'DENY')
    response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
    response.headers.setdefault('Permissions-Policy', 'camera=(self), microphone=(self), geolocation=()')
    if production_mode:
        response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
    return response


class PostgresDatabase:
    def __init__(self, connection, pool):
        self.connection = connection
        self.pool = pool

    def execute(self, sql, parameters=()):
        return self.connection.execute(sql.replace('?', '%s'), parameters)

    def executemany(self, sql, parameters):
        with self.connection.cursor() as cursor:
            cursor.executemany(sql.replace('?', '%s'), parameters)
            return cursor

    def commit(self):
        self.connection.commit()

    def rollback(self):
        self.connection.rollback()

    def close(self):
        self.pool.putconn(self.connection)


def get_postgres_pool():
    global _postgres_pool, _postgres_pool_pid
    process_id = os.getpid()
    if _postgres_pool is None or _postgres_pool_pid != process_id:
        with _postgres_pool_lock:
            if _postgres_pool is None or _postgres_pool_pid != process_id:
                if _postgres_pool is not None:
                    try:
                        _postgres_pool.close()
                    except Exception:
                        pass
                if ConnectionPool is None:
                    raise RuntimeError('psycopg-pool is required when DATABASE_URL is configured')
                try:
                    configured_size = int(os.environ.get('DB_POOL_MAX_SIZE', '5'))
                except (TypeError, ValueError):
                    configured_size = 5
                pool_size = max(1, min(configured_size, 10))
                _postgres_pool = ConnectionPool(
                    conninfo=app.config['DATABASE_URL'],
                    min_size=1,
                    max_size=pool_size,
                    timeout=10,
                    kwargs={'row_factory': dict_row},
                    open=False,
                )
                _postgres_pool.open(wait=True)
                _postgres_pool_pid = process_id
    return _postgres_pool


def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        if app.config['DATABASE_URL']:
            if psycopg is None:
                raise RuntimeError('psycopg is required when DATABASE_URL is configured')
            pool = get_postgres_pool()
            db = PostgresDatabase(pool.getconn(timeout=10), pool)
        else:
            db = sqlite3.connect(app.config['DATABASE'])
            db.row_factory = sqlite3.Row
        g._database = db
    return db


def fetch_scalar(query, params=()):
    row = get_db().execute(query, params).fetchone()
    if row is None:
        return None
    try:
        return row[0]
    except (KeyError, IndexError, TypeError):
        if hasattr(row, 'values'):
            return next(iter(row.values()))
        return next(iter(row))


@app.teardown_appcontext
def close_db(_exception):
    db = getattr(g, '_database', None)
    if db is not None:
        try:
            db.close()
        finally:
            # Test clients can preserve an app context between requests. Do not
            # leave a closed connection cached on Flask's g object.
            g._database = None


def ensure_legal_acceptance_schema():
    db = get_db()
    db.execute(
        '''CREATE TABLE IF NOT EXISTS user_legal_acceptances (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            terms_version VARCHAR(32) NOT NULL,
            privacy_version VARCHAR(32) NOT NULL,
            accepted_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )'''
    )
    db.commit()


def harden_legacy_admin(db):
    legacy_admin = db.execute(
        'SELECT id, password_hash FROM users WHERE username = ? AND email = ?',
        ('admin', 'admin@zrydy.com'),
    ).fetchone()
    if legacy_admin and check_password_hash(legacy_admin['password_hash'], 'admin123'):
        db.execute(
            'UPDATE users SET password_hash = ?, is_admin = 0 WHERE id = ?',
            (generate_password_hash(secrets.token_urlsafe(32)), legacy_admin['id']),
        )


def provision_configured_admin(db):
    # Email-only bootstrap promotes an existing account without changing its
    # username or password. Set this variable temporarily in the hosting
    # dashboard, deploy once, then remove it.
    admin_email = os.environ.get('BOOTSTRAP_ADMIN_EMAIL', '').strip().lower()
    username = os.environ.get('BOOTSTRAP_ADMIN_USERNAME', '').strip().lower()
    password = os.environ.get('BOOTSTRAP_ADMIN_PASSWORD', '')
    if admin_email and not username and not password:
        db.execute('UPDATE users SET is_admin = 1 WHERE LOWER(email) = ?', (admin_email,))
        return
    if not username and not admin_email and not password:
        return
    if not username or not admin_email or len(password) < 24:
        raise RuntimeError('Configure BOOTSTRAP_ADMIN_USERNAME, BOOTSTRAP_ADMIN_EMAIL, and a 24-character BOOTSTRAP_ADMIN_PASSWORD together, or use BOOTSTRAP_ADMIN_EMAIL alone to promote an existing account.')
    existing = db.execute(
        'SELECT id, username, email FROM users WHERE username = ? OR email = ?',
        (username, admin_email),
    ).fetchone()
    if existing:
        if existing['username'] != username or existing['email'] != admin_email:
            raise RuntimeError('Bootstrap admin username/email conflicts with an existing account.')
        db.execute(
            'UPDATE users SET password_hash = ?, is_admin = 1 WHERE id = ?',
            (generate_password_hash(password), existing['id']),
        )
        return
    db.execute(
        'INSERT INTO users (full_name, username, email, password_hash, bio, profile_picture, is_admin) VALUES (?, ?, ?, ?, ?, ?, 1)',
        ('Platform Administrator', username, admin_email, generate_password_hash(password), 'Platform administration', ''),
    )


def init_postgres_db():
    db = get_db()
    statements = [
        '''CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY, full_name TEXT NOT NULL, username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, bio TEXT DEFAULT '',
            profile_picture TEXT DEFAULT '', phone TEXT DEFAULT '', is_admin INTEGER NOT NULL DEFAULT 0,
            settings_json TEXT NOT NULL DEFAULT '{}'
        )''',
        '''CREATE TABLE IF NOT EXISTS posts (
            id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), caption TEXT,
            media_path TEXT, media_type TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''',
        '''CREATE TABLE IF NOT EXISTS likes (
            id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
            post_id INTEGER NOT NULL REFERENCES posts(id), UNIQUE(user_id, post_id)
        )''',
        '''CREATE TABLE IF NOT EXISTS post_reactions (
            user_id INTEGER NOT NULL REFERENCES users(id), post_id INTEGER NOT NULL REFERENCES posts(id),
            reaction TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(user_id, post_id)
        )''',
        '''CREATE TABLE IF NOT EXISTS comments (
            id SERIAL PRIMARY KEY, post_id INTEGER NOT NULL REFERENCES posts(id),
            user_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''',
        '''CREATE TABLE IF NOT EXISTS messages (
            id SERIAL PRIMARY KEY, sender_id INTEGER NOT NULL REFERENCES users(id),
            recipient_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL,
            media_path TEXT DEFAULT '', media_type TEXT DEFAULT 'text', is_read INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''',
        '''CREATE TABLE IF NOT EXISTS groups (
            id SERIAL PRIMARY KEY, name TEXT NOT NULL, owner_id INTEGER NOT NULL REFERENCES users(id),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''',
        '''CREATE TABLE IF NOT EXISTS group_members (
            group_id INTEGER NOT NULL REFERENCES groups(id), user_id INTEGER NOT NULL REFERENCES users(id),
            joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(group_id, user_id)
        )''',
        '''CREATE TABLE IF NOT EXISTS group_messages (
            id SERIAL PRIMARY KEY, group_id INTEGER NOT NULL REFERENCES groups(id),
            sender_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''',
        '''CREATE TABLE IF NOT EXISTS follows (
            follower_id INTEGER NOT NULL REFERENCES users(id), followed_id INTEGER NOT NULL REFERENCES users(id),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(follower_id, followed_id)
        )''',
        '''CREATE TABLE IF NOT EXISTS blocks (
            blocker_id INTEGER NOT NULL REFERENCES users(id), blocked_id INTEGER NOT NULL REFERENCES users(id),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(blocker_id, blocked_id)
        )''',
        '''CREATE TABLE IF NOT EXISTS saved_posts (
            user_id INTEGER NOT NULL REFERENCES users(id), post_id INTEGER NOT NULL REFERENCES posts(id),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(user_id, post_id)
        )''',
        '''CREATE TABLE IF NOT EXISTS pinned_posts (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            post_id INTEGER NOT NULL UNIQUE REFERENCES posts(id) ON DELETE CASCADE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''',
        '''CREATE TABLE IF NOT EXISTS reposts (
            user_id INTEGER NOT NULL REFERENCES users(id), post_id INTEGER NOT NULL REFERENCES posts(id),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(user_id, post_id)
        )''',
        '''CREATE TABLE IF NOT EXISTS stories (
            id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), caption TEXT DEFAULT '',
            media_path TEXT DEFAULT '', media_type TEXT DEFAULT 'text',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, expires_at TEXT NOT NULL
        )''',
        '''CREATE TABLE IF NOT EXISTS story_views (
            story_id INTEGER NOT NULL REFERENCES stories(id), user_id INTEGER NOT NULL REFERENCES users(id),
            viewed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(story_id, user_id)
        )''',
        '''CREATE TABLE IF NOT EXISTS story_reactions (
            story_id INTEGER NOT NULL REFERENCES stories(id), user_id INTEGER NOT NULL REFERENCES users(id),
            reaction TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(story_id, user_id)
        )''',
        '''CREATE TABLE IF NOT EXISTS story_replies (
            id SERIAL PRIMARY KEY, story_id INTEGER NOT NULL REFERENCES stories(id),
            user_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''',
        '''CREATE TABLE IF NOT EXISTS story_highlights (
            id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
            title TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, UNIQUE(user_id, title)
        )''',
        '''CREATE TABLE IF NOT EXISTS story_highlight_items (
            highlight_id INTEGER NOT NULL REFERENCES story_highlights(id) ON DELETE CASCADE,
            story_id INTEGER NOT NULL REFERENCES stories(id) ON DELETE CASCADE,
            position INTEGER NOT NULL DEFAULT 0, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(highlight_id, story_id)
        )''',
        '''CREATE TABLE IF NOT EXISTS polls (
            id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
            story_id INTEGER REFERENCES stories(id), question TEXT NOT NULL,
            options TEXT NOT NULL, expires_at TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''',
        '''CREATE TABLE IF NOT EXISTS poll_votes (
            poll_id INTEGER NOT NULL REFERENCES polls(id), user_id INTEGER NOT NULL REFERENCES users(id),
            option_index INTEGER NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(poll_id, user_id)
        )''',
        '''CREATE TABLE IF NOT EXISTS notifications (
            id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), actor_id INTEGER REFERENCES users(id),
            kind TEXT NOT NULL, body TEXT NOT NULL, target_url TEXT DEFAULT '', is_read INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''',
        '''CREATE TABLE IF NOT EXISTS auth_rate_events (
            id SERIAL PRIMARY KEY, scope TEXT NOT NULL, subject_hash TEXT NOT NULL,
            occurred_at TEXT NOT NULL
        )''',
        '''CREATE TABLE IF NOT EXISTS hidden_conversations (
            user_id INTEGER NOT NULL REFERENCES users(id), other_user_id INTEGER NOT NULL REFERENCES users(id),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(user_id, other_user_id)
        )''',
    ]
    for statement in statements:
        db.execute(statement)
    db.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS settings_json TEXT NOT NULL DEFAULT '{}'")
    db.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_suspended INTEGER NOT NULL DEFAULT 0")
    db.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_banned INTEGER NOT NULL DEFAULT 0")
    db.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS suspension_reason TEXT DEFAULT ''")
    db.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS edited_at TIMESTAMP")
    db.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS read_at TIMESTAMP")
    db.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS is_deleted INTEGER NOT NULL DEFAULT 0")
    db.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS expires_at TEXT")
    db.execute("""CREATE TABLE IF NOT EXISTS admin_audit_logs (
        id SERIAL PRIMARY KEY, admin_id INTEGER NOT NULL, target_user_id INTEGER,
        action TEXT NOT NULL, details TEXT DEFAULT '', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS moderation_queue (
        id SERIAL PRIMARY KEY, source_type TEXT NOT NULL, source_id INTEGER NOT NULL,
        reason TEXT NOT NULL, details TEXT DEFAULT '', status TEXT NOT NULL DEFAULT 'open',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, reviewed_at TIMESTAMP
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS moderation_audit_log (
        id SERIAL PRIMARY KEY, moderator_id INTEGER NOT NULL REFERENCES users(id),
        moderator_username TEXT NOT NULL, report_id INTEGER, target_type TEXT NOT NULL,
        target_id INTEGER NOT NULL, action TEXT NOT NULL, reason TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )""")
    db.execute("CREATE INDEX IF NOT EXISTS moderation_queue_status_created_idx ON moderation_queue (status, created_at DESC, id DESC)")
    db.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS media_path TEXT DEFAULT ''")
    db.execute("ALTER TABLE messages ADD COLUMN IF NOT EXISTS media_type TEXT DEFAULT 'text'")
    db.execute("ALTER TABLE polls ADD COLUMN IF NOT EXISTS story_id INTEGER REFERENCES stories(id)")
    db.execute('ALTER TABLE messages ADD COLUMN IF NOT EXISTS is_read INTEGER NOT NULL DEFAULT 0')
    for column, definition in {
        'banner_picture': "TEXT DEFAULT ''",
        'interests': "TEXT DEFAULT ''",
        'links': "TEXT DEFAULT ''",
        'presence_state': "TEXT DEFAULT 'Sparked'",
        'privacy_default': "TEXT DEFAULT 'public'",
        'quiet_mode': 'INTEGER NOT NULL DEFAULT 0',
        'notification_preferences': "TEXT DEFAULT 'all'",
        'last_seen': 'TIMESTAMP',
        'online': 'INTEGER NOT NULL DEFAULT 0',
    }.items():
        db.execute(f'ALTER TABLE users ADD COLUMN IF NOT EXISTS {column} {definition}')
    db.execute("ALTER TABLE posts ADD COLUMN IF NOT EXISTS is_living_drop INTEGER NOT NULL DEFAULT 0")
    db.execute("ALTER TABLE posts ADD COLUMN IF NOT EXISTS draft INTEGER NOT NULL DEFAULT 0")
    db.execute("ALTER TABLE posts ADD COLUMN IF NOT EXISTS privacy TEXT DEFAULT 'public'")
    db.execute("ALTER TABLE posts ADD COLUMN IF NOT EXISTS music_path TEXT DEFAULT ''")
    db.execute('ALTER TABLE comments ADD COLUMN IF NOT EXISTS parent_id INTEGER')
    db.execute('''CREATE TABLE IF NOT EXISTS pulses (
        id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL,
        topic TEXT DEFAULT '', zone TEXT DEFAULT '', expires_at TIMESTAMP NOT NULL,
        status TEXT NOT NULL DEFAULT 'live', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS pulse_members (
        pulse_id INTEGER NOT NULL REFERENCES pulses(id), user_id INTEGER NOT NULL REFERENCES users(id),
        joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(pulse_id, user_id)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS pulse_messages (
        id SERIAL PRIMARY KEY, pulse_id INTEGER NOT NULL REFERENCES pulses(id),
        user_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS reports (
        id SERIAL PRIMARY KEY, reporter_id INTEGER NOT NULL REFERENCES users(id),
        target_type TEXT NOT NULL, target_id INTEGER NOT NULL, reason TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'open', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS mutes (
        muter_id INTEGER NOT NULL REFERENCES users(id), muted_id INTEGER NOT NULL REFERENCES users(id),
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(muter_id, muted_id)
    )''')
    for index_statement in (
        'CREATE INDEX IF NOT EXISTS posts_feed_created_idx ON posts (created_at DESC, id DESC)',
        'CREATE INDEX IF NOT EXISTS posts_author_created_idx ON posts (user_id, created_at DESC, id DESC)',
        'CREATE INDEX IF NOT EXISTS comments_post_created_idx ON comments (post_id, created_at, id)',
        'CREATE INDEX IF NOT EXISTS likes_post_idx ON likes (post_id)',
        'CREATE INDEX IF NOT EXISTS reposts_post_idx ON reposts (post_id)',
        'CREATE INDEX IF NOT EXISTS post_reactions_post_idx ON post_reactions (post_id)',
        'CREATE INDEX IF NOT EXISTS messages_sender_recipient_created_idx ON messages (sender_id, recipient_id, created_at DESC, id DESC)',
        'CREATE INDEX IF NOT EXISTS messages_recipient_sender_created_idx ON messages (recipient_id, sender_id, created_at DESC, id DESC)',
        'CREATE INDEX IF NOT EXISTS messages_unread_recipient_idx ON messages (recipient_id, is_read)',
        'CREATE INDEX IF NOT EXISTS notifications_user_unread_created_idx ON notifications (user_id, is_read, created_at DESC)',
        'CREATE INDEX IF NOT EXISTS stories_expiry_created_idx ON stories (expires_at, created_at DESC)',
        'CREATE UNIQUE INDEX IF NOT EXISTS polls_story_id_unique_idx ON polls (story_id) WHERE story_id IS NOT NULL',
    ):
        db.execute(index_statement)
    harden_legacy_admin(db)
    provision_configured_admin(db)
    db.commit()


def init_db():
    with app.app_context():
        if app.config['DATABASE_URL']:
            init_postgres_db()
            db = get_db()
            ensure_business_schema(db, postgres=True)
            ensure_market_schema(db, postgres=True)
            ensure_careers_schema(db, postgres=True)
            ensure_property_schema(db, postgres=True)
            return
        db = get_db()
        db.execute(
            '''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                full_name TEXT NOT NULL,
                username TEXT NOT NULL UNIQUE,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                bio TEXT DEFAULT '',
                profile_picture TEXT DEFAULT '',
                phone TEXT DEFAULT '',
                is_admin INTEGER NOT NULL DEFAULT 0
            )
            '''
        )
        user_columns = {row['name'] for row in db.execute('PRAGMA table_info(users)').fetchall()}
        if 'phone' not in user_columns:
            db.execute('ALTER TABLE users ADD COLUMN phone TEXT DEFAULT ""')
        if 'is_suspended' not in user_columns:
            db.execute('ALTER TABLE users ADD COLUMN is_suspended INTEGER NOT NULL DEFAULT 0')
        if 'is_banned' not in user_columns:
            db.execute('ALTER TABLE users ADD COLUMN is_banned INTEGER NOT NULL DEFAULT 0')
        if 'suspension_reason' not in user_columns:
            db.execute('ALTER TABLE users ADD COLUMN suspension_reason TEXT DEFAULT ""')
        for column, definition in {
            'banner_picture': 'TEXT DEFAULT ""',
            'interests': 'TEXT DEFAULT ""',
            'links': 'TEXT DEFAULT ""',
            'presence_state': 'TEXT DEFAULT "Sparked"',
            'privacy_default': 'TEXT DEFAULT "public"',
            'quiet_mode': 'INTEGER NOT NULL DEFAULT 0',
            'notification_preferences': 'TEXT DEFAULT "all"',
            'last_seen': 'TIMESTAMP',
            'online': 'INTEGER NOT NULL DEFAULT 0',
            'settings_json': "TEXT NOT NULL DEFAULT '{}'",
        }.items():
            if column not in user_columns:
                db.execute(f'ALTER TABLE users ADD COLUMN {column} {definition}')
        db.execute(
            '''
            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                caption TEXT,
                media_path TEXT,
                media_type TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
            '''
        )
        db.execute(
            '''
            CREATE TABLE IF NOT EXISTS likes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                post_id INTEGER NOT NULL,
                UNIQUE(user_id, post_id)
            )
            '''
        )
        db.execute('''CREATE TABLE IF NOT EXISTS post_reactions (
            user_id INTEGER NOT NULL, post_id INTEGER NOT NULL, reaction TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(user_id, post_id),
            FOREIGN KEY(user_id) REFERENCES users(id), FOREIGN KEY(post_id) REFERENCES posts(id)
        )''')
        db.execute(
            '''
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                body TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(post_id) REFERENCES posts(id),
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
            '''
        )
        db.execute(
            '''
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL,
                recipient_id INTEGER NOT NULL,
                body TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(sender_id) REFERENCES users(id),
                FOREIGN KEY(recipient_id) REFERENCES users(id)
            )
            '''
        )
        message_columns = {row['name'] for row in db.execute('PRAGMA table_info(messages)').fetchall()}
        if 'media_path' not in message_columns:
            db.execute('ALTER TABLE messages ADD COLUMN media_path TEXT DEFAULT ""')
        if 'media_type' not in message_columns:
            db.execute('ALTER TABLE messages ADD COLUMN media_type TEXT DEFAULT "text"')
        if 'is_read' not in message_columns:
            db.execute('ALTER TABLE messages ADD COLUMN is_read INTEGER NOT NULL DEFAULT 0')
        if 'edited_at' not in message_columns:
            db.execute('ALTER TABLE messages ADD COLUMN edited_at TIMESTAMP')
        if 'read_at' not in message_columns:
            db.execute('ALTER TABLE messages ADD COLUMN read_at TIMESTAMP')
        if 'is_deleted' not in message_columns:
            db.execute('ALTER TABLE messages ADD COLUMN is_deleted INTEGER NOT NULL DEFAULT 0')
        if 'expires_at' not in message_columns:
            db.execute('ALTER TABLE messages ADD COLUMN expires_at TEXT')
        db.execute(
            '''
            CREATE TABLE IF NOT EXISTS groups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                owner_id INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(owner_id) REFERENCES users(id)
            )
            '''
        )
        db.execute(
            '''
            CREATE TABLE IF NOT EXISTS group_members (
                group_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY(group_id, user_id),
                FOREIGN KEY(group_id) REFERENCES groups(id),
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
            '''
        )
        db.execute(
            '''
            CREATE TABLE IF NOT EXISTS group_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id INTEGER NOT NULL,
                sender_id INTEGER NOT NULL,
                body TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(group_id) REFERENCES groups(id),
                FOREIGN KEY(sender_id) REFERENCES users(id)
            )
            '''
        )
        db.execute('''CREATE TABLE IF NOT EXISTS follows (
            follower_id INTEGER NOT NULL, followed_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(follower_id, followed_id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS blocks (
            blocker_id INTEGER NOT NULL, blocked_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(blocker_id, blocked_id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS saved_posts (
            user_id INTEGER NOT NULL, post_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(user_id, post_id),
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(post_id) REFERENCES posts(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS pinned_posts (
            user_id INTEGER PRIMARY KEY, post_id INTEGER NOT NULL UNIQUE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY(post_id) REFERENCES posts(id) ON DELETE CASCADE
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS reposts (
            user_id INTEGER NOT NULL, post_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(user_id, post_id),
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(post_id) REFERENCES posts(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS stories (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, caption TEXT DEFAULT '',
            media_path TEXT DEFAULT '', media_type TEXT DEFAULT 'text',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, expires_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS story_views (
            story_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            viewed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(story_id, user_id),
            FOREIGN KEY(story_id) REFERENCES stories(id), FOREIGN KEY(user_id) REFERENCES users(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS story_reactions (
            story_id INTEGER NOT NULL, user_id INTEGER NOT NULL, reaction TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(story_id, user_id),
            FOREIGN KEY(story_id) REFERENCES stories(id), FOREIGN KEY(user_id) REFERENCES users(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS story_replies (
            id INTEGER PRIMARY KEY AUTOINCREMENT, story_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            body TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(story_id) REFERENCES stories(id), FOREIGN KEY(user_id) REFERENCES users(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS story_highlights (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, title TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, title), FOREIGN KEY(user_id) REFERENCES users(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS story_highlight_items (
            highlight_id INTEGER NOT NULL, story_id INTEGER NOT NULL, position INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(highlight_id, story_id),
            FOREIGN KEY(highlight_id) REFERENCES story_highlights(id) ON DELETE CASCADE,
            FOREIGN KEY(story_id) REFERENCES stories(id) ON DELETE CASCADE
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS polls (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, story_id INTEGER,
            question TEXT NOT NULL, options TEXT NOT NULL, expires_at TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id), FOREIGN KEY(story_id) REFERENCES stories(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS poll_votes (
            poll_id INTEGER NOT NULL, user_id INTEGER NOT NULL, option_index INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(poll_id, user_id),
            FOREIGN KEY(poll_id) REFERENCES polls(id), FOREIGN KEY(user_id) REFERENCES users(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, actor_id INTEGER,
            kind TEXT NOT NULL, body TEXT NOT NULL, target_url TEXT DEFAULT '',
            is_read INTEGER NOT NULL DEFAULT 0, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS auth_rate_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL,
            subject_hash TEXT NOT NULL, occurred_at TEXT NOT NULL
        )''')
        poll_columns = {row['name'] for row in db.execute('PRAGMA table_info(polls)').fetchall()}
        if 'story_id' not in poll_columns:
            db.execute('ALTER TABLE polls ADD COLUMN story_id INTEGER REFERENCES stories(id)')
        post_columns = {row['name'] for row in db.execute('PRAGMA table_info(posts)').fetchall()}
        for column, definition in {
            'music_path': 'TEXT DEFAULT ""',
            'is_living_drop': 'INTEGER NOT NULL DEFAULT 0',
            'draft': 'INTEGER NOT NULL DEFAULT 0',
            'privacy': 'TEXT DEFAULT "public"',
        }.items():
            if column not in post_columns:
                db.execute(f'ALTER TABLE posts ADD COLUMN {column} {definition}')
        comment_columns = {row['name'] for row in db.execute('PRAGMA table_info(comments)').fetchall()}
        if 'parent_id' not in comment_columns:
            db.execute('ALTER TABLE comments ADD COLUMN parent_id INTEGER')
        db.execute('''CREATE TABLE IF NOT EXISTS pulses (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            body TEXT NOT NULL, topic TEXT DEFAULT '', zone TEXT DEFAULT '',
            expires_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'live',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS pulse_members (
            pulse_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(pulse_id, user_id),
            FOREIGN KEY(pulse_id) REFERENCES pulses(id), FOREIGN KEY(user_id) REFERENCES users(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS pulse_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT, pulse_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL, body TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(pulse_id) REFERENCES pulses(id), FOREIGN KEY(user_id) REFERENCES users(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT, reporter_id INTEGER NOT NULL,
            target_type TEXT NOT NULL, target_id INTEGER NOT NULL,
            reason TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(reporter_id) REFERENCES users(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS mutes (
            muter_id INTEGER NOT NULL, muted_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(muter_id, muted_id),
            FOREIGN KEY(muter_id) REFERENCES users(id), FOREIGN KEY(muted_id) REFERENCES users(id)
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS hidden_conversations (
            user_id INTEGER NOT NULL, other_user_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(user_id, other_user_id),
            FOREIGN KEY(user_id) REFERENCES users(id), FOREIGN KEY(other_user_id) REFERENCES users(id)
        )''')

        db.execute('''CREATE TABLE IF NOT EXISTS admin_audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT, admin_id INTEGER NOT NULL,
            target_user_id INTEGER, action TEXT NOT NULL, details TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS moderation_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT, source_type TEXT NOT NULL,
            source_id INTEGER NOT NULL, reason TEXT NOT NULL, details TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            reviewed_at TIMESTAMP
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS moderation_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, moderator_id INTEGER NOT NULL,
            moderator_username TEXT NOT NULL, report_id INTEGER, target_type TEXT NOT NULL,
            target_id INTEGER NOT NULL, action TEXT NOT NULL, reason TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(moderator_id) REFERENCES users(id)
        )''')
        db.execute('CREATE INDEX IF NOT EXISTS moderation_queue_status_created_idx ON moderation_queue (status, created_at DESC, id DESC)')
        harden_legacy_admin(db)
        provision_configured_admin(db)
        db.commit()
        ensure_business_schema(db, postgres=False)
        ensure_market_schema(db, postgres=False)
        ensure_careers_schema(db, postgres=False)
        ensure_property_schema(db, postgres=False)


def get_user_by_username(username):
    db = get_db()
    return db.execute(
        'SELECT * FROM users WHERE LOWER(username) = LOWER(?)',
        (username.strip(),),
    ).fetchone()


def get_user_by_id(user_id):
    db = get_db()
    return db.execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()


def get_all_users():
    db = get_db()
    return db.execute(
        '''SELECT id, full_name, username, profile_picture
           FROM users
           WHERE id != ? AND COALESCE(is_suspended, 0) = 0
             AND NOT EXISTS (
                 SELECT 1 FROM blocks b
                 WHERE (b.blocker_id = ? AND b.blocked_id = users.id)
                    OR (b.blocker_id = users.id AND b.blocked_id = ?)
             )
           ORDER BY username''',
        (session['user_id'], session['user_id'], session['user_id']),
    ).fetchall()


def get_unread_message_count():
    if 'user_id' not in session:
        return 0
    return fetch_scalar(
        '''SELECT COUNT(*) AS total
           FROM messages m
           WHERE m.recipient_id = ? AND m.is_read = 0 AND m.is_deleted = 0
             AND (m.expires_at IS NULL OR m.expires_at > ?)
             AND NOT EXISTS (
                 SELECT 1 FROM blocks b
                 WHERE (b.blocker_id = m.sender_id AND b.blocked_id = m.recipient_id)
                    OR (b.blocker_id = m.recipient_id AND b.blocked_id = m.sender_id)
             )''',
        (session['user_id'], datetime.utcnow().isoformat(timespec='seconds')),
    ) or 0


def get_unread_notification_count():
    if 'user_id' not in session:
        return 0
    return fetch_scalar(
        'SELECT COUNT(*) AS total FROM notifications WHERE user_id = ? AND is_read = 0',
        (session['user_id'],),
    ) or 0


def notify(user_id, actor_id, kind, body, target_url=''):
    if user_id == actor_id:
        return
    preferences = get_db().execute(
        'SELECT notification_preferences, quiet_mode FROM users WHERE id = ?',
        (user_id,),
    ).fetchone()
    if preferences:
        if preferences['quiet_mode'] and kind not in {'message', 'mention', 'follow', 'pulse'}:
            return
        if preferences['notification_preferences'] == 'none':
            return
        if preferences['notification_preferences'] == 'essential' and kind not in {'message', 'mention', 'follow', 'pulse'}:
            return
    get_db().execute(
        'INSERT INTO notifications (user_id, actor_id, kind, body, target_url) VALUES (?, ?, ?, ?, ?)',
        (user_id, actor_id, kind, body, target_url),
    )


@app.context_processor
def inject_message_notifications():
    user_id = session.get('user_id')
    user = get_user_by_id(user_id) if user_id else None
    return {
        'unread_message_count': get_unread_message_count(),
        'unread_notification_count': get_unread_notification_count(),
        'current_user_settings': load_user_settings(user['settings_json']) if user and 'settings_json' in user.keys() else DEFAULT_SETTINGS,
    }


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if 'user_id' not in session or get_user_by_id(session['user_id']) is None:
            session.clear()
            return redirect(url_for('login', session_expired='1'))
        active_user = get_user_by_id(session['user_id'])
        if active_user and active_user['is_suspended']:
            if session.get('admin_impersonator_id'):
                session.clear()
            else:
                session.clear()
                flash('This account is suspended. Contact Zrydy support if you believe this is a mistake.', 'error')
                return redirect(url_for('login'))
        return view(*args, **kwargs)

    return wrapped_view


@app.route('/settings', methods=['GET', 'POST'])
@login_required
def settings_page():
    user = get_user_by_id(session['user_id'])
    settings = load_user_settings(user['settings_json'] if user and 'settings_json' in user.keys() else '{}')
    sections = {'profile', 'appearance', 'notifications', 'focus', 'privacy', 'safety', 'security', 'accessibility', 'low-data', 'account'}
    section = request.args.get('section', 'profile')
    if section not in sections:
        section = 'profile'

    if request.method == 'POST':
        section = request.form.get('section', section)
        if section not in sections:
            section = 'profile'
        form = request.form
        if section in {'profile', 'privacy'}:
            settings['privacy']['show_in_nearby'] = form.get('show_in_nearby') == 'on'
        elif section == 'appearance':
            settings['appearance']['theme'] = 'light' if form.get('theme') == 'light' else 'dark'
            for key in ('high_contrast', 'reduce_motion', 'larger_text'):
                settings['appearance'][key] = form.get(key) == 'on'
        elif section == 'notifications':
            for key in ('in_app_alerts', 'email_digest', 'orbit_announcements', 'quiet_hours'):
                settings['notifications'][key] = form.get(key) == 'on'
            settings['notifications']['quiet_start'] = form.get('quiet_start', '22:00')[:5]
            settings['notifications']['quiet_end'] = form.get('quiet_end', '08:00')[:5]
            for key in settings['notifications']['types']:
                settings['notifications']['types'][key] = form.get('type_' + key) == 'on'
        elif section == 'focus':
            settings['focus']['focus_mode'] = form.get('focus_mode') == 'on'
            timer = form.get('session_timer', '25')
            settings['focus']['session_timer'] = timer if timer in {'none', '15', '25', '45', '60'} else '25'
            digest_size = form.get('digest_size', '20')
            settings['focus']['digest_size'] = int(digest_size) if digest_size in {'10', '20'} else 20
        elif section == 'safety':
            settings['safety']['safety_tips_before_meetings'] = form.get('safety_tips_before_meetings') == 'on'
            settings['safety']['trusted_contact'] = form.get('trusted_contact', '').strip()[:200]
        elif section == 'accessibility':
            for key in ('high_contrast', 'reduce_motion', 'larger_text'):
                settings['appearance'][key] = form.get(key) == 'on'
        elif section == 'low-data':
            settings['appearance']['low_data_mode'] = form.get('low_data_mode') == 'on'

        db = get_db()
        db.execute('UPDATE users SET settings_json = ? WHERE id = ?', (dump_user_settings(settings), session['user_id']))
        db.commit()
        flash('Settings saved.', 'success')
        return redirect(url_for('settings_page', section=section))

    blocked_users = get_db().execute(
        '''SELECT u.id, u.username, u.full_name
           FROM blocks b JOIN users u ON u.id = b.blocked_id
           WHERE b.blocker_id = ? ORDER BY u.username''',
        (session['user_id'],),
    ).fetchall()
    return render_template(
        'settings.html',
        settings=settings,
        section=section,
        active_sessions=[],
        user=user,
        blocked_users=blocked_users,
    )


@app.route('/settings/theme', methods=['POST'])
@login_required
def update_theme_preference():
    payload = request.get_json(silent=True) or {}
    theme = 'light' if payload.get('theme') == 'light' else 'dark'
    user = get_user_by_id(session['user_id'])
    settings = load_user_settings(user['settings_json'] if user and 'settings_json' in user.keys() else '{}')
    settings['appearance']['theme'] = theme
    db = get_db()
    db.execute('UPDATE users SET settings_json = ? WHERE id = ?', (dump_user_settings(settings), session['user_id']))
    db.commit()
    return jsonify({'theme': theme})


def get_viewable_post(post_id, viewer_id=None, allow_draft=False):
    """Return a post only when the viewer is allowed to see its content."""
    viewer_id = session.get('user_id', 0) if viewer_id is None else viewer_id
    post = get_db().execute(
        '''SELECT p.*, u.is_suspended, u.privacy_default
           FROM posts p JOIN users u ON u.id = p.user_id
           WHERE p.id = ?''',
        (post_id,),
    ).fetchone()
    if post is None or post['is_suspended']:
        return None
    if post['draft'] and not (allow_draft and viewer_id and viewer_id == post['user_id']):
        return None
    if viewer_id and viewer_id == post['user_id']:
        return post
    if not viewer_id:
        return post if (post['privacy'] or 'public') == 'public' and (post['privacy_default'] or 'public') == 'public' else None
    blocked = get_db().execute(
        '''SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)
           LIMIT 1''',
        (viewer_id, post['user_id'], post['user_id'], viewer_id),
    ).fetchone()
    if blocked:
        return None
    following = bool(get_db().execute(
        'SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?',
        (viewer_id, post['user_id']),
    ).fetchone())
    if (post['privacy_default'] or 'public') != 'public' and not following:
        return None
    privacy = post['privacy'] or 'public'
    if privacy == 'public':
        return post
    if privacy == 'circle' and following:
        return post
    return None


def get_feed_posts(query='', feed_mode='for_you', page=1, per_page=20):
    db = get_db()
    search = f'%{query.strip()}%'
    user_id = session.get('user_id', 0)
    page = max(1, int(page or 1))
    per_page = max(1, min(int(per_page or 20), 50))
    offset = (page - 1) * per_page
    following_clause = "" if feed_mode != 'following' else 'AND (p.user_id = ? OR EXISTS (SELECT 1 FROM follows f WHERE f.follower_id = ? AND f.followed_id = p.user_id))'
    living_drop_clause = 'AND p.is_living_drop = 1' if feed_mode == 'living_drops' else ''
    inner_circle_clause = 'AND EXISTS (SELECT 1 FROM follows f WHERE f.follower_id = ? AND f.followed_id = p.user_id)' if feed_mode == 'inner_circle' else ''
    if feed_mode == 'live_radar':
        radar_clause = "AND p.created_at >= CURRENT_TIMESTAMP - INTERVAL '72 hours'" if app.config['DATABASE_URL'] else "AND p.created_at >= datetime('now', '-72 hours')"
    else:
        radar_clause = ''
    saved_clause = 'AND EXISTS (SELECT 1 FROM saved_posts s WHERE s.user_id = ? AND s.post_id = p.id)' if feed_mode == 'saved' else ''
    order_clause = '(SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) * 2 + (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id) * 3 + (SELECT COUNT(*) FROM reposts r WHERE r.post_id = p.id) * 4 DESC, p.created_at DESC' if feed_mode == 'trending' else 'p.created_at DESC, p.id DESC'
    blocked_clause = '''AND NOT EXISTS (
        SELECT 1 FROM blocks b
        WHERE (b.blocker_id = ? AND b.blocked_id = p.user_id)
           OR (b.blocker_id = p.user_id AND b.blocked_id = ?)
    )'''
    muted_clause = 'AND NOT EXISTS (SELECT 1 FROM mutes m WHERE m.muter_id = ? AND m.muted_id = p.user_id)' if feed_mode else ''
    privacy_clause = '''AND (
        p.user_id = ?
        OR (
            COALESCE(p.privacy, 'public') = 'public'
            AND (
                COALESCE(u.privacy_default, 'public') = 'public'
                OR EXISTS (
                    SELECT 1 FROM follows public_follow
                    WHERE public_follow.follower_id = ?
                      AND public_follow.followed_id = p.user_id
                )
            )
        )
        OR (
            COALESCE(p.privacy, 'public') = 'circle'
            AND EXISTS (
                SELECT 1 FROM follows circle_follow
                WHERE circle_follow.follower_id = ?
                  AND circle_follow.followed_id = p.user_id
            )
        )
    )'''
    parameters = [query.strip(), search, search, search]
    if feed_mode == 'following':
        parameters.extend([user_id, user_id])
    if feed_mode == 'saved':
        parameters.append(user_id)
    if feed_mode == 'inner_circle':
        parameters.append(user_id)
    parameters.extend([user_id, user_id])
    if feed_mode:
        parameters.append(user_id)
    parameters.extend([user_id, user_id, user_id])
    filters = '''
        FROM posts p
        JOIN users u ON u.id = p.user_id
        WHERE (? = '' OR p.caption LIKE ? OR u.username LIKE ? OR u.full_name LIKE ?)
        AND COALESCE(p.draft, 0) = 0
        AND COALESCE(u.is_suspended, 0) = 0
        {following_clause}
        {living_drop_clause}
        {inner_circle_clause}
        {radar_clause}
        {saved_clause}
        {blocked_clause}
        {muted_clause}
        {privacy_clause}
    '''.format(
        following_clause=following_clause,
        living_drop_clause=living_drop_clause,
        inner_circle_clause=inner_circle_clause,
        radar_clause=radar_clause,
        saved_clause=saved_clause,
        blocked_clause=blocked_clause,
        muted_clause=muted_clause,
        privacy_clause=privacy_clause,
    )
    total_posts = fetch_scalar('SELECT COUNT(*) ' + filters, parameters) or 0
    rows = db.execute(
        '''
        SELECT p.*,
               u.username,
               u.full_name,
               u.profile_picture,
               (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) AS like_count,
               (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id) AS comment_count,
               (SELECT COUNT(*) FROM reposts r WHERE r.post_id = p.id) AS repost_count
        ''' + filters + f' ORDER BY {order_clause} LIMIT ? OFFSET ?',
        (*parameters, per_page, offset),
    ).fetchall()
    posts = [dict(row) for row in rows]
    for post in posts:
        post.setdefault('filter_name', '')
        post.setdefault('hashtags', '')
        post.setdefault('external_link', '')
        post.setdefault('source_citation', '')
        post.setdefault('music_path', '')
        post.setdefault('music_url', '')
        post.setdefault('categories', [])
        post.setdefault('verified_insight', False)
        post.setdefault('trusted_helpful_count', 0)
        post.setdefault('recommendation_reason', '')
        post.setdefault('marked_helpful', False)
    return posts, total_posts

def get_active_stories():
    db = get_db()
    current_time = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
    viewer_id = session.get('user_id', 0)
    rows = db.execute(
        '''SELECT s.*, u.username, u.full_name, u.profile_picture,
                  (SELECT COUNT(*) FROM story_views sv WHERE sv.story_id = s.id) AS view_count,
                  (SELECT COUNT(*) FROM story_reactions sr WHERE sr.story_id = s.id) AS reaction_count,
                  (SELECT COUNT(*) FROM story_replies srp WHERE srp.story_id = s.id) AS reply_count,
                  story_poll.id AS poll_id, story_poll.question AS poll_question,
                  story_poll.options AS poll_options,
                  (SELECT option_index FROM poll_votes pv WHERE pv.poll_id = story_poll.id AND pv.user_id = ?) AS poll_my_vote,
                  (SELECT COUNT(*) FROM poll_votes pv WHERE pv.poll_id = story_poll.id) AS poll_vote_count,
                  EXISTS(SELECT 1 FROM story_views sv WHERE sv.story_id = s.id AND sv.user_id = ?) AS viewed
           FROM stories s JOIN users u ON u.id = s.user_id
           LEFT JOIN polls story_poll
             ON story_poll.story_id = s.id AND story_poll.expires_at > ?
           WHERE s.expires_at > ?
             AND COALESCE(u.is_suspended, 0) = 0
             AND (COALESCE(u.privacy_default, 'public') = 'public'
                  OR EXISTS (SELECT 1 FROM follows pf WHERE pf.follower_id = ? AND pf.followed_id = s.user_id))
             AND NOT EXISTS (
                 SELECT 1 FROM blocks b
                 WHERE (b.blocker_id = ? AND b.blocked_id = s.user_id)
                    OR (b.blocker_id = s.user_id AND b.blocked_id = ?)
             )
             AND NOT EXISTS (
                 SELECT 1 FROM mutes m
                 WHERE m.muter_id = ? AND m.muted_id = s.user_id
             )
           ORDER BY s.created_at DESC LIMIT 40''',
        (viewer_id, viewer_id, current_time, current_time, viewer_id, viewer_id, viewer_id, viewer_id),
    ).fetchall()
    return [dict(row) for row in rows]


def search_users(query):
    search = f'%{query.strip()}%'
    return get_db().execute(
        '''
         SELECT id, full_name, username, bio, profile_picture,
             (SELECT COUNT(*) FROM follows f WHERE f.followed_id = users.id) AS follower_count
        FROM users
                WHERE id != ?
                    AND COALESCE(is_suspended, 0) = 0
                    AND (COALESCE(privacy_default, 'public') = 'public'
                         OR EXISTS (SELECT 1 FROM follows pf WHERE pf.follower_id = ? AND pf.followed_id = users.id))
                    AND NOT EXISTS (
                        SELECT 1 FROM blocks b
                        WHERE (b.blocker_id = ? AND b.blocked_id = users.id)
                           OR (b.blocker_id = users.id AND b.blocked_id = ?)
                    )
                    AND (? = '' OR full_name LIKE ? OR username LIKE ?)
        ORDER BY username
        LIMIT 25
        ''',
                (session['user_id'], session['user_id'], session['user_id'], session['user_id'], query.strip(), search, search),
    ).fetchall()


def get_comments_for_post(post_id):
    db = get_db()
    rows = db.execute(
        '''
        SELECT c.*, u.username, u.full_name
        FROM comments c
        JOIN users u ON u.id = c.user_id
        WHERE c.post_id = ?
        ORDER BY c.created_at ASC
        ''',
        (post_id,),
    ).fetchall()
    comments = [dict(row) for row in rows]
    for comment in comments:
        comment.setdefault('marked_helpful', False)
        comment.setdefault('helpful_count', 0)
        comment.setdefault('replies', [])
    return comments


def build_signature_feature(user, people, query):
    if user:
        try:
            full_name = user['full_name']
        except (KeyError, TypeError):
            full_name = 'Creator'
        user_name = (full_name or 'Creator').split()[0]
    else:
        user_name = 'Creator'
    focus_terms = {'design': 'Design', 'creator': 'Creators', 'music': 'Culture', 'tech': 'Builders', 'art': 'Artists', 'travel': 'Explorers'}
    query_key = (query or '').lower()
    focus = next((label for term, label in focus_terms.items() if term in query_key), 'Community')
    people_matches = []
    for person in (people or [])[:3]:
        people_matches.append({
            'name': person.get('full_name', 'Community match'),
            'username': person.get('username', 'community'),
            'followers': person.get('follower_count', 0),
        })
    if not people_matches:
        people_matches = [
            {'name': 'Aisha Cole', 'username': 'aisha', 'followers': 18240},
            {'name': 'Rafael Hart', 'username': 'raf', 'followers': 14890},
            {'name': 'Mila Stone', 'username': 'mila', 'followers': 21120},
        ]
    match_score = 96 if people_matches else 91
    tag_pool = ['Creators', 'Builders', 'Design', 'Culture']
    return {
        'title': 'Pulse Loop',
        'headline': f'{user_name}, your next meaningful connection is already in motion.',
        'summary': 'AI-enabled matching reads your energy, interests, and community signals to surface the people and conversations most likely to spark collaboration, support, and genuine connection.',
        'score': match_score,
        'focus': focus,
        'tags': tag_pool[:2] + [focus],
        'matches': people_matches,
    }


@app.route('/notifications')
@login_required
def notifications():
    db = get_db()
    rows = db.execute(
        '''
        SELECT m.id, m.body, m.created_at, u.full_name, u.username
        FROM messages m JOIN users u ON u.id = m.sender_id
        WHERE m.recipient_id = ? AND m.is_read = 0
        ORDER BY m.created_at DESC LIMIT 10
        ''',
        (session['user_id'],),
    ).fetchall()
    alerts = db.execute(
        '''SELECT n.*, u.username AS actor_username, u.full_name AS actor_name
           FROM notifications n LEFT JOIN users u ON u.id = n.actor_id
           WHERE n.user_id = ? AND n.is_read = 0
           ORDER BY n.created_at DESC LIMIT 20''',
        (session['user_id'],),
    ).fetchall()
    message_count = fetch_scalar(
        'SELECT COUNT(*) AS total FROM messages WHERE recipient_id = ? AND is_read = 0',
        (session['user_id'],),
    ) or 0
    notification_count = fetch_scalar(
        'SELECT COUNT(*) AS total FROM notifications WHERE user_id = ? AND is_read = 0',
        (session['user_id'],),
    ) or 0
    return jsonify({
        'count': message_count + notification_count,
        'message_count': message_count,
        'notification_count': notification_count,
        'messages': [dict(row) for row in rows],
        'notifications': [dict(row) for row in alerts],
    })


@app.route('/uploads/<path:filename>')
def uploaded_file(filename):
    # Private post/message/story objects must use their audience-checked routes.
    if is_storage_key(filename, 'private'):
        abort(404)
    db = get_db()
    if db.execute('SELECT 1 FROM messages WHERE media_path = ? LIMIT 1', (filename,)).fetchone():
        abort(404)
    if db.execute('SELECT 1 FROM stories WHERE media_path = ? LIMIT 1', (filename,)).fetchone():
        abort(404)
    if db.execute(
        '''SELECT 1 FROM posts
           JOIN users u ON u.id = posts.user_id
           WHERE (media_path = ? OR music_path = ?)
             AND (
                 COALESCE(privacy, 'public') != 'public'
                 OR COALESCE(u.privacy_default, 'public') != 'public'
                 OR COALESCE(draft, 0) = 1
             )
           LIMIT 1''',
        (filename, filename),
    ).fetchone():
        abort(404)
    if is_storage_key(filename, 'public'):
        if not media_storage.enabled:
            abort(404)
        return redirect(media_storage.public_url(filename), code=302)
    if '/' in filename or secure_filename(filename) != filename:
        abort(404)
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


def serve_post_asset(post_id, asset_name):
    if asset_name not in {'media', 'music'}:
        abort(404)
    post = get_viewable_post(post_id, allow_draft=True)
    if post is None:
        abort(404)
    media_path = (post['media_path'] if asset_name == 'media' else post['music_path']) or ''
    if not media_path:
        abort(404)
    private_post = bool(post['draft']) or (post['privacy'] or 'public') != 'public' or (post['privacy_default'] or 'public') != 'public'
    if is_storage_key(media_path, 'private'):
        if not media_storage.enabled:
            abort(404)
        response = redirect(media_storage.signed_private_url(media_path), code=302)
        response.headers['Cache-Control'] = 'private, no-store'
        return response
    if is_storage_key(media_path, 'public'):
        # Legacy public-bucket objects cannot be made private by hiding the page link.
        if private_post:
            abort(404)
        if not media_storage.enabled:
            abort(404)
        return redirect(media_storage.public_url(media_path), code=302)
    if '/' in media_path:
        abort(404)
    filename = Path(media_path).name
    private_file = PRIVATE_UPLOAD_FOLDER / filename
    if private_post:
        if not private_file.is_file():
            abort(404)
        directory = PRIVATE_UPLOAD_FOLDER
    else:
        directory = PRIVATE_UPLOAD_FOLDER if private_file.is_file() else Path(app.config['UPLOAD_FOLDER'])
    response = send_from_directory(directory, filename, max_age=0 if private_post else 3600)
    if private_post:
        response.headers['Cache-Control'] = 'private, no-store'
        response.headers['Pragma'] = 'no-cache'
    return response


@app.route('/post-asset/<int:post_id>/<asset_name>')
def post_asset(post_id, asset_name):
    return serve_post_asset(post_id, asset_name)


@app.route('/message-uploads/<path:filename>')
@login_required
def uploaded_message_file(filename):
    is_remote_private = is_storage_key(filename, 'private')
    if not is_remote_private:
        safe_filename = secure_filename(filename)
        if not safe_filename or safe_filename != filename or '/' in filename:
            abort(404)
    db = get_db()
    now = datetime.utcnow().isoformat(timespec='seconds')
    message = db.execute(
        '''SELECT m.media_type
           FROM messages m
           WHERE m.media_path = ?
             AND (m.sender_id = ? OR m.recipient_id = ?)
             AND m.is_deleted = 0
             AND (m.expires_at IS NULL OR m.expires_at > ?)
             AND NOT EXISTS (
                 SELECT 1 FROM blocks b
                 WHERE (b.blocker_id = m.sender_id AND b.blocked_id = m.recipient_id)
                    OR (b.blocker_id = m.recipient_id AND b.blocked_id = m.sender_id)
             )
           ORDER BY m.id DESC LIMIT 1''',
        (filename, session['user_id'], session['user_id'], now),
    ).fetchone()
    if message is None:
        abort(404)
    if is_remote_private:
        if not media_storage.enabled:
            abort(404)
        return redirect(media_storage.signed_private_url(filename), code=302)
    directory = PRIVATE_UPLOAD_FOLDER if (PRIVATE_UPLOAD_FOLDER / filename).is_file() else Path(app.config['UPLOAD_FOLDER'])
    response = send_from_directory(
        directory,
        filename,
        as_attachment=message['media_type'] == 'file',
        max_age=0,
    )
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Content-Security-Policy'] = "default-src 'none'; img-src 'self'; media-src 'self'; sandbox"
    return response


@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return render_template('index.html')


@app.route('/health')
def health():
    try:
        fetch_scalar('SELECT 1')
    except Exception:
        return jsonify({'status': 'unhealthy'}), 503
    return jsonify({'status': 'ok'}), 200


@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        if not app.testing and request.form.get('accept_terms') != 'yes':
            flash('You must agree to the Terms and Conditions and acknowledge the Privacy Policy to create an account.', 'error')
            return render_template('index.html'), 400
        signup_ip = f"ip:{request.remote_addr or 'unknown'}"
        if app.config['AUTH_RATE_LIMITS_ENABLED']:
            if rate_limit_exceeded('signup-ip', [signup_ip], 20, 3600):
                flash('Too many signup attempts. Please try again later.', 'error')
                return render_template('index.html'), 429
            record_rate_limit_events('signup-ip', [signup_ip])
        full_name = request.form.get('full_name', '').strip()
        username = request.form.get('username', '').strip().lower()
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')
        confirm_password = request.form.get('confirm_password', '')

        if not full_name or not username or not email or not password:
            flash('Please fill in all fields.', 'error')
            return render_template('index.html')

        if len(password) < 8:
            flash('Choose a password with at least 8 characters.', 'error')
            return render_template('index.html')

        if password != confirm_password:
            flash('Passwords do not match.', 'error')
            return render_template('index.html')

        existing = get_db().execute(
            'SELECT id FROM users WHERE username = ? OR email = ?',
            (username, email),
        ).fetchone()

        if existing:
            flash('That username or email already exists.', 'error')
            return render_template('index.html')

        db = get_db()
        db.execute(
            'INSERT INTO users (full_name, username, email, password_hash, bio, profile_picture, is_admin) VALUES (?, ?, ?, ?, ?, ?, ?)',
            (full_name, username, email, generate_password_hash(password), 'New to Zrydy', '', 0),
        )
        db.commit()

        user = get_user_by_username(username)
        ensure_legal_acceptance_schema()
        db.execute(
            '''INSERT INTO user_legal_acceptances (user_id, terms_version, privacy_version)
               VALUES (?, ?, ?)
               ON CONFLICT (user_id) DO UPDATE SET
                 terms_version = excluded.terms_version,
                 privacy_version = excluded.privacy_version,
                 accepted_at = CURRENT_TIMESTAMP''',
            (user['id'], LEGAL_TERMS_VERSION, LEGAL_PRIVACY_VERSION),
        )
        db.commit()
        session.clear()
        session['user_id'] = user['id']
        session['username'] = user['username']
        session['is_admin'] = bool(user['is_admin'])
        session.permanent = True
        flash('Registration successful!', 'success')
        return redirect(url_for('dashboard'))

    return render_template('index.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        account_subject = f"account:{username.casefold()}"
        ip_subject = f"ip:{request.remote_addr or 'unknown'}"
        if app.config['AUTH_RATE_LIMITS_ENABLED'] and (
            rate_limit_exceeded('login-account', [account_subject], 10, 900)
            or rate_limit_exceeded('login-ip', [ip_subject], 30, 900)
        ):
            flash('Invalid username or password. Please try again later.', 'error')
            return render_template('login.html'), 429

        user = get_user_by_username(username)
        if user and not user['is_suspended'] and not (('is_banned' in user.keys()) and user['is_banned']) and check_password_hash(user['password_hash'], password):
            db = get_db()
            db.execute(
                'DELETE FROM auth_rate_events WHERE scope = ? AND subject_hash = ?',
                ('login-account', rate_limit_subject_hash(account_subject)),
            )
            db.commit()
            session.clear()
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['is_admin'] = bool(user['is_admin'])
            session.permanent = True
            flash('Login successful!', 'success')
            next_url = request.args.get('next', '')
            parsed_next = urlsplit(next_url)
            if parsed_next.path.startswith('/') and not parsed_next.path.startswith('//') and not parsed_next.netloc and not parsed_next.scheme:
                return redirect(next_url)
            return redirect(url_for('dashboard'))

        if app.config['AUTH_RATE_LIMITS_ENABLED']:
            record_rate_limit_events('login-account', [account_subject])
            record_rate_limit_events('login-ip', [ip_subject])
        flash('Invalid username or password.', 'error')

    return render_template('login.html')


@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        flash('Self-service recovery is unavailable until verified email recovery is configured. Sign in to change your password or contact support.', 'error')
    return render_template('forgot_password.html')


@app.route('/change-password', methods=['POST'])
@login_required
def change_password():
    current_password = request.form.get('current_password', '')
    new_password = request.form.get('new_password', '')
    confirm_password = request.form.get('confirm_password', '')
    user = get_user_by_id(session['user_id'])
    if not check_password_hash(user['password_hash'], current_password):
        flash('Current password is incorrect.', 'error')
        return redirect(url_for('profile'))
    if len(new_password) < 8:
        flash('Choose a new password with at least 8 characters.', 'error')
        return redirect(url_for('profile'))
    if new_password != confirm_password:
        flash('New passwords do not match.', 'error')
        return redirect(url_for('profile'))
    if check_password_hash(user['password_hash'], new_password):
        flash('Choose a password you have not used for this account.', 'error')
        return redirect(url_for('profile'))
    db = get_db()
    db.execute(
        'UPDATE users SET password_hash = ? WHERE id = ?',
        (generate_password_hash(new_password), session['user_id']),
    )
    db.commit()
    flash('Password changed successfully.', 'success')
    return redirect(url_for('profile'))


@app.route('/premium')
def premium():
    return render_template('premium.html')


def presence_is_recent(value):
    if not value:
        return False
    try:
        seen = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        now = datetime.now(seen.tzinfo) if seen.tzinfo else datetime.utcnow()
        age = now - seen
        return timedelta(seconds=-30) <= age <= timedelta(minutes=2)
    except (TypeError, ValueError, OverflowError):
        return False


@app.route('/friends')
@login_required
def friends():
    db = get_db()
    user_id = session['user_id']
    query = request.args.get('q', '').strip()[:80]
    pattern = '%' + query.casefold() + '%'
    rows = db.execute(
        '''
        SELECT u.id, u.full_name, u.username, u.profile_picture, u.online, u.last_seen,
               CASE WHEN EXISTS (
                   SELECT 1 FROM follows f WHERE f.follower_id = ? AND f.followed_id = u.id
               ) THEN 1 ELSE 0 END AS following,
               CASE WHEN EXISTS (
                   SELECT 1 FROM follows f WHERE f.follower_id = u.id AND f.followed_id = ?
               ) THEN 1 ELSE 0 END AS follows_you
        FROM users u
        WHERE u.id != ? AND COALESCE(u.is_suspended, 0) = 0
          AND (? = '' OR LOWER(u.username) LIKE ? OR LOWER(u.full_name) LIKE ?)
          AND NOT EXISTS (
              SELECT 1 FROM blocks b
              WHERE (b.blocker_id = ? AND b.blocked_id = u.id)
                 OR (b.blocker_id = u.id AND b.blocked_id = ?)
          )
        ORDER BY following DESC, follows_you DESC, COALESCE(u.online, 0) DESC, u.username ASC
        LIMIT 150
        ''',
        (user_id, user_id, user_id, query, pattern, pattern, user_id, user_id),
    ).fetchall()
    people = [dict(row) for row in rows]
    for person in people:
        person['is_online'] = bool(person.get('online')) and presence_is_recent(person.get('last_seen'))
    friends_list = [person for person in people if person['following'] and person['follows_you']]
    following_list = [person for person in people if person['following'] and not person['follows_you']]
    followers_list = [person for person in people if person['follows_you'] and not person['following']]
    suggested_list = [person for person in people if not person['following'] and not person['follows_you']]
    return render_template(
        'friends.html', friends=friends_list, following=following_list,
        followers=followers_list, suggestions=suggested_list, query=query,
    )


@app.route('/dashboard')
def dashboard():
    if 'user_id' in session:
        user = get_user_by_id(session['user_id'])
        if user is None:
            session.clear()
            return redirect(url_for('login', session_expired='1'))
        if user['is_suspended'] or (('is_banned' in user.keys()) and user['is_banned']):
            session.clear()
            flash('Your account is unavailable or has been closed. Please log in again.', 'error')
            return redirect(url_for('login'))
    else:
        user = {
            'full_name': 'Guest User',
            'username': 'guest',
            'bio': 'Welcome to Zrydy.',
            'profile_picture': '',
        }
    query = request.args.get('q', '').strip()
    feed_mode = request.args.get('feed', 'for_you')
    if feed_mode not in {'for_you', 'following', 'saved', 'live_radar', 'inner_circle', 'living_drops', 'chronos', 'latest', 'trending'}:
        feed_mode = 'for_you'
    try:
        page = max(1, int(request.args.get('page', '1')))
    except (TypeError, ValueError):
        page = 1
    posts, total_posts = get_feed_posts(query, feed_mode, page=page, per_page=20)
    page_count = max(1, (total_posts + 19) // 20)
    if page > page_count:
        page = page_count
        posts, total_posts = get_feed_posts(query, feed_mode, page=page, per_page=20)

    if posts:
        db = get_db()
        post_ids = [post['id'] for post in posts]
        placeholders = ','.join('?' for _ in post_ids)
        comments_by_post = {post_id: [] for post_id in post_ids}
        comment_rows = db.execute(
            f'''SELECT c.*, u.username, u.full_name
                FROM comments c JOIN users u ON u.id = c.user_id
                WHERE c.post_id IN ({placeholders})
                ORDER BY c.created_at ASC, c.id ASC''',
            post_ids,
        ).fetchall()
        for row in comment_rows:
            comment = dict(row)
            comment.setdefault('marked_helpful', False)
            comment.setdefault('helpful_count', 0)
            comment.setdefault('replies', [])
            comments_by_post[comment['post_id']].append(comment)

        reaction_rows = db.execute(
            f'''SELECT post_id, reaction, COUNT(*) AS total
                FROM post_reactions WHERE post_id IN ({placeholders})
                GROUP BY post_id, reaction''',
            post_ids,
        ).fetchall()
        reactions_by_post = {}
        for row in reaction_rows:
            reactions_by_post.setdefault(row['post_id'], {})[row['reaction']] = row['total']

        viewer_id = session.get('user_id')
        my_reactions = {}
        following_ids = set()
        reposted_ids = set()
        author_ids = list({post['user_id'] for post in posts})
        if viewer_id:
            for row in db.execute(
                f'SELECT post_id, reaction FROM post_reactions WHERE user_id = ? AND post_id IN ({placeholders})',
                [viewer_id, *post_ids],
            ).fetchall():
                my_reactions[row['post_id']] = row['reaction']
            author_placeholders = ','.join('?' for _ in author_ids)
            following_ids = {
                row['followed_id'] for row in db.execute(
                    f'SELECT followed_id FROM follows WHERE follower_id = ? AND followed_id IN ({author_placeholders})',
                    [viewer_id, *author_ids],
                ).fetchall()
            }
            reposted_ids = {
                row['post_id'] for row in db.execute(
                    f'SELECT post_id FROM reposts WHERE user_id = ? AND post_id IN ({placeholders})',
                    [viewer_id, *post_ids],
                ).fetchall()
            }

        for post in posts:
            post['comments'] = comments_by_post[post['id']]
            post['reaction_counts'] = reactions_by_post.get(post['id'], {})
            post['reaction_total'] = sum(post['reaction_counts'].values())
            post['my_reaction'] = my_reactions.get(post['id'], '')
            post['following_author'] = post['user_id'] in following_ids
            post['reposted_by_me'] = post['id'] in reposted_ids
    people = search_users(query) if 'user_id' in session else []
    if 'user_id' in session:
        db = get_db()
        people = [dict(person) for person in people]
        for person in people:
            person['following'] = bool(db.execute('SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?', (session['user_id'], person['id'])).fetchone())
            person['blocked'] = bool(db.execute('SELECT 1 FROM blocks WHERE blocker_id = ? AND blocked_id = ?', (session['user_id'], person['id'])).fetchone())
    friends_online = []
    trending_tags = []
    if 'user_id' in session:
        db = get_db()
        online_rows = db.execute(
            '''
            SELECT u.id, u.full_name, u.username, u.profile_picture, u.last_seen
            FROM users u
            WHERE u.id != ? AND COALESCE(u.is_suspended, 0) = 0
              AND COALESCE(u.online, 0) = 1
              AND (
                  EXISTS (SELECT 1 FROM follows f WHERE f.follower_id = ? AND f.followed_id = u.id)
                  OR EXISTS (SELECT 1 FROM follows f WHERE f.follower_id = u.id AND f.followed_id = ?)
              )
              AND NOT EXISTS (
                  SELECT 1 FROM blocks b
                  WHERE (b.blocker_id = ? AND b.blocked_id = u.id)
                     OR (b.blocker_id = u.id AND b.blocked_id = ?)
              )
            ORDER BY u.last_seen DESC LIMIT 8
            ''',
            (session['user_id'], session['user_id'], session['user_id'], session['user_id'], session['user_id']),
        ).fetchall()
        friends_online = [
            dict(row) for row in online_rows if presence_is_recent(row['last_seen'])
        ]

    trend_rows = get_db().execute(
        '''SELECT p.caption
           FROM posts p JOIN users u ON u.id = p.user_id
           WHERE COALESCE(p.draft, 0) = 0
             AND COALESCE(p.privacy, 'public') = 'public'
             AND COALESCE(u.is_suspended, 0) = 0
           ORDER BY p.created_at DESC, p.id DESC LIMIT 300'''
    ).fetchall()
    trend_counts = {}
    for trend_row in trend_rows:
        post_tags = set()
        for token in str(trend_row['caption'] or '').split():
            tag = token.strip(".,!?;:()[]{}<>\\\"'").lower()
            if tag.startswith('#') and 2 <= len(tag) <= 36:
                post_tags.add(tag[1:])
        for tag in post_tags:
            trend_counts[tag] = trend_counts.get(tag, 0) + 1
    trending_tags = [
        {'name': name, 'count': count}
        for name, count in sorted(trend_counts.items(), key=lambda item: (-item[1], item[0]))[:5]
    ]

    signature_feature = build_signature_feature(user, people, query)
    return render_template(
        'dashboard.html', user=user, posts=posts, people=people, query=query,
        feed_mode=feed_mode, stories=get_active_stories(), pulses=get_active_pulses(), signature_feature=signature_feature,
        post_count=total_posts, page=page, page_count=page_count, category_query='', feed_error=False,
        friends_online=friends_online, trending_tags=trending_tags,
    )


@app.route('/stories/create', methods=['POST'])
@login_required
def create_story():
    caption = request.form.get('caption', '').strip()[:500]
    poll_question = request.form.get('poll_question', '').strip()[:160]
    raw_poll_options = request.form.get('poll_options', '').strip()
    poll_options = []
    if poll_question or raw_poll_options:
        source_options = raw_poll_options.split('|') if '|' in raw_poll_options else raw_poll_options.splitlines()
        poll_options = []
        for item in source_options:
            option = item.strip()[:60]
            if option and option.casefold() not in {existing.casefold() for existing in poll_options}:
                poll_options.append(option)
        if not poll_question or not 2 <= len(poll_options) <= 4:
            flash('A story poll needs a question and 2 to 4 different options. Separate options with |.', 'error')
            return redirect(url_for('dashboard'))

    media = request.files.get('media')
    media_path = ''
    media_type = 'text'
    if media and media.filename:
        try:
            media_type, _safe_filename = inspect_message_media(media)
            if media_type not in {'image', 'video'}:
                raise ValueError('Stories support photos and videos only.')
            media_path = save_media_upload(media, 'private', UPLOAD_FOLDER)
        except (MediaStorageError, OSError, ValueError) as error:
            app.logger.info('Story upload rejected: %s', error)
            flash(str(error) if isinstance(error, ValueError) else 'Zrydy could not store that story. Please try again.', 'error')
            return redirect(url_for('dashboard'))
    if not caption and not media_path and not poll_question:
        flash('Add a photo, video, short note, or poll to your story.', 'error')
        return redirect(url_for('dashboard'))
    expires_at = (datetime.utcnow() + timedelta(hours=24)).strftime('%Y-%m-%d %H:%M:%S')
    db = get_db()
    story = db.execute(
        '''INSERT INTO stories (user_id, caption, media_path, media_type, expires_at)
           VALUES (?, ?, ?, ?, ?) RETURNING id''',
        (session['user_id'], caption, media_path, media_type, expires_at),
    ).fetchone()
    if poll_question:
        db.execute(
            'INSERT INTO polls (user_id, story_id, question, options, expires_at) VALUES (?, ?, ?, ?, ?)',
            (session['user_id'], story['id'], poll_question, json.dumps(poll_options, ensure_ascii=False), expires_at),
        )
    db.commit()
    flash('Your story is live for 24 hours.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/story-asset/<int:story_id>')
def story_asset(story_id):
    now = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
    story = get_db().execute(
        '''SELECT s.id, s.user_id, s.media_path, u.privacy_default, u.is_suspended
           FROM stories s JOIN users u ON u.id = s.user_id
           WHERE s.id = ?
             AND (
                 s.expires_at > ?
                 OR EXISTS (
                     SELECT 1 FROM story_highlight_items hi
                     JOIN story_highlights h ON h.id = hi.highlight_id
                     WHERE hi.story_id = s.id
                 )
             )''',
        (story_id, now),
    ).fetchone()
    if story is None or not story['media_path'] or story['is_suspended']:
        abort(404)
    viewer_id = session.get('user_id', 0)
    if (story['privacy_default'] or 'public') != 'public' and viewer_id != story['user_id'] and not (
        viewer_id and get_db().execute(
            'SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?',
            (viewer_id, story['user_id']),
        ).fetchone()
    ):
        abort(404)
    if viewer_id and get_db().execute(
        '''SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)
           LIMIT 1''',
        (viewer_id, story['user_id'], story['user_id'], viewer_id),
    ).fetchone():
        abort(404)
    media_path = story['media_path']
    if is_storage_key(media_path, 'private'):
        if not media_storage.enabled:
            abort(404)
        response = redirect(media_storage.signed_private_url(media_path), code=302)
        response.headers['Cache-Control'] = 'private, no-store'
        return response
    if is_storage_key(media_path, 'public'):
        if (story['privacy_default'] or 'public') == 'private' or not media_storage.enabled:
            abort(404)
        return redirect(media_storage.public_url(media_path), code=302)
    if '/' in media_path:
        abort(404)
    filename = Path(media_path).name
    private_file = PRIVATE_UPLOAD_FOLDER / filename
    if not private_file.is_file():
        abort(404)
    response = send_from_directory(PRIVATE_UPLOAD_FOLDER, filename, max_age=0)
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Pragma'] = 'no-cache'
    return response


@app.route('/stories/<int:story_id>/view', methods=['POST'])
@login_required
def view_story(story_id):
    db = get_db()
    now = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
    story = db.execute(
        '''SELECT s.id, s.user_id, u.privacy_default, u.is_suspended
           FROM stories s JOIN users u ON u.id = s.user_id
           WHERE s.id = ? AND s.expires_at > ?''',
        (story_id, now),
    ).fetchone()
    if story is None or story['is_suspended']:
        return jsonify({'error': 'Story is no longer available.'}), 404
    viewer_id = session.get('user_id', 0)
    if (story['privacy_default'] or 'public') == 'private' and viewer_id != story['user_id'] and not (
        viewer_id and db.execute(
            'SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?',
            (viewer_id, story['user_id']),
        ).fetchone()
    ):
        return jsonify({'error': 'Story is no longer available.'}), 404
    if db.execute(
        '''SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)
           LIMIT 1''',
        (session['user_id'], story['user_id'], story['user_id'], session['user_id']),
    ).fetchone():
        return jsonify({'error': 'Story is no longer available.'}), 404
    existing = db.execute(
        'SELECT 1 FROM story_views WHERE story_id = ? AND user_id = ?',
        (story_id, session['user_id']),
    ).fetchone()
    if not existing:
        db.execute('INSERT INTO story_views (story_id, user_id) VALUES (?, ?)', (story_id, session['user_id']))
        db.commit()
    count = fetch_scalar('SELECT COUNT(*) FROM story_views WHERE story_id = ?', (story_id,)) or 0
    return jsonify({'viewed': True, 'viewCount': count})


@app.route('/stories/<int:story_id>/react', methods=['POST'])
@login_required
def react_to_story(story_id):
    allowed_reactions = {'❤️', '😂', '😍', '🔥', '👏', '😮', '😢', '🎉'}
    reaction = (request.get_json(silent=True) or {}).get('reaction', '')
    if reaction not in allowed_reactions:
        return jsonify({'error': 'Choose a supported reaction.'}), 400
    db = get_db()
    now = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
    story = db.execute(
        '''SELECT s.id, s.user_id, u.privacy_default, u.is_suspended
           FROM stories s JOIN users u ON u.id = s.user_id
           WHERE s.id = ? AND s.expires_at > ?''',
        (story_id, now),
    ).fetchone()
    if story is None or story['is_suspended']:
        return jsonify({'error': 'Story is no longer available.'}), 404
    if (story['privacy_default'] or 'public') == 'private' and session['user_id'] != story['user_id'] and not db.execute(
        'SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?',
        (session['user_id'], story['user_id']),
    ).fetchone():
        return jsonify({'error': 'Story is no longer available.'}), 404
    if db.execute(
        '''SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)
           LIMIT 1''',
        (session['user_id'], story['user_id'], story['user_id'], session['user_id']),
    ).fetchone():
        return jsonify({'error': 'Story is no longer available.'}), 404
    existing = db.execute(
        'SELECT reaction FROM story_reactions WHERE story_id = ? AND user_id = ?',
        (story_id, session['user_id']),
    ).fetchone()
    selected = ''
    if existing and existing['reaction'] == reaction:
        db.execute('DELETE FROM story_reactions WHERE story_id = ? AND user_id = ?', (story_id, session['user_id']))
    else:
        db.execute(
            '''INSERT INTO story_reactions (story_id, user_id, reaction)
               VALUES (?, ?, ?)
               ON CONFLICT (story_id, user_id) DO UPDATE
               SET reaction = excluded.reaction, created_at = CURRENT_TIMESTAMP''',
            (story_id, session['user_id'], reaction),
        )
        selected = reaction
    if selected and story['user_id'] != session['user_id']:
        notify(
            story['user_id'], session['user_id'], 'story_reaction',
            f"{session.get('username', 'Someone')} reacted {reaction} to your story.",
            url_for('dashboard', _anchor='stories'),
        )
    db.commit()
    total = fetch_scalar('SELECT COUNT(*) FROM story_reactions WHERE story_id = ?', (story_id,)) or 0
    return jsonify({'reaction': selected, 'total': total})


@app.route('/stories/<int:story_id>/reply', methods=['POST'])
@login_required
def reply_to_story(story_id):
    body = request.form.get('body', '').strip()[:500]
    if not body:
        return jsonify({'error': 'Write a reply first.'}), 400
    db = get_db()
    now = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
    story = db.execute(
        '''SELECT s.id, s.user_id, u.privacy_default, u.is_suspended
           FROM stories s JOIN users u ON u.id = s.user_id
           WHERE s.id = ? AND s.expires_at > ?''',
        (story_id, now),
    ).fetchone()
    if story is None or story['is_suspended']:
        return jsonify({'error': 'Story is no longer available.'}), 404
    if (story['privacy_default'] or 'public') == 'private' and session['user_id'] != story['user_id'] and not db.execute(
        'SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?',
        (session['user_id'], story['user_id']),
    ).fetchone():
        return jsonify({'error': 'Story is no longer available.'}), 404
    if db.execute(
        '''SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)
           LIMIT 1''',
        (session['user_id'], story['user_id'], story['user_id'], session['user_id']),
    ).fetchone():
        return jsonify({'error': 'Story is no longer available.'}), 404
    db.execute(
        'INSERT INTO story_replies (story_id, user_id, body) VALUES (?, ?, ?)',
        (story_id, session['user_id'], body),
    )
    if story['user_id'] != session['user_id']:
        notify(
            story['user_id'], session['user_id'], 'story_reply',
            f"{session.get('username', 'Someone')} replied to your story.",
            url_for('dashboard', _anchor='stories'),
        )
    db.commit()
    return jsonify({'sent': True, 'message': 'Story reply sent.'})


@app.route('/stories/<int:story_id>/highlight', methods=['POST'])
@login_required
def add_story_to_highlight(story_id):
    db = get_db()
    story = db.execute(
        'SELECT id, user_id FROM stories WHERE id = ?',
        (story_id,),
    ).fetchone()
    if story is None or story['user_id'] != session['user_id']:
        abort(404)

    highlight_id = request.form.get('highlight_id', '').strip()
    title = request.form.get('title', '').strip()[:32]
    if highlight_id:
        if not highlight_id.isdigit():
            return jsonify({'error': 'Choose a valid highlight.'}), 400
        highlight = db.execute(
            'SELECT id FROM story_highlights WHERE id = ? AND user_id = ?',
            (int(highlight_id), session['user_id']),
        ).fetchone()
        if highlight is None:
            return jsonify({'error': 'That highlight does not belong to your account.'}), 404
        highlight_id = highlight['id']
    else:
        if not title:
            return jsonify({'error': 'Enter a name for your highlight.'}), 400
        highlight = db.execute(
            '''INSERT INTO story_highlights (user_id, title)
               VALUES (?, ?)
               ON CONFLICT (user_id, title) DO UPDATE
               SET updated_at = CURRENT_TIMESTAMP
               RETURNING id''',
            (session['user_id'], title),
        ).fetchone()
        highlight_id = highlight['id']

    position = fetch_scalar(
        'SELECT COALESCE(MAX(position), -1) + 1 FROM story_highlight_items WHERE highlight_id = ?',
        (highlight_id,),
    )
    inserted = db.execute(
        '''INSERT INTO story_highlight_items (highlight_id, story_id, position)
           VALUES (?, ?, ?)
           ON CONFLICT (highlight_id, story_id) DO NOTHING''',
        (highlight_id, story_id, position),
    )
    db.execute(
        'UPDATE story_highlights SET updated_at = CURRENT_TIMESTAMP WHERE id = ?',
        (highlight_id,),
    )
    db.commit()
    already_saved = inserted.rowcount == 0
    return jsonify({
        'saved': not already_saved,
        'already_saved': already_saved,
        'highlight_id': highlight_id,
        'title': title or db.execute(
            'SELECT title FROM story_highlights WHERE id = ?', (highlight_id,)
        ).fetchone()['title'],
        'url': url_for('view_story_highlight', highlight_id=highlight_id),
    })


@app.route('/highlights/<int:highlight_id>')
def view_story_highlight(highlight_id):
    db = get_db()
    highlight = db.execute(
        '''SELECT h.*, u.username, u.full_name
           FROM story_highlights h JOIN users u ON u.id = h.user_id
           WHERE h.id = ? AND COALESCE(u.is_suspended, 0) = 0''',
        (highlight_id,),
    ).fetchone()
    if highlight is None:
        abort(404)
    viewer_id = session.get('user_id', 0)
    if viewer_id and db.execute(
        '''SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)
           LIMIT 1''',
        (viewer_id, highlight['user_id'], highlight['user_id'], viewer_id),
    ).fetchone():
        abort(404)
    stories = db.execute(
        '''SELECT s.id, s.caption, s.media_path, s.media_type, s.created_at,
                  (SELECT COUNT(*) FROM story_views sv WHERE sv.story_id = s.id) AS view_count
           FROM story_highlight_items hi
           JOIN stories s ON s.id = hi.story_id
           WHERE hi.highlight_id = ?
           ORDER BY hi.position, hi.created_at''',
        (highlight_id,),
    ).fetchall()
    return render_template(
        'story_highlight.html', highlight=dict(highlight),
        stories=[dict(story) for story in stories],
        is_owner=viewer_id == highlight['user_id'],
    )


@app.route('/highlights/<int:highlight_id>/delete', methods=['POST'])
@login_required
def delete_story_highlight(highlight_id):
    db = get_db()
    highlight = db.execute(
        'SELECT id FROM story_highlights WHERE id = ? AND user_id = ?',
        (highlight_id, session['user_id']),
    ).fetchone()
    if highlight is None:
        abort(404)
    db.execute('DELETE FROM story_highlight_items WHERE highlight_id = ?', (highlight_id,))
    db.execute('DELETE FROM story_highlights WHERE id = ?', (highlight_id,))
    db.commit()
    flash('Story highlight deleted.', 'success')
    return redirect(url_for('view_profile', user_id=session['user_id']))


@app.route('/stories/<int:story_id>/poll', methods=['GET', 'POST'])
def story_poll(story_id):
    db = get_db()
    now = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
    story = db.execute(
        '''SELECT s.id, s.user_id, p.id AS poll_id, p.question, p.options
           FROM stories s JOIN polls p ON p.story_id = s.id
           WHERE s.id = ? AND s.expires_at > ? AND p.expires_at > ?''',
        (story_id, now, now),
    ).fetchone()
    if story is None:
        return jsonify({'error': 'This story poll is no longer available.'}), 404
    viewer_id = session.get('user_id', 0)
    if viewer_id and db.execute(
        '''SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)
           LIMIT 1''',
        (viewer_id, story['user_id'], story['user_id'], viewer_id),
    ).fetchone():
        return jsonify({'error': 'This story poll is no longer available.'}), 404

    try:
        options = json.loads(story['options'])
    except (TypeError, ValueError):
        return jsonify({'error': 'This poll could not be loaded.'}), 500
    if not isinstance(options, list) or not 2 <= len(options) <= 4:
        return jsonify({'error': 'This poll could not be loaded.'}), 500

    if request.method == 'POST':
        if not viewer_id:
            return jsonify({'error': 'Log in to vote in this poll.'}), 401
        submitted = (request.get_json(silent=True) or {}).get('option_index')
        if submitted is None:
            submitted = request.form.get('option_index', '')
        try:
            option_index = int(submitted)
        except (TypeError, ValueError):
            return jsonify({'error': 'Choose one of the poll options.'}), 400
        if option_index < 0 or option_index >= len(options):
            return jsonify({'error': 'Choose one of the poll options.'}), 400
        db.execute(
            '''INSERT INTO poll_votes (poll_id, user_id, option_index)
               VALUES (?, ?, ?)
               ON CONFLICT (poll_id, user_id) DO UPDATE
               SET option_index = excluded.option_index, created_at = CURRENT_TIMESTAMP''',
            (story['poll_id'], viewer_id, option_index),
        )
        if story['user_id'] != viewer_id:
            notify(
                story['user_id'], viewer_id, 'story_poll_vote',
                f"{session.get('username', 'Someone')} voted in your story poll.",
                url_for('dashboard', _anchor='stories'),
            )
        db.commit()

    totals_by_option = {
        row['option_index']: row['total']
        for row in db.execute(
            'SELECT option_index, COUNT(*) AS total FROM poll_votes WHERE poll_id = ? GROUP BY option_index',
            (story['poll_id'],),
        ).fetchall()
    }
    totals = [totals_by_option.get(index, 0) for index in range(len(options))]
    my_vote = None
    if viewer_id:
        vote = db.execute(
            'SELECT option_index FROM poll_votes WHERE poll_id = ? AND user_id = ?',
            (story['poll_id'], viewer_id),
        ).fetchone()
        my_vote = vote['option_index'] if vote else None
    return jsonify({
        'question': story['question'],
        'options': options,
        'totals': totals,
        'total_votes': sum(totals),
        'my_vote': my_vote,
    })


@app.route('/live')
@login_required
def live():
    return render_template('live.html', pulses=get_active_pulses())


@app.route('/copilot/catch-up')
@login_required
def copilot_catch_up():
    db = get_db()
    posts = db.execute(
        '''SELECT p.caption, u.full_name, u.username, p.created_at
           FROM posts p JOIN users u ON u.id = p.user_id
           WHERE p.created_at >= datetime('now', '-72 hours')
           ORDER BY p.created_at DESC LIMIT 12''',
        (),
    ).fetchall() if not app.config['DATABASE_URL'] else db.execute(
        '''SELECT p.caption, u.full_name, u.username, p.created_at
           FROM posts p JOIN users u ON u.id = p.user_id
           WHERE p.created_at >= CURRENT_TIMESTAMP - INTERVAL '72 hours'
           ORDER BY p.created_at DESC LIMIT 12''',
        (),
    ).fetchall()
    if not posts:
        summary = 'Your community is quiet right now. This is a good moment to share a clear next step or start a Pulse.'
    else:
        names = sorted({row['full_name'] for row in posts if row['full_name']})
        topics = ' '.join((row['caption'] or '') for row in posts[:8]).strip()
        summary = f"{len(posts)} recent updates from {', '.join(names[:3])}. "
        summary += ('Recurring themes include: ' + topics[:220] + '...') if topics else 'The feed is active but has little text to summarize.'
    return jsonify({'summary': summary, 'source': 'deterministic-fallback', 'ai_enabled': bool(os.environ.get('AI_API_KEY', '').strip())})


@app.route('/pulses', methods=['POST'])
@login_required
def create_pulse():
    body = request.form.get('body', '').strip()[:280]
    topic = request.form.get('topic', '').strip()[:40]
    zone = request.form.get('zone', '').strip()[:40]
    try:
        hours = int(request.form.get('duration', '2'))
    except (TypeError, ValueError):
        hours = 2
    hours = min(4, max(1, hours))
    if not body:
        flash('Add what you are doing or looking for.', 'error')
        return redirect(request.referrer or url_for('dashboard'))
    expires_at = (datetime.utcnow() + timedelta(hours=hours)).strftime('%Y-%m-%d %H:%M:%S')
    db = get_db()
    pulse = db.execute(
        'INSERT INTO pulses (user_id, body, topic, zone, expires_at) VALUES (?, ?, ?, ?, ?) RETURNING id',
        (session['user_id'], body, topic, zone, expires_at),
    ).fetchone() if app.config['DATABASE_URL'] else None
    if pulse is None:
        cursor = db.execute(
            'INSERT INTO pulses (user_id, body, topic, zone, expires_at) VALUES (?, ?, ?, ?, ?)',
            (session['user_id'], body, topic, zone, expires_at),
        )
        pulse_id = cursor.lastrowid
    else:
        pulse_id = pulse['id']
    db.execute('INSERT INTO pulse_members (pulse_id, user_id) VALUES (?, ?) ON CONFLICT DO NOTHING', (pulse_id, session['user_id']))
    followers = db.execute('SELECT follower_id FROM follows WHERE followed_id = ?', (session['user_id'],)).fetchall()
    for follower in followers:
        notify(follower['follower_id'], session['user_id'], 'pulse', f"{session.get('username', 'Someone')} published a new Pulse.", url_for('pulse_room', pulse_id=pulse_id))
    db.commit()
    flash('Your Pulse is live.', 'success')
    return redirect(url_for('pulse_room', pulse_id=pulse_id))


@app.route('/pulses/<int:pulse_id>', methods=['GET', 'POST'])
@login_required
def pulse_room(pulse_id):
    db = get_db()
    now = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
    pulse = db.execute(
        'SELECT p.*, u.full_name, u.username FROM pulses p JOIN users u ON u.id = p.user_id WHERE p.id = ? AND p.status = ? AND p.expires_at > ?',
        (pulse_id, 'live', now),
    ).fetchone()
    if pulse is None:
        flash('This Pulse has expired or closed.', 'error')
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        body = request.form.get('body', '').strip()[:500]
        if body:
            db.execute('INSERT INTO pulse_messages (pulse_id, user_id, body) VALUES (?, ?, ?)', (pulse_id, session['user_id'], body))
            db.execute('INSERT INTO pulse_members (pulse_id, user_id) VALUES (?, ?) ON CONFLICT DO NOTHING', (pulse_id, session['user_id']))
            notify(pulse['user_id'], session['user_id'], 'pulse', f"{session.get('username', 'Someone')} joined or replied to your Pulse.", url_for('pulse_room', pulse_id=pulse_id))
            db.commit()
        return redirect(url_for('pulse_room', pulse_id=pulse_id))
    messages = db.execute(
        'SELECT pm.*, u.full_name, u.username FROM pulse_messages pm JOIN users u ON u.id = pm.user_id WHERE pm.pulse_id = ? ORDER BY pm.created_at ASC, pm.id ASC',
        (pulse_id,),
    ).fetchall()
    members = db.execute(
        'SELECT u.id, u.full_name, u.username FROM pulse_members pm JOIN users u ON u.id = pm.user_id WHERE pm.pulse_id = ? ORDER BY pm.joined_at ASC',
        (pulse_id,),
    ).fetchall()
    return render_template('pulse_room.html', pulse=pulse, messages=messages, members=members)


def get_active_pulses():
    db = get_db()
    now = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
    rows = db.execute(
        '''SELECT p.*, u.full_name, u.username, u.profile_picture,
                  (SELECT COUNT(*) FROM pulse_members pm WHERE pm.pulse_id = p.id) AS member_count
           FROM pulses p JOIN users u ON u.id = p.user_id
           WHERE p.status = 'live' AND p.expires_at > ?
           ORDER BY p.created_at DESC LIMIT 12''',
        (now,),
    ).fetchall()
    return [dict(row) for row in rows]


@app.route('/mute/<int:user_id>', methods=['POST'])
@login_required
def toggle_mute(user_id):
    db = get_db()
    existing = db.execute('SELECT 1 FROM mutes WHERE muter_id = ? AND muted_id = ?', (session['user_id'], user_id)).fetchone()
    if existing:
        db.execute('DELETE FROM mutes WHERE muter_id = ? AND muted_id = ?', (session['user_id'], user_id))
        flash('User unmuted.', 'success')
    else:
        db.execute('INSERT INTO mutes (muter_id, muted_id) VALUES (?, ?) ON CONFLICT DO NOTHING', (session['user_id'], user_id))
        flash('User muted.', 'success')
    db.commit()
    return redirect(request.referrer or url_for('dashboard'))


@app.route('/report', methods=['POST'])
@login_required
def report_content():
    target_type = request.form.get('target_type', '').strip().lower()
    target_id = request.form.get('target_id', '').strip()
    reason = request.form.get('reason', '').strip()[:500]
    if target_type not in {'post', 'comment', 'message', 'user', 'chat', 'problem'} or not target_id.isdigit() or not reason:
        flash('Choose a valid report type and reason.', 'error')
        return redirect(request.referrer or url_for('dashboard'))
    db = get_db()
    target_pk = int(target_id)

    if target_type in {'user', 'chat'}:
        target_user = get_user_by_id(target_pk)
        if target_user is None or target_pk == session['user_id']:
            abort(404)
    elif target_type == 'post':
        if get_viewable_post(target_pk) is None:
            abort(404)
    elif target_type == 'comment':
        comment = db.execute(
            'SELECT post_id FROM comments WHERE id = ?', (target_pk,)
        ).fetchone()
        if comment is None or get_viewable_post(comment['post_id']) is None:
            abort(404)
    elif target_type == 'message':
        now = datetime.utcnow().isoformat(timespec='seconds')
        message = db.execute(
            '''SELECT sender_id, recipient_id, is_deleted, expires_at
               FROM messages WHERE id = ?''',
            (target_pk,),
        ).fetchone()
        if (
            message is None
            or session['user_id'] not in (message['sender_id'], message['recipient_id'])
            or message['is_deleted']
            or (message['expires_at'] and message['expires_at'] <= now)
        ):
            abort(404)
        if db.execute(
            '''SELECT 1 FROM blocks
               WHERE (blocker_id = ? AND blocked_id = ?)
                  OR (blocker_id = ? AND blocked_id = ?)
               LIMIT 1''',
            (message['sender_id'], message['recipient_id'], message['recipient_id'], message['sender_id']),
        ).fetchone():
            abort(404)

    db.execute(
        'INSERT INTO reports (reporter_id, target_type, target_id, reason) VALUES (?, ?, ?, ?)',
        (session['user_id'], target_type, target_pk, reason),
    )
    db.commit()
    flash('Report submitted for moderation.', 'success')
    return redirect(request.referrer or url_for('dashboard'))



@app.route('/me')
@login_required
def me():
    db = get_db()
    user_id = session['user_id']
    user = dict(get_user_by_id(user_id))
    section = request.args.get('section', 'posts').strip().lower()
    if section not in {'posts', 'drafts', 'saved', 'followers', 'following'}:
        section = 'posts'

    counts = {
        'posts': fetch_scalar(
            'SELECT COUNT(*) FROM posts WHERE user_id = ? AND COALESCE(draft, 0) = 0',
            (user_id,),
        ) or 0,
        'drafts': fetch_scalar(
            'SELECT COUNT(*) FROM posts WHERE user_id = ? AND COALESCE(draft, 0) = 1',
            (user_id,),
        ) or 0,
        'saved': fetch_scalar(
            'SELECT COUNT(*) FROM saved_posts s JOIN posts p ON p.id = s.post_id WHERE s.user_id = ? AND COALESCE(p.draft, 0) = 0',
            (user_id,),
        ) or 0,
        'followers': fetch_scalar(
            'SELECT COUNT(*) FROM follows WHERE followed_id = ?',
            (user_id,),
        ) or 0,
        'following': fetch_scalar(
            'SELECT COUNT(*) FROM follows WHERE follower_id = ?',
            (user_id,),
        ) or 0,
    }

    posts = []
    people = []
    if section in {'posts', 'drafts', 'saved'}:
        if section == 'posts':
            where_clause = 'p.user_id = ? AND COALESCE(p.draft, 0) = 0'
            parameters = (user_id,)
        elif section == 'drafts':
            where_clause = 'p.user_id = ? AND COALESCE(p.draft, 0) = 1'
            parameters = (user_id,)
        else:
            where_clause = 's.user_id = ? AND COALESCE(p.draft, 0) = 0'
            parameters = (user_id,)
        saved_join = 'JOIN saved_posts s ON s.post_id = p.id' if section == 'saved' else ''
        rows = db.execute(
            f"""
            SELECT p.*, u.username, u.full_name, u.profile_picture,
                   (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) AS like_count,
                   (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id) AS comment_count,
                   (SELECT COUNT(*) FROM reposts r WHERE r.post_id = p.id) AS repost_count
            FROM posts p
            JOIN users u ON u.id = p.user_id
            {saved_join}
            WHERE {where_clause}
            ORDER BY p.created_at DESC, p.id DESC
            """,
            parameters,
        ).fetchall()
        posts = [dict(row) for row in rows]
        pinned_post_id = fetch_scalar('SELECT post_id FROM pinned_posts WHERE user_id = ?', (user_id,))
        for post in posts:
            post['is_pinned'] = post['id'] == pinned_post_id
            post.setdefault('music_path', '')
        if section == 'posts':
            posts.sort(key=lambda post: not post['is_pinned'])
    elif section == 'followers':
        people = db.execute(
            """
            SELECT u.id, u.full_name, u.username, u.profile_picture,
                   CASE WHEN EXISTS (
                       SELECT 1 FROM follows mine
                       WHERE mine.follower_id = ? AND mine.followed_id = u.id
                   ) THEN 1 ELSE 0 END AS following
            FROM follows f
            JOIN users u ON u.id = f.follower_id
            WHERE f.followed_id = ? AND COALESCE(u.is_suspended, 0) = 0
              AND NOT EXISTS (
                  SELECT 1 FROM blocks b
                  WHERE (b.blocker_id = ? AND b.blocked_id = u.id)
                     OR (b.blocker_id = u.id AND b.blocked_id = ?)
              )
            ORDER BY u.username
            """,
            (user_id, user_id, user_id, user_id),
        ).fetchall()
        people = [dict(person) for person in people]
    elif section == 'following':
        people = db.execute(
            """
            SELECT u.id, u.full_name, u.username, u.profile_picture,
                   CASE WHEN EXISTS (
                       SELECT 1 FROM follows mine
                       WHERE mine.follower_id = ? AND mine.followed_id = u.id
                   ) THEN 1 ELSE 0 END AS following
            FROM follows f
            JOIN users u ON u.id = f.followed_id
            WHERE f.follower_id = ? AND COALESCE(u.is_suspended, 0) = 0
              AND NOT EXISTS (
                  SELECT 1 FROM blocks b
                  WHERE (b.blocker_id = ? AND b.blocked_id = u.id)
                     OR (b.blocker_id = u.id AND b.blocked_id = ?)
              )
            ORDER BY u.username
            """,
            (user_id, user_id, user_id, user_id),
        ).fetchall()
        people = [dict(person) for person in people]

    return render_template(
        'me.html', user=user, section=section, counts=counts,
        posts=posts, people=people,
    )


@app.route('/draft/<int:post_id>/edit')
@login_required
def edit_draft(post_id):
    draft = get_db().execute(
        'SELECT * FROM posts WHERE id = ? AND user_id = ? AND COALESCE(draft, 0) = 1',
        (post_id, session['user_id']),
    ).fetchone()
    if not draft:
        abort(404)
    return render_template('create_post.html', draft=draft)


@app.route('/draft/<int:post_id>/publish', methods=['POST'])
@login_required
def publish_draft(post_id):
    db = get_db()
    updated = db.execute(
        'UPDATE posts SET draft = 0 WHERE id = ? AND user_id = ? AND COALESCE(draft, 0) = 1',
        (post_id, session['user_id']),
    )
    if updated.rowcount != 1:
        abort(404)
    db.commit()
    flash('Your draft is now published.', 'success')
    return redirect(url_for('me', section='posts'))


@app.route('/draft/<int:post_id>/delete', methods=['POST'])
@login_required
def delete_draft(post_id):
    db = get_db()
    draft = db.execute(
        'SELECT media_path, music_path FROM posts WHERE id = ? AND user_id = ? AND COALESCE(draft, 0) = 1',
        (post_id, session['user_id']),
    ).fetchone()
    if not draft:
        abort(404)
    db.execute('DELETE FROM saved_posts WHERE post_id = ?', (post_id,))
    db.execute('DELETE FROM likes WHERE post_id = ?', (post_id,))
    db.execute('DELETE FROM post_reactions WHERE post_id = ?', (post_id,))
    db.execute('DELETE FROM comments WHERE post_id = ?', (post_id,))
    db.execute('DELETE FROM reposts WHERE post_id = ?', (post_id,))
    db.execute('DELETE FROM posts WHERE id = ? AND user_id = ? AND COALESCE(draft, 0) = 1', (post_id, session['user_id']))
    db.commit()
    for filename in (draft['media_path'], draft['music_path']):
        if filename:
            try:
                scope = 'private' if is_storage_key(filename, 'private') or (PRIVATE_UPLOAD_FOLDER / Path(filename).name).is_file() else 'public'
                delete_stored_media(scope, filename, UPLOAD_FOLDER)
            except (OSError, MediaStorageError):
                app.logger.warning('Could not remove deleted draft media: %s', filename)
    flash('Draft deleted.', 'success')
    return redirect(url_for('me', section='drafts'))


@app.route('/profile/<int:user_id>')
def view_profile(user_id):
    db = get_db()
    user = get_user_by_id(user_id)
    if user is None or user['is_suspended'] or (('is_banned' in user.keys()) and user['is_banned']):
        return 'Profile not found.', 404
    viewer_id = session.get('user_id', 0)
    if viewer_id != user_id and user['privacy_default'] != 'public' and not db.execute(
        'SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?',
        (viewer_id, user_id),
    ).fetchone():
        return 'Profile not found.', 404
    if 'user_id' in session and db.execute(
        'SELECT 1 FROM blocks WHERE (blocker_id = ? AND blocked_id = ?) OR (blocker_id = ? AND blocked_id = ?)',
        (session['user_id'], user_id, user_id, session['user_id']),
    ).fetchone():
        return 'Profile not found.', 404
    user = dict(user)
    user['follower_count'] = fetch_scalar('SELECT COUNT(*) FROM follows WHERE followed_id = ?', (user_id,)) or 0
    user['following_count'] = fetch_scalar('SELECT COUNT(*) FROM follows WHERE follower_id = ?', (user_id,)) or 0
    viewer_id = session.get('user_id', 0)
    user['post_count'] = 0
    user['like_count'] = 0
    user['following'] = bool('user_id' in session and db.execute(
        'SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?', (session['user_id'], user_id),
    ).fetchone())
    posts = db.execute(
        '''SELECT p.*, (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) AS like_count,
                  (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id) AS comment_count,
                  (SELECT COUNT(*) FROM reposts r WHERE r.post_id = p.id) AS repost_count
           FROM posts p
           WHERE p.user_id = ? AND COALESCE(p.draft, 0) = 0
             AND (
                 p.user_id = ?
                 OR (COALESCE(p.privacy, 'public') = 'public'
                     AND (COALESCE(?, 'public') = 'public' OR EXISTS (
                         SELECT 1 FROM follows f WHERE f.follower_id = ? AND f.followed_id = p.user_id
                     )))
                 OR (COALESCE(p.privacy, 'public') IN ('circle', 'followers') AND EXISTS (
                     SELECT 1 FROM follows f WHERE f.follower_id = ? AND f.followed_id = p.user_id
                 ))
             )
           ORDER BY p.created_at DESC''',
        (user_id, viewer_id, user['privacy_default'], viewer_id, viewer_id),
    ).fetchall()
    pinned_post_id = fetch_scalar('SELECT post_id FROM pinned_posts WHERE user_id = ?', (user_id,))
    posts = [dict(row) for row in posts]
    for post in posts:
        post['is_pinned'] = post['id'] == pinned_post_id
    posts.sort(key=lambda post: not post['is_pinned'])
    reposts = db.execute(
        '''SELECT p.*, u.username, u.full_name, u.profile_picture,
                  (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) AS like_count,
                  (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id) AS comment_count,
                  (SELECT COUNT(*) FROM reposts r2 WHERE r2.post_id = p.id) AS repost_count
           FROM reposts r JOIN posts p ON p.id = r.post_id JOIN users u ON u.id = p.user_id
           WHERE r.user_id = ?
             AND (
                 p.user_id = ?
                 OR (COALESCE(p.privacy, 'public') = 'public'
                     AND (COALESCE(u.privacy_default, 'public') = 'public' OR EXISTS (
                         SELECT 1 FROM follows f WHERE f.follower_id = ? AND f.followed_id = p.user_id
                     )))
                 OR (COALESCE(p.privacy, 'public') IN ('circle', 'followers') AND EXISTS (
                     SELECT 1 FROM follows f WHERE f.follower_id = ? AND f.followed_id = p.user_id
                 ))
             )
             AND NOT EXISTS (
                 SELECT 1 FROM blocks b
                 WHERE (b.blocker_id = ? AND b.blocked_id = p.user_id)
                    OR (b.blocker_id = p.user_id AND b.blocked_id = ?)
             )
           ORDER BY r.created_at DESC''',
        (user_id, viewer_id, viewer_id, viewer_id, viewer_id, viewer_id),
    ).fetchall()
    user['post_count'] = len(posts)
    user['like_count'] = sum(row['like_count'] for row in posts)
    highlights = db.execute(
        '''SELECT h.id, h.title, h.updated_at,
                  (SELECT COUNT(*) FROM story_highlight_items hi WHERE hi.highlight_id = h.id) AS story_count,
                  (SELECT hi.story_id FROM story_highlight_items hi
                   WHERE hi.highlight_id = h.id ORDER BY hi.position, hi.created_at LIMIT 1) AS cover_story_id
           FROM story_highlights h
           WHERE h.user_id = ?
             AND EXISTS (SELECT 1 FROM story_highlight_items hi WHERE hi.highlight_id = h.id)
           ORDER BY h.updated_at DESC, h.id DESC''',
        (user_id,),
    ).fetchall()
    highlights = [dict(row) for row in highlights]
    is_self = 'user_id' in session and session['user_id'] == user_id
    return render_template(
        'public_profile.html', user=user, posts=posts, reposts=reposts,
        highlights=highlights, is_self=is_self,
    )


@app.route('/user/<int:user_id>/follow', methods=['POST'])
@login_required
def toggle_follow(user_id):
    target = get_user_by_id(user_id)
    if user_id == session['user_id'] or target is None or target['is_suspended']:
        if request.headers.get('X-Requested-With') == 'fetch':
            return jsonify({'error': 'You cannot follow this account.'}), 400
        return redirect(request.referrer or url_for('dashboard'))
    db = get_db()
    if db.execute(
        '''SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)
           LIMIT 1''',
        (session['user_id'], user_id, user_id, session['user_id']),
    ).fetchone():
        if request.headers.get('X-Requested-With') == 'fetch':
            return jsonify({'error': 'You cannot follow this account.'}), 404
        flash('You cannot follow this account.', 'error')
        return redirect(request.referrer or url_for('dashboard'))
    existing = db.execute('SELECT 1 FROM follows WHERE follower_id = ? AND followed_id = ?', (session['user_id'], user_id)).fetchone()
    if existing:
        db.execute('DELETE FROM follows WHERE follower_id = ? AND followed_id = ?', (session['user_id'], user_id))
    else:
        db.execute('INSERT INTO follows (follower_id, followed_id) VALUES (?, ?)', (session['user_id'], user_id))
        notify(user_id, session['user_id'], 'follow', f"{session.get('username', 'Someone')} started following you.", url_for('dashboard', q=session.get('username', '')))
    db.commit()
    following = existing is None
    if request.headers.get('X-Requested-With') == 'fetch':
        return jsonify({'following': following})
    return redirect(request.referrer or url_for('dashboard'))


@app.route('/user/<int:user_id>/block', methods=['POST'])
@login_required
def toggle_block(user_id):
    if user_id == session['user_id']:
        return redirect(request.referrer or url_for('dashboard'))
    db = get_db()
    existing = db.execute('SELECT 1 FROM blocks WHERE blocker_id = ? AND blocked_id = ?', (session['user_id'], user_id)).fetchone()
    if existing:
        db.execute('DELETE FROM blocks WHERE blocker_id = ? AND blocked_id = ?', (session['user_id'], user_id))
        flash('User unblocked.', 'success')
    else:
        db.execute('INSERT INTO blocks (blocker_id, blocked_id) VALUES (?, ?)', (session['user_id'], user_id))
        db.execute('DELETE FROM follows WHERE (follower_id = ? AND followed_id = ?) OR (follower_id = ? AND followed_id = ?)', (session['user_id'], user_id, user_id, session['user_id']))
        flash('User blocked.', 'success')
    db.commit()
    return redirect(request.referrer or url_for('dashboard'))


@app.route('/notifications/read', methods=['POST'])
@login_required
def mark_notifications_read():
    db = get_db()
    db.execute('UPDATE notifications SET is_read = 1 WHERE user_id = ?', (session['user_id'],))
    db.commit()
    return redirect(request.referrer or url_for('dashboard'))


@app.route('/messages/<int:user_id>/delete', methods=['POST'])
@login_required
def delete_conversation(user_id):
    db = get_db()
    db.execute(
        'INSERT INTO hidden_conversations (user_id, other_user_id) VALUES (?, ?) ON CONFLICT DO NOTHING',
        (session['user_id'], user_id),
    )
    db.commit()
    flash('Conversation hidden from your inbox. The other person can still see their chat.', 'success')
    return redirect(url_for('messages'))


@app.route('/messages')
@login_required
def messages():
    db = get_db()
    db.execute('DELETE FROM messages WHERE expires_at IS NOT NULL AND expires_at <= ?', (datetime.utcnow().isoformat(timespec='seconds'),))
    db.commit()
    conversations = db.execute(
        '''
        SELECT u.id, u.full_name, u.username, u.profile_picture,
               m.body, m.created_at
        FROM users u
        JOIN messages m ON m.id = (
            SELECT m2.id FROM messages m2
            WHERE ((m2.sender_id = ? AND m2.recipient_id = u.id)
               OR (m2.sender_id = u.id AND m2.recipient_id = ?)) AND m2.is_deleted = 0
            ORDER BY m2.created_at DESC, m2.id DESC LIMIT 1
        )
        WHERE u.id != ?
          AND COALESCE(u.is_suspended, 0) = 0
          AND NOT EXISTS (
              SELECT 1 FROM hidden_conversations hc
              WHERE hc.user_id = ? AND hc.other_user_id = u.id
          )
          AND NOT EXISTS (
              SELECT 1 FROM blocks b
              WHERE (b.blocker_id = ? AND b.blocked_id = u.id)
                 OR (b.blocker_id = u.id AND b.blocked_id = ?)
          )
        ORDER BY m.created_at DESC
        ''',
        (session['user_id'], session['user_id'], session['user_id'], session['user_id'], session['user_id'], session['user_id']),
    ).fetchall()
    groups = db.execute(
        '''
        SELECT g.id, g.name, COUNT(gm2.user_id) AS member_count
        FROM groups g
        JOIN group_members gm ON gm.group_id = g.id AND gm.user_id = ?
        LEFT JOIN group_members gm2 ON gm2.group_id = g.id
        GROUP BY g.id
        ORDER BY g.created_at DESC
        ''',
        (session['user_id'],),
    ).fetchall()
    alerts = db.execute(
        '''SELECT n.*, u.username AS actor_username, u.full_name AS actor_name
           FROM notifications n LEFT JOIN users u ON u.id = n.actor_id
           WHERE n.user_id = ?
           ORDER BY n.is_read ASC, n.created_at DESC, n.id DESC LIMIT 50''',
        (session['user_id'],),
    ).fetchall()
    return render_template('messages.html', conversations=conversations, users=get_all_users(), groups=groups, alerts=alerts)


@app.route('/groups/create', methods=['POST'])
@login_required
def create_group():
    name = request.form.get('name', '').strip()[:80]
    requested_ids = {
        int(value) for value in request.form.getlist('member_ids')
        if value.isdigit() and int(value) != session['user_id']
    }
    if not name:
        flash('Enter a group name.', 'error')
        return redirect(url_for('messages'))
    if len(requested_ids) > 50:
        flash('A group can have up to 50 invited members.', 'error')
        return redirect(url_for('messages'))

    db = get_db()
    member_ids = {session['user_id']}
    if requested_ids:
        placeholders = ','.join('?' for _ in requested_ids)
        eligible_rows = db.execute(
            f'''SELECT u.id FROM users u
                WHERE u.id IN ({placeholders})
                  AND COALESCE(u.is_suspended, 0) = 0
                  AND NOT EXISTS (
                      SELECT 1 FROM blocks b
                      WHERE (b.blocker_id = ? AND b.blocked_id = u.id)
                         OR (b.blocker_id = u.id AND b.blocked_id = ?)
                  )''',
            (*requested_ids, session['user_id'], session['user_id']),
        ).fetchall()
        member_ids.update(row['id'] for row in eligible_rows)

    group = db.execute(
        'INSERT INTO groups (name, owner_id) VALUES (?, ?) RETURNING id',
        (name, session['user_id']),
    ).fetchone()
    db.executemany(
        'INSERT INTO group_members (group_id, user_id) VALUES (?, ?) ON CONFLICT DO NOTHING',
        [(group['id'], user_id) for user_id in member_ids],
    )
    db.commit()
    omitted = len(requested_ids) - (len(member_ids) - 1)
    if omitted:
        flash('Some selected accounts were not added because they are unavailable or blocked.', 'info')
    flash('Group created.', 'success')
    return redirect(url_for('group_conversation', group_id=group['id']))


@app.route('/groups/<int:group_id>', methods=['GET', 'POST'])
@login_required
def group_conversation(group_id):
    db = get_db()
    group = db.execute(
        '''
        SELECT g.* FROM groups g
        JOIN group_members gm ON gm.group_id = g.id
        WHERE g.id = ? AND gm.user_id = ?
        ''',
        (group_id, session['user_id']),
    ).fetchone()
    if group is None:
        flash('That group could not be found.', 'error')
        return redirect(url_for('messages'))
    if request.method == 'POST':
        body = request.form.get('body', '').strip()
        if body:
            db.execute(
                'INSERT INTO group_messages (group_id, sender_id, body) VALUES (?, ?, ?)',
                (group_id, session['user_id'], body),
            )
            members = db.execute(
                '''SELECT gm.user_id
                   FROM group_members gm JOIN users u ON u.id = gm.user_id
                   WHERE gm.group_id = ? AND gm.user_id != ?
                     AND COALESCE(u.is_suspended, 0) = 0
                     AND NOT EXISTS (
                         SELECT 1 FROM blocks b
                         WHERE (b.blocker_id = ? AND b.blocked_id = gm.user_id)
                            OR (b.blocker_id = gm.user_id AND b.blocked_id = ?)
                     )''',
                (group_id, session['user_id'], session['user_id'], session['user_id']),
            ).fetchall()
            for member in members:
                notify(member['user_id'], session['user_id'], 'message', f"New group message in {group['name']}.", url_for('group_conversation', group_id=group_id))
            db.commit()
        return redirect(url_for('group_conversation', group_id=group_id))
    group_messages = db.execute(
        '''
        SELECT gm.*, u.username, u.full_name
        FROM group_messages gm JOIN users u ON u.id = gm.sender_id
        WHERE gm.group_id = ? AND COALESCE(u.is_suspended, 0) = 0
          AND NOT EXISTS (
              SELECT 1 FROM blocks b
              WHERE (b.blocker_id = ? AND b.blocked_id = gm.sender_id)
                 OR (b.blocker_id = gm.sender_id AND b.blocked_id = ?)
          )
        ORDER BY gm.created_at ASC, gm.id ASC
        ''',
        (group_id, session['user_id'], session['user_id']),
    ).fetchall()
    members = db.execute(
        '''
        SELECT u.id, u.full_name, u.username
        FROM users u JOIN group_members gm ON gm.user_id = u.id
        WHERE gm.group_id = ? AND COALESCE(u.is_suspended, 0) = 0
          AND NOT EXISTS (
              SELECT 1 FROM blocks b
              WHERE (b.blocker_id = ? AND b.blocked_id = u.id)
                 OR (b.blocker_id = u.id AND b.blocked_id = ?)
          )
        ORDER BY u.username
        ''',
        (group_id, session['user_id'], session['user_id']),
    ).fetchall()
    return render_template('group_conversation.html', group=group, messages=group_messages, members=members)


@app.route('/messages/<int:user_id>', methods=['GET', 'POST'])
@login_required
def conversation(user_id):
    other_user = get_user_by_id(user_id)
    if other_user is None or other_user['id'] == session['user_id'] or other_user['is_suspended']:
        abort(404)

    db = get_db()
    if db.execute(
        '''SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)
           LIMIT 1''',
        (session['user_id'], user_id, user_id, session['user_id']),
    ).fetchone():
        abort(404)
    now_presence = datetime.utcnow().isoformat(timespec='seconds')
    db.execute('DELETE FROM hidden_conversations WHERE user_id = ? AND other_user_id = ?', (session['user_id'], user_id))
    db.execute('UPDATE users SET online = 1, last_seen = ? WHERE id = ?', (now_presence, session['user_id']))
    last_seen = other_user['last_seen'] if 'last_seen' in other_user.keys() else None
    if isinstance(last_seen, datetime):
        last_seen_value = last_seen
    else:
        try:
            last_seen_value = datetime.fromisoformat(str(last_seen)) if last_seen else None
        except ValueError:
            last_seen_value = None
    other_user_online = bool(other_user['online']) and bool(last_seen_value and datetime.utcnow() - last_seen_value < timedelta(minutes=2))
    if request.method == 'POST':
        message_subject = f"user:{session['user_id']}"
        if app.config['AUTH_RATE_LIMITS_ENABLED'] and rate_limit_exceeded(
            'message-send', [message_subject], 120, 3600,
        ):
            return 'Message limit reached. Please try again later.', 429
        body = request.form.get('body', '').strip()
        media = request.files.get('media') or request.files.get('camera_media')
        media_path = ''
        media_type = 'text'
        if media and media.filename:
            try:
                media_type, media_path = inspect_message_media(media)
            except ValueError as error:
                flash(str(error), 'error')
                return redirect(url_for('conversation', user_id=user_id))
            try:
                if media_storage.enabled:
                    media_path = media_storage.make_key('private', media_path)
                    media_storage.upload('private', media_path, media.stream, media.mimetype or 'application/octet-stream')
                else:
                    media.save(PRIVATE_UPLOAD_FOLDER / media_path)
            except MediaStorageError:
                app.logger.exception('Private message media upload failed')
                flash('Zrydy could not upload that attachment. Please try again.', 'error')
                return redirect(url_for('conversation', user_id=user_id))
        if body or media_path:
            db.execute('DELETE FROM hidden_conversations WHERE (user_id = ? AND other_user_id = ?) OR (user_id = ? AND other_user_id = ?)',
                       (session['user_id'], user_id, user_id, session['user_id']))
            if app.config['AUTH_RATE_LIMITS_ENABLED']:
                record_rate_limit_events('message-send', [message_subject])
            timer_hours = request.form.get('timer_hours', '720')
            if timer_hours not in {'24', '168', '720', '0'}:
                timer_hours = '720'
            expires_at = (datetime.utcnow() + timedelta(hours=int(timer_hours))).isoformat(timespec='seconds') if timer_hours != '0' else None
            db.execute(
                'INSERT INTO messages (sender_id, recipient_id, body, media_path, media_type, is_read, expires_at) VALUES (?, ?, ?, ?, ?, 0, ?)',
                (session['user_id'], user_id, body, media_path, media_type, expires_at),
            )
            notify(user_id, session['user_id'], 'message', f"{session.get('username', 'Someone')} sent you a message.", url_for('conversation', user_id=session['user_id']))
            db.commit()
        return redirect(url_for('conversation', user_id=user_id))

    now_read = datetime.utcnow().isoformat(timespec='seconds')
    db.execute('DELETE FROM messages WHERE expires_at IS NOT NULL AND expires_at <= ?', (now_read,))
    db.execute(
        'UPDATE messages SET is_read = 1, read_at = ? WHERE sender_id = ? AND recipient_id = ? AND is_read = 0',
        (now_read, user_id, session['user_id']),
    )
    db.execute("UPDATE users SET online = 1, last_seen = CURRENT_TIMESTAMP WHERE id = ?", (session['user_id'],))
    db.commit()

    messages_between_users = db.execute(
        '''
        SELECT m.*, u.username AS sender_username
        FROM messages m
        JOIN users u ON u.id = m.sender_id
        WHERE ((m.sender_id = ? AND m.recipient_id = ?) OR (m.sender_id = ? AND m.recipient_id = ?)) AND m.is_deleted = 0
        ORDER BY m.created_at ASC, m.id ASC
        ''',
        (session['user_id'], user_id, user_id, session['user_id']),
    ).fetchall()
    return render_template('conversation.html', other_user=other_user, messages=messages_between_users,
                           safety_banner=False, other_user_online=other_user_online,
                           forward_users=get_all_users())


@app.route('/messages/<int:user_id>/updates')
@login_required
def conversation_updates(user_id):
    current_user_id = session['user_id']
    if user_id == current_user_id:
        abort(404)

    db = get_db()
    peer = db.execute(
        '''
        SELECT u.id
        FROM users u
        WHERE u.id = ? AND COALESCE(u.is_suspended, 0) = 0
          AND NOT EXISTS (
              SELECT 1 FROM blocks b
              WHERE (b.blocker_id = ? AND b.blocked_id = u.id)
                 OR (b.blocker_id = u.id AND b.blocked_id = ?)
          )
        ''',
        (user_id, current_user_id, current_user_id),
    ).fetchone()
    if peer is None:
        abort(404)

    try:
        after_id = int(request.args.get('after', '0'))
    except (TypeError, ValueError):
        return jsonify({'error': 'The message cursor must be a valid number.'}), 400
    if after_id < 0:
        after_id = 0

    now = datetime.utcnow().isoformat(timespec='seconds')
    db.execute(
        'UPDATE users SET online = 1, last_seen = ? WHERE id = ?',
        (now, current_user_id),
    )
    db.execute(
        '''
        UPDATE messages
        SET is_read = 1, read_at = ?
        WHERE sender_id = ? AND recipient_id = ? AND is_read = 0
          AND is_deleted = 0
        ''',
        (now, user_id, current_user_id),
    )

    rows = db.execute(
        '''
        SELECT m.id, m.sender_id, m.recipient_id, m.body, m.media_path,
               m.media_type, m.created_at, m.edited_at, m.is_read, m.read_at,
               u.full_name AS sender_name, u.username AS sender_username
        FROM messages m
        JOIN users u ON u.id = m.sender_id
        WHERE ((m.sender_id = ? AND m.recipient_id = ?)
            OR (m.sender_id = ? AND m.recipient_id = ?))
          AND m.id > ? AND m.is_deleted = 0
          AND (m.expires_at IS NULL OR m.expires_at > ?)
        ORDER BY m.id ASC
        LIMIT 40
        ''',
        (current_user_id, user_id, user_id, current_user_id, after_id, now),
    ).fetchall()
    db.commit()

    new_messages = []
    last_id = after_id
    for row in rows:
        message_id = int(row['id'])
        last_id = max(last_id, message_id)
        media_path = row['media_path'] or ''
        new_messages.append({
            'id': message_id,
            'sender_id': row['sender_id'],
            'sender_name': row['sender_name'],
            'sender_username': row['sender_username'],
            'is_mine': row['sender_id'] == current_user_id,
            'body': row['body'] or '',
            'media_type': row['media_type'] or 'text',
            'media_url': url_for('uploaded_message_file', filename=media_path) if media_path else '',
            'created_at': str(row['created_at']),
            'edited_at': str(row['edited_at']) if row['edited_at'] else '',
            'is_read': bool(row['is_read']),
            'read_at': str(row['read_at']) if row['read_at'] else '',
        })

    response = jsonify({
        'messages': new_messages,
        'after': last_id,
        'has_more': len(rows) == 40,
        'server_time': now,
    })
    response.headers['Cache-Control'] = 'private, no-store, max-age=0'
    response.headers['Pragma'] = 'no-cache'
    return response


@app.route('/messages/<int:user_id>/receipts')
@login_required
def message_receipts(user_id):
    if user_id == session['user_id']:
        abort(404)
    db = get_db()
    peer = db.execute(
        '''SELECT u.id FROM users u
           WHERE u.id = ? AND COALESCE(u.is_suspended, 0) = 0
             AND NOT EXISTS (
                 SELECT 1 FROM blocks b
                 WHERE (b.blocker_id = ? AND b.blocked_id = u.id)
                    OR (b.blocker_id = u.id AND b.blocked_id = ?)
             )''',
        (user_id, session['user_id'], session['user_id']),
    ).fetchone()
    if peer is None:
        abort(404)
    now = datetime.utcnow().isoformat(timespec='seconds')
    rows = db.execute(
        '''SELECT id FROM messages
           WHERE sender_id = ? AND recipient_id = ?
             AND is_read = 1 AND is_deleted = 0
             AND (expires_at IS NULL OR expires_at > ?)''',
        (session['user_id'], user_id, now),
    ).fetchall()
    response = jsonify({'seen': [row['id'] for row in rows]})
    response.headers['Cache-Control'] = 'private, no-store, max-age=0'
    return response


@app.route('/presence/status/<int:user_id>')
@login_required
def presence_status(user_id):
    if user_id == session['user_id']:
        return jsonify({'online': True})
    row = get_db().execute(
        '''SELECT u.online, u.last_seen
           FROM users u
           WHERE u.id = ? AND COALESCE(u.is_suspended, 0) = 0
             AND NOT EXISTS (
                 SELECT 1 FROM blocks b
                 WHERE (b.blocker_id = ? AND b.blocked_id = u.id)
                    OR (b.blocker_id = u.id AND b.blocked_id = ?)
             )''',
        (user_id, session['user_id'], session['user_id']),
    ).fetchone()
    if not row:
        return jsonify({'online': False}), 404
    last_seen = row['last_seen']
    try:
        last_seen_value = last_seen if isinstance(last_seen, datetime) else datetime.fromisoformat(str(last_seen)) if last_seen else None
    except ValueError:
        last_seen_value = None
    online = bool(row['online']) and bool(last_seen_value and datetime.utcnow() - last_seen_value < timedelta(minutes=2))
    return jsonify({'online': online})


@app.route('/presence/ping', methods=['POST'])
@login_required
def presence_ping():
    now = datetime.utcnow().isoformat(timespec='seconds')
    get_db().execute('UPDATE users SET online = 1, last_seen = ? WHERE id = ?', (now, session['user_id']))
    get_db().commit()
    return jsonify({'online': True})


@app.route('/messages/<int:message_id>/edit', methods=['POST'])
@login_required
def edit_message(message_id):
    body = request.form.get('body', '').strip()[:5000]
    if not body:
        flash('A message cannot be empty.', 'error')
        return redirect(request.referrer or url_for('messages'))
    db = get_db()
    message = db.execute('SELECT * FROM messages WHERE id = ? AND sender_id = ?', (message_id, session['user_id'])).fetchone()
    if not message:
        abort(404)
    db.execute('UPDATE messages SET body = ?, edited_at = CURRENT_TIMESTAMP WHERE id = ?', (body, message_id))
    db.commit()
    return redirect(url_for('conversation', user_id=message['recipient_id'] if message['sender_id'] == session['user_id'] else message['sender_id']))


@app.route('/message/<int:message_id>/delete', methods=['POST'])
@login_required
def delete_message(message_id):
    db = get_db()
    message = db.execute('SELECT * FROM messages WHERE id = ? AND sender_id = ?', (message_id, session['user_id'])).fetchone()
    if not message:
        abort(404)
    db.execute("UPDATE messages SET is_deleted = 1, body = '', media_path = '' WHERE id = ?", (message_id,))
    db.commit()
    return redirect(url_for('conversation', user_id=message['recipient_id']))


@app.route('/messages/<int:message_id>/forward', methods=['POST'])
@login_required
def forward_message(message_id):
    db = get_db()
    message = db.execute(
        '''SELECT * FROM messages WHERE id = ? AND is_deleted = 0
           AND (sender_id = ? OR recipient_id = ?)''',
        (message_id, session['user_id'], session['user_id']),
    ).fetchone()
    if not message:
        abort(404)
    source_peer_id = message['recipient_id'] if message['sender_id'] == session['user_id'] else message['sender_id']
    source_blocked = db.execute(
        '''SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)
           LIMIT 1''',
        (session['user_id'], source_peer_id, source_peer_id, session['user_id']),
    ).fetchone()
    if source_blocked:
        abort(404)
    try:
        recipient_id = int(request.form.get('recipient_id', '0'))
    except (TypeError, ValueError):
        recipient_id = 0
    recipient = get_user_by_id(recipient_id)
    recipient_blocked = db.execute(
        '''SELECT 1 FROM blocks
           WHERE (blocker_id = ? AND blocked_id = ?)
              OR (blocker_id = ? AND blocked_id = ?)
           LIMIT 1''',
        (session['user_id'], recipient_id, recipient_id, session['user_id']),
    ).fetchone() if recipient else None
    if not recipient or recipient_id == session['user_id'] or recipient['is_suspended'] or recipient_blocked:
        flash('Choose an active member you can message.', 'error')
        return redirect(request.referrer or url_for('messages'))
    forwarded_body = 'Forwarded: ' + ((message['body'] or 'Attachment')[:4900])
    db.execute(
        '''INSERT INTO messages (sender_id, recipient_id, body, media_path, media_type, is_read, expires_at)
           VALUES (?, ?, ?, ?, ?, 0, ?)''',
        (session['user_id'], recipient_id, forwarded_body, message['media_path'] or '',
         message['media_type'] or 'text',
         (datetime.utcnow() + timedelta(days=30)).isoformat(timespec='seconds')),
    )
    db.execute(
        'DELETE FROM hidden_conversations WHERE (user_id = ? AND other_user_id = ?) OR (user_id = ? AND other_user_id = ?)',
        (session['user_id'], recipient_id, recipient_id, session['user_id']),
    )
    notify(recipient_id, session['user_id'], 'message', 'Someone forwarded you a message.', url_for('conversation', user_id=session['user_id']))
    db.commit()
    return redirect(url_for('conversation', user_id=recipient_id))


@app.route('/post/<int:post_id>/like', methods=['POST'])
@login_required
def toggle_like(post_id):
    post = get_viewable_post(post_id)
    if post is None:
        abort(404)
    db = get_db()
    existing = db.execute(
        'SELECT id FROM likes WHERE user_id = ? AND post_id = ?',
        (session['user_id'], post_id),
    ).fetchone()

    if existing:
        db.execute('DELETE FROM likes WHERE id = ?', (existing['id'],))
        flash('Like removed.', 'success')
    else:
        db.execute(
            'INSERT INTO likes (user_id, post_id) VALUES (?, ?)',
            (session['user_id'], post_id),
        )
        post = db.execute('SELECT user_id FROM posts WHERE id = ?', (post_id,)).fetchone()
        if post:
            notify(post['user_id'], session['user_id'], 'like', f"{session.get('username', 'Someone')} liked your post.", url_for('dashboard'))
        flash('Post liked.', 'success')

    db.commit()
    like_count = fetch_scalar('SELECT COUNT(*) FROM likes WHERE post_id = ?', (post_id,)) or 0
    if request.headers.get('X-Requested-With') == 'fetch':
        return jsonify({'liked': existing is None, 'likeCount': like_count})
    return redirect(url_for('dashboard'))


@app.route('/post/<int:post_id>/react', methods=['POST'])
@login_required
def react_to_post(post_id):
    allowed_reactions = {'❤️', '😂', '😍', '🔥', '👏', '😮', '😢', '🎉'}
    reaction = (request.get_json(silent=True) or {}).get('reaction', '')
    if reaction not in allowed_reactions:
        return jsonify({'error': 'Choose a supported reaction.'}), 400
    post = get_viewable_post(post_id)
    if post is None:
        return jsonify({'error': 'Post not found.'}), 404
    db = get_db()
    existing = db.execute(
        'SELECT reaction FROM post_reactions WHERE user_id = ? AND post_id = ?',
        (session['user_id'], post_id),
    ).fetchone()
    selected = ''
    if existing and existing['reaction'] == reaction:
        db.execute('DELETE FROM post_reactions WHERE user_id = ? AND post_id = ?', (session['user_id'], post_id))
    elif existing:
        db.execute(
            'UPDATE post_reactions SET reaction = ?, created_at = CURRENT_TIMESTAMP WHERE user_id = ? AND post_id = ?',
            (reaction, session['user_id'], post_id),
        )
        selected = reaction
    else:
        db.execute(
            'INSERT INTO post_reactions (user_id, post_id, reaction) VALUES (?, ?, ?)',
            (session['user_id'], post_id, reaction),
        )
        selected = reaction
    if selected:
        notify(post['user_id'], session['user_id'], 'reaction', f"{session.get('username', 'Someone')} reacted {reaction} to your post.", url_for('dashboard'))
    db.commit()
    rows = db.execute(
        'SELECT reaction, COUNT(*) AS total FROM post_reactions WHERE post_id = ? GROUP BY reaction',
        (post_id,),
    ).fetchall()
    counts = {row['reaction']: row['total'] for row in rows}
    return jsonify({'reaction': selected, 'counts': counts, 'total': sum(counts.values())})


@app.route('/post/<int:post_id>/comment', methods=['POST'])
@login_required
def add_comment(post_id):
    post = get_viewable_post(post_id)
    if post is None:
        abort(404)
    comment = request.form.get('comment', '').strip()
    parent_id = request.form.get('parent_id', '').strip()
    parent_id = int(parent_id) if parent_id.isdigit() else None
    if comment:
        db = get_db()
        db.execute(
            'INSERT INTO comments (post_id, user_id, body, parent_id) VALUES (?, ?, ?, ?)',
            (post_id, session['user_id'], comment, parent_id),
        )
        if post:
            notify(post['user_id'], session['user_id'], 'reply', f"{session.get('username', 'Someone')} replied to your post.", url_for('dashboard'))
        for handle in {word[1:].lower() for word in comment.replace(',', ' ').replace('.', ' ').split() if word.startswith('@') and len(word) > 1}:
            mentioned = db.execute('SELECT id FROM users WHERE LOWER(username) = ?', (handle,)).fetchone()
            if mentioned:
                notify(mentioned['id'], session['user_id'], 'mention', f"{session.get('username', 'Someone')} mentioned you in a comment.", url_for('dashboard'))
        db.commit()
        flash(f'Comment posted: {comment}', 'success')
    else:
        flash('Please write a comment before posting.', 'error')
    if request.headers.get('X-Requested-With') == 'fetch':
        comment_count = fetch_scalar('SELECT COUNT(*) FROM comments WHERE post_id = ?', (post_id,)) or 0
        return jsonify({'comment': comment, 'commentCount': comment_count})
    return redirect(url_for('dashboard'))


@app.route('/post/<int:post_id>/append', methods=['POST'])
@login_required
def append_living_drop(post_id):
    db = get_db()
    post = get_viewable_post(post_id)
    if post is None or post['user_id'] != session['user_id']:
        flash('Only the author can update this Living Drop.', 'error')
        return redirect(url_for('dashboard'))
    if not post['is_living_drop']:
        flash('This post is not a Living Drop.', 'error')
        return redirect(url_for('dashboard'))
    update = request.form.get('update', '').strip()[:1000]
    if update:
        timestamp = datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')
        caption = f"{post['caption']}\n\n[{timestamp}] {update}" if post['caption'] else f"[{timestamp}] {update}"
        db.execute('UPDATE posts SET caption = ? WHERE id = ?', (caption, post_id))
        db.commit()
        flash('Living Drop updated.', 'success')
    return redirect(url_for('dashboard'))


@app.route('/account/export')
@login_required
def export_account():
    db = get_db()
    user_id = session['user_id']
    user = get_user_by_id(user_id)
    payload = {
        'profile': {key: user[key] for key in ('id', 'full_name', 'username', 'email', 'bio', 'phone', 'banner_picture', 'interests', 'links', 'presence_state', 'privacy_default', 'quiet_mode', 'notification_preferences') if key in user.keys()},
        'posts': [dict(row) for row in db.execute('SELECT * FROM posts WHERE user_id = ?', (user_id,)).fetchall()],
        'messages': [dict(row) for row in db.execute('SELECT * FROM messages WHERE sender_id = ? OR recipient_id = ?', (user_id, user_id)).fetchall()],
        'follows': [dict(row) for row in db.execute('SELECT * FROM follows WHERE follower_id = ? OR followed_id = ?', (user_id, user_id)).fetchall()],
    }
    response = app.response_class(json.dumps(payload, ensure_ascii=False, indent=2), mimetype='application/json')
    response.headers['Content-Disposition'] = 'attachment; filename=zrydy-account-export.json'
    return response


@app.route('/account/delete', methods=['POST'])
@login_required
def delete_account():
    password = request.form.get('password', '')
    user = get_user_by_id(session['user_id'])
    if not check_password_hash(user['password_hash'], password):
        flash('Password confirmation failed. Your account was not deleted.', 'error')
        return redirect(url_for('profile'))
    db = get_db()
    user_id = session['user_id']

    def account_table_exists(table_name):
        if app.config['DATABASE_URL']:
            return bool(db.execute(
                '''SELECT 1 FROM information_schema.tables
                   WHERE table_schema = current_schema() AND table_name = ?''',
                (table_name,),
            ).fetchone())
        return bool(db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table_name,),
        ).fetchone())

    # Completed exchanges and the immutable credit ledger must survive account closure.
    preserve_exchange_history = False
    if account_table_exists('exchanges') and account_table_exists('help_posts'):
        preserve_exchange_history = bool(db.execute(
            '''SELECT 1 FROM exchanges e
               WHERE e.requester_id = ? OR e.helper_id = ? OR e.initiator_id = ?
                  OR e.help_post_id IN (SELECT id FROM help_posts WHERE user_id = ?)
               LIMIT 1''',
            (user_id, user_id, user_id, user_id),
        ).fetchone())

    # Remove every interaction attached to the account or to posts being deleted.
    owned_post_ids = db.execute(
        'SELECT id FROM posts WHERE user_id = ?', (user_id,)
    ).fetchall()
    db.execute(
        'DELETE FROM likes WHERE user_id = ? OR post_id IN (SELECT id FROM posts WHERE user_id = ?)',
        (user_id, user_id),
    )
    db.execute(
        'DELETE FROM post_reactions WHERE user_id = ? OR post_id IN (SELECT id FROM posts WHERE user_id = ?)',
        (user_id, user_id),
    )
    db.execute(
        'DELETE FROM comments WHERE user_id = ? OR post_id IN (SELECT id FROM posts WHERE user_id = ?)',
        (user_id, user_id),
    )
    db.execute(
        'DELETE FROM saved_posts WHERE user_id = ? OR post_id IN (SELECT id FROM posts WHERE user_id = ?)',
        (user_id, user_id),
    )
    db.execute(
        'DELETE FROM reposts WHERE user_id = ? OR post_id IN (SELECT id FROM posts WHERE user_id = ?)',
        (user_id, user_id),
    )
    db.execute(
        'DELETE FROM pinned_posts WHERE user_id = ? OR post_id IN (SELECT id FROM posts WHERE user_id = ?)',
        (user_id, user_id),
    )
    db.execute('DELETE FROM follows WHERE follower_id = ? OR followed_id = ?', (user_id, user_id))
    db.execute('DELETE FROM blocks WHERE blocker_id = ? OR blocked_id = ?', (user_id, user_id))
    db.execute('DELETE FROM mutes WHERE muter_id = ? OR muted_id = ?', (user_id, user_id))
    db.execute('DELETE FROM hidden_conversations WHERE user_id = ? OR other_user_id = ?', (user_id, user_id))

    # Capture all account-owned assets before their database references are removed.
    media_to_delete = set()
    account_media = db.execute(
        'SELECT profile_picture, banner_picture FROM users WHERE id = ?', (user_id,)
    ).fetchone()
    if account_media:
        media_to_delete.update(
            value for value in (account_media['profile_picture'], account_media['banner_picture']) if value
        )
    for row in db.execute(
        'SELECT media_path, music_path FROM posts WHERE user_id = ?', (user_id,)
    ).fetchall():
        media_to_delete.update(value for value in (row['media_path'], row['music_path']) if value)
    for row in db.execute(
        'SELECT media_path FROM messages WHERE sender_id = ? OR recipient_id = ?',
        (user_id, user_id),
    ).fetchall():
        if row['media_path']:
            media_to_delete.add(row['media_path'])

    db.execute('DELETE FROM messages WHERE sender_id = ? OR recipient_id = ?', (user_id, user_id))

    # Preserve groups that still have active members by transferring ownership.
    owned_groups = db.execute(
        'SELECT id FROM groups WHERE owner_id = ?', (user_id,)
    ).fetchall()
    empty_group_ids = []
    for group_row in owned_groups:
        successor = db.execute(
            '''SELECT gm.user_id
               FROM group_members gm JOIN users u ON u.id = gm.user_id
               WHERE gm.group_id = ? AND gm.user_id != ?
                 AND COALESCE(u.is_suspended, 0) = 0
               ORDER BY gm.joined_at ASC, gm.user_id ASC
               LIMIT 1''',
            (group_row['id'], user_id),
        ).fetchone()
        if successor:
            db.execute(
                'UPDATE groups SET owner_id = ? WHERE id = ?',
                (successor['user_id'], group_row['id']),
            )
        else:
            empty_group_ids.append(group_row['id'])
    if empty_group_ids:
        placeholders = ','.join('?' for _ in empty_group_ids)
        db.execute(f'DELETE FROM group_messages WHERE group_id IN ({placeholders})', empty_group_ids)
        db.execute(f'DELETE FROM group_members WHERE group_id IN ({placeholders})', empty_group_ids)
        db.execute(f'DELETE FROM groups WHERE id IN ({placeholders})', empty_group_ids)
    db.execute('DELETE FROM group_messages WHERE sender_id = ?', (user_id,))
    db.execute('DELETE FROM group_members WHERE user_id = ?', (user_id,))

    # Remove the account's pulse participation and authored pulse content.
    owned_pulses = db.execute(
        'SELECT id FROM pulses WHERE user_id = ?', (user_id,)
    ).fetchall()
    owned_pulse_ids = [row['id'] for row in owned_pulses]
    if owned_pulse_ids:
        placeholders = ','.join('?' for _ in owned_pulse_ids)
        db.execute(
            f'DELETE FROM pulse_messages WHERE pulse_id IN ({placeholders})',
            owned_pulse_ids,
        )
        db.execute(
            f'DELETE FROM pulse_members WHERE pulse_id IN ({placeholders})',
            owned_pulse_ids,
        )
        db.execute(f'DELETE FROM pulses WHERE id IN ({placeholders})', owned_pulse_ids)
    db.execute('DELETE FROM pulse_messages WHERE user_id = ?', (user_id,))
    db.execute('DELETE FROM pulse_members WHERE user_id = ?', (user_id,))

    # Remove notifications addressed to this account; retain other users' audit trail
    # while detaching this account as the actor.
    db.execute('DELETE FROM notifications WHERE user_id = ?', (user_id,))
    db.execute('UPDATE notifications SET actor_id = NULL WHERE actor_id = ?', (user_id,))
    db.execute('DELETE FROM reports WHERE reporter_id = ?', (user_id,))

    # If transaction history must be retained, remove other personal activity rows
    # explicitly because the anonymized account row remains for ledger references.
    if preserve_exchange_history:
        for table_name, column_name in (
            ('followed_categories', 'user_id'),
            ('helpful_marks', 'user_id'),
            ('group_message_reads', 'user_id'),
            ('chat_message_rate_events', 'user_id'),
            ('content_submissions', 'user_id'),
            ('active_sessions', 'user_id'),
            ('meeting_plan_shares', 'user_id'),
        ):
            if account_table_exists(table_name):
                db.execute(f'DELETE FROM {table_name} WHERE {column_name} = ?', (user_id,))
        if account_table_exists('post_helpful_marks'):
            db.execute(
                '''DELETE FROM post_helpful_marks
                   WHERE user_id = ?
                      OR post_id IN (SELECT id FROM posts WHERE user_id = ?)''',
                (user_id, user_id),
            )
        if account_table_exists('trust_reviews'):
            db.execute(
                "UPDATE trust_reviews SET body = '' WHERE reviewer_id = ?",
                (user_id,),
            )
        if account_table_exists('help_posts'):
            db.execute(
                '''UPDATE help_posts
                   SET description = 'This request is no longer available.',
                       time_estimate = '', location_mode = 'online', status = 'closed'
                   WHERE user_id = ?''',
                (user_id,),
            )
        if account_table_exists('time_credit_accounts') and account_table_exists('time_credit_ledger'):
            credit_account = db.execute(
                'SELECT balance FROM time_credit_accounts WHERE user_id = ?',
                (user_id,),
            ).fetchone()
            remaining_credit = int(credit_account['balance']) if credit_account else 0
            if remaining_credit > 0:
                db.execute(
                    '''INSERT INTO time_credit_ledger
                       (user_id, exchange_id, entry_type, delta_minutes)
                       VALUES (?, NULL, 'account_closure', ?)''',
                    (user_id, -remaining_credit),
                )
                db.execute(
                    'UPDATE time_credit_accounts SET balance = 0, updated_at = CURRENT_TIMESTAMP WHERE user_id = ?',
                    (user_id,),
                )

    # Remove story and poll references before deleting the member account.
    owned_stories = db.execute(
        'SELECT id, media_path FROM stories WHERE user_id = ?', (user_id,)
    ).fetchall()
    db.execute(
        '''DELETE FROM story_highlight_items
           WHERE highlight_id IN (SELECT id FROM story_highlights WHERE user_id = ?)
              OR story_id IN (SELECT id FROM stories WHERE user_id = ?)''',
        (user_id, user_id),
    )
    db.execute('DELETE FROM story_highlights WHERE user_id = ?', (user_id,))
    db.execute(
        'DELETE FROM story_views WHERE user_id = ? OR story_id IN (SELECT id FROM stories WHERE user_id = ?)',
        (user_id, user_id),
    )
    db.execute(
        'DELETE FROM story_reactions WHERE user_id = ? OR story_id IN (SELECT id FROM stories WHERE user_id = ?)',
        (user_id, user_id),
    )
    db.execute(
        'DELETE FROM story_replies WHERE user_id = ? OR story_id IN (SELECT id FROM stories WHERE user_id = ?)',
        (user_id, user_id),
    )
    db.execute(
        '''DELETE FROM poll_votes
           WHERE user_id = ?
              OR poll_id IN (
                  SELECT id FROM polls WHERE user_id = ?
                     OR story_id IN (SELECT id FROM stories WHERE user_id = ?)
              )''',
        (user_id, user_id, user_id),
    )
    db.execute(
        'DELETE FROM polls WHERE user_id = ? OR story_id IN (SELECT id FROM stories WHERE user_id = ?)',
        (user_id, user_id),
    )
    db.execute('DELETE FROM stories WHERE user_id = ?', (user_id,))

    db.execute('DELETE FROM posts WHERE user_id = ?', (user_id,))
    if preserve_exchange_history:
        user_columns = (
            {row['column_name'] for row in db.execute(
                '''SELECT column_name FROM information_schema.columns
                   WHERE table_schema = current_schema() AND table_name = 'users' '''
            ).fetchall()}
            if app.config['DATABASE_URL']
            else {row['name'] for row in db.execute('PRAGMA table_info(users)').fetchall()}
        )
        anonymized_values = {
            'full_name': 'Deleted member',
            'username': f'deleted_member_{user_id}',
            'email': f'deleted_member_{user_id}@deleted.invalid',
            'password_hash': generate_password_hash(secrets.token_urlsafe(48)),
            'bio': '',
            'profile_picture': '',
            'phone': '',
            'banner_picture': '',
            'interests': '',
            'skills': '',
            'languages': '',
            'links': '',
            'city': '',
            'presence_state': 'Quiet / Recharging',
            'privacy_default': 'private',
            'quiet_mode': 1,
            'notification_preferences': 'none',
            'settings_json': '{}',
            'is_admin': 0,
            'is_suspended': 1,
            'is_banned': 1,
            'suspension_reason': 'Account closed by member',
            'online': 0,
            'last_seen': None,
        }
        updates = [(column, value) for column, value in anonymized_values.items() if column in user_columns]
        assignments = ', '.join(f'{column} = ?' for column, _ in updates)
        db.execute(
            f'UPDATE users SET {assignments} WHERE id = ?',
            [value for _, value in updates] + [user_id],
        )
    else:
        db.execute('DELETE FROM users WHERE id = ?', (user_id,))
    db.commit()

    # Delete uploaded objects only after the database transaction succeeds.
    for media_key in media_to_delete:
        scope = (
            'private'
            if is_storage_key(media_key, 'private')
            or (PRIVATE_UPLOAD_FOLDER / Path(media_key).name).is_file()
            else 'public'
        )
        try:
            delete_stored_media(scope, media_key, UPLOAD_FOLDER)
        except (OSError, MediaStorageError):
            app.logger.warning('Could not remove deleted account media: %s', media_key)

    for story in owned_stories:
        media_key = story['media_path'] or ''
        if media_key:
            scope = 'private' if is_storage_key(media_key, 'private') or (PRIVATE_UPLOAD_FOLDER / Path(media_key).name).is_file() else 'public'
            try:
                delete_stored_media(scope, media_key, UPLOAD_FOLDER)
            except (OSError, MediaStorageError):
                app.logger.warning('Could not remove deleted story media: %s', media_key)
    session.clear()
    if preserve_exchange_history:
        flash(
            'Your account is closed and personal content has been removed. '
            'Historical exchanges and credit records remain with your identity anonymized.',
            'success',
        )
    else:
        flash('Your Zrydy account and associated data were deleted.', 'success')
    return redirect(url_for('index'))


@app.route('/post/<int:post_id>/pin', methods=['POST'])
@login_required
def toggle_pin_post(post_id):
    db = get_db()
    post = db.execute(
        'SELECT id, user_id, privacy, draft FROM posts WHERE id = ?',
        (post_id,),
    ).fetchone()
    if post is None or post['user_id'] != session['user_id'] or post['draft']:
        abort(404)
    if (post['privacy'] or 'public') != 'public':
        message = 'Only public posts can be pinned to your profile.'
        if request.headers.get('X-Requested-With') == 'fetch':
            return jsonify({'error': message}), 400
        flash(message, 'error')
        return redirect(request.referrer or url_for('me'))

    existing = db.execute(
        'SELECT post_id FROM pinned_posts WHERE user_id = ?',
        (session['user_id'],),
    ).fetchone()
    if existing and existing['post_id'] == post_id:
        db.execute('DELETE FROM pinned_posts WHERE user_id = ?', (session['user_id'],))
        pinned = False
    else:
        db.execute(
            '''INSERT INTO pinned_posts (user_id, post_id)
               VALUES (?, ?)
               ON CONFLICT (user_id) DO UPDATE
               SET post_id = excluded.post_id, created_at = CURRENT_TIMESTAMP''',
            (session['user_id'], post_id),
        )
        pinned = True
    db.commit()
    if request.headers.get('X-Requested-With') == 'fetch':
        return jsonify({'pinned': pinned, 'post_id': post_id})
    flash('Post pinned to your profile.' if pinned else 'Post unpinned.', 'success')
    return redirect(request.referrer or url_for('me'))


@app.route('/post/<int:post_id>/save', methods=['POST'])
@login_required
def toggle_saved_post(post_id):
    if get_viewable_post(post_id) is None:
        abort(404)
    db = get_db()
    existing = db.execute(
        'SELECT 1 FROM saved_posts WHERE user_id = ? AND post_id = ?',
        (session['user_id'], post_id),
    ).fetchone()
    if existing:
        db.execute('DELETE FROM saved_posts WHERE user_id = ? AND post_id = ?', (session['user_id'], post_id))
        flash('Post removed from saved posts.', 'success')
    else:
        db.execute('INSERT INTO saved_posts (user_id, post_id) VALUES (?, ?)', (session['user_id'], post_id))
        flash('Post saved.', 'success')
    db.commit()
    saved = existing is None
    if request.headers.get('X-Requested-With') == 'fetch':
        return jsonify({'saved': saved})
    return redirect(request.referrer or url_for('dashboard'))


@app.route('/post/<int:post_id>/repost', methods=['POST'])
@login_required
def toggle_repost(post_id):
    post = get_viewable_post(post_id)
    if post is None:
        abort(404)
    db = get_db()
    existing = db.execute(
        'SELECT 1 FROM reposts WHERE user_id = ? AND post_id = ?',
        (session['user_id'], post_id),
    ).fetchone()
    if existing:
        db.execute('DELETE FROM reposts WHERE user_id = ? AND post_id = ?', (session['user_id'], post_id))
        flash('Repost removed.', 'success')
    else:
        db.execute('INSERT INTO reposts (user_id, post_id) VALUES (?, ?)', (session['user_id'], post_id))
        notify(post['user_id'], session['user_id'], 'repost', f"{session.get('username', 'Someone')} reposted your post.", url_for('dashboard'))
        flash('Post reposted.', 'success')
    db.commit()
    repost_count = fetch_scalar('SELECT COUNT(*) FROM reposts WHERE post_id = ?', (post_id,)) or 0
    if request.headers.get('X-Requested-With') == 'fetch':
        return jsonify({'reposted': existing is None, 'repostCount': repost_count})
    return redirect(request.referrer or url_for('dashboard'))


@app.route('/create-post', methods=['GET', 'POST'])
@login_required
def create_post():
    if request.method == 'GET':
        draft_id = request.args.get('draft', '').strip()
        draft = None
        if draft_id:
            if not draft_id.isdigit():
                abort(404)
            draft = get_db().execute(
                'SELECT * FROM posts WHERE id = ? AND user_id = ? AND COALESCE(draft, 0) = 1',
                (int(draft_id), session['user_id']),
            ).fetchone()
            if not draft:
                abort(404)
        current_user = get_user_by_id(session['user_id'])
        privacy_default = (current_user['privacy_default'] if current_user else 'public') or 'public'
        return render_template('create_post.html', draft=draft, privacy_default=privacy_default)

    db = get_db()
    draft_id = request.form.get('draft_id', '').strip()
    existing_draft = None
    if draft_id:
        if not draft_id.isdigit():
            abort(400)
        existing_draft = db.execute(
            'SELECT * FROM posts WHERE id = ? AND user_id = ? AND COALESCE(draft, 0) = 1',
            (int(draft_id), session['user_id']),
        ).fetchone()
        if not existing_draft:
            abort(404)
    post_action = 'draft' if request.form.get('post_action') == 'draft' else 'publish'
    media = request.files.get('media') or request.files.get('camera_media')
    soundtrack = request.files.get('soundtrack')
    caption = request.form.get('caption', '').strip()[:5000]
    current_user = get_user_by_id(session['user_id'])
    privacy_default = (current_user['privacy_default'] if current_user else 'public') or 'public'
    privacy = request.form.get('privacy', privacy_default).strip()
    if privacy not in {'public', 'circle', 'private'}:
        privacy = privacy_default if privacy_default in {'public', 'circle', 'private'} else 'public'
    media_scope = 'private' if post_action == 'draft' or privacy != 'public' or privacy_default != 'public' else 'public'
    is_living_drop = 1 if request.form.get('living_drop') == 'on' else 0

    existing_media_path = (existing_draft['media_path'] or '') if existing_draft else ''
    existing_music_path = (existing_draft['music_path'] or '') if existing_draft and 'music_path' in existing_draft.keys() else ''
    if not caption and not (media and media.filename) and not existing_media_path:
        flash('Add a caption or photo/video before saving or publishing.', 'error')
        return redirect(url_for('create_post'))

    media_path = existing_media_path
    media_type = (existing_draft['media_type'] or 'text') if existing_draft else 'text'
    music_path = existing_music_path
    saved_paths = []
    saved_remote_keys = []

    try:
        if existing_draft and media_scope == 'private' and existing_media_path and not (
            is_storage_key(existing_media_path, 'private')
            or (PRIVATE_UPLOAD_FOLDER / Path(existing_media_path).name).is_file()
        ) and not (media and media.filename):
            raise ValueError('Re-upload the photo or video after changing this draft to Circle or Only me, so its media is stored privately.')

        if existing_draft and media_scope == 'private' and existing_music_path and not (
            is_storage_key(existing_music_path, 'private')
            or (PRIVATE_UPLOAD_FOLDER / Path(existing_music_path).name).is_file()
        ) and not (soundtrack and soundtrack.filename):
            raise ValueError('Re-upload the soundtrack after changing this draft to Circle or Only me, so its audio is stored privately.')

        if media and media.filename:
            safe_name = secure_filename(media.filename)
            extension = Path(safe_name).suffix.lower()
            allowed_media = {
                '.jpg': 'image', '.jpeg': 'image', '.png': 'image', '.gif': 'image', '.webp': 'image',
                '.mp4': 'video', '.m4v': 'video', '.mov': 'video', '.avi': 'video', '.webm': 'video',
            }
            media_type = allowed_media.get(extension, '')
            if not safe_name or not media_type:
                raise ValueError('Choose a supported photo or video file.')
            media.stream.seek(0, os.SEEK_END)
            media_size = media.stream.tell()
            media.stream.seek(0)
            if media_size > 200 * 1024 * 1024:
                raise ValueError('Posts can contain media up to 200 MB.')
            media_path = f"{secrets.token_hex(12)}_{safe_name}"
            media_path = save_media_upload(media, media_scope, UPLOAD_FOLDER)
            if media_storage.enabled:
                saved_remote_keys.append((media_scope, media_path))
            else:
                saved_paths.append((PRIVATE_UPLOAD_FOLDER if media_scope == 'private' else UPLOAD_FOLDER) / media_path)

        if soundtrack and soundtrack.filename:
            sound_type, safe_sound_path = inspect_message_media(soundtrack)
            if sound_type != 'audio':
                raise ValueError('Choose an audio file for the soundtrack.')
            music_path = f"{secrets.token_hex(8)}_{safe_sound_path}"
            music_path = save_media_upload(soundtrack, media_scope, UPLOAD_FOLDER)
            if media_storage.enabled:
                saved_remote_keys.append((media_scope, music_path))
            else:
                saved_paths.append((PRIVATE_UPLOAD_FOLDER if media_scope == 'private' else UPLOAD_FOLDER) / music_path)

        if app.config['DATABASE_URL']:
            has_music_column = bool(fetch_scalar(
                "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'posts' AND column_name = 'music_path'"
            ))
        else:
            columns = {row['name'] for row in db.execute('PRAGMA table_info(posts)').fetchall()}
            has_music_column = 'music_path' in columns

        draft_flag = 1 if post_action == 'draft' else 0
        if has_music_column:
            if existing_draft:
                db.execute(
                    '''UPDATE posts SET caption = ?, media_path = ?, media_type = ?, is_living_drop = ?,
                       privacy = ?, music_path = ?, draft = ? WHERE id = ? AND user_id = ?''',
                    (caption, media_path, media_type, is_living_drop, privacy, music_path,
                     draft_flag, existing_draft['id'], session['user_id']),
                )
            else:
                db.execute(
                    '''INSERT INTO posts
                       (user_id, caption, media_path, media_type, is_living_drop, privacy, music_path, draft)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
                    (session['user_id'], caption, media_path, media_type, is_living_drop, privacy, music_path, draft_flag),
                )
        else:
            if music_path:
                raise RuntimeError('The soundtrack database field is not ready yet. Please try again after the app finishes updating.')
            if existing_draft:
                db.execute(
                    '''UPDATE posts SET caption = ?, media_path = ?, media_type = ?, is_living_drop = ?,
                       privacy = ?, draft = ? WHERE id = ? AND user_id = ?''',
                    (caption, media_path, media_type, is_living_drop, privacy,
                     draft_flag, existing_draft['id'], session['user_id']),
                )
            else:
                db.execute(
                    '''INSERT INTO posts
                       (user_id, caption, media_path, media_type, is_living_drop, privacy, draft)
                       VALUES (?, ?, ?, ?, ?, ?, ?)''',
                    (session['user_id'], caption, media_path, media_type, is_living_drop, privacy, draft_flag),
                )
        db.commit()
    except ValueError as error:
        if hasattr(db, 'rollback'):
            db.rollback()
        for saved_path in saved_paths:
            try:
                saved_path.unlink(missing_ok=True)
            except OSError:
                app.logger.warning('Could not remove failed post upload: %s', saved_path)
        for scope, key in saved_remote_keys:
            try:
                delete_stored_media(scope, key, UPLOAD_FOLDER)
            except MediaStorageError:
                app.logger.warning('Could not remove failed remote post upload: %s', key)
        flash(str(error), 'error')
        return redirect(url_for('create_post'))
    except Exception:
        if hasattr(db, 'rollback'):
            db.rollback()
        app.logger.exception('Post creation failed for user_id=%s', session.get('user_id'))
        for saved_path in saved_paths:
            try:
                saved_path.unlink(missing_ok=True)
            except OSError:
                app.logger.warning('Could not remove failed post upload: %s', saved_path)
        flash('Zrydy could not publish that post. Your draft was not published; please try again or choose a smaller media file.', 'error')
        return redirect(url_for('create_post'))

    if post_action == 'draft':
        flash('Draft saved privately.', 'success')
        return redirect(url_for('me', section='drafts'))
    flash('Post published successfully.', 'success')
    return redirect(url_for('dashboard'))

@app.route('/submit-data', methods=['POST'])
def submit_data():
    return 'This legacy data-submission endpoint is disabled. Use the account signup form.', 410


@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    user = get_user_by_id(session['user_id'])
    if request.method == 'POST':
        full_name = request.form.get('full_name', '').strip()
        username = request.form.get('username', '').strip().lower()
        email = request.form.get('email', '').strip().lower()
        bio = request.form.get('bio', '').strip()
        phone = request.form.get('phone', '').strip()
        interests = request.form.get('interests', '').strip()
        links = request.form.get('links', '').strip()
        presence_state = request.form.get('presence_state', 'Sparked').strip()
        privacy_default = request.form.get('privacy_default', 'public').strip()
        quiet_mode = 1 if request.form.get('quiet_mode') == 'on' else 0
        notification_preferences = request.form.get('notification_preferences', 'all').strip()
        profile_picture = request.files.get('profile_picture')
        banner_picture = request.files.get('banner_picture')
        db = get_db()

        if not full_name:
            flash('Your full name is required.', 'error')
            return render_template('profile.html', user=user, posts=[])

        if not username:
            flash('A username is required.', 'error')
            return render_template('profile.html', user=user, posts=[])

        if not email:
            flash('An email address is required.', 'error')
            return render_template('profile.html', user=user, posts=[])

        if username != user['username']:
            existing = db.execute('SELECT id FROM users WHERE username = ? AND id != ?', (username, user['id'])).fetchone()
            if existing:
                flash('That username is already taken.', 'error')
                return render_template('profile.html', user=user, posts=[])

        if email != user['email']:
            existing = db.execute('SELECT id FROM users WHERE email = ? AND id != ?', (email, user['id'])).fetchone()
            if existing:
                flash('That email is already in use.', 'error')
                return render_template('profile.html', user=user, posts=[])

        profile_image = user['profile_picture']
        banner_image = user['banner_picture']
        try:
            if profile_picture and profile_picture.filename:
                profile_image = save_media_upload(profile_picture, 'public', UPLOAD_FOLDER)
            if banner_picture and banner_picture.filename:
                banner_image = save_media_upload(banner_picture, 'public', UPLOAD_FOLDER)
        except (MediaStorageError, OSError, ValueError):
            app.logger.exception('Profile media upload failed')
            flash('Zrydy could not save your profile images. Please try again.', 'error')
            return render_template('profile.html', user=user, posts=[])

        allowed_presence = {'Sparked', 'In the Zone', 'Open to Link', 'Quiet / Recharging'}
        if presence_state not in allowed_presence:
            presence_state = 'Sparked'
        if privacy_default not in {'public', 'circle', 'private'}:
            privacy_default = 'public'
        if notification_preferences not in {'all', 'essential', 'none'}:
            notification_preferences = 'all'

        db.execute(
            '''UPDATE users SET full_name = ?, username = ?, email = ?, bio = ?, profile_picture = ?,
               phone = ?, banner_picture = ?, interests = ?, links = ?, presence_state = ?,
               privacy_default = ?, quiet_mode = ?, notification_preferences = ?, last_seen = CURRENT_TIMESTAMP,
               online = 1 WHERE id = ?''',
            (full_name, username, email, bio or user['bio'], profile_image, phone, banner_image,
             interests, links, presence_state, privacy_default, quiet_mode, notification_preferences, user['id']),
        )
        db.commit()
        session['username'] = username
        flash('Profile updated!', 'success')
        user = get_user_by_id(session['user_id'])

    user_posts = get_db().execute(
        'SELECT * FROM posts WHERE user_id = ? ORDER BY created_at DESC',
        (session['user_id'],),
    ).fetchall()
    return render_template('profile.html', user=user, posts=user_posts)


@app.route('/admin')
@login_required
def admin():
    user = get_user_by_id(session['user_id'])
    if user is None or not user['is_admin']:
        session['is_admin'] = False
        flash('Access denied. Admin only.', 'error')
        return redirect(url_for('dashboard'))

    db = get_db()
    metrics = {
        'users': fetch_scalar('SELECT COUNT(*) FROM users') or 0,
        'posts': fetch_scalar('SELECT COUNT(*) FROM posts') or 0,
        'open_reports': fetch_scalar("SELECT COUNT(*) FROM reports WHERE status = 'open'") or 0,
        'live_pulses': fetch_scalar("SELECT COUNT(*) FROM pulses WHERE status = 'live'") or 0,
    }
    users = db.execute(
        '''SELECT u.id, u.full_name, u.username, u.email, u.is_admin, u.is_suspended,
                  (SELECT COUNT(*) FROM posts p WHERE p.user_id = u.id) AS post_count
           FROM users u ORDER BY u.id DESC LIMIT 200'''
    ).fetchall()
    reports = db.execute(
        '''SELECT r.*, reporter.username AS reporter_username,
                  CASE WHEN r.target_type = 'post' THEN p.caption WHEN r.target_type = 'message' THEN msg.body ELSE NULL END AS post_caption,
                  CASE WHEN r.target_type = 'message' THEN message_sender.username ELSE target_user.username END AS target_username
           FROM reports r
           LEFT JOIN users reporter ON reporter.id = r.reporter_id
           LEFT JOIN posts p ON r.target_type = 'post' AND p.id = r.target_id
           LEFT JOIN messages msg ON r.target_type = 'message' AND msg.id = r.target_id
           LEFT JOIN users message_sender ON r.target_type = 'message' AND message_sender.id = msg.sender_id
           LEFT JOIN users target_user ON r.target_type IN ('user', 'chat') AND target_user.id = r.target_id
           ORDER BY CASE WHEN r.status = 'open' THEN 0 ELSE 1 END, r.created_at DESC
           LIMIT 100'''
    ).fetchall()
    safety_queue = db.execute(
        '''SELECT q.*,
                  CASE
                      WHEN q.source_type = 'post' THEN p.caption
                      WHEN q.source_type = 'comment' THEN c.body
                      WHEN q.source_type = 'message' THEN m.body
                      ELSE NULL
                  END AS content_preview,
                  CASE
                      WHEN q.source_type = 'user' THEN direct_target.username
                      WHEN q.source_type = 'post' THEN post_author.username
                      WHEN q.source_type = 'comment' THEN comment_author.username
                      WHEN q.source_type = 'message' THEN message_sender.username
                      ELSE NULL
                  END AS target_username
           FROM moderation_queue q
           LEFT JOIN posts p ON q.source_type = 'post' AND p.id = q.source_id
           LEFT JOIN users post_author ON post_author.id = p.user_id
           LEFT JOIN comments c ON q.source_type = 'comment' AND c.id = q.source_id
           LEFT JOIN users comment_author ON comment_author.id = c.user_id
           LEFT JOIN messages m ON q.source_type = 'message' AND m.id = q.source_id
           LEFT JOIN users message_sender ON message_sender.id = m.sender_id
           LEFT JOIN users direct_target ON q.source_type = 'user' AND direct_target.id = q.source_id
           ORDER BY CASE WHEN q.status = 'open' THEN 0 ELSE 1 END,
                    q.created_at DESC, q.id DESC
           LIMIT 100'''
    ).fetchall()
    audit_logs = db.execute(
        '''SELECT a.*, admin_user.username AS admin_username, target_user.username AS target_username
           FROM admin_audit_logs a
           LEFT JOIN users admin_user ON admin_user.id = a.admin_id
           LEFT JOIN users target_user ON target_user.id = a.target_user_id
           ORDER BY a.created_at DESC, a.id DESC LIMIT 50'''
    ).fetchall()
    moderation_logs = db.execute(
        '''SELECT * FROM moderation_audit_log
           ORDER BY created_at DESC, id DESC LIMIT 50'''
    ).fetchall()
    return render_template(
        'admin.html', users=users, reports=reports, metrics=metrics,
        safety_queue=safety_queue, audit_logs=audit_logs,
        moderation_logs=moderation_logs,
    )


@app.route('/admin/impersonate/<int:target_user_id>', methods=['POST'])
@login_required
def admin_impersonate(target_user_id):
    admin_user = get_user_by_id(session['user_id'])
    if not admin_user or not admin_user['is_admin'] or session.get('admin_impersonator_id'):
        abort(403)
    target = get_user_by_id(target_user_id)
    if not target or target['is_admin'] or target['is_suspended']:
        flash('That account cannot be opened.', 'error')
        return redirect(url_for('admin'))
    db = get_db()
    db.execute('INSERT INTO admin_audit_logs (admin_id, target_user_id, action, details) VALUES (?, ?, ?, ?)',
               (admin_user['id'], target_user_id, 'impersonation_started', 'Admin opened user session'))
    db.commit()
    session['admin_impersonator_id'] = admin_user['id']
    session['admin_impersonator_username'] = admin_user['username']
    session['user_id'] = target['id']
    session['username'] = target['username']
    session['is_admin'] = False
    return redirect(url_for('dashboard'))


@app.route('/admin/stop-impersonating', methods=['POST'])
@login_required
def admin_stop_impersonating():
    admin_id = session.get('admin_impersonator_id')
    if not admin_id:
        abort(403)
    db = get_db()
    db.execute('INSERT INTO admin_audit_logs (admin_id, target_user_id, action, details) VALUES (?, ?, ?, ?)',
               (admin_id, session.get('user_id'), 'impersonation_ended', 'Admin returned to administrator session'))
    db.commit()
    admin_user = get_user_by_id(admin_id)
    if not admin_user or not admin_user['is_admin']:
        session.clear()
        return redirect(url_for('login'))
    session.pop('admin_impersonator_id', None)
    session.pop('admin_impersonator_username', None)
    session['user_id'] = admin_user['id']
    session['username'] = admin_user['username']
    session['is_admin'] = True
    return redirect(url_for('admin'))


@app.route('/admin/action', methods=['POST'])
@login_required
def admin_action():
    user = get_user_by_id(session['user_id'])
    if user is None or not user['is_admin']:
        session['is_admin'] = False
        flash('Access denied. Admin only.', 'error')
        return redirect(url_for('dashboard'))

    db = get_db()
    action = request.form.get('action', '')
    try:
        target_id = int(request.form.get('target_id', '0'))
    except (TypeError, ValueError):
        target_id = 0
    if target_id < 1:
        flash('Invalid moderation target.', 'error')
        return redirect(url_for('admin'))

    queue_media_to_delete = []
    if action in {'dismiss_flag', 'warn_user', 'suspend_flagged_user', 'ban_user', 'remove_content'}:
        flag = db.execute(
            'SELECT * FROM moderation_queue WHERE id = ?',
            (target_id,),
        ).fetchone()
        if flag is None or flag['status'] != 'open':
            flash('That moderation item is no longer open.', 'error')
            return redirect(url_for('admin'))

        source_type = str(flag['source_type'] or '').lower()
        source_id = int(flag['source_id'])
        reason = request.form.get('reason', '').strip()[:1000] or str(flag['details'] or flag['reason'] or 'Reviewed by moderator')
        target_user_id = None
        content_exists = True

        if source_type == 'user':
            target_user_id = source_id
            content_exists = get_user_by_id(source_id) is not None
        elif source_type == 'post':
            target = db.execute('SELECT user_id FROM posts WHERE id = ?', (source_id,)).fetchone()
            target_user_id = target['user_id'] if target else None
            content_exists = target is not None
        elif source_type == 'comment':
            target = db.execute('SELECT user_id FROM comments WHERE id = ?', (source_id,)).fetchone()
            target_user_id = target['user_id'] if target else None
            content_exists = target is not None
        elif source_type in {'message', 'chat'}:
            target = db.execute(
                'SELECT sender_id, recipient_id FROM messages WHERE id = ?',
                (source_id,),
            ).fetchone() if source_type == 'message' else None
            target_user_id = target['sender_id'] if target else source_id
            content_exists = target is not None if source_type == 'message' else get_user_by_id(source_id) is not None
        else:
            content_exists = False

        if action != 'dismiss_flag' and not content_exists:
            flash('The reported content no longer exists. Dismiss this item instead.', 'error')
            return redirect(url_for('admin'))

        audit_action = {
            'dismiss_flag': 'dismiss',
            'warn_user': 'warn',
            'suspend_flagged_user': 'suspend',
            'ban_user': 'ban',
            'remove_content': 'remove_content',
        }[action]

        if action == 'warn_user':
            if target_user_id is None:
                flash('This moderation item has no reportable member.', 'error')
                return redirect(url_for('admin'))
            notify(
                target_user_id,
                session['user_id'],
                'moderation_warning',
                'A moderator has issued a warning about activity on your account. Review the community rules.',
                url_for('help'),
            )
        elif action in {'suspend_flagged_user', 'ban_user'}:
            if target_user_id is None or target_user_id == session['user_id']:
                flash('This account cannot be changed by this moderation action.', 'error')
                return redirect(url_for('admin'))
            target = get_user_by_id(target_user_id)
            if target is None or target['is_admin']:
                flash('Administrator accounts cannot be changed by the safety queue.', 'error')
                return redirect(url_for('admin'))
            db.execute(
                '''UPDATE users SET is_suspended = 1, suspension_reason = ?,
                   is_banned = ? WHERE id = ?''',
                (reason[:500], 1 if action == 'ban_user' else 0, target_user_id),
            )
            db.execute(
                '''INSERT INTO admin_audit_logs
                   (admin_id, target_user_id, action, details)
                   VALUES (?, ?, ?, ?)''',
                (session['user_id'], target_user_id, audit_action, reason),
            )
        elif action == 'remove_content':
            if source_type == 'post':
                post = db.execute(
                    'SELECT media_path, music_path FROM posts WHERE id = ?',
                    (source_id,),
                ).fetchone()
                if post:
                    queue_media_to_delete.extend(
                        value for value in (post['media_path'], post['music_path']) if value
                    )
                db.execute('DELETE FROM pinned_posts WHERE post_id = ?', (source_id,))
                for table in ('likes', 'post_reactions', 'comments', 'saved_posts', 'reposts'):
                    db.execute(f'DELETE FROM {table} WHERE post_id = ?', (source_id,))
                db.execute('DELETE FROM posts WHERE id = ?', (source_id,))
            elif source_type == 'comment':
                db.execute('DELETE FROM comments WHERE id = ?', (source_id,))
            elif source_type == 'message':
                message = db.execute(
                    'SELECT media_path FROM messages WHERE id = ?', (source_id,)
                ).fetchone()
                if message and message['media_path']:
                    queue_media_to_delete.append(message['media_path'])
                db.execute(
                    '''UPDATE messages SET is_deleted = 1, body = '', media_path = '',
                       edited_at = CURRENT_TIMESTAMP WHERE id = ?''',
                    (source_id,),
                )
            elif source_type == 'user':
                if target_user_id is None or target_user_id == session['user_id']:
                    flash('This account cannot be removed by the safety queue.', 'error')
                    return redirect(url_for('admin'))
                target = get_user_by_id(target_user_id)
                if target is None or target['is_admin']:
                    flash('Administrator accounts cannot be removed by the safety queue.', 'error')
                    return redirect(url_for('admin'))
                db.execute(
                    '''UPDATE users SET is_suspended = 1, is_banned = 1,
                       suspension_reason = ? WHERE id = ?''',
                    (reason[:500], target_user_id),
                )
            else:
                flash('This type of content cannot be removed from the safety queue.', 'error')
                return redirect(url_for('admin'))

        new_status = 'dismissed' if action == 'dismiss_flag' else 'resolved'
        db.execute(
            '''UPDATE moderation_queue SET status = ?, reviewed_at = CURRENT_TIMESTAMP
               WHERE id = ?''',
            (new_status, target_id),
        )
        db.execute(
            '''INSERT INTO moderation_audit_log
               (moderator_id, moderator_username, report_id, target_type, target_id, action, reason)
               VALUES (?, ?, NULL, ?, ?, ?, ?)''',
            (
                session['user_id'],
                str(session.get('username', 'moderator'))[:80],
                source_type,
                source_id,
                audit_action,
                reason,
            ),
        )
        if action == 'dismiss_flag':
            flash('Moderation flag dismissed and audited.', 'success')
        elif action == 'warn_user':
            flash('Warning sent and moderation decision audited.', 'success')
        elif action == 'suspend_flagged_user':
            flash('Account suspended and moderation decision audited.', 'success')
        elif action == 'ban_user':
            flash('Account banned and moderation decision audited.', 'success')
        else:
            flash('Reported content removed and moderation decision audited.', 'success')

    elif action in ('resolve_report', 'reopen_report'):
        status = 'resolved' if action == 'resolve_report' else 'open'
        updated = db.execute('UPDATE reports SET status = ? WHERE id = ?', (status, target_id))
        if updated.rowcount != 1:
            flash('Report not found.', 'error')
            return redirect(url_for('admin'))
        db.execute(
            '''INSERT INTO admin_audit_logs
               (admin_id, target_user_id, action, details)
               VALUES (?, NULL, ?, ?)''',
            (session['user_id'], action, f'Report {target_id} set to {status}.'),
        )
        flash('Report updated and audit logged.', 'success')
    elif action in ('suspend_user', 'restore_user'):
        if target_id == session['user_id']:
            flash('You cannot suspend your own administrator account.', 'error')
            return redirect(url_for('admin'))
        target = get_user_by_id(target_id)
        if not target or target['is_admin']:
            flash('Administrator accounts cannot be changed here.', 'error')
            return redirect(url_for('admin'))
        suspended = 1 if action == 'suspend_user' else 0
        reason = request.form.get('reason', '').strip()[:500]
        db.execute('UPDATE users SET is_suspended = ?, suspension_reason = ? WHERE id = ?', (suspended, reason if suspended else '', target_id))
        db.execute('INSERT INTO admin_audit_logs (admin_id, target_user_id, action, details) VALUES (?, ?, ?, ?)',
                   (session['user_id'], target_id, action, reason))
        flash('Account suspended.' if suspended else 'Account reactivated.', 'success')
    elif action == 'delete_user':
        target = get_user_by_id(target_id)
        if not target or target['is_admin']:
            flash('Administrator accounts cannot be deleted here.', 'error')
            return redirect(url_for('admin'))
        # Do not use the legacy hard-delete routine: it bypasses the safe account
        # closure path and can break group ownership and immutable exchange records.
        flash(
            'Admin hard deletion is disabled. Suspend the account here; account owners '
            'can use Account Settings to close it safely and preserve transaction history.',
            'error',
        )
    elif action == 'delete_message':
        message = db.execute('SELECT sender_id, media_path FROM messages WHERE id = ?', (target_id,)).fetchone()
        if message is None:
            flash('Message not found.', 'error')
            return redirect(url_for('admin'))
        if message['media_path']:
            queue_media_to_delete.append(message['media_path'])
        db.execute("UPDATE messages SET is_deleted = 1, body = '', media_path = '' WHERE id = ?", (target_id,))
        db.execute(
            'INSERT INTO admin_audit_logs (admin_id, target_user_id, action, details) VALUES (?, ?, ?, ?)',
            (session['user_id'], message['sender_id'], 'delete_message', 'Message removed by safety moderation.'),
        )
        flash('Reported message removed.', 'success')
    elif action == 'delete_post':
        post = db.execute('SELECT user_id, media_path, music_path FROM posts WHERE id = ?', (target_id,)).fetchone()
        if post is None:
            flash('Post not found.', 'error')
            return redirect(url_for('admin'))
        queue_media_to_delete.extend(value for value in (post['media_path'], post['music_path']) if value)
        db.execute('DELETE FROM pinned_posts WHERE post_id = ?', (target_id,))
        for table in ('likes', 'post_reactions', 'comments', 'saved_posts', 'reposts'):
            db.execute(f'DELETE FROM {table} WHERE post_id = ?', (target_id,))
        db.execute('DELETE FROM posts WHERE id = ?', (target_id,))
        db.execute(
            'INSERT INTO admin_audit_logs (admin_id, target_user_id, action, details) VALUES (?, ?, ?, ?)',
            (session['user_id'], post['user_id'], 'delete_post', 'Post removed by safety moderation.'),
        )
        flash('Post removed.', 'success')
    else:
        flash('That admin action is not available yet.', 'error')
    db.commit()
    for media_key in queue_media_to_delete:
        scope = (
            'private'
            if is_storage_key(media_key, 'private')
            or (PRIVATE_UPLOAD_FOLDER / Path(media_key).name).is_file()
            else 'public'
        )
        try:
            delete_stored_media(scope, media_key, UPLOAD_FOLDER)
        except (OSError, MediaStorageError):
            app.logger.warning('Could not remove moderated media: %s', media_key)
    return redirect(url_for('admin'))


def info_page(title, heading, content):
    return render_template_string('''
    <!doctype html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>{{ title }}</title>
        <link rel="stylesheet" href="{{ url_for('static', filename='style.css') }}">
        <link rel="stylesheet" href="{{ url_for('static', filename='zrydy-futuristic.css', v='20261206-global-neon-v2') }}">
    </head>
    <body class="zrydy-unified auth-page dark-mode">
        <div class="auth-container">
            <h1>{{ heading }}</h1>
            <p>{{ content|safe }}</p>
            <p><a href="{{ url_for('index') }}">Back home</a></p>
        </div>
    </body>
    </html>
    ''', title=title, heading=heading, content=content)


@app.route('/about')
def about():
    return info_page('About', 'About Zrydy', 'Zrydy is a simple social media app built for connecting people, sharing posts, and chatting in real time.')


@app.route('/contact')
def contact():
    return info_page('Contact', 'Contact Us', 'Phone: <a href="tel:08113373935">08113373935</a><br>Email: <a href="mailto:mahmudhafeez001@gmail.com">mahmudhafeez001@gmail.com</a>')


@app.route('/help')
def help_page():
    return info_page('Help', 'Help Center', 'Need support? Use the contact page or reach out to the admin team through the app.')

# Keep the stable "help" endpoint used by the shared navigation shell.
app.add_url_rule('/help', endpoint='help', view_func=help_page)



@app.route('/search')
def global_search():
    """Search public Zrydy content across people, posts, Market, Careers and Property."""
    query = request.args.get('q', '').strip()[:80]
    empty = dict(query=query, people=[], posts=[], businesses=[], listings=[], jobs=[], properties=[])
    if not query:
        return render_template('search.html', **empty)

    db = get_db()
    term = '%' + query.casefold() + '%'
    viewer_id = session.get('user_id', 0)

    people_rows = db.execute(
        '''SELECT u.id, u.full_name, u.username, u.bio, u.profile_picture,
                  (SELECT COUNT(*) FROM follows f WHERE f.followed_id = u.id) AS follower_count
           FROM users u
           WHERE u.id != ? AND COALESCE(u.is_suspended, 0) = 0
             AND (COALESCE(u.privacy_default, 'public') = 'public'
                  OR EXISTS (SELECT 1 FROM follows pf WHERE pf.follower_id = ? AND pf.followed_id = u.id))
             AND (LOWER(u.full_name) LIKE ? OR LOWER(u.username) LIKE ? OR LOWER(COALESCE(u.bio, '')) LIKE ?)
             AND NOT EXISTS (
                 SELECT 1 FROM blocks b
                 WHERE (b.blocker_id = ? AND b.blocked_id = u.id)
                    OR (b.blocker_id = u.id AND b.blocked_id = ?)
             )
           ORDER BY follower_count DESC, LOWER(u.username) ASC LIMIT 20''',
        (viewer_id, viewer_id, term, term, term, viewer_id, viewer_id),
    ).fetchall()

    post_rows = db.execute(
        '''SELECT p.id, p.caption, p.created_at, u.id AS user_id,
                  u.full_name, u.username, u.profile_picture
           FROM posts p JOIN users u ON u.id = p.user_id
           WHERE COALESCE(p.draft, 0) = 0
             AND COALESCE(u.is_suspended, 0) = 0
             AND (
                 (COALESCE(p.privacy, 'public') = 'public'
                  AND COALESCE(u.privacy_default, 'public') = 'public')
                 OR p.user_id = ?
                 OR (EXISTS (SELECT 1 FROM follows pf WHERE pf.follower_id = ? AND pf.followed_id = p.user_id)
                     AND COALESCE(p.privacy, 'public') IN ('public', 'circle', 'followers'))
             )
             AND (LOWER(COALESCE(p.caption, '')) LIKE ?
                  OR LOWER(u.username) LIKE ? OR LOWER(u.full_name) LIKE ?)
             AND NOT EXISTS (
                 SELECT 1 FROM blocks b
                 WHERE (b.blocker_id = ? AND b.blocked_id = p.user_id)
                    OR (b.blocker_id = p.user_id AND b.blocked_id = ?)
             )
           ORDER BY p.created_at DESC, p.id DESC LIMIT 30''',
        (viewer_id, viewer_id, term, term, term, viewer_id, viewer_id),
    ).fetchall()

    # Each business vertical is isolated so a preview with a not-yet-applied
    # optional migration still returns the other available result categories.
    try:
        listing_rows = db.execute(
            '''SELECT l.id, l.title, l.listing_type, l.category, l.description,
                      l.city, l.country_code, o.name AS business_name, o.slug AS business_slug
               FROM business_listings l
               JOIN business_organisations o ON o.id = l.organisation_id
               WHERE l.status = 'published' AND o.visibility = 'public'
                 AND (LOWER(l.title) LIKE ? OR LOWER(l.description) LIKE ?
                      OR LOWER(l.category) LIKE ? OR LOWER(o.name) LIKE ?)
               ORDER BY l.published_at DESC, l.id DESC LIMIT 20''',
            (term, term, term, term),
        ).fetchall()
    except Exception:
        app.logger.exception('Global search could not query Market listings')
        listing_rows = []

    try:
        job_rows = db.execute(
            '''SELECT j.id, j.title, j.job_type, j.workplace, j.location,
                      j.country_code, j.description, j.requirements,
                      o.name AS business_name, o.slug AS business_slug
               FROM career_jobs j
               JOIN business_organisations o ON o.id = j.organisation_id
               WHERE j.status = 'published' AND o.visibility = 'public'
                 AND (LOWER(j.title) LIKE ? OR LOWER(j.description) LIKE ?
                      OR LOWER(j.requirements) LIKE ? OR LOWER(o.name) LIKE ?)
               ORDER BY j.published_at DESC, j.id DESC LIMIT 20''',
            (term, term, term, term),
        ).fetchall()
    except Exception:
        app.logger.exception('Global search could not query Careers jobs')
        job_rows = []

    try:
        business_rows = db.execute(
            '''SELECT o.id, o.name, o.slug, o.business_type, o.description, o.country_code
               FROM business_organisations o
               WHERE o.visibility = 'public'
                 AND (LOWER(o.name) LIKE ? OR LOWER(o.business_type) LIKE ?
                      OR LOWER(o.description) LIKE ?)
               ORDER BY LOWER(o.name) ASC LIMIT 20''',
            (term, term, term),
        ).fetchall()
    except Exception:
        app.logger.exception('Global search could not query public business profiles')
        business_rows = []

    try:
        property_rows = db.execute(
            '''SELECT p.id, p.title, p.transaction_type, p.property_type,
                      p.description, p.city, p.country_code, p.price_amount,
                      p.price_currency, p.price_period, o.name AS business_name
               FROM property_listings p
               JOIN business_organisations o ON o.id = p.organisation_id
               WHERE p.status = 'published'
                 AND p.verification_status <> 'rejected'
                 AND o.visibility = 'public'
                 AND (LOWER(p.title) LIKE ? OR LOWER(p.description) LIKE ?
                      OR LOWER(p.city) LIKE ? OR LOWER(COALESCE(p.neighborhood, '')) LIKE ?
                      OR LOWER(o.name) LIKE ?)
               ORDER BY p.published_at DESC, p.id DESC LIMIT 20''',
            (term, term, term, term, term),
        ).fetchall()
    except Exception:
        app.logger.exception('Global search could not query Property listings')
        property_rows = []

    return render_template(
        'search.html', query=query,
        people=[dict(row) for row in people_rows],
        posts=[dict(row) for row in post_rows],
        listings=[dict(row) for row in listing_rows],
        jobs=[dict(row) for row in job_rows],
        properties=[dict(row) for row in property_rows],
        businesses=[dict(row) for row in business_rows],
    )


@app.route('/business/<slug>')
def public_business_profile(slug):
    """Public-facing business page; private and unlisted organisations stay hidden."""
    db = get_db()
    business = db.execute(
        '''SELECT id, name, slug, business_type, description, website, country_code
           FROM business_organisations
           WHERE slug = ? AND visibility = 'public' LIMIT 1''',
        (slug,),
    ).fetchone()
    if business is None:
        abort(404)
    business = dict(business)
    try:
        listings = [dict(row) for row in db.execute(
            '''SELECT id, title, listing_type, category, description
               FROM business_listings
               WHERE organisation_id = ? AND status = 'published'
               ORDER BY published_at DESC, id DESC LIMIT 30''',
            (business['id'],),
        ).fetchall()]
    except Exception:
        listings = []
    try:
        jobs = [dict(row) for row in db.execute(
            '''SELECT id, title, job_type, location, workplace
               FROM career_jobs
               WHERE organisation_id = ? AND status = 'published'
               ORDER BY published_at DESC, id DESC LIMIT 30''',
            (business['id'],),
        ).fetchall()]
    except Exception:
        jobs = []
    try:
        properties = [dict(row) for row in db.execute(
            '''SELECT id, title, transaction_type, property_type, city,
                      price_amount, price_currency, price_period
               FROM property_listings
               WHERE organisation_id = ? AND status = 'published'
                 AND verification_status <> 'rejected'
               ORDER BY published_at DESC, id DESC LIMIT 30''',
            (business['id'],),
        ).fetchall()]
    except Exception:
        properties = []
    return render_template(
        'public_business.html', business=business,
        listings=listings, jobs=jobs, properties=properties,
    )


@app.route('/mall-ai/resolve', methods=['POST'])
def mall_ai_resolve():
    """Offer friendly in-app guidance and resolve navigation requests locally."""
    payload = request.get_json(silent=True) or {}
    query = str(payload.get('query', '')).strip()[:160]
    if not query:
        return jsonify({'message': 'Tell me what you want to do and I’ll help you find it.', 'url': None}), 400

    normalised = ' '.join(query.casefold().split())
    if normalised in {'hi', 'hello', 'hey', 'good morning', 'good afternoon', 'good evening', 'how are you'} or normalised.startswith(('hi ', 'hello ', 'hey ')):
        return jsonify({
            'message': 'Hey! 😊 I’m glad you’re here. I can show you around Zrydy, help you find a feature, or share tips. What would you like to do today?',
            'tip': 'Try “open my settings”, “create a business profile”, or “how do I find a job?”',
            'url': None,
        })

    if any(term in normalised for term in ('thank you', 'thanks', 'that helped', 'great job')):
        return jsonify({
            'message': 'You’re very welcome! I’m here whenever you need a hand. You can ask me a question or tell me the exact page you want to open.',
            'tip': 'Quick tip: use the search bar to find people, posts, businesses, products, jobs and property.',
            'url': None,
        })

    if any(term in normalised for term in ('what can you do', 'help me', 'how do i use zrydy', 'show me tips', 'give me tips')):
        return jsonify({
            'message': 'Absolutely! I can guide you around Zrydy. You can discover people and posts, create content, chat, manage your profile and privacy, explore Market, set up a business presence, find jobs, or browse property. Tell me what you want to achieve and I’ll point you to the right place.',
            'tip': 'Safety tip: never share your password or verification codes in chat. Use the Report option on content or accounts that break the community rules.',
            'url': url_for('help_page'),
            'label': 'Help Centre',
        })

    destinations = [
        (('home', 'feed', 'timeline'), 'dashboard', {}, 'Home feed', 'Your feed brings posts and updates from the people and topics you follow. Tip: use Explore to discover more.'),
        (('create post', 'make a post', 'upload', 'creator studio', 'create content', 'create a story'), 'create_post', {}, 'Creator Studio', 'You can create a post and add media or a caption. Tip: preview your content before publishing.'),
        (('message', 'inbox', 'chat', 'chats'), 'messages', {}, 'Messages', 'Your conversations and notifications are here. Tip: check message requests and never share verification codes.'),
        (('notification', 'alerts'), 'messages', {}, 'Notifications', 'You can review your recent alerts from the Messages area.'),
        (('friend', 'people', 'connections', 'followers'), 'friends', {}, 'People and Friends', 'Find people, send friend requests and build your circle. Tip: review a profile before connecting.'),
        (('my profile', 'my account', 'profile', 'edit profile'), 'profile', {}, 'My Profile', 'Update your profile details, picture, bio and account information. Tip: avoid putting sensitive personal details in your public bio.'),
        (('setting', 'preferences', 'privacy setting', 'security setting', 'account setting'), 'settings_page', {}, 'Settings', 'Manage your preferences and privacy controls here. Tip: review who can see your posts and profile.'),
        (('password', 'change password', 'reset password', 'account security'), 'profile', {}, 'Password and Account Security', 'Open your profile and scroll to the Change password section. Choose a unique password of at least 8 characters and never reuse it elsewhere.',),
        (('saved post', 'bookmarks', 'saved'), 'me', {'section': 'saved'}, 'Saved posts', 'Your saved posts are kept in your profile. Tip: save useful posts to return to them later.'),
        (('market', 'product', 'service', 'shop', 'mall'), 'market.index', {}, 'Zrydy Market', 'Explore products, services and businesses. Tip: check seller details and report suspicious listings.'),
        (('job', 'career', 'employment', 'vacancy', 'work'), 'careers.index', {}, 'Zrydy Careers', 'Explore opportunities and employer listings. Tip: never pay an unverified person to guarantee a job.'),
        (('property', 'house', 'land', 'apartment', 'rent', 'real estate'), 'property.index', {}, 'Zrydy Property', 'Browse property listings. Tip: verify ownership and inspect documents before making payments.'),
        (('business profile', 'my business', 'businesses', 'business dashboard', 'create a business'), 'businesses.index', {}, 'Business Profiles', 'Open Business Profiles to discover or manage a business presence. Tip: complete your business details and keep contact information current.'),
        (('help centre', 'support', 'faq'), 'help_page', {}, 'Help Centre', 'Find help and guidance about using Zrydy.'),
        (('privacy policy', 'privacy notice'), 'privacy_page', {}, 'Privacy Policy', 'Review how Zrydy handles personal information and privacy.'),
        (('terms', 'terms and conditions', 'community rules', 'rules'), 'terms_page', {}, 'Terms and Community Rules', 'Review the platform rules. If you see a violation, use Report so the admin team can review it.'),
        (('report', 'report abuse', 'someone broke rules', 'violation'), 'terms_page', {}, 'Community Rules', 'Open the rules first, then use the Report option on the relevant post, message or profile. Reports are added to the administrator’s safety queue for review.'),
    ]
    for phrases, endpoint, values, label, tip in destinations:
        if any(phrase in normalised for phrase in phrases):
            return jsonify({
                'message': f'Of course! I can take you to {label}. {tip}',
                'tip': tip,
                'label': label,
                'url': url_for(endpoint, **values),
            })

    search_query = normalised
    for prefix in ('search for ', 'find ', 'look for ', 'show me ', 'where can i find ', 'take me to ', 'open '):
        if search_query.startswith(prefix):
            search_query = search_query[len(prefix):].strip()
            break
    for prefix in ('people named ', 'users named ', 'posts about ', 'products called ',
                   'services for ', 'business called ', 'businesses called ', 'property in '):
        if search_query.startswith(prefix):
            search_query = search_query[len(prefix):].strip()
            break
    if not search_query:
        return jsonify({
            'message': 'I can help with that. Tell me the feature name or what you are trying to find.',
            'tip': 'For example, try “Business Profile”, “privacy settings”, or “find a teaching job”.',
            'url': None,
        })
    return jsonify({
        'message': f'Got it! I’ll help you look for “{search_query}”. These are the matching results I can find. If you meant a feature rather than content, tell me its name and I’ll take you there.',
        'tip': 'Search results respect the visibility and privacy settings on Zrydy.',
        'label': 'Search Zrydy',
        'url': url_for('global_search', q=search_query),
    })



@app.route('/faq')
def faq_page():
    return info_page('FAQ', 'Frequently Asked Questions', 'Q: Can I upload photos and videos? A: Yes.<br>Q: Can I use my phone camera? A: Yes on supported mobile browsers.')


@app.route('/terms')
def terms_page():
    return render_template('terms.html')


@app.route('/privacy')
def privacy_page():
    return render_template('privacy.html')


@app.route('/legal/accept', methods=['GET', 'POST'])
@login_required
def legal_accept_page():
    if request.method == 'POST':
        if request.form.get('accept_terms') != 'yes':
            flash('Please accept the current Terms and Privacy Policy to continue.', 'error')
            return render_template('legal_accept.html'), 400
        ensure_legal_acceptance_schema()
        db = get_db()
        db.execute(
            '''INSERT INTO user_legal_acceptances (user_id, terms_version, privacy_version)
               VALUES (?, ?, ?)
               ON CONFLICT (user_id) DO UPDATE SET
                 terms_version = excluded.terms_version,
                 privacy_version = excluded.privacy_version,
                 accepted_at = CURRENT_TIMESTAMP''',
            (session['user_id'], LEGAL_TERMS_VERSION, LEGAL_PRIVACY_VERSION),
        )
        db.commit()
        flash('Your acceptance has been saved.', 'success')
        return redirect(url_for('dashboard'))
    return render_template('legal_accept.html')


@app.route('/support')
def support_page():
    return info_page('Support', 'Support', 'Phone: <a href="tel:08113373935">08113373935</a>')


@app.route('/feedback')
def feedback_page():
    return info_page('Feedback', 'Feedback', 'Tell us what you would like improved in the app.')


@app.route('/careers-legacy')
def careers_page():
    return info_page('Careers', 'Careers', 'We are growing. Check back soon for openings.')


@app.route('/press')
def press_page():
    return info_page('Press', 'Press', 'Zrydy is building a mobile-first social space.')


@app.route('/blog')
def blog_page():
    return info_page('Blog', 'Blog', 'Welcome to the Zrydy blog. Updates are coming soon.')


@app.route('/developers')
def developers_page():
    return info_page('Developers', 'Developers', 'Zrydy is designed to support mobile, messaging, posts, and camera features.')


@app.route('/logout', methods=['POST'])
def logout():
    if session.get('user_id'):
        get_db().execute('UPDATE users SET online = 0, last_seen = ? WHERE id = ?',
                         (datetime.utcnow().isoformat(timespec='seconds'), session['user_id']))
        get_db().commit()
    session.clear()
    return redirect(url_for('login'))



# Modular business, Market, Careers and Property features.
from zrydy.repositories.businesses import ensure_business_schema
from zrydy.repositories.market import ensure_market_schema
from zrydy.repositories.careers import ensure_careers_schema
from zrydy.repositories.property import ensure_property_schema
from zrydy.routers.businesses import register_business_routes
from zrydy.routers.market import register_market_routes
from zrydy.routers.careers import register_careers_routes
from zrydy.routers.property import register_property_routes

register_business_routes(app, get_db, login_required)
register_market_routes(app, get_db, login_required)
register_careers_routes(app, get_db, login_required)
register_property_routes(app, get_db, login_required)

init_db()
with app.app_context():
    ensure_legal_acceptance_schema()
    ensure_business_schema(get_db(), postgres=bool(app.config['DATABASE_URL']))
    ensure_market_schema(get_db(), postgres=bool(app.config['DATABASE_URL']))
    ensure_careers_schema(get_db(), postgres=bool(app.config['DATABASE_URL']))
    ensure_property_schema(get_db(), postgres=bool(app.config['DATABASE_URL']))



if __name__ == '__main__':
    app.run(
        host='0.0.0.0',
        port=int(os.environ.get('PORT', 5000)),
        debug=os.environ.get('FLASK_DEBUG') == '1',
    )

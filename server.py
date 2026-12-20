#!/usr/bin/env python3
"""Lumo - rede social de fotos. Backend sem dependências externas (stdlib + SQLite)."""
import base64, hashlib, json, mimetypes, os, re, secrets, sqlite3, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(ROOT, "static")
UPLOADS = os.environ.get("LUMO_UPLOADS", os.path.join(ROOT, "uploads"))
DB_PATH = os.environ.get("LUMO_DB", os.path.join(ROOT, "lumo.db"))
STORY_TTL = 24 * 3600
MAX_BODY = 12 * 1024 * 1024
os.makedirs(UPLOADS, exist_ok=True)

_local = threading.local()


def db():
    if not hasattr(_local, "c"):
        c = sqlite3.connect(DB_PATH, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA journal_mode=WAL")
        _local.c = c
    return _local.c


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, display_name TEXT NOT NULL,
  bio TEXT DEFAULT '', avatar TEXT DEFAULT '', salt TEXT NOT NULL, pw_hash TEXT NOT NULL,
  created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS posts(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  image TEXT NOT NULL, caption TEXT DEFAULT '', created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS likes(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  PRIMARY KEY(user_id, post_id));
CREATE TABLE IF NOT EXISTS comments(
  id INTEGER PRIMARY KEY, post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  text TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS follows(
  follower_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  followee_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  PRIMARY KEY(follower_id, followee_id));
CREATE TABLE IF NOT EXISTS stories(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  image TEXT NOT NULL, created INTEGER NOT NULL);
"""


def init_db():
    db().executescript(SCHEMA)
    db().commit()


# ---------- helpers ----------
def hash_pw(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000).hex()


def save_image(data_url):
    m = re.match(r"^data:image/(png|jpeg|jpg|webp);base64,(.+)$", data_url or "", re.S)
    if not m:
        raise ValueError("Imagem inválida (use PNG, JPEG ou WebP).")
    raw = base64.b64decode(m.group(2), validate=False)
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("Imagem grande demais (máx. 8 MB).")
    ext = "jpg" if m.group(1) in ("jpeg", "jpg") else m.group(1)
    name = f"{secrets.token_hex(12)}.{ext}"
    with open(os.path.join(UPLOADS, name), "wb") as f:
        f.write(raw)
    return "/uploads/" + name


def user_json(u):
    return {"id": u["id"], "username": u["username"], "display_name": u["display_name"],
            "bio": u["bio"], "avatar": u["avatar"]}


def post_json(p, me_id):
    d = db()
    likes = d.execute("SELECT COUNT(*) FROM likes WHERE post_id=?", (p["id"],)).fetchone()[0]
    liked = d.execute("SELECT 1 FROM likes WHERE post_id=? AND user_id=?", (p["id"], me_id)).fetchone() is not None
    ncom = d.execute("SELECT COUNT(*) FROM comments WHERE post_id=?", (p["id"],)).fetchone()[0]
    return {"id": p["id"], "image": p["image"], "caption": p["caption"], "created": p["created"],
            "likes": likes, "liked": liked, "comments": ncom,
            "user": {"username": p["username"], "display_name": p["display_name"], "avatar": p["avatar"]}}


POST_SELECT = ("SELECT p.*, u.username, u.display_name, u.avatar FROM posts p "
               "JOIN users u ON u.id=p.user_id ")


class ApiError(Exception):
    def __init__(self, status, msg):
        self.status, self.msg = status, msg


# ---------- handlers ----------
def h_register(ctx, body):
    username = (body.get("username") or "").strip().lower()
    password = body.get("password") or ""
    name = (body.get("display_name") or "").strip() or username
    if not re.fullmatch(r"[a-z0-9_.]{3,24}", username):
        raise ApiError(400, "Usuário: 3–24 caracteres (letras, números, _ ou .).")
    if len(password) < 6:
        raise ApiError(400, "A senha precisa ter ao menos 6 caracteres.")
    salt = secrets.token_hex(16)
    try:
        cur = db().execute("INSERT INTO users(username,display_name,salt,pw_hash,created) VALUES(?,?,?,?,?)",
                           (username, name[:40], salt, hash_pw(password, salt), int(time.time())))
        db().commit()
    except sqlite3.IntegrityError:
        db().rollback()
        raise ApiError(409, "Esse nome de usuário já existe.")
    return start_session(ctx, cur.lastrowid)


def start_session(ctx, uid):
    token = secrets.token_urlsafe(32)
    db().execute("INSERT INTO sessions VALUES(?,?,?)", (token, uid, int(time.time())))
    db().commit()
    ctx["set_cookie"] = token
    u = db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    return {"user": user_json(u)}


def h_login(ctx, body):
    u = db().execute("SELECT * FROM users WHERE username=?", ((body.get("username") or "").strip().lower(),)).fetchone()
    pw = body.get("password") or ""
    if not u or not secrets.compare_digest(hash_pw(pw, u["salt"]), u["pw_hash"]):
        raise ApiError(401, "Usuário ou senha incorretos.")
    return start_session(ctx, u["id"])


def h_logout(ctx, body):
    if ctx.get("token"):
        db().execute("DELETE FROM sessions WHERE token=?", (ctx["token"],))
        db().commit()
    ctx["clear_cookie"] = True
    return {"ok": True}


def need(ctx):
    if not ctx.get("me"):
        raise ApiError(401, "Faça login para continuar.")
    return ctx["me"]


def h_me(ctx, body):
    return {"user": user_json(need(ctx))}


def h_update_me(ctx, body):
    me = need(ctx)
    name = (body.get("display_name") or me["display_name"]).strip()[:40]
    bio = (body.get("bio") if body.get("bio") is not None else me["bio"])[:160]
    avatar = save_image(body["avatar"]) if body.get("avatar") else me["avatar"]
    db().execute("UPDATE users SET display_name=?, bio=?, avatar=? WHERE id=?", (name, bio, avatar, me["id"]))
    db().commit()
    return {"user": user_json(db().execute("SELECT * FROM users WHERE id=?", (me["id"],)).fetchone())}


def h_feed(ctx, body):
    me = need(ctx)
    rows = db().execute(POST_SELECT + "WHERE p.user_id=? OR p.user_id IN "
                        "(SELECT followee_id FROM follows WHERE follower_id=?) "
                        "ORDER BY p.created DESC, p.id DESC LIMIT 60", (me["id"], me["id"])).fetchall()
    return {"posts": [post_json(r, me["id"]) for r in rows]}


def h_explore(ctx, body):
    me = need(ctx)
    rows = db().execute(POST_SELECT + "ORDER BY p.created DESC, p.id DESC LIMIT 60").fetchall()
    sug = db().execute("SELECT * FROM users WHERE id!=? AND id NOT IN (SELECT followee_id FROM follows WHERE follower_id=?) "
                       "ORDER BY RANDOM() LIMIT 5", (me["id"], me["id"])).fetchall()
    return {"posts": [post_json(r, me["id"]) for r in rows], "suggestions": [user_json(u) for u in sug]}


def h_create_post(ctx, body):
    me = need(ctx)
    img = save_image(body.get("image"))
    cur = db().execute("INSERT INTO posts(user_id,image,caption,created) VALUES(?,?,?,?)",
                       (me["id"], img, (body.get("caption") or "")[:2200], int(time.time())))
    db().commit()
    r = db().execute(POST_SELECT + "WHERE p.id=?", (cur.lastrowid,)).fetchone()
    return {"post": post_json(r, me["id"])}


def h_like(ctx, body, pid):
    me = need(ctx)
    if not db().execute("SELECT 1 FROM posts WHERE id=?", (pid,)).fetchone():
        raise ApiError(404, "Post não encontrado.")
    cur = db().execute("DELETE FROM likes WHERE user_id=? AND post_id=?", (me["id"], pid))
    liked = cur.rowcount == 0
    if liked:
        db().execute("INSERT INTO likes VALUES(?,?)", (me["id"], pid))
    db().commit()
    n = db().execute("SELECT COUNT(*) FROM likes WHERE post_id=?", (pid,)).fetchone()[0]
    return {"liked": liked, "likes": n}


def h_comments(ctx, body, pid):
    need(ctx)
    rows = db().execute("SELECT c.id,c.text,c.created,u.username,u.avatar FROM comments c JOIN users u ON u.id=c.user_id "
                        "WHERE c.post_id=? ORDER BY c.id", (pid,)).fetchall()
    return {"comments": [dict(r) for r in rows]}


def h_add_comment(ctx, body, pid):
    me = need(ctx)
    text = (body.get("text") or "").strip()[:500]
    if not text:
        raise ApiError(400, "Comentário vazio.")
    if not db().execute("SELECT 1 FROM posts WHERE id=?", (pid,)).fetchone():
        raise ApiError(404, "Post não encontrado.")
    cur = db().execute("INSERT INTO comments(post_id,user_id,text,created) VALUES(?,?,?,?)",
                       (pid, me["id"], text, int(time.time())))
    db().commit()
    return {"comment": {"id": cur.lastrowid, "text": text, "created": int(time.time()),
                        "username": me["username"], "avatar": me["avatar"]}}


def h_delete_post(ctx, body, pid):
    me = need(ctx)
    r = db().execute("SELECT * FROM posts WHERE id=? AND user_id=?", (pid, me["id"])).fetchone()
    if not r:
        raise ApiError(404, "Post não encontrado.")
    db().execute("DELETE FROM posts WHERE id=?", (pid,))
    db().commit()
    return {"ok": True}


def h_profile(ctx, body, username):
    me = need(ctx)
    u = db().execute("SELECT * FROM users WHERE username=?", (username.lower(),)).fetchone()
    if not u:
        raise ApiError(404, "Perfil não encontrado.")
    d = db()
    posts = d.execute(POST_SELECT + "WHERE p.user_id=? ORDER BY p.created DESC, p.id DESC", (u["id"],)).fetchall()
    return {"user": user_json(u),
            "followers": d.execute("SELECT COUNT(*) FROM follows WHERE followee_id=?", (u["id"],)).fetchone()[0],
            "following": d.execute("SELECT COUNT(*) FROM follows WHERE follower_id=?", (u["id"],)).fetchone()[0],
            "is_me": u["id"] == me["id"],
            "is_following": d.execute("SELECT 1 FROM follows WHERE follower_id=? AND followee_id=?", (me["id"], u["id"])).fetchone() is not None,
            "posts": [post_json(p, me["id"]) for p in posts]}


def h_follow(ctx, body, username):
    me = need(ctx)
    u = db().execute("SELECT * FROM users WHERE username=?", (username.lower(),)).fetchone()
    if not u:
        raise ApiError(404, "Perfil não encontrado.")
    if u["id"] == me["id"]:
        raise ApiError(400, "Você não pode seguir a si mesmo.")
    cur = db().execute("DELETE FROM follows WHERE follower_id=? AND followee_id=?", (me["id"], u["id"]))
    following = cur.rowcount == 0
    if following:
        db().execute("INSERT INTO follows VALUES(?,?)", (me["id"], u["id"]))
    db().commit()
    n = db().execute("SELECT COUNT(*) FROM follows WHERE followee_id=?", (u["id"],)).fetchone()[0]
    return {"following": following, "followers": n}


def h_stories(ctx, body):
    me = need(ctx)
    cutoff = int(time.time()) - STORY_TTL
    rows = db().execute("SELECT s.id,s.image,s.created,u.username,u.avatar,u.display_name FROM stories s JOIN users u ON u.id=s.user_id "
                        "WHERE s.created>? AND (s.user_id=? OR s.user_id IN (SELECT followee_id FROM follows WHERE follower_id=?)) "
                        "ORDER BY s.created", (cutoff, me["id"], me["id"])).fetchall()
    groups = {}
    for r in rows:
        g = groups.setdefault(r["username"], {"username": r["username"], "avatar": r["avatar"], "items": []})
        g["items"].append({"id": r["id"], "image": r["image"], "created": r["created"]})
    out = list(groups.values())
    out.sort(key=lambda g: (g["username"] != me["username"], -g["items"][-1]["created"]))
    return {"stories": out}


def h_create_story(ctx, body):
    me = need(ctx)
    img = save_image(body.get("image"))
    db().execute("INSERT INTO stories(user_id,image,created) VALUES(?,?,?)", (me["id"], img, int(time.time())))
    db().commit()
    return {"ok": True}


ROUTES = [
    ("POST", r"/api/register", h_register), ("POST", r"/api/login", h_login), ("POST", r"/api/logout", h_logout),
    ("GET", r"/api/me", h_me), ("PUT", r"/api/me", h_update_me),
    ("GET", r"/api/feed", h_feed), ("GET", r"/api/explore", h_explore),
    ("POST", r"/api/posts", h_create_post),
    ("POST", r"/api/posts/(\d+)/like", h_like),
    ("GET", r"/api/posts/(\d+)/comments", h_comments), ("POST", r"/api/posts/(\d+)/comments", h_add_comment),
    ("DELETE", r"/api/posts/(\d+)", h_delete_post),
    ("GET", r"/api/users/([A-Za-z0-9_.]+)", h_profile), ("POST", r"/api/users/([A-Za-z0-9_.]+)/follow", h_follow),
    ("GET", r"/api/stories", h_stories), ("POST", r"/api/stories", h_create_story),
]


class Handler(BaseHTTPRequestHandler):
    server_version = "Lumo/1.0"

    def log_message(self, fmt, *a):
        if os.environ.get("LUMO_QUIET") != "1":
            sys.stderr.write("%s %s\n" % (self.command, self.path))

    def _send(self, status, payload=None, ctype="application/json", headers=None):
        data = payload if isinstance(payload, bytes) else json.dumps(payload or {}).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _token(self):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "lumo_session":
                return v
        return None

    def _serve_file(self, base, rel):
        path = os.path.normpath(os.path.join(base, rel.lstrip("/")))
        if not path.startswith(base + os.sep) or not os.path.isfile(path):
            return self._send(404, {"error": "Não encontrado."})
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            self._send(200, f.read(), ctype, {"Cache-Control": "public, max-age=3600" if base == UPLOADS else "no-cache"})

    def _handle(self, method):
        path = urlparse(self.path).path
        if method == "GET" and not path.startswith("/api/"):
            if path.startswith("/uploads/"):
                return self._serve_file(UPLOADS, path[len("/uploads/"):])
            return self._serve_file(STATIC, "index.html" if path == "/" else path)
        body = {}
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self._send(413, {"error": "Arquivo grande demais."})
        if n:
            try:
                body = json.loads(self.rfile.read(n))
            except ValueError:
                return self._send(400, {"error": "JSON inválido."})
        ctx = {"token": self._token()}
        if ctx["token"]:
            ctx["me"] = db().execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=?", (ctx["token"],)).fetchone()
        try:
            for m, pat, fn in ROUTES:
                mt = re.fullmatch(pat, path)
                if m == method and mt:
                    res = fn(ctx, body, *mt.groups())
                    break
            else:
                raise ApiError(404, "Rota não encontrada.")
            headers = {}
            if ctx.get("set_cookie"):
                headers["Set-Cookie"] = f"lumo_session={ctx['set_cookie']}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"
            if ctx.get("clear_cookie"):
                headers["Set-Cookie"] = "lumo_session=; Path=/; HttpOnly; Max-Age=0"
            self._send(200, res, headers=headers)
        except ApiError as e:
            db().rollback()
            self._send(e.status, {"error": e.msg})
        except ValueError as e:
            db().rollback()
            self._send(400, {"error": str(e)})
        except Exception as e:  # noqa
            db().rollback()
            sys.stderr.write(f"ERRO: {e!r}\n")
            self._send(500, {"error": "Erro interno."})

    def do_GET(self): self._handle("GET")
    def do_POST(self): self._handle("POST")
    def do_PUT(self): self._handle("PUT")
    def do_DELETE(self): self._handle("DELETE")


def main():
    init_db()
    if db().execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0 and "--no-seed" not in sys.argv:
        try:
            import seed
        except ImportError:
            print("Pillow não instalado: iniciando sem dados de demonstração (pip install -r requirements.txt).")
        else:
            seed.run(db(), UPLOADS, hash_pw)
            print("Banco populado com dados de demonstração (login: ana / lumo123).")
    port = int(os.environ.get("PORT", "8000"))
    print(f"Lumo rodando em http://localhost:{port}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()

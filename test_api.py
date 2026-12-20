import base64, http.cookiejar, io, json, os, sys, tempfile, threading, unittest, urllib.error, urllib.request

TMP = tempfile.mkdtemp()
os.environ["LUMO_DB"] = os.path.join(TMP, "test.db")
os.environ["LUMO_UPLOADS"] = os.path.join(TMP, "uploads")
os.environ["LUMO_QUIET"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import server  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402

# PNG 1x1 válido
PNG = "data:image/png;base64," + base64.b64encode(base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")).decode()


class Client:
    def __init__(self, base):
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def call(self, method, path, body=None):
        req = urllib.request.Request(self.base + path, json.dumps(body).encode() if body is not None else None,
                                     {"Content-Type": "application/json"}, method=method)
        try:
            with self.opener.open(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.init_db()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def user(self, name):
        c = Client(self.base)
        st, _ = c.call("POST", "/api/register", {"username": name, "password": "segredo1", "display_name": name.title()})
        self.assertEqual(st, 200)
        return c

    def test_auth(self):
        c = self.user("auth_user")
        self.assertEqual(c.call("GET", "/api/me")[1]["user"]["username"], "auth_user")
        self.assertEqual(Client(self.base).call("GET", "/api/me")[0], 401)
        self.assertEqual(Client(self.base).call("POST", "/api/register", {"username": "auth_user", "password": "segredo1"})[0], 409)
        self.assertEqual(Client(self.base).call("POST", "/api/login", {"username": "auth_user", "password": "errada"})[0], 401)
        self.assertEqual(c.call("POST", "/api/logout")[0], 200)
        self.assertEqual(c.call("GET", "/api/me")[0], 401)

    def test_post_like_comment_follow(self):
        a, b = self.user("pessoa_a"), self.user("pessoa_b")
        st, r = a.call("POST", "/api/posts", {"image": PNG, "caption": "olá"})
        self.assertEqual(st, 200)
        pid = r["post"]["id"]
        # b ainda não segue a: não aparece no feed, mas aparece no explorar
        self.assertEqual(b.call("GET", "/api/feed")[1]["posts"], [])
        self.assertTrue(any(p["id"] == pid for p in b.call("GET", "/api/explore")[1]["posts"]))
        self.assertTrue(b.call("POST", "/api/users/pessoa_a/follow")[1]["following"])
        self.assertTrue(any(p["id"] == pid for p in b.call("GET", "/api/feed")[1]["posts"]))
        # curtir alterna
        self.assertEqual(b.call("POST", f"/api/posts/{pid}/like")[1], {"liked": True, "likes": 1})
        self.assertEqual(b.call("POST", f"/api/posts/{pid}/like")[1], {"liked": False, "likes": 0})
        # comentários
        self.assertEqual(b.call("POST", f"/api/posts/{pid}/comments", {"text": "   "})[0], 400)
        self.assertEqual(b.call("POST", f"/api/posts/{pid}/comments", {"text": "legal"})[0], 200)
        self.assertEqual(len(a.call("GET", f"/api/posts/{pid}/comments")[1]["comments"]), 1)
        # só o dono exclui
        self.assertEqual(b.call("DELETE", f"/api/posts/{pid}")[0], 404)
        self.assertEqual(a.call("DELETE", f"/api/posts/{pid}")[0], 200)
        # não pode seguir a si mesmo
        self.assertEqual(a.call("POST", "/api/users/pessoa_a/follow")[0], 400)

    def test_story_and_validation(self):
        c = self.user("story_user")
        self.assertEqual(c.call("POST", "/api/stories", {"image": PNG})[0], 200)
        groups = c.call("GET", "/api/stories")[1]["stories"]
        self.assertEqual(groups[0]["username"], "story_user")
        self.assertEqual(c.call("POST", "/api/posts", {"image": "data:text/html;base64,PGI+"})[0], 400)
        self.assertEqual(Client(self.base).call("POST", "/api/register", {"username": "ab", "password": "segredo1"})[0], 400)

    def test_static_and_traversal(self):
        with urllib.request.urlopen(self.base + "/") as r:
            self.assertIn(b"lumo", r.read().lower())
        req = urllib.request.Request(self.base + "/uploads/../server.py")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 404)


if __name__ == "__main__":
    unittest.main()

"""Dados de demonstração para o Lumo: usuários, fotos geradas proceduralmente, curtidas, comentários."""
import math, os, random, secrets, time
from PIL import Image, ImageDraw, ImageFilter

PALETTES = [
    ((255, 94, 98), (255, 195, 113)), ((106, 17, 203), (37, 117, 252)), ((17, 153, 142), (56, 239, 125)),
    ((252, 74, 26), (247, 183, 51)), ((54, 209, 220), (91, 134, 229)), ((236, 72, 153), (251, 191, 36)),
    ((15, 32, 39), (44, 83, 100)), ((131, 58, 180), (253, 29, 29)), ((67, 206, 162), (24, 90, 157)),
]

USERS = [
    ("ana", "Ana Beatriz", "Fotografia de rua e café coado. ☕"),
    ("caio", "Caio Mendes", "Trilhas, montanhas e pouco sinal."),
    ("lia", "Lia Santos", "Design, cor e bagunça criativa."),
    ("theo", "Theo Alves", "Ciclista urbano. Pedalar é pensar."),
    ("marina", "Marina Costa", "Mar, sal e sol."),
    ("rafa", "Rafa Lima", "Cozinha caseira, domingo é dia de forno."),
]

CAPTIONS = [
    "Luz de fim de tarde.", "Domingo sem pressa.", "Achei essa cor e não larguei mais.", "Pausa pro café.",
    "Caminho de volta pra casa.", "Hoje o céu estava assim.", "Pequenos detalhes.", "Sem filtro, só o dia.",
    "Rotina boa é rotina com cor.", "Vai ter mais.", "Sextou com gradiente.", "Manhã quieta.",
]
COMMENTS = ["Que cor linda!", "Amei 😍", "Ficou demais", "Essa luz está perfeita", "Quero ir aí", "Muito bom!", "Inspirador."]


def gen_image(path, size=(1080, 1080), seed=None):
    rnd = random.Random(seed)
    c1, c2 = rnd.choice(PALETTES)
    w, h = size
    sw, sh = max(8, w // 8), max(8, h // 8)
    img = Image.new("RGB", (sw, sh))
    px = img.load()
    ang = rnd.uniform(0, math.pi)
    dx, dy = math.cos(ang), math.sin(ang)
    for y in range(sh):
        for x in range(sw):
            t = ((x / sw - .5) * dx + (y / sh - .5) * dy) + .5
            t = max(0, min(1, t))
            px[x, y] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))
    img = img.resize(size, Image.BICUBIC)
    over = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(over)
    for _ in range(rnd.randint(4, 8)):
        r = rnd.randint(w // 10, w // 3)
        cx, cy = rnd.randint(0, w), rnd.randint(0, h)
        col = tuple(rnd.randint(150, 255) for _ in range(3)) + (rnd.randint(40, 110),)
        if rnd.random() < .5:
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=col)
        else:
            d.rounded_rectangle((cx - r, cy - r // 2, cx + r, cy + r // 2), radius=r // 3, fill=col)
    over = over.filter(ImageFilter.GaussianBlur(6))
    img = Image.alpha_composite(img.convert("RGBA"), over).convert("RGB")
    img.save(path, "JPEG", quality=82)


def new_img(uploads, size=(1080, 1080), seed=None):
    name = f"{secrets.token_hex(10)}.jpg"
    gen_image(os.path.join(uploads, name), size, seed)
    return "/uploads/" + name


def run(db, uploads, hash_pw):
    rnd = random.Random(7)
    now = int(time.time())
    ids = {}
    for i, (u, name, bio) in enumerate(USERS):
        salt = secrets.token_hex(16)
        av = new_img(uploads, (320, 320), seed=100 + i)
        cur = db.execute("INSERT INTO users(username,display_name,bio,avatar,salt,pw_hash,created) VALUES(?,?,?,?,?,?,?)",
                         (u, name, bio, av, salt, hash_pw("lumo123", salt), now))
        ids[u] = cur.lastrowid
    names = list(ids)
    # ana segue todos; os outros se seguem em parte
    for u in names:
        if u != "ana":
            db.execute("INSERT INTO follows VALUES(?,?)", (ids["ana"], ids[u]))
    for a in names:
        for b in names:
            if a != b and a != "ana" and rnd.random() < .5:
                db.execute("INSERT OR IGNORE INTO follows VALUES(?,?)", (ids[a], ids[b]))
    post_ids = []
    for n, u in enumerate(names * 3):
        img = new_img(uploads, seed=1000 + n)
        cur = db.execute("INSERT INTO posts(user_id,image,caption,created) VALUES(?,?,?,?)",
                         (ids[u], img, rnd.choice(CAPTIONS), now - rnd.randint(300, 6 * 86400)))
        post_ids.append((cur.lastrowid, u))
    for pid, owner in post_ids:
        for u in rnd.sample(names, rnd.randint(1, len(names))):
            db.execute("INSERT OR IGNORE INTO likes VALUES(?,?)", (ids[u], pid))
        for u in rnd.sample([x for x in names if x != owner], rnd.randint(0, 3)):
            db.execute("INSERT INTO comments(post_id,user_id,text,created) VALUES(?,?,?,?)",
                       (pid, ids[u], rnd.choice(COMMENTS), now - rnd.randint(60, 86400)))
    for k, u in enumerate(names[:5]):
        for j in range(rnd.randint(1, 2)):
            db.execute("INSERT INTO stories(user_id,image,created) VALUES(?,?,?)",
                       (ids[u], new_img(uploads, (1080, 1920), seed=5000 + k * 10 + j), now - rnd.randint(600, 20 * 3600)))
    db.commit()

"""wwwproxy: the answers read back as FORMAT.md says, against the rows they were made from."""
import gzip
import http.client
import http.server
import ipaddress
import os
import random
import re
import socket
import threading
import time
import unittest
import urllib.parse
import urllib.request
import zlib
from unittest import mock

import wwwproxy as P


def unpack(b):
    """an answer -> dict; strict"""
    assert b[:4] == b"WWW1"
    d = dict(error=b[4], w=b[5], h=b[6], total=b[7] | b[8] << 8, first=b[9] | b[10] << 8, row=b[12] | b[13] << 8,
             id=b[14:22].decode())
    i = 22
    for k in ("title", "url"):
        d[k], i = b[i + 1:i + 1 + b[i]], i + 1 + b[i]
    d["screens"] = []
    for _ in range(b[11]):
        n = b[i] | b[i + 1] << 8
        d["screens"].append(screen(b[i + 2:i + 2 + n], d["w"], d["h"]))
        i += 2 + n
    assert i == len(b)
    return d


def screen(b, w, h):
    n = b[0]
    places = [(*b[1 + 6 * k:5 + 6 * k], b[5 + 6 * k] | b[6 + 6 * k] << 8) for k in range(n)]
    i, rows, row, style = 1 + 6 * n, [], [], 0
    while True:
        c = b[i]
        if c >= 32:
            row.append((c, style)); i += 1
        elif c <= 1:
            rows.append(row); row, style = [], 0; i += 1
            if not c:
                assert i == len(b)
                break
        elif c == 2:
            row += [(b[i + 2], style)] * b[i + 1]; i += 3
        elif c == 3:
            row += [(32, style)] * b[i + 1]; i += 2
        elif c == 4:
            style = b[i + 1]; i += 2
        else:
            i += 2 if c < 16 else 2 + b[i + 1]
    assert len(rows) <= h and all(len(r) <= w for r in rows)
    for y, x, n, kind, _ in places:
        assert y < h and n and x + n <= w and kind & 127 <= 2
        assert y < len(rows) and x + n <= len(rows[y]), (y, x, n)
    return rows, places


def page(html, w=80, h=23, s="ascii"):
    p = P.Page("http://h/dir/x", w, h, s)
    p.html(html)
    return p


def lines(p):
    return ["".join(c[0] for c in r).rstrip() for r in p.rows]


SITE = {
    "/": ("text/html; charset=utf-8", "<title>Caf\xe9</title><h1 id=top>One</h1><a href='/two#there'>go</a>"
          "<form action=/ask><input name=q size=10><input type=hidden name=h value=1><input type=submit value=Find>"
          "</form>".encode()),
    "/two": ("text/html", b"<p>x" * 60 + b"<p id=there>here" + b"<p>y" * 60),
    "/t": ("text/plain", b"a\tb\r\nline"), "/pic": ("image/png", b"\x89PNG" * 600),
}


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.partition("?")[0]
        kind, body = SITE.get(path, ("text/html", b"<p>no such page"))
        if path == "/ask":
            body = ("<p>asked " + self.path + "</p>").encode()
        self.send_response(200 if path in SITE or path == "/ask" else 404)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Layout(unittest.TestCase):
    def test_text(self):
        p = page("<h1>A  b</h1><p>one\n two<p>three<ul><li>x<li>y<ul><li>z</ul></ul><hr>e", 20)
        self.assertEqual(lines(p), ["A b", "", "one two", "", "three", "", "* x", "* y", "  * z", "", "-" * 20, "", "e"])

    def test_wrap(self):
        words = "the quick brown fox jumps over a lazy dog and " + "x" * 30
        for w in (20, 21, 40):
            got = lines(page("<p>" + words, w))
            self.assertTrue(all(len(x) <= w for x in got))
            self.assertEqual("".join(got).replace(" ", ""), words.replace(" ", ""))

    def test_pre_br(self):
        self.assertEqual(lines(page("<pre>\n a\n\n  b </pre>x<br>y")), [" a", "", "  b", "", "x", "y"])

    def test_table(self):
        t = "<table><tr><th>n<th>what<tr><td>1<td>one two<tr><td>22<td>three</table>"
        self.assertEqual(lines(page(t)), ["n   what", "1   one two", "22  three"])
        self.assertTrue(all(len(x) <= 20 for x in lines(page(t.replace("three", "word " * 20), 20))))

    def test_hidden(self):
        self.assertEqual(lines(page("<script>a</script><style>b</style><p hidden>c<p style='display: none'>d<p>e")), ["e"])

    def test_charsets(self):
        t = "<p>\u201cna\xefve\u201d \u2013 \u0161 \u03b1 \U0001f600!"
        self.assertEqual(lines(page(t)), ['"naive" - s ? !'])
        self.assertEqual(lines(page(t, s="latin2"))[0], '"naive" - \u0161 ? !')
        self.assertEqual(lines(page(t, s="greek"))[0][-3:], "\u03b1 !")
        for s in P.CHARSETS:
            c = P.Charset(s)
            for x in range(0x3000):
                b = c.encode(c(chr(x)))
                self.assertTrue(all(32 <= y != 127 for y in b), (s, x, b))
                self.assertEqual(len(b), len(c(chr(x))))

    def test_main(self):
        p = page("<nav>a</nav><main><p>b</main>", 40, 10)
        self.assertEqual((p.main, lines(p)[10]), (10, "b"))

    def test_long_link(self):
        p = page("<a href=y>" + "word " * 30 + "</a>", 40)
        (_, places), = unpack(p.answer())["screens"]
        self.assertEqual([x[3] for x in places], [0, 128, 128, 128])
        self.assertEqual({x[4] for x in places}, {1})


class Bytes(unittest.TestCase):
    def test_random(self):
        rnd = random.Random(1)
        tags = "p b i a a a h1 h2 ul li ol pre table tr td th br hr div blockquote form input button code img span dl dt dd"
        for k in range(400):
            t = ""
            for _ in range(rnd.randrange(1, 60)):
                g = rnd.choice(tags.split())
                t += rnd.choice(["</%s>" % g, "<%s href=%d id=i%d name=n alt='pic %d'>" % (g, k, k, k),
                                 " " * rnd.randrange(9), "word " * rnd.randrange(20), "x" * rnd.randrange(99), "\xe9--\n"])
            w, h = rnd.choice([(80, 23), (40, 25), (20, 5), (132, 50)])
            p = page(t, w, h, rnd.choice(["ascii", "latin1"]))
            first = rnd.randrange(p.screens())
            a = unpack(p.answer(first, rnd.choice([500, 5000, 60000])))
            self.assertEqual((a["first"], a["total"], a["w"], a["h"]), (first, p.screens(), w, h))
            for n, (rows, places) in enumerate(a["screens"]):
                want = p.rows[(first + n) * h:(first + n + 1) * h]
                got = [[(chr(c), s) for c, s in r] for r in rows]
                got += [[]] * (len(want) - len(got))
                for g, r in zip(got, want):
                    self.assertEqual("".join(c for c, _ in g), "".join(c[0] for c in r))
                    self.assertTrue(all(a[0] == " " or a[1] == b[1] for a, b in zip(g, r)))
                cells = {(y, x + i): num for y, x, n2, _, num in places for i in range(n2)}
                self.assertEqual(cells, {(y, x): c[2] for y, r in enumerate(want) for x, c in enumerate(r) if c[2]})


class Requests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.servers = []
        for h in (Site, P.Handler):
            s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
            threading.Thread(target=s.serve_forever, daemon=True).start()
            cls.servers.append(s)
        cls.site, cls.proxy = ("http://127.0.0.1:%d" % s.server_port for s in cls.servers)
        old, P.SET = P.SET, P.Settings()
        cls.addClassCleanup(setattr, P, "SET", old)
        P.SET.allow = {("127.0.0.1", int(cls.site.rsplit(":", 1)[1]))}

    @classmethod
    def tearDownClass(cls):
        for s in cls.servers:
            s.shutdown()
            s.server_close()

    def get(self, path):
        with urllib.request.urlopen(self.proxy + path) as r:
            return r.read()

    def test_go(self):
        a = unpack(self.get("/page?w=40&h=10&u=" + self.site + "/"))
        self.assertEqual((a["error"], a["title"], a["total"]), (0, b"Cafe", 1))
        places = a["screens"][0][1]
        self.assertEqual([x[3] for x in places], [0, 1, 2])
        b = unpack(self.get("/go?p=%s&l=1&m=500" % a["id"]))
        rows, _ = b["screens"][b["row"] // 10 - b["first"]]
        self.assertEqual(bytes(c for c, _ in rows[b["row"] % 10]), b"here")
        c = unpack(self.get("/page?p=%s&n=%d&m=1000" % (b["id"], b["total"] - 1)))
        self.assertEqual((c["id"], c["first"], len(c["screens"])), (b["id"], b["total"] - 1, 1))
        for l in (2, 3):
            d = self.get("/go?p=%s&l=%d&v2=a%%26b+c" % (a["id"], l))
            self.assertIn(b"asked /ask?h=1&q=a%26b+c", d)

    def test_kinds(self):
        self.assertIn(b"a       b\r\nline", self.get("/text?w=40&u=" + self.site + "/t"))
        self.assertIn(b"image/png, 3 K", self.get("/text?u=" + self.site + "/pic"))
        a = unpack(self.get("/page?u=" + self.site + "/none"))
        self.assertEqual(a["error"], 1)
        self.assertIn(b"404", self.get("/page?u=" + self.site + "/none"))

    def test_wrong(self):
        for x in ("/page", "/page?u=", "/page?u=file:///etc/passwd", "/page?p=zz", "/go?p=zz&l=1", "/page?w=x&u=http://",
                  "/page?u=http://127.0.0.1:1/", "/page?u=ftp://h/"):
            a = unpack(self.get(x))
            self.assertEqual(len(a["screens"]), 1, x)
            self.assertEqual(a["error"], 0 if x in ("/page", "/page?u=") else 1, x)

    def test_documented(self):
        """the example in FORMAT.md is what comes out, byte for byte"""
        p = P.Page("http://example.com/", 40, 10, "ascii")
        p.html("<title>Tides</title><h1>Tide tables</h1><p>High water at <b>14:20</b>. See <a href=/t>tomorrow</a>."
               "<form action=/s>Port: <input name=q size=8> <input type=submit value=Show></form>")
        with open(os.path.join(os.path.dirname(os.path.abspath(P.__file__)), "FORMAT.md"), encoding="utf-8") as f:
            text = f.read().split("155 bytes:\n\n```\n")[1].split("```")[0]
        want = b""
        for line in text.splitlines():
            for t in re.finditer(r'"([^"]*)"|\b([0-9A-Fa-f]{2})\b(?! wide)|(\S.*)', line.split("     ")[0]):
                if t[3]:
                    break
                want += t[1].encode() if t[1] is not None else bytes.fromhex(t[2])
        self.assertEqual(p.answer(), want)
        self.assertEqual(len(want), 155)

    def test_largest(self):
        """no screen is larger than FORMAT.md says"""
        p = P.Page("http://x/", 80, 23, "ascii")
        p.rows = [[(c, P.LINK + (x & 1), 0) for x, c in enumerate("ab" * 40)] for _ in range(23)]
        p.places = {1: (0, "")}
        p.rows[0] = [(c, s, x & 1) for x, (c, s, _) in enumerate(p.rows[0])]
        self.assertLessEqual(len(p.screen(0)), 7083)

    def test_start_again(self):
        a = unpack(P.answer("/page?u="))
        b = unpack(P.answer("/page?p=%s&r=1" % a["id"]))
        self.assertEqual((b["title"], b["error"], b["url"]), (a["title"], 0, b""))

    def test_narrow_field(self):
        """an empty field as wide as the screen keeps its place"""
        q = page('<form action="x">Search: <input name=q size=60><input type=submit value=Go></form>', 30)
        self.assertEqual(sum(c[1] == P.FIELD for r in q.rows for c in r), 29)



class Odd(http.server.BaseHTTPRequestHandler):
    """a server that means no good"""
    def do_GET(self):
        w, kind, body = self.wfile, "text/html", b"<title>router</title><p>secret"
        self.send_response(302 if self.path.startswith("/to") else 200)
        if self.path.startswith("/to"):
            self.send_header("Location", self.path.partition("?")[2])
        if self.path == "/bomb":
            self.send_header("Content-Encoding", "gzip")
            body = gzip.compress(b"<p>" + b"a " * (30 << 20))
        self.send_header("Content-Type", kind)
        self.end_headers()
        try:
            if self.path == "/drip":
                for _ in range(100):
                    w.write(b"drip "); time.sleep(.1)
            w.write(body)
        except OSError:
            pass

    def log_message(self, *a):
        pass


def names(**table):
    """a getaddrinfo that knows only these"""
    def look(host, port, *a, **k):
        if host not in table:
            raise socket.gaierror(8, "no such name")
        return [(socket.AF_INET6 if ":" in x else socket.AF_INET, socket.SOCK_STREAM, 6, "", (x, port)) for x in table[host]]
    return mock.patch("socket.getaddrinfo", look)


class Safety(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Odd)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        old, P.SET = P.SET, P.Settings()
        self.addCleanup(setattr, P, "SET", old)

    def text(self, url):
        p = P.fetch(url, 80, 23, "ascii")
        return p, " ".join(lines(p))

    def test_addresses(self):
        for a in ("127.0.0.1 127.9.9.9 10.1.2.3 172.16.0.1 172.31.255.255 192.168.1.1 169.254.169.254 0.0.0.0 100.64.0.1 "
                  "224.0.0.251 239.1.1.1 255.255.255.255 240.0.0.1 192.0.2.1 198.18.0.1 :: ::1 fe80::1 fe80::1%en0 fc00::1 "
                  "fd12::1 fec0::1 ff02::1 ::ffff:127.0.0.1 ::ffff:8.8.8.8 64:ff9b::192.168.1.1 2002:c0a8:0101::1 "
                  "2001:0:1::1 2001:db8::1").split():
            self.assertTrue(P.inside(a), a)
        with mock.patch.object(P.OWN, "networks", lambda: [ipaddress.ip_network("2a00:1:2:300::/56")]):
            for a in "8.8.8.8 172.32.0.1 193.2.1.1 2a00:1450:4001::1 64:ff9b::8.8.8.8 2a00:1:2:400::1".split():
                self.assertFalse(P.inside(a), a)
            self.assertTrue(P.inside("2a00:1:2:3ff::1"))        # another one in the same home

    def test_refused(self):
        """also written in other ways, and by a name"""
        P.SET.ports.add(self.port)
        for h in "127.0.0.1", "localhost", "2130706433", "0x7f.1", "127.1", "[::1]", "0", "[::ffff:127.0.0.1]", "LOCALHOST.":
            p, t = self.text("http://%s:%d/" % (h, self.port))
            self.assertEqual(p.error, 1, h)
            self.assertNotIn("secret", t, h)
        with names(**{"evil": ["127.0.0.1"], "half": ["8.8.8.8", "127.0.0.1"]}):
            for h in "evil", "half":
                self.assertIn("inside the home", self.text("http://%s:%d/" % (h, self.port))[1])

    def test_looked_up_once(self):
        """the address that was checked is the one that is gone to"""
        P.SET.ports.add(self.port)
        asked, gone = [], []

        def look(host, port, *a):
            asked.append(host)
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8" if len(asked) == 1 else "127.0.0.1", port))]

        def go(s, addr):
            gone.append(addr[0])
            raise OSError("not in a test")
        with mock.patch("socket.getaddrinfo", look), mock.patch.object(socket.socket, "connect", go), \
                mock.patch.object(P.OWN, "networks", lambda: []):
            self.text("http://turns:%d/" % self.port)
        self.assertEqual((asked, gone), (["turns"], ["8.8.8.8"]))

    def test_ports(self):
        self.assertIn("not one of the web's", self.text("http://127.0.0.1:22/")[1])

    def test_schemes(self):
        for u in "file:///etc/hosts", "ftp://127.0.0.1/", "gopher://x/", "data:text/html,secret":
            self.assertEqual(self.text(u)[0].error, 1)
        P.SET.allow = {("127.0.0.1", self.port)}
        for u in "file:///etc/hosts", "ftp://127.0.0.1/":
            self.assertRegex(self.text("http://127.0.0.1:%d/to?%s" % (self.port, u))[1], "not the web|not allowed")

    def test_allowed(self):
        """one address, and from there no further"""
        P.SET.allow = {("127.0.0.1", self.port)}
        base = "http://127.0.0.1:%d" % self.port
        self.assertIn("secret", self.text(base + "/")[1])
        self.assertIn("secret", self.text(base + "/to?/x")[1])
        P.SET.ports.add(self.port)
        self.assertIn("inside the home", self.text(base + "/to?http://localhost:%d/" % self.port)[1])
        self.assertIn("inside the home", self.text(base + "/to?http://192.168.1.1/")[1])
        self.assertEqual(self.text(base + "/to?/to?/to?/to?/to?/to?/to?/x")[0].error, 1)       # (too many)

    def test_no_other_proxy(self):
        """the environment's proxy would go where it likes"""
        with mock.patch.dict(os.environ, http_proxy="http://127.0.0.1:%d" % self.port), names(far=["127.0.0.1"]):
            self.assertIn("inside the home", self.text("http://far/")[1])

    def test_unpack(self):
        P.SET.allow = {("127.0.0.1", self.port)}
        P.SET.bytes = 1 << 20
        p, t = self.text("http://127.0.0.1:%d/bomb" % self.port)
        self.assertEqual(p.error, 0)
        self.assertIn("The rest of this page is missing: it is too long.", t)
        self.assertLess(sum(map(len, p.rows)), 1 << 20)
        for how, b in ("gzip", gzip.compress(b"one") + gzip.compress(b"two")), ("deflate", zlib.compress(b"onetwo")), \
                ("deflate", zlib.compress(b"onetwo")[2:-4]), ("", b"onetwo"):
            self.assertEqual(P.unpack(b, how, 99), b"onetwo")
            self.assertEqual(P.unpack(b, how, 4), b"onet")
        self.assertEqual(P.unpack(gzip.compress(b"x" * 999)[:-9], "gzip", 9999)[:1], b"x")      # (cut off)

    def test_slow(self):
        P.SET.allow, P.SET.seconds = {("127.0.0.1", self.port)}, 1
        t0 = time.monotonic()
        p, t = self.text("http://127.0.0.1:%d/drip" % self.port)
        self.assertLess(time.monotonic() - t0, 4)
        self.assertIn("drip drip", t)
        self.assertIn("missing: it takes too long", t)

    def test_heavy(self):
        """what Python's own HTML reader takes minutes for is stopped"""
        with mock.patch.object(P, "LAYOUT", .5):
            t0 = time.monotonic()
            with self.assertRaises(OSError):
                P.lay_out(P.Page("http://x/", 80, 23, "ascii"), "html", "<a " * 1000000)
            self.assertLess(time.monotonic() - t0, 5)

    def test_long(self):
        with mock.patch.object(P, "MAXSCREENS", 3):
            p = page("<p>x" * 1000)
            self.assertEqual((p.screens(), len(p.rows)), (3, 69))
            p = P.Page("http://x/", 80, 23, "ascii")
            p.plain("x\n" * 1000)
            self.assertEqual((p.screens(), p.cut), (3, "it is too long"))
        with mock.patch.object(P, "MAXCELLS", 5000):
            self.assertEqual(page("<p>" + "word " * 5000).cut, "it is too long")

    def test_memory(self):
        s = P.Store()
        with mock.patch.object(P, "KEEPCELLS", 1000):
            for i in range(50):
                s.put(page("<p>" + "x" * 300, h=20 + i))
        self.assertLessEqual(s.cells, 1000)
        self.assertEqual(s.cells, sum(p.size for p in s.pages.values()))
        self.assertGreater(len(s.pages), 1)

    def test_settings(self):
        s = P.Settings()
        s.read("[proxy]\nlisten = 0.0.0.0\nport=99 ; mine\nclients = 192.168.1.64, 10.0.0.0/24\nallow = NAS.local:5000 10.0.0.1 "
               "[fd00::1]:81\nports=80\nmegabytes=2\nseconds=9\nnames=A.example\n")
        self.assertEqual((s.listen, s.port, s.ports, s.bytes, s.seconds, s.names), ("0.0.0.0", 99, {80}, 2 << 20, 9, {"a.example"}))
        self.assertEqual(s.allow, {("nas.local", 5000), ("10.0.0.1", None), ("fd00::1", 81)})
        self.assertEqual([str(x) for x in s.clients], ["192.168.1.64/32", "10.0.0.0/24"])
        for bad in "port=0", "port=x", "clients=home", "prot=1", "allow=http://x/", "seconds=9999", "listen=here":
            with self.assertRaises(ValueError, msg=bad):
                P.Settings().read("[proxy]\n" + bad)
        with self.assertRaises(ValueError):
            P.Settings().read("[web]\nport=1")
        with open(os.path.join(os.path.dirname(os.path.abspath(P.__file__)), "wwwproxy.ini.example"), encoding="utf-8") as f:
            text = f.read()
        s, plain = P.Settings(), P.Settings()
        s.read(text)
        self.assertEqual(vars(s), vars(plain))
        s.read(re.sub(r"(?m)^;(?=\w+ =)", "", text))           # (every line of it is a setting)
        for k in "listen", "port", "ports", "bytes", "seconds":
            self.assertEqual(getattr(s, k), getattr(plain, k), k)


class Callers(unittest.TestCase):
    """who is answered: the real server"""
    def setUp(self):
        old, P.SET = P.SET, P.Settings()
        self.addCleanup(setattr, P, "SET", old)
        self.s = P.Server(("127.0.0.1", 0), P.Handler)
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)

    def ask(self, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=5)
        self.addCleanup(c.close)
        c.request("GET", "/page?w=40", headers={k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        return r.status, r.read()

    def test_names(self):
        for h in "127.0.0.1:8064", "192.168.1.5", "[::1]:8064", "localhost", "mac", "mac.local:8064":
            self.assertEqual(self.ask(Host=h)[0], 200, h)
        for h in "evil.example", "evil.example:8064", "127.0.0.1.evil.example", "[", "":
            self.assertEqual(self.ask(Host=h)[0], 200 if not h else 403, h)
        P.SET.names = {"evil.example"}
        self.assertEqual(self.ask(Host="evil.example")[0], 200)
        self.assertEqual(self.ask(Sec_Fetch_Site="cross-site")[0], 403)

    def test_clients(self):
        with mock.patch("sys.stderr"):
            for a, yes in ("127.0.0.1", 1), ("192.168.7.7", 1), ("10.0.0.9", 1), ("fe80::1%en0", 1), ("::ffff:10.0.0.1", 1), \
                    ("8.8.8.8", 0), ("172.32.0.1", 0), ("2a00::1", 0), ("::ffff:8.8.8.8", 0):
                self.assertEqual(self.s.verify_request(None, (a, 1)), bool(yes), a)
            P.SET.clients = [ipaddress.ip_network("192.168.1.64/32")]
            self.assertFalse(self.s.verify_request(None, ("192.168.1.65", 1)))
            with self.assertRaises((OSError, http.client.HTTPException)):
                self.ask()

    def test_busy(self):
        """callers that say nothing do not keep the others out for good"""
        idle = [socket.create_connection(("127.0.0.1", self.s.server_port)) for _ in range(P.BUSY)]
        time.sleep(.3)
        with self.assertRaises((OSError, http.client.HTTPException)):
            self.ask()
        for c in idle:
            c.close()
        time.sleep(.3)
        self.assertEqual(self.ask()[0], 200)


if __name__ == "__main__":
    unittest.main()

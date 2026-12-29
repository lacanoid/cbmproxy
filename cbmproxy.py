#!/usr/bin/env python3
"""cbmproxy.py: web pages for small computers (FORMAT.md). Needs only Python 3.

  cbmproxy.py [--listen ADDRESS] [--port 8064] [--config FILE]

It listens on this computer only; --listen 0.0.0.0 lets the others at home in.
Settings: cbmproxy.ini beside it (cbmproxy.ini.example). Safety: DESIGN.md."""
import argparse
import collections
import configparser
import hashlib
import http.client
import http.server
import ipaddress
import os
import pickle
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib
from html.parser import HTMLParser

VERSION = "0.2"
MAXCELLS = 2000000              # characters of a page laid out
MAXSCREENS = 2000
KEEP, KEEPCELLS = 100, 8000000  # pages remembered, and their characters in all
REDIRECTS = 5
BUSY = 16                       # requests at once


class Settings:
    """what cbmproxy.ini and the command line can change"""
    def __init__(self):
        self.listen, self.port = "127.0.0.1", 8064
        self.clients = [ipaddress.ip_network(x) for x in (
            "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "::1/128", "fc00::/7",
            "fe80::/10")]
        self.names = set()              # what this computer is called, besides its address
        self.allow = set()              # (host, port or None): fetched although inside the home
        self.ports = {80, 443}
        self.bytes, self.seconds = 4 << 20, 20

    def read(self, text):
        """a settings file; ValueError says what is wrong"""
        c = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=(";", "#"))
        try:
            c.read_string(text)
        except configparser.Error as e:
            raise ValueError(str(e).replace("\n", " "))
        if set(c.sections()) - {"proxy"}:
            raise ValueError("only one section: [proxy]")
        for k, v in (c["proxy"] if "proxy" in c else {}).items():
            words = v.replace(",", " ").split()
            try:
                if k == "listen":
                    self.listen = str(ipaddress.ip_address(v.strip()))
                elif k == "port":
                    self.port = self.number(v, 1, 65535)
                elif k == "clients":
                    self.clients = [ipaddress.ip_network(x, strict=False) for x in words] or self.clients
                elif k == "names":
                    self.names = {x.lower().rstrip(".") for x in words}
                elif k == "allow":
                    self.allow = {self.host(x) for x in words}
                elif k == "ports":
                    self.ports = {self.number(x, 1, 65535) for x in words} or self.ports
                elif k == "megabytes":
                    self.bytes = self.number(v, 1, 64) << 20
                elif k == "seconds":
                    self.seconds = self.number(v, 2, 120)
                else:
                    raise ValueError("no such setting")
            except ValueError as e:
                raise ValueError("%s: %s" % (k, e))

    @staticmethod
    def number(v, low, high):
        n = int(v)
        if not low <= n <= high:
            raise ValueError("%d is not from %d to %d" % (n, low, high))
        return n

    @staticmethod
    def host(x):
        u = urllib.parse.urlsplit("//" + x)
        if not u.hostname or u.path or u.username is not None:
            raise ValueError("not a computer: " + x)
        return u.hostname.rstrip("."), u.port


SET = Settings()

(TEXT, LINK, HEAD1, HEAD, STRONG, EMPH, CODE, QUOTE, RULE, PICTURE, FIELD, BUTTON, NOTE) = range(13)
K_LINK, K_FIELD, K_BUTTON, K_ON = 0, 1, 2, 128

CHARSETS = {"ascii": "ascii", "latin1": "latin-1", "latin2": "iso8859-2", "latin9": "iso8859-15",
            "cp437": "cp437", "greek": "iso8859-7", "cyrillic": "iso8859-5"}
PLAIN = {"\u2018": "'", "\u2019": "'", "\u201a": ",", "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2013": "-",
         "\u2014": "--", "\u2026": "...", "\u2022": "*", "\xb7": "*", "\xa0": " ", "\u2212": "-", "\xd7": "x",
         "\xab": "<<", "\xbb": ">>", "\u2039": "<", "\u203a": ">", "\xa9": "(c)", "\xae": "(R)", "\u2122": "(TM)",
         "\xb0": " deg", "\u20ac": "EUR", "\xa3": "GBP", "\xa5": "JPY", "\xdf": "ss", "\xe6": "ae", "\xc6": "AE",
         "\xf8": "o", "\xd8": "O", "\u0153": "oe", "\u0152": "OE", "\u0111": "d", "\u0110": "D", "\u0142": "l",
         "\u0141": "L", "\xf0": "d", "\xd0": "D", "\xfe": "th", "\xde": "Th", "\u0131": "i", "\u2190": "<-",
         "\u2192": "->", "\u2191": "^", "\u2193": "v", "\u21d2": "=>", "\u2264": "<=", "\u2265": ">=",
         "\u2260": "!=", "\u2248": "~", "\xb1": "+-", "\u2500": "-", "\u2502": "|", "\u25ba": ">", "\u25b6": ">",
         "\u25bc": "v", "\u2713": "x", "\u2714": "x", "\u2605": "*", "\u2010": "-", "\u2011": "-", "\u2032": "'",
         "\u2033": '"', "\xb5": "u", "\xa1": "!", "\xbf": "?", "\xa7": "S.", "\xb6": "P.", "\xad": "",
         "\u200b": "", "\u200c": "", "\u200d": "", "\u2060": "", "\ufeff": "", "\ufe0f": ""}


class Charset:
    """text -> text that has only characters of the set, 20h-FFh"""
    def __init__(self, name):
        self.codec, self.memo = CHARSETS.get(name, "ascii"), {}

    def one(self, c):
        for t in (c, PLAIN.get(c), unicodedata.normalize("NFKC", c),
                  "".join(x for x in unicodedata.normalize("NFKD", c) if not unicodedata.combining(x))):
            if t is None:
                continue
            t = "".join(PLAIN.get(x, x) if x != c or t != c else x for x in t)
            try:
                b = t.encode(self.codec)
            except UnicodeError:
                continue
            if all(x >= 32 and x != 127 and not (128 <= x < 160 and self.codec.startswith(("latin", "iso"))) for x in b) \
                    and (b or c in PLAIN or unicodedata.category(c) in ("Mn", "Cf")):
                return t.replace("\xa0", " ")
        cat = unicodedata.category(c)
        return "" if cat[0] == "C" or cat[0] == "M" or cat == "So" else "?"

    def __call__(self, text):
        m = self.memo
        for c in set(text):
            if c not in m:
                m[c] = c if " " <= c < "\x7f" else " " if c in "\t\n\r\f" else self.one(c)
        return "".join(m[c] for c in text)

    def encode(self, text):
        return text.encode(self.codec, "replace")


# ---------------------------------------------------------------- the tree

VOID = set("area base br col embed hr img input link meta source track wbr".split())
SKIP = set("script style template svg math iframe object audio video canvas head map datalist".split())
BLOCK = set("""address article aside blockquote body center dd details dialog dir div dl dt fieldset figcaption figure
footer form h1 h2 h3 h4 h5 h6 header hgroup hr html legend li main menu nav ol p pre section summary table ul tr td th
caption tbody thead tfoot optgroup search""".split())
CLOSES = {"li": ({"li"}, {"ul", "ol", "menu", "dir"}), "dt": ({"dt", "dd"}, {"dl"}), "dd": ({"dt", "dd"}, {"dl"}),
          "tr": ({"tr", "td", "th", "caption"}, {"table"}), "td": ({"td", "th"}, {"tr", "table"}),
          "th": ({"td", "th"}, {"tr", "table"}), "option": ({"option"}, {"select"}),
          "tbody": ({"thead", "tbody", "tfoot", "tr", "td", "th", "caption"}, {"table"})}
CLOSES["thead"] = CLOSES["tfoot"] = CLOSES["tbody"]


P, NOTP = {"p"}, BLOCK - {"p"}


class Node:
    __slots__ = ("tag", "attrs", "kids")

    def __init__(self, tag, attrs=()):
        self.tag, self.attrs, self.kids = tag, {k: v or "" for k, v in attrs}, []

    def find(self, *tags):
        for k in self.kids:
            if isinstance(k, Node):
                if k.tag in tags:
                    yield k
                yield from k.find(*tags)

    def text(self):
        return "".join(k if isinstance(k, str) else k.text() for k in self.kids)


class Tree(HTMLParser):
    def __init__(self, until=None):
        super().__init__(convert_charrefs=True)
        self.until, self.n = until, 0
        self.root = Node("html")
        self.stack = [self.root]

    def pop(self, tags, stop=()):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag in tags:
                del self.stack[i:]
                return True
            if self.stack[i].tag in stop:
                return False
        return False

    def handle_starttag(self, tag, attrs):
        self.n += 1
        if self.until and not self.n & 255 and time.monotonic() > self.until:
            raise Full("it takes too long")
        if tag in ("html", "body"):
            return
        if tag in CLOSES:
            while self.pop(*CLOSES[tag]):
                pass
        elif tag in BLOCK:
            self.pop(P, NOTP)
            if tag[0] == "h" and tag[1:].isdigit():
                self.pop({"h1", "h2", "h3", "h4", "h5", "h6"}, BLOCK)
        elif tag == "a":
            self.pop({"a"}, {"td", "th", "table"})
        n = Node(tag, attrs)
        self.stack[-1].kids.append(n)
        if tag not in VOID and len(self.stack) < 200:
            self.stack.append(n)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID and self.stack[-1].tag == tag and tag in ("svg", "path", "g", "use"):
            self.stack.pop()

    def handle_endtag(self, tag):
        self.pop({tag}, () if tag in ("table", "body", "html") else {"table"} if tag not in ("td", "th", "tr", "tbody",
                                                                                         "thead", "tfoot") else {"table"})

    def handle_data(self, data):
        self.stack[-1].kids.append(data)


# ---------------------------------------------------------------- the layout

class Page:
    """rows of cells (character, style, place's number or 0)"""
    def __init__(self, url, w, h, charset):
        self.url, self.w, self.h, self.charset = url, w, h, charset
        self.conv = Charset(charset)
        self.rows, self.title, self.error = [], "", 0
        self.places = {}        # number -> (kind, address or form, name)
        self.anchors = {}       # #name -> row
        self.main = None        # the row where the main text begins
        self.start = None       #   and its node
        self.base = url
        self.cells, self.until = 0, None        # laid out so far; when to stop
        self.cut = ""                           # why the end is missing
        self.id = hashlib.sha1(repr((url, w, h, charset)).encode()).hexdigest()[:8]

    def place(self, *what):
        self.places[len(self.places) + 1] = what
        return len(self.places)

    def html(self, text):
        t = Tree(self.until and self.until - LAYOUT / 2)
        try:
            t.feed(text)
            t.close()
        except Full as e:
            self.cut = str(e)                   # what is read so far
        for n in t.root.find("title"):
            self.title = " ".join(n.text().split())
            break
        for n in t.root.find("base"):
            if n.attrs.get("href"):
                self.base = urllib.parse.urljoin(self.url, n.attrs["href"])
            break
        self.start = self.article(t.root)
        lay = Layout(self, self.w)
        try:
            lay.run(t.root)
        except Full as e:
            self.cut, self.cells, self.until = str(e), -10 * MAXCELLS, None
            lay.flush()                         # what came before the end
        self.rows = lay.rows[:MAXSCREENS * self.h]
        self.anchors = {k: v for k, v in self.anchors.items() if v < len(self.rows)}
        if self.main is not None and self.main >= len(self.rows):
            self.main = None

    def count(self, n):
        self.cells += n
        if self.cells > MAXCELLS:
            raise Full("it is too long")
        if self.until and time.monotonic() > self.until:
            raise Full("it takes too long")

    @staticmethod
    def article(root):
        """the smallest part that holds most of the paragraphs, else <main>"""
        size, main = {}, []

        def measure(n):
            if n.tag in SKIP or "hidden" in n.attrs:
                return 0
            if n.tag == "main" or n.attrs.get("role") == "main":
                main.append(n)
            k = sum(measure(x) for x in n.kids if isinstance(x, Node))
            size[n] = k = max(k, len(n.text())) if n.tag == "p" else k
            return k
        whole, n = measure(root), root
        everything = sum(len(x.text()) for x in root.kids if isinstance(x, Node) and x.tag not in SKIP)
        while whole > max(300, everything // 5):
            k = [x for x in n.kids if isinstance(x, Node) and size.get(x, 0) > .6 * whole]
            if not k or k[0].tag == "p":
                break
            n = k[0]
        return main[0] if n is root and main else n if n is not root else None

    def plain(self, text):
        for line in text.expandtabs(8).split("\n"):
            line = self.conv(line.rstrip("\r"))
            for i in range(0, max(len(line), 1), self.w):
                if len(self.rows) >= MAXSCREENS * self.h:
                    self.cut = "it is too long"
                    return
                self.rows.append([(c, CODE, 0) for c in line[i:i + self.w]])

    def note(self, *lines, style=TEXT):
        lay = Layout(self, self.w)
        for x in lines:
            lay.add(x, style)
            lay.flush(1)
        self.rows += lay.rows

    # --- as bytes
    def screens(self):
        return max(1, (len(self.rows) + self.h - 1) // self.h)

    def screen(self, n):
        rows = self.rows[n * self.h:(n + 1) * self.h]
        while rows and not rows[-1]:
            rows = rows[:-1]
        table, out, seen = b"", b"", set()
        for y, row in enumerate(rows):
            x, style, count = 0, 0, 0
            while x < len(row):
                e = x
                while e < len(row) and row[e][2] == row[x][2]:
                    e += 1
                num = row[x][2]
                if num and len(table) < 6 * 255:
                    kind = self.places[num][0]
                    table += bytes((y, x, e - x, kind | (K_ON if num in seen else 0),
                                    num & 255, num >> 8))
                    seen.add(num)
                x = e
            x = 0
            while x < len(row):
                c, s, _ = row[x]
                if s != style and (c != " " or s in (FIELD, BUTTON, LINK)):
                    out, style = out + bytes((4, s)), s
                count = 1
                while x + count < len(row) and count < 255 and row[x + count][0] == c and \
                        (row[x + count][1] == s or c == " " and row[x + count][1] not in (FIELD, BUTTON, LINK)
                         and s not in (FIELD, BUTTON, LINK)):
                    count += 1
                b = self.conv.encode(c)
                out += b * count if count < (3 if c == " " else 4) else \
                    bytes((3, count)) if c == " " else bytes((2, count)) + b
                x += count
            out += b"\1"
        out = bytes((len(table) // 6,)) + table + out.rstrip(b"\1") + b"\0"
        return len(out).to_bytes(2, "little") + out

    def answer(self, first=None, most=60000, fragment=""):
        row = self.anchors.get(fragment, 0) if fragment else self.main or 0
        total = self.screens()
        first = row // self.h if first is None else first
        first = max(0, min(first, total - 1))

        def short(s):
            b = self.conv.encode(self.conv(s))[:255]
            return bytes((len(b),)) + b
        head = b"WWW1" + bytes((self.error, self.w, self.h)) + total.to_bytes(2, "little") + first.to_bytes(2, "little")
        rest = row.to_bytes(2, "little") + self.id.encode() + short(self.title or self.url) + short(self.url)
        out = []
        room = most - len(head) - len(rest) - 1
        for n in range(first, min(total, first + 255)):
            s = self.screen(n)
            room -= len(s)
            if out and room < 0:
                break
            out.append(s)
        return head + bytes((len(out),)) + rest + b"".join(out)

    def text(self):
        """for people: numbers after the links, their addresses at the end"""
        lines = []
        for row in self.rows:
            s, i = "", 0
            for i, (c, _, num) in enumerate(row):
                s += c
                if num and (i + 1 == len(row) or row[i + 1][2] != num):
                    s += "[%d]" % num
            lines.append(s.rstrip())
        lines += [""] + ["[%d] %s" % (n, p[1]) for n, p in self.places.items() if p[0] == K_LINK]
        return self.conv.encode("\r\n".join(lines) + "\r\n")


class Full(Exception):
    """enough of this page"""


class Layout:
    """a part of the page, w columns wide"""
    def __init__(self, page, w):
        self.page, self.w = page, max(w, 1)
        self.rows, self.para = [], []           # para: (character, style, place), blanks collapsed
        self.gap = 0                            # empty rows owed
        self.left, self.first = 0, None         # indent; what stands before the next row
        self.anchor = []
        self.form = None

    def run(self, node):
        self.kids(node, TEXT, 0, False)
        self.flush()
        return self.rows

    def add(self, text, style, place=0, pre=False):
        text = text[:MAXCELLS + 1 - self.page.cells]
        cells = {}                              # (one object for equal cells: a page has millions)
        for c in self.page.conv(text):
            if c == " " and not pre and (not self.para or self.para[-1][0] in " \n"):
                continue
            self.para.append(cells.get(c) or cells.setdefault(c, (c, style, place)))
        self.page.count(len(text))

    def put(self, cells):
        if self.gap and self.rows and len(self.rows) != self.page.main:
            self.rows += [[] for _ in range(self.gap)]
        self.gap = 0
        for a in self.anchor:
            self.page.anchors.setdefault(a, len(self.rows))
        self.anchor = []
        lead = [(" ", TEXT, 0)] * self.left
        if self.first:
            f = [(c, TEXT, 0) for c in self.first]
            lead = (lead[:max(self.left - len(f), 0)] + f)[-max(self.left, len(f)):]
            self.first = None
        self.page.count(self.w)
        self.rows.append(lead + cells)

    def flush(self, gap=0):
        """the paragraph, broken into rows"""
        p, self.para = self.para, []
        p = self.trim(p)
        w = max(self.w - self.left, 8)
        i, n = 0, len(p)
        while i < n:
            x = p[i:i + w + 1]
            nl = next((k for k in range(len(x)) if x[k][0] == "\n"), None)
            if nl is not None:
                self.put(self.trim(x[:nl]))
                i += nl + 1
                continue
            if n - i <= w:
                self.put(x)
                break
            cut = next((k for k in range(w, 0, -1) if x[k][0] == " " and x[k][1] not in (FIELD, BUTTON)), None)
            if cut is None:
                cut = next((k + 1 for k in range(w - 1, w // 2, -1) if x[k][0] in "-/"), w)
            self.put(self.trim(x[:cut]))
            i += cut
            while i < n and p[i][0] == " " and p[i][1] not in (FIELD, BUTTON):
                i += 1
        self.gap = max(self.gap, gap)

    @staticmethod
    def trim(cells):
        n = len(cells)
        while n and cells[n - 1][0] == " " and cells[n - 1][1] not in (FIELD, BUTTON):
            n -= 1
        return cells[:n]

    def kids(self, node, style, place, pre):
        for k in node.kids:
            if isinstance(k, str):
                if pre:
                    lines = k.expandtabs(8).split("\n")
                    for i, x in enumerate(lines):
                        if i:
                            self.para.append(("\n", style, 0))
                        self.add(x, style, place, True)
                else:
                    self.add(k, style, place)
            else:
                self.node(k, style, place, pre)

    def node(self, n, style, place, pre):
        t, a = n.tag, n.attrs
        if t in SKIP or "hidden" in a or a.get("aria-hidden") == "true" or \
                "mw-editsection" in a.get("class", "").split() or \
                re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", a.get("style", "")):
            return
        for x in (a.get("id"), a.get("name") if t == "a" else None):
            if x:
                self.anchor.append(x)
        if n is self.page.start and self.w == self.page.w:
            self.flush()                        # the main text begins a screen, and the page opens there
            if self.rows:
                self.rows += [[] for _ in range(-len(self.rows) % self.page.h)]
                self.gap = 0
            self.page.main = len(self.rows)
        fn = getattr(self, "t_" + t, None)
        if fn:
            fn(n, style, place, pre)
        elif t in BLOCK:
            self.flush()
            self.kids(n, style, place, pre)
            self.flush()
        else:
            self.kids(n, style, place, pre)

    # --- one method a tag
    def t_br(self, n, style, place, pre):
        while self.para and self.para[-1][0] == " ":
            self.para.pop()
        self.para.append(("\n", style, 0))

    def t_p(self, n, style, place, pre):
        self.flush(1)
        self.kids(n, style, place, pre)
        self.flush(1)

    t_dl = t_figure = t_fieldset = t_p

    def heading(self, n, style, place, pre):
        self.flush(1)
        self.kids(n, HEAD1 if n.tag == "h1" else HEAD, place, pre)
        self.flush(1)

    t_h1 = t_h2 = t_h3 = t_h4 = t_h5 = t_h6 = heading

    def t_strong(self, n, style, place, pre):
        self.kids(n, STRONG if style == TEXT else style, place, pre)

    t_b = t_th_ = t_strong

    def t_em(self, n, style, place, pre):
        self.kids(n, EMPH if style == TEXT else style, place, pre)

    t_i = t_cite = t_dfn = t_var = t_em

    def t_code(self, n, style, place, pre):
        self.kids(n, CODE if style == TEXT else style, place, pre)

    t_kbd = t_samp = t_tt = t_code

    def t_pre(self, n, style, place, pre):
        self.flush(1)
        if n.kids and isinstance(n.kids[0], str) and n.kids[0].startswith("\n"):
            n.kids[0] = n.kids[0][1:]
        self.kids(n, CODE, place, True)
        while self.para and self.para[-1][0] in " \n":
            self.para.pop()
        self.flush(1)

    def t_hr(self, n, style, place, pre):
        self.flush(1)
        self.put([("-", RULE, 0)] * (self.w - self.left))
        self.gap = 1

    def t_blockquote(self, n, style, place, pre):
        self.flush(1)
        self.indent(n, 4, QUOTE, place, pre)
        self.flush(1)

    def t_dd(self, n, style, place, pre):
        self.flush()
        self.indent(n, 4, style, place, pre)

    def indent(self, n, k, style, place, pre):
        old, self.left = self.left, min(self.left + k, self.w // 2)
        self.kids(n, style, place, pre)
        self.flush()
        self.left = old

    def lists(self, n, style, place, pre):
        inner = getattr(self, "depth", 0)
        self.flush(0 if inner else 1)
        self.depth = inner + 1
        try:
            i = int(n.attrs.get("start", 1))
        except ValueError:
            i = 1
        items = [k for k in n.kids if isinstance(k, Node)]
        width = len(str(i + len(items))) + 2 if n.tag == "ol" else 2
        for k in items:
            if k.tag == "li":
                before = len(self.rows)
                self.first = ("%d. " % i).rjust(width) if n.tag == "ol" else "* "
                for x in (k.attrs.get("id"),):
                    if x:
                        self.anchor.append(x)
                if "hidden" not in k.attrs:
                    self.indent(k, width, style, place, pre)
                self.first = None
                i += len(self.rows) > before
            else:
                self.node(k, style, place, pre)
        self.flush(0 if inner else 1)
        self.depth = inner

    t_ul = t_ol = t_menu = t_dir = lists

    def t_a(self, n, style, place, pre):
        href = n.attrs.get("href", "").strip()
        if not href or href.lower().startswith(("javascript:", "data:", "mailto:", "tel:")):
            self.kids(n, style, place, pre)
            return
        num = self.page.place(K_LINK, urllib.parse.urljoin(self.page.base, href))
        at, rows = len(self.para), len(self.rows)
        self.kids(n, LINK, num, pre)
        if at == len(self.para) and rows == len(self.rows):
            t = n.attrs.get("aria-label") or n.attrs.get("title") or ""
            if t.strip():
                self.add(t, LINK, num)
            elif any(n.find("img")):
                self.add("[picture]", LINK, num)
            elif num == len(self.page.places):
                del self.page.places[num]

    def t_img(self, n, style, place, pre):
        alt = " ".join(n.attrs.get("alt", "").split())
        if alt:
            self.add("[" + alt + "]", style if place else PICTURE, place)

    def t_noscript(self, n, style, place, pre):
        self.kids(n, style, place, pre)

    def t_q(self, n, style, place, pre):
        self.add('"', style, place)
        self.kids(n, style, place, pre)
        self.add('"', style, place)

    # --- forms
    def t_form(self, n, style, place, pre):
        old, self.form = self.form, {"action": urllib.parse.urljoin(self.page.base, n.attrs.get("action", "") or
                                                                   self.page.url),
                                     "post": n.attrs.get("method", "").lower() == "post", "fixed": [], "fields": {}}
        self.flush()
        self.kids(n, style, place, pre)
        self.flush()
        self.form = old

    def field(self, name, value, width):
        if self.form is None or not name:
            return
        width = max(4, min(width, self.w - self.left - 1))
        num = self.page.place(K_FIELD, self.form, name)
        self.form["fields"][num] = (name, value)
        shown = self.page.conv(value)[:width]
        self.add(" ", TEXT)
        self.para += [(c, FIELD, num) for c in shown.ljust(width)] + [(" ", TEXT, 0)]

    def button(self, label, name="", value=""):
        if self.form is None:
            return
        num = self.page.place(K_BUTTON, self.form, name, value)
        self.add(" ", TEXT)
        self.para += [(c, BUTTON, num) for c in "[" + self.page.conv(label)[:self.w // 2] + "]"] + [(" ", TEXT, 0)]

    def t_input(self, n, style, place, pre):
        a = n.attrs
        t, name, value = a.get("type", "text").lower(), a.get("name", ""), a.get("value", "")
        if t in ("submit", "image"):
            self.button(value or a.get("alt") or "Send", name, value)
        elif t == "hidden":
            if self.form is not None and name:
                self.form["fixed"].append((name, value))
        elif t in ("checkbox", "radio") and self.form is not None:
            on = "checked" in a
            if on and self.form is not None and name:
                self.form["fixed"].append((name, value or "on"))
            self.add("[x] " if on else "[ ] ", NOTE)
        elif t == "password":
            self.add("[password: not through this proxy]", NOTE)
        elif t in ("text", "search", "email", "url", "number", "tel", "date"):
            try:
                size = int(a.get("size", 30))
            except ValueError:
                size = 30
            self.field(name, value, size)

    def t_textarea(self, n, style, place, pre):
        self.field(n.attrs.get("name", ""), n.text().strip(), 40)

    def t_button(self, n, style, place, pre):
        if n.attrs.get("type", "submit").lower() == "submit":
            self.button(" ".join(n.text().split()) or n.attrs.get("aria-label") or "Send", n.attrs.get("name", ""),
                        n.attrs.get("value", ""))

    def t_select(self, n, style, place, pre):
        o = list(n.find("option"))
        c = next((x for x in o if "selected" in x.attrs), o[0] if o else None)
        if c is not None:
            label = " ".join(c.text().split())
            if self.form is not None and n.attrs.get("name"):
                self.form["fixed"].append((n.attrs["name"], c.attrs.get("value", label)))
            self.add("[" + label + "]", NOTE)

    # --- tables: columns if they fit, else one cell under the other
    def t_table(self, n, style, place, pre):
        self.flush(1)
        grid = []
        for k in n.kids:
            if isinstance(k, Node) and k.tag == "caption":
                self.kids(k, STRONG, place, pre)
                self.flush()
        for r in self.trs(n):
            grid.append([c for c in r.kids if isinstance(c, Node) and c.tag in ("td", "th")
                         and "hidden" not in c.attrs])
        grid = [r for r in grid if r]
        cols = max((sum(self.span(c) for c in r) for r in grid), default=0)
        room = self.w - self.left
        if cols > 1 and cols * 3 < room and not any(True for r in grid for c in r for _ in c.find("table")):
            wide, least = [1] * cols, [1] * cols
            for r in grid:
                x = 0
                for c in r:
                    if self.span(c) == 1:
                        words = self.page.conv(c.text()).split()
                        lines = self.measure(c)
                        wide[x] = max(wide[x], lines)
                        least[x] = max(least[x], min(max(map(len, words), default=1), room // 3))
                    x += self.span(c)
            free = room - 2 * (cols - 1)
            if sum(wide) > free and sum(least) <= free:
                extra = free - sum(least)
                want = [a - b if a > b else 0 for a, b in zip(wide, least)]
                wide = [b + (extra * k // max(sum(want), 1)) for b, k in zip(least, want)]
            if sum(wide) <= free:
                self.columns(grid, wide, style, place, pre)
                self.gap = 1
                return
        for r in grid:
            for c in r:
                self.flush()
                self.kids(c, STRONG if c.tag == "th" else style, place, pre)
                self.flush()
        self.gap = 1

    def trs(self, n):
        for k in n.kids:
            if isinstance(k, Node):
                if k.tag == "tr":
                    yield k
                elif k.tag in ("tbody", "thead", "tfoot"):
                    yield from self.trs(k)

    @staticmethod
    def span(c):
        try:
            return max(1, min(20, int(c.attrs.get("colspan", 1))))
        except ValueError:
            return 1

    def measure(self, c):
        """how wide it is without a break; nothing of it stays"""
        p = Page(self.page.url, 250, 25, self.page.charset)
        p.conv, p.until = self.page.conv, self.page.until
        lay = Layout(p, 250)
        lay.form = {"action": "", "post": False, "fixed": [], "fields": {}} if self.form is not None else None
        wide = max((len(r) for r in lay.run(c)), default=1) or 1
        self.page.count(p.cells // 8)
        return wide

    def columns(self, grid, wide, style, place, pre):
        for r in grid:
            parts, x = [], 0
            for c in r:
                s = self.span(c)
                w = sum(wide[x:x + s]) + 2 * (s - 1)
                lay = Layout(self.page, w)
                lay.form = self.form
                lay.kids(c, STRONG if c.tag == "th" and style == TEXT else style, place, pre)
                lay.flush()
                parts.append((w, lay.rows))
                x += s
            for y in range(max((len(p) for _, p in parts), default=0)):
                row = []
                for i, (w, p) in enumerate(parts):
                    cells = p[y][:w] if y < len(p) else []
                    row += cells + [(" ", TEXT, 0)] * (w - len(cells) + (2 if i + 1 < len(parts) else 0))
                self.put(self.trim(row))


# ---------------------------------------------------------------- fetching

class Refused(OSError):
    pass


def inside(a):
    """is this address in the home, or no address of the web at all?"""
    a = ipaddress.ip_address(str(a).partition("%")[0])
    if a.version == 6:
        if a in ipaddress.ip_network("64:ff9b::/96"):   # IPv4 behind a translator
            return inside(ipaddress.IPv4Address(int(a) & 0xffffffff))
        if a not in ipaddress.ip_network("2000::/3") or a.sixtofour or a.teredo:
            return True
    return not a.is_global or a.is_multicast or a.is_reserved or any(a in n for n in OWN.networks())


class Own:
    """this computer's own addresses on the internet; for IPv6 all of the home has such ones"""
    def __init__(self):
        self.known, self.at, self.lock = [], None, threading.Lock()

    def networks(self):
        with self.lock:
            if self.at is None or time.monotonic() - self.at > 60:
                self.known = []
                for family, far, bits in (socket.AF_INET, "192.0.2.1", 32), (socket.AF_INET6, "2001:db8::1", 56):
                    try:                        # (UDP: nothing is sent)
                        with socket.socket(family, socket.SOCK_DGRAM) as s:
                            s.connect((far, 9))
                            a = s.getsockname()[0].partition("%")[0]
                        self.known.append(ipaddress.ip_network("%s/%d" % (a, bits), strict=False))
                    except OSError:
                        pass
                self.at = time.monotonic()
            return self.known


OWN = Own()


class Watch:
    """the time for a whole page: at its end the connections are cut"""
    here = threading.local()

    def __init__(self, seconds):
        self.end, self.over, self.socks = time.monotonic() + seconds, False, []
        self.timer = threading.Timer(seconds, self.stop)
        self.timer.daemon = True

    def __enter__(self):
        Watch.here.now = self
        self.timer.start()
        return self

    def __exit__(self, *a):
        self.timer.cancel()
        Watch.here.now = None

    def stop(self):
        self.over = True
        for s in list(self.socks):
            self.cut(s)

    @staticmethod
    def cut(s):
        try:
            socket.socket.shutdown(s, socket.SHUT_RDWR)
        except OSError:
            pass

    def add(self, s):
        self.socks.append(s)
        if self.over:
            self.cut(s)

    def left(self):
        t = self.end - time.monotonic()
        if self.over or t <= 0:
            raise socket.timeout("it takes too long")
        return t


def connect(host, port):
    """a connection to an address that was looked at: each time, so also after a redirect"""
    watch, host = Watch.here.now, host.lower().rstrip(".")
    free = (host, None) in SET.allow and port in SET.ports or (host, port) in SET.allow
    if not free and port not in SET.ports:
        raise Refused("Port %d is not one of the web's." % port)
    found = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    if not free and any(inside(f[4][0]) for f in found):
        raise Refused("This address is inside the home; the proxy does not go there.")
    last = None
    for family, kind, proto, _, addr in found[:6]:
        s = socket.socket(family, kind, proto)
        try:
            watch.add(s)
            s.settimeout(min(10, watch.left()))
            s.connect(addr)
            s.settimeout(watch.left())
            return s
        except OSError as e:
            last = e
            s.close()
    raise last or OSError("no address")


class Http(http.client.HTTPConnection):
    def connect(self):
        self.sock = connect(self.host, self.port)


class Https(http.client.HTTPSConnection):
    def connect(self):
        s = connect(self.host, self.port)
        self.sock = TLS.wrap_socket(s, server_hostname=self.host, do_handshake_on_connect=False)
        Watch.here.now.add(self.sock)
        self.sock.do_handshake()


TLS = ssl.create_default_context()
TLS.set_alpn_protocols(["http/1.1"])


class HttpHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(Http, req)


class HttpsHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(Https, req, context=TLS)


class Redirects(urllib.request.HTTPRedirectHandler):
    max_redirections = REDIRECTS
    max_repeats = 2

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith(("http://", "https://")):
            raise urllib.error.URLError("sent on to something that is not the web")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.OpenerDirector()        # (no other proxy, no file:, no ftp:)
for _h in (HttpHandler, HttpsHandler, urllib.request.HTTPDefaultErrorHandler, urllib.request.HTTPErrorProcessor,
           Redirects):
    OPENER.add_handler(_h())


def unpack(data, how, most):
    """at most so many bytes, whatever was packed"""
    if how not in ("gzip", "x-gzip", "deflate"):
        return data[:most]
    for bits in (47, -15):
        out, rest = b"", data
        try:
            while rest and len(out) < most:
                d = zlib.decompressobj(bits)
                part = d.decompress(rest, most - len(out))
                out, rest = out + part, d.unused_data
                if not part:
                    break
        except zlib.error:
            if not out:
                continue
        return out
    return b""


def decode(data, kind):
    m = re.search(r"charset=[\"']?([\w.:-]+)", kind, re.I)
    name = m[1] if m else None
    if data[:3] == b"\xef\xbb\xbf":
        name = "utf-8"
    if not name:
        m = re.search(rb"<meta[^>]+charset=[\"']?\s*([\w.:-]+)", data[:4096], re.I)
        name = m[1].decode() if m else "utf-8"
    if name.lower() in ("iso-8859-1", "latin-1", "ascii", "us-ascii"):
        name = "cp1252"                         # as browsers do
    try:
        return data.decode(name, "replace")
    except LookupError:
        return data.decode("utf-8", "replace")


def tidy(url):
    """a full address in ASCII"""
    url = url.strip()
    if "://" not in url:
        url = "http://" + url
    s = urllib.parse.urlsplit(url)
    if s.scheme.lower() not in ("http", "https") or not s.hostname:
        raise ValueError("only http:// and https:// addresses")
    host = s.hostname.encode("idna").decode() + (":%d" % s.port if s.port else "")
    safe = "%/:=&?~#+!$,;'@()*[]|"
    return urllib.parse.urlunsplit((s.scheme.lower(), host, urllib.parse.quote(s.path or "/", safe),
                                    urllib.parse.quote(s.query, safe), s.fragment))


def lay_out(page, how, text):
    """page.html(text) or page.plain(text) in a process of its own, which can be stopped"""
    with JOBS:
        out = job(pickle.dumps((page.url, page.base, page.w, page.h, page.charset, how, text)))
    page.__dict__.update(pickle.loads(out))


def job(what):
    c = subprocess.Popen([sys.executable, "-I", os.path.abspath(__file__), "--lay-out"], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        out, _ = c.communicate(what, LAYOUT * 2)
    except subprocess.TimeoutExpired:
        raise OSError("It is too much for the proxy.")
    finally:
        if c.poll() is None:
            c.kill()
        c.wait()
        c.stdin.close()
        c.stdout.close()
    if c.returncode:
        raise OSError("The proxy cannot make sense of it.")
    return out


JOBS = threading.BoundedSemaphore(3)        # (each can take a processor and up to 1 GB)
LAYOUT = 6                      # seconds; the page as far as it came is shown. Twice that: nothing is


def lay_out_child():
    try:
        import resource                         # (not on Windows; macOS does not heed it)
        resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    except (ImportError, ValueError, OSError):
        pass
    url, base, w, h, charset, how, text = pickle.load(sys.stdin.buffer)
    page = Page(url, w, h, charset)
    page.base, page.until = base, time.monotonic() + LAYOUT
    getattr(page, how)(text)
    keep = {k: getattr(page, k) for k in ("rows", "title", "places", "anchors", "main", "base", "cut")}
    sys.stdout.buffer.write(pickle.dumps(keep, 4))


def load(req, page):
    """-> the answer, its kind, its bytes, and why they are not all"""
    data, cut = [], ""
    with Watch(SET.seconds) as watch:
        try:
            try:
                r = OPENER.open(req, timeout=SET.seconds)
            except urllib.error.HTTPError as e:         # its page often says more
                r, page.error = e, 1
            with r:
                size = 0
                while size <= SET.bytes:
                    b = r.read1(min(1 << 16, SET.bytes + 1 - size))
                    if not b or watch.over:
                        break
                    data.append(b)
                    size += len(b)
                if size > SET.bytes:
                    cut = "it is too long"
        except (OSError, http.client.HTTPException):
            if not watch.over or not data:
                if watch.over:
                    raise OSError("It takes too long.")
                raise
        if watch.over:
            if not data:
                raise OSError("It takes too long.")
            cut = "it takes too long"
    text = unpack(b"".join(data), r.headers.get("Content-Encoding", "").strip().lower(), SET.bytes + 1)
    if len(text) > SET.bytes:
        text, cut = text[:SET.bytes], "it is too long"
    return r, r.headers.get("Content-Type", "text/html"), text, cut


def fetch(url, w, h, charset, form=None):
    """a Page, whatever happens"""
    page = Page(url, w, h, charset)
    try:
        req = urllib.request.Request(urllib.parse.urldefrag(tidy(url))[0], data=form, headers={
            "User-Agent": "Mozilla/5.0 (compatible; cbmproxy/%s; text)" % VERSION, "Accept-Encoding": "gzip, deflate",
            "Accept": "text/html,text/plain;q=0.9,*/*;q=0.5", "Accept-Language": "en,*;q=0.5"})
        r, kind, data, cut = load(req, page)
        page.url = page.base = r.geturl()
        name = kind.split(";")[0].strip().lower()
        if name in ("text/html", "application/xhtml+xml", ""):
            lay_out(page, "html", decode(data, kind))
        elif name.startswith("text/") or name in ("application/json", "application/xml", "application/javascript"):
            lay_out(page, "plain", decode(data, kind))
        else:
            page.note("This is not a page to read: %s, %s%d K." % (page.conv(name)[:60], "over " if cut else "",
                                                                  (len(data) + 1023) // 1024), page.url)
            cut = ""
        cut = page.cut or cut
        if cut:
            page.note("The rest of this page is missing: %s." % cut, style=NOTE)
        if page.error:
            page.rows = [[]] + page.rows
            top = Page(url, w, h, charset)
            top.note("The server says: %d %s" % (r.status, r.reason), style=NOTE)
            page.rows = top.rows + page.rows
        elif not any(page.rows):
            page.note("There is no text on this page. It may need JavaScript.", style=NOTE)
    except Exception as e:
        page.rows, page.error, page.places, page.title = [], 1, {}, "Not found"
        page.anchors, page.main = {}, None
        page.note("The page cannot be shown.", str(getattr(e, "reason", None) or e) or type(e).__name__, url[:500])
    return page


# ---------------------------------------------------------------- requests

class Store:
    def __init__(self):
        self.pages, self.lock, self.cells = collections.OrderedDict(), threading.Lock(), 0

    def get(self, name):
        with self.lock:
            p = self.pages.get(name)
            if p:
                self.pages.move_to_end(name)
            return p

    def put(self, page):
        with self.lock:
            old = self.pages.pop(page.id, None)
            self.cells -= old.size if old else 0
            page.size = sum(map(len, page.rows)) + 20 * len(page.rows)
            self.pages[page.id] = page
            self.cells += page.size
            while len(self.pages) > KEEP or self.cells > KEEPCELLS and len(self.pages) > 1:
                self.cells -= self.pages.popitem(last=False)[1].size
        return page


STORE = Store()
START = os.path.join(os.path.dirname(os.path.abspath(__file__)), "start.html")


def number(q, name, default, low, high):
    try:
        return max(low, min(high, int(q[name])))
    except (KeyError, ValueError):
        return default


def query(text):
    q = {}
    m = re.match(r"(?:(.*?)&)?u=(.*)$", text, re.S)
    if m:
        text, q["u"] = m[1] or "", m[2]
    for part in text.split("&"):
        k, _, v = part.partition("=")
        q[k] = v
    return q


def visit(url, w, h, s, again=False):
    try:
        url = tidy(url)
    except ValueError:
        pass
    bare, frag = urllib.parse.urldefrag(url)
    old = STORE.get(Page(bare, w, h, s).id)
    if old and not again and not old.error:
        return old, urllib.parse.unquote(frag)
    page = fetch(bare, w, h, s)
    page.id = Page(bare, w, h, s).id
    return STORE.put(page), urllib.parse.unquote(frag)


def start(w, h, s):
    """the start page: it has no address"""
    page = Page("", w, h, s)
    try:
        with open(START, encoding="utf-8") as f:
            page.html(f.read())
    except OSError:
        page.note("Give an address.")
    page.main = None
    STORE.put(page)
    return page


def answer(path):
    """the bytes for a request's path"""
    where, _, rest = path.partition("?")
    q = query(rest)
    w, h = number(q, "w", 80, 20, 250), number(q, "h", 23, 5, 100)
    s = q.get("s", "ascii") if q.get("s", "ascii") in CHARSETS else "ascii"
    most = number(q, "m", 60000, 500, 1 << 20)
    frag, first = "", number(q, "n", None, 0, 65535)
    if where not in ("/page", "/go", "/text"):
        return None
    if "p" in q:
        page = STORE.get(q["p"])
        if page is None:
            page = Page("", w, h, s)
            page.error, page.title = 1, "Forgotten"
            page.note("The proxy has forgotten this page. Load it again.")
        elif where == "/go":
            p = page.places.get(number(q, "l", 0, 0, 65535))
            if p is None:
                page = Page(page.url, page.w, page.h, page.charset)
                page.error, page.title = 1, "No such link"
                page.note("There is no such link on that page.")
            elif p[0] == K_LINK:
                page, frag = visit(p[1], page.w, page.h, page.charset)
            else:
                page = submit(page, p, q)
        elif "r" in q:
            if page.url:
                page, frag = visit(page.url, page.w, page.h, page.charset, True)
            else:
                page = start(page.w, page.h, page.charset)
    elif q.get("u", "").strip():
        page, frag = visit(q["u"], w, h, s, q.get("r") == "1")
    else:
        page = start(w, h, s)
    return page.text() if where == "/text" else page.answer(first, most, frag)


def submit(page, place, q):
    form, data = place[1], list(place[1]["fixed"])
    for num, (name, value) in form["fields"].items():
        if "v%d" % num in q:
            value = urllib.parse.unquote_to_bytes(q["v%d" % num].replace("+", " ")).decode(page.conv.codec, "replace")
        data.append((name, value))
    if place[0] == K_BUTTON and place[2]:
        data.append((place[2], place[3]))
    body = urllib.parse.urlencode(data)
    if form["post"]:
        r = fetch(form["action"], page.w, page.h, page.charset, body.encode())
        r.id = hashlib.sha1((form["action"] + "\n" + body + page.id).encode()).hexdigest()[:8]
        return STORE.put(r)
    u = urllib.parse.urlsplit(form["action"])
    return visit(urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, body, "")), page.w, page.h, page.charset)[0]


def known(host):
    """may this computer be called so? A web page elsewhere could give its own name our address and
    then read our answers in a browser; it cannot do that with an address or a name without a dot"""
    try:
        name = (urllib.parse.urlsplit("//" + host).hostname or "").rstrip(".")
    except ValueError:
        return False
    try:
        ipaddress.ip_address(name.partition("%")[0])
        return True
    except ValueError:
        return "." not in name or name in SET.names or name.endswith((".local", ".lan", ".home", ".internal",
                                                                     ".home.arpa", ".localhost"))


class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 60                                # of silence from the old computer
    server_version, sys_version = "cbmproxy/" + VERSION, ""

    def do_GET(self):
        if not known(self.headers.get("Host", "")):
            return self.reply(403, b"Not under this name: names= in cbmproxy.ini\r\n")
        if self.headers.get("Sec-Fetch-Site", "") == "cross-site":
            return self.reply(403, b"Not for other web pages\r\n")
        try:
            a = answer(self.path)
        except Exception as e:                  # a bug: the client still gets a page
            p = Page("", 80, 23, "ascii")
            p.error, p.title = 1, "Error"
            p.note("The proxy failed: %s: %s" % (type(e).__name__, e))
            a = p.answer()
        self.reply(200 if a is not None else 404, a or b"")

    def reply(self, status, a):
        text = status != 200 or self.path.startswith("/text")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain" if text else "application/octet-stream")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(a)))
        self.end_headers()
        for i in range(0, len(a), 1024):        # (the time-out is for each part)
            self.wfile.write(a[i:i + 1024])

    def log_message(self, *a):                  # (nothing of what is read is written down)
        pass


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, *a):
        self.room, self.told = threading.BoundedSemaphore(BUSY), set()
        super().__init__(*a)

    def verify_request(self, request, address):
        a = ipaddress.ip_address(address[0].partition("%")[0])
        a = getattr(a, "ipv4_mapped", None) or a
        if any(a in n for n in SET.clients):
            return True
        if a not in self.told and len(self.told) < 100:
            self.told.add(a)
            print("not answered: %s (clients= in cbmproxy.ini)" % a, file=sys.stderr, flush=True)
        return False

    def process_request(self, request, address):
        if not self.room.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, address)
        except BaseException:
            self.room.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.room.release()

    def handle_error(self, request, address):   # a client that went away
        if not isinstance(sys.exc_info()[1], OSError):
            super().handle_error(request, address)


def main():
    if sys.argv[1:] == ["--lay-out"]:
        return lay_out_child()
    beside = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cbmproxy.ini")
    ap = argparse.ArgumentParser(description="web pages for small computers")
    ap.add_argument("--listen", metavar="ADDRESS", help="0.0.0.0: for the others at home, too")
    ap.add_argument("--port", type=int)
    ap.add_argument("--config", metavar="FILE", help="settings (cbmproxy.ini beside the program)")
    a = ap.parse_args()
    try:
        if a.config or os.path.exists(beside):
            with open(a.config or beside, encoding="utf-8") as f:
                SET.read(f.read())
    except (OSError, ValueError) as e:
        ap.exit(1, "%s: %s\n" % (a.config or beside, e))
    try:
        s = Server((a.listen or SET.listen, a.port or SET.port), Handler)
    except OSError as e:
        ap.exit(1, "cannot listen on %s port %d: %s\n" % (a.listen or SET.listen, a.port or SET.port, e))
    print("cbmproxy %s: http://%s:%d/" % (VERSION, a.listen or SET.listen, a.port or SET.port), flush=True)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

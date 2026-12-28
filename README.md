# wwwproxy

Today's web on small computers. It runs on a computer at home, fetches a web page,
lays it out for a screen of so many columns and rows, and sends rows of characters
that an 8-bit computer only has to show: no HTTPS, HTML, Unicode or long addresses.

**Version 0.2, a prototype.** It works with `TWWW`, the browser of
[New CP/M for Commodore 128](https://github.com/lacanoid/c128cpm22). A second browser,
for the Commodore 64 Ultimate ([sonido64](https://github.com/lacanoid/sonido64)), is
being designed and has priority. Nothing in it is made for one computer: others are welcome to use it.

| | |
| --- | --- |
| [FORMAT.md](FORMAT.md) | requests and answers, byte by byte: for writing a browser |
| [DESIGN.md](DESIGN.md) | how it works, what comes next, what is still to be decided |
| [WWW64.md](WWW64.md) | a note to the C64 browser's project: what is there, what is to settle |

## Starting it

It needs Python 3.7 or later and nothing else.

    python3 wwwproxy.py                     for this computer only (an emulator)
    python3 wwwproxy.py --listen 0.0.0.0    for the others at home, too
    python3 wwwproxy.py --port 8080         another port (8064 without it)

Ctrl-C stops it.

To see what it makes of a page, without an old computer:

    curl 'http://localhost:8064/text?w=40&u=https://en.wikipedia.org/wiki/CP/M'

`TWWW` finds it by a line in CONFIG.INI: `PROXY=192.168.1.10:8064`, the address of
the computer it runs on.

`start.html` is the start page: an ordinary HTML file with a search field and some
links. Change it as you like; it is read each time.

## What it does with a page

- **Text**: headings, paragraphs, lists, quotations, program text, emphasis.
- **The main text first**: a page opens where its article begins; the menus before it
  are a screen up.
- **Tables** as columns if they fit, else one cell under the other.
- **Links and forms**: text fields and buttons work. Check boxes and lists are shown
  and sent as the page has them, but cannot be changed yet.
- **Characters** in the set that is asked for (ASCII, Latin-1, -2, -9, CP437, Greek,
  Cyrillic); others become the nearest there is: `č` is `c` in ASCII.
- **Pictures** as their descriptions. Plain text files as they are.
- **Not**: JavaScript, cookies and so logging in, passwords, frames, sound. A page that is
  empty without JavaScript says so.

## Safety

**Use it at home only.** The line between it and the old computer is **not encrypted**, and the
proxy sees all that is read and typed. Never make it reachable from the internet.

- It **answers only computers at home** (private addresses), and only by its address or a
  local name.
- It **fetches nothing inside the home**, such as a router's pages, even if a page on the web sends it
  there. Exceptions are yours to make.
- A page has **limits**: its size, its time, its length. A page made to be slow or huge is stopped.
- HTTPS is checked as usual: a bad certificate is an error.
- It keeps nothing on the disk and writes no log; pages stay in memory until it stops.

How, and what is not covered: [DESIGN.md](DESIGN.md#safety).

## Settings

Copy `wwwproxy.ini.example` to `wwwproxy.ini`; all of it is explained there: who is answered,
exceptions inside the home, ports, limits. The command line goes before the file.

To start it with the computer: `start/wwwproxy.service` (Linux) or `start/wwwproxy.plist` (macOS).

## Tests

    python3 -m unittest

They need no network. Among them are random broken pages that are read back by a small
decoder written from FORMAT.md; it is also an example for a browser (`test_wwwproxy.py`).

## Licence

MIT, see LICENSE. What changed: [CHANGELOG.md](CHANGELOG.md).

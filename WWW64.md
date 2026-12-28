# For WWW64: the proxy you need is half built

A note to the [WWW64](https://github.com/lacanoid/sonido64/blob/main/docs/WWW64.md) project, 2026-12-28. **wwwproxy** began for a browser on
CP/M (TWWW) and is meant to serve WWW64 as well, and WWW64 first: the user expects it to have more users.
It has HTTP for TWWW now; WWW64's door, TCP with your frames, is not built. **Before it is, the points below need an answer.**
Each has a recommendation; "as recommended" is enough of an answer.

## What is there already

Of the parts in "The proxy": **guard, fetch, clean, layout** are built and tested (redirects, packed pages, limits, broken HTML,
tables as columns where they fit). So are links and forms at the proxy's side. Missing: **server** with frames and sessions, **encode**
in your bytes, cookies, find. It is Python 3 with nothing else to install, MIT.

Where it differs from your design, and I would leave it: 4 MB and 20 seconds a page (yours 5 MB, 10 s); all computers at home are answered unless
`clients=` lists some (yours: only those listed).

## Measured: your encoding on real pages

A trial encoder made from your table, 38 x 22, 11 pages (Wikipedia in three languages, news, a book, GitHub, Python's manual):

| | |
| --- | --- |
| Screens | 1853 |
| Mean, with the 11-byte head | **611 bytes** (your own estimate: 691) |
| Largest | **873 bytes** |
| Over 1024 | **none** |

So the limit of 1024 bytes holds, and dropping styles to keep to it will hardly ever be needed.

## Two gaps in the encoding

1. **`$14`, "the link of the row before goes on", is not always clear.** Two links side by side in a table's columns can both go on in the next row: 31 rows in those
   pages have a link that is not the last one of the row before. **Recommended: `$14 n`**, the link that began n links before the newest (0: the newest).
2. **A link can cross a screen's edge** (54 times), and screens come in any order. **Recommended**: the head's "first link" is the number that the next `$10` gets, and
   a `$14` in the first row counts back from there. Then each screen can be read alone.

## To settle

| | Question | Recommended |
| --- | --- | --- |
| 1 | A frame's length: with its own 4 bytes? | **without**. KINO, the video format, already counts so |
| 2 | Letters | yours, `H G L S U / F R` and the answers in small letters. **Kept for video**: `V N J X` and types from $80 |
| 3 | How does RUN/STOP stop a page being fetched? No frame says so | **`X`**, without contents: stop what you are doing. It is KINO's "stop" too |
| 4 | Which screen comes with `p`? | **the one with the main text**. The proxy finds it, starts a screen there, and keeps the menus on the screens before. `p` names the row |
| 5 | The article alone, or all of it (V)? | **not in the first version**: 4 does most of it. Later a flag in `G` |
| 6 | How is a button sent? In your example it is a link; `F` names a form, but no screen says which | **buttons are counted with the links**; `F` = page, the button's number, then for each field its number, length, text. No form numbers |
| 7 | Address or search words in `G`? | the proxy decides: a blank in it, or no dot: search |
| 8 | The screen's 16-bit sum | all bytes after the head added up, the rest above 16 bits dropped |
| 9 | Passwords | not in the first version: the proxy leaves such fields out |

**The contents of the first frames**, if nobody has a better idea (numbers low byte first; a text at the end needs no length):

| | |
| --- | --- |
| `H` | version (2: major, minor), columns, rows, options (2), token (8, zeros: a new session) |
| `h` | version (2), token (8), the proxy's name |
| `G` | the address or words |
| `L`, `S`, `R` | page (2); for `L` and `S` also link or screen (2) |
| `p` | page (2), rows (2), screens (2), row to open at (2), links (2), fields (1), flags (1), title (length, text), address (length, text). A frame `s` follows by itself |
| `s` | a screen, with your head |
| `F` | page (2), button (2), then for each field: number (1), length (1), text |
| `e` | code (1), text |

## Characters

Your plan has language halves and a glyph cache. **Recommended: the cache first, halves later or never.**

- With only the base font on the C64, the proxy sends each other character's 8 bytes once. A Slovene news page (rtvslo.si) needs **14 glyphs**, about 140 bytes.
- Of a long Greek article's 398 different characters, the 128 most frequent make up **99.6%** of all uses.
- So a table of halves (FONT.md) is not needed to begin, and neither are fonts for Cyrillic and Greek. The halves stay useful for READ and txed64.
- **To settle**: the code for a cached glyph (**`$07 n`**, as `$06` is taken), the frame that brings them (**`g`**: number, 8 bytes, repeated; before the screen that
  uses them), and where the 8 x 8 glyphs come from (your chars14_mac's style, or a free font such as Unscii).
- TWWW will use the same glyphs, 63 of them ([DESIGN.md](DESIGN.md#custom-characters-planned)).

## Then

With answers to 1-9 and the two gaps I build the TCP door and a small client in Python that checks every byte it gets. The C64's side can be
written against it at the same time: `python3 wwwproxy.py` on port 6465, no Ultimate needed for the monitor transport.

**Only you can find out**: NETSPEED's figures on the user's U64. They decide the size of a read and whether packing is worth anything.

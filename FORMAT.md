# WWW pages for small computers, version 1 (draft)

A proxy fetches a web page, lays it out for a screen of so many columns and
rows, and sends it as rows of characters. The computer only shows them: no HTML,
no Unicode, no long addresses. The proxy knows nothing of any one computer;
all it needs to know is in the request. Made for `TWWW` (CP/M on the C128) and
`www64` (C64), and for whatever comes next.

All numbers are little-endian. Text is in the character set that was asked for.

## The request

Plain HTTP, GET, port 8064. Names are small letters, in any order, but `u` is
the last: **all that follows `u=` is the address**, as it is, not encoded.

    /page?w=80&h=23&u=                     the proxy's start page
    /page?w=80&h=23&n=0&m=30000&u=http://example.com/a?b=c&d=e
    /page?p=1a2b3c4d&n=12&m=30000          more of a page that was sent
    /go?p=1a2b3c4d&l=7&m=30000             follow its link 7
    /go?p=1a2b3c4d&l=9&v8=commodore+128    press its button 9, field 8 filled in
    /text?w=80&u=http://example.com/       plain text, to look at with anything

| Name | What it is | Without it |
| --- | --- | --- |
| `w`, `h` | columns and rows of a screen (20-250, 5-100) | 80, 23 |
| `s` | character set: `ascii`, `latin1`, `latin2`, `latin9`, `cp437`, `greek`, `cyrillic` | `ascii` |
| `n` | the first screen wanted, from 0 | the one with the row to go to |
| `m` | at most so many bytes; at least one screen is sent, whatever its size | 60000 |
| `r` | 1: fetch it again, not from the proxy's memory | 0 |
| `p` | a page's name, from its header | |
| `l` | the number of a link or button | |
| `vN` | what was typed in field N, `%xx` and `+` as in any form, in the set `s` | what the page has there |
| `u` | the address; `http://` can be left out. Empty: the proxy's start page | |

The page keeps its `w`, `h` and `s`: they are not repeated with `p`. The proxy
may forget a page; then the answer is an error page, and the address (it is in
the header) brings it back.

The HTTP status is always 200, so that simple clients get the text of an error;
only a path other than these three gives 404, and a request the proxy does not answer (DESIGN.md,
Safety) 403 or nothing.

**What to ask for**: `m` as large as the memory kept for screens. The answer has as many whole
screens as fit; ask for the rest with `p` and `n` when they are wanted. The largest a
single screen can be is 3 × w × h + h + 1540 bytes (80 × 23: 7083), and the header
534; text is far smaller, about 1 KB a screen.

## The answer

| Bytes | |
| --- | --- |
| 4 | `WWW1` |
| 1 | 0: a page; 1: an error, told in the page |
| 1, 1 | columns, rows of a screen |
| 2 | how many screens the page has, 1 at least |
| 2 | the number of the first one here |
| 1 | how many are here |
| 2 | the row to go to, from the page's top: where the link points, or where the main text begins (always the top of a screen), behind the menus; else 0 |
| 8 | the page's name for `p`: letters a-f and digits |
| 1, n | the title: length, text |
| 1, n | the address: length, text (cut at 255) |
| | the screens |

A screen:

| Bytes | |
| --- | --- |
| 2 | the length of all that follows for this screen |
| 1 | how many entries its table of places has |
| 6 each | the table |
| | the rows |

A **place** is something that can be chosen:

| Bytes | |
| --- | --- |
| 1, 1, 1 | row, column, width, from 0 |
| 1 | kind: 0 a link, 1 a field to type in, 2 a button. Bit 7: another part of a place that is in this table already (a link over two rows) |
| 2 | its number, for `l` and `vN` |

A field's text is what stands there in the row.

The **rows** are characters 20h-FFh, and codes:

| Code | Then | |
| --- | --- | --- |
| 00 | | the screen ends; rows not sent are empty |
| 01 | | the row ends |
| 02 | n, c | n times the character c |
| 03 | n | n spaces |
| 04 | s | from here on in style s |
| 05-0F | 1 byte | not used yet: skip both |
| 10-1F | n, n bytes | not used yet: skip them all |

Each row begins in style 0, so any row can be shown alone.

**Styles** say what the text is; what it looks like is the computer's business:

| | | | |
| --- | --- | --- | --- |
| 0 | text | 6 | program text, preformatted |
| 1 | link | 7 | quotation |
| 2 | first heading | 8 | line, frame |
| 3 | other heading | 9 | a picture's description |
| 4 | strong | 10 | field |
| 5 | emphasis | 11 | button |
| | | 12 | a note by the proxy |

The screens follow one another without overlap, so a client can also scroll
through them row by row.

## An example

    /page?w=40&h=10&u=http://example.com/

for a page with a heading, a line with a time in bold and a link, and a form. 155 bytes:

```
57 57 57 31  00  28 0A  01 00  00 00  01  00 00     WWW1, a page, 40 x 10, 1 screen, from 0, 1 here, row 0
63 39 35 34 33 38 61 35                             its name: c95438a5
05 "Tides"   13 "http://example.com/"               title, address
69 00                                               the screen: 105 bytes follow
03                                                  3 places:
   04 19 08  00  01 00                              row 4, column 25, 8 wide: a link, number 1
   06 06 08  01  02 00                              row 6, column 6, 8 wide: a field, number 2
   06 0F 06  02  03 00                              row 6, column 15, 6 wide: a button, number 3
"Tides" 01  01                                      text; an empty row
04 02 "Tide tables" 01  01                          the first heading
"High water at " 04 04 "14:20" 04 00 ". See " 04 01 "tomorrow" 04 00 "." 01  01
"Port: " 04 0A 03 08 " " 04 0B "[Show]" 00          the field is 8 spaces
```

`/go?p=c95438a5&l=1` follows the link; `/go?p=c95438a5&l=3&v2=Koper` presses the button
with the field filled in.

## Writing a client

- **Check every length against your buffer, and every row and column against the
  screen.** Do not trust the bytes, even from your own proxy.
- Show the first screen that is here and stay ready for keys while the others are asked for.
- For "back", keep the page's name and the row; if the proxy has forgotten it (byte 4 is 1),
  ask for the address again.
- A request that follows a link takes as long as the web site does; the proxy gives up after
  20 seconds, and may need 12 more to lay a heavy page out.
- `test_wwwproxy.py` has a decoder in some 40 lines.

## Rules for later versions

- A client looks at `WWW1`. What it can skip (the codes above, more styles, more
  kinds of places) may come without a new number: unknown styles are text, unknown
  kinds cannot be chosen.
- Thought of, not there yet: packing (only if measured to help), check boxes and
  lists to choose from, colours, pictures, addresses kept as bookmarks by the
  proxy.

## Privacy

The proxy sees all that is read and typed, so it is one's own, at home. It
does not take passwords: a page's password fields are not offered.

## The other door

A second way in, for computers with plain TCP (WWW64 on the C64 Ultimate, and video), is
planned: DESIGN.md. It has its own frames; nothing here changes.

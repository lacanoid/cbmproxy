# cbmproxy: how it works, and what comes next

What is **built** is marked so; the rest is planned. The [decisions](#decisions-to-take)
are the user's to take.

## One proxy for several computers

**WWW64 comes first** (the user, 2026-12-28): it may well have far more users than TWWW. Where
the two want different things, WWW64's needs decide; TWWW goes on working and gets what it can use.

| Browser | Computer | Its network | State |
| --- | --- | --- | --- |
| TWWW | C128, CP/M, VDC, 80 or 40 columns | WiC64: it does HTTP by itself, a request and its whole answer | built |
| WWW64 | C64, Ultimate, bitmap, 38 columns | the Ultimate: TCP, at most 894 bytes a read | designed: [WWW64.md](https://github.com/lacanoid/sonido64/blob/main/docs/WWW64.md) |
| KINO, a video player | C64, C128 | the same as WWW64 | designed by its own project; [below](#video) |

**What they share is the large part**: fetching, HTTPS, reading HTML, layout, characters,
safety. **What differs is small**: how a request arrives and how rows become bytes.

```
      TWWW --HTTP, port 8064-->  door 1 \                                     / WWW1 bytes
                                          guard > fetch > tree > layout > rows
WWW64, KINO --TCP, port 6465-->  door 2 /                                     \ WWW64 bytes
```

- **Two doors.** For the WiC64, HTTP is simplest: its firmware does all of it. For the
  Ultimate it is not: its TCP hands out small pieces, headers would have to be parsed, and
  an open connection lets it ask for the next screen while one is read.
- **Two encoders** over the same rows. A row is a list of cells, each a character, a style and the
  number of a link or field. WWW1 sends a table of places before the rows, as a mouse
  click looks up a place; WWW64 marks links within the row and counts them, for 1024 bytes a
  screen at most. An encoder is some 50 lines.
- **Neither has to follow the other.** WWW1 works today and stays; WWW64 is not built yet and
  may still take over WWW1's bytes if that turns out simpler on the C64.

## Inside (built)

| Part | In `cbmproxy.py` | |
| --- | --- | --- |
| characters | `Charset` | Unicode to a set, or to the nearest that it has |
| tree | `Tree`, `Node` | HTML as people write it: missing ends are put in, scripts and styles dropped |
| layout | `Layout` | the tree to rows of cells, w columns wide; one method a tag (`t_table`, `t_form`) |
| page | `Page` | the rows, the numbered places, where the main text begins; the encoder (`screen`, `answer`) |
| fetch | `connect`, `load`, `fetch`, `visit`, `submit` | HTTP and HTTPS, redirects, packed pages; always gives a page, if need be one that tells the error |
| memory | `Store` | the last 100 pages laid out, the longest unused dropped first |
| door 1 | `answer`, `Handler` | HTTP requests to calls |

- **The main text** is the smallest part of the page that holds most of its paragraphs, else what
  the page itself marks as `main`. All of the page stays there, so nothing is lost if the guess
  is wrong.
- **A page's name** comes from its address, size and set, so the same page asked for again
  has the same name. A page that came from a form has its fields in it, too.

## Safety

Built in 0.2; a test for each (`Safety` and `Callers` in `test_cbmproxy.py`).

- **Nothing inside the home** (`connect`, `inside`): this computer, private, link-local, multicast and reserved
  addresses, IPv4 and IPv6, also IPv4 wrapped in IPv6. This computer's own internet addresses too, and for
  IPv6 the /56 around it, as at home every computer has such an address. The name is looked
  up once, **all** its addresses are checked, and the connection goes to the one checked: at each redirect
  again. Only the ports 80 and 443. No other proxy from the environment is used, no `file:` or `ftp:`.
- **Only computers at home are answered** (`Server`): others are cut off before a word is read.
- **Not for web pages in a desktop browser** (`known`): one could give its own name our address and read our answers.
  So a request must be for an address, a name without a dot, or a local name.
- **Limits**: 4 MB before and after unpacking, 20 seconds for all of a fetch, 5 redirects, 2000 screens or 2 million
  characters, 100 pages or 8 million characters kept, 16 requests at once.
- **Layout in a process of its own** (`lay_out`): Python's HTML reader needs minutes for some pages of 4 MB. After 6
  seconds what is there is shown, after 12 the process is stopped; at most three run at once, on Linux
  with 1 GB each at most (macOS does not heed that limit; 840 MB was the most seen).

**Not covered**:

- A router that is reached at the home's own public IPv4 address from inside. The proxy cannot know that address.
- A router that passes the internet on to the proxy under its own address: such callers look like home. Do not forward its port.
- Looking up a name has no time limit but the system's own.
- An address in `allow` is open to every page's links, as that is what it says.

## Custom characters (planned)

A page has characters that no 8-bit set holds, all of Greek and Cyrillic in an ASCII page among them. The
proxy has room for fonts, the computer only for some glyphs: so **the proxy sends the 8 bytes of each glyph that
is needed**, and the text names it by a number. Both encoders take them from one part of the proxy: *character to 8 x 8 glyph*.

- **Door 2**: as WWW64 has it: a cache of 128 glyphs on the C64, the proxy keeps the same list, a glyph is sent once.
- **Door 1** has no session, so **each screen brings its own**. The request says how many the computer can show
  (`g=63`); without it nothing changes. Both codes are ones that WWW1's rules skip already:

  | Code | Then | |
  | --- | --- | --- |
  | 10 | length, then 9 bytes each: number, glyph | glyphs, before a screen's first row; at most 28 a code |
  | 05 | number | one cell with that glyph |

  The numbers are given for the whole page, the most frequent characters first, so a client may keep glyphs from
  screen to screen. What has no number becomes the nearest character, as now.
- **On the C128** (TWWW, colour mode) the VDC has places kept for programs, 60-7F and E0-FE of the second set: 63 glyphs. More:
  the first set's 80-FF, borrowed and put back at the end.
- **Fonts**: 8 x 8, their licences checked first (Unscii is one to look at). A computer that has its own shape for a
  letter keeps to its character set; glyphs are for the rest.

## Video

[KINO](#one-proxy-for-several-computers) is a format for streaming video to the C64 and C128, designed
in a project of its own (its KINO.md, draft 6, not published yet). It fits door 2 as it is:

- **The same frames**: length (2 bytes), type, sequence number, contents. Its chunks are types from $80;
  its requests are the letters `V` (play), `N` (room for so many bytes), `J` (jump), `X` (stop). WWW64
  uses `H G L S U / F R`. **All of these are reserved in door 2.** A frame's length is without its own 4 bytes.
- **The player says what it can do** (chips, memory, speed); the proxy starts KINO's encoder with
  that and passes its output on, never more than `N` allowed.
- **The proxy knows nothing about pictures.** The encoder is a program of its own and needs ffmpeg. If it is not
  there, only video is missing; the proxy still needs only Python.
- **A link to a video** in a page becomes a new kind of place in both formats. A browser
  that does not know it cannot choose it, which is what the formats' rules say already.
- **Not over HTTP**: the WiC64 fetches a whole answer, and nothing says yet how fast it is. TWWW will show such a
  link only as text. A player in CP/M is not planned; the C128's own mode has KINO.
- **The guard counts here, too**: ffmpeg can open addresses by itself, playlists too. So the
  proxy fetches, and ffmpeg gets only the bytes.

## In order

| Step | What |
| --- | --- |
| **1** | [safety](#safety): **built**. Publish it as 0.2 |
| **2** | **show it to WWW64's project** and settle what is open between the two: the encoder's bytes, [custom characters](#custom-characters-planned), the frame's length, the letters, which parts of its design the proxy has already |
| **3** | **door 2**: frames, sessions, `H G L S R`, WWW64's encoder, 38 columns. The program becomes parts in files of their own as this needs it. A test client on the computer, then the C64's transport in VICE, then a real Ultimate |
| **4** | the rest WWW64 has planned: find (`/`), a link's address (`U`), the article alone or all of the page, forms (`F`) with check boxes and lists |
| **5** | cookies in a session. TWWW gets check boxes, lists and cookies too, by additions that WWW1's rules allow |
| **6** | plain files through the proxy (`any address to bytes`), for downloads |
| **7** | [custom characters](#custom-characters-planned), both doors; pictures; packing if measurements ask for it |
| **8** | video, when KINO's encoder and player work from a file |

## Decisions to take

| | Question | Recommended |
| --- | --- | --- |
| 1 | Where it is published | **a repository of its own**, `lacanoid/cbmproxy`: three projects use it |
| 2 | Licence | **MIT**, as New CP/M's |
| 3 | Is it published before the guard is built | no: it is built now |
| 4 | Pages inside the home (router, NAS) | **refused**; single addresses can be allowed in the settings |
| 5 | One format for both browsers, or two | **two encoders, one layout**; WWW64's design stays as it is, WWW1 stays small |
| 6 | Passwords | **not through door 1**. Door 2 as WWW64 decides: asked each time, or never |
| 7 | Cookies | **later, in memory only**, gone when the proxy stops |
| 8 | Python or Node.js | **Python**: it is written, and needs no packages. A second one in Node.js only if somebody wants to run it where Python is not |
| 9 | Which search engine | **DuckDuckGo's plain page**, as now; it is one line in `start.html` |
| 10 | The computer it runs on | the user to say: any that is always on. It decides which start-up text is written first |
| 11 | Video in the proxy | **yes, step 8**, only through door 2, with KINO's own encoder |

**1 to 4 are decided as recommended** (the user, 2026-12-28); the others can wait for their steps.

## Not known yet

- The speed of a real WiC64 and of the Ultimate's network. TWWW was only tried in VICE.
- Whether DuckDuckGo's plain page goes on answering a program that is not a browser.
- Whether video through the Ultimate's network is fast enough: NETSPEED (sonido64) will tell.

## Screens that pictures could be made for

Not built; for when pages or video bring pictures. What each machine can show, in short; the whole tables are with those who own them.

| Machine | Good for pictures | More |
| --- | --- | --- |
| C128, 80 columns (VDC) | 640 x 200 or 320 x 200, two of 16 colours in each cell; 160 x 100 with any colour anywhere | [VDC modes, numbered](https://github.com/lacanoid/c128cpm22/blob/main/docs/VDCMODES.md) |
| C64, C128 (VIC) | WWW64's and KINO's own modes | those projects |

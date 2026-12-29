# Changelog

## Unreleased

- The proxy was called wwwproxy until now: it is **cbmproxy**, the program, its settings file
  (rename yours to `cbmproxy.ini`) and the repository.

## 0.2 (2026-12-28)

- **Nothing inside the home is fetched**: names are looked up once, each address is checked,
  and the connection goes to the one checked, also after a redirect. Exceptions: `allow`.
- **Only computers at home are answered**, and no web page in a desktop browser can use the proxy.
- **Limits**: 4 MB of a page also after unpacking, 20 seconds, 5 redirects, 2000 screens, 16
  requests at once. Of a longer page the beginning is shown.
- **A page is laid out in a process of its own** that is stopped after 12 seconds: pages made to be
  slow no longer block the proxy.
- `cbmproxy.ini` for settings.
- Fixed: a page whose main part was empty opened behind its end.
- MIT licence; files to start it with the computer (`start/`).

## 0.1 (2026-12-28)

- The first version: text, links, forms, tables, seven character sets, for TWWW.

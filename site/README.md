# site

The Via website: a home page that says what Via does for the person
reading it, shown on its example projects and on real runs of its
commands, and a page for each example project, written from the example's
own files. Plain HTML, 1 stylesheet, 3 small scripts, Motion, and
model-viewer for the 3D board, loaded only as the reader nears it. No
framework and no install step. Vercel deploys it. Its words follow the
website section of `ee-agent-kit/docs/STYLE.md`: plain headlines that say
what the reader gets, no slogans, and an example project, not a fixture
board, as the thing it shows.

The look follows the apparatus site
(<https://github.com/reagent-systems/apparatus>): paper and ink, 1 steel-blue
accent, Inter at weights 400 and 500, no borders. The drawings and the agents'
strip follow the text-to-cad site (<https://www.texttocad.dev>): ink on
dotted paper, a file's name under each drawing, blue for a dimension or a
bound and red for what a check caught. The commands use the system's
monospace face, so the first load carries 1 font file.

## Commands

Run each from the repository's root.

```sh
python3 -m http.server 8000 --directory site    # the site at http://localhost:8000
python3 site/examples.py                         # the example pages, from the examples' files
python3 site/examples.py --check                 # exit 1 when a page is not what the script writes
python3 site/examples.py --pictures              # also the examples' 3D pictures (numpy, Pillow)
python3 site/blog.py                             # the blog, from the posts in blog/
python3 site/blog.py --check                     # exit 1 when a blog page is not what the script writes
python3 site/forms.py                            # the feedback page
python3 site/forms.py --check                    # exit 1 when the feedback page is not what the script writes
python3 site/guide.py                            # the guide and its install pages for a Mac and for Windows
python3 site/guide.py --check                    # exit 1 when a page of the guide is not what the script writes
python3 site/made.py                             # the gallery, made.via.computer
python3 site/made.py --check                     # exit 1 when the gallery is not what the script writes
sh site/build.sh out https://example.org         # the files a host serves, in out/
make verify-www                                  # the site's gate: all of the above that checks, and the site's tests
```

A change whose every path is under `site/` runs `make verify-www` and none of
Via's own tests (the owner's word, 2026-11-28): the kit checks, shellcheck on
`build.sh`, each script above with `--check`, the build, and the tests
`verify/www.txt` names, each a test that reads the site's files or its
bookkeeping. The bookkeeping beside the site keeps it so: its change file
under `ee-agent-kit/changes/`, and `ee-agent-kit/STATUS.md`, `ROADMAP.md` and
`DEVLOG.md`. `make scope` calls such a change `site`, and CI runs its `site`
job in place of `fast`. 1 other path outside `site/` makes it `fast` or
`full`, as is a page whose shown `$ workcenter` run changed
(`ee-agent-kit/CI.md`, "The site's gate").

`site/build.sh OUT [ORIGIN [GALLERY]]` copies what the site serves into `OUT`.
`ORIGIN` is the address the site is served at. The canonical links, the Open
Graph tags and the 404 page's base need an absolute address, and the script
writes it into them. Without `ORIGIN` it leaves those lines out, so no
deploy ships a made-up address. `GALLERY` is the address the gallery,
`made.html`, is served at; its canonical link is `%MADE%`, left out without
it. The script refuses a folder that is not empty.

## What is where

| Path | Holds |
|---|---|
| `index.html` | The home page: the hero (the wordmark built as a board is, the owner's headline, the owner's line "Start by giving your agent the link!" over `via.computer` in a code block with its copy button, the install line under it, the card that leads to the 2 forms and the agents' strip), Herald, the boards, the checks, design as code, the architecture and getting started. `%ORIGIN%` marks each line that needs the site's address. `?theme=dark` and `?theme=light` ask for a theme; `?shot=diagram` shows the diagram alone, for a capture. The hero holds 2 cards (`.sticker`). The right one holds the blog's line "We're making Via better every day!" and 2 buttons, each with an icon and an arrow: a filled one to the subscribe form and an outlined one to the feedback page. The left one (`.sticker-guide`) holds "Here's how to use Via, step by step!" and 2 buttons: a filled one to the guide and an outlined one, the owner's "Ask us for help!", to the Discord server. Each wiggles every 5 s, 2.5 s apart, unless the reader asks for reduced motion, and stops under a pointer or the focus. From 1000 px the right card leans 20 degrees in the middle of the space right of the wordmark, beside the headline, where the owner asked for it, and the left card is its mirror at -20 degrees; their fonts (every size in them is in em) shrink to fit that space. Below 1000 px there is no such space, so they lie level under the buttons, one over the other, as wide as the text up to 26rem, at the owner's word. A capture hides them. |
| `examples.html`, `examples/<name>.html` | The list of examples, and 1 page for each. `examples.py` writes them; do not edit them by hand. |
| `examples/<name>/` | What an example's page shows: `board.svg`, the board drawn from its file for the explorer; `spin.webp`, the turntable's views side by side, where they show the whole of it; `top.png` and `bottom.png`, KiCad's renders with the backdrop taken out, at most 1100 px wide; `card.png`, the picture on its card (the assembly where there is one, or the render `CARD_FROM` in `examples.py` names), 760 px wide; all 3 in 256 colours; `pictures.json`, the render each came from and the turntable's frames. |
| `examples.py` | Writes the example pages. "The example pages" below says what it reads. |
| `blog.html`, `blog/<slug>.html`, `blog/feed.xml`, `blog/news.json` | The list of posts at `/blog`, 1 page for each post at `/blog/<slug>`, the posts' RSS feed, and the 6 newest posts for the news bar, with the owner's lines (`QUIPS` in `blog.py`) between them. `blog.py` writes them from the Markdown posts in the repository's `blog/`; do not edit them by hand. A post's page carries its share card and a BlogPosting record on the line `build.sh` fills with the site's address, and after the post the owner's message with the subscribe form, and the way back into the site: the start, the boards, the checks, and the posts before and after it. |
| `blog.py` | Writes the blog. "A new post" below says how. |
| `feedback.html` | The feedback page at `/feedback`. `forms.py` writes it; do not edit it by hand. |
| `forms.py` | Writes the feedback page, and gives `blog.py` the subscribe form. "The forms" below says where each form goes. |
| `guide.html`, `guide.py` | The guide at `/guide`: how to use Via, step by step, in plain English, from where Via runs to the files a board maker takes. `guide.py` writes it from the commands of the root README's "Quick start" and "Where it runs"; do not edit the page by hand. A test holds each `workcenter` command it shows to the tool's commands, and each path to the tree. |
| `guide/macos.html`, `guide/windows.html` | The install pages at `/guide/macos` and `/guide/windows`, at the owner's ask (2026-11-28): what a person needs first, the 1 command with its dry run, what it installs and where, what it asks before, the 3 checks of INSTALL.md's "Done when", what to do when a step fails, WSL2 on Windows, where each route stands, and README.md's prompt that hands the install to a coding agent. `guide.py` writes them from INSTALL.md (routes M, N, W and L, their commands, checks and state), README.md (the prompt, the Windows command), `install-macos.sh` and `install.ps1` (their folders) and `toolchain/desktop.json` (versions and sizes); it stops and names the line when 1 of those files no longer holds what it reads. The guide's first step and the home page's "Get started" link both. A test holds each command they show to a line of INSTALL.md, each installer flag to the installer's own, and each `workcenter` command to the tool's. A PowerShell line's prompt is `PS> `, which the copy button leaves out as it does `$ `. |
| `made.html`, `made.py`, `made.js` | Made with Via at <https://made.via.computer>, the start of roadmap item 18 at the owner's ask (2026-11-26), in Thingiverse's layout and the site's own colours and type, at the owner's word ("Go to thingiverse and copy their layout into our styling"): a full-width bar with the Via logo, a Community menu, a Categories menu, a Multi-board pill, an orange "Add your board" button, the search, "Get Via" and a round profile icon that opens Log In (once logged in, the person's picture and menu); a row of orders (Popular Boards, Fresh Boards, Most Parts, Most Layers, Biggest) with a layers dropdown and Filters; and a grid of 3 cards across, each a picture with a dot for each of its pictures, the name, its likes, a menu (its page, its story on via.computer, its files on GitHub, copy its link), its maker and its version and verdict. A card is listed when its example's gates say GREEN and leads to its page on `via.computer`. Under the grid, "Adding your board" says how a person adds a board and names the examples not listed yet. At the owner's word (2026-11-27, "This doesn't need to be on the website at all"), no page of the gallery says Via judged the files and nobody built the board, and the Order menu holds no notes, only the fabs. Each order and filter works on the facts each card carries in its `data-` attributes (likes, when it was added, parts, layers, area, boards, category; `made.js`); the likes, the account and the boards people added come from the API (`api/_made.js`). There are no ads and no file uploads, so none is drawn. A category is set by hand per example in `made.py`'s `CATEGORY`. `made.py` writes the page from what `site/examples.py` reads; do not edit it by hand. It loads its files from where it is served and links the rest of the site at `https://via.computer/` (`shell(..., home=..., header=...)` in `frame.py`). |
| `api/` | The 2 functions the forms post to, and `_forms.js`, their rules. |
| `package.json`, `package-lock.json` | The functions' only dependency, `@vercel/blob`, at 1 version. |
| `frame.py` | The head, header and footer every page `examples.py` and `blog.py` write shares: the menu (with the blog and Community, the Discord server at `discord.reagent-systems.com`), the footer (with the blog, the feedback page and Community, and the line "Made by Team Reagent for Builders" to `reagent-systems.com`), the theme before the first paint and the analytics' 2 script tags. |
| `404.html` | The page a host serves for an unknown path. |
| `site.css` | The look: the colour tokens for light and dark, the type scale, every component. `media/hero.html` takes its cards from it. |
| `site.js` | The theme button, the copy button, the forms (it sends a form and shows the answer in place), the news bar (the newest posts from `blog/news.json` run along the bottom of the screen, full width, at 60 px a second, and stop under a pointer or the focus; "Join the community" stays at the right, a blue button whose words glisten: an orange glint sweeps across the gray words every 3.5 s, and stands still for a reader who asks for reduced motion; an X at the left closes the bar, and it stays closed on every page until a newer post comes, by the newest post's address kept in the browser's `localStorage` as `news-closed`; a reader who asks for reduced motion scrolls the posts by hand; a page with `?shot=` shows no bar), and the agents' strip: it drifts sideways, rests under a pointer, a finger or the focus, and a mouse, a swipe or the arrow keys move it. |
| `effects.js` | The motion, with Motion: the hero's wordmark is built as a board is (sketched, its corners set, its copper laid, its traces run), the gates' drawings draw themselves, the logo draws itself, sections rise into view, runs type out, the example's copper sweeps in a layer at a time, and the board leans toward the pointer. 4 of its parts are labelled at a time, 2 to a side, while the board is on screen; every 3 seconds the sides take turns, and a side's older label gives way to its next part, a circuit at a time, which takes the label's number. Each label has a leader from its part: a diagonal, then a level run to the label. A side's 2 labels stand in the order of their parts down the board, the other way up where their leaders would cross; the label that stays slides to its place, its leader with it. Beside the board a label stands at most half the board's height: where its room ends, its text keeps the lines that fit and ends in an ellipsis, and the rows under it are left out, so a side's 2 labels fit and the board never moves. Stacked under the board on a narrow screen, each label is whole. A click on a part brings its label in at once. The head's script adds `motion` to `<html>` unless the reader asked for reduced motion or the page is a capture (`?shot=`); without Motion every element sits where it ends, and the labels still come in. It also loads the 3D board: when the renders' section comes within 600 px of the screen, it loads model-viewer and the meshopt decoder, then `showcase/herald.glb`, and shows the model over its picture once it has drawn. Until then, and if any of it fails, the picture stays. |
| `example.js` | An example page's turntable, which a drag or the arrow keys turn, and its board explorer: layers on and off, zoom and pan, a net followed, a part named; for an example of several boards, the boards' tabs (a click, or the arrow keys, Home and End) and each board's drawing loaded when its tab is first picked. |
| `agents.svg` | The marks of the 22 agents in the strip, 1 symbol each, drawn in the text colour. NeoAgent shows 4 times, at the owner's ask: after Gemini, OpenClaw, Hermes and Zed; a screen reader hears it once, since the other 3 are `aria-hidden`. "What is not ours" names where each comes from. |
| `vendor/` | Motion 14.6.0 (motion.dev), its UMD build from the npm package `motion`, with its MIT license, SHA256 `5cd165acfdf8e14ca5358c3d876142e5465419ee0d100bcf195da474cf8db2bf`. model-viewer 4.4.0 (modelviewer.dev), `dist/model-viewer-umd.min.js` from the npm package `@google/model-viewer`, with its Apache-2.0 license, SHA256 `d785423b1d046ea84a9f59ef6cf15f3077603e1bf938b01ced9b0240691884a2`. The meshopt decoder 1.2.0, `meshopt_decoder.cjs` from the npm package `meshoptimizer`, with its MIT license, SHA256 `fedf06f101ff2ba59d66335578230b7e8f5fac5057dee084be64c67444ac6c12`. |
| `logo.svg` | The Via wordmark: V, I and A as copper, a pad on each and traces between. Every page's header and footer, the hero, the closing section, `og.html` and `media/hero.html` draw it inline. |
| `showcase/` | The examples' pictures: Herald, the example the page shows, as a 3D model (`herald.glb`, 0.6 MB) with KiCad's render of its top as the model's picture until it loads (`herald-top.png`), its layers (`herald-layers.png`) and its supervised inputs from its schematic (`herald-schematic.png`); `rosetta-iso.png` and `wyvern-iso.png`, which the root README shows; and Agentcast's card (`agentcast.png`, from its repository's v0.5, its backdrop taken out by `key.py`). The other cards show `examples/<name>/card.png`. `draw_face.py` writes Herald's board drawing into `index.html` between `face:begin` and `face:end`, with the label of each part as JSON (`#herald-parts`). `datasheets.py` draws the first page of each part's datasheet into `datasheets/`, 160 px wide, for its label. `make_glb.mjs` writes `herald.glb`. |
| `favicon.svg` | The icon: the wordmark of `logo.svg`, centred in a square. It follows the system's colour scheme. |
| `favicon-32.png`, `apple-touch-icon.png` | The icon as PNG, for a browser that takes no SVG icon and for a phone's home screen. |
| `og.html` | The page the image below is a capture of. |
| `og.png` | The Open Graph image, 1280 x 640. Also the image for the repository's social preview. |
| `media/` | The pictures of the root `README.md`, with the page its first picture is a capture of. `media/README.md` shows each and the command that draws it. The site serves none of them: they show a fixture board, and the site shows Herald. |
| `fonts/` | Inter, the latin file, with its license. |
| `build.sh` | Makes the folder a host serves. It names `site.css`, `site.js`, `effects.js`, `example.js` and `made.js` with their checksum (`site.css?v=...`): the custom domain's cache keeps them 4 hours and asks again for each page, so a page and its stylesheet always come from 1 build. It names `og.png` with its checksum too: X and Discord keep a shared link's picture by its address for days, so a new picture is fetched anew. |
| `made/profile.html` | A person's profile at `made.via.computer/u/<id>`, at the owner's word ("there needs to be a profile page", 2026-11-27): their picture, name, GitHub login, when they joined and a line about them; how many boards they have listed, how many boards they like and how many likes their boards have; and the Boards and Likes tabs, each a grid of cards. 1 page for everyone, which `made.js` fills from `/api/made?do=profile`; the examples' cards wait in a `<template>` for the likes that name them. On their own profile a person sees each of their boards' state, edits their name and line, and opens "My boards". Every maker's name on a card leads to their profile, and the account menu has "My profile". |
| `made/<name>.html`, `made/board.html` | Each board's own page at `made.via.computer/b/<name>`, Thingiverse's page of a thing at the owner's word (2026-11-26): back, the maker, the name, and the Order menu where Thingiverse has its download button; the pictures with arrows and thumbnails; a like and a share button; the Details, Files and Checks tabs; more boards. `made.py` writes 1 page for each example; `board.html` is the 1 page of the boards people add, which `made.js` fills from `/api/made?do=board`. The Order menu names each fab as its own pages say it takes a board, read on 2026-11-26: OSH Park takes the `.kicad_pcb` as it is from a link, `https://oshpark.com/import?url=` and the board file's raw address on GitHub (docs.oshpark.com/tips+tricks/api/ and /design-tools/kicad/; OSH Park fills no zones, and every listed board file holds its fills, which a test holds); JLCPCB (`cart.jlcpcb.com/quote`) and PCBWay (`pcbway.com/QuickOrderOnline.aspx`) take a zip of the Gerbers on their own page, and the menu's Gerbers button shows once the check workflow has made the zip. Aisler gets no button: its pages did not say how it takes a board. |
| `api/_made.js`, `api/auth.js`, `api/made.js`, `api/_store.js`, `api/_examples.js` | Made with Via's accounts, likes and boards, at the owner's word ("im asking you already to implement it"). `/api/auth`: log in with Google, Microsoft or GitHub (`?do=login&with=google|microsoft|github`; each way in whose app id and secret the project holds, at the owner's word of 2026-11-27), a session cookie signed with a key made from the secrets, log out, and who is signed in and which ways in are offered. Google's and Microsoft's endpoints are those of their OpenID Connect discovery documents; only the name and picture are asked for, and the provider's token reads them once and is never kept. Each way in is its own account (`google-<sub>`, `microsoft-<sub>`, `github-<id>`). Anyone logged in likes boards; adding a board takes a GitHub login, and an admin is a GitHub login. `/api/made`: the listed boards and every like (`boards`), 1 board's page (`board`), a like (`like`), a person's boards (`mine`, `add`, `edit`, `check`, `remove`), an admin's review (`review`, the logins in `MADE_ADMINS`, `ThyFriendlyFox` by default), a person's profile (`profile`: anyone reads it; a POST edits the person's own name and line, up to 60 and 280 characters), a board's drawing (`picture`, with its own colours and a sandbox), its Gerbers (`file`), and the check workflow's `queue`, `result` and `upload`. A board is added from 1 of the person's own public repositories, by its link; nothing is uploaded. It is listed when its gates say GREEN and an admin has looked at it: its own code runs in its check, so its result is its word until someone looks. A like is 1 file for each board and person. Everything is kept in the Blob store `via-forms`, under `made/` (`_store.js`). `_examples.js` is written by `made.py`: the examples' ids and folders. |
| `middleware.js` | Vercel's Routing Middleware, on `/` and `/b/<name>`: at `made.via.computer`, `/` serves `/made`, and on any host `/b/<name>` serves an example's page (`/made/<name>`) or the page of a board someone added (`/made/board`), and `/u/<id>` a person's profile (`/made/profile`); every other request passes on. A rewrite in `vercel.json` cannot do it: Vercel serves a file before such a rewrite, so `/` served `index.html` there (2026-11-26). It uses `rewrite` and `next` from `@vercel/functions`, pinned in `package.json`. |
| `vercel.json` | The Vercel project's build command, output folder and headers, and the gallery's 2 host rules. `made.via.computer` serves the gallery and nothing else: `middleware.js` serves `/made` at its root, and every other page path there (a path with no dot, but `/_vercel/`) sends the reader to the same path on `https://via.computer` (302), but `/api/`, `/b/` and `/u/`; a file the gallery loads (its stylesheet, scripts, fonts and pictures) is served there as it is on `via.computer`. `via.computer/made` sends the reader to `https://made.via.computer/` (302). |

## The runs on the pages

Each run on a page is what the command printed in a checkout of this
repository. `tests/test_docs.py` runs each command again and compares: only
the seconds and the checkout's folder may differ. When a gate's output
changes, the test names the line, and the page gets the new text.

## The drawings of the checks

Each drawing on the home page shows a check catching a fault in a test
circuit from this repository, or in an example's first version, and names
its file under the drawing. A value it marks, such as 0.4216 V
or 15.9 kHz, is a number in that board's files, in `tests/boards/README.md`,
or in a run the page shows, to the places the drawing gives:
`tests/test_docs.py` holds each one to its source. An axis's tick is marked
`tick` and is not held.

## The example pages

An example is a folder `examples/<name>/` whose version folders hold a
README.md each; the newest version is the one shown. `examples.py` reads:

- From the newest README: the title (`# Herald v0.1: a fire alarm
  communicator` and `# Hush — board prototype v0.1` both give the name and
  the version; the line under the name is the title's words after its
  colon, else the introduction's first sentence), the first paragraph, the
  table under "What is hard about it" and the list under "What is open" or
  "Open items", 8 items at most.
- How it was built, oldest first: for each version, its `TIMELINE.md`'s
  `## <date> · <stage> · <title>` entries, else the newest README's "What
  changed in <version>: <title>" section, its first 2 paragraphs. A
  paragraph that starts with `Evidence:` is set small, and a fenced
  `workcenter gates` run is shown as it stands.
- The checks: the verdict and the 4 gates of that run in the newest
  version's `TIMELINE.md`, else of its `docs/gates.md`; a report on several
  boards gives each board's verdict.
- From the board (`*.kicad_pcb` in the version folder): the size of its
  outline, its copper layers, its parts, tracks and vias, and the drawing
  the explorer shows. An example of several boards in folders of their own
  (Lark, Signet) gets a drawing of each, `board-<folder>.svg`, and a tab for
  each over the explorer, in its gates report's order; a board's drawing
  loads when its tab is first picked, and its file and numbers stand over
  its layers.

To add an example: put its version folder under `examples/`, with its
README and its pictures in `docs/` (`workcenter render` writes them), and
a `TIMELINE.md` if its README has no "What changed" sections. Run
`python3 -B site/examples.py --pictures`, then add its card to the home
page (below). A host serves the page at `/examples/<name>`; its files sit
beside it in `examples/<name>/`, so a link from it reads the same with the
`.html` and without.

## The examples' pictures

Run each from the repository's root, with KiCad 10. Herald's drawing comes
from its design file and its routed board, and its parts' labels from the
design file, KiCad's library, its README and the report of its gates. Run
the gates first, then draw it again when any of them changes:

```sh
workcenter gates examples/fire-alarm-communicator/v0.1
python3 site/showcase/draw_face.py
python3 site/examples.py
```

The renders come from `workcenter render` on the example, in its `docs/`.
`python3 -B site/examples.py --pictures` takes KiCad's backdrop out of
them, crops and scales them, and lays the turntable's frames side by side.
An assembly's render (Signet round a finger), and the render of a board with
an opening of 25 mm² or more through its outline (Hush's ring), also has the
backdrop they enclose taken out (`--holes`), with the shadow round it; any
other board's render does not, since a metal lid mirrors the backdrop. A
turning render whose frames cut the thing off (Signet's, at the top and the
bottom) is left out, and the card's picture leads the page in its place.
A render the key cannot lift off its backdrop gives no card: every
whole-bulb render of Lark draws a clear housing and a fan behind it, and
left a pale outline of both. `CARD_FROM` in `examples.py` names the render
its card comes from instead, Lark's light disc.
Agentcast's card was keyed the same way,
once, from the render in its own repository (v0.5):

```sh
python3 site/showcase/key.py agentcast-render.png site/showcase/agentcast.png
```

A label shows the first page of its part's datasheet when that page is in
`showcase/datasheets/`, named by the first 12 hex digits of the SHA1 of
the datasheet's address. `datasheets.py` fetches each PDF the labels link
and draws its first page with Poppler's `pdftoppm`. It names on stderr each
it could not fetch: a maker that refuses a script, or an address that is
not a PDF. Draw the board once more after it, so the labels name the pages:

```sh
python3 site/showcase/datasheets.py
python3 site/showcase/draw_face.py
```

The 3D board is KiCad's VRML export of the routed board, turned into a GLB
by three.js in Chromium and compressed with gltf-transform. `make_glb.mjs`
runs the 3 steps and writes `showcase/herald.glb`, byte for byte the same
from the same board and bodies. It takes a folder of node modules with
three.js and gltf-transform, and KiCad's 3D bodies (`site/media/README.md`
says how to fetch them):

```sh
npm install --prefix /tmp/glb three@0.186.1 @gltf-transform/cli@4.5.1
KICAD10_3DMODEL_DIR=/tmp/kicad-packages3D node site/showcase/make_glb.mjs /tmp/glb/node_modules
```

The design-as-code section shows Herald's supervised inputs. KiCad exports
the schematic as SVG, librsvg draws it 8000 px wide, and FFmpeg crops the
inputs' block:

```sh
kicad-cli sch export svg examples/fire-alarm-communicator/v0.1/herald.kicad_sch -o /tmp/sch --exclude-drawing-sheet
rsvg-convert -w 8000 -b white /tmp/sch/herald.svg -o /tmp/sch/full.png
ffmpeg -i /tmp/sch/full.png -vf "crop=1600:1159:2920:3277" site/showcase/herald-schematic.png
```

Herald's renders come from `workcenter render` on the example
(`examples/fire-alarm-communicator/v0.1/README.md` names the command, and
`site/media/README.md` says how to fetch the parts' 3D bodies), cropped and
scaled with FFmpeg:

```sh
ffmpeg -i examples/fire-alarm-communicator/v0.1/docs/board-3d-top.png \
  -vf "crop=1228:780:170:100,scale=1200:762:flags=lanczos,format=rgb24" site/showcase/herald-top.png
ffmpeg -i examples/fire-alarm-communicator/v0.1/docs/layers.png \
  -vf "scale=1200:-2:flags=lanczos,format=rgb24" site/showcase/herald-layers.png
```

`og.html` shows Herald's board as the page draws it, from its file, on the page's own paper:
`draw_face.py` writes the drawing into `og.html` too, without the labels' data.

## A new example on the page

The section "More boards designed with Via" (`id="built"`) holds a card for
each finished example. To add one when it lands on `main`:

1. Write its page and pictures: `python3 -B site/examples.py --pictures`.
2. Add an `<a class="proj">` to the section. Its `href` is the example's
   page, `examples/<name>.html`. Its `<img>` is `examples/<name>/card.png`
   with the size the file has, and its text says what the board is, then
   its size, layers and parts.
3. Run `python3 -m pytest tests/test_docs.py`. It checks each picture's
   stated size against the file, each page against what `examples.py`
   writes, and each link of the built pages.

## A new post

A post is a Markdown file in the repository's `blog/`, named
`YYYY-MM-DD-<slug>.md`; the `blog-post` skill writes one from the devlog.
Its fields come first, between 2 `---` lines: `title`, `date` (the one in
its name) and `tags`, and, if it wants them, `description` (else its first
paragraph) and `image` (a PNG the site serves, as
`/examples/herald/card.png`, for its share card; else `og.png`). In the
post, a link that starts with `/` names a page of the site, and a link with
no scheme names a file in the repository, shown on GitHub. A picture alone
on its line is a file the site serves:
`![what it shows](/examples/herald/card.png "its caption")`; a post's own
picture goes in `site/blog/`, which `build.sh` copies. Then:

```sh
python3 site/blog.py
python3 -m pytest tests/test_docs.py
```

The script stops at a post whose link or picture names nothing. The docs
tests hold each page to what the script writes, and each built page's
links to the files `build.sh` copies.

## The images

Chromium draws the Open Graph image, so the type is Inter itself:

```sh
chromium --headless --hide-scrollbars --force-device-scale-factor=1 --window-size=1280,640 \
  --virtual-time-budget=4000 --screenshot=site/og.png "file://$PWD/site/og.html"
```

It holds the wordmark, the page's headline and Herald's board drawing.
Draw it again when `og.html`, the wordmark, the headline or the drawing changes.

made.via.computer's pages share `made-og.png`, drawn the same way from
`made-og.html`: the wordmark, the owner's tagline "Share PCB Designs!" and
4 of the boards' cards.

```sh
chromium --headless --hide-scrollbars --force-device-scale-factor=1 --window-size=1280,640 \
  --virtual-time-budget=4000 --screenshot=site/made-og.png "file://$PWD/site/made-og.html"
```

`favicon.svg` holds the paths of `logo.svg`. Copy them again when the
wordmark changes. librsvg draws the 2 PNG icons from `favicon.svg`:

```sh
rsvg-convert -w 32 -h 32 site/favicon.svg -o site/favicon-32.png
rsvg-convert -w 148 -h 148 --page-width 180 --page-height 180 --left 16 --top 16 -b '#fbfaf7' \
  site/favicon.svg -o site/apple-touch-icon.png
```

GitHub shows a repository's social preview from an image its owner uploads:
Settings, General, Social preview. `og.png` is that image.

## The forms

The blog's message has 2 links. The first "here" goes to the subscribe
form under the message. The second goes to the feedback page, `/feedback`.
Each form posts to a function in `api/`:

| Form | Function | Keeps | Fields |
|---|---|---|---|
| Subscribe, on `/blog` and after each post | `api/subscribe.js`, `POST /api/subscribe` | `subscribers/<SHA-256 of the address>.json`, 1 file for each address | `email` |
| Feedback, on `/feedback` | `api/feedback.js`, `POST /api/feedback` | `feedback/<time>-<8 characters>.json`, 1 file for each suggestion | `message`, `email` (optional) |

Each file holds the fields, the page of the form and the time. The files
are in the project's Blob store, `via-forms`, which is private: only the
members of the Vercel team can read it. To read the files, open the
project on Vercel, then Storage, `via-forms`, Browser.

Each submission also sends email, from `api/_email.js`, as reagent-expo
does: Gmail's SMTP with the account in `GMAIL_USER` and its app password
in `GMAIL_APP_PASSWORD`. The team is that account and each address in
`NOTIFY_TO`, separated by spaces or commas.

| Submission | Email |
|---|---|
| Feedback | To the team, with the message, the address if given (as Reply-To), the page and the time |
| A new subscriber | To the team, with the address, the page and the time; and "You're subscribed to Via" to the subscriber. The same address again sends nothing |
| A board added on made.via.computer | To the team, with the board's name, maker, repository folder and page |

The emails go after the answer, with `waitUntil`. A failed email goes to
the function's log and never fails the form, since the file is already
kept. With no `GMAIL_USER` or `GMAIL_APP_PASSWORD`, nothing is sent.

`api/_forms.js` holds the rules of both functions. A form that fills the
hidden field `website` is dropped, because a person does not see that
field. A form posted from a page of another site gets 403. `site.js`
sends a form and shows the answer in place. Without `site.js`, the
browser posts the form, and the function sends the reader back to the
page's thank-you line. On the feedback page the thank-you line takes the
heading's place and size, and the heading and the form go, both ways
(the owner's word, 2026-11-19). `forms.py` writes the forms with the
field names that `_forms.js` reads.

`package.json` pins the functions' dependencies, `@vercel/blob`,
`@vercel/functions` and `nodemailer`, and `package-lock.json` locks them. Vercel installs it and builds `api/` from
the project's folder. `build.sh` does not copy `api/`.
`tests/test_forms.py` runs the rules in Node with a store of its own.

## Deploys

The Vercel project is `via`, and production is <https://via.computer>. Its Root
Directory is `site`. `vercel.json` runs `build.sh` with the address
`https://via.computer` and serves `dist/`. It names the address itself:
Vercel's `VERCEL_PROJECT_PRODUCTION_URL` kept the older domain after
`via.computer` was added (M205). A push to `main` deploys
production, and a push to any other branch a preview. The project skips
a push that leaves `site/` unchanged. The Blob store `via-forms` is
connected to the project. It gives the functions 1 variable,
`BLOB_READ_WRITE_TOKEN`, in production, preview and development.
`GMAIL_USER`, `GMAIL_APP_PASSWORD` and `NOTIFY_TO` are set in production
only, so a preview sends no email.

Vercel's Web Analytics is on. Each page a reader opens queues its events
in `window.va` and loads `/_vercel/insights/script.js`, an address the
Vercel project answers and no file here holds. `site/examples.py` writes
those lines into the pages it writes; `index.html` and `404.html` hold
them by hand. On any other host the script is a 404 and the page works
without it.

Each other address sends the reader to `via.computer`. A redirect from
Cloudflare adds `ref=` with the address it came from, so the analytics
count each one.

| Address | Answers | From |
|---|---|---|
| `www.via.computer` | 308 to `https://via.computer/` | Vercel |
| `via.reagent-systems.com` | 301 to the same path on `via.computer`, with `?ref=reagent-systems` | Cloudflare |
| `viapcb.dev`, `www.viapcb.dev` | 302 to `https://via.computer/?ref=viapcb` | Cloudflare |
| `circuitboards.dev`, `www.circuitboards.dev` | 302 to `https://via.computer/?ref=circuitboards` | Cloudflare |
| `texttopcb.com`, `www.texttopcb.com` | 302 to `https://via.computer/?ref=texttopcb` | Cloudflare |
| `via-kappa-five.vercel.app` | the site, with its canonical link on `via.computer` | Vercel |

The gallery has an address of its own, `made.via.computer`, added to the
Vercel project on 2026-11-26. Cloudflare holds a CNAME record `made` to
Vercel's target for the project, not proxied, as the apex's records are.
That address is only the gallery: the project serves the gallery's page
at its root and each board's page at `/b/<name>` (`middleware.js`), sends
every other page path to the same path on `via.computer`, and serves only
the files the gallery loads and its API. A preview serves the gallery at
`/made` and the board pages at `/b/<name>`.

Logging in needs an app at each provider whose redirect (callback)
address is `https://made.via.computer/api/auth`, and its client id and
secret in the project's variables: a Google OAuth client of the "Web
application" kind (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`), a Microsoft
Entra app registration for "any organizational directory and personal
Microsoft accounts" with a Web redirect (`MICROSOFT_CLIENT_ID`,
`MICROSOFT_CLIENT_SECRET`), and a GitHub OAuth app (`GITHUB_CLIENT_ID`,
`GITHUB_CLIENT_SECRET`). The dialog offers only the ways in that have both;
with none, the page shows no Log In and `/api/auth?do=login` answers 503.
The session's key is made from every secret, so adding or removing a way
in logs everyone out once. `MADE_ADMINS` names the GitHub logins that
review boards, `ThyFriendlyFox` when it is not set.
`.github/workflows/made-check.yml` checks the boards people add and makes
every board's Gerbers (`ee-agent-kit/CI.md`).

Vercel makes a new project's first deployment its production deployment,
whatever branch it comes from. That is how this site went live from a
branch on 2026-11-11.

Any static host can serve the folder `build.sh` writes. For GitHub Pages,
give it the Pages address: `sh site/build.sh out https://<owner>.github.io/via`.
The forms need the functions in `api/`, so on another host they do not
send.

## What is not ours

| File | From | License |
|---|---|---|
| `fonts/inter-latin-wght-normal.woff2` | Inter, the latin subset of the variable font, from the npm package `@fontsource-variable/inter` 5.3.0 | SIL Open Font License 1.1, in `fonts/LICENSE` |
| The GitHub mark in the pages | Primer Octicons | MIT, © GitHub, Inc. |
| `vendor/motion-14.6.0.js` | Motion 14.6.0, the npm package `motion` | MIT, © Motion B.V., in `vendor/MOTION-LICENSE.md` |
| `vendor/model-viewer-4.4.0.min.js` | model-viewer 4.4.0, the npm package `@google/model-viewer`, which bundles three.js | Apache-2.0, © Google LLC, in `vendor/MODEL-VIEWER-LICENSE` |
| `vendor/meshopt_decoder-1.2.0.js` | The meshopt decoder of meshoptimizer 1.2.0, the npm package `meshoptimizer` | MIT, © Arseny Kapoulkine, in `vendor/MESHOPTIMIZER-LICENSE.md` |
| The parts' bodies in `showcase/herald.glb` | KiCad's 3D library, and Herald's own bodies in its `models/` | CC-BY-SA 4.0 with KiCad's exception for a design's output, for KiCad's library |
| `showcase/datasheets/*.png` | The first page of each part's datasheet, from its maker, linked from its label | © each maker; shown small, beside a link to the maker's PDF |
| `agents.svg`: 18 marks | Lobe Icons, the npm package `@lobehub/icons-static-svg` 1.102.0: Claude Code, Codex, Cursor, Gemini, Grok, GitHub Copilot, Windsurf, Cline, AMP, Antigravity, OpenClaw, Goose, Kilo, Kiro CLI, Hermes (Nous Research's mark), OpenCode, Roo, Trae | MIT, © LobeHub |
| `agents.svg`: Zed | Simple Icons, the npm package `simple-icons` 16.37.0 | CC0 1.0 |
| `agents.svg`: VS Code | Codicons, the npm package `@vscode/codicons` 0.0.46-24 | CC BY 4.0, © Microsoft Corporation |
| `agents.svg`: Droid | text-to-cad, `apps/docs/public/agents/droid.svg` (<https://github.com/earthtojake/text-to-cad>) | MIT, © Thompson Labs LLC |
| `agents.svg`: NeoAgent | NeoAgent's mark, `NeoAgent-logo-bw.svg`, given by the owner on 2026-11-20; drawn in the text colour, its black tile left out | Used as the owner gave it |

Each agent's mark is its maker's trademark. The strip names the agents Via
works with; no maker endorses Via.

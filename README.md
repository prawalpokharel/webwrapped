# webwrapped

**Your year on the internet, made from your own browser history. It never leaves your laptop.**

No account, no upload, no tracking. webwrapped cannot connect to the internet at all: it reads the history your browsers already keep on your computer and turns it into a story you can flip through, plus cards sized for Instagram.

```bash
pipx install git+https://github.com/prawalpokharel/webwrapped
```

```bash
webwrapped
```

![webwrapped --demo typed in a terminal, then three slides of the story](docs/demo.gif)

The recording uses `webwrapped --demo`, which runs on made-up history.

Never used a terminal? See [Step by step for beginners](#step-by-step-for-beginners).

## What you get

One command finds your browsers, then:

- opens **`story.html`**, a full-screen story you tap through, and
- saves **1080x1920 PNG cards** ready to post, one per slide.

| Slide | What it shows |
| --- | --- |
| Your year | Pages opened, sites visited, days online |
| Top sites | Your five most visited well-known sites, then "and N other sites" |
| Busiest day | The day you opened the most pages, and your peak hour |
| Latest night | The latest an evening of browsing ran on |
| Longest rabbit hole | The most pages you opened in one sitting |
| Most revisited page | How many times you went back to one page |
| Internet personality | A label such as "Midnight Binge-Watcher" |
| Recap | One card with the highlights |
| You kept asking | Your most repeated searches. Only with `--searches`. |

[What each number means](#what-each-number-means) has the exact rules.

Want to see it before using your own history? This uses made-up data:

```bash
webwrapped --demo
```

## The privacy promise

- **Nothing is sent anywhere.** The program has no code that talks to the internet. The test suite blocks all network access and the full run still passes.
- **The story file is sealed.** `story.html` loads no fonts, scripts or images from the web, and it tells your browser to refuse any connection.
- **Only a short list of well-known sites is named.** A site appears by name only when it is on a bundled, hand-checked list of about 270 household names: big search, video, music, social, shopping, news, reference, developer and productivity sites such as `youtube.com` or `wikipedia.org`. Popular is not enough to be on it. Every other site is still counted, and the card says "and 37 other sites".
- **Private addresses are never named.** This covers `localhost`, IP addresses, home router and office network names such as `fritz.box` or `jira.corp.example.internal`, and personal pages on shared platforms such as `yourname.github.io` or `your-shop.myshopify.com`. No option turns this off.
- **Whole categories are kept off the list.** Health and mental health, hospitals, insurers, banks and finance, tax and government, jobs and recruiting, legal, religion, politics and partisan media, gambling, dating, adult, piracy, file hosts, pastebins, link shorteners, obituaries, immigration and exams, and universities. Sites in these categories are counted in your totals and not named, however big they are. A test checks every entry on the list against the block-list and a list of sensitive words. You can read the list in [well_known_sites.txt](src/webwrapped/data/well_known_sites.txt).
- **Cards show sites and counts only.** A card says `youtube.com` and a number. Full web addresses and page titles are never shown, and page titles are not read at all.
- **Searches are off by default.** Searches can be personal, so the searches slide only appears when you ask for it with `--searches`.
- **Your history is only read.** webwrapped works on a temporary copy of each history file and deletes the copy when it is done.
- **Only its own files are replaced.** webwrapped keeps a small record, `.webwrapped-files.json`, of the story and cards it wrote in a folder, with a checksum for each. On the next run it deletes a file only when it is in that record and unchanged, so a card for something you hide does not stay behind. It refuses to overwrite a `story.html` or card that it did not write or that was changed since.
- **You decide what is shared.** Nothing is posted for you.

### What this does not protect

**Open the story and look at every card before you share anything.**

- The default cards can name mainstream social, news, shopping and AI-assistant sites, such as `reddit.com`, `nytimes.com` or `chatgpt.com`. Which of those you use, and how much, says something about you. `--hide` removes any of them.
- The counts and times are real. A card can show that you were online at 3 am or opened 900 pages in one day.
- The sensitive-site lists are large and still incomplete. They matter most when you use `--show-all`.
- Searches are your own words, and they can contain names of people, places and employers that no filter can recognise. With `--searches`, read that slide before you share it.

To remove a site, run it again with `--hide`:

```bash
webwrapped --hide example.com
```

`--hide` accepts what people naturally type: `github.com`, `github`, `https://github.com/login` and `localhost:3000` all work. A bare word hides every address that has it as one of its parts, so `--hide github` also hides `gist.github.com`. A word of four letters or more also matches inside a site name. The site leaves every slide. Searches that mention it are dropped too, including a search for `gist.github.com raw`. If a `--hide` value matches nothing in your history, webwrapped says so, in case of a typo.

### Naming more sites with `--show-all`

```bash
webwrapped --show-all
```

`--show-all` names every public site, including small and local ones that are on no list. Private addresses, personal pages on shared platforms and sensitive sites are still hidden. **It will name sensitive sites that the block-list does not know**, such as partisan news sites, a local clinic or a support group. The block-list is a best effort: webwrapped ships about 43,000 adult and gambling sites, several hundred hand-picked sites in the other categories, a rule for official addresses such as `.gov`, and word rules for site names such as "bank", "clinic" or "jobs". A small or local sensitive site can slip through, and so can one in a language the rules do not know. webwrapped prints a warning when you use this option.

### Searches

Searches are off unless you ask for them, and webwrapped prints a warning when the slide is made. **A search can contain a person's name, a place or an employer, and no filter can recognise those. Read the searches card before you share it.**

When you turn on `--searches`, these are left out:

- searches that use a sensitive word (health, money, legal, adult, gambling, dating, jobs, religion, politics),
- searches that name a hidden site or brand, such as "chase login" or "linkedin jane doe",
- searches with a web address that is not on the well-known list, such as an office wiki or a personal page,
- searches with an account or company name in front of a listed site (`someone.tumblr.com`, `acme.slack.com`), anything after a slash (`x.com/someone`), or an IP address,
- searches with a social site next to what is probably a name, such as "facebook john smith",
- searches with an email address, a phone number, or four or more digits in a row,
- searches with words such as "password", "pin", "code", "login" or "salary".

These rules lean towards leaving things out, so a harmless search such as "best phone 2025" is dropped too. The same search repeated within one hour of the last time it was counted counts once, so paging through results does not inflate it. Invisible characters that change the direction of text are removed.

## Options

```bash
webwrapped --year 2025
```

```bash
webwrapped --hide example.com --hide another-site.com
```

| Option | What it does |
| --- | --- |
| `--year 2025` | Review a different year. `--year all` uses everything. |
| `--hide site.com` | Leave a site out of every slide, with searches that name it. Repeat for more. |
| `--searches` | Add the searches slide. Off by default. |
| `--show-all` | Name every public site, including ones that are not well known. |
| `--show-sensitive` | Turn off the hiding of sensitive sites and searches. To name a sensitive site, use it together with `--show-all`. |
| `--browser safari` | Read one browser only. Repeat it for more. |
| `--out folder` | Save somewhere else. The default is `webwrapped-YEAR` in the current folder. |
| `--home folder` | Look for browser folders under another folder, such as a backup of your home folder. |
| `--no-cards` | Skip the PNG cards. |
| `--no-open` | Do not open the story when done. |
| `--demo` | Use made-up history. |

## What each number means

- **Pages opened.** One for each page you opened in a tab on this computer. Left out: pages loaded inside frames of another page, reloads of the same page, Firefox downloads, the in-between hops of a redirect, pages that failed to load in Safari, and visits that Chrome sync or iCloud copied over from your phone or another computer. Firefox does not mark which visits came from sync, so synced Firefox visits are counted.
- **Sites.** Addresses are grouped by their registered name, so `mail.google.com` and `docs.google.com` are both `google.com`.
- **Days online.** Days with at least one page opened.
- **Busiest day and peak hour.** The calendar day and the hour of the day with the most pages opened, in your computer's time zone.
- **Latest night.** An evening is a run of browsing that starts between 6 pm and 3 am with no break longer than 90 minutes. The slide shows the latest time such a run reached, up to 5 am. Getting up at 4:40 am and opening a page starts a new day and does not count. The "after midnight" number is pages opened between midnight and 5 am as part of those runs.
- **Longest rabbit hole.** A sitting is a run of pages with no break longer than 30 minutes. The slide shows the sitting with the most pages, and its length from first page to last. It names the site most of those pages were on only when that site may be named. Otherwise it says "mostly on one other site".
- **Most revisited page.** The single page address you opened most often. Only its count and, when well known, its site are shown.
- **Searches.** Searches on Google, Bing, DuckDuckGo, Yahoo, YouTube, Brave, Ecosia, Startpage, Kagi, Yandex and Baidu, counted as described above.
- **Internet personality.** Picked from which kinds of site you opened most and when. Sensitive categories are never used for it.

## Which browsers work

| | macOS | Windows | Linux |
| --- | --- | --- | --- |
| Chrome | yes | yes | yes |
| Edge | yes | yes | yes |
| Firefox | yes | yes | yes |
| Brave | yes | yes | yes |
| Arc | yes | | |
| Safari | yes | | |

Every profile in each browser is included. Private and incognito windows are never saved by the browser, so they are never in the story.

### Safari on a Mac

macOS protects Safari's history. If webwrapped says Safari is blocked:

1. Open **System Settings > Privacy & Security > Full Disk Access**.
2. Switch on your terminal app (Terminal, iTerm or the one you use).
3. Quit the terminal app, open it again, and run `webwrapped` once more.

Your other browsers are still read while Safari is blocked.

### How far back it goes

webwrapped can only show what your browser has kept. Chrome, Edge, Brave and Arc keep about 90 days of history. Safari keeps a year unless you changed the setting. Firefox usually keeps much more. The first slide shows how many days were found.

## Installing

You need Python 3.9 or newer. [pipx](https://pipx.pypa.io) installs command-line programs in one line. This line also needs [git](https://git-scm.com):

```bash
pipx install git+https://github.com/prawalpokharel/webwrapped
```

With [uv](https://docs.astral.sh/uv/) you can run it without installing:

```bash
uvx --from git+https://github.com/prawalpokharel/webwrapped webwrapped
```

From a downloaded copy of this folder:

```bash
pipx install .
```

### Step by step for beginners

You do not need pipx or git for this route.

**On a Mac**

1. Install Python from [python.org/downloads](https://www.python.org/downloads/). Open the downloaded file and click through the installer.
2. Open the **Terminal** app. Press Command and Space, type `Terminal`, press Return.
3. Paste this line and press Return. It downloads webwrapped:

```bash
python3 -m pip install https://github.com/prawalpokharel/webwrapped/archive/refs/heads/main.zip
```

4. Paste this line and press Return. Your story opens in your browser:

```bash
python3 -m webwrapped
```

**On Windows**

1. Install Python from [python.org/downloads](https://www.python.org/downloads/). On the first screen of the installer, tick **Add python.exe to PATH**.
2. Open the Start menu, type `PowerShell`, press Enter.
3. Paste this line and press Enter:

```bash
py -m pip install https://github.com/prawalpokharel/webwrapped/archive/refs/heads/main.zip
```

4. Paste this line and press Enter:

```bash
py -m webwrapped
```

The story and cards are saved in a folder called `webwrapped-YEAR`. The last lines in the window tell you exactly where. To try it with made-up history first, add `--demo` to the last line.

## If something goes wrong

| Message | What to do |
| --- | --- |
| "No browser history was found" | Try `webwrapped --demo` to check the install. Then check that you use one of the browsers above. |
| "macOS is keeping Safari's history private" | Follow the Safari steps above. |
| "would not let webwrapped copy the history file" | Close that browser completely and run it again. |
| "None of the browser history files could be read" | Close your browsers and run it again. The message names each file that failed. |
| "No browsing history was found for 2023" | Your browser has not kept that year. The message lists the years you can use. |
| "already has files that webwrapped did not put there" | The output folder has a `story.html` or card from somewhere else, or one you changed. Move it, or pick another folder with `--out`. |
| "not enough free disk space" | Free up space about the size of your history file and run it again. |
| "command not found: webwrapped" | Use `python3 -m webwrapped` (Mac) or `py -m webwrapped` (Windows). |

### Known limits

- Cards draw Chinese, Japanese, Korean, Cyrillic, Thai and emoji with fonts already on your computer. Hebrew and Arabic are drawn right to left. Arabic letters are not joined, and Indic scripts such as Hindi appear as separate letters on the PNG cards, because joined letter shapes are not supported there. The HTML story shows every script correctly.
- A damaged row in a history file is skipped. When a file is damaged part-way through, the visits read before the damaged part are kept and webwrapped tells you how many. A file that cannot be read at all is skipped with a note, and your other browsers are still read.
- A very large history takes a little time. One million visits took about 11 seconds on a laptop. webwrapped shows progress while it reads, and it needs free disk space equal to the size of the history file for its temporary copy.
- If the program is killed while it runs, a temporary copy can be left in your system's temporary folder. The next run deletes copies older than one hour.

## How it works

1. Looks for history files in the standard folders for each browser.
2. Copies each file to a temporary folder, because a running browser locks the original.
3. Reads the visits for the year you asked for and converts each browser's own date format to your local time.
4. Groups pages by site, counts them and builds the slides.
5. Deletes the story and cards it wrote earlier in the output folder, writes the new ones, then deletes the temporary copies.

The site categories behind the personality label and the privacy lists are in [src/webwrapped/domains.py](src/webwrapped/domains.py). Additions are welcome.

## Development

An editable install needs pip 21.3 or newer. The pip that comes with Python on macOS is older, so update it first:

```bash
python3 -m pip install --upgrade pip
```

```bash
python3 -m pip install -e ".[test]"
```

```bash
pytest
```

The tests build make-believe history files in each browser's database layout. Some use the writer in `src/webwrapped/demo.py`. Others start from the table definitions in `tests/fixtures`, which follow the browsers' own layouts and contain no rows. No real history is used.

## Licence and credits

webwrapped's own code is MIT. See [LICENSE](LICENSE).

Two data files from other projects are bundled:

- The [Public Suffix List](https://publicsuffix.org/) from Mozilla, under the Mozilla Public License 2.0, unchanged. It is used to tell which part of an address is the site, and which addresses are personal pages on a shared platform. File: `src/webwrapped/data/public_suffix_list.dat`.
- Adult and gambling site names from [Sinfonietta/hostfiles](https://github.com/Sinfonietta/hostfiles), copyright (c) 2016 Sinfonietta, under the MIT licence. The names were extracted from its host files. That project does not say where its own entries were gathered from. File: `src/webwrapped/data/sensitive_domains.txt.gz`, built by `tools/build_sensitive_list.py`. Licence text: `src/webwrapped/data/LICENSE-hostfiles.txt`.

The list of well-known sites in `src/webwrapped/data/well_known_sites.txt` is written by hand for this project and is MIT like the code.

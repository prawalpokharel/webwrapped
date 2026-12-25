"""Domain helpers: registered domains, categories and the privacy lists.

Everything here is read from files bundled with the package. Nothing is
downloaded. By default a site is named only when it is on the short,
hand-checked list in data/well_known_sites.txt. The block-lists are a second
layer. They are large but can never be complete, and the README says so.
"""

from __future__ import annotations

import gzip
import ipaddress
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

_DATA = Path(__file__).parent / "data"

# ---------------------------------------------------------------------------
# Registered domains, from the bundled Public Suffix List
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _suffix_rules() -> tuple[frozenset, frozenset, frozenset, frozenset]:
    """Return (exact rules, parents of wildcard rules, exception rules, private rules).

    The last set holds every rule from the list's "private" half: names such as
    github.io or myshopify.com, where the part in front is chosen by a user.
    """
    exact, wildcard, exception, private = set(), set(), set(), set()
    in_private = False
    text = (_DATA / "public_suffix_list.dat").read_text(encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("//"):
            if "===BEGIN PRIVATE DOMAINS===" in line:
                in_private = True
            continue
        rule = line.split(None, 1)[0] if line.strip() else ""
        if not rule:
            continue
        forms = [rule.lower()]
        if not rule.isascii():
            try:
                forms.append(rule.lower().encode("idna").decode("ascii"))
            except UnicodeError:
                pass
        for form in forms:
            if form.startswith("!"):
                name = form[1:]
                exception.add(name)
            elif form.startswith("*."):
                name = form[2:]
                wildcard.add(name)
            else:
                name = form
                exact.add(name)
            if in_private:
                private.add(name)
    return frozenset(exact), frozenset(wildcard), frozenset(exception), frozenset(private)


def _clean_host(host: str) -> str:
    return host.strip().strip(".").lower()


# Kinds of host, as far as naming them on a card goes.
PUBLIC = "public"  # an ordinary site under a public ending such as .com or .co.uk
USER_NAMED = "user-named"  # under a platform ending such as github.io: names a person
LOCAL = "local"  # an IP address, a one-word host, or an ending that is not public

# Endings used by home routers, office networks and private overlays. Some of
# them are real public endings too (.box, .onion), so they are checked before
# the suffix list. A host under any of these is never named.
_LOCAL_SUFFIXES = frozenset(
    """
local localdomain localhost lan home internal intranet private corp test invalid
example arpa home.arpa onion i2p wpad domain workgroup dhcp router gateway modem
fritz.box easy.box speedport.ip attlocal.net mshome.net myfritz.net
tplinkwifi.net tplinkmodem.net tplinkrepeater.net routerlogin.net
routerlogin.com orbilogin.com orbilogin.net mywifiext.net myrouter.local
dlinkrouter.local asusrouter.com miwifi.com
""".split()
)


@lru_cache(maxsize=50_000)
def _split_host(host: str) -> tuple[str, str]:
    """Return (registered domain, kind of host)."""
    host = _clean_host(host)
    if not host or host.startswith("[") or ":" in host:
        return host, LOCAL
    try:
        ipaddress.ip_address(host)
        return host, LOCAL
    except ValueError:
        pass
    labels = host.split(".")
    if len(labels) == 1:
        return host, LOCAL
    for start in range(len(labels)):
        if ".".join(labels[start:]) in _LOCAL_SUFFIXES:
            return host, LOCAL
    exact, wildcard, exception, private = _suffix_rules()
    suffix_length = 1  # an unknown ending counts as a one-label suffix
    kind = LOCAL  # until a rule from the list matches
    for start in range(len(labels)):
        candidate = ".".join(labels[start:])
        if candidate in exception:
            suffix_length = len(labels) - start - 1
            kind = USER_NAMED if candidate in private else PUBLIC
            break
        if candidate in exact:
            suffix_length = len(labels) - start
            kind = USER_NAMED if candidate in private else PUBLIC
            break
        parent = ".".join(labels[start + 1:])
        if start + 1 < len(labels) and parent in wildcard:
            suffix_length = len(labels) - start
            kind = USER_NAMED if parent in private else PUBLIC
            break
    if len(labels) <= suffix_length:
        return host, LOCAL  # the host is itself an ending, not a site
    return ".".join(labels[-(suffix_length + 1):]), kind


def registered_domain(host: str) -> str:
    """Return the site a host belongs to, e.g. ``m.news.bbc.co.uk`` -> ``bbc.co.uk``."""
    return _split_host(host)[0]


def host_kind(host: str) -> str:
    """Return PUBLIC, USER_NAMED or LOCAL for a host."""
    return _split_host(host)[1]


def never_named(host: str) -> bool:
    """True for hosts that must not be named under any setting.

    These are IP addresses, localhost and other one-word hosts, hosts under an
    ending that is not public (such as .internal or .local), and names under a
    user-content platform (such as someone.github.io or a storage bucket).
    """
    return host_kind(host) != PUBLIC


@lru_cache(maxsize=1)
def well_known_sites() -> frozenset:
    """Registered domains that may be named on a card by default."""
    names = set()
    try:
        text = (_DATA / "well_known_sites.txt").read_text(encoding="ascii")
    except OSError:
        return frozenset()
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            names.add(line)
    return frozenset(names)


def can_name(host: str, show_all: bool = False) -> bool:
    """True when the site of this host may be named. Sensitive sites are checked elsewhere."""
    if never_named(host):
        return False
    return show_all or registered_domain(host) in well_known_sites()


def _parents(host: str) -> list[str]:
    """``a.b.c`` -> ``["a.b.c", "b.c", "c"]``."""
    labels = host.split(".")
    return [".".join(labels[start:]) for start in range(len(labels))]


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------

SENSITIVE_CATEGORIES = (
    "adult", "health", "banking", "dating", "gambling",
    "jobs", "religion", "politics", "legal", "immigration", "lgbtq",
    "government", "private",
)

# Parts of an address that mark an official site, such as irs.gov or
# service.gov.uk. Which office someone deals with is their own business.
_OFFICIAL_LABELS = frozenset({"gov", "gouv", "govt", "gob", "mil", "nhs"})

_CATEGORY_TABLE = {
    "video": """
youtube.com youtu.be netflix.com twitch.tv vimeo.com hulu.com disneyplus.com
primevideo.com max.com hbomax.com tiktok.com dailymotion.com crunchyroll.com
bilibili.com peacocktv.com paramountplus.com hotstar.com tv.apple.com
plex.tv kick.com rumble.com ted.com
""",
    "social": """
instagram.com facebook.com x.com twitter.com t.co reddit.com threads.net
threads.com pinterest.com snapchat.com tumblr.com discord.com
whatsapp.com web.whatsapp.com telegram.org messenger.com bsky.app
mastodon.social quora.com vk.com weibo.com nextdoor.com
""",
    "dev": """
github.com gitlab.com bitbucket.org stackoverflow.com stackexchange.com
developer.mozilla.org npmjs.com pypi.org docs.python.org localhost 127.0.0.1
vercel.com netlify.com heroku.com digitalocean.com console.aws.amazon.com
cloud.google.com portal.azure.com docker.com hub.docker.com kubernetes.io
rust-lang.org crates.io go.dev pkg.go.dev news.ycombinator.com dev.to
codepen.io replit.com leetcode.com hackerrank.com readthedocs.io github.io
huggingface.co kaggle.com colab.research.google.com modal.com supabase.com
cloudflare.com sentry.io
""",
    "news": """
nytimes.com bbc.com bbc.co.uk cnn.com theguardian.com washingtonpost.com
reuters.com apnews.com bloomberg.com wsj.com ft.com economist.com npr.org
aljazeera.com foxnews.com nbcnews.com cbsnews.com abcnews.go.com usatoday.com
theverge.com techcrunch.com wired.com arstechnica.com engadget.com
news.google.com news.yahoo.com vox.com theatlantic.com newyorker.com
politico.com axios.com time.com forbes.com businessinsider.com cnbc.com
hindustantimes.com timesofindia.indiatimes.com ndtv.com substack.com
medium.com
""",
    "shopping": """
amazon.com amazon.co.uk amazon.de amazon.in amazon.ca amazon.co.jp ebay.com
etsy.com walmart.com target.com aliexpress.com temu.com shein.com
bestbuy.com ikea.com wayfair.com costco.com flipkart.com myntra.com
zalando.com asos.com nike.com adidas.com apple.com shopify.com
craigslist.org mercadolibre.com newegg.com homedepot.com lowes.com
""",
    "learning": """
wikipedia.org wikimedia.org wiktionary.org khanacademy.org coursera.org
edx.org udemy.com duolingo.com brilliant.org scholar.google.com arxiv.org
jstor.org researchgate.net nature.com sciencedirect.com quizlet.com
chegg.com britannica.com wolframalpha.com mit.edu stanford.edu
harvard.edu archive.org goodreads.com openlibrary.org
""",
    "work": """
mail.google.com docs.google.com drive.google.com calendar.google.com
meet.google.com sheets.google.com slides.google.com outlook.com
outlook.live.com outlook.office.com office.com microsoft365.com
teams.microsoft.com sharepoint.com slack.com notion.so notion.com zoom.us
asana.com trello.com atlassian.net atlassian.com monday.com airtable.com
figma.com canva.com miro.com dropbox.com box.com calendly.com
salesforce.com hubspot.com linear.app clickup.com proton.me yahoo.com
mail.yahoo.com icloud.com
""",
    "ai": """
chatgpt.com chat.openai.com openai.com claude.ai gemini.google.com
perplexity.ai copilot.microsoft.com poe.com midjourney.com character.ai
""",
    "gaming": """
steampowered.com steamcommunity.com epicgames.com roblox.com minecraft.net
ign.com gamespot.com polygon.com kotaku.com chess.com lichess.org
nintendo.com playstation.com xbox.com itch.io fandom.com op.gg
blizzard.com riotgames.com ea.com nexusmods.com
""",
    "music": """
spotify.com open.spotify.com music.youtube.com music.apple.com
soundcloud.com bandcamp.com pandora.com deezer.com tidal.com genius.com
last.fm audible.com
""",
    "travel": """
maps.google.com booking.com airbnb.com expedia.com tripadvisor.com
kayak.com skyscanner.com skyscanner.net uber.com lyft.com flights.google.com
hotels.com agoda.com makemytrip.com
""",
    "sports": """
espn.com nba.com nfl.com mlb.com fifa.com skysports.com bleacherreport.com
cricbuzz.com espncricinfo.com formula1.com strava.com goal.com
""",
    "search": """
google.com bing.com duckduckgo.com search.yahoo.com search.brave.com
ecosia.org startpage.com kagi.com yandex.com yandex.ru baidu.com
""",
    # ---- sensitive categories: hidden from the story and cards by default ----
    # The adult and gambling entries here are the best-known names. Thousands
    # more are in data/sensitive_domains.txt.gz.
    "adult": """
pornhub.com xvideos.com xnxx.com xhamster.com onlyfans.com redtube.com
youporn.com chaturbate.com stripchat.com spankbang.com rule34.xxx
e-hentai.org nhentai.net fansly.com literotica.com brazzers.com tube8.com
youjizz.com eporner.com bongacams.com livejasmin.com cam4.com myfreecams.com
motherless.com hclips.com txxx.com tnaflix.com beeg.com porntrex.com
hentaihaven.xxx manyvids.com adultfriendfinder.com f95zone.to
""",
    "health": """
webmd.com mayoclinic.org healthline.com nhs.uk medlineplus.gov drugs.com
clevelandclinic.org medicalnewstoday.com mychart.org mychart.com
plannedparenthood.org betterhelp.com talkspace.com zocdoc.com goodrx.com
cdc.gov who.int nih.gov psychologytoday.com patient.info verywellhealth.com
verywellmind.com everydayhealth.com teladoc.com hims.com forhers.com
cvs.com walgreens.com hopkinsmedicine.org kaiserpermanente.org
uptodate.com medscape.com rxlist.com healthgrades.com practo.com 1mg.com
netmeds.com pharmeasy.in apollo247.com boots.com lloydspharmacy.com
mskcc.org psychcentral.com mhanational.org psychiatry.org helpguide.org
unaids.org ameli.fr thebump.com parents.com verywellfamily.com
babycenter.com whattoexpect.com flo.health clue.app headspace.com calm.com
7cups.com cerebral.com ro.co nurx.com bupa.co.uk bupa.com aetna.com cigna.com
anthem.com unitedhealthcare.com uhc.com humana.com healthcare.gov medicare.gov
labcorp.com questdiagnostics.com doctolib.fr doctolib.de babylonhealth.com
pushdoctor.co.uk zavamed.com superdrug.com aa.org na.org samhsa.gov nami.org
cancer.org cancer.gov cancerresearchuk.org macmillan.org.uk samaritans.org
bpas.org msichoices.org.uk gamblersanonymous.org gamcare.org.uk begambleaware.org
988lifeline.org suicidepreventionlifeline.org crisistextline.org mind.org.uk
thetrevorproject.org rainn.org alz.org heart.org diabetes.org diabetes.org.uk
mentalhealth.org.uk nimh.nih.gov nice.org.uk alcoholics-anonymous.org.uk
al-anon.org smartrecovery.org thehotline.org womensaid.org.uk refuge.org.uk
""",
    "jobs": """
hh.ru zippia.com zhaopin.com icims.com francetravail.fr pole-emploi.fr
linkedin.com indeed.com glassdoor.com glassdoor.co.uk monster.com ziprecruiter.com
careerbuilder.com simplyhired.com dice.com reed.co.uk totaljobs.com
cv-library.co.uk seek.com.au naukri.com shine.com foundit.in wellfound.com
angel.co hired.com otta.com welcometothejungle.com levels.fyi
teamblind.com greenhouse.io lever.co workday.com myworkdayjobs.com
smartrecruiters.com ashbyhq.com jobvite.com usajobs.gov flexjobs.com
upwork.com fiverr.com freelancer.com toptal.com weworkremotely.com remoteok.com
stepstone.de xing.com jobstreet.com merojob.com jobsnepal.com timesjobs.com
snagajob.com theladders.com resume.io zety.com kickresume.com novoresume.com
""",
    # Official sites that have no tell-tale part in their address.
    "government": """
canada.ca state.co.us europa.eu service-public.fr belastingdienst.nl nalog.ru
gosuslugi.ru india.gov.in bund.de admin.ch
""",
    # Piracy, file hosts, pastebins, link shorteners and obituaries.
    "private": """
thepiratebay.org 1337x.to rarbg.to yts.mx nyaa.si libgen.is z-lib.org
sci-hub.se annas-archive.org mega.nz mediafire.com wetransfer.com
rapidgator.net zippyshare.com pastebin.com ghostbin.com hastebin.com
legacy.com findagrave.com pixiv.net bit.ly tinyurl.com t.co goo.gl ow.ly
buff.ly is.gd lnkd.in amzn.to youtu.be fb.me wa.me t.me redd.it rebrand.ly
cutt.ly shorturl.at
""",
    "religion": """
newadvent.org
biblegateway.com bible.com biblehub.com gotquestions.org vatican.va
churchofjesuschrist.org jw.org quran.com islamqa.info sunnah.com
chabad.org myjewishlearning.com aish.com sefaria.org desiringgod.org
christianitytoday.com crosswalk.com catholic.com ewtn.com usccb.org
islamicfinder.org muslimpro.com al-islam.org hinduismtoday.com
sikhnet.com buddhanet.net tricycle.org lds.org openbible.info
blueletterbible.org biblestudytools.com youversion.com patheos.com
scientology.org bahai.org atheists.org humanists.uk
""",
    "politics": """
dailycaller.com marxists.org
democrats.org gop.com conservatives.com labour.org.uk libdems.org.uk
greenparty.org.uk snp.org reform.party actblue.com winred.com
donaldjtrump.com joebiden.com kamalaharris.com berniesanders.com
breitbart.com dailykos.com infowars.com thegatewaypundit.com
motherjones.com thenation.com nationalreview.com dailywire.com
jacobin.com reason.com theblaze.com newsmax.com oann.com
change.org moveon.org aclu.org nra.org plannedparenthoodaction.org
heritage.org cato.org dsausa.org lp.org gp.org vote.org vote.gov
turningpointusa.com indivisible.org bjp.org inc.in aamaadmiparty.org
truthsocial.com gab.com gettr.com parler.com
""",
    "legal": """
jdsupra.com
legalzoom.com rocketlawyer.com avvo.com nolo.com findlaw.com justia.com
lawdepot.com martindale.com lawyers.com legalaid.org citizensadvice.org.uk
courtlistener.com pacer.gov uscourts.gov justice.gov.uk lawhelp.org
legalshield.com divorce.com hellodivorce.com upcounsel.com lawinsider.com
casetext.com law.com lawsociety.org.uk
""",
    "immigration": """
ielts.org toefl.org
uscis.gov travel.state.gov ice.gov cbp.gov boundless.com visajourney.com
immihelp.com cic.gc.ca homeaffairs.gov.au
immigration.govt.nz vfsglobal.com ukvi.homeoffice.gov.uk refugeecouncil.org.uk
unhcr.org immigrationadvocates.org nilc.org path2usa.com trackitt.com
murthy.com visaguide.world ircc.canada.ca freemovement.org.uk
""",
    "lgbtq": """
grindr.com pinknews.co.uk pinknews.com advocate.com out.com them.us
glaad.org hrc.org stonewall.org.uk pflag.org lgbtqnation.com
autostraddle.com queerty.com gaytimes.co.uk gaytimes.com
transequality.org mermaidsuk.org.uk glsen.org itgetsbetter.org
lgbt.foundation gay.com gaystarnews.com washingtonblade.com
""",
    "banking": """
jpmorganchase.com nationaldebtrelief.com freedomdebtrelief.com
chase.com bankofamerica.com wellsfargo.com citi.com citibank.com
capitalone.com usbank.com americanexpress.com discover.com paypal.com
venmo.com wise.com revolut.com monzo.com hsbc.com hsbc.co.uk barclays.co.uk
lloydsbank.com natwest.com santander.com santander.co.uk schwab.com
fidelity.com vanguard.com robinhood.com coinbase.com binance.com
kraken.com sofi.com chime.com ally.com tdbank.com pnc.com
creditkarma.com experian.com equifax.com mint.intuit.com turbotax.intuit.com
irs.gov icicibank.com hdfcbank.com sbi.co.in onlinesbi.sbi axisbank.com
stripe.com dashboard.stripe.com barclays.com barclaycard.co.uk halifax.co.uk
nationwide.co.uk rbs.co.uk tsb.co.uk starlingbank.com firstdirect.com
metrobankonline.co.uk virginmoney.com co-operativebank.co.uk tescobank.com
truist.com regions.com citizensbank.com fifththird.com key.com huntington.com
navyfederal.org usaa.com synchrony.com marcus.com goldmansachs.com
morganstanley.com etrade.com tdameritrade.com interactivebrokers.com
wealthfront.com betterment.com acorns.com cash.app zellepay.com klarna.com
affirm.com afterpay.com transunion.com nerdwallet.com hrblock.com
freetaxusa.com ssa.gov paytm.com phonepe.com razorpay.com
kotak.com kotakbank.com yesbank.in pnbindia.in bankofbaroda.in
idfcfirstbank.com indusind.com zerodha.com groww.in upstox.com cred.club
esewa.com.np khalti.com imepay.com.np connectips.com fonepay.com nabilbank.com
globalimebank.com nicasiabank.com himalayanbank.com nmb.com.np
rbcroyalbank.com td.com scotiabank.com bmo.com cibc.com commbank.com.au
westpac.com.au anz.com.au nab.com.au ing.com n26.com bunq.com
deutsche-bank.de commerzbank.de sparkasse.de bnpparibas.fr
credit-agricole.fr societegenerale.fr ubs.com credit-suisse.com dbs.com.sg
ocbc.com uob.com.sg standardchartered.com alipay.com skrill.com neteller.com
payoneer.com westernunion.com moneygram.com remitly.com xoom.com
crypto.com gemini.com bybit.com okx.com kucoin.com metamask.io
blockchain.com etoro.com plus500.com trading212.com freetrade.io
""",
    "dating": """
tinder.com bumble.com hinge.co match.com okcupid.com grindr.com
pof.com eharmony.com feeld.co badoo.com ashleymadison.com zoosk.com
happn.com coffeemeetsbagel.com jdate.com christianmingle.com elitesingles.com
seeking.com her.app scruff.com taimi.com raya.app thursday.app meetic.com
parship.com lovoo.com tantanapp.com shaadi.com jeevansathi.com
bharatmatrimony.com muzz.com muzmatch.com silversingles.com ourtime.com
plentyoffish.com mamba.ru
""",
    "gambling": """
bet365.com draftkings.com fanduel.com pokerstars.com betfair.com
williamhill.com stake.com betway.com 888casino.com bovada.lv ladbrokes.com
paddypower.com skybet.com coral.co.uk betfred.com unibet.com bwin.com
888.com 888sport.com 888poker.com betmgm.com caesars.com pointsbet.com
1xbet.com 22bet.com betvictor.com boylesports.com sportingbet.com
partypoker.com ggpoker.com roobet.com rollbit.com dafabet.com
dream11.com mpl.live parimatch.com betano.com national-lottery.co.uk
powerball.com megamillions.com lottoland.com tab.com.au sportsbet.com.au
""",
}

_CATEGORY_BY_DOMAIN: dict[str, str] = {}
for _category, _block in _CATEGORY_TABLE.items():
    for _name in _block.split():
        if "/" not in _name:
            _CATEGORY_BY_DOMAIN[_name] = _category

# Names that are also everyday words. A site is still hidden when its address
# matches, but a search is not hidden just for using the word.
_EVERYDAY_WORDS = frozenset(
    """
who discover ally match wise stake chime hinge kraken patient stripe boots
calm clue seeking coral gemini acorns affirm regions truist citizens key
marcus drugs thursday raya taimi happn caesars unibet target heart mind
refuge monster indeed dice hired shine seek lever greenhouse reed angel otta
workday resume levels zety legacy parents
""".split()
)


# Only these categories hide a search just for naming one of their sites. The
# newer categories have many sites named with ordinary words ("indeed",
# "change", "reason"), so for them the word list below is used.
_BRAND_SEARCH = ("adult", "health", "banking", "dating", "gambling", "jobs")


def _load_sensitive_brands() -> tuple[frozenset, frozenset]:
    """Return (brands that hide a site, brands that hide a search)."""
    site_brands, search_brands = set(), set()
    for name, category in _CATEGORY_BY_DOMAIN.items():
        if category not in SENSITIVE_CATEGORIES:
            continue
        if registered_domain(name) != name:
            continue  # an entry for one part of a site, e.g. mint.intuit.com
        brand = name.split(".", 1)[0]
        if len(brand) >= 4:
            site_brands.add(brand)
        if len(brand) >= 4 and brand not in _EVERYDAY_WORDS and category in _BRAND_SEARCH:
            search_brands.add(brand)
    return frozenset(site_brands), frozenset(search_brands)


@lru_cache(maxsize=1)
def _sensitive_lists() -> dict[str, str]:
    """Read the bundled adult and gambling lists: domain -> category."""
    found: dict[str, str] = {}
    path = _DATA / "sensitive_domains.txt.gz"
    try:
        with gzip.open(path, "rt", encoding="ascii") as handle:
            category = ""
            for line in handle:
                line = line.strip()
                if line.startswith("# category:"):
                    category = line.split(":", 1)[1].strip()
                elif line and not line.startswith("#") and category:
                    found[line] = category
    except OSError:
        pass
    return found


# Words in a site name that mark it as sensitive even when the site is not in
# any list. A false match only hides a harmless site, which is the safe
# direction for a tool whose output gets shared.
_SENSITIVE_SITE_WORDS = {
    "adult": ("porn", "xxx", "hentai", "nsfw", "xvideo", "camgirl", "escort", "erotic",
              "sexcam", "nude"),
    "banking": ("bank", "credit", "mortgage", "payday", "loan", "finance", "invest", "insur",
                "tax", "salary", "payscale", "debt", "bankrupt"),
    "health": (
        "clinic", "hospital", "health", "pharma", "therapy", "medical",
        "medicine", "patient", "symptom", "rehab", "doctor", "dental", "drug", "diabet",
        "cancer", "pregnan", "fertil", "psych", "mental",
    ),
    "dating": ("dating", "hookup", "matrimony"),
    "gambling": ("casino", "poker", "betting", "sportsbook", "slots", "lottery", "bingo",
                 "gambl", "mrbet", "1xbet", "betlogin", "betgame", "spins", "jackpot",
                 "roulette", "bookofra", "777"),
    "jobs": ("job", "career", "recruit", "hiring", "resume", "vacanc", "employment"),
    "religion": ("church", "bible", "quran", "islam", "christ", "catholic", "mosque",
                 "synagogue", "ministr", "gospel", "prayer", "hindu", "buddhis", "jewish"),
    "politics": ("democrat", "republican", "conservative", "election", "campaign",
                 "politic", "socialist", "libertarian"),
    "legal": ("law", "attorney", "solicitor", "legal", "divorce", "court"),
    "immigration": ("immigration", "visa", "asylum", "refugee", "citizenship"),
    "lgbtq": ("lgbt", "gay", "lesbian", "queer", "transgender"),
    "private": ("torrent", "pirate", "obituar", "funeral", "pastebin"),
}
# A few common words from other languages, so the best-known non-English
# sites of these kinds are caught too.
_SENSITIVE_SITE_WORDS["health"] += ("gesundheit", "sante", "salud", "saude", "krank")
_SENSITIVE_SITE_WORDS["banking"] += ("banco", "banque", "money", "forex", "sparkasse")
_SENSITIVE_SITE_WORDS["jobs"] += ("arbeit", "emploi", "empleo", "stellen")
_SENSITIVE_SITE_WORDS["politics"] += ("petition", "partei", "parti")

_SITE_BRANDS: frozenset = frozenset()
_SEARCH_BRANDS: frozenset = frozenset()


def _brands() -> tuple[frozenset, frozenset]:
    global _SITE_BRANDS, _SEARCH_BRANDS
    if not _SITE_BRANDS:
        _SITE_BRANDS, _SEARCH_BRANDS = _load_sensitive_brands()
    return _SITE_BRANDS, _SEARCH_BRANDS


@lru_cache(maxsize=50_000)
def category_of(host: str, site: str | None = None) -> str | None:
    """Return the category for a host, or None when it is not known.

    The host itself and every parent of it are checked, so a rule for
    ``nhs.uk`` also covers ``111.nhs.uk``.
    """
    host = _clean_host(host)
    if host.startswith("www."):
        host = host[4:]
    site = site or registered_domain(host)
    parents = _parents(host)
    for name in parents:
        found = _CATEGORY_BY_DOMAIN.get(name)
        if found:
            return found
    lists = _sensitive_lists()
    for name in parents:
        found = lists.get(name)
        if found:
            return found
    if _OFFICIAL_LABELS & set(site.split(".")):
        return "government"
    first = site.split(".", 1)[0]
    if first == "google":
        return "search"
    if first == "amazon":
        return "shopping"
    site_brands, _ = _brands()
    if first in site_brands:
        for name, category in _CATEGORY_BY_DOMAIN.items():
            if name.split(".", 1)[0] == first and category in SENSITIVE_CATEGORIES:
                return category
    for category, words in _SENSITIVE_SITE_WORDS.items():
        if any(word in site for word in words):
            return category
    return None


def is_sensitive(category: str | None) -> bool:
    return category in SENSITIVE_CATEGORIES


# ---------------------------------------------------------------------------
# Searches
# ---------------------------------------------------------------------------

# Whole words and phrases. A search containing any of them is left out.
_SENSITIVE_SEARCH_WORDS = """
porn porno pornhub xxx sex sexy sexual nude nudes naked hentai nsfw onlyfans
escort escorts erotic fetish milf stripper strippers camgirl kink bdsm
masturbation orgasm condom condoms vibrator dildo lingerie
symptom symptoms diagnosis diagnose diagnosed disease cancer tumor tumour
pregnant pregnancy miscarriage abortion ivf fertility infertility ovulation
contraception contraceptive std stds sti stis hiv aids herpes chlamydia
gonorrhea syphilis hpv depression depressed anxiety therapy therapist
psychiatrist counselling counseling suicide suicidal self-harm rash infection
medication medicine prescription pill pills dose dosage doctor clinic
hospital surgery rehab overdose viagra cialis xanax adderall prozac zoloft
lexapro ozempic wegovy antidepressant antidepressants antibiotics insulin
diabetes diabetic adhd autism ptsd bipolar schizophrenia anorexia bulimia
ulcer hemorrhoids haemorrhoids erectile menopause period cramps discharge
lump biopsy chemo chemotherapy dementia alzheimers epilepsy seizure asthma
eczema psoriasis acne migraine headache nausea vomiting diarrhea diarrhoea
constipation fever addiction alcoholic alcoholism sober withdrawal
weed cannabis marijuana cocaine heroin mdma lsd ketamine meth opioid opioids
bank banking loan loans debt debts mortgage bankruptcy bankrupt salary
payslip paycheck tax taxes irs hmrc overdraft payday credit score
credit card credit report net worth pension lawyer attorney solicitor
divorce custody lawsuit sued arrested arrest probation bail eviction evicted
foreclosure unemployment benefits welfare food stamps immigration visa
asylum deportation refugee citizenship green card uscis
password passwords passcode login ssn social security passport number
resume cv cover letter job jobs hiring interview salary negotiation resign
resignation redundancy layoff fired unemployed
church bible quran prayer mosque synagogue god jesus allah islam
christian muslim jewish hindu buddhist atheist religion
democrat democrats republican republicans conservative liberal election vote
voting trump biden labour tory tories socialist protest
gay lesbian bisexual transgender trans queer lgbt lgbtq coming out
casino casinos betting bet bets poker gamble gambling slots lottery bookie
tinder bumble grindr dating hookup hookups affair cheating
"""


def _phrase_pattern(text: str) -> str:
    return r"\s+".join(re.escape(part) for part in text.split())


_SEARCH_PHRASES = [
    "credit score", "credit card", "credit report", "net worth", "food stamps",
    "social security", "passport number", "green card", "cover letter", "coming out",
    "salary negotiation",
]
_SEARCH_WORD_RE = re.compile(
    r"(?<![\w])(?:"
    + "|".join(
        [_phrase_pattern(p) for p in _SEARCH_PHRASES]
        + [re.escape(w) for w in sorted(set(_SENSITIVE_SEARCH_WORDS.split()))]
    )
    + r")(?![\w])"
)

_EMAIL_RE = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
_LONG_DIGITS_RE = re.compile(r"\d{4,}")
# Words that usually sit next to something secret or personal.
_SECRET_WORD_RE = re.compile(
    r"(?<![\w])(?:pin|pins|password|passwords|passcode|passphrase|otp|code|codes|"
    r"salary|salaries|login|signin|username|ssn|cvv|iban|account)(?![\w])"
)
_VERSION_RE = re.compile(r"^[\d.]+$")
_PHONE_RE = re.compile(r"(?:\+?\d[\s().\-]{0,2}){7,}")
_TOKEN_RE = re.compile(r"[\w.\-]+", re.UNICODE)


def normalise_search(term: str) -> str:
    """Lower-case a search and fold look-alike characters such as a full-width @."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", term)).strip().lower()


def has_personal_details(term: str) -> bool:
    """True for a search that is likely to hold something personal.

    That is an email address, a phone number, four or more digits in a row, a
    word such as "password" or "pin", an address that says more than a
    well-known site name (an office wiki, a personal page, an IP address), or
    a social site next to what is probably a name.
    """
    term = normalise_search(term)
    if (_EMAIL_RE.search(term) or _LONG_DIGITS_RE.search(term) or _PHONE_RE.search(term)
            or _SECRET_WORD_RE.search(term)):
        return True
    return names_unlisted_host(term) or looks_like_person_search(term)


_PATH_AFTER_HOST_RE = re.compile(r"[\w\-]\.[a-z]{2,}(?::\d+)?/")


def _is_ip_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text.strip("[]").split("%", 1)[0])
    except ValueError:
        return False
    return True


def names_unlisted_host(term: str) -> bool:
    """True when the search has an address in it that says more than a well-known site name.

    That is an IP address, a local name, a site that is not on the well-known
    list, a part in front of a listed site other than www or m (often an
    account or company name, as in ``someone.tumblr.com``), or anything after
    a slash (``x.com/someone``).
    """
    term = normalise_search(term)
    if _PATH_AFTER_HOST_RE.search(term):
        return True
    for chunk in term.split():
        chunk = chunk.strip(",;()\"'")
        if _is_ip_address(chunk) or _is_ip_address(chunk.rsplit(":", 1)[0]):
            return True
    for token in _TOKEN_RE.findall(term):
        token = token.strip(".-")
        if token == "localhost":
            return True
        if "." not in token or token.endswith(".js"):
            continue  # a plain word, or a name such as node.js
        if _VERSION_RE.match(token):
            if token.count(".") >= 3:
                return True  # four numbers with dots: an address, not a version
            continue
        if not can_name(token):
            return True
        front = token[: -len(registered_domain(token))].strip(".")
        if front not in ("", "www", "m"):
            return True
    return False


# Words for social sites. A search with one of these and two words in a row
# that are not everyday words is very likely a search for a person.
_SOCIAL_WORDS = frozenset(
    """
facebook fb instagram insta ig x twitter tiktok reddit linkedin snapchat snap
tumblr pinterest discord threads whatsapp telegram messenger bluesky bsky
mastodon quora twitch vk weibo myspace wechat signal skype
""".split()
)
_PLAIN_SEARCH_WORDS = frozenset(
    """
a an the of for is on in at to and or vs not no with without from by it its as
i you my your me we how what why when where who which can do does did will
be are was has have had get got make use see find turn stop start fix set
add remove delete block unblock change create open close show hide save send
share upload download install update cancel clear reset recover restore
app apps web site website page pages desktop mobile android iphone ipad ios
mac windows linux chrome browser extension api bot server servers client
dark light mode theme new old best top free premium pro plus price cost
video videos photo photos picture pictures story stories reel reels live
stream streaming post posts comment comments message messages chat chats
group groups channel channels thread community profile name bio link links
settings setting help support status down working work works slow error
notification notifications privacy security size limit limits format
logo icon emoji emojis font fonts sticker stickers filter filters
marketplace shop ads ad business creator creators music sound sounds song
trend trends trending viral meme memes news feed search history data
tutorial guide tips ideas examples example template templates meaning
followers following follow like likes views view shorts clips clip
""".split()
)
_WORD_RE = re.compile(r"[^\W\d_]{2,}", re.UNICODE)


def looks_like_person_search(term: str) -> bool:
    """True for a social-site word next to what is probably somebody's name."""
    words = normalise_search(term).split()
    if not _SOCIAL_WORDS & set(words):
        return False
    run = 0
    for word in words:
        word = word.strip(".,'\"()")
        if (_WORD_RE.fullmatch(word) and word not in _SOCIAL_WORDS
                and word not in _PLAIN_SEARCH_WORDS):
            run += 1
            if run >= 2:
                return True
        else:
            run = 0
    return False


def names_any(term: str, names, loose: bool = False) -> bool:
    """True when the search uses one of `names`.

    A name matches as a whole word, as any part of an address in the search
    (``gist.github.com`` has the part ``github``), or as the end of one. With
    `loose`, a name of four letters or more also matches inside a longer word,
    the same way --hide matches site names.
    """
    if not names:
        return False
    for token in _TOKEN_RE.findall(normalise_search(term)):
        token = token.strip(".-")
        if token in names:
            return True
        if "." in token:
            labels = token.split(".")
            if any(label in names for label in labels):
                return True
            if any(".".join(labels[start:]) in names for start in range(1, len(labels))):
                return True
        if loose and any(len(name) >= 4 and name in token for name in names):
            return True
    return False


def is_sensitive_search(term: str) -> bool:
    """True when a search uses a sensitive word or names a hidden site or brand."""
    term = normalise_search(term)
    if _SEARCH_WORD_RE.search(term):
        return True
    _, search_brands = _brands()
    if names_any(term, search_brands):
        return True
    for token in _TOKEN_RE.findall(term):
        token = token.strip(".-")
        if "." in token and is_sensitive(category_of(token)):
            return True
    return False

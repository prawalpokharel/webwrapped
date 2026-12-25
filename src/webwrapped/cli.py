"""The `webwrapped` command."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import traceback
import webbrowser
from datetime import date, datetime
from pathlib import Path

from . import __version__
from .browsers import (
    Problem,
    Source,
    clean_stale_copies,
    describe_read_error,
    find_sources,
    read_source,
)

BROWSER_CHOICES = ("chrome", "brave", "edge", "arc", "firefox", "safari", "chromium")

_EPILOG = """examples:
  webwrapped                       make this year's story from every browser found
  webwrapped --year 2025           a different year
  webwrapped --hide example.com    leave a site out (repeat for more)
  webwrapped --browser safari      only read one browser
  webwrapped --searches            add a slide with your most repeated searches
  webwrapped --show-all            name every public site, not only well-known ones
  webwrapped --demo                try it with made-up history

Everything runs on this computer. webwrapped never connects to the internet.
"""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="webwrapped",
        description="Your year on the internet, made from your own browser history. "
        "Nothing leaves this computer.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--year", metavar="YEAR",
                        help="the year to review, or 'all' (default: this year)")
    parser.add_argument("--hide", metavar="DOMAIN", action="append", default=[],
                        help="a site to leave out of the story, e.g. --hide example.com")
    parser.add_argument("--browser", metavar="NAME", action="append", default=[],
                        help="only read this browser: " + ", ".join(BROWSER_CHOICES))
    parser.add_argument("--out", metavar="FOLDER",
                        help="where to save the story (default: ./webwrapped-YEAR)")
    parser.add_argument("--show-all", action="store_true",
                        help="name every public site, not only well-known ones. Sensitive "
                        "sites, private addresses and user pages stay hidden. Check every "
                        "card before sharing")
    parser.add_argument("--show-sensitive", action="store_true",
                        help="do not hide sensitive sites and searches (adult, health, banking, "
                        "dating, gambling, jobs, religion, politics and similar)")
    parser.add_argument("--searches", action="store_true",
                        help="add a slide with your most repeated searches (off by default, "
                        "because searches can be personal)")
    parser.add_argument("--home", metavar="FOLDER",
                        help="look for browser folders under this folder, not your own home "
                        "folder (for a backup or another user's folder)")
    parser.add_argument("--no-cards", action="store_true", help="do not save PNG cards")
    parser.add_argument("--no-open", action="store_true",
                        help="do not open the story in the browser when done")
    parser.add_argument("--demo", action="store_true",
                        help="use made-up history, handy for trying it out or recording a demo")
    parser.add_argument("--debug", action="store_true", help="show technical details on errors")
    parser.add_argument("--version", action="version", version=f"webwrapped {__version__}")
    return parser


class Friendly(Exception):
    """An error with a message written for someone who does not code."""


def _say(text: str = "") -> None:
    print(text, flush=True)


def _parse_year(text: str | None) -> tuple[int | None, bool]:
    """Return (year or None for all time, whether the user chose it)."""
    if text is None:
        return date.today().year, False
    if text.strip().lower() == "all":
        return None, True
    try:
        year = int(text)
    except ValueError:
        raise Friendly(
            f"'{text}' is not a year. Use four digits, for example: webwrapped --year 2025\n"
            "  Or use every year at once: webwrapped --year all"
        ) from None
    if not 1995 <= year <= date.today().year:
        raise Friendly(
            f"There is no browsing history for {year}. Pick a year up to {date.today().year}."
        )
    return year, True


def _pick_browsers(names: list[str]) -> set[str]:
    wanted = set()
    for entry in names:
        for name in entry.split(","):
            name = name.strip().lower()
            if not name:
                continue
            if name not in BROWSER_CHOICES:
                raise Friendly(
                    f"'{name}' is not a browser webwrapped knows. "
                    "Choose from: " + ", ".join(BROWSER_CHOICES)
                )
            wanted.add(name)
    return wanted


def _name(source: Source) -> str:
    return source.browser + (f" ({source.profile})" if source.profile else "")


def _count(n: int, word: str, plural: str | None = None) -> str:
    return f"{n:,} {word if n == 1 else (plural or word + 's')}"


def _progress(name: str):
    def report(kind: str, value: int) -> None:
        if kind == "copy":
            _say(f"  {name}: copying a large history file ({value // 1_000_000:,} MB), "
                 "this can take a minute...")
        else:
            _say(f"  {name}: {value:,} visits read so far...")
    return report


def _read_all(sources: list[Source], year: int | None, problems: list[Problem] | None = None):
    """Read every source. Returns a list of (source, visits) for the ones that opened."""
    results = []
    for source in sources:
        try:
            found = read_source(source, year, _progress(_name(source)) if problems is not None
                                else None)
        except Exception as error:  # one broken browser must not stop the others
            if problems is not None:
                problems.append(Problem(source.browser, describe_read_error(source, error)))
            continue
        results.append((source, found))
        if found.damaged and problems is not None:
            problems.append(Problem(
                source.browser,
                f"Part of the {source.browser} history file is damaged. The "
                f"{_count(len(found), 'visit')} read before the damaged part were kept and "
                "the rest could not be read.",
            ))
    return results


def _show_counts(results) -> None:
    for source, found in results:
        _say(f"  {_name(source):<34} {_count(len(found), 'visit'):>16}")


MANIFEST = ".webwrapped-files.json"
_OWN_NAME = re.compile(r"^(story\.html|cards/\d\d-[a-z-]+\.png)$")
_CARD_LIKE = re.compile(r"^\d\d-[a-z-]+\.png$")


def _checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_manifest(out: Path) -> dict[str, str]:
    """The files an earlier run wrote in this folder, from its own record: name -> checksum."""
    try:
        data = json.loads((out / MANIFEST).read_text(encoding="utf-8"))
        files = data.get("files", {})
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(files, dict):
        return {}
    return {name: digest for name, digest in files.items()
            if isinstance(name, str) and isinstance(digest, str) and _OWN_NAME.match(name)}


def _prepare_output(out: Path, planned: list[str]) -> list[str]:
    """Remove this tool's earlier files from `out` and make sure nothing else is overwritten.

    A file is deleted only when the folder's own record lists it and its
    contents still match the checksum in that record. So a card for something
    hidden on this run does not stay behind, and a file webwrapped did not
    write, or one that was changed or swapped since, is never removed.
    Returns the names of card-like files that are not webwrapped's and were
    left in place.
    """
    for name, digest in _read_manifest(out).items():
        path = out / name
        try:
            if path.is_file() and not path.is_symlink() and _checksum(path) == digest:
                path.unlink()
        except OSError:
            continue
    cards = out / "cards"
    in_the_way = [name for name in planned if (out / name).exists()]
    if in_the_way:
        raise Friendly(
            f"The folder {out}\n  already has files that webwrapped did not put there, or "
            "that were changed since:\n"
            + "".join(f"    {name}\n" for name in in_the_way)
            + "  They were left alone. Move or delete them, or save somewhere else with:\n"
            "    webwrapped --out another-folder"
        )
    leftovers = []
    if cards.is_dir():
        leftovers = sorted("cards/" + p.name for p in cards.iterdir()
                           if p.is_file() and _CARD_LIKE.match(p.name))
        if not leftovers:
            try:
                cards.rmdir()  # only succeeds when the folder is empty
            except OSError:
                pass
    out.mkdir(parents=True, exist_ok=True)
    return leftovers


def _record_output(out: Path, written: list[Path]) -> None:
    """Write the record of the files this run made, with a checksum for each."""
    files = {path.relative_to(out).as_posix(): _checksum(path) for path in written}
    (out / MANIFEST).write_text(json.dumps({"files": files}, indent=1), encoding="utf-8")


def _no_browsers_message(problems: list[Problem], wanted: set[str]) -> str:
    lines = []
    if wanted:
        lines.append("No history was found for: " + ", ".join(sorted(wanted)) + ".")
        lines.append("  Run webwrapped with no --browser to look for every browser.")
    else:
        lines.append("No browser history was found on this computer.")
        lines.append("  webwrapped looks for Chrome, Brave, Edge, Arc, Firefox and Safari.")
        lines.append("  To see how it works without any history, run: webwrapped --demo")
    for problem in problems:
        lines.append("")
        lines.append(f"  {problem.browser}: {problem.message}")
    return "\n".join(lines)


def run(args: argparse.Namespace) -> int:
    from .slides import build_slides
    from .stats import compute_stats
    from .story import save_story

    year, year_chosen = _parse_year(args.year)
    wanted = _pick_browsers(args.browser)

    _say("webwrapped: everything stays on this computer. Nothing is uploaded.")
    _say()
    clean_stale_copies()

    demo_folder = None
    if args.demo:
        from .demo import build_demo_home

        if not year_chosen:
            today = date.today()
            year = today.year if today.month >= 10 else today.year - 1
        demo_year = year or date.today().year
        demo_folder = tempfile.TemporaryDirectory(prefix="webwrapped-demo-")
        last_day = date.today() if demo_year == date.today().year else None
        build_demo_home(Path(demo_folder.name), demo_year, last_day)
        sources, problems = find_sources("darwin", Path(demo_folder.name), {})
        _say("Demo mode: using made-up history, not yours.")
    elif args.home:
        home = Path(args.home).expanduser()
        if not home.is_dir():
            raise Friendly(
                f"The folder given to --home does not exist: {home}\n"
                "  Give the folder that has your browser data in it, for example a copy of\n"
                "  your home folder from a backup."
            )
        keep = {"TERM_PROGRAM": os.environ.get("TERM_PROGRAM", "")}
        sources, problems = find_sources(home=home, env=keep)
    else:
        sources, problems = find_sources()

    try:
        if wanted:
            sources = [s for s in sources if s.browser.lower() in wanted]
            problems = [p for p in problems if p.browser.lower() in wanted]
        if not sources:
            raise Friendly(_no_browsers_message(problems, wanted))

        _say("Reading history" + (f" for {year}" if year else "") + ":")
        results = _read_all(sources, year, problems)

        if not results:
            lines = ["None of the browser history files could be read."]
            for problem in problems:
                lines += ["", f"  {problem.browser}: {problem.message}"]
            raise Friendly("\n".join(lines))

        if not any(found for _, found in results) and year is not None:
            everything = _read_all(sources, None)
            years = sorted({datetime.fromtimestamp(v.ts).year
                            for _, found in everything for v in found})
            if years and not year_chosen:
                year = years[-1]
                _say(f"  Nothing yet for this year, so using {year} instead.")
                results = [
                    (source, [v for v in found if datetime.fromtimestamp(v.ts).year == year])
                    for source, found in everything
                ]
            elif years:
                raise Friendly(
                    f"No browsing history was found for {year}.\n"
                    "  Your browsers have history for: " + ", ".join(map(str, years)) + "\n"
                    f"  Try: webwrapped --year {years[-1]}"
                )
        _show_counts(results)
        visits = [v for _, found in results for v in found]
    finally:
        if demo_folder is not None:
            demo_folder.cleanup()

    for problem in problems:
        _say()
        _say(f"  Note about {problem.browser}: {problem.message}")

    stats = compute_stats(
        visits,
        year=year,
        hide=args.hide,
        use_blocklist=not args.show_sensitive,
        include_searches=args.searches,
        show_all=args.show_all,
    )
    if not stats["total_visits"]:
        raise Friendly(
            "The history files were read, but they had no page visits in them.\n"
            "  If you browse in private or incognito windows, nothing is saved to read.\n"
            "  To see how it works with made-up history, run: webwrapped --demo"
        )

    label = str(year) if year else "all-time"
    out = Path(args.out).expanduser() if args.out else Path.cwd() / f"webwrapped-{label}"
    slides = build_slides(stats)
    planned = ["story.html"]
    if not args.no_cards:
        planned += [f"cards/{number:02d}-{slide['key']}.png"
                    for number, slide in enumerate(slides, start=1)]
    try:
        leftovers = _prepare_output(out, planned)
        story = save_story(slides, out / "story.html", f"Web Wrapped {label}")
        _record_output(out, [story])  # so a run that stops early can still be cleaned up
        cards = []
        if not args.no_cards:
            from .cards import save_cards

            _say()
            _say("Drawing the cards...")
            cards = save_cards(slides, out / "cards")
        _record_output(out, [story, *cards])
    except OSError as error:
        raise Friendly(
            f"The story could not be saved in {out}\n  ({error})\n"
            "  Pick another folder, for example: webwrapped --out ~/Desktop/webwrapped"
        ) from error

    _say()
    _say(f"Read {_count(stats['total_visits'], 'page visit')} across "
         f"{_count(stats['unique_sites'], 'site')}.")
    named, others = stats["named_site_count"], stats["other_site_count"]
    if args.show_all:
        _say(f"Named in the story: {_count(named, 'site')}.")
        _say(f"Never named: {_count(others, 'site')} (sensitive, private or hidden).")
    elif others:
        _say(f"Named in the story: {_count(named, 'well-known site')}.")
        _say(f"The other {_count(others, 'site')} {'is' if others == 1 else 'are'} counted "
             "but never named.")
    else:
        _say(f"Named in the story: {_count(named, 'well-known site')}.")
    if stats["hidden_search_count"]:
        _say("Left out: " + _count(stats["hidden_search_count"], "search", "searches") + ".")
    for value in stats["hide_unmatched"]:
        _say(f"Note: --hide {value} did not match any site in this history. "
             "Check the spelling.")
    if leftovers:
        _say("Note: these files in the cards folder are not from this run and were left alone:")
        for name in leftovers:
            _say(f"    {name}")
    _say()
    _say(f"Story:  {story}")
    if cards:
        _say(f"Cards:  {cards[0].parent}  ({len(cards)} PNG files, 1080x1920)")
    _say()
    if args.show_all:
        _say("WARNING: --show-all names every public site you visited. It WILL name sensitive")
        _say("sites that the block-list does not know, such as partisan news, a local clinic")
        _say("or a support group. Read every card before you share any.")
    else:
        _say("Hiding is a best effort. Look through the story and cards before you share them,")
        _say("and leave anything out with: webwrapped --hide site.com")

    if args.searches and stats["top_searches"]:
        _say()
        _say("WARNING: the searches slide shows words you typed. Searches can contain names")
        _say("of people, places and employers that no filter can recognise. Read that card")
        _say("before you share it.")

    if not args.no_open:
        try:
            webbrowser.open(story.resolve().as_uri())
        except Exception:
            _say("Open the story by double-clicking story.html.")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return run(args)
    except Friendly as error:
        print(f"\n{error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. Nothing was changed.", file=sys.stderr)
        return 130
    except Exception as error:
        if args.debug:
            traceback.print_exc()
        print(
            "\nwebwrapped ran into a problem it did not expect: "
            f"{type(error).__name__}: {error}\n"
            "  Your browser history was not changed.\n"
            "  Run it again with --debug to see the technical details.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())

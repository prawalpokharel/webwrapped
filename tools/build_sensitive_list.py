"""Rebuild src/webwrapped/data/sensitive_domains.txt.gz from downloaded host lists.

This script never touches the network. Download the two lists yourself from
https://github.com/Sinfonietta/hostfiles (MIT licence) and pass the files in:

    python tools/build_sensitive_list.py pornography-hosts gambling-hosts

Each list line looks like "0.0.0.0 example.com". A site is kept as its
registered domain when the list names the bare domain. When the list only
names one part of a larger site, only that part is kept, so a shared host such
as a blogging platform is not hidden as a whole.
"""

from __future__ import annotations

import gzip
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from webwrapped.domains import _CATEGORY_BY_DOMAIN, registered_domain  # noqa: E402

HOST = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$")
HEADER = """\
# Sites hidden from webwrapped stories by default.
# Built by tools/build_sensitive_list.py from the host lists at
# https://github.com/Sinfonietta/hostfiles
# Copyright (c) 2016 Sinfonietta. MIT licence, see data/LICENSE-hostfiles.txt
"""


def read_hosts(path: Path) -> set[str]:
    hosts = set()
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) == 2 and parts[0] in ("0.0.0.0", "127.0.0.1"):
            host = parts[1].lower().strip(".")
            if len(host) <= 100 and HOST.match(host):
                hosts.add(host[4:] if host.startswith("www.") else host)
    return hosts


def reduce(hosts: set[str]) -> list[str]:
    bare = {h for h in hosts if registered_domain(h) == h}
    kept = set(bare)
    for host in hosts - bare:
        if registered_domain(host) not in bare:
            kept.add(host)
    # Never override a site the built-in table already places elsewhere.
    return sorted(
        h for h in kept
        if h not in _CATEGORY_BY_DOMAIN and registered_domain(h) not in _CATEGORY_BY_DOMAIN
    )


def main(adult_file: str, gambling_file: str) -> None:
    adult = reduce(read_hosts(Path(adult_file)))
    gambling = [h for h in reduce(read_hosts(Path(gambling_file))) if h not in set(adult)]
    target = ROOT / "src" / "webwrapped" / "data" / "sensitive_domains.txt.gz"
    with gzip.GzipFile(target, "wb", mtime=0) as handle:
        handle.write(HEADER.encode("ascii"))
        for category, names in (("adult", adult), ("gambling", gambling)):
            handle.write(f"# category: {category}\n".encode("ascii"))
            handle.write(("\n".join(names) + "\n").encode("ascii"))
    print(f"adult: {len(adult)}  gambling: {len(gambling)}  ->  {target}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])

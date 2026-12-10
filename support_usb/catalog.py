"""Official distribution links. Images are never fetched from third-party mirrors here."""

CATALOG = [
    {"id": "ubuntu", "name": "Ubuntu", "desktop": "GNOME", "family": "Debian",
     "description": "A familiar desktop with a large software and hardware ecosystem.",
     "url": "https://ubuntu.com/download/desktop", "verify": "https://ubuntu.com/tutorials/how-to-verify-ubuntu",
     "color": "#e77542"},
    {"id": "mint", "name": "Linux Mint", "desktop": "Cinnamon", "family": "Ubuntu",
     "description": "A traditional desktop layout for everyday use.",
     "url": "https://linuxmint.com/download.php", "verify": "https://linuxmint-installation-guide.readthedocs.io/en/latest/verify.html",
     "color": "#90b66a"},
    {"id": "fedora", "name": "Fedora Workstation", "desktop": "GNOME", "family": "Fedora",
     "description": "A current Linux desktop with an independent release cycle.",
     "url": "https://fedoraproject.org/workstation/download", "verify": "https://fedoraproject.org/security",
     "color": "#76a7dc"},
    {"id": "debian", "name": "Debian", "desktop": "Your choice", "family": "Debian",
     "description": "A stable foundation with several desktop choices.",
     "url": "https://www.debian.org/distrib/", "verify": "https://www.debian.org/CD/verify",
     "color": "#d66e89"},
]


def distribution(identifier):
    for item in CATALOG:
        if item["id"] == identifier:
            return dict(item)
    raise ValueError("Unknown distribution")

# -*- coding: utf-8 -*-
"""Central registry: add a new adapter import and one instance here."""
from .filminvazio_pro import adapter as filminvazio_pro
from .filminvazio_cc import adapter as filminvazio_cc
from .filmdepo import adapter as filmdepo
from .napifilm import adapter as napifilm
from .mozibox import adapter as mozibox
from .mozipont import adapter as mozipont
from .videaletoltes import adapter as videaletoltes
from .film_sites import film_sorozatok, cine_nuovo
from .dmdamedia import adapter as dmdamedia
from .filmezek import adapter as filmezek
from .srzt_film import adapter as srzt_film
from .stb import adapter as stb
from .mozikatalogus import adapter as mozikatalogus
from .hdmozi import adapter as hdmozi
from .moviedrive import adapter as moviedrive
from .refilmek import adapter as refilmek

ADAPTERS = [filminvazio_pro, filminvazio_cc, filmdepo, napifilm, mozibox, mozipont,
            videaletoltes, film_sorozatok, cine_nuovo, dmdamedia, filmezek, srzt_film, stb,
            mozikatalogus, hdmozi]
# moviedrive is not registered while the site shows its "Január 1-jén valami új indul" countdown page
# (no API); re-add it to ADAPTERS after the relaunch.
# refilmek is intentionally not registered: the site answers non-browser clients with a Cloudflare
# challenge (HTTP 403, cf-mitigated: challenge), which this add-on does not bypass.

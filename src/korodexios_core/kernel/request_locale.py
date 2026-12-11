"""The page's language for a module route, and a module's words in it (proposal 012).

A module route does not receive a locale; it asks::

    locale = request_locale(context, request, "library")
    return {"note": translate("Not on the shelf", "library", locale, context)}

``request_locale`` picks the language the way the manifest does: ``?locale=`` first, then a
``core.locale`` that someone set (not ``auto``), then the request's ``Accept-Language`` matched
against the locales *domain* has a catalogue for (the shell sends the page's language there),
else the chassis language. ``translate`` returns the source text when nothing translates it.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from ..config.layered import ConfigSource
from .i18n import AUTO_LOCALE, I18n, accepted_locale, normalize_locale

if TYPE_CHECKING:
    from .context import CoreContext
    from .ipc import IpcRequest


def request_locale(context: CoreContext, request: IpcRequest, domain: str) -> str:
    """Return the language to answer *request* in (see the module docstring for the order)."""
    asked = normalize_locale((request.query.get("locale") or [""])[0])
    if asked:
        return asked
    configured = context.config.get_str("core.locale", AUTO_LOCALE).strip().lower()
    if context.config.source_of("core.locale") not in (None, ConfigSource.DEFAULT) and (
        configured != AUTO_LOCALE
    ):
        return normalize_locale(configured) or context.i18n.locale
    headers = request.headers or {}
    header = next((str(v) for k, v in headers.items() if k.lower() == "accept-language"), "")
    return accepted_locale(header, context.i18n.locales(domain)) or context.i18n.locale


def translate(message: str, domain: str, locale: str, context: CoreContext) -> str:
    """Return *message* from the catalogue of *domain* in *locale* (the source when missing).

    *context* names where the domain's catalogues are; a domain nobody registered, or a
    locale without a catalogue, leaves the message as written.
    """
    directory = context.i18n.domains().get(domain)
    if directory is None:
        return message
    return _view(domain, locale, directory).translate(message, domain=domain)


@lru_cache(maxsize=64)
def _view(domain: str, locale: str, directory: Path) -> I18n:
    """Return the translator of *domain* in *locale*; its catalogue is parsed once per directory."""
    view = I18n(locale)
    view.register(domain, directory)
    return view

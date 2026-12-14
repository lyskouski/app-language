# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import logging

import requests

from domain.services.translator import ITranslator, TranslationError

logger = logging.getLogger(__name__)


# Application locales whose Google Translate code is not the lower-cased locale
_GOOGLE_CODES = {
    'PT-PT': 'pt-PT',
    'PT-BR': 'pt',
    'ZH-CN': 'zh-CN',
    'ZH-TW': 'zh-TW',
}


def to_google_language(locale: str) -> str:
    normalized = (locale or '').strip().upper()
    if not normalized:
        return 'auto'
    return _GOOGLE_CODES.get(normalized, normalized.split('-')[0].lower())


def _parse_web_response(payload) -> str:
    # [[["translated chunk", "source chunk", ...], ...], ...]
    chunks = payload[0] or []
    return ''.join(chunk[0] for chunk in chunks if chunk and chunk[0])


def _parse_dictionary_response(payload) -> str:
    # ["translation"] (or [["translation", "detected source"]] for sl=auto)
    first = payload[0]
    return first[0] if isinstance(first, list) else first


class _Endpoint:
    def __init__(self, url: str, client: str, extra_params: dict, parse):
        self.url = url
        self.client = client
        self.extra_params = extra_params
        self.parse = parse


class GoogleTranslator(ITranslator):
    """
    Translator backed by the public Google Translate web endpoints.
    Endpoints are tried in order (some networks get rate-limited on one of them);
    the last one that answered is tried first next time.
    """

    ENDPOINTS = (
        _Endpoint('https://translate.googleapis.com/translate_a/single', 'gtx', {'dt': 't'}, _parse_web_response),
        _Endpoint('https://clients5.google.com/translate_a/t', 'dict-chrome-ex', {}, _parse_dictionary_response),
    )

    def __init__(self, timeout: float = 10.0, session=None, endpoints=None):
        self._timeout = timeout
        self._session = session or requests
        self._endpoints = list(endpoints or self.ENDPOINTS)

    def translate(self, text: str, locale_from: str, locale_to: str) -> str:
        phrase = (text or '').strip()
        if not phrase:
            return ''

        last_error = TranslationError('error_translation_unavailable')
        for endpoint in list(self._endpoints):
            try:
                translation = self._request(endpoint, phrase, locale_from, locale_to)
            except TranslationError as e:
                last_error = e
                continue
            if endpoint is not self._endpoints[0]:
                self._endpoints.remove(endpoint)
                self._endpoints.insert(0, endpoint)
            return translation

        raise last_error

    def _request(self, endpoint: _Endpoint, phrase: str, locale_from: str, locale_to: str) -> str:
        params = {
            'client': endpoint.client,
            'sl': to_google_language(locale_from),
            'tl': to_google_language(locale_to),
            'q': phrase,
        }
        params.update(endpoint.extra_params)
        try:
            response = self._session.get(endpoint.url, params=params, timeout=self._timeout)
        except Exception as e:
            logger.warning(f"{endpoint.url}: {e}")
            raise TranslationError('error_translation_unavailable') from e

        if response.status_code != 200:
            raise TranslationError('error_translation_http', status=response.status_code)

        try:
            translation = endpoint.parse(response.json())
        except Exception as e:
            logger.warning(f"{endpoint.url}: unexpected response: {e}")
            raise TranslationError('error_translation_response') from e

        if not translation or not str(translation).strip():
            raise TranslationError('error_translation_empty')
        return str(translation).strip()

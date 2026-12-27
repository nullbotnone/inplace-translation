"""Rule-based sentence boundaries for the packaged speech-to-speech backends."""
from functools import cache

from spacy.lang.en import English
from spacy.util import compile_infix_regex


@cache
def _pipeline():
    # A blank pipeline uses spaCy's MIT-licensed rules, without pretrained data.
    nlp = English()
    # English rules handle abbreviations and decimals. Mandarin sentences often
    # have no intervening space, even after a closing quotation mark.
    infixes = (*nlp.Defaults.infixes, r"[。！？]", r"(?<=[。！？])[”’」』]")
    nlp.tokenizer.infix_finditer = compile_infix_regex(infixes).finditer
    nlp.add_pipe("sentencizer")
    return nlp


def sent_tokenize(text: str) -> list[str]:
    return [s for span in _pipeline()(text).sents if (s := span.text.strip())]

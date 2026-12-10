from __future__ import annotations

from typing import Dict

SUPPORTED_LANGUAGES = ("hi", "en")
DEFAULT_LANGUAGE = "hi"


TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "en": {
        "org_name": "RESERVED CATEGORY JANTA PARTY",
        "org_tagline": "EWS • OBC • SC • ST",
        "platform_subtitle": "UPPSC Merit Migration & Reservation Transparency Platform",
        "nav_home": "Home",
        "nav_migration": "Understand Migration",
        "nav_case_tracker": "UPPSC Case Tracker",
        "nav_law": "Know the Law",
        "nav_judgments": "Court Judgments",
        "nav_gos": "Government Orders",
        "nav_demands": "Our Demands",
        "nav_report": "Report Your Case",
        "nav_petitions": "Petitions",
        "nav_updates": "Latest Updates",
        "nav_about": "About Us",
        "nav_connect": "Connect With Us",
        "nav_membership": "Join Membership",
        "nav_login": "Login",
        "nav_forum": "Discussion Forum",
        "nav_admin": "Admin Portal",
        "nav_logout": "Logout",
        "hero_headline": "Fair Merit. Transparent Recruitment. Correct Application of Reservation Rules.",
        "hero_hindi_headline": "योग्य आरक्षित वर्ग के अभ्यर्थियों को मेरिट के आधार पर ओपन कैटेगरी में उचित अवसर मिले।",
        "hero_desc": "A public platform dedicated to understanding UPPSC reservation rules, meritorious reserved-category migration, recruitment transparency and constitutional equality.",
        "cta_understand": "Understand Migration",
        "cta_demands": "Read Our Demands",
        "cta_tracker": "Explore UPPSC Case Tracker",
        "cta_membership": "Join Membership",
        "legal_banner": "Public-Interest Legal Awareness & Transparency Platform: Content explains constitutional principles, statutes, and judicial proceedings without presenting disputed legal interpretations as final judicial decisions. Membership does not imply registered political party status unless registration is formally completed.",
        "lang_switch_label": "हिन्दी",
        "lang_switch_code": "hi",
    },
    "hi": {
        "org_name": "RESERVED CATEGORY JANTA PARTY",
        "org_tagline": "EWS • OBC • SC • ST",
        "platform_subtitle": "UPPSC मेरिट माइग्रेशन एवं आरक्षण पारदर्शिता मंच",
        "nav_home": "मुखपृष्ठ",
        "nav_migration": "माइग्रेशन समझें",
        "nav_case_tracker": "UPPSC केस ट्रैकर",
        "nav_law": "कानून जानें",
        "nav_judgments": "न्यायालय निर्णय",
        "nav_gos": "शासनादेश (GO)",
        "nav_demands": "हमारी मांगें",
        "nav_report": "अपना मामला दर्ज करें",
        "nav_petitions": "याचिकाएं",
        "nav_updates": "ताज़ा अपडेट",
        "nav_about": "हमारे बारे में",
        "nav_connect": "हमसे जुड़ें",
        "nav_membership": "सदस्यता लें",
        "nav_login": "लॉगिन",
        "nav_forum": "अभ्यर्थी चर्चा मंच",
        "nav_admin": "प्रशासन पोर्टल",
        "nav_logout": "लॉगआउट",
        "hero_headline": "Fair Merit. Transparent Recruitment. Correct Application of Reservation Rules.",
        "hero_hindi_headline": "योग्य आरक्षित वर्ग के अभ्यर्थियों को मेरिट के आधार पर ओपन कैटेगरी में उचित अवसर मिले।",
        "hero_desc": "UPPSC आरक्षण नियमों, मेधावी आरक्षित वर्ग (MRC) माइग्रेशन, भर्ती पारदर्शिता और संवैधानिक समानता को समझने के लिए समर्पित एक सार्वजनिक मंच।",
        "cta_understand": "माइग्रेशन समझें",
        "cta_demands": "हमारी मांगें पढ़ें",
        "cta_tracker": "UPPSC केस ट्रैकर देखें",
        "cta_membership": "सदस्यता लें",
        "legal_banner": "जनहित विधिक जागरूकता एवं पारदर्शिता मंच: यह मंच संवैधानिक सिद्धांतों, अधिनियमों और न्यायिक कार्यवाहियों की व्याख्या करता है; विवादास्पद विधिक व्याख्याओं को अंतिम न्यायिक निर्णय के रूप में प्रस्तुत नहीं किया जाता। सदस्यता का अर्थ औपचारिक रूप से पंजीकृत राजनीतिक दल की स्थिति नहीं है जब तक कि पंजीकरण पूर्ण न हो जाए।",
        "lang_switch_label": "English",
        "lang_switch_code": "en",
    },
}


def resolve_language(lang_param: str | None = None, cookie_lang: str | None = None) -> str:
    for candidate in (lang_param, cookie_lang):
        if candidate and candidate.lower() in SUPPORTED_LANGUAGES:
            return candidate.lower()
    return DEFAULT_LANGUAGE


def t(lang: str, key: str) -> str:
    lang_dict = TRANSLATIONS.get(lang, TRANSLATIONS[DEFAULT_LANGUAGE])
    return lang_dict.get(key, TRANSLATIONS[DEFAULT_LANGUAGE].get(key, key))


def bi(lang: str, en_text: str | None, hi_text: str | None) -> str:
    if lang == "hi" and hi_text:
        return hi_text
    return en_text or hi_text or ""

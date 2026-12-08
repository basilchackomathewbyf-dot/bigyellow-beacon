"""
Localize published learning cards for crew language preference.
Shipboard Hindi packs work offline; Gemini fills in when cloud AI is configured.
"""

from __future__ import annotations

import copy
import json
import logging
from typing import Any, Dict, Optional, Tuple

from contract.languages import normalize_crew_language

logger = logging.getLogger("edge.learning_locale")

_CACHE: Dict[Tuple[str, str], Dict[str, Any]] = {}

# Curated Hindi for seed + synced learnings (Devanagari script).
_STATIC_HI: Dict[str, Dict[str, Any]] = {
    "l1": {
        "title": "डेक क्रेन पर हाइड्रोलिक रिसाव",
        "context": "इस महीने बेड़े की दो नौकाओं पर डेक क्रेन के पास फिसलने की घटनाएँ हुईं।",
        "situation": "एक स्लूइंग यूनिट सील फेल हो गई और तेल वॉकवे पर फैल गया। क्षेत्र को घेरा नहीं लगाया गया था।",
        "do_points": [
            "रिसाव को तुरंत चिन्हित करें और घेरा लगाएँ",
            "पानी नहीं, अवशोषक पदार्थ का उपयोग करें",
            "बीकन में रिसाव की रिपोर्ट करें",
        ],
        "dont_points": [
            "समय बचाने के लिए तेल में से होकर चलें",
            "निरीक्षण से पहले क्रेन चलाते रहें",
        ],
        "check_question": {
            "q": "डेक पर हाइड्रोलिक रिसाव दिखने पर सबसे पहले क्या करें?",
            "options": [
                "समुद्र में पाइप से धो दें",
                "क्षेत्र चिन्हित करें और घेरा लगाएँ",
                "काम जारी रखें और बाद में रिपोर्ट करें",
            ],
            "answer_index": 1,
        },
    },
    "l2": {
        "title": "मूरिंग स्नैप-बैक ज़ोन",
        "context": "डॉकिंग मैन्योवर के दौरान स्नैप-बैक लाइन ऑफ फायर के बाहर रहें।",
        "situation": "सिंथेटिक लाइनों में लोड के तहत अधिक गतिज ऊर्जा होती है। हमेशा फेयरलीड संरेखण जाँचें।",
        "do_points": [
            "हर मूरिंग से पहले लाइनें जाँचें",
            "स्नैप-बैक ज़ोन के बाहर खड़े रहें",
            "बंद-लूप संचार का उपयोग करें",
        ],
        "dont_points": [
            "लाइन के सामने खड़े होकर मदद करें",
            "घिसी हुई लाइन को बदले बिना चलाएँ",
        ],
        "check_question": {
            "q": "मूरिंग के दौरान सुरक्षित जगह कहाँ होती है?",
            "options": [
                "विंच के ठीक पीछे",
                "स्नैप-बैक लाइन ऑफ फायर के बाहर",
                "लाइन और बोलार्ड के बीच",
            ],
            "answer_index": 1,
        },
    },
    "LRN-001": {
        "title": "डेक क्रेन हाइड्रोलिक लाइन विफलता और वॉकवे फिसलन रोकथाम",
        "context": "हाल के बेड़े ऑडिट में लोड के तहत तीन हाइड्रोलिक सील फटने पाए गए।",
        "situation": "कार्गो लोडिंग के दौरान हमेशा उच्च दबाव होज़ की तारीख कोड जाँचें और ड्रिप ट्रे बनाए रखें।",
        "do_points": [
            "होज़ की समाप्ति तिथि और दरारें जाँचें",
            "ड्रिप ट्रे और अवशोषक रखें",
            "रिसाव को तुरंत घेरा लगाएँ",
        ],
        "dont_points": [
            "तेल वाले वॉकवे से गुजरें",
            "जाँच के बिना लोड जारी रखें",
        ],
        "check_question": {
            "q": "लोडिंग के दौरान हाइड्रोलिक रिसाव दिखे तो पहला कदम?",
            "options": ["लोड जारी रखें", "क्षेत्र रोकें और सफ़ाई करें", "केवल शिफ्ट अंत में रिपोर्ट"],
            "answer_index": 1,
        },
    },
    "LRN-002": {
        "title": "मूरिंग स्नैप-बैक ज़ोन और सिंथेटिक टेल बदलने के नियम",
        "context": "डॉक पर लहरों के चक्रीय भार से सिंथेटिक टेल जल्दी घिस जाते हैं।",
        "situation": "हर मूरिंग से पहले टेल जाँचें। व्यास के 10% से अधिक फ्लैट स्पॉट वाली लाइन रद्द करें।",
        "do_points": [
            "टेल और जॉइंट की जाँच",
            "स्नैप-बैक क्षेत्र से दूर रहें",
            "खराब लाइन को तुरंत बदलें",
        ],
        "dont_points": [
            "घिसी लाइन को अस्थायी रूप से जोड़ें",
            "लाइन ऑफ फायर में खड़े होकर निर्देश दें",
        ],
        "check_question": {
            "q": "सिंथेटिक मूरिंग टेल कब बदलना चाहिए?",
            "options": ["साल में एक बार", "गंभीर फ्लैट स्पॉट या क्षति पर", "कभी नहीं"],
            "answer_index": 1,
        },
    },
}


def _normalize_lang(lang: Optional[str]) -> str:
    return normalize_crew_language(lang, default="en")


def _merge_static(base: Dict[str, Any], patch: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for key, val in patch.items():
        if key == "check_question" and isinstance(val, dict):
            out["check_question"] = {**out.get("check_question", {}), **val}
        else:
            out[key] = val
    out["content_language"] = "hi"
    return out


async def localize_learning(learning: Dict[str, Any], lang: Optional[str]) -> Dict[str, Any]:
    """Return a copy of the learning payload in the requested language."""
    target = _normalize_lang(lang)
    if target == "en":
        out = copy.deepcopy(learning)
        out["content_language"] = "en"
        return out

    lid = str(learning.get("id", ""))
    cache_key = (lid, target)
    if cache_key in _CACHE:
        merged = copy.deepcopy(learning)
        merged.update(_CACHE[cache_key])
        merged["content_language"] = target
        return merged

    if target == "hi" and lid in _STATIC_HI:
        localized = _merge_static(learning, _STATIC_HI[lid])
        _CACHE[cache_key] = {k: localized[k] for k in localized if k not in ("id", "media", "priority", "acked", "created_at")}
        return localized

    try:
        from services.ai_gateway import ai_gateway

        translated = await ai_gateway.translate_learning(learning, target)
        if translated:
            _CACHE[cache_key] = {
                k: translated[k]
                for k in (
                    "title",
                    "context",
                    "situation",
                    "do_points",
                    "dont_points",
                    "check_question",
                )
                if k in translated
            }
            merged = copy.deepcopy(learning)
            merged.update(_CACHE[cache_key])
            merged["content_language"] = target
            return merged
    except Exception as e:
        logger.warning("Learning %s translation to %s failed: %s", lid, target, e)

    fallback = copy.deepcopy(learning)
    fallback["content_language"] = "en"
    return fallback
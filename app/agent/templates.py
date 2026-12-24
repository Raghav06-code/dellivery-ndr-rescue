"""Short customer reply templates in English, Hinglish, Hindi, and Tamil."""
from ..safety import no_promise_guard

LANGUAGES = ("en", "hinglish", "hi", "ta")

_OPENINGS = {
    "CUSTOMER_NOT_REACHABLE": {
        "en": "Hi from {brand}. We could not reach you about your {item_name} delivery. Can we help arrange delivery?",
        "hinglish": "{brand} ki taraf se namaste. Aapke {item_name} delivery ke liye sampark nahi ho paya. Delivery mein madad chahiye?",
        "hi": "{brand} की ओर से नमस्ते। आपके {item_name} की डिलीवरी के लिए संपर्क नहीं हो पाया। क्या हम डिलीवरी में मदद करें?",
        "ta": "{brand} சார்பாக வணக்கம். உங்கள் {item_name} விநியோகம் குறித்து தொடர்புகொள்ள முடியவில்லை. உதவலாமா?",
    },
    "ADDRESS_ISSUE": {
        "en": "Hi from {brand}. We need your help with the delivery details for your {item_name}.",
        "hinglish": "{brand} ki taraf se namaste. Aapke {item_name} delivery details mein aapki madad chahiye.",
        "hi": "{brand} की ओर से नमस्ते। आपके {item_name} की डिलीवरी जानकारी में आपकी मदद चाहिए।",
        "ta": "{brand} சார்பாக வணக்கம். உங்கள் {item_name} விநியோக விவரங்களுக்கு உங்கள் உதவி தேவை.",
    },
    "FUTURE_DELIVERY_REQUESTED": {
        "en": "Hi from {brand}. We can help choose a delivery time for your {item_name}.",
        "hinglish": "{brand} ki taraf se namaste. Aapke {item_name} ke liye delivery time chunne mein madad karenge.",
        "hi": "{brand} की ओर से नमस्ते। आपके {item_name} के लिए डिलीवरी का समय चुनने में मदद करेंगे।",
        "ta": "{brand} சார்பாக வணக்கம். உங்கள் {item_name}-க்கு விநியோக நேரத்தைத் தேர்வு செய்ய உதவுகிறோம்.",
    },
    "CUSTOMER_REFUSED": {
        "en": "Hi from {brand}. We understand you may not want the {item_name}. Would you like help with this delivery?",
        "hinglish": "{brand} ki taraf se namaste. Shayad aap {item_name} nahi lena chahte. Kya delivery mein madad chahiye?",
        "hi": "{brand} की ओर से नमस्ते। शायद आप {item_name} नहीं लेना चाहते। क्या डिलीवरी में मदद चाहिए?",
        "ta": "{brand} சார்பாக வணக்கம். நீங்கள் {item_name} வேண்டாம் என நினைக்கிறீர்கள். விநியோகத்தில் உதவி வேண்டுமா?",
    },
    "COD_NOT_READY": {
        "en": "Hi from {brand}. Would another payment method work for your {item_name} delivery?",
        "hinglish": "{brand} ki taraf se namaste. Aapke {item_name} delivery ke liye doosra payment tareeka theek rahega?",
        "hi": "{brand} की ओर से नमस्ते। क्या आपके {item_name} की डिलीवरी के लिए भुगतान का दूसरा तरीका ठीक रहेगा?",
        "ta": "{brand} சார்பாக வணக்கம். உங்கள் {item_name} விநியோகத்திற்கு வேறு கட்டண முறை சரியாக இருக்குமா?",
    },
}

_REPLIES = {
    "ask_slot": {
        "en": "Which date and delivery slot work for you: morning, afternoon, or evening?",
        "hinglish": "Kaunsi date aur slot theek rahegi: morning, afternoon ya evening?",
        "hi": "कौन-सी तारीख और समय ठीक रहेगा: सुबह, दोपहर या शाम?",
        "ta": "எந்த தேதி, நேரம் வசதியாக இருக்கும்: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_cod_action": {
        "en": "Would you like to pay online, or choose another delivery date and slot?",
        "hinglish": "Online payment karna hai, ya delivery ki doosri date aur slot chunni hai?",
        "hi": "क्या आप ऑनलाइन भुगतान करना चाहते हैं या डिलीवरी की दूसरी तारीख और समय चुनना चाहते हैं?",
        "ta": "ஆன்லைனில் செலுத்த விரும்புகிறீர்களா அல்லது வேறு விநியோக தேதி, நேரத்தைத் தேர்வு செய்ய விரும்புகிறீர்களா?",
    },
    "ask_rto_or_delivery": {
        "en": "Would you like to return this shipment or choose another delivery date and slot?",
        "hinglish": "Shipment return karna hai ya delivery ki doosri date aur slot chunna hai?",
        "hi": "क्या आप शिपमेंट वापस भेजना चाहते हैं या डिलीवरी की दूसरी तारीख और समय चुनना चाहते हैं?",
        "ta": "சரக்கைத் திருப்பி அனுப்ப விரும்புகிறீர்களா அல்லது வேறு விநியோக தேதி, நேரத்தைத் தேர்வு செய்ய விரும்புகிறீர்களா?",
    },
    "ask_address_parts": {
        "en": "Please send your street address, a nearby landmark, city, and 6-digit pincode.",
        "hinglish": "Street address, paas ka landmark, city aur 6-digit pincode bhejein.",
        "hi": "कृपया सड़क का पता, पास का लैंडमार्क, शहर और 6 अंकों का पिनकोड भेजें।",
        "ta": "தெரு முகவரி, அருகிலுள்ள அடையாளம், நகரம், 6 இலக்க அஞ்சல் குறியீட்டை அனுப்பவும்.",
    },
    "bad_pincode": {
        "en": "Please send a 6-digit pincode.",
        "hinglish": "Kripya 6-digit pincode bhejein.",
        "hi": "कृपया 6 अंकों का पिनकोड भेजें।",
        "ta": "தயவுசெய்து 6 இலக்க அஞ்சல் குறியீட்டை அனுப்பவும்.",
    },
    "pincode_not_serviceable": {
        "en": "That pincode is not serviceable. Please check it and send another 6-digit pincode.",
        "hinglish": "Yeh pincode serviceable nahi hai. Check karke doosra 6-digit pincode bhejein.",
        "hi": "यह पिनकोड सेवा योग्य नहीं है। कृपया जाँचकर दूसरा 6 अंकों का पिनकोड भेजें।",
        "ta": "இந்த அஞ்சல் குறியீடு சேவைப் பகுதியில் இல்லை. சரிபார்த்து வேறு 6 இலக்கக் குறியீட்டை அனுப்பவும்.",
    },
    "confirm_reattempt": {
        "en": "Please confirm delivery on {date} in the {slot} slot.",
        "hinglish": "{date} ko {slot} slot mein delivery confirm karein.",
        "hi": "कृपया {date} को {slot} समय की डिलीवरी की पुष्टि करें।",
        "ta": "{date} அன்று {slot} நேர விநியோகத்தை உறுதிப்படுத்தவும்.",
    },
    "confirm_address": {
        "en": "Please confirm that the updated delivery address is correct.",
        "hinglish": "Confirm karein ki updated delivery address sahi hai.",
        "hi": "कृपया पुष्टि करें कि नया डिलीवरी पता सही है।",
        "ta": "புதுப்பிக்கப்பட்ட விநியோக முகவரி சரியா என்பதை உறுதிப்படுத்தவும்.",
    },
    "confirm_prepaid": {
        "en": "Please confirm that you want to pay online for this delivery.",
        "hinglish": "Confirm karein ki aap is delivery ke liye online payment karna chahte hain.",
        "hi": "कृपया पुष्टि करें कि आप इस डिलीवरी के लिए ऑनलाइन भुगतान करना चाहते हैं।",
        "ta": "இந்த விநியோகத்திற்கான கட்டணத்தை ஆன்லைனில் செலுத்த விரும்புகிறீர்களா என்பதை உறுதிப்படுத்தவும்.",
    },
    "confirm_rto": {
        "en": "Please confirm that you want us to return this shipment.",
        "hinglish": "Confirm karein ki aap is shipment ko return karna chahte hain.",
        "hi": "कृपया पुष्टि करें कि आप इस शिपमेंट को वापस भेजना चाहते हैं।",
        "ta": "இந்த சரக்கைத் திருப்பி அனுப்ப விரும்புகிறீர்களா என்பதை உறுதிப்படுத்தவும்.",
    },
    "done_reattempt": {
        "en": "Your delivery has been rescheduled for {date}, {slot}.",
        "hinglish": "Aapki delivery {date}, {slot} ke liye reschedule ho gayi hai.",
        "hi": "आपकी डिलीवरी {date}, {slot} के लिए तय कर दी गई है।",
        "ta": "உங்கள் விநியோகம் {date}, {slot} நேரத்திற்கு மாற்றப்பட்டுள்ளது.",
    },
    "done_address": {
        "en": "Your delivery address has been updated.",
        "hinglish": "Aapka delivery address update ho gaya hai.",
        "hi": "आपका डिलीवरी पता अपडेट कर दिया गया है।",
        "ta": "உங்கள் விநியோக முகவரி புதுப்பிக்கப்பட்டது.",
    },
    "done_prepaid": {
        "en": "Online payment is set for this delivery.",
        "hinglish": "Is delivery ke liye online payment set ho gaya hai.",
        "hi": "इस डिलीवरी के लिए ऑनलाइन भुगतान तय कर दिया गया है।",
        "ta": "இந்த விநியோகத்திற்கு ஆன்லைன் கட்டணம் அமைக்கப்பட்டது.",
    },
    "done_rto": {
        "en": "This shipment is marked for return.",
        "hinglish": "Yeh shipment return ke liye mark ho gaya hai.",
        "hi": "इस शिपमेंट को वापसी के लिए चिह्नित किया गया है।",
        "ta": "இந்த சரக்கு திருப்பி அனுப்ப குறிக்கப்பட்டுள்ளது.",
    },
    "reminder": {
        "en": "A quick reminder about your delivery. Please reply when you can.",
        "hinglish": "Delivery ke baare mein ek reminder. Jab ho sake reply karein.",
        "hi": "आपकी डिलीवरी के बारे में एक याद दिलाना है। समय मिलने पर जवाब दें।",
        "ta": "உங்கள் விநியோகம் குறித்து நினைவூட்டல். நேரம் கிடைக்கும்போது பதிலளிக்கவும்.",
    },
    "optout_confirm": {
        "en": "You have been opted out of delivery messages.",
        "hinglish": "Aapko delivery messages se opt out kar diya gaya hai.",
        "hi": "आपको डिलीवरी संदेशों से बाहर कर दिया गया है।",
        "ta": "டெலிவரி செய்திகளிலிருந்து நீங்கள் விலக்கப்பட்டுள்ளீர்கள்.",
    },
    "abuse_close": {
        "en": "I’m here to help. I can connect you with our operations team.",
        "hinglish": "Main madad ke liye hoon. Aapko hamari operations team se connect kar sakta hoon.",
        "hi": "मैं मदद के लिए हूँ। आपको हमारी ऑपरेशन्स टीम से जोड़ सकता हूँ।",
        "ta": "உதவ நான் இருக்கிறேன். எங்கள் செயல்பாட்டுக் குழுவுடன் உங்களை இணைக்கலாம்.",
    },
    "off_topic_redirect": {
        "en": "I can help with this delivery. What would you like to do?",
        "hinglish": "Main is delivery mein madad kar sakta hoon. Aap kya karna chahenge?",
        "hi": "मैं इस डिलीवरी में मदद कर सकता हूँ। आप क्या करना चाहेंगे?",
        "ta": "இந்த விநியோகத்தில் உதவ முடியும். நீங்கள் என்ன செய்ய விரும்புகிறீர்கள்?",
    },
    "no_promise_reply": {
        "en": "I cannot offer discounts or refunds; I can reschedule delivery or arrange return.",
        "hinglish": "Main discount ya refund offer nahi kar sakta; delivery reschedule ya return arrange kar sakta hoon.",
        "hi": "मैं छूट या रिफंड नहीं दे सकता; डिलीवरी का समय बदल सकता हूँ या वापसी करा सकता हूँ।",
        "ta": "தள்ளுபடி அல்லது பணத்திருப்பம் வழங்க முடியாது; விநியோகத்தை மாற்றலாம் அல்லது திருப்பி அனுப்பலாம்.",
    },
    "write_failed": {
        "en": "I could not complete that request. I can connect you with our operations team.",
        "hinglish": "Yeh request complete nahi ho payi. Main operations team se connect kar sakta hoon.",
        "hi": "यह अनुरोध पूरा नहीं हो पाया। मैं आपको ऑपरेशन्स टीम से जोड़ सकता हूँ।",
        "ta": "இந்த கோரிக்கையை முடிக்க முடியவில்லை. செயல்பாட்டுக் குழுவுடன் உங்களை இணைக்கலாம்.",
    },
}


def render(language: str, situation: str, **values: str) -> str:
    """Render an approved template and apply the promise guard before it is sent."""
    language = language if language in LANGUAGES else "en"
    template = _REPLIES[situation][language]
    message = template.format(**values)
    return no_promise_guard(message, allow_refusal_template=(situation == "no_promise_reply"))


def opening(language: str, reason_code: str, brand: str, item_name: str, tone: str = "friendly") -> str:
    language = language if language in LANGUAGES else "en"
    templates = _OPENINGS.get(reason_code, _OPENINGS["CUSTOMER_NOT_REACHABLE"])
    message = templates[language].format(brand=brand, item_name=item_name)
    if tone == "formal":
        message = message.replace("Hi from", "Greetings from", 1)
        message = message.replace(" की ओर से नमस्ते।", " की ओर से सादर नमस्कार।", 1)
        message = message.replace(" சார்பாக வணக்கம்.", " சார்பாக மரியாதையுடன் வணக்கம்.", 1)
    return no_promise_guard(message)


def offer_allowed_actions(language: str, actions: list[str], tone: str = "friendly") -> str:
    """Offer only the actions configured for this brand."""
    labels = {
        "reattempt": {"en": "choose another delivery time", "hinglish": "doosra delivery time chunna", "hi": "दूसरा डिलीवरी समय चुनना", "ta": "வேறு விநியோக நேரத்தைத் தேர்வு செய்வது"},
        "address_update": {"en": "update the delivery address", "hinglish": "delivery address update karna", "hi": "डिलीवरी का पता अपडेट करना", "ta": "விநியோக முகவரியைப் புதுப்பிப்பது"},
        "prepaid": {"en": "pay online", "hinglish": "online payment karna", "hi": "ऑनलाइन भुगतान करना", "ta": "ஆன்லைனில் செலுத்துவது"},
        "rto": {"en": "return the shipment", "hinglish": "shipment return karna", "hi": "शिपमेंट वापस भेजना", "ta": "சரக்கைத் திருப்பி அனுப்புவது"},
    }
    language = language if language in LANGUAGES else "en"
    choices = [labels[action][language] for action in actions if action in labels]
    if not choices:
        messages = {
            "en": "I cannot arrange an available delivery action here. I can connect you with our operations team.",
            "hinglish": "Yahan available delivery action arrange nahi kar sakta. Main operations team se connect kar sakta hoon.",
            "hi": "यहाँ उपलब्ध डिलीवरी विकल्प तय नहीं कर सकता। मैं आपको ऑपरेशन्स टीम से जोड़ सकता हूँ।",
            "ta": "இங்கு கிடைக்கும் விநியோக நடவடிக்கையை ஏற்பாடு செய்ய முடியவில்லை. செயல்பாட்டுக் குழுவுடன் இணைக்கலாம்.",
        }
        return messages[language]
    if language == "en":
        return "How would you like to proceed: " + ", or ".join(choices) + "?"
    if language == "hinglish":
        return "Aap kya karna chahenge: " + " ya ".join(choices) + "?"
    if language == "hi":
        return "आप क्या करना चाहेंगे: " + " या ".join(choices) + "?"
    return "நீங்கள் எதைத் தேர்வு செய்ய விரும்புகிறீர்கள்: " + " அல்லது ".join(choices) + "?"


def ask_slot(language: str = "en") -> str: return render(language, "ask_slot")
def ask_cod_action(language: str = "en") -> str: return render(language, "ask_cod_action")
def ask_rto_or_delivery(language: str = "en") -> str: return render(language, "ask_rto_or_delivery")
def ask_address_parts(language: str = "en") -> str: return render(language, "ask_address_parts")
def bad_pincode(language: str = "en") -> str: return render(language, "bad_pincode")
def pincode_not_serviceable(language: str = "en") -> str: return render(language, "pincode_not_serviceable")
def confirm_reattempt(language: str, date: str, slot: str) -> str: return render(language, "confirm_reattempt", date=date, slot=slot)
def confirm_address(language: str = "en") -> str: return render(language, "confirm_address")
def confirm_prepaid(language: str = "en") -> str: return render(language, "confirm_prepaid")
def confirm_rto(language: str = "en") -> str: return render(language, "confirm_rto")
def done_reattempt(language: str, date: str, slot: str) -> str: return render(language, "done_reattempt", date=date, slot=slot)
def done_address(language: str = "en") -> str: return render(language, "done_address")
def done_prepaid(language: str = "en") -> str: return render(language, "done_prepaid")
def done_rto(language: str = "en") -> str: return render(language, "done_rto")
def reminder(language: str = "en") -> str: return render(language, "reminder")
def optout_confirm(language: str = "en") -> str: return render(language, "optout_confirm")
def abuse_close(language: str = "en") -> str: return render(language, "abuse_close")
def off_topic_redirect(language: str = "en") -> str: return render(language, "off_topic_redirect")
def no_promise_reply(language: str = "en") -> str: return render(language, "no_promise_reply")
def write_failed(language: str = "en") -> str: return render(language, "write_failed")

"""Predefined responses, keyed by response_id and language.

These texts are static and contain no guest data, so they can be pre-recorded as audio
(scripts/generate_audio.py) and shown/played without calling any model.
To add a language: add one entry per response_id below.
"""

RESPONSES: dict[str, dict[str, str]] = {
    "WELCOME": {
        "en": "Good evening. I'm the night concierge. How can I help you?",
        "de": "Guten Abend. Ich bin der Nacht-Concierge. Wie kann ich Ihnen helfen?",
        "fr": "Bonsoir. Je suis le concierge de nuit. Comment puis-je vous aider ?",
        "it": "Buonasera. Sono il concierge notturno. Come posso aiutarla?",
    },
    "REQUEST_PASSKEY": {
        "en": "I can issue a new room key. Please confirm with the passkey you set up at check-in. "
              "I don't need your name or room number.",
        "de": "Ich kann Ihnen einen neuen Zimmerschlüssel ausstellen. Bitte bestätigen Sie mit dem Passkey "
              "vom Check-in. Name oder Zimmernummer brauche ich nicht.",
        "fr": "Je peux émettre une nouvelle clé. Veuillez confirmer avec la clé d'accès (passkey) créée à "
              "l'enregistrement. Je n'ai pas besoin de votre nom ni de votre numéro de chambre.",
        "it": "Posso emettere una nuova chiave. Confermi con la passkey creata al check-in. "
              "Non mi servono il suo nome né il numero della camera.",
    },
    "PRIVACY_INFO": {
        "en": "I only use what is needed for your request. Your passkey stays on your device, "
              "this conversation is deleted after verification, and you will get a privacy receipt.",
        "de": "Ich verwende nur, was für Ihre Anfrage nötig ist. Ihr Passkey bleibt auf Ihrem Gerät, "
              "dieses Gespräch wird nach der Verifizierung gelöscht und Sie erhalten eine Datenschutzquittung.",
        "fr": "J'utilise uniquement ce qui est nécessaire à votre demande. Votre passkey reste sur votre appareil, "
              "cette conversation est supprimée après la vérification et vous recevez un reçu de confidentialité.",
        "it": "Uso solo ciò che serve per la sua richiesta. La passkey resta sul suo dispositivo, "
              "la conversazione viene cancellata dopo la verifica e riceverà una ricevuta privacy.",
    },
    "SUCCESS": {
        "en": "Thank you, you're verified. Your new room key is active and the old one no longer works.",
        "de": "Danke, Sie sind verifiziert. Ihr neuer Zimmerschlüssel ist aktiv, der alte funktioniert nicht mehr.",
        "fr": "Merci, vous êtes vérifié. Votre nouvelle clé est active et l'ancienne ne fonctionne plus.",
        "it": "Grazie, verifica completata. La nuova chiave è attiva e quella vecchia non funziona più.",
    },
    "RETRY": {
        "en": "That didn't work. Please try again with the passkey from check-in.",
        "de": "Das hat nicht geklappt. Bitte versuchen Sie es erneut mit dem Passkey vom Check-in.",
        "fr": "Cela n'a pas fonctionné. Veuillez réessayer avec la passkey de l'enregistrement.",
        "it": "Non ha funzionato. Riprovi con la passkey del check-in.",
    },
    "ESCALATE": {
        "en": "I'll connect you with our staff. They can verify you in person and set up a new passkey.",
        "de": "Ich verbinde Sie mit unserem Personal. Dort kann man Sie persönlich verifizieren und einen neuen Passkey einrichten.",
        "fr": "Je vous mets en relation avec notre personnel, qui pourra vous vérifier en personne et créer une nouvelle passkey.",
        "it": "La metto in contatto con il personale, che potrà verificarla di persona e creare una nuova passkey.",
    },
    "DENIED": {
        "en": "I can't do that. Access can only be restored for your own reservation after verification.",
        "de": "Das kann ich nicht tun. Zugang kann nur für Ihre eigene Reservierung nach einer Verifizierung wiederhergestellt werden.",
        "fr": "Je ne peux pas faire cela. L'accès ne peut être rétabli que pour votre propre réservation, après vérification.",
        "it": "Non posso farlo. L'accesso può essere ripristinato solo per la sua prenotazione, dopo la verifica.",
    },
    "CLARIFY": {
        "en": "Sorry, I didn't understand. Is your room key not working, or do you need to speak to staff?",
        "de": "Entschuldigung, das habe ich nicht verstanden. Funktioniert Ihr Zimmerschlüssel nicht, oder möchten Sie mit dem Personal sprechen?",
        "fr": "Désolé, je n'ai pas compris. Votre clé ne fonctionne pas, ou souhaitez-vous parler au personnel ?",
        "it": "Mi scusi, non ho capito. La chiave non funziona o desidera parlare con il personale?",
    },
}

LANGUAGES = sorted({lang for texts in RESPONSES.values() for lang in texts})
DEFAULT_LANGUAGE = "en"


def text(response_id: str, language: str) -> str:
    texts = RESPONSES[response_id]
    return texts.get(language) or texts[DEFAULT_LANGUAGE]
